# Apex Agent — Architecture Guide

**Version:** 1.0.1  
**Last Updated:** July 30, 2026  
**Maintained by:** Lanze Avellanoza, Accenture  

---

## Table of Contents

1. [Executive Summary](#1-executive-summary)
2. [Architecture Diagram](#2-architecture-diagram)
3. [Component Responsibilities](#3-component-responsibilities)
4. [Data Flow Description](#4-data-flow-description)
5. [MCP Server Role](#5-mcp-server-role)
6. [Session State Management](#6-session-state-management)
7. [Concurrency Model](#7-concurrency-model)
8. [Security Boundary Diagram](#8-security-boundary-diagram)
9. [Working-Copy Safety Pattern](#9-working-copy-safety-pattern)
10. [Scalability Considerations](#10-scalability-considerations)

---

## 1. Executive Summary

Apex Agent is architected as a **queue-decoupled, poll-streamed AI assistant** embedded within an Oracle APEX application. The fundamental design choice is to use the Oracle database as a message bus between the APEX frontend and the Python AI worker — rather than a direct HTTP connection — so that all browser-to-backend communication passes through the APEX authentication layer and the system inherits APEX's session management, user isolation, and audit capabilities for free.

The system has four primary components:

1. **APEX Chat UI** (App 500, Page 1) — the browser-resident interface; App 134 is its Working Copy ("AA -Debug and Enhancement"), used for development
2. **Python Worker** (`worker.py`) — the async AI orchestration process
3. **MCP Server** (`apex-mcp/`) — the APEX tool provider
4. **Oracle ADB** — the persistence and messaging layer

These components are deliberately loosely coupled: the APEX UI knows nothing about the Python worker's internals; the worker knows nothing about which browser session triggered a request; the MCP server is a stateless tool provider that any consumer could call.

---

## 2. Architecture Diagram

### 2.1 High-Level Component Diagram

```
┌─────────────────────────────────────────────────────────────────────┐
│                         BROWSER (Developer)                         │
│                                                                     │
│   ┌──────────────────────────────────────────────────────────────┐  │
│   │                  APEX Chat UI (App 500 / Page 1)             │  │
│   │                                                              │  │
│   │  Sidebar        Chat Area         Top Bar         Meters     │  │
│   │  (Sessions)     (Messages)        (Context)       (Tokens)   │  │
│   └──────────────────────────┬───────────────────────────────────┘  │
└─────────────────────────────-│--------------------------------------┘
                               │  HTTPS (APEX AJAX On Demand Processes)
                               │
┌──────────────────────────────▼───────────────────────────────────────┐
│                       ORACLE APEX ENGINE                              │
│                    (APEX 24.2, PL/SQL processes)                      │
│                                                                       │
│   APEX_CHAT_SUBMIT    APEX_CHAT_STREAM    APEX_SESSION_LOAD           │
│   APEX_SESSIONS_LIST  APEX_SESSION_COMPACT  APEX_USAGE_STATS          │
│   APEX_APPS_LIST      APEX_PAGES_LIST       APEX_SCHEMAS_LIST         │
└──────────────────────────────┬───────────────────────────────────────┘
                               │  SQL (OCI private link / TLS wallet)
                               │
┌──────────────────────────────▼───────────────────────────────────────┐
│               ORACLE AUTONOMOUS DATABASE (CC_CONVERSION)              │
│                                                                       │
│   APAG_CHAT_QUEUE    APAG_SESSIONS    APAG_TURNS                      │
│   APAG_USER_LIMITS   APAG_RESERVATIONS                                │
└───────────────┬──────────────────────────────────────────────────────┘
                │  SQL polling (python-oracledb thin, TLS wallet)
                │
┌───────────────▼──────────────────────────────────────────────────────┐
│                    PYTHON WORKER (worker.py, port 8766)               │
│                                                                       │
│   Queue Poller → Context Builder → Token Guard → Claude API Call      │
│          ↑                                              │             │
│   Response Writer ← Streaming Parser ←─────────────────┘             │
│          │                                                            │
│   MCP Tool Executor ←──────────────────────────────────────────────┐ │
└───────────────────────────────────────────────────────────┬────────│─┘
                                                            │        │
                        SSE (persistent connection)         │        │
                                                            ▼        │
┌───────────────────────────────────────────────────────────────────┐ │
│               MCP SERVER (apex-mcp, port 8765, SSE daemon)        │ │
│                                                                   │ │
│   80+ APEX Tools:                                                 │ │
│   get_page / list_regions / add_region / execute_sql / ...        │ │
└───────────────────────────────────────────────────────────────────┘ │
                               │  Oracle SQL (python-oracledb)         │
                               │  APEX REST (workspace API)            │
                               ▼                                       │
                    ORACLE APEX / ADB                                  │
                    (App Builder, WWV_FLOW_* tables)                   │
                                                                       │
─────────────────────────────────────────────────────────────────────-┘

                       ┌─────────────────────────────┐
                       │  AZURE AI FOUNDRY            │
                       │  Claude Opus 4.7             │
                       │  (HTTPS, Anthropic SDK)       │
                       └─────────────────────────────┘
                               ▲
                               │  HTTPS (outbound from worker / Quart server)
                               │
                    PYTHON WORKER (worker.py) / QUART SERVER (server.py)
```

### 2.2 Sequence Diagram — Standard Chat Turn

```
Browser          APEX Engine         Oracle DB          Worker          Claude API
   │                  │                  │                 │                │
   │── POST /apex ───►│                  │                 │                │
   │  (CHAT_SUBMIT)   │                  │                 │                │
   │                  │── INSERT ───────►│                 │                │
   │                  │  CHAT_QUEUE      │                 │                │
   │                  │  STATUS=PENDING  │                 │                │
   │◄─ request_id ────│                  │                 │                │
   │                  │                  │                 │                │
   │  [poll every 500ms]                 │                 │                │
   │── POST /apex ───►│                  │◄── SELECT ──────│                │
   │  (CHAT_STREAM)   │── SELECT ───────►│    (polling)    │                │
   │                  │  WHERE id=req    │                 │                │
   │◄─ {delta, seq} ──│                  │                 │                │
   │                  │                  │                 │                │
   │                  │                  │  [worker finds PENDING row]      │
   │                  │                  │── UPDATE ───────►                │
   │                  │                  │  STATUS=PROCESSING               │
   │                  │                  │                 │                │
   │                  │                  │                 │── messages ───►│
   │                  │                  │                 │   create()     │
   │                  │                  │                 │                │
   │                  │                  │                 │◄── stream ─────│
   │                  │                  │◄── UPDATE ──────│   (tokens)     │
   │                  │                  │  RESPONSE+=delta│                │
   │                  │                  │  SEQ_NUM+=1     │                │
   │                  │                  │                 │                │
   │── POST /apex ───►│                  │                 │                │
   │  (CHAT_STREAM)   │── SELECT ───────►│                 │                │
   │◄─ {delta, seq} ──│                  │                 │                │
   │  [new content]   │                  │                 │                │
   │                  │                  │                 │                │
   │  [stream ends]   │                  │── UPDATE ───────►                │
   │                  │                  │  STATUS=DONE    │                │
   │                  │                  │  INSERT TURNS   │                │
   │── POST /apex ───►│                  │                 │                │
   │  (CHAT_STREAM)   │── SELECT ───────►│                 │                │
   │◄─ {done:true} ───│                  │                 │                │
   │  [finalize UI]   │                  │                 │                │
```

---

## 3. Component Responsibilities

### 3.1 APEX Chat UI

**Owner:** Oracle APEX runtime  
**Language:** PL/SQL (processes), JavaScript (`chat.js` APEX static file), CSS  
**Responsibilities:**
- Authenticate users via the APEX session
- Render the chat interface (sidebar, messages, input bar, meters, searchable context dropdowns)
- Translate user actions (send, attach, compact, rename, delete, cancel) into APEX On Demand AJAX calls
- Display streaming response chunks as they arrive, including live tool-call labels
- Maintain lightweight client-state in `localStorage` key `apag_session` (active session ID) and separate keys for context selectors
- Show token meters and refresh them after each turn

**Implementation note:** All UI logic lives in `chat.js` (~126 KB IIFE wrapped in `window.__apagBoot`), served as an APEX static file (file_id `900000000000000134` on App 134; same file exists on App 500). `lottie.min.js` (v5.12.2, file_id `900000000000001301`) is also served as a static file — external CDNs are blocked on the corporate network.

**What it does NOT do:**
- Never calls the Python worker directly
- Never stores API keys or model configuration
- Never makes outbound calls to Azure or any external service

### 3.2 Oracle APEX Processes

**Owner:** Oracle APEX runtime  
**Language:** PL/SQL  
**Responsibilities:**
- Enforce APEX session authentication on every On Demand call
- Read `APP_USER` (authenticated username) for all DB operations
- Server-side token budget guard before queue insertion
- All CRUD operations on `APAG_*` tables
- Return structured JSON to the JavaScript caller

**Security role:** These processes are the only entry point from browser to database. They form the authentication and authorization boundary.

### 3.3 Oracle Autonomous Database

**Owner:** Oracle Cloud, CC_CONVERSION schema  
**Responsibilities:**
- Durable storage of all sessions, turns, queue rows, user limits, and reservations
- Message bus between APEX processes and the Python worker (via `APAG_CHAT_QUEUE`)
- Token accounting (sum of `TOKENS_IN + TOKENS_OUT` per user per day)

### 3.4 Python Worker

**Owner:** `worker.py`, runs on the APEX host VM  
**Language:** Python 3.x, asyncio  
**Responsibilities:**
- Continuously poll `APAG_CHAT_QUEUE` for `STATUS='PENDING'` rows
- Load conversation history from `APAG_TURNS`
- Build the Anthropic messages array (system prompt + turns + file blocks)
- Enforce the context window threshold and trigger auto-compact if needed
- Call the Claude API (streaming mode)
- Stream partial response tokens back to `APAG_CHAT_QUEUE.RESPONSE` with incrementing `SEQUENCE_NUM`
- Execute MCP tool calls (dispatch to MCP server, await result, continue stream)
- On completion, write final turns to `APAG_TURNS`, update token counts, set `STATUS='DONE'`

### 3.5 MCP Server

**Owner:** `apex-mcp/` directory, SSE daemon  
**Language:** Python, SSE transport  
**Responsibilities:**
- Expose 80+ APEX tool definitions to the worker
- Execute tool calls against Oracle APEX via direct DB queries and the APEX REST workspace API
- Maintain a persistent SSE connection for zero-latency tool dispatch
- Return structured results (JSON) to the worker for inclusion in the Claude message stream

### 3.6 Quart HTTP Server (`server.py`)

**Owner:** `server.py`, runs alongside the worker on the APEX host VM  
**Language:** Python 3.x, Quart (async Flask), quart-cors  
**Responsibilities:**
- Expose REST and SSE endpoints (`/api/health`, `/api/sessions`, `/api/chat`, `/api/chat/sync`) for direct browser or APEX PL/SQL callers
- The `/api/chat` endpoint streams SSE directly to browser clients (used when the API Gateway route is active)
- The `/api/chat/sync` endpoint returns a full JSON response (used by `APEX_WEB_SERVICE.MAKE_REST_REQUEST`)
- Shares the same `agent.py` and `memory.py` as the queue worker

**Relationship to worker:** The worker and Quart server are independent entry points to the same AI logic. The queue worker handles APEX-internal DB-queue traffic; the Quart server handles direct HTTP traffic (e.g. via OCI API Gateway).

### 3.7 Azure AI Foundry (Claude Opus 4.7)

**Owner:** External, Anthropic via Azure  
**Responsibilities:**
- Process the full conversation history and generate streamed completions
- Invoke MCP tools as directed by the system prompt and conversation context
- Enforce model-level safety and usage policies

---

## 4. Data Flow Description

### 4.1 Inbound Request (User → Claude)

1. User types a message and clicks Send
2. JS calls `send()`, which collects message text, file data, and context selectors
3. `send()` POSTs to `APEX_CHAT_SUBMIT`; PL/SQL checks daily token budget
4. On success, PL/SQL inserts into `APAG_CHAT_QUEUE` with `STATUS='PENDING'` and returns `request_id`
5. JS stores `request_id` and starts the `streamPoll()` timer (500ms intervals)

### 4.2 Worker Processing

1. Worker's queue poller executes `SELECT ... WHERE STATUS='PENDING' ORDER BY CREATED_AT` with a `FOR UPDATE SKIP LOCKED` advisory
2. Row is atomically claimed (`STATUS='PROCESSING'`)
3. Worker loads session history from `APAG_TURNS` ordered by `CREATED_AT`
4. Worker builds the `messages[]` array; if file data is present, prepends a vision/document block
5. Worker checks `len(messages_tokens) >= COMPACT_THRESHOLD`; if so, compacts first
6. Worker calls `anthropic.messages.stream(model, messages, tools=[...])`
7. For each streamed text delta, worker UPDATEs `APAG_CHAT_QUEUE.RESPONSE` (append) and increments `SEQUENCE_NUM`
8. For each tool_use block, worker dispatches to MCP, awaits result, appends tool result to messages, continues streaming
9. On stream end, worker INSERTs two rows in `APAG_TURNS` (user + assistant), updates token columns, sets `STATUS='DONE'`

### 4.3 Outbound Response (Claude → User)

1. JS `streamPoll()` fires every 500ms, calling `APEX_CHAT_STREAM` with the last known `SEQUENCE_NUM`
2. PL/SQL returns the substring of `RESPONSE` from the last known position, plus current `STATUS`
3. JS appends the delta to the assistant message bubble in real time
4. When `STATUS='DONE'`, JS calls `finalizeStream()`: freezes the message bubble, refreshes usage meters, re-enables the input bar

---

## 5. MCP Server Role

### 5.1 Overview

The MCP (Model Context Protocol) server is an SSE daemon that translates Claude's tool calls into live Oracle APEX operations. It is the bridge between the AI model's intent and the APEX App Builder.

### 5.2 Connection Model

The worker connects to the MCP server once at startup via SSE (`http://127.0.0.1:8765/sse`). This persistent connection eliminates per-tool-call TCP handshake overhead and keeps tool latency in the 10–50ms range for simple reads.

### 5.3 Tool Routing Table

| Category | Representative Tools | Read / Write |
|---|---|---|
| App Inspection | `list_applications`, `get_app_details`, `list_pages` | Read |
| Page Inspection | `get_page`, `describe_page`, `get_page_details` | Read |
| Component Lists | `list_regions`, `list_items`, `list_processes`, `list_dynamic_actions` | Read |
| Schema / DB | `list_tables`, `describe_table`, `query_sql`, `execute_sql` | Read / Write |
| Diff / Validate | `diff_app`, `validate_app`, `trace_lov`, `detect_relationships` | Read |
| Export | `export_page`, `export_app`, `generate_docs` | Read |
| Working Copies | `create_working_copy`, `clone_application`, `diff_app` | Write |
| Component Mutation | `add_region`, `add_item`, `add_button`, `update_region`, `delete_page` | Write |
| Generators | `generate_crud`, `generate_dashboard`, `generate_login`, `generate_wizard` | Write |
| Utilities | `list_reserved_ids`, `health_check`, `test_connection` | Read |

### 5.4 Tool Invocation Lifecycle

1. Claude emits a `tool_use` content block in the stream
2. Worker pauses stream, extracts `tool_name` and `tool_input`
3. Worker sends a tool call to MCP via SSE
4. MCP executes the operation (DB query, APEX API call, etc.)
5. MCP returns a tool result JSON object
6. Worker creates a `tool_result` message and continues the stream with Claude
7. Claude incorporates the tool result and continues its response

---

## 6. Session State Management

### 6.1 Client State (localStorage)

The browser stores minimal ephemeral state:
- `apag_session` — the currently open session ID
- Context selector values — last-used app ID, page ID, and schema

localStorage is used because APEX page items would be reset on page reload. On page load, the stored session ID is used to call `APEX_SESSION_LOAD` and restore the conversation view.

### 6.2 Server State (Oracle DB)

All durable state is in the database:
- **Sessions** — `APAG_SESSIONS` (one row per conversation)
- **Turn history** — `APAG_TURNS` (all messages, role, content, tokens)
- **Active queue row** — `APAG_CHAT_QUEUE` (exists only during an in-flight request)
- **Compact status** — `APAG_SESSIONS.COMPACTED_AT` (non-null = compacted)

### 6.3 Session Lifecycle

```
Create (new chat button)
   └→ APEX_CHAT_SUBMIT (first message) → INSERT APAG_SESSIONS + APAG_CHAT_QUEUE
         └→ Turns accumulate in APAG_TURNS
               └→ Compact (optional) → APAG_SESSIONS.COMPACTED_AT set
                     └→ Delete → DELETE APAG_TURNS + APAG_SESSIONS
```

---

## 7. Concurrency Model

### 7.1 Single-Threaded Worker

`worker.py` is an asyncio event loop that processes one queue row at a time. This is intentional:
- Claude API calls are inherently sequential per session (each turn depends on the previous)
- Oracle ADB connections are not free — a pool of workers would require connection pooling complexity
- The queue provides backpressure naturally — multiple users' requests queue up and are served in FIFO order

For the expected user base (small-to-medium team of APEX developers), a single worker provides adequate throughput. The P95 response latency is dominated by the Claude API call time (2–8 seconds for streaming first token), not the queue overhead (< 100ms).

### 7.2 Queue Polling with SKIP LOCKED

The worker uses `SELECT ... FOR UPDATE SKIP LOCKED` to claim queue rows atomically. This is the standard Oracle pattern for multi-consumer queues and means:
- If a second worker instance is ever started, the two workers will not double-process the same row
- Rows in `STATUS='PROCESSING'` are invisible to the poller until they are committed or the session dies

### 7.3 Streaming via Sequence Numbers

The response is streamed to the UI via a polling pattern rather than a persistent WebSocket:
- Worker appends to `APAG_CHAT_QUEUE.RESPONSE` and increments `SEQUENCE_NUM` on every chunk
- JS polls `APEX_CHAT_STREAM` every 500ms, passing `LAST_SEQ`
- The APEX process returns only the new content since `LAST_SEQ`
- The UI appends the delta to the message bubble, giving a live-typing effect

This avoids WebSocket complexity in APEX while still providing a near-real-time experience.

---

## 8. Security Boundary Diagram

```
╔═══════════════════════════════════════════════════════════════════╗
║  UNTRUSTED ZONE (Internet / corporate network)                    ║
║                                                                   ║
║    Browser (Developer)                                            ║
╚════════════════════════╦══════════════════════════════════════════╝
                         ║  HTTPS only
╔════════════════════════╩══════════════════════════════════════════╗
║  APEX AUTHENTICATION BOUNDARY                                     ║
║                                                                   ║
║  APEX Engine (PL/SQL processes)                                   ║
║    ├─ Session cookie validated on every request                   ║
║    ├─ APP_USER enforced on all DB operations                      ║
║    └─ Token budget guard before queue insertion                   ║
╚════════════════════════╦══════════════════════════════════════════╝
                         ║  SQL (private OCI network / TLS)
╔════════════════════════╩══════════════════════════════════════════╗
║  TRUSTED ZONE (OCI private subnet)                                ║
║                                                                   ║
║  Oracle ADB (CC_CONVERSION)                                       ║
║    └─ All APAG_* tables                                           ║
║                                                                   ║
║  Python Worker (localhost only, port 8766)                        ║
║    ├─ Never exposed to internet                                   ║
║    ├─ Reads API key from .env (gitignored)                        ║
║    └─ Connects to MCP via localhost only                          ║
║                                                                   ║
║  MCP Server (localhost only, port 8765)                           ║
║    └─ Connects to ADB via OCI private link                        ║
╚════════════════════════╦══════════════════════════════════════════╝
                         ║  HTTPS (outbound only)
╔════════════════════════╩══════════════════════════════════════════╗
║  EXTERNAL (Azure)                                                 ║
║                                                                   ║
║  Azure AI Foundry — Claude Opus 4.7                               ║
║    └─ Receives conversation content; no DB/APEX access            ║
╚═══════════════════════════════════════════════════════════════════╝
```

---

## 9. Working-Copy Safety Pattern

When Claude is asked to mutate an APEX application, the system enforces a strict safety workflow:

### 9.1 The Working Copy

1. The worker (via MCP) creates a **working copy** of the target application — a full clone within the APEX workspace
2. All mutations are applied to the working copy, never the live application
3. After mutations, the worker calls `diff_app` to produce a human-readable diff of all changes
4. The diff is presented to the user in the chat for review
5. Only after explicit user approval (`install_page` or equivalent) are changes merged back to the production application

### 9.2 Why Working Copies

- Eliminates the risk of a bad mutation breaking a production APEX app mid-development
- Provides a natural audit trail (the diff) for every change set
- Allows Claude to explore multiple approaches without committing to any single one
- Aligns with the APEX App Builder's native working copy mechanism

### 9.3 WC Badge

The chat UI's top bar shows a **WC** (Working Copy) badge when the active context app is a working copy. This gives the developer a constant visual reminder that they are working in a safe, non-production clone.

---

## 10. Scalability Considerations

### 10.1 Current Limits

| Constraint | Current Value | Notes |
|---|---|---|
| Worker processes | 1 | Single worker, sequential queue processing |
| Claude API concurrency | 1 | One in-flight API call at a time |
| ADB connections (worker) | 1 (+ pool) | python-oracledb thin pool |
| Max context tokens | 200,000 | Claude Opus 4.7 limit |
| Daily token cap (default) | 1,000,000 | Per user, configurable |

### 10.2 Scaling Path

For larger teams (> 20 concurrent developers), the following changes would be required:

1. **Multiple worker processes** — requires `FOR UPDATE SKIP LOCKED` queue (already in place) and an Oracle connection pool (e.g., `cx_Oracle.SessionPool` or ADB DRCP)
2. **Redis queue** — replace `APAG_CHAT_QUEUE` with Redis Streams for sub-100ms polling latency at scale
3. **WebSocket upgrade** — replace the DB-sequence polling with a direct WebSocket from the APEX page to the worker, eliminating polling overhead
4. **Multi-workspace MCP** — parameterise the MCP server to accept workspace credentials at call time, enabling one MCP cluster to serve multiple APEX workspaces

### 10.3 Observability Gaps (Current)

- No distributed tracing (no OpenTelemetry integration)
- No per-request latency histogram (only wall-clock log lines)
- No alerting on worker restarts exceeding threshold

These are acceptable for the current team size and should be addressed before expanding beyond ~50 daily active users.

---

*End of Architecture Guide*
