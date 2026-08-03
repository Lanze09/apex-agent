# Apex Agent — System Design Document

**Version:** 1.1.1  
**Last Updated:** August 3, 2026  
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
| **Self-healing availability** | The system must recover from transient failures (backend crashes, network blips) without requiring human intervention during the workday. |

### 1.2 Non-Functional Requirements

#### Performance

| Metric | Target | Notes |
|---|---|---|
| Time to first streamed token | < 3 seconds (P90) | Dominated by Claude API cold-start |
| Streaming throughput | >= 20 tokens/second visible | Dependent on Claude API rate |
| Request pickup latency | < 200ms | Gateway relay triggers in-server processing directly (no poll-to-claim hop) |
| Session load time | < 1 second | Single SELECT on indexed session_id |
| Context donut refresh | < 500ms | Simple SUM query |

#### Reliability

| Metric | Target |
|---|---|
| API server uptime | > 99.5% during business hours (supervisor restart + in-server sweepers) |
| Request loss rate | < 0.1% (streaming buffer is durable in ADB; orphan/stall sweepers reclaim stuck rows) |
| Data durability | 100% (Oracle ADB with automatic backups) |

#### Scalability

| Metric | Current Target |
|---|---|
| Concurrent Claude calls | Up to 8 (`MAX_CONCURRENT` global semaphore), max 2 in-flight per user (`PER_USER_MAX`) |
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
| Mutation safety | Read-only against the DB & APEX via chat; any workspace change goes through the working-copy workflow out-of-band |
| File writes sandboxed | Agent file operations confined to `work-area/sessions/<session_id>/` via `_safe_path` traversal guard; no cross-session access |
| Untrusted file content | Office/text file content wrapped with explicit boundary before Claude sees it |

---

## 2. Key Design Decisions

### 2.1 Decision: In-Server API Processing Behind a Same-Origin Gateway Relay

**What:** The browser never calls the Python backend directly. The APEX UI invokes same-origin APEX On Demand Ajax processes, which relay each request server-side to the Python API server through the OCI API Gateway. The API server (`server.py`, a Quart/Hypercorn async app on port 5007) runs the agentic pipeline **in-process** — there is no longer a standalone polling worker. `APAG_CHAT_QUEUE` remains, but only as the internal streaming buffer the server writes response chunks into; the browser polls those chunks through APEX and never queries the DB directly.

**Alternatives Considered:**
1. Direct HTTP call from browser JavaScript to the Python backend
2. Standalone `worker.py` polling daemon claiming request rows from `APAG_CHAT_QUEUE` (the previous design)
3. Oracle Advanced Queuing (AQ)
4. Redis-based message queue

**Why the Gateway Relay + In-Server Processing Won:**

The hard constraint is the APEX domain's global Content-Security-Policy (`default-src 'self'`): the browser **cannot** open a cross-origin connection to the Python backend at all. Every request therefore originates from a same-origin APEX On Demand process, which relays it server-side with `apex_web_service.make_rest_request` to the OCI API Gateway — a server-to-server call, to which the browser CSP does not apply. The gateway forwards to the API server, which processes the request inline and streams the answer back.

Folding processing into the API server (retiring the standalone `worker.py` daemon) removed the poll-to-claim hop and its 500ms latency, simplified deployment (one process, not a worker + watchdog pair), and let request handling share the server's connection pool and in-memory state directly. `APAG_CHAT_QUEUE` is kept as a durable, ADB-backed streaming buffer so the browser's incremental polling stays entirely inside the APEX authentication boundary. The AI engine is Claude (`claude-opus-4-7`), reached from the API server.

Oracle Advanced Queuing (AQ) and Redis were rejected for the same reasons as before: AQ adds queue-administration overhead with no advantage over a simple indexed table, and Redis would add infrastructure without solving the CSP constraint that actually shapes the design.

**Concurrency and Safety Nets:**

