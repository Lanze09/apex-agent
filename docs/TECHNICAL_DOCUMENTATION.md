# Apex Agent — Technical Documentation

**Version:** 1.0.1  
**Last Updated:** July 30, 2026  
**Maintained by:** Lanze Avellanoza, Accenture  

---

## Table of Contents

1. [Introduction and Purpose](#1-introduction-and-purpose)
2. [Technology Stack](#2-technology-stack)
3. [Component Overview](#3-component-overview)
4. [Database Schema](#4-database-schema)
5. [Settings and Configuration](#5-settings-and-configuration)
6. [APEX Processes Reference](#6-apex-processes-reference)
7. [Token Management System](#7-token-management-system)
8. [File Upload System](#8-file-upload-system)
9. [Security Model](#9-security-model)
10. [Deployment and Operations](#10-deployment-and-operations)
11. [Error Handling Patterns](#11-error-handling-patterns)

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

---

## 2. Technology Stack

| Layer | Technology | Version / Notes |
|---|---|---|
| Frontend UI | Oracle APEX | 24.2, App 500, Page 1 |
| UI Script | chat.js (APEX static file) | ~126 KB IIFE; `window.__apagBoot`; file_id 900000000000000134 (App 134 WC), same on App 500 |
| UI Animation | lottie-web v5.12.2 | `lottie.min.js` served as APEX static file (not CDN); file_id 900000000000001301 |
| AI Model | Claude Opus | 4.7, hosted on Azure AI Foundry |
| AI SDK | python-anthropic | Latest stable, Azure transport |
| Backend Worker | Python | 3.x, asyncio queue worker (`worker.py`) |
| HTTP Server | Quart (async Flask) | SSE streaming on port 8766; `quart-cors` for CORS |
| MCP Server | Custom Python SSE daemon | Port 8765, 80+ APEX tools |
| Database | Oracle Autonomous Database | CC_CONVERSION schema |
| DB Driver | python-oracledb (thin mode) | ADB wallet-based TLS |
| Process Manager | watch-worker.sh | Bash watchdog script |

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

The page communicates with the backend exclusively through Oracle APEX `ON_DEMAND` processes (AJAX calls via `apex.server.process()`), not direct HTTP to the Python worker. This keeps the architecture entirely within the APEX authentication boundary.

### 3.2 Python Worker (`worker.py`)

The worker is a long-running async Python process that:

1. Polls `APAG_CHAT_QUEUE` for rows with `STATUS = 'PENDING'`
2. Loads the full conversation history from `APAG_TURNS` for the given session
3. Calls the Claude API via `anthropic.Anthropic(base_url=AZURE_ENDPOINT)`
4. Streams the response, writing partial tokens back to `APAG_CHAT_QUEUE.RESPONSE` with incrementing `SEQUENCE_NUM`
5. On completion, writes all turns to `APAG_TURNS`, updates token counts, and marks the queue row `STATUS = 'DONE'`

The worker also handles:
- Auto-compact trigger when context tokens exceed `AGENT_COMPACT_THRESHOLD` (default 150K of the 200K window)
- File/image data forwarding to the Claude messages API vision block
- MCP tool call execution (the worker holds a persistent SSE connection to the MCP daemon)

### 3.3 MCP Server (`apex-mcp/`)

The MCP server is a purpose-built Python SSE daemon running at `127.0.0.1:8765`. It exposes 80+ tools that map directly to Oracle APEX App Builder operations. The worker connects to it once at startup and maintains the connection for the lifetime of the process.

Tool categories:
- **Inspection** — `get_page`, `describe_page`, `list_regions`, `list_items`, `list_processes`, `list_tables`, etc.
- **Mutation** — `add_region`, `add_item`, `add_button`, `update_region`, `delete_page`, etc.
- **Generators** — `generate_crud`, `generate_dashboard`, `generate_login`, etc.
- **Utilities** — `execute_sql`, `query_sql`, `export_page`, `validate_app`, `diff_app`, etc.

### 3.4 Oracle Autonomous Database

All persistent state — sessions, conversation turns, queue rows, usage summaries, knowledge graph, and component ID reservations — lives in Oracle ADB, schema `CC_CONVERSION`. The worker connects using the wallet-based TLS thin driver. APEX connects natively via its own workspace DSN.

### 3.5 Self-Learning and RAG Subsystem

The agent includes an optional self-learning pipeline (`self_learn.py`, `rag.py`, `ingest.py`, `knowledge_graph.py`):

- Notable responses are heuristically captured by `self_learn.maybe_capture()` after each turn
- Source documents (lessons-learned, strategies, patterns) are ingested and chunked into `APAG_KB_CHUNKS`
- 384-dimension embeddings are stored in `APAG_KB_VECTORS` with an Oracle Vector approximate nearest-neighbor index
- A knowledge graph (`APAG_KG_NODES` / `APAG_KG_EDGES`) tracks concept relationships and tool/error patterns
- Relevant retrieved chunks are injected into the system prompt to improve responses on similar future questions

### 3.6 Additional Worker Features (v1.0.1)

- **Cancel support** — the UI can set `APAG_CHAT_QUEUE.CANCEL_FLAG = 'Y'`; the worker polls this during streaming and stops cleanly, saving partial text
- **Auto-title generation** — on the first turn of a new session, the worker calls Claude with `max_tokens=20` to generate a concise 3–5 word title (no extra user-visible delay)
- **Live context update** — `CTX_APP_ID` / `CTX_PAGE_ID` on the queue row are updated live as the worker calls MCP tools, so the UI can reflect which page is currently being read
- **Retry logic** — 3 total attempts per request (2 retries), 4-second delay between retries; after 3 failures the row is marked `ERROR`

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

All configuration is driven by environment variables loaded from `apex-agent/.env` (gitignored). The `settings.py` module loads these at worker startup and fails fast with a clear error if a required variable is missing.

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
| `AGENT_HOST` | `0.0.0.0` | Worker HTTP server bind address |
| `AGENT_PORT` | `8766` | Worker HTTP server port |
| `APEX_WORKSPACE_NAME` | `CC_CONVERSION` | APEX workspace for MCP operations |
| `MCP_SSE_URL` | `http://127.0.0.1:8765/sse` | MCP daemon endpoint |
| `AGENT_DEBUG` | `0` | Set to `1` to enable Quart debug mode |

---

## 6. APEX Processes Reference

All APEX On Demand processes are defined on App 500, Page 1. They are invoked via `apex.server.process()` AJAX calls from the page JavaScript.

### 6.1 APEX_CHAT_SUBMIT

**Type:** On Demand (AJAX)  
**Purpose:** Validates the user's daily token budget, inserts a new row into `APAG_CHAT_QUEUE` with `STATUS='PENDING'`, and returns the `REQUEST_ID` to the client.  
**Inputs:** `P1_MESSAGE`, `P1_FILE_DATA`, `P1_FILE_NAME`, `P1_MIME_TYPE`, `P1_CTX_APP_ID`, `P1_CTX_PAGE_ID`, `P1_CTX_SCHEMA`  
**Outputs:** JSON `{ request_id: '...', error: null }`  
**Guard:** Checks cumulative `TOKENS_IN + TOKENS_OUT` for the current calendar day against `APAG_USER_LIMITS.DAILY_LIMIT`. Rejects with HTTP 429-equivalent JSON if exceeded.

### 6.2 APEX_CHAT_STREAM

**Type:** On Demand (AJAX)  
**Purpose:** Streaming poll — returns the current accumulated `RESPONSE` text and `SEQUENCE_NUM` for a given `REQUEST_ID`. Called on a timer by the JS `streamPoll()` function until `STATUS = 'DONE'` or `STATUS = 'ERROR'`.  
**Inputs:** `P1_REQUEST_ID`, `P1_LAST_SEQ` (last sequence number seen)  
**Outputs:** JSON `{ delta: '...', sequence: N, done: false, error: null }`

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

---

## 9. Security Model

### 9.1 APEX Authentication

All requests to APEX On Demand processes are authenticated via the standard APEX session cookie. The APEX runtime validates the session on every request. The Python worker is never directly exposed to the browser — it communicates exclusively via the Oracle database queue.

### 9.2 Per-User Token Limits

The `APEX_CHAT_SUBMIT` process runs under the authenticated APEX user context. It reads `APP_USER` (the authenticated username) and uses it as the key for both the daily budget check and the `USER_NAME` column in queue/turn rows. A user cannot submit requests on behalf of another user.

### 9.3 Credential Isolation

- `apex-agent/.env` is listed in `.gitignore` and must never be committed
- The CLAUDE_API_KEY / AZURE_ANTHROPIC_ENDPOINT are loaded only at worker startup
- APEX processes never have access to API keys — they only write to the database queue
- The MCP server's Oracle credentials are also in `.env`, separate from the worker credentials

### 9.4 Server-Side Token Guard

Token budget checks are enforced in the APEX PL/SQL process body — they are not bypassable by a client-side manipulation. Even if a user were to craft a raw AJAX call to `APEX_CHAT_SUBMIT`, the PL/SQL guard would run before the row is inserted.

### 9.5 MCP Safety

All MCP write operations (mutations) go through the working-copy protocol: mutations are applied to a working copy of the application, not the live production app. The working copy is diffed and the user must explicitly approve before the changes are merged back.

---

## 10. Deployment and Operations

### 10.1 Starting the Stack

The full stack consists of three independent processes:

```bash
# 1. Start the MCP daemon
apex-mcp/scripts/start-daemon.sh start

# 2. Start the worker (with watchdog)
apex-agent/scripts/watch-worker.sh

# 3. (APEX is always running — no action needed)
```

### 10.2 watch-worker.sh

The watchdog script wraps `worker.py` and provides self-healing:

- Restarts the worker if it exits with a non-zero code
- Maximum restart attempts: **10** before giving up
- Cooldown between restarts: **5 seconds**
- Writes restart events to `apex-agent/logs/worker.log`
- Exits cleanly on SIGTERM (systemd-friendly)

```bash
# Check worker status
ps aux | grep worker.py

# View logs
tail -f /home/idmbe/apex-agent/logs/worker.log
```

### 10.3 MCP Daemon Management

```bash
apex-mcp/scripts/start-daemon.sh start    # Start daemon
apex-mcp/scripts/start-daemon.sh stop     # Stop daemon
apex-mcp/scripts/start-daemon.sh restart  # Restart (required after code changes)
apex-mcp/scripts/start-daemon.sh status   # Check health

# Verify SSE endpoint is responding
curl -I http://127.0.0.1:8765/sse
```

**Important:** Code changes to `apex_mcp/*.py` require a daemon restart. The long-lived process does not auto-reload.

### 10.4 Systemd Integration (Recommended)

For production deployments, both the watchdog and the MCP daemon should be registered as systemd services with `Restart=on-failure` and `RestartSec=5`.

### 10.5 Log Locations

| Component | Log Path |
|---|---|
| Worker | `/home/idmbe/apex-agent/logs/worker.log` |
| MCP daemon | `/home/idmbe/apex-ai-agent/apex-mcp/logs/daemon.log` |
| APEX error log | APEX workspace Administration → Monitor → Logs |

---

## 11. Error Handling Patterns

### 11.1 Worker-Level Errors

The worker wraps every queue-row processing loop in a broad `try/except`. On exception:
1. The queue row `STATUS` is set to `'ERROR'`
2. The exception message is written to `APAG_CHAT_QUEUE.RESPONSE`
3. The error is logged to `worker.log`
4. The worker continues to the next queue row — it does not crash

### 11.2 Claude API Errors

| Error | Handling |
|---|---|
| Rate limit (429) | Exponential backoff, up to 3 retries |
| Context overflow | Auto-compact triggered, request re-submitted |
| Network timeout | Queue row set to ERROR, user sees "Request timed out" |
| Invalid API key | Worker logs critical error, exits (watchdog restarts) |

### 11.3 APEX Process Errors

APEX On Demand processes return structured JSON on both success and failure:
```json
{ "error": "Daily token limit exceeded. Resets at midnight UTC." }
```
The JavaScript `send()` function checks for `response.error` before updating the UI.

### 11.4 MCP Tool Errors

When an MCP tool call returns an error, the worker includes the error text in the conversation as a tool result with `is_error: true`. Claude then explains the failure to the user in plain language rather than crashing.

### 11.5 Database Connection Errors

If the worker loses its Oracle connection:
1. It attempts a reconnect with 3 retries at 2-second intervals
2. If reconnect fails, the worker exits with code 1
3. `watch-worker.sh` detects the non-zero exit and restarts the worker

### 11.6 Client-Side Error Callbacks

The JS `streamPoll()` function handles:
- `done: true, error: 'message'` — displays the error in a red bubble in the chat area
- Fetch failure (network error) — shows "Connection lost. Please refresh." toast
- 5 consecutive empty polls — triggers a "Still processing..." spinner message

---

*End of Technical Documentation*
