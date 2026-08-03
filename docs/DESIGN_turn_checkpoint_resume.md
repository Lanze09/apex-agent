# Design — Turn Checkpointing, Failure Forensics & Resume

**Status:** proposed (design only — nothing built yet)
**Author:** Lanze Avellanoza · drafted 2026-08-03
**Decisions locked:**
- Turn action-log **and** checkpoint live in **DB tables** (not scratch files) — simpler, structured, and survive a server restart so a turn interrupted by a restart is resumable.
- **Retention: keep only the last 3 turns per session.** Anything older is pruned (on each new turn + a sweeper backstop) so the log tables never bloat.
- `scratch/` is **not** used for the turn log; it remains for the **agent's own artifacts** (data / scripts / code it wants to keep so they survive across steps).
- On failure: **auto-resume once**, then fall back to the (now-styled, `type="button"`, no-reload) manual **Retry** button.

---

## 1. Problem

A chat turn is a multi-round *agentic loop*: the model calls tools, we run them, feed results back, and it calls more tools until it answers. Today:

- If a long, tool-heavy turn fails (e.g. the stall watchdog fires, an API error, a server restart), **all in-turn progress is lost** — the accumulated `messages` array (every tool result gathered this turn) lives only in memory.
- **Retry restarts from the user's message** (`apagRetry → startTurn(lastSentMsg)` in chat.js), re-running every tool from scratch — slow, costly, and likely to hit the same wall.
- There is **no forensic record** of *what* the turn was doing when it died.

We want: (a) a detailed, per-action record of each turn; (b) on failure, a human-readable breakdown dropped into an isolated `scratch/` folder; (c) **resume from the last completed step** instead of redoing the whole turn.

## 2. Key insight — the API is stateless, so the `messages` array *is* the resumable state

The Anthropic/Foundry API keeps no server-side session; every call sends the full `messages` array. In [agent.py](../src/agent.py) the loop appends, after each tool round:

```python
messages.append({"role": "assistant", "content": final_msg.content})  # tool_use blocks
messages.append({"role": "user",      "content": tool_results})        # matching results
```

**After that append the array is a valid, complete, resumable state** (every `tool_use` has its `tool_result`). If we persist it there, resuming is just: *reload the array and re-enter the loop.* The model sees the tools it already ran and continues to the next step — it does not repeat them.

**Checkpoint only at that clean boundary.** A failure mid-round (a tool still running, or a `tool_use` with no result yet) rolls back to the last clean checkpoint; at most the **one interrupted round** re-runs. This is safe here because every tool is read-only/idempotent.

## 3. Data model (DB)

Two tables. One holds the *resumable state* (one live row per turn); the other is the *append-only action log* (one row per round) that powers the forensic report and observability.