- **Global cap** — an `asyncio.Semaphore(MAX_CONCURRENT = 8)` bounds simultaneous Claude API calls across all users.
- **Per-user fairness** — a `PER_USER_MAX = 2` per-user semaphore stops any single user from monopolising the global slots.
- **DB pool** — the API server uses a `python-oracledb` connection pool (min 1, max 5) for its database work.
- **In-server sweepers** replace the old external watchdog + hourly SQL cleanup: an **orphan sweeper** (picks up requests the server never claimed), a **stall sweeper** (resets rows stuck in `PROCESSING`), a **startup orphan reset** (on boot, every `PROCESSING` row is an orphan and is failed cleanly), and a **session-files sweeper** (removes work-area folders for deleted sessions).

**Trade-offs Accepted:**
- The gateway is now on the critical path — it must be reachable and its route/ACL correct (see [API_GATEWAY_MIGRATION.md](API_GATEWAY_MIGRATION.md)).
- Response streaming still writes a DB row per chunk to `APAG_CHAT_QUEUE` (acceptable at ADB I/O rates).
- In-process concurrency is bounded by `MAX_CONCURRENT`; sustained load beyond that queues behind the semaphore (see §7.1).

---

### 2.2 Decision: SSE Streaming via DB Sequence Numbers (Not WebSockets)

**What:** The browser polls the `APEX_CHAT_STREAM` APEX process every 500ms to retrieve new response tokens, using a `SEQUENCE_NUM` counter to track position.

**Alternatives Considered:**
1. WebSockets from browser to the Python backend
2. Server-Sent Events (SSE) from APEX engine
3. Long-poll (keep AJAX connection open until response is complete)

**Why Poll-via-DB Won:**

APEX 24.2 does not natively support WebSockets or SSE endpoints from PL/SQL processes. Implementing a direct WebSocket connection from the browser to the Python backend would bypass the APEX session authentication boundary, is blocked by the global CSP (`default-src 'self'`), would require CORS configuration and an exposed port, and add a second authentication mechanism (JWT or session token forwarding).

The DB-sequence polling approach:
- Stays entirely within the APEX authentication model
- Requires no browser-to-Python-backend connectivity (no firewall rules, no CORS)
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

**What:** The MCP server runs as a persistent SSE daemon at `127.0.0.1:8765`. The API server connects once at startup and maintains the connection for its lifetime.

**Alternatives Considered:**
1. Spawn a new MCP subprocess per request
2. HTTP REST API (one endpoint per tool)
3. Direct Python function calls (embed MCP logic in the API server)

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
- If the daemon crashes, the API server must reconnect (handled with retry logic)
- The persistent connection holds one Oracle session open indefinitely (negligible cost on ADB)

---

### 2.5 Decision: APEX On Demand Processes Over Direct REST Endpoints

**What:** All browser-to-backend communication goes through Oracle APEX On Demand PL/SQL processes, not a custom REST endpoint the browser calls itself. Those processes relay server-side to the Python API server via `apex_web_service.make_rest_request` through the OCI API Gateway.

**Alternatives Considered:**
1. APEX REST Data Services (ORDS endpoints)
2. Direct HTTP / `fetch` to the Python backend from browser JavaScript
3. APEX application items + server-side conditions (polling from APEX scheduled jobs)

**Why APEX Processes Won:**

The decisive constraint is the APEX domain's global Content-Security-Policy (`default-src 'self'`): browser JavaScript is forbidden from opening any cross-origin connection to the Python backend. The request therefore *has* to originate server-side. APEX On Demand processes are the native APEX mechanism for exactly this — server-side AJAX that then relays outward. They:
- Automatically validate the APEX session cookie on every call
- Have direct access to `APP_USER`, `APP_ID`, `APP_SESSION` built-in substitutions
- Are defined declaratively in the APEX builder (version-controlled with the app export)
- Can call the backend via `apex_web_service.make_rest_request` (server-to-server, so the browser CSP never applies) through the OCI API Gateway
- Require no browser-side CORS headers or exposed backend port

