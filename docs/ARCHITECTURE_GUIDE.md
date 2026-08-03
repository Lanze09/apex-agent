# Apex Agent — Architecture Guide

**Version:** 1.1.1  
**Last Updated:** August 3, 2026  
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

Apex Agent is architected as a **gateway-relayed, in-server AI assistant** embedded within an Oracle APEX application. As of v1.1.1 the browser cannot reach the Python backend directly — a global Content-Security-Policy (`default-src 'self'`) restricts it to same-origin calls — so every browser request flows through a same-origin APEX ON-DEMAND Ajax process, which relays server-side via `apex_web_service.make_rest_request` to an **OCI API Gateway** and onward to the Python API server. All browser-to-backend communication therefore still passes through the APEX authentication layer, and the system inherits APEX's session management, user isolation, and audit capabilities for free.

This replaces the earlier (v1.0.x) design in which a standalone `worker.py` daemon polled the Oracle database as a message bus. That daemon is **retired**: turns are now processed **in-process** by the API server, which streams tokens onto a queue row that the browser polls. See [API_GATEWAY_MIGRATION.md](API_GATEWAY_MIGRATION.md) for the connectivity detail.

The system has the following primary components:

1. **APEX Chat UI** (App 500, Page 1) — the browser-resident interface; App 134 is its Working Copy ("AA -Debug and Enhancement"), used for development
2. **OCI API Gateway** — the trusted-cert relay front door; a dynamic catch-all that forwards any `/api/*` path to the Python API server
3. **Python API Server** (`server.py`, Quart/Hypercorn, port 5007) — the async AI orchestration process; runs the turn worker (`worker._process`) in-process and hosts the file subsystem
4. **MCP Server** (`apex-mcp/`) — the APEX tool provider
5. **Oracle ADB** — the persistence layer, and the streaming buffer (`APAG_CHAT_QUEUE`) between the API server and the browser
6. **File Subsystem** (`file_tools.py`) — document generation and a per-chat Files workspace under `work-area/sessions/<session_id>/`

These components are deliberately loosely coupled: the APEX UI knows nothing about the API server's internals; the API server knows nothing about which browser session triggered a request (it is handed a request/queue id); the MCP server is a stateless tool provider that any consumer could call.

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
│   │  Sidebar     Chat Area     Top Bar     Meters     Files      │  │
│   │  (Sessions)  (Messages)    (Context)   (Tokens)   (Explorer) │  │
│   └──────────────────────────┬───────────────────────────────────┘  │
└─────────────────────────────-│--------------------------------------┘
                               │  HTTPS — same-origin only (global CSP default-src 'self')
                               │  APEX ON-DEMAND Ajax processes
┌──────────────────────────────▼───────────────────────────────────────┐
│                       ORACLE APEX ENGINE                              │
│                    (APEX 24.2, PL/SQL processes)                      │
│                                                                       │
│   APEX_CHAT_SUBMIT    APEX_CHAT_STREAM    APEX_SESSION_LOAD           │
│   APEX_SESSIONS_LIST  APEX_SESSION_COMPACT  APEX_USAGE_STATS          │
│   APEX_APPS_LIST      APEX_PAGES_LIST       APEX_SCHEMAS_LIST         │
│   APEX_FS   APEX_FS_DOWNLOAD   APEX_FS_UPLOAD      (Files workspace)  │
│                                                                       │
│   Server-side, the APEX engine reaches TWO backends:                 │
│    (a) SQL → APAG_* tables (write queue row / poll stream deltas)     │
│    (b) apex_web_service.make_rest_request → OCI API Gateway           │
└──────────┬─────────────────────────────────────────────┬─────────────┘
      (a)  │  SQL (OCI private link / TLS wallet)    (b)  │  HTTPS (DigiCert-trusted)
           ▼                                              ▼
