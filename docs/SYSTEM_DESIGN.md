# Apex Agent — System Design Document

**Version:** 1.0.1  
**Last Updated:** July 30, 2026  
**Maintained by:** Lanze Avellanoza, Accenture  

---

## Table of Contents

1. [Design Goals and Non-Functional Requirements](#1-design-goals-and-non-functional-requirements)
2. [Key Design Decisions](#2-key-design-decisions)
3. [Token Management Design](#3-token-management-design)
4. [Session Storage Design](#4-session-storage-design)
5. [File Handling Design](#5-file-handling-design)
6. [Fault Tolerance Design](#6-fault-tolerance-design)
7. [Future Considerations](#7-future-considerations)

---

## 1. Design Goals and Non-Functional Requirements

### 1.1 Primary Design Goals

| Goal | Rationale |
|---|---|
| **Zero-friction APEX integration** | Developers should not need to leave APEX or install anything. The chat UI must be a native APEX page. |
| **Live tool access** | Claude must be able to call real APEX operations (read metadata, inspect apps) mid-conversation without requiring copy-paste of data by the user. |
| **Safe-by-default mutations** | Any write operation to an APEX application must go through a working-copy workflow with explicit approval before production impact. |
| **Multi-user isolation** | Multiple developers must be able to use the system simultaneously without interfering with each other's conversations or token budgets. |
| **Self-healing availability** | The system must recover from transient failures (worker crashes, network blips) without requiring human intervention during the workday. |

### 1.2 Non-Functional Requirements

#### Performance

| Metric | Target | Notes |
|---|---|---|
| Time to first streamed token | < 3 seconds (P90) | Dominated by Claude API cold-start |
| Streaming throughput | >= 20 tokens/second visible | Dependent on Claude API rate |
| Queue claim latency | < 600ms | Poll interval (500ms) + DB overhead |
| Session load time | < 1 second | Single SELECT on indexed session_id |
| Context donut refresh | < 500ms | Simple SUM query |

#### Reliability

| Metric | Target |
|---|---|
| Worker uptime | > 99.5% during business hours (watchdog-assisted) |
| Request loss rate | < 0.1% (queue is durable in ADB) |
| Data durability | 100% (Oracle ADB with automatic backups) |

#### Scalability

| Metric | Current Target |
|---|---|
| Concurrent users | Up to 10 (single worker) |
| Sessions per user | Unlimited (storage only) |
| Daily token budget | 1,000,000 tokens/user/day (configurable) |
| Max context per session | 200,000 tokens (model limit) |

#### Security

| Requirement | Implementation |
|---|---|
| Authentication | APEX session cookie |
| Authorization | `APP_USER` enforced in all PL/SQL |
| Credential isolation | `.env` file, gitignored |
| API key never in browser | No key exposure; all AI calls from server side |
| Mutation safety | Working-copy workflow |
| Untrusted file content | Office/text file content wrapped with explicit boundary before Claude sees it |

---

## 2. Key Design Decisions

### 2.1 Decision: Queue-Based Decoupling (Oracle DB as Message Bus)

**What:** The APEX UI does not make HTTP calls directly to the Python worker. Instead, it writes a request row to `APAG_CHAT_QUEUE` and polls for the response.

**Alternatives Considered:**
1. Direct HTTP call from APEX to `http://127.0.0.1:8766`
2. Oracle Advanced Queuing (AQ)
3. Redis-based message queue

**Why Queue-Based Won:**

The core constraint is that APEX processes run inside the Oracle APEX Engine (PL/SQL on the DB server), not in the browser. APEX On Demand processes cannot make outbound HTTP calls in the standard APEX SaaS/ADB configuration — they can only execute SQL and PL/SQL and return JSON.

Using the Oracle DB as a queue table:
- Requires no additional infrastructure (no Redis, no separate queue service)
- Inherits Oracle ADB durability, backup, and replication
- Keeps all authentication within the APEX boundary (only authenticated users can insert rows)
- Allows the Python worker to be completely decoupled — it can be restarted, replaced, or scaled without touching APEX

Oracle Advanced Queuing (AQ) was considered but rejected because AQ is more complex to operate (requires queue administration, dequeue privileges) and offers no meaningful advantage over a simple table with `FOR UPDATE SKIP LOCKED` for this use case.

**Trade-offs Accepted:**
- 500ms polling latency before the worker picks up a request
- Additional DB load from polling (mitigated by a short, indexed query)
- Response streaming requires a DB write on every chunk (acceptable with Oracle ADB's I/O performance)

---

### 2.2 Decision: SSE Streaming via DB Sequence Numbers (Not WebSockets)

**What:** The browser polls the `APEX_CHAT_STREAM` APEX process every 500ms to retrieve new response tokens, using a `SEQUENCE_NUM` counter to track position.

**Alternatives Considered:**
1. WebSockets from browser to Python worker
2. Server-Sent Events (SSE) from APEX engine
3. Long-poll (keep AJAX connection open until response is complete)

**Why Poll-via-DB Won:**

APEX 24.2 does not natively support WebSockets or SSE endpoints from PL/SQL processes. Implementing a direct WebSocket connection from the browser to the Python worker would bypass the APEX session authentication boundary, require CORS configuration and an exposed port, and add a second authentication mechanism (JWT or session token forwarding).

The DB-sequence polling approach:
- Stays entirely within the APEX authentication model
- Requires no browser-to-Python-worker connectivity (no firewall rules, no CORS)
- The 500ms poll interval is imperceptible for streamed text (users see tokens appear every 500ms at worst, faster on average as multiple chunks accumulate between polls)
- The `SEQUENCE_NUM` increment acts as a lightweight change-detection signal — if `SEQUENCE_NUM` has not changed since the last poll, the APEX process returns an empty delta immediately, keeping response payloads tiny

**Trade-offs Accepted:**
- 500ms jitter in token delivery (acceptable for a developer tool)
- Each poll is a separate HTTPS request (mitigated by APEX's connection keep-alive)
- DB write amplification: one UPDATE per ~50 chars of response (acceptable at ADB I/O rates)

---

### 2.3 Decision: Session Compaction (Summarise, Not Truncate)

**What:** When a session approaches the 200K context window limit, the system produces an AI-generated summary of the conversation and replaces the turn history with that summary.

**Alternatives Considered:**
1. Truncate old turns (drop the oldest N turns)
2. Sliding window (always send only the last K turns)
3. Summarise (current choice)
4. Raise an error and ask the user to start a new session

**Why Summarise Won:**

The critical failure mode of a developer tool is losing context about decisions already made. If a user has spent an hour building an APEX feature with Claude, and the system truncates the first 30 turns, Claude loses awareness of:
- The schema design agreed earlier
- The naming conventions established for this feature
- The bugs already fixed and their root causes
- The rationale for choosing one approach over another

A summarisation approach preserves the semantic content of the conversation (the facts, decisions, code snippets, and context) while dramatically reducing token count. A 10,000-token conversation typically compresses to a 500–1,000 token summary with minimal information loss.

**Trade-offs Accepted:**
- Compaction requires an additional Claude API call (the summarisation call), adding latency
- The summary is lossy — exact wording, formatting, and low-value pleasantries are lost
- There is a brief interruption in the streaming flow when auto-compact triggers mid-conversation
- Cost: the compaction call consumes tokens (charged against the daily budget)

---

### 2.4 Decision: MCP Over Long-Lived SSE Daemon (Not Per-Request Subprocess)

**What:** The MCP server runs as a persistent SSE daemon at `127.0.0.1:8765`. The worker connects once at startup and maintains the connection for its lifetime.

**Alternatives Considered:**
1. Spawn a new MCP subprocess per request
2. HTTP REST API (one endpoint per tool)
3. Direct Python function calls (embed MCP logic in the worker)

**Why Long-Lived Daemon Won:**

Each MCP connection to Oracle ADB involves:
- A TLS handshake with the wallet
- An Oracle session establishment (potentially 100–500ms)
- APEX workspace authentication
- Pre-loading of metadata caches (table lists, app metadata)

Spawning a new process per request would add 500ms–2s of overhead before the first tool call — completely unacceptable for an interactive tool. The long-lived daemon amortises this startup cost across all tool calls.

The daemon also maintains internal caches (e.g., APEX app metadata, table column lists) that survive across calls within a session, further reducing per-call latency.

The MCP protocol (SSE-based tool invocation) is the industry standard for AI tool servers. Using it rather than a bespoke HTTP API makes the server compatible with any MCP-aware AI client in the future.

**Trade-offs Accepted:**
- Code changes to `apex_mcp/*.py` require a daemon restart (the daemon won't hot-reload)
- If the daemon crashes, the worker must reconnect (handled with retry logic)
- The persistent connection holds one Oracle session open indefinitely (negligible cost on ADB)

---

### 2.5 Decision: APEX On Demand Processes Over Direct REST Endpoints

**What:** All browser-to-backend communication goes through Oracle APEX On Demand PL/SQL processes, not a custom REST endpoint on the Python worker.

**Alternatives Considered:**
1. APEX REST Data Services (ORDS endpoints)
2. Direct HTTP to Python worker from browser JavaScript
3. APEX application items + server-side conditions (polling from APEX scheduled jobs)

**Why APEX Processes Won:**

APEX On Demand processes are the native APEX mechanism for server-side AJAX. They:
- Automatically validate the APEX session cookie on every call
- Have direct access to `APP_USER`, `APP_ID`, `APP_SESSION` built-in substitutions
- Are defined declaratively in the APEX builder (version-controlled with the app export)
- Require no additional configuration, CORS headers, or firewall rules
- Can execute any PL/SQL, including complex multi-step transactions

Direct HTTP to the Python worker from the browser would require:
- Exposing the worker's port (8766) to the browser network
- A separate authentication mechanism (the APEX session cookie is not usable cross-origin)
- CORS configuration
- A public/routable IP address for the worker

ORDS was considered but rejected as overkill — ORDS adds a Java layer and requires its own configuration, offering no advantage over APEX On Demand processes for this use case.

---

## 3. Token Management Design

### 3.1 Dual-Meter Architecture

The system exposes two independent token metrics to the user:

| Meter | Measures | Limit | Display |
|---|---|---|---|
| Context donut | Tokens in the current session's context window | 200K (model hard limit) | Orange ring chart, top-right |
| Daily budget bar | Total tokens consumed today by this user | 1M/day (configurable) | Green horizontal bar |

These are distinct because a user with a long session can exhaust their context window without exhausting their daily budget, and vice versa.

### 3.2 Server-Side Budget Guard

The token budget check is enforced in the Python worker (`worker.py`) before the Claude API call, using `APP_USER` as the key. The guard queries `APAG_TURNS` joined via `APAG_SESSIONS.USER_NAME`:

```python
used = memory.get_today_token_usage(user_name)
if used >= settings.daily_token_limit:
    # reject with descriptive message; do not call Claude
```

The daily reset is midnight UTC (ISO date comparison on `SUBSTR(created_at, 1, 10)`).

### 3.3 Context Window Management

The compact threshold (`AGENT_COMPACT_THRESHOLD`, default 60,000) is checked against the `tokens_in` value of the most recent assistant turn in `APAG_TURNS`. This reflects the actual input tokens Claude received in the last call — a reliable signal that the context is growing.

History is also capped to the last 40 turns (`_HISTORY_CAP`) when loading context, preventing runaway context growth even without compaction.

The default `AGENT_MAX_TOKENS = 8192` leaves substantial headroom within Claude Opus 4.7's 200,000-token context window for most sessions.

### 3.4 User-Level Overrides

The default daily limit is controlled by `AGENT_DAILY_TOKEN_LIMIT` in `.env`. Setting it to `0` disables the check entirely (unlimited). For per-user overrides, a separate `APAG_USER_LIMITS` table can be deployed; the worker's `get_today_token_usage()` is the hook point for such checks.

---

## 4. Session Storage Design

### 4.1 Two-Tier Storage Model

| Tier | Storage | Contents | Lifetime |
|---|---|---|---|
| Client tier | Browser `localStorage` | Active session ID, context selector values | Until browser data is cleared |
| Server tier | Oracle ADB (`APAG_SESSIONS`, `APAG_TURNS`) | All sessions, all turns | Until user deletes session |

The client tier is a thin cache only. On page load, the stored `activeSessionId` is used to load the session from the server. If `localStorage` is cleared, the user simply sees the most recent session on next load (sidebar sorted by `LAST_ACTIVE_AT DESC`).

### 4.2 Session Lifecycle State Machine

```
                        ┌──────────────┐
                        │   CREATED    │
                        │ (first turn) │
                        └──────┬───────┘
                               │ turns accumulate
                               │
                        ┌──────▼───────┐
                        │    ACTIVE    │◄──── turns continue
                        │  (ongoing)   │
                        └──────┬───────┘
                               │
                    ┌──────────┴──────────┐
                    │                     │
             user compacts          auto-compact
                    │                     │
                    ▼                     ▼
             ┌─────────────────────────────────┐
             │           COMPACTED              │
             │ (compacted_at IS NOT NULL)       │
             │ turns continue after compact     │
             └────────────┬────────────────────┘
                          │
                          │ user clicks delete
                          ▼
                    ┌──────────┐
                    │ DELETED  │
                    │ (rows    │
                    │ removed) │
                    └──────────┘
```

A compacted session continues to accept new turns normally — compaction is not a terminal state.

### 4.3 Compact Status Signal

`APAG_SESSIONS.COMPACTED_AT` serves double duty:
- `NULL` → never compacted
- Non-null → compacted at least once; the UI shows the compact dot indicator (●)

A session that was compacted and then had new turns added is still considered "compacted" (the dot stays). This is intentional — it signals to the user that the full original history is not available, even if recent turns are intact.

---

## 5. File Handling Design

### 5.1 Design Constraints

| Constraint | Value | Reason |
|---|---|---|
| Max file size | 15 MB | Browser memory and BLOB write performance |
| Max image dimension | 1568px | Anthropic API vision optimum |
| Max extracted text | 200,000 chars | Protect context window from oversized documents |
| Storage location | `APAG_CHAT_FILES` (BLOB, per-file rows) | Transient — only needed during processing |
| Multi-file support | Yes | Multiple files per request via `APAG_CHAT_FILES` |
| Persistence | Images stored inline in turn content (≤1 MB base64); other files not re-sent on load | Prevents context bloat on session reload |

### 5.2 Why Files Are Not Fully Persisted

Files (especially images) are large. Storing base64-encoded file data in `APAG_TURNS` for every attachment would:
- Significantly inflate the turn table size
- Cause session load queries to return multi-megabyte CLOBs
- Bloat the context window on every turn load (historical image data adds tokens with no conversational benefit)

Images under ~1 MB base64 are stored inline in the turn's `CONTENT` column with a `[image:data:...]` prefix, so they are visible in the chat UI on reload. Larger images and all non-image files are stored only in `APAG_CHAT_FILES` during processing and are not re-sent to Claude on session reload — the turn content records the filename only (e.g., `[file: report.xlsx]`).

### 5.3 Client-Side Resize Rationale

The 1568px max dimension is the Anthropic API's recommended optimum: larger images are downscaled server-side anyway, so sending them wastes tokens and bandwidth. Performing the resize in the browser:
- Reduces the payload to `APEX_CHAT_SUBMIT` (smaller base64 in the POST body)
- Reduces the CLOB size in `APAG_CHAT_QUEUE`
- Reduces the vision block size in the Claude API call, saving input tokens

---

## 6. Fault Tolerance Design

### 6.1 Worker Self-Healing (watch-worker.sh)

The `watch-worker.sh` script wraps `worker.py` in a restart loop:

```bash
MAX_RESTARTS=10
COOLDOWN_SECONDS=5

restarts=0
while [ $restarts -lt $MAX_RESTARTS ]; do
    python3 worker.py
    exit_code=$?
    
    if [ $exit_code -eq 0 ]; then
        # Clean shutdown (SIGTERM), don't restart
        exit 0
    fi
    
    restarts=$((restarts + 1))
    log "Worker exited with code $exit_code. Restart $restarts/$MAX_RESTARTS in ${COOLDOWN_SECONDS}s"
    sleep $COOLDOWN_SECONDS
done

log "CRITICAL: Worker exceeded max restarts. Manual intervention required."
exit 1
```

The 5-second cooldown prevents a tight crash loop from hammering the database or the Claude API rate limit.

### 6.2 Queue Row Recovery

If the worker crashes while processing a queue row (between `STATUS='PROCESSING'` and `STATUS='DONE'`), the row is left in `STATUS='PROCESSING'` indefinitely. The JS `streamPoll()` will eventually time out (after ~60 seconds of no `SEQUENCE_NUM` change) and display an error to the user.

A recovery mechanism (run hourly or on worker startup) sweeps for stale `PROCESSING` rows:
```sql
UPDATE apag_chat_queue
SET    status = 'ERROR',
       response = 'Worker crashed during processing. Please resend your message.'
WHERE  status = 'PROCESSING'
AND    created_at < SYSTIMESTAMP - INTERVAL '5' MINUTE
```

This prevents ghost rows from blocking the queue.

### 6.3 Request Retry Logic

The worker's main loop wraps each queue row with a fixed retry policy:

| Attempt | Wait Before Retry |
|---|---|
| 1 (first try) | — |
| 2 | 4 seconds |
| 3 (final) | 4 seconds |

After 3 failures (`MAX_RETRIES = 2`), the row is set to `ERROR` and the worker moves on. Between attempts, the row is reset to `PENDING` so the retry sees a clean starting state. This retry layer covers transient errors at any level (Claude API, Oracle DB, MCP daemon).

### 6.4 Database Connection Resilience

The worker uses `python-oracledb` with a connection pool:
- Pool min size: 1, max size: 3
- `ping_interval`: 60 seconds (background keepalive)
- On connection error during a query: the worker retries with exponential backoff up to 3 times before marking the queue row as ERROR and continuing

### 6.5 JS Error Callbacks

The browser-side error handling covers:

| Condition | Handler | User Experience |
|---|---|---|
| `APEX_CHAT_SUBMIT` returns error | `send()` error branch | Red inline message; input re-enabled |
| Stream polls return `error: ...` | `streamPoll()` error branch | Red error bubble in chat area |
| 5+ polls with no `SEQUENCE_NUM` change | Timeout detection in `streamPoll()` | "Still processing..." spinner, then timeout error after 60s |
| Network error (fetch failed) | `catch` in `apex.server.process` | "Connection lost. Please refresh." toast |
| `done: true` with empty response | `finalizeStream()` empty check | Grey "No response received" message |

---

## 7. Future Considerations

### 7.1 Horizontal Scaling

The current single-worker architecture handles up to ~10 concurrent active users adequately (each user's turn takes 3–10 seconds; 10 users queued = max 100-second wait, which is acceptable for an async AI tool).

For > 20 concurrent users, the scaling path is:

1. **Multiple worker instances** — already enabled by `FOR UPDATE SKIP LOCKED` (no code changes needed)
2. **Oracle connection pool** — upgrade from a single connection to `python-oracledb.create_pool(min=2, max=10)`
3. **Load-balanced workers** — use a `WORKER_ID` column in `APAG_CHAT_QUEUE` to pin requests to specific workers (optional, for session affinity)

### 7.2 Redis Queue Replacement

If Oracle ADB I/O becomes a bottleneck (> 1,000 queue UPDATEs per minute from streaming), replace `APAG_CHAT_QUEUE` with Redis Streams:
- Sub-millisecond write latency vs ~5ms for Oracle
- Native stream consumer groups (replaces `FOR UPDATE SKIP LOCKED`)
- Built-in TTL for automatic queue row expiry

The `APAG_TURNS` and `APAG_SESSIONS` tables remain in Oracle ADB — only the transient queue moves to Redis.

### 7.3 WebSocket Upgrade

Replace the 500ms poll with a WebSocket connection from the browser to a lightweight WS relay (e.g., a Python `websockets` server on port 8767):
- The worker writes to the Oracle queue AND pushes to the WS relay
- The browser connects to the WS relay for instant token delivery
- Requires APEX page JS to manage the WS connection lifecycle (reconnect on page navigation)

The WS relay must handle APEX session validation — this is the main complexity.

### 7.4 Multi-Workspace Support

Currently the MCP server is configured for a single APEX workspace. For multi-tenant deployments:
- Add a `WORKSPACE_ID` parameter to all MCP tool calls
- The MCP server accepts workspace credentials at call time (passed as tool input, not from config)
- `APAG_SESSIONS` gains a `WORKSPACE_ID` column
- The APEX context selector adds a workspace picker

### 7.5 Vector Search for Long Sessions

For sessions with very long turn histories (pre-compaction), add embedding-based retrieval:
- Embed each turn with a small embedding model (Oracle AI Vector Search, or `text-embedding-3-small`)
- Store embeddings in a vector column on `APAG_TURNS`
- On each new message, retrieve the K most semantically relevant historical turns, rather than the last N chronological turns
- This would eliminate the need for compaction entirely for most sessions

### 7.6 Audit and Observability

Current gaps to address for production hardening:
- Structured JSON logging (replace plain-text `worker.log`)
- Per-request latency metrics (queue wait, worker processing, Claude API, MCP calls)
- Daily token usage dashboard (APEX report on `APAG_TURNS` aggregates)
- Alert on worker restart count > 3 in any 10-minute window
- Alert on Claude API error rate > 5% over 5 minutes

---

*End of System Design Document*