Direct HTTP to the Python backend from the browser is not merely inconvenient — it is blocked outright by the global CSP, and would additionally require a separate cross-origin authentication mechanism (the APEX session cookie is not usable cross-origin), CORS configuration, and a routable backend endpoint.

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

The token budget check is enforced server-side in the API server (`server.py`, sharing the pipeline logic in the `worker` module) before the Claude API call, using `APP_USER` as the key. The guard queries `APAG_TURNS` joined via `APAG_SESSIONS.USER_NAME`:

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

The default daily limit is controlled by `AGENT_DAILY_TOKEN_LIMIT` in `.env`. Setting it to `0` disables the check entirely (unlimited). For per-user overrides, a separate `APAG_USER_LIMITS` table can be deployed; the server-side `get_today_token_usage()` is the hook point for such checks.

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

Apex Agent handles files on two axes: **chat attachments** (images and documents a user attaches to a turn, sent to Claude as vision blocks or extracted text) and the **per-chat Files workspace** (a real, persisted folder tree the agent can create, generate into, and manage on the server filesystem). As of v1.1.1 the agent can *create* files — Accenture-branded `docx`, `pptx`, `xlsx`, `html`, `md`, `csv`, and `txt` — via `generate_document`, and manage them through a sandboxed file-system API. New module: `src/file_tools.py`.

### 5.1 Per-Chat Workspace and Sandboxing

Every chat session gets an isolated workspace on the server filesystem:

```
work-area/sessions/<session_id>/
    generated/   — documents the agent produced (docx, pptx, xlsx, html, md, csv, txt)
    scratch/     — intermediate files during multi-step tasks
    input/       — user-uploaded attachments, mirrored here
```

| Property | Implementation |
|---|---|
| Root | `WORK_AREA_ROOT/sessions/<session_id>/` |
| Sandbox guard | `_safe_path()` resolves every path and rejects anything that escapes the session root (path-traversal `../` blocked at the boundary) |
| Cross-session isolation | A path is always resolved *under the caller's own* `<session_id>`; one chat cannot read or write another chat's files |
| Lazy creation | The root and its `generated/`, `scratch/`, `input/` subfolders are materialised only on first write (`create=True`); pure reads never create anything |
| Filename safety | Filenames are sanitised to a URL-safe form before use |
| Document safety | All text placed into generated Office documents is XML-sanitised (`_xml_safe`), so stray control characters or malformed markup cannot corrupt the resulting file |

### 5.2 Files Are Persisted Per Session

*(This supersedes the previous "Why Files Are Not Fully Persisted" section — as of v1.1.1 files **are** persisted, per chat.)*

Generated files and uploaded attachments now **persist** on the server filesystem under `work-area/sessions/<session_id>/` for the life of the chat. They are not transient scratch: the agent can list them, re-read them, rename / move / copy them, and hand back download links across turns.

**Cascade delete:** when a chat is deleted, its entire `work-area/sessions/<session_id>/` folder is purged (`purge_session_files`), and a background **session-files sweeper** removes any workspace folder whose session no longer exists — so file lifetime is bounded by chat lifetime, with no orphaned data left behind.

What is *not* persisted the same way is the **conversational re-send** of large attachments. As before, to protect the context window, historical images/files are not re-sent to Claude verbatim on every session reload: images under ~1 MB base64 stay inline in the turn's `CONTENT` column with a `[image:data:...]` prefix (visible in the chat UI on reload), while larger images and other file types record the filename only (e.g., `[file: report.xlsx]`). The change in v1.1.1 is that the *bytes* still live in the workspace `input/` folder, so an attachment can be re-opened on demand rather than being lost after processing.

### 5.3 File-System API and Relay

The API server exposes a REST surface for the workspace, reached from the browser through same-origin APEX relay processes (never called cross-origin — the global CSP forbids it):