┌───────────────────────────────────┐   ┌───────────────────────────────────┐
│  ORACLE AUTONOMOUS DATABASE       │   │         OCI API GATEWAY           │
│  (CC_CONVERSION)                  │   │  Dynamic catch-all route:         │
│                                   │   │   /apex-agent/api/{path*}         │
│  APAG_CHAT_QUEUE ← stream buffer  │   │   → http://10.100.1.186:5007/api/…│
│  APAG_SESSIONS    APAG_TURNS      │   │  Forwards ANY /api/* to server    │
│  APAG_USER_LIMITS APAG_RESERVATNS │   └─────────────────┬─────────────────┘
└─────────────────▲─────────────────┘                     │  HTTPS
                  │  API server writes                    ▼
                  │  stream deltas       ┌───────────────────────────────────────────┐
                  │  (DB pool min1/max5)│   PYTHON API SERVER (server.py, port 5007) │
                  └──────────────────────┤   Quart / Hypercorn — async, in-process    │
                                         │                                            │
                                         │   /api/chat/submit → worker._process()     │
                                         │      (turn runs IN-PROCESS; streams        │
                                         │       tokens onto the queue row)           │
                                         │   /api/fs/<sid>/{list,mkdir,upload,…}       │
                                         │   /api/files/<sid>/<path>  (download)       │
                                         │                                            │
                                         │   Concurrency: MAX_CONCURRENT=8 +          │
                                         │      PER_USER_MAX=2 per-user semaphore     │
                                         │   Sweepers: orphan · stall ·               │
                                         │      startup-reset · session-files         │
                                         │   file_tools.py → work-area/sessions/<sid>/│
                                         │                                            │
                                         │   MCP Tool Executor ─────────────────────┐ │
                                         └──────────────────────────────────────────│─┘
                                                    SSE (persistent connection)      │
                                         ┌──────────────────────────────────────────▼┐
                                         │   MCP SERVER (apex-mcp, port 8765, SSE)    │
                                         │   80+ APEX Tools:                          │
                                         │   get_page / list_regions / add_region /   │
                                         │   execute_sql / ...                        │
                                         └────────────────────┬───────────────────────┘
                                                              │  Oracle SQL (python-oracledb)
                                                              │  APEX REST (workspace API)
                                                              ▼
                                                   ORACLE APEX / ADB
                                                   (App Builder, WWV_FLOW_* tables)

                       ┌─────────────────────────────┐
                       │  AZURE AI FOUNDRY            │
                       │  Claude Opus 4.7            │
                       │  (HTTPS, Anthropic SDK)     │
                       └─────────────────────────────┘
                               ▲
                               │  HTTPS (outbound from API server)
                               │
                    PYTHON API SERVER (server.py, port 5007)
```

### 2.2 Sequence Diagram — Standard Chat Turn

```
Browser          APEX Engine         Oracle DB       API Server        Claude API
   │                  │                  │                 │                │
   │── POST /apex ───►│                  │                 │                │
   │  (CHAT_SUBMIT)   │                  │                 │                │
   │                  │── INSERT ───────►│                 │                │
   │                  │  CHAT_QUEUE      │                 │                │
   │                  │  STATUS=PENDING  │                 │                │
   │                  │── POST /api/chat/submit ──────────►│                │
   │                  │   (make_rest_request → OCI Gateway)│                │
   │◄─ request_id ────│◄── 202 accepted ──────────────────│                │
   │                  │                  │                 │                │
   │                  │                  │◄── UPDATE ──────│                │
   │                  │                  │  STATUS=PROCESSING               │
   │                  │                  │                 │── messages ───►│
   │  [poll every 500ms]                 │                 │   create()     │
   │── POST /apex ───►│── SELECT ───────►│                 │                │
   │  (CHAT_STREAM)   │  WHERE id=req    │◄── UPDATE ──────│◄── stream ─────│
   │◄─ {delta, seq} ──│                  │  RESPONSE+=delta│   (tokens)     │
   │  [append text]   │                  │  SEQ_NUM+=1     │                │
   │                  │                  │                 │                │
   │                  │                  │◄── UPDATE ──────│  [stream ends] │
   │                  │                  │  STATUS=DONE    │                │
   │                  │                  │  INSERT TURNS   │                │
   │── POST /apex ───►│── SELECT ───────►│                 │                │
   │  (CHAT_STREAM)   │                  │                 │                │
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
- Render the per-chat **Files explorer**; show generated files as inline download chips; accept uploads via button, paste, or drag-and-drop
- Route file actions through the `APEX_FS` / `APEX_FS_DOWNLOAD` / `APEX_FS_UPLOAD` relay processes

**Implementation note:** All UI logic lives in `chat.js` (~126 KB IIFE wrapped in `window.__apagBoot`), served as an APEX static file (file_id `900000000000000134` on App 134; same file exists on App 500). `lottie.min.js` (v5.12.2, file_id `900000000000001301`) is also served as a static file — external CDNs are blocked on the corporate network.

**What it does NOT do:**
- Never calls the Python API server (or the OCI API Gateway) directly — the global CSP `default-src 'self'` blocks it; all backend access is relayed through same-origin APEX processes
- Never queries the database directly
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
- Relay server-side calls to the Python API server via `apex_web_service.make_rest_request` → OCI API Gateway (`APEX_CHAT_SUBMIT` fires `/api/chat/submit`; `APEX_FS` / `APEX_FS_DOWNLOAD` / `APEX_FS_UPLOAD` reach `/api/fs/*` and `/api/files/*`)
- Return structured JSON to the JavaScript caller

**Security role:** These processes are the only entry point from browser to database — and the only path to the backend, since the CSP forbids the browser from reaching the gateway directly. They form the authentication and authorization boundary.

### 3.3 Oracle Autonomous Database

**Owner:** Oracle Cloud, CC_CONVERSION schema  
**Responsibilities:**
- Durable storage of all sessions, turns, queue rows, user limits, and reservations
- **Streaming buffer** between the Python API server (writer) and the browser (reader, via `APEX_CHAT_STREAM`): the API server appends stream deltas to the in-flight `APAG_CHAT_QUEUE` row — this is no longer a work queue polled by a standalone daemon
- Token accounting (sum of `TOKENS_IN + TOKENS_OUT` per user per day)

### 3.4 Python API Server & In-Process Worker (`server.py`)

**Owner:** `server.py`, runs on the APEX host VM (bastion, `10.100.1.186:5007`)  
**Language:** Python 3.x, Quart / Hypercorn (async), python-oracledb  
**Responsibilities:**
- Host the async HTTP API behind the OCI API Gateway: `/api/chat/submit`, the file endpoints (`/api/fs/*`, `/api/files/*`), and health/session routes
- On `/api/chat/submit`, process the turn **in-process** by invoking the reused worker routine `worker._process` (the standalone `worker.py` polling daemon is retired) — no continuous queue polling
- Load conversation history from `APAG_TURNS`; build the Anthropic messages array (system prompt + turns + file blocks)
- Enforce the context window threshold and trigger auto-compact if needed
- Call the Claude API (streaming mode) and stream partial tokens back to the in-flight `APAG_CHAT_QUEUE.RESPONSE` with incrementing `SEQUENCE_NUM`
- Execute MCP tool calls (dispatch to MCP server, await result, continue stream) and file/document tool calls (`file_tools.py`)
- On completion, write final turns to `APAG_TURNS`, update token counts, set `STATUS='DONE'`
- Bound concurrency with `MAX_CONCURRENT=8` and a `PER_USER_MAX=2` per-user semaphore, over a DB connection pool (min 1 / max 5)
- Run the in-server safety nets: orphan sweeper, stall sweeper, startup orphan reset, and session-files sweeper

### 3.5 MCP Server

**Owner:** `apex-mcp/` directory, SSE daemon  
**Language:** Python, SSE transport  
**Responsibilities:**
- Expose 80+ APEX tool definitions to the API server
- Execute tool calls against Oracle APEX via direct DB queries and the APEX REST workspace API
- Maintain a persistent SSE connection for zero-latency tool dispatch
- Return structured results (JSON) to the API server for inclusion in the Claude message stream

**Note:** the file/document tools (`generate_document`, `write_file`, …) are **not** served here — they run in-process in the API server via `file_tools.py` (see §3.8), not over the MCP SSE transport.

### 3.6 OCI API Gateway

**Owner:** OCI tenancy (managed gateway, DigiCert-issued cert)  
**Role:** the trusted-cert relay front door between APEX/ADB and the Python API server  
**Responsibilities:**
- Terminate TLS on a cert ADB already trusts (public DigiCert CA), so `apex_web_service.make_rest_request` from CC_CONVERSION succeeds where a direct call to the private VM would fail (`ORA-20987` / `ORA-29273`)
- Serve a single **dynamic catch-all route** — `/apex-agent/api/{path*}` → `http://10.100.1.186:5007/api/${request.path[path]}` — so any `/api/*` path (chat, file-system, download) is forwarded to the API server
- CORS stays disabled: the browser never calls the gateway directly (CSP `default-src 'self'`); every call is relayed server-side from APEX

**Detail:** connectivity setup (route, ACL, process source) is in [API_GATEWAY_MIGRATION.md](API_GATEWAY_MIGRATION.md).

### 3.7 Azure AI Foundry (Claude Opus 4.7)

**Owner:** External, Anthropic via Azure  
**Responsibilities:**
- Process the full conversation history and generate streamed completions
- Invoke MCP tools as directed by the system prompt and conversation context
- Enforce model-level safety and usage policies

### 3.8 File Subsystem (`file_tools.py`)

**Owner:** `file_tools.py` (in-process in the API server)  
**Language:** Python 3.x  
**Responsibilities:**
- Provide the agent's file/document tools: `generate_document` (md / txt / csv / html / docx / pptx / xlsx, Accenture-branded), plus `write_file`, `read_file`, `list_directory`, `delete_file`, `create_directory`
- Back the HTTP file endpoints `/api/fs/<sid>/{list,mkdir,rename,move,copy,delete,upload,purge}` and `GET /api/files/<sid>/<path>` (download)
- Sandbox every operation to `work-area/sessions/<session_id>/` (subfolders `generated/`, `scratch/`, `input/`), guarding against path traversal
- Purge a chat's files when the chat is deleted

**Data flow:** an agent tool generates a file → it lands under `work-area/sessions/<session_id>/generated/` → the UI shows it as a download chip → the browser fetches it through the `APEX_FS_DOWNLOAD` relay (base64 over the same-origin APEX process → gateway → `/api/files/<sid>/<path>`). Uploads travel the reverse path via `APEX_FS_UPLOAD`.

---

## 4. Data Flow Description

### 4.1 Inbound Request (User → Claude)

1. User types a message and clicks Send
2. JS calls `send()`, which collects message text, file data, and context selectors
3. `send()` POSTs to `APEX_CHAT_SUBMIT`; PL/SQL checks daily token budget
4. On success, PL/SQL inserts into `APAG_CHAT_QUEUE` with `STATUS='PENDING'` and, in the same call, relays `POST /api/chat/submit` (with the `request_id`) server-side via `apex_web_service.make_rest_request` → OCI API Gateway → API server
5. PL/SQL returns `request_id`; JS stores it and starts the `streamPoll()` timer (500ms intervals)

### 4.2 API Server Processing (in-process)

1. The API server receives `POST /api/chat/submit` (via the gateway) carrying the `request_id`; a `PER_USER_MAX=2` / `MAX_CONCURRENT=8` semaphore admits it
2. It claims the queue row and marks it `STATUS='PROCESSING'` (a `FOR UPDATE SKIP LOCKED` claim still guards against double-processing across instances / sweepers)
3. It loads session history from `APAG_TURNS` ordered by `CREATED_AT`
4. It builds the `messages[]` array; if file data is present, prepends a vision/document block
5. It checks `len(messages_tokens) >= COMPACT_THRESHOLD`; if so, compacts first
6. It calls `anthropic.messages.stream(model, messages, tools=[...])` (via `worker._process`)
7. For each streamed text delta, it UPDATEs `APAG_CHAT_QUEUE.RESPONSE` (append) and increments `SEQUENCE_NUM`
8. For each tool_use block, it dispatches to MCP (APEX tools) or `file_tools.py` (file/document tools), awaits the result, appends it to messages, continues streaming
9. On stream end, it INSERTs two rows in `APAG_TURNS` (user + assistant), updates token columns, sets `STATUS='DONE'`

### 4.3 Outbound Response (Claude → User)

1. JS `streamPoll()` fires every 500ms, calling `APEX_CHAT_STREAM` with the last known `SEQUENCE_NUM`
2. PL/SQL returns the substring of `RESPONSE` from the last known position, plus current `STATUS`
3. JS appends the delta to the assistant message bubble in real time
4. When `STATUS='DONE'`, JS calls `finalizeStream()`: freezes the message bubble, refreshes usage meters, re-enables the input bar

### 4.4 File Generation & Files Workspace

1. During a turn, the agent calls a file/document tool (e.g. `generate_document`); `file_tools.py` writes the artifact under `work-area/sessions/<session_id>/generated/` (path-traversal guarded)
2. The assistant references the file; the UI renders it as an inline **download chip**, and the Files explorer lists it
3. To download, the browser calls `APEX_FS_DOWNLOAD`, which relays `GET /api/files/<sid>/<path>` server-side (make_rest_request → gateway → API server) and returns the file base64-encoded
4. Uploads run the reverse path via `APEX_FS_UPLOAD` → `/api/fs/<sid>/upload`, landing under `input/`
5. Deleting a chat purges its `work-area/sessions/<session_id>/` folder

---

## 5. MCP Server Role

### 5.1 Overview

The MCP (Model Context Protocol) server is an SSE daemon that translates Claude's tool calls into live Oracle APEX operations. It is the bridge between the AI model's intent and the APEX App Builder.

### 5.2 Connection Model

The API server connects to the MCP server once at startup via SSE (`http://127.0.0.1:8765/sse`). This persistent connection eliminates per-tool-call TCP handshake overhead and keeps tool latency in the 10–50ms range for simple reads.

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
| File & Document (local, `file_tools.py` — not over MCP SSE) | `generate_document`, `write_file`, `read_file`, `list_directory`, `delete_file`, `create_directory` | Read / Write |

### 5.4 Tool Invocation Lifecycle

1. Claude emits a `tool_use` content block in the stream
2. The API server pauses the stream, extracts `tool_name` and `tool_input`
3. The API server sends a tool call to MCP via SSE (or handles it locally if it is a `file_tools.py` tool)
4. MCP executes the operation (DB query, APEX API call, etc.)
5. MCP returns a tool result JSON object
6. The API server creates a `tool_result` message and continues the stream with Claude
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
- **Active queue row** — `APAG_CHAT_QUEUE` (the streaming buffer; exists only during an in-flight request)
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

### 7.1 In-Process Concurrency (semaphore-bounded)

The API server (`server.py`) is an asyncio event loop that processes turns **in-process** as `/api/chat/submit` calls arrive — the standalone polling worker is retired. Concurrency is bounded, not serialized:
- `MAX_CONCURRENT=8` caps the number of in-flight turns across the server
- `PER_USER_MAX=2` is a per-user semaphore, so one user cannot starve others
- A DB connection pool (min 1 / max 5) backs the queue writes and history reads
- Claude API calls remain sequential **within** a single session (each turn depends on the previous)

For the expected user base (small-to-medium team of APEX developers), this provides ample throughput. The P95 response latency is dominated by the Claude API call time (2–8 seconds for streaming first token), not the relay or queue overhead (< 100ms).

### 7.2 Row Claiming with SKIP LOCKED (recovery path)

A turn is normally claimed by the `/api/chat/submit` trigger, not by polling. `SELECT ... FOR UPDATE SKIP LOCKED` survives in the **safety-net sweepers** (orphan / stall recovery) and in the row-claim step, and still means:
- Two API server instances (or a sweeper and a live turn) will not double-process the same row
- Rows in `STATUS='PROCESSING'` are invisible to a recovery sweep until they are committed or abandoned

### 7.3 Streaming via Sequence Numbers

The response is streamed to the UI via a polling pattern rather than a persistent WebSocket:
- The API server appends to `APAG_CHAT_QUEUE.RESPONSE` and increments `SEQUENCE_NUM` on every chunk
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
║      └─ Global CSP default-src 'self' — same-origin calls only    ║
╚════════════════════════╦══════════════════════════════════════════╝
                         ║  HTTPS only, same-origin (APEX)
╔════════════════════════╩══════════════════════════════════════════╗
║  APEX AUTHENTICATION BOUNDARY                                     ║
║                                                                   ║
║  APEX Engine (PL/SQL processes)                                   ║
║    ├─ Session cookie validated on every request                   ║
║    ├─ APP_USER enforced on all DB operations                      ║
║    ├─ Token budget guard before queue insertion                   ║
║    └─ Server-side relay out via make_rest_request (no secrets)    ║
╚═══════════╦═══════════════════════════════════╦═════════════════════╝
            ║  SQL (private OCI / TLS)           ║  HTTPS (DigiCert-trusted)
            ║                                    ▼
            ║                     ╔══════════════════════════════════════╗
            ║                     ║  OCI API GATEWAY                     ║
            ║                     ║    └─ Public DigiCert cert ADB trusts║
            ║                     ║    └─ Catch-all /api/* → :5007       ║
            ║                     ╚═════════════════╦════════════════════╝
            ▼                                       ║  HTTPS (private subnet)
╔═══════════════════════════════════════════════════╩═══════════════╗
║  TRUSTED ZONE (OCI private subnet)                                ║
║                                                                   ║
║  Oracle ADB (CC_CONVERSION)                                       ║
║    └─ All APAG_* tables (APAG_CHAT_QUEUE = stream buffer)         ║
║                                                                   ║
║  Python API Server (server.py, localhost/VM, port 5007)          ║
║    ├─ In-process turn worker (worker._process); no poll daemon    ║
║    ├─ Reads API key from .env (gitignored)                        ║
║    ├─ File workspace sandboxed to work-area/sessions/<sid>/       ║
║    │     (path-traversal guarded)                                 ║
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

1. The API server (via MCP) creates a **working copy** of the target application — a full clone within the APEX workspace
2. All mutations are applied to the working copy, never the live application
3. After mutations, the API server calls `diff_app` to produce a human-readable diff of all changes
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
| API server instances | 1 | Single `server.py`; concurrency is in-process, not multi-process |
| Concurrent turns | 8 | `MAX_CONCURRENT`; `PER_USER_MAX=2` per user |
| ADB connection pool | min 1 / max 5 | python-oracledb pool |
| Max context tokens | 200,000 | Claude Opus 4.7 limit |
| Daily token cap (default) | 1,000,000 | Per user, configurable |

### 10.2 Scaling Path

For larger teams (> 20 concurrent developers), the following changes would be required:

1. **Multiple API server instances** — run several `server.py` processes behind the OCI API Gateway; the `FOR UPDATE SKIP LOCKED` row claim (already in place) keeps them from double-processing a queue row, over the existing Oracle connection pool (or ADB DRCP)
2. **Redis stream buffer** — replace `APAG_CHAT_QUEUE` with Redis Streams for sub-100ms streaming latency at scale
3. **WebSocket upgrade** — replace the DB-sequence polling with a direct WebSocket from the API server to the browser (through the gateway), eliminating polling overhead
4. **Multi-workspace MCP** — parameterise the MCP server to accept workspace credentials at call time, enabling one MCP cluster to serve multiple APEX workspaces

### 10.3 Observability Gaps (Current)

- No distributed tracing (no OpenTelemetry integration)
- No per-request latency histogram (only wall-clock log lines)
- No alerting on worker restarts exceeding threshold

These are acceptable for the current team size and should be addressed before expanding beyond ~50 daily active users.

---

*End of Architecture Guide*