```sql
-- Resumable state: exactly one live row per in-flight turn.
CREATE TABLE CC_CONVERSION.APAG_TURN_CHECKPOINT (
    request_id      VARCHAR2(64)  NOT NULL,
    session_id      VARCHAR2(36)  NOT NULL,
    round_no        NUMBER(6)     DEFAULT 0 NOT NULL,   -- completed tool rounds so far
    messages_json   CLOB          NOT NULL,             -- the full messages[] at last clean boundary
    accumulated_text CLOB,                              -- assistant text streamed so far
    tokens_in       NUMBER(12)    DEFAULT 0,
    tokens_out      NUMBER(12)    DEFAULT 0,
    status          VARCHAR2(12)  DEFAULT 'OPEN' NOT NULL, -- OPEN | RESUMABLE | DONE
    auto_resumed    CHAR(1)       DEFAULT 'N' NOT NULL,    -- has the one free auto-resume been used?
    created_at      VARCHAR2(50)  NOT NULL,
    updated_at      VARCHAR2(50)  NOT NULL,
    CONSTRAINT pk_apag_ckpt PRIMARY KEY (request_id),
    CONSTRAINT ck_apag_ckpt_status CHECK (status IN ('OPEN','RESUMABLE','DONE')),
    CONSTRAINT ck_apag_ckpt_auto   CHECK (auto_resumed IN ('Y','N'))
);

-- Action log: one row per completed round (LLM step or tool call). Append-only.
CREATE TABLE CC_CONVERSION.APAG_TURN_STEP (
    step_id         VARCHAR2(36)  NOT NULL,
    request_id      VARCHAR2(64)  NOT NULL,
    session_id      VARCHAR2(36)  NOT NULL,
    round_no        NUMBER(6)     NOT NULL,
    kind            VARCHAR2(8)   NOT NULL,             -- 'llm' | 'tool'
    tool_name       VARCHAR2(80),
    tool_input      CLOB,
    result_status   VARCHAR2(8),                        -- 'ok' | 'error'
    result_summary  CLOB,                               -- truncated tool output / text
    started_at      VARCHAR2(50)  NOT NULL,
    ended_at        VARCHAR2(50),
    error_msg       VARCHAR2(2000),
    CONSTRAINT pk_apag_step PRIMARY KEY (step_id)
);
CREATE INDEX idx_apag_step_req ON CC_CONVERSION.APAG_TURN_STEP(request_id);
```

`messages_json` is large (it is the context) — a CLOB handles it.

### Retention — last 3 turns per session

To keep the log tables from bloating, **only the 3 most-recent turns' rows are retained per session**; older rows are removed. A "turn" = one `request_id`. Pruning happens at two points:

1. **Inline, on each new turn:** when a session starts a new turn, delete its `APAG_TURN_STEP` / `APAG_TURN_CHECKPOINT` rows whose `request_id` is not among the 3 most-recent for that session:
   ```sql
   DELETE FROM CC_CONVERSION.APAG_TURN_STEP s
   WHERE s.session_id = :sid
     AND s.request_id NOT IN (
       SELECT request_id FROM (
         SELECT request_id FROM CC_CONVERSION.APAG_TURN_CHECKPOINT
         WHERE session_id = :sid ORDER BY created_at DESC FETCH FIRST 3 ROWS ONLY));
   -- (same shape for APAG_TURN_CHECKPOINT)
   ```
2. **Sweeper backstop:** the existing session-files sweeper also reconciles these tables against `APAG_SESSIONS` (drop rows for deleted sessions) and enforces the 3-turn cap, catching anything the inline prune missed (e.g. a crash mid-turn).

A `DONE` checkpoint is cleared as soon as its turn succeeds, so in practice a session holds at most ~3 step-sets plus one live checkpoint.

*(Paired apply/rollback DDL lives in `ddl/` and goes through the backend-change gate before anything is created.)*

## 4. Write path — checkpoint after each round

Add two callbacks to `stream_response` in [agent.py](../src/agent.py), invoked from the loop:

- `on_step(round_no, kind, tool_name, tool_input, result_status, result_summary, error)` — called per LLM step and per tool dispatch (there is already a natural place at [agent.py:226-244](../src/agent.py#L226)). Worker `INSERT`s an `APAG_TURN_STEP` row. This is the fine-grained action log.
- `on_checkpoint(round_no, messages, accumulated_text, tokens_in, tokens_out)` — called right after the clean boundary at [agent.py:248](../src/agent.py#L248). Worker `MERGE`s the single `APAG_TURN_CHECKPOINT` row (`status='OPEN'`).

Both run via `asyncio.to_thread` (like the existing `_write_stream`) so they never block the stream. Cost: one small upsert + one insert per tool round — negligible next to the model call.

## 5. Failure path — forensics in the DB (not scratch)

When the worker aborts a turn (stall watchdog, `APIError`, not a user cancel), before marking the queue row `ERROR`, everything needed is **already in the DB**:

1. Set `APAG_TURN_CHECKPOINT.status = 'RESUMABLE'`.
2. Write the failure detail onto the queue row (small JSON in a new `ERROR_DETAIL` field, or reuse `error_msg` + `stream_tools`): `last_action`, `failed_action`, `phase`, `round_no`, `reason`. This is what the error bubble reads (§7).

**No file is written to `scratch/` for the log.** The forensic breakdown is **derived on demand** from `APAG_TURN_STEP` (every tool input/output) + the checkpoint + the error — e.g. a `GET /api/chat/<rid>/report` / debug view that renders:

```
Turn <rid> · session <sid> · failed <ts> · phase <after tool_result|mid-text> · rounds <N>
Goal:          <user message>
Accomplished:  [ok]  query_sql — Checking owner in all_source → 42 rows
               [ok]  describe_table — CC_CNV_MAPPING_HEADER_TBL → 18 cols
               [err] query_sql — Reading v$parameter → ORA-…
Next intended: <last assistant text>
Failed:        <reason, e.g. "no model token for 300s in LLM phase">
Resume:        checkpoint at round N; auto-resume <used|available>; retry continues from round N
```

`scratch/` stays reserved for the **agent's own artifacts**: if mid-turn it wants to persist data, a script, or extracted code so it isn't lost, it writes there via the file tools (unchanged). Those are working output, not the turn log.

The report needs no extra model call — it is pure projection of the logged rows, and (per §3 retention) it's available for the **last 3 turns** of each session.

## 6. Resume path — auto-resume once, then manual

**Retry means *resume*, not *resend*.** It is not "re-send the last prompt." It means: acknowledge the user's original goal, make the agent aware of *which actions already succeeded* and *which specific action failed*, and let it continue from there — potentially trying a **different approach** for the failed step rather than blindly repeating it.

`stream_response` gains `resume_messages` and `resume_text` params. When present, it **seeds** `messages = resume_messages` and `accumulated_text = resume_text` instead of rebuilding from history+message, then enters the loop unchanged. The next model call continues from the last `tool_result`.

**Resume orientation note.** So the model is *explicitly* oriented (not just implicitly via the message array), we append one short system-role note to the seed before re-entering the loop:

```
[RESUMING a turn that was interrupted. Original goal: "<user message>".
 Completed successfully: rounds 1..N (their tool results are already above — do NOT repeat them).
 The turn stopped at: <failed action> — <reason, e.g. "no model response for 300s" | "ORA-00942">.
 Continue from exactly here. If that step keeps failing, try a different approach or explain what's blocking.]
```

This turns a blind replay into an *informed* continuation: the agent knows the target, what's done, what broke, and that it may adapt.

Flow:

1. **Auto-resume (once).** On failure, the server checks: is there a `RESUMABLE` checkpoint with `auto_resumed='N'`? If yes → set `auto_resumed='Y'`, re-process the *same* request with the seed. The browser shows a quiet **"Resuming…"** state, not an error.
2. **Manual resume.** If the auto-resume also fails (or the model can't get past the failing step), surface the error + the styled **Retry** button. Retry calls a `POST /api/chat/<rid>/resume` that re-processes from the checkpoint again (manual resumes are unlimited).
3. **Success** at any point → checkpoint `status='DONE'` (then purged); the turn's assistant message is written to `APAG_TURNS` as normal; `.turns/<rid>/` may be kept for audit or cleaned.

This also *upgrades today's "the server restarted, please resend"* case: because the checkpoint is in the DB, a turn interrupted by a restart is `RESUMABLE` and picks up where it left off.

## 7. UI (chat.js) — show *what* failed, right in the error bubble

Today the bubble says only "Error: Processing failed." Users get no context. The failure payload (surfaced through `APAG_CHAT_QUEUE.error_msg` + a small JSON blob the worker writes, e.g. `STREAM_TOOLS`/a new `ERROR_DETAIL` field) carries:

- `last_action` — the last step that **succeeded** (e.g. `"[describe_table] CC_CNV_MAPPING_HEADER_TBL"`),
- `failed_action` — what it was doing when it died (a tool name for a tool error, or `"waiting for the model's next step"` for a stall),
- `phase` — `after tool_result` / `mid-text`, `round_no`, and the raw `reason`.

The error bubble then renders something users can actually read:

```
⚠  Stopped while: inspecting table CC_CNV_MAPPING_RULES_TBL  (step 7)
    Reason: the model went quiet for 300s.
    ✓ 6 earlier steps completed.                       [ ↻ Resume from step 7 ]
```
or for a tool error:
```
⚠  The step “[query_sql] Reading v$parameter” failed — ORA-00942.
    ✓ 6 earlier steps completed.                       [ ↻ Resume from step 7 ]
```

- The three poll states drive it: `resuming` → "Resuming… (continuing from step N)"; `error_resumable` → the block above; `error_final` → same block, Retry still available (manual resumes are unlimited).
- **Retry no longer calls `startTurn`** — it hits `POST /api/chat/<rid>/resume`. The button label reads **"Resume from step N."**
- After a resumed turn finishes, a subtle "↻ resumed" chip marks it as continued rather than restarted.
- The styled `.apag-retry-btn` (shipped in v23) is reused; the extra context lines sit above it inside the same error bubble.
- **In-place, no page reload.** The button must be `type="button"` (shipped in v24) — inside APEX's `<form>` a bare `<button>` defaults to `type="submit"` and reloads the page. Resume re-triggers the agent on the same unrefreshed page via an async call to `/api/chat/<rid>/resume`; the UI just swaps the error bubble for a "Resuming…" state.

All of this data already exists in the action log (`APAG_TURN_STEP`) and the worker's stall log (which already records `phase after <last_ev>`) — surfacing it is plumbing the last-good + failed step into the error payload, no new model calls.

## 8. Edge cases & limits (honest)

- **One round re-runs.** Resume restarts from the last *completed* round; a tool mid-flight when it died is re-run. Safe because all tools are read-only. (If write tools are ever added, resume must gate them by idempotency.)
- **Deterministic failures.** If the model keeps hitting the same wall (e.g. a persistent 429 on the next step), auto-resume + retry preserve progress but can't manufacture capacity. Pairs with the reliability work already done (watchdog 300s, `max_retries=4`).
- **Checkpoint size.** `messages_json` grows with the turn — inherent to holding context. CLOB is fine; cleared on success.
- **Concurrency.** Guard resume with the same atomic claim the queue already uses, plus the checkpoint `status`, so a double-click or a fallback sweeper can't run two resumes at once.
- **Cancellation.** The existing cancel flag path is unchanged; a cancelled turn is not `RESUMABLE`.
- **Cleanup.** Clear `DONE` checkpoints inline; a sweeper purges `RESUMABLE`/`OPEN` rows older than N hours and their `.turns/` folders, reconciled against `APAG_SESSIONS` like the current orphan/session sweepers.

## 9. Suggested build order (when we proceed)

1. **Forensics first (no schema-critical path):** `APAG_TURN_STEP` + the `on_step` callback + `report.md`/`steps.json` on failure. Immediately useful, low risk, and proves the per-action log.
2. **Checkpoint + manual resume:** `APAG_TURN_CHECKPOINT` + `on_checkpoint` + `resume_*` seed in `stream_response` + `/api/chat/<rid>/resume` + Retry-resumes in chat.js.
3. **Auto-resume-once + UI polish + sweeper cleanup.**

Each phase is independently shippable and reversible.

## 10. Open questions

- Retain `.turns/<rid>/` after a successful resume (audit trail) or delete? (Lean: keep for 24h, then sweep.)
- Cap on total resumes per turn to avoid loops on a hard-failing step? (Suggest: unlimited manual, but the UI notes repeated failures.)
- Should the action log also capture the model's *reasoning* text per round, or only tool I/O + final text? (More detail vs. store size.)