| API endpoint | Purpose |
|---|---|
| `GET /api/fs/<sid>/list` | List the workspace tree |
| `POST /api/fs/<sid>/mkdir` | Create a folder |
| `POST /api/fs/<sid>/rename` | Rename a file / folder |
| `POST /api/fs/<sid>/move` | Move a file / folder |
| `POST /api/fs/<sid>/copy` | Copy a file / folder |
| `POST /api/fs/<sid>/delete` | Delete a file / folder |
| `POST /api/fs/<sid>/upload` | Upload an attachment (type / size validated) |
| `POST /api/fs/<sid>/purge` | Purge the whole workspace |
| `GET /api/files/<sid>/<path>` | Download a file (relayed server-side) |

APEX relay processes: `APEX_FS` (fs operations), `APEX_FS_DOWNLOAD` (download relay), and `APEX_FS_UPLOAD` (upload relay). Uploads are validated (type and size) before they land; downloads are streamed server-side; and a client guard returns a clean "file not found" error instead of serving a corrupt / empty download when a path is missing.

### 5.4 Design Constraints (Attachments)

| Constraint | Value | Reason |
|---|---|---|
| Max file size | 15 MB | Browser memory and BLOB write performance |
| Max image dimension | 1568px | Anthropic API vision optimum |
| Max extracted text | 200,000 chars | Protect context window from oversized documents |
| Attachment transport | `APAG_CHAT_FILES` (BLOB, per-file rows) during processing, mirrored to workspace `input/` for persistence | Durable per-chat retention |
| Multi-file support | Yes | Multiple files per request |
| Context re-send | Images ≤1 MB base64 inline in turn content; larger files / other types record filename only | Prevents context bloat on session reload |

### 5.5 Branded Document Generation

`generate_document` produces Accenture-branded output using the corporate palette (primary `#A100FF`, dark `#460073`, mid `#7500C0`, light background `#F7F0FF`, text `#1A1A1A`). Documents are written into the session's `generated/` folder (created lazily). Every heading, table cell, and body run is passed through `_xml_safe` first, so control characters or malformed markup cannot corrupt the resulting Office file. Supported formats: `docx`, `pptx`, `xlsx`, `html`, `md`, `csv`, `txt`.

### 5.6 Client-Side Resize Rationale

The 1568px max dimension is the Anthropic API's recommended optimum: larger images are downscaled server-side anyway, so sending them wastes tokens and bandwidth. Performing the resize in the browser:
- Reduces the payload to the submit process (smaller base64 in the POST body)
- Reduces the CLOB size written to `APAG_CHAT_QUEUE`
- Reduces the vision block size in the Claude API call, saving input tokens

---

## 6. Fault Tolerance Design

### 6.1 Backend Self-Healing (supervisor + in-server sweepers)

The API server is supervised by a restart loop that relaunches it on any non-zero exit and stops on a clean exit:

```bash
MAX_RESTARTS=10
COOLDOWN_SECONDS=5

restarts=0
while [ $restarts -lt $MAX_RESTARTS ]; do
    python3 src/server.py        # API server (Quart/Hypercorn)
    exit_code=$?

    if [ $exit_code -eq 0 ]; then
        # Clean shutdown (SIGTERM), don't restart
        exit 0
    fi

    restarts=$((restarts + 1))
    log "API server exited with code $exit_code. Restart $restarts/$MAX_RESTARTS in ${COOLDOWN_SECONDS}s"
    sleep $COOLDOWN_SECONDS
done

log "CRITICAL: API server exceeded max restarts. Manual intervention required."
exit 1
```

The 5-second cooldown prevents a tight crash loop from hammering the database or the Claude API rate limit. Beyond the process supervisor, the primary self-heal now happens **inside** the running server via background sweepers (see §6.2) — there is no separate polling worker to keep alive.

### 6.2 In-Server Orphan & Stall Recovery

Because processing is in-process, a crash or hang can leave a request row in `STATUS='PROCESSING'`. Three in-server safety nets reclaim these without external intervention:

