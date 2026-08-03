# Apex Agent — Technical Documentation

**Version:** 1.1.1  
**Last Updated:** August 3, 2026  
**Maintained by:** Lanze Avellanoza, Accenture  

---

## Table of Contents

1. [Introduction and Purpose](#1-introduction-and-purpose)
2. [Technology Stack](#2-technology-stack)
3. [Component Overview](#3-component-overview)
4. [Database Schema](#4-database-schema)
5. [Settings and Configuration](#5-settings-and-configuration)
6. [APEX On-Demand Processes Reference](#6-apex-on-demand-processes-reference)
7. [Token Management System](#7-token-management-system)
8. [File Upload System](#8-file-upload-system)
9. [File & Document Generation Subsystem](#9-file--document-generation-subsystem)
10. [Security Model](#10-security-model)
11. [Deployment and Operations](#11-deployment-and-operations)
12. [Error Handling Patterns](#12-error-handling-patterns)

---

## 1. Introduction and Purpose

Apex Agent is an AI-powered Oracle APEX assistant built by Lanze Avellanoza at Accenture. It embeds a Claude Opus AI chat interface directly inside an Oracle APEX application, giving developers a conversational assistant with live, bi-directional access to APEX App Builder via the Model Context Protocol (MCP).

The core value proposition is eliminating context-switching: instead of consulting documentation, navigating App Builder manually, or writing ad hoc SQL, a developer can ask natural-language questions and receive answers informed by the live state of the application — and, with approval, issue mutations (add a region, rename a page item, create a working copy) from the same chat window.

### Primary Use Cases

- Answering questions about APEX application structure ("What pages does app 1000 have?")
- Generating and reviewing PL/SQL, SQL, JavaScript, and CSS for APEX components
- Navigating the IDM application architecture with full awareness of the live schema
- Executing safe APEX mutations via the working-copy workflow
- Uploading screenshots or design mockups for Claude to analyse and act on
- Generating downloadable, Accenture-branded documents (Word, PowerPoint, Excel, HTML, Markdown, CSV) from a conversation, kept in a per-chat file workspace

---

## 2. Technology Stack

| Layer | Technology | Version / Notes |
|---|---|---|
| Frontend UI | Oracle APEX | 24.2, App 500, Page 1 |
| UI Script | chat.js (APEX static file) | ~126 KB IIFE; `window.__apagBoot`; file_id 900000000000000134 (App 134 WC), same on App 500 |
| UI Animation | lottie-web v5.12.2 | `lottie.min.js` served as APEX static file (not CDN); file_id 900000000000001301 |
| AI Model | Claude Opus | `claude-opus-4-7`, hosted on Azure AI Foundry |
| AI SDK | python-anthropic (`anthropic>=0.40.0`) | Latest stable, Azure transport |
| API Server | Quart + Hypercorn (async ASGI) | `src/server.py`; async endpoints + SSE; port **5007** (`AGENT_PORT`); `quart-cors` for CORS. Quart's `app.run()` serves via Hypercorn. |
| Agentic pipeline | Python asyncio | `worker._process` reused in-process by the API server (`_process_request_bg`); a standalone `worker.py` remains only as an optional fallback poller |
| Document generation | python-docx, python-pptx, openpyxl | Word / PowerPoint / Excel generation and extraction (Accenture-branded output) |
| MCP Server | Custom Python SSE daemon | Port 8765, 80+ APEX tools (bundled `apex_mcp/`, exposed read-only to the agent) |
| Database | Oracle Autonomous Database | CC_CONVERSION schema |
| DB Driver | python-oracledb (thin mode) | ADB wallet-based TLS; pooled (`min=1`, `max=5`, WAIT get-mode) |
| Process Manager | watch-worker.sh | Bash watchdog script (fallback worker) |

### App identifiers

- **App 500** — Apex Agent (production source app)
- **App 134** — Working Copy of App 500 ("AA -Debug and Enhancement"), used for development and testing

### Azure AI Foundry Integration

The agent communicates with Claude Opus 4.7 via the Azure AI Foundry endpoint using the standard Anthropic Python SDK configured with an `AZURE_ANTHROPIC_ENDPOINT` (or the `CLAUDE_ENDPOINT` alias). This provides:

- Enterprise SLA and data residency guarantees
- Azure Active Directory integration for credential management
- Regional failover via Azure infrastructure

---

## 3. Component Overview

### 3.1 Chat UI (APEX App 500, Page 1)

The chat interface is a single Oracle APEX page that functions as a Single-Page Application (SPA). It consists of:

- **Left sidebar** — session list with create, rename, compact, and delete actions
- **Top bar** — app/page/schema context selectors (with type-to-filter search), WC badge, ℹ️ About button, version badge
- **Main chat area** — message thread with role-based formatting (user vs assistant)
- **Input bar** — text area, file attach button, send button, context/usage meters

All interactivity is implemented in **`chat.js`**, an ~126 KB JavaScript IIFE wrapped in `window.__apagBoot`, served as an APEX static file (file_id `900000000000000134` on App 134; same file exists on App 500). The UI also loads **`lottie.min.js`** (v5.12.2, file_id `900000000000001301`) as a static file for animations — external CDNs are blocked on the corporate network. Session IDs are stored in `localStorage` under the key `apag_session`.

The page communicates with the backend exclusively through Oracle APEX `ON_DEMAND` processes (AJAX calls via `apex.server.process()`), never direct HTTP to the Python backend. The browser *cannot* reach the Python server directly: the APEX domain enforces a global Content-Security-Policy of `default-src 'self'`, which blocks cross-origin connections. Each `ON_DEMAND` process instead relays server-side via `apex_web_service.make_rest_request` to the **OCI API Gateway**, which forwards to the Python API server (`src/server.py`). Because that call is server-to-server it is exempt from the browser CSP, and it keeps the whole flow inside the APEX authentication boundary. The database queue (`APAG_CHAT_QUEUE`) is Python's internal streaming buffer — the browser never queries the DB directly; it only ever talks to APEX processes.

### 3.2 Python API Server (`server.py`) — in-process agentic pipeline

The backend is a **Quart + Hypercorn** async ASGI server (`src/server.py`) listening on port **5007** (`AGENT_PORT`). It is the single always-on process; the previously standalone `worker.py` polling daemon is **retired as a separate process** — its proven `worker._process` routine is now imported and reused *in-process* by the server. (A `worker.py` poller can still be run as an optional fallback, but the server does not require it.)

**Chat request lifecycle (queue-relay model):**

1. The APEX `APEX_CHAT_SUBMIT` relay inserts a `PENDING` row into `APAG_CHAT_QUEUE` and fires `POST /api/chat/submit` through the OCI gateway.
2. `POST /api/chat/submit` links any uploaded files, then launches `_process_request_bg(request_id)` as a background asyncio task and returns the `request_id` immediately (fire-and-forget).
3. `_process_request_bg` **atomically claims** the row (`PENDING → PROCESSING` via a single PL/SQL `UPDATE ... WHERE status='PENDING'` guarded by `SQL%ROWCOUNT`), so a swept row and a late trigger can never both process it, then runs `worker._process(r)`.
4. `worker._process` loads history from `APAG_TURNS`, calls Claude (via `anthropic` over the Azure Foundry transport), executes MCP tool calls, and **streams partial tokens onto the queue row** (`STREAM_TEXT` / `STREAM_SEQ` / `STREAM_TOOLS`), committing progressively.
5. On completion it writes the turns to `APAG_TURNS`, records usage, and marks the row `STATUS = 'DONE'`.
6. The browser polls the same-origin `APEX_CHAT_STREAM` process (which relays to `GET /api/chat/stream/<request_id>`) for deltas until `DONE`/`ERROR`.

The pipeline also handles:
- Auto-compact trigger when the session context approaches `AGENT_COMPACT_THRESHOLD` (checked via `compact.needs_compact`)
- File/image data forwarding to the Claude messages API vision/document blocks
- MCP tool-call execution against the bundled `apex_mcp` library

**Safety-net sweepers (all in `server.py`, no separate daemon):**

| Sweeper | Interval | What it does |
|---|---|---|
| Startup orphan reset | once, at boot | Any row still `PROCESSING` at boot is an orphan from a killed process → reset to `ERROR` |
| Orphan sweeper | every 3 s | Claims any row still `PENDING` > 5 s after submit — the rare case where the gateway trigger HTTP call failed — via the same atomic-claim pipeline |
| Stall sweeper | every 60 s | Resets a `PROCESSING` row with no progress for > 420 s (well past the in-worker 300 s tool guard) to `ERROR`, so the UI never spins forever |
| Session-files sweeper | every 5 min | Reconciles `work-area/sessions/` against `APAG_SESSIONS`: any on-disk session folder whose session row no longer exists is purged (cascade cleanup for deleted chats) |

**Concurrency model:** a global `MAX_CONCURRENT = 8` semaphore caps simultaneous Claude turns; a per-user `PER_USER_MAX = 2` semaphore (acquired *before* the global one) enforces fairness so a single user firing many heavy audits cannot starve everyone else. The Oracle connection pool is shared (`min=1`, `max=5`, WAIT get-mode).

### 3.3 File & Document Generation module (`file_tools.py`)

`src/file_tools.py` provides the agent's filesystem and document-generation surface. Every operation is strictly sandboxed to `work-area/sessions/<session_id>/` by a path-traversal guard (`_safe_path`), which resolves the target and rejects anything that escapes the session root. Standard subfolders — `generated/` (agent output), `scratch/` (working files), and `input/` (mirrored chat attachments) — are created **lazily**, only when output is actually produced, so an idle session never leaves a stray folder behind.

- Filenames are sanitized to ASCII, URL-safe segments (no spaces — the download relay would turn them into `+` and break lookups).
- All text written into Office documents passes through `_xml_safe`, which strips characters illegal in OOXML/XML (the #1 cause of "Word found unreadable content").
- Generated documents (docx/pptx/xlsx/html) carry the Accenture visual brand (purple `#A100FF` palette, Calibri/Graphik typography).

Full detail — tools, formats, endpoints, and the APEX relay — is in [§9 File & Document Generation Subsystem](#9-file--document-generation-subsystem).

### 3.4 MCP Server (`apex-mcp/`)

The MCP server is a purpose-built Python SSE daemon running at `127.0.0.1:8765`. It exposes 80+ tools that map directly to Oracle APEX App Builder operations. The agentic pipeline uses the **bundled `apex_mcp/` library** (imported directly by `src/tools.py`), which the agent is given as a **read-only** tool surface — `query_sql` is SELECT-only and every write/mutation entry point is excluded from the schemas exposed to Claude.

Tool categories:
- **Inspection** — `get_page`, `describe_page`, `list_regions`, `list_items`, `list_processes`, `list_tables`, etc.
- **Mutation** — `add_region`, `add_item`, `add_button`, `update_region`, `delete_page`, etc.
- **Generators** — `generate_crud`, `generate_dashboard`, `generate_login`, etc.
- **Utilities** — `execute_sql`, `query_sql`, `export_page`, `validate_app`, `diff_app`, etc.

### 3.5 Oracle Autonomous Database

All persistent state — sessions, conversation turns, queue rows, usage summaries, knowledge graph, and component ID reservations — lives in Oracle ADB, schema `CC_CONVERSION`. The API server connects using the wallet-based TLS thin driver. APEX connects natively via its own workspace DSN. Note that **agent-generated files are *not* stored in the database** — they live on the server filesystem under `work-area/sessions/<session_id>/` (see [§9](#9-file--document-generation-subsystem)).

### 3.6 Self-Learning and RAG Subsystem

The agent includes an optional self-learning pipeline (`self_learn.py`, `rag.py`, `ingest.py`, `knowledge_graph.py`):

- Notable responses are heuristically captured by `self_learn.maybe_capture()` after each turn
- Source documents (lessons-learned, strategies, patterns) are ingested and chunked into `APAG_KB_CHUNKS`
- 384-dimension embeddings are stored in `APAG_KB_VECTORS` with an Oracle Vector approximate nearest-neighbor index
- A knowledge graph (`APAG_KG_NODES` / `APAG_KG_EDGES`) tracks concept relationships and tool/error patterns
- Relevant retrieved chunks are injected into the system prompt to improve responses on similar future questions

### 3.7 Additional Pipeline Features

- **Cancel support** — the UI can set `APAG_CHAT_QUEUE.CANCEL_FLAG = 'Y'` (via the `APEX_CHAT_CANCEL` relay → `POST /api/chat/cancel`); the pipeline polls this during streaming and stops cleanly, saving partial text
- **Auto-title generation** — on the first turn of a new session, the pipeline calls Claude with `max_tokens=20` to generate a concise 3–5 word title (no extra user-visible delay)
- **Live context update** — `CTX_APP_ID` / `CTX_PAGE_ID` on the queue row are updated live as the agent calls MCP tools, so the UI can reflect which page is currently being read
- **Phase-aware stall guard** — each stream event is bounded by a budget (120 s awaiting an LLM token, 300 s awaiting a running tool); genuine silence past the budget aborts the turn to `ERROR` rather than spinning forever
- **Retry logic** — 3 total attempts per request (`MAX_RETRIES = 2`), 4-second delay (`RETRY_DELAY`) between retries; after 3 failures the row is marked `ERROR`
- **IDM coding-standards adherence** — at startup the agent loads `docs/CODING_STANDARDS.md` into its system prompt (`system_prompt.py`), so any SQL / PL/SQL / APEX naming it produces follows the workspace's IDM conventions (DB-object naming, PL/SQL style, etc.)

---

## 4. Database Schema

### 4.1 APAG_SESSIONS

Stores one row per conversation session.

| Column | Type | Description |
|---|---|---|
| `SESSION_ID` | VARCHAR2(36) | Primary key, UUID |
| `TITLE` | VARCHAR2(255) | Session display title (editable) |
| `CREATED_AT` | VARCHAR2(50) | ISO-8601 UTC timestamp string |
| `LAST_ACTIVE_AT` | VARCHAR2(50) | Updated on each new turn |
| `USER_NAME` | VARCHAR2(255) | APEX authenticated username (nullable for API callers) |
| `COMPACTED_AT` | VARCHAR2(50) | Set when session is compacted; NULL if never compacted |

**Indexes:** `LAST_ACTIVE_AT DESC` for recency ordering in the sidebar.

### 4.2 APAG_TURNS

Stores every message exchange (user and assistant) for all sessions.

| Column | Type | Description |
|---|---|---|
| `TURN_ID` | VARCHAR2(36) | Primary key, UUID |
| `SESSION_ID` | VARCHAR2(36) | FK to APAG_SESSIONS (ON DELETE CASCADE) |
| `ROLE` | VARCHAR2(20) | `user` or `assistant` |
| `CONTENT` | CLOB | Full message content |
| `TOKENS_IN` | NUMBER(10) | Input tokens charged for this turn |
| `TOKENS_OUT` | NUMBER(10) | Output tokens charged for this turn |
| `CREATED_AT` | VARCHAR2(50) | ISO-8601 UTC timestamp string |

**Indexes:** `SESSION_ID` for history reconstruction queries. History is capped to the last 40 turns (`_HISTORY_CAP`) when loading context for the AI; compaction uses the uncapped full history.

### 4.3 APAG_CHAT_QUEUE

The decoupling table between the APEX UI and the Python worker.

| Column | Type | Description |
|---|---|---|
| `REQUEST_ID` | VARCHAR2(40) | Primary key, UUID |
| `SESSION_ID` | VARCHAR2(40) | FK to APAG_SESSIONS (written back by worker on new sessions) |
| `USER_MESSAGE` | CLOB | The user's message text |
| `STATUS` | VARCHAR2(20) | `PENDING`, `PROCESSING`, `DONE`, `ERROR` |
| `RESPONSE` | CLOB | Final response (written on `DONE`) |
| `STREAM_TEXT` | CLOB | Accumulated streaming text (appended incrementally during processing) |
| `STREAM_SEQ` | NUMBER | Monotonically increasing; JS polls until no change |
| `STREAM_TOOLS` | VARCHAR2(4000) | Current tool label (e.g. "Reading page 5 of App 1000") |
| `ERROR_MSG` | VARCHAR2(4000) | Error message if `STATUS = 'ERROR'` |
| `CANCEL_FLAG` | VARCHAR2(1) | `Y` when user cancels; worker checks this and stops streaming |
| `FILE_DATA` | BLOB | Legacy single-file attachment (nullable; multi-file uses APAG_CHAT_FILES) |
| `FILE_NAME` | VARCHAR2(500) | Original filename (nullable) |
| `MIME_TYPE` | VARCHAR2(200) | MIME type (nullable) |
| `CTX_APP_ID` | NUMBER | Selected context app ID (updated live as worker navigates apps) |
| `CTX_PAGE_ID` | NUMBER | Selected context page ID (updated live) |
| `CTX_SCHEMA` | VARCHAR2(100) | Selected context schema |
| `USER_NAME` | VARCHAR2(255) | Authenticated username for daily budget checks |
| `CREATED_AT` | TIMESTAMP | Queue insertion time |
| `UPDATED_AT` | TIMESTAMP | Last worker write; used for stale-row detection |

**Indexes:** `STATUS, CREATED_AT` for worker polling; `REQUEST_ID` for APEX stream polling.

### 4.3a APAG_CHAT_FILES

Multi-file attachment table. Multiple files per request are stored here rather than on the queue row.

| Column | Type | Description |
|---|---|---|
| `FILE_ID` | NUMBER | Primary key, sequence-generated |
| `REQUEST_ID` | VARCHAR2(40) | FK to APAG_CHAT_QUEUE |
| `FILE_NAME` | VARCHAR2(500) | Original filename |
| `MIME_TYPE` | VARCHAR2(200) | MIME type |
| `FILE_DATA` | BLOB | Raw file bytes |
| `BYTE_SIZE` | NUMBER | File size in bytes |

> **Files on disk, not in the DB.** `APAG_CHAT_FILES` holds only the raw bytes of an *uploaded* attachment so the pipeline can forward it to Claude for the turn. The per-chat **file workspace** — everything the agent *generates* (docx/pptx/xlsx/html/md/csv), scratch files, and mirrored copies of uploads — lives on the **server filesystem** under `work-area/sessions/<session_id>/`, never in the database. Those folders are cleaned up by the session-files sweeper when the chat is deleted (see [§9](#9-file--document-generation-subsystem)).

### 4.4 Daily Token Budget

Daily token budgets are enforced by summing `TOKENS_IN + TOKENS_OUT` from `APAG_TURNS` (joined via `APAG_SESSIONS.USER_NAME`) for the current UTC date. No separate per-day table is required. The default daily limit is set by `AGENT_DAILY_TOKEN_LIMIT` (default 1,000,000). Per-user override rows can be stored in an `APAG_USER_LIMITS` table if deployed; without such a table, all users share the default limit.

Usage is also rolled up into `APAG_WEEKLY_USAGE` and `APAG_MONTHLY_USAGE` summary tables by the worker's `record_usage()` call after each turn.

### 4.5 Knowledge / RAG Tables

The self-learning and RAG subsystem uses a separate DDL group:

- `APAG_KB_DOCS` — ingested source documents (lessons, strategies, patterns, self-learned responses)
- `APAG_KB_CHUNKS` — text chunks split from documents at heading/paragraph boundaries
- `APAG_KB_VECTORS` — 384-dimension FLOAT32 embeddings (all-MiniLM-L6-v2) with Oracle Vector index
- `APAG_KG_NODES` / `APAG_KG_EDGES` — knowledge graph nodes and edges for concept relationships
- `APAG_MEMORY` — long-term memory store with Oracle 23ai `VECTOR(1536, FLOAT32)` column

### 4.6 APAG_RESERVATIONS

Tracks reserved APEX component IDs to prevent collisions across working copies.

| Column | Type | Description |
|---|---|---|
| `COMPONENT_ID` | NUMBER | Reserved component ID |
| `PARENT_APP_ID` | NUMBER | The application the reservation is for |

Used by the `list_reserved_ids` MCP tool. Every new page/region/item creation must check this table before assigning an ID.

---

## 5. Settings and Configuration

All configuration is driven by environment variables loaded from `apex-agent/.env` (gitignored). The `settings.py` module loads these at server startup and fails fast with a clear error if a required variable is missing.

### 5.1 Required Variables

| Variable | Description |
|---|---|
| `CLAUDE_API_KEY` | API key for Azure AI Foundry (or Anthropic direct) |
| `AZURE_ANTHROPIC_ENDPOINT` | Azure AI Foundry base URL for the Claude deployment |
| `DB_USER` | Oracle DB username (typically `CC_CONVERSION`) |
| `DB_PASSWORD` | Oracle DB password |
| `DB_DSN` | Oracle DSN (TNS alias or EZConnect string) |

### 5.2 Optional Variables (with defaults)

| Variable | Default | Description |
|---|---|---|
| `AGENT_MODEL` | `claude-opus-4-7` | Anthropic model ID |
| `AGENT_MAX_TOKENS` | `8192` | Max tokens per API response |
| `AGENT_DAILY_TOKEN_LIMIT` | `1000000` | Default per-user daily token cap (0 = unlimited) |
| `AGENT_COMPACT_THRESHOLD` | `60000` | `tokens_in` of last assistant turn before auto-compact triggers |
| `AGENT_HOST` | `0.0.0.0` | API server bind address |
| `AGENT_PORT` | `8766` | API server port (code default `8766`; the production `.env` sets **`5007`**, the port the OCI gateway forwards to) |
| `API_GATEWAY_KEY` | *(unset)* | Optional `x-api-key` gate — when set, all non-health requests must present this header (enforced in `server.py` `before_request`) |
| `APEX_WORKSPACE_NAME` | `CC_CONVERSION` | APEX workspace for MCP operations |
| `MCP_SSE_URL` | `http://127.0.0.1:8765/sse` | MCP daemon endpoint |
| `AGENT_DEBUG` | `0` | Set to `1` to enable Quart debug mode |

---

## 6. APEX On-Demand Processes Reference

All APEX On Demand processes are defined on App 500, Page 1. They are invoked via `apex.server.process()` AJAX calls from the page JavaScript (same-origin, so the global CSP allows them).

**Relay model.** Since v1.1, most of these processes are thin **relays**: rather than running the logic in PL/SQL, each one forwards its inputs server-side via `apex_web_service.make_rest_request` to the OCI API Gateway, which calls the matching endpoint on the Python API server (`server.py`), then returns the exact JSON the page JavaScript already expects. This is what lets the browser reach the Python backend despite the `default-src 'self'` CSP. The process → endpoint mapping:

| On-Demand process | Relays to (Python API) | Purpose |
|---|---|---|
| `APEX_CHAT_SUBMIT` | `POST /api/chat/submit` | Insert PENDING queue row, link files, fire async processing |
| `APEX_CHAT_STREAM` | `GET /api/chat/stream/<request_id>` | Poll accumulated stream text / tool markers / status |
| `APEX_CHAT_CANCEL` | `POST /api/chat/cancel` | Set `CANCEL_FLAG='Y'` on a PROCESSING row |
| `APEX_CHAT_POLL` | `GET /api/chat/status/<request_id>` | Final completion status + response |
| `APEX_FS` | `GET /api/fs/<sid>/list` + `POST /api/fs/<sid>/{mkdir,rename,move,copy,delete}` | File-explorer dispatcher (list + folder/file operations) |
| `APEX_FS_DOWNLOAD` | `GET /api/files/<sid>/<path>` | Fetch a generated file, base64-relay it to the browser |
| `APEX_FS_UPLOAD` | `POST /api/fs/<sid>/upload` | Upload any file into the session workspace |

The chat/session process contracts below are unchanged from the browser's point of view; the file-workspace processes (`APEX_FS*`) are new in v1.1 and documented in [§9](#9-file--document-generation-subsystem).

### 6.1 APEX_CHAT_SUBMIT

**Type:** On Demand (AJAX)  
**Purpose:** Relays to `POST /api/chat/submit`, which validates the user's daily token budget, inserts a new row into `APAG_CHAT_QUEUE` with `STATUS='PENDING'`, links any uploaded files, **fires the in-process background turn** (`_process_request_bg`), and returns the `REQUEST_ID` to the client. The browser then polls `APEX_CHAT_STREAM` for live tokens.  
**Inputs:** `P1_MESSAGE`, `P1_FILE_IDS` (uploaded `APAG_CHAT_FILES` ids), `P1_CTX_APP_ID`, `P1_CTX_PAGE_ID`, `P1_CTX_SCHEMA`, `P1_USER`  
**Outputs:** JSON `{ request_id: '...', error: null }`  
**Guard:** Checks cumulative `TOKENS_IN + TOKENS_OUT` for the current calendar day against the daily limit. Rejects with HTTP 429-equivalent JSON if exceeded.

### 6.2 APEX_CHAT_STREAM

**Type:** On Demand (AJAX)  
**Purpose:** Streaming poll — relays to `GET /api/chat/stream/<request_id>`, returning the current accumulated `STREAM_TEXT` (or the delta beyond a supplied `from` offset), `STREAM_SEQ`, tool markers, live context, and status for a given `REQUEST_ID`. Called on a timer by the client until `STATUS = 'DONE'` or `STATUS = 'ERROR'`.  
**Inputs:** `P1_REQUEST_ID`, `P1_LAST_SEQ` (last `STREAM_SEQ` seen), optional `from` char offset  
**Outputs:** JSON `{ stream_seq, status, stream_text|final, stream_tools, ctx, session_id }`

### 6.3 APEX_SESSION_LOAD

**Type:** On Demand (AJAX)  
**Purpose:** Loads the full turn history for a session into the chat area on session switch.  
**Inputs:** `P1_SESSION_ID`  
**Outputs:** JSON array of `{ role, content, created_at }`

### 6.4 APEX_SESSIONS_LIST

**Type:** On Demand (AJAX)  
**Purpose:** Returns the sidebar session list for the current authenticated user, ordered by `LAST_ACTIVE_AT DESC`.  
**Outputs:** JSON array of `{ session_id, title, last_active_at, compacted_at }`

### 6.5 APEX_SESSION_COMPACT

**Type:** On Demand (AJAX)  
**Purpose:** Triggers session compaction — synthesises the conversation history into a summary and replaces the turn list.  
**Inputs:** `P1_SESSION_ID`  
**Outputs:** JSON `{ ok: true, summary_preview: '...' }`

### 6.6 APEX_SESSION_RENAME

**Type:** On Demand (AJAX)  
**Purpose:** Updates `APAG_SESSIONS.TITLE` for a given session.  
**Inputs:** `P1_SESSION_ID`, `P1_NEW_TITLE`  
**Outputs:** JSON `{ ok: true }`

### 6.7 APEX_SESSION_DELETE

**Type:** On Demand (AJAX)  
**Purpose:** Soft-deletes (or hard-deletes) a session and all its turns. Requires the session to belong to the authenticated user.  
**Inputs:** `P1_SESSION_ID`  
**Outputs:** JSON `{ ok: true }`

### 6.8 APEX_USAGE_STATS

**Type:** On Demand (AJAX)  
**Purpose:** Returns token usage for the daily budget bar and context window donut meter.  
**Outputs:** JSON `{ context_tokens: N, context_pct: N, daily_tokens: N, daily_pct: N, daily_limit: N }`

### 6.9 APEX_APPS_LIST

**Type:** On Demand (AJAX)  
**Purpose:** Returns the list of APEX applications available in the workspace for the context selector dropdown.  
**Outputs:** JSON array of `{ app_id, app_name }`

### 6.10 APEX_PAGES_LIST

**Type:** On Demand (AJAX)  
**Purpose:** Returns the pages for a given application for the context selector dropdown.  
**Inputs:** `P1_CTX_APP_ID`  
**Outputs:** JSON array of `{ page_id, page_name }`

### 6.11 APEX_SCHEMAS_LIST

**Type:** On Demand (AJAX)  
**Purpose:** Returns available database schemas for the context selector dropdown.  
**Outputs:** JSON array of `{ schema_name }`

### 6.12 APEX_FS

**Type:** On Demand (AJAX) — *new in v1.1*  
**Purpose:** File-explorer dispatcher for the per-chat workspace. Relays list and folder/file operations to the Python file-system API: `GET /api/fs/<sid>/list` and `POST /api/fs/<sid>/{mkdir,rename,move,copy,delete}`.  
**Inputs:** `P1_SESSION_ID`, an operation selector, and op-specific args (`path`, `new_name`, `src`, `dest_dir`).  
**Outputs:** JSON from the corresponding endpoint (directory listing with `download_url`s, or `{ ok: true, ... }`).

### 6.13 APEX_FS_DOWNLOAD

**Type:** On Demand (AJAX) — *new in v1.1*  
**Purpose:** Fetches a generated file from `GET /api/files/<sid>/<path>`, then uses `apex_web_service.blob2clobbase64` to base64-relay the bytes back to the browser (the browser cannot hit the file endpoint cross-origin under the CSP).  
**Inputs:** `P1_SESSION_ID`, `P1_PATH`  
**Outputs:** JSON `{ name, mime, b64 }` the client decodes into a download.

### 6.14 APEX_FS_UPLOAD

**Type:** On Demand (AJAX) — *new in v1.1*  
**Purpose:** Uploads an arbitrary user file into the session workspace via `POST /api/fs/<sid>/upload`.  
**Inputs:** `P1_SESSION_ID`, `P1_FOLDER`, `P1_NAME`, `P1_B64` (base64, optional `data:` prefix)  
**Outputs:** JSON `{ ok: true, path, name, size, download_url }`

---

## 7. Token Management System

Apex Agent implements a dual-layer token management system to protect both the per-request context window and the per-user daily budget.

### 7.1 Context Window Meter

- **Maximum context:** 200,000 tokens (Claude Opus 4.7 limit)
- **Auto-compact threshold:** `AGENT_COMPACT_THRESHOLD` (default 150,000 tokens)
- **Display:** Orange donut chart in the top-right corner of the chat UI
- **Hover tooltip:** Shows raw token count and approximate cost in USD
- **Data source:** `APEX_USAGE_STATS` process; refreshed after every response

When the accumulated context for the active session reaches the threshold, the worker automatically triggers session compaction before submitting the next API call, preventing context overflow errors.

### 7.2 Daily Budget Bar

- **Default limit:** 1,000,000 tokens/day per user
- **Override table:** `APAG_USER_LIMITS` (per-user row)
- **Display:** Green horizontal progress bar below the context donut
- **Reset:** Midnight UTC (rolling 24-hour window based on `CREATED_AT`)
- **Guard location:** `APEX_CHAT_SUBMIT` process (server-side) AND worker pre-check

The server-side guard in `APEX_CHAT_SUBMIT` sums `TOKENS_IN + TOKENS_OUT` for the current user over the past 24 hours from `APAG_TURNS` and rejects the request with a descriptive error message if the sum would exceed the limit. This prevents the queue from being polluted with requests that will never be served.

### 7.3 Session Compaction

Compaction is a Claude-assisted summarisation operation that:

1. Sends the full turn history to Claude with a system prompt instructing it to produce a dense, structured summary
2. Replaces all turns in `APAG_TURNS` for the session with two rows: a synthetic `user` turn containing the original first message, and an `assistant` turn containing the compact summary
3. Updates `APAG_SESSIONS.COMPACTED_AT` to the current timestamp
4. Returns a short preview of the summary to the UI

The compacted session retains full conversational context in a fraction of the token count. The compact dot indicator (●) appears next to the session name in the sidebar.

### 7.4 Manual vs Auto Compact

| Trigger | Mechanism |
|---|---|
| User-initiated | Compact button on session row in sidebar → `APEX_SESSION_COMPACT` |
| Auto-triggered | Worker detects `context_tokens >= AGENT_COMPACT_THRESHOLD` before next API call |

Auto-compact is transparent — the user sees a brief pause, then the response continues.

---

## 8. File Upload System

### 8.1 Supported MIME Types

| Category | Types |
|---|---|
| Images | `image/jpeg`, `image/png`, `image/gif`, `image/webp` |
| Documents | `application/pdf` |
| Word | `application/vnd.openxmlformats-officedocument.wordprocessingml.document` (.docx) |
| Excel | `application/vnd.openxmlformats-officedocument.spreadsheetml.sheet` (.xlsx) |
| PowerPoint | `application/vnd.openxmlformats-officedocument.presentationml.presentation` (.pptx) |
| Text | `text/plain`, `text/csv`, `text/html`, `text/markdown` |
| Data / Code | `application/json`, `application/sql`, `text/x-sql` |

Office documents (DOCX, XLSX, PPTX) and text files are extracted server-side to plain text using `python-docx`, `openpyxl`, and `python-pptx` respectively. Extracted text is capped at 200,000 characters to protect the context window.

### 8.2 Upload Flow

1. User selects one or more files via the attach button
2. JavaScript reads each file using `FileReader.readAsDataURL()`
3. File bytes and metadata are stored as hidden form data
4. On send, `APEX_CHAT_SUBMIT` inserts the queue row and the attached files into `APAG_CHAT_FILES` (one row per file)
5. The worker queries `APAG_CHAT_FILES` for all files linked to the request and calls `_build_attachment_blocks()` per file:
   - **Images** → Anthropic vision block (`type: "image"`, `source.type: "base64"`)
   - **PDF** → document block (`type: "document"`, `source.media_type: "application/pdf"`)
   - **DOCX** → extracted text via `python-docx`, wrapped with untrusted-data boundary
   - **XLSX** → extracted CSV-like text via `openpyxl`
   - **PPTX** → extracted slide text via `python-pptx`
   - **Text / JSON / SQL / Markdown** → decoded UTF-8, wrapped with untrusted-data boundary
6. Attachment blocks are prepended to the user message content array sent to the Claude API
7. Legacy fallback: if `APAG_CHAT_FILES` has no rows, the worker reads `APAG_CHAT_QUEUE.FILE_DATA` (single-file path)

### 8.3 Image Resizing

Before encoding, JavaScript resizes images client-side using an offscreen `<canvas>`:
- Maximum dimension: 1568px (longest edge)
- Aspect ratio preserved
- Output format: `image/jpeg` at 0.85 quality
- This reduces payload size before the base64 is generated

### 8.4 Size Limits

- Maximum file size: **15 MB** (enforced client-side before upload)
- Image persistence cap: ~1 MB base64 per image for inline storage in turn content (larger images are referenced but not stored inline)
- Extracted text cap: 200,000 characters per file (Office/text types are truncated server-side beyond this limit)

### 8.5 Attachment Mirroring into the File Workspace

Two upload paths feed the same per-chat file workspace (`work-area/sessions/<session_id>/`, see [§9](#9-file--document-generation-subsystem)):

- **Chat attachments** — when the pipeline processes a turn, `worker._process` mirrors each uploaded file into the session's `input/` subfolder via `file_tools.save_input_file` (best-effort, idempotent by name+size), so attachments appear in the Files explorer next to generated output. This is a *copy for convenience* — the authoritative bytes for the Claude turn still come from `APAG_CHAT_FILES`.
- **Explorer uploads** — the Files panel can push an arbitrary file straight into the workspace via `APEX_FS_UPLOAD` → `POST /api/fs/<sid>/upload` (limit ~25 MB, base64 body with optional `data:` prefix), independent of a chat turn.

When a chat session is deleted, the whole session folder — including mirrored `input/` files and everything under `generated/` and `scratch/` — is purged by the session-files sweeper, so uploads and generated files never outlive their conversation.

---

## 9. File & Document Generation Subsystem

New in v1.1, the agent can produce real, downloadable files during a conversation and manage them in a per-chat workspace. The implementation is `src/file_tools.py`; the agent-facing tools are registered in `src/tools.py`; the HTTP surface is in `src/server.py`; and the browser reaches it through the `APEX_FS*` relay processes.

### 9.1 The Per-Chat Workspace

Every session gets an isolated folder on the server filesystem:

```
work-area/sessions/<session_id>/
  generated/     — docx, pptx, xlsx, html, md, csv produced by the agent
  scratch/       — intermediate working files during multi-step tasks
  input/         — mirrored copies of user chat attachments
```

- **Sandboxing.** All operations resolve their target with `file_tools._safe_path`, which rejects any path that escapes the session root (path-traversal guard). A session id containing `/` or `..` is rejected outright.
- **Lazy creation.** The subfolders are created only when output is first produced (`create=True`), so opening or listing an empty session never leaves a stray folder behind.
- **Filesystem, not DB.** These files live only on disk under `work-area/sessions/<sid>/` — they are never stored in the database.
- **Lifecycle.** Deleting the chat purges the folder (session-files sweeper, [§3.2](#32-python-api-server-serverpy--in-process-agentic-pipeline)).

### 9.2 Agent Tools

Registered in `TOOL_SCHEMAS` and routed by `dispatch()` in `tools.py`. Crucially, `dispatch(name, args, *, session_id=...)` threads the **`session_id` as a keyword the model never supplies** — the agent can only ever act inside its own session's sandbox.

| Tool | Purpose |
|---|---|
| `generate_document` | Generate a formatted file: `md`, `txt`, `csv`, `html`, `docx`, `pptx`, `xlsx`. Accepts a plain string or a structured dict; returns a `download_url`. |
| `write_file` | Write or append text to a file in the workspace (creates parent dirs). |
| `read_file` | Read a text file inline (≤ 2 MB; larger returns a download URL). |
| `list_directory` | List files/folders in the workspace (never materializes an empty root). |
| `delete_file` | Delete a single file. |
| `create_directory` | Create a folder (and parents) to organize output. |

### 9.3 Document Formats & Branding

`generate_document` supports **md, txt, csv, html, docx, pptx, xlsx**. The rich Office/HTML formats are produced with:

- **`python-docx`** — Word documents with a branded header band, themed Heading 1–3 styles, and shaded, banded tables.
- **`python-pptx`** — 16:9 PowerPoint decks with a branded title slide, content slides, footer, and slide numbers.
- **`openpyxl`** — Excel workbooks with a title row, styled headers, banded rows, auto-sized columns, and frozen panes.

All output uses the **Accenture visual brand** (primary purple `#A100FF`, dark `#460073`, tinted backgrounds `#F7F0FF`, Calibri/Graphik typography). Two robustness measures matter:

- **XML sanitization** — every string written into an Office file passes through `_xml_safe`, stripping characters illegal in OOXML (the usual cause of "Word found unreadable content"). Table-cell shading is applied with schema-correct `<w:shd>` placement.
- **URL-safe filenames** — `_safe_name` / `_clean_filename` reduce names to ASCII `[A-Za-z0-9._-]` with no spaces, because the download relay URL-encodes spaces to `+` and would otherwise fail the path lookup. Name collisions get a `_copy`/`_copyN` suffix.

### 9.4 HTTP Endpoints (`server.py`)

| Endpoint | Method | Purpose |
|---|---|---|
| `/api/fs/<sid>/list` | GET | List a workspace directory |
| `/api/fs/<sid>/mkdir` | POST | Create a folder |
| `/api/fs/<sid>/rename` | POST | Rename a file/folder in place |
| `/api/fs/<sid>/move` | POST | Move into a destination folder |
| `/api/fs/<sid>/copy` | POST | Copy (auto-suffix on collision) |
| `/api/fs/<sid>/delete` | POST | Delete a file/folder (recursive for folders) |
| `/api/fs/<sid>/upload` | POST | Upload any file into the workspace (~25 MB cap) |
| `/api/fs/<sid>/purge` | POST | Delete the session's entire workspace folder |
| `/api/files/<sid>/<path>` | GET | Binary download of a generated file (path-traversal-guarded, `Content-Disposition: attachment`) |

### 9.5 APEX Relay

The browser cannot call any `/api/*` endpoint cross-origin (global CSP `default-src 'self'`). The Files UI on App 500 / Page 1 therefore goes through three server-side relay processes, all forwarding via `apex_web_service.make_rest_request` through the OCI gateway:

- **`APEX_FS`** — dispatcher for list / mkdir / rename / move / copy / delete.
- **`APEX_FS_DOWNLOAD`** — fetches the file from `/api/files/...` and base64-relays it to the browser with `apex_web_service.blob2clobbase64`.
- **`APEX_FS_UPLOAD`** — pushes an uploaded file to `/api/fs/<sid>/upload`.

See [§6.12–6.14](#612-apex_fs) for the process contracts.

---

## 10. Security Model

### 10.1 APEX Authentication

All requests to APEX On Demand processes are authenticated via the standard APEX session cookie. The APEX runtime validates the session on every request. The Python API server is never directly exposed to the browser — the global CSP (`default-src 'self'`) blocks cross-origin browser calls, so every request reaches Python only through a server-side APEX relay via the OCI gateway. An optional `x-api-key` gate (`API_GATEWAY_KEY`) can require a shared secret on the gateway hop for all non-health endpoints.

### 10.2 Per-User Token Limits

The `APEX_CHAT_SUBMIT` relay runs under the authenticated APEX user context. It reads `APP_USER` (the authenticated username) and passes it as the key for both the daily budget check and the `USER_NAME` column in queue/turn rows. A user cannot submit requests on behalf of another user.

### 10.3 Credential Isolation

- `apex-agent/.env` is listed in `.gitignore` and must never be committed
- The CLAUDE_API_KEY / AZURE_ANTHROPIC_ENDPOINT are loaded only at server startup
- APEX processes never have access to API keys — they only relay to the gateway and write to the database queue
- The MCP server's Oracle credentials are also in `.env`, separate from the API-server credentials

### 10.4 Server-Side Token Guard

Daily-budget checks run server-side (`_check_daily_limit` in `server.py`, plus the pipeline's pre-check in `worker._process`) — they are not bypassable by client-side manipulation. Even a raw AJAX call to `APEX_CHAT_SUBMIT` hits the guard before a turn is processed; a request over budget is rejected with a 429-equivalent JSON error.

### 10.5 Workspace Sandboxing

File operations are confined to the caller's own session folder: `dispatch()` supplies the `session_id` (the model never provides it) and `file_tools._safe_path` rejects any path that escapes `work-area/sessions/<session_id>/`. Combined with the per-chat purge on delete, one conversation can neither read nor write another's files.

### 10.6 MCP Safety

The agent's `apex_mcp` tool surface is **read-only** (`query_sql` is SELECT-only; write entry points are excluded). Any actual APEX mutation performed outside the agent goes through the working-copy protocol: mutations are applied to a working copy of the application, not the live production app, and are diffed and explicitly approved before being merged back.

---

## 11. Deployment and Operations

### 11.1 Starting the Stack

The runtime consists of two long-lived processes (APEX itself is always running):

```bash
# 1. Start the MCP daemon
apex-mcp/scripts/start-daemon.sh start

# 2. Start the API server (Quart + Hypercorn, port 5007)
bash apex-agent/start.sh          # sets up the venv and runs src/server.py

# (Optional) a fallback worker poller — the server no longer requires it
apex-agent/scripts/watch-worker.sh
```

The API server runs its own in-process sweepers (orphan / stall / session-files) and the agentic pipeline, so no separate worker daemon is needed for normal operation.

### 11.2 watch-worker.sh (optional fallback)

The watchdog script wraps the optional `worker.py` fallback poller and provides self-healing:

- Restarts the worker if it exits with a non-zero code
- Writes restart events to `apex-agent/logs/worker.log`
- Exits cleanly on SIGTERM (systemd-friendly)

```bash
# Check the running processes
ps aux | grep -E 'server.py|worker.py'

# View logs
tail -f /home/idmbe/apex-agent/logs/worker.log
```

### 11.3 MCP Daemon Management

```bash
apex-mcp/scripts/start-daemon.sh start    # Start daemon
apex-mcp/scripts/start-daemon.sh stop     # Stop daemon
apex-mcp/scripts/start-daemon.sh restart  # Restart (required after code changes)
apex-mcp/scripts/start-daemon.sh status   # Check health

# Verify SSE endpoint is responding
curl -I http://127.0.0.1:8765/sse
```

**Important:** Code changes to `apex_mcp/*.py` require a daemon restart. The long-lived process does not auto-reload.

### 11.4 Systemd Integration (Recommended)

For production deployments, both the API server (`start.sh` / `src/server.py`) and the MCP daemon should be registered as systemd services with `Restart=on-failure` and `RestartSec=5`.

### 11.5 Log Locations

| Component | Log Path |
|---|---|
| API server / worker | `/home/idmbe/apex-agent/logs/worker.log` |
| MCP daemon | `/home/idmbe/apex-ai-agent/apex-mcp/logs/daemon.log` |
| APEX error log | APEX workspace Administration → Monitor → Logs |

---

## 12. Error Handling Patterns

### 12.1 Pipeline-Level Errors

`_process_request_bg` runs each turn under a `try/except` with retries (`_PROC_RETRIES`). On unrecoverable failure:
1. The queue row `STATUS` is set to `'ERROR'` (`worker._fail`)
2. The error message is written to `APAG_CHAT_QUEUE.ERROR_MSG`
3. The error is logged
4. The failure is isolated to that request — other in-flight turns and the sweepers keep running

### 12.2 Claude API Errors

| Error | Handling |
|---|---|
| Rate limit (429) | Backoff, up to 3 total attempts (`MAX_RETRIES = 2`, `RETRY_DELAY = 4 s`) |
| Context overflow | Auto-compact triggered before the next API call |
| Network timeout / stall | Phase-aware stall guard (120 s LLM / 300 s tool) aborts the turn; row set to ERROR |
| Invalid API key | Server logs a critical error at startup |

### 12.3 APEX Process Errors

APEX On Demand processes return structured JSON on both success and failure:
```json
{ "error": "Daily token limit exceeded. Resets at midnight UTC." }
```
The JavaScript `send()` function checks for `response.error` before updating the UI.

### 12.4 MCP Tool Errors

When an MCP tool call returns an error, the pipeline includes the error text in the conversation as a tool result with `is_error: true`. Claude then explains the failure to the user in plain language rather than crashing.

### 12.5 Database Connection Errors

The shared Oracle pool (`apex_mcp.db`) reconnects on transient failure with exponential backoff (capped at 60 s/attempt, ~8 attempts) so an idle-stopped Autonomous DB can come back without the process giving up.

### 12.6 Stuck-Request Recovery

Because processing is in-process, a crash or restart could otherwise leave a row stuck in `PROCESSING`. The sweepers in `server.py` recover it: the startup reset flips every `PROCESSING` row to `ERROR`, the stall sweeper clears any row with no progress past its budget, and the orphan sweeper re-claims any `PENDING` row a failed gateway trigger missed. From the browser, `APEX_CHAT_STREAM` surfaces the `ERROR` status so the UI shows a message instead of spinning forever.

### 12.7 Client-Side Error Callbacks

The JS poll loop handles:
- `status: 'ERROR'` with a message — displays the error in a red bubble in the chat area
- Fetch failure (network error) — shows "Connection lost. Please refresh." toast
- Extended silence — triggers a "Still processing..." spinner message

---

*End of Technical Documentation*