- **Startup orphan reset** — on boot, no request tasks are running yet, so *every* `PROCESSING` row is by definition an orphan and is failed cleanly (`ERROR`) before the server starts accepting new work.
- **Orphan sweeper** — a background task that picks up request rows the server never claimed (e.g., inserted while the server was down) and processes or fails them.
- **Stall sweeper** — a background task that resets rows stuck in `PROCESSING` past a threshold, marking them so the user gets a clean "response stalled, please try again" rather than a hung stream.

Illustrative sweep for stale rows:
```sql
UPDATE apag_chat_queue
SET    status = 'ERROR',
       response = 'The response stalled and was stopped. Please try again.'
WHERE  status = 'PROCESSING'
AND    created_at < SYSTIMESTAMP - INTERVAL '5' MINUTE
```

A **session-files sweeper** runs alongside these, removing `work-area/sessions/<session_id>/` folders whose session no longer exists (see §5.2). Together these prevent ghost rows and orphaned files from accumulating.

### 6.3 Request Retry Logic

The server's request pipeline wraps each request with a fixed retry policy:

| Attempt | Wait Before Retry |
|---|---|
| 1 (first try) | — |
| 2 | 4 seconds |
| 3 (final) | 4 seconds |

After 3 failures (`MAX_RETRIES = 2`), the row is set to `ERROR` and the server moves on. Between attempts, the row is reset to `PENDING` so the retry sees a clean starting state. This retry layer covers transient errors at any level (Claude API, Oracle DB, MCP daemon).

### 6.4 Database Connection Resilience

The API server uses `python-oracledb` with a connection pool:
- Pool min size: 1, max size: 5
- `ping_interval`: 60 seconds (background keepalive)
- On connection error during a query: the server retries with exponential backoff up to 3 times before marking the request row as ERROR and continuing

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

The current single-API-server architecture handles active users adequately: in-process concurrency is capped by `MAX_CONCURRENT = 8` simultaneous Claude calls, with `PER_USER_MAX = 2` ensuring one user cannot starve the others. Work beyond the cap queues behind the semaphore (each turn takes 3–10 seconds), which is acceptable for an async AI tool.

For sustained load beyond a single instance, the scaling path is:

1. **Multiple API-server instances** — the request rows in `APAG_CHAT_QUEUE` can be claimed with `FOR UPDATE SKIP LOCKED`, so additional server instances can share the load; the orphan/stall sweepers already tolerate multiple claimants
2. **Larger connection pool** — the API server's `python-oracledb` pool (min 1, max 5) can be widened per instance as needed
3. **Load-balanced instances** — front the API servers with the OCI API Gateway / a load balancer; optionally pin requests with a `SERVER_ID` column for session affinity

### 7.2 Redis Queue Replacement

If Oracle ADB I/O becomes a bottleneck (> 1,000 queue UPDATEs per minute from streaming), replace `APAG_CHAT_QUEUE` with Redis Streams:
- Sub-millisecond write latency vs ~5ms for Oracle
- Native stream consumer groups (replaces `FOR UPDATE SKIP LOCKED`)
- Built-in TTL for automatic queue row expiry

The `APAG_TURNS` and `APAG_SESSIONS` tables remain in Oracle ADB — only the transient queue moves to Redis.

### 7.3 WebSocket Upgrade

Replace the 500ms poll with a WebSocket connection from the browser to a lightweight WS relay (e.g., a Python `websockets` server on port 8767):
- The API server writes to the Oracle streaming buffer AND pushes to the WS relay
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
- Structured JSON logging (replace plain-text `server.log`)
- Per-request latency metrics (gateway relay, in-server processing, Claude API, MCP calls)
- Daily token usage dashboard (APEX report on `APAG_TURNS` aggregates)
- Alert on API-server restart count > 3 in any 10-minute window
- Alert on Claude API error rate > 5% over 5 minutes

---

*End of System Design Document*
