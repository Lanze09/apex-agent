<!-- converted from Apex_Agent_Technical_Documentation.docx -->

APEX AGENT
TECHNICAL DOCUMENTATION
Technical Documentation
Architecture, Configuration, and Developer Reference
──────────────────────────────────────────────────


# 1. Introduction
Apex Agent is an enterprise AI assistant built on Oracle APEX 24.2 that gives development teams a Claude Opus-powered chat interface with live, read/write access to Oracle APEX workspaces via a purpose-built MCP (Model Context Protocol) server. It was developed by Accenture's Intelligent Data Migration (IDM) team to accelerate APEX development, reduce manual effort in auditing and building APEX components, and provide an AI-native development experience directly within the Oracle environment.

# 2. Technology Stack

# 3. Component Architecture
## 3.1 Overview
Apex Agent is composed of four primary components that communicate through the Oracle database as a message broker:

## 3.2 Python Worker Modules

# 4. Database Schema
All tables reside in the CC_CONVERSION Oracle schema.
## 4.1 APAG_SESSIONS

## 4.2 APAG_TURNS

## 4.3 APAG_CHAT_QUEUE

## 4.4 APAG_USER_LIMITS

# 5. Configuration Reference
All configuration is loaded from apex-mcp/.env via python-dotenv. The settings.py module exposes a frozen Settings dataclass. Environment variables:

# 6. APEX On-Demand Processes
Page 1 exposes these Ajax Callback processes (Application Process type, PL/SQL anonymous block):

# 7. Token Management System
Apex Agent implements a two-layer token management system: context window tracking (per-request) and daily budget enforcement (per-user-per-day).
## 7.1 Context Window Meter

## 7.2 Daily Budget

## 7.3 Session Compaction
When a session's context becomes large, compaction replaces all turns with a Claude-generated prose summary, freeing context window space. The compaction flow:

# 8. File Upload

Maximum file size: 10 MB. Files are base64-encoded in the browser, sent via apex.server.process p_clob_01, decoded server-side and stored as BLOB in APAG_CHAT_QUEUE.
# 9. Security

# 10. Deployment and Operations
## 10.1 Starting the Services

## 10.2 Watch Script (Self-Healing)
watch-worker.sh wraps the Python worker with auto-restart logic. On non-zero exit, it waits 5 seconds and restarts — up to 10 consecutive restarts before giving up. PID tracked at /tmp/apex-worker-watch.pid. Worker logs at /tmp/apex-worker.log.
## 10.3 After Code Changes

| Version | 1.0 |
| --- | --- |
| Date | July 17, 2026 |
| Classification | Built by Lanze Avellanoza — Accenture |
| Application | Apex Agent — Oracle APEX 24.2, App 500 |
| Key Capabilities
• AI-powered chat with full APEX read/write tool access (80+ MCP tools)
• Live streaming responses with tool-use visibility
• Per-user daily token budget enforcement (default 1,000,000 tokens/day)
• Context window monitoring with automatic and manual compaction
• Multi-session management with persistent history
• File and image upload with automatic resizing
• Working-copy aware mutations with dry-run safety gate
• Self-healing backend worker with auto-restart |
| --- |
| Layer | Technology | Version / Notes |
| --- | --- | --- |
| Frontend UI | Oracle APEX | 24.2.17 — App 500, Page 1 |
| AI Model | Claude Opus 4.7 | Via Azure AI Foundry (Azure Anthropic) |
| Backend Runtime | Python | 3.x, aiohttp-based worker |
| Backend Framework | aiohttp / FastAPI | HTTP worker at port 8766 |
| MCP Server | Custom apex-mcp SSE daemon | Port 8765, 80+ APEX tools |
| Database | Oracle Autonomous Database | CC_CONVERSION schema |
| AI SDK | anthropic (python-anthropic) | AnthropicAzure / AnthropicFoundry |
| OS / Hosting | Oracle Linux (OCI) | On-premises APEX instance |
| Component | Location | Responsibility |
| --- | --- | --- |
| APEX Chat UI | Oracle APEX App 500 / Page 1 | User interface, session management, context selection, file upload, streaming display |
| Python Worker | /home/idmbe/apex-agent/worker.py | Queue polling, Claude API invocation, MCP tool dispatch, response storage |
| MCP Server (apex-mcp) | localhost:8765 (SSE daemon) | Exposes 80+ APEX tools; read/write access to APEX components and DB |
| Oracle Database | CC_CONVERSION schema (ADB) | Queue, session storage, turn history, user limits, reservations |
| Module | Purpose |
| --- | --- |
| worker.py | Main worker loop — polls APAG_CHAT_QUEUE, calls Claude, streams response |
| compact.py | Session compaction — summarises turns into a single context block |
| memory.py | Turn persistence — load_all_turns(), save_turn() |
| settings.py | Environment-driven config — loads from apex-mcp/.env via dotenv |
| routes.py | HTTP server routes for the worker health endpoint (port 8766) |
| Column | Type | Description |
| --- | --- | --- |
| SESSION_ID | VARCHAR2(128) PK | UUID-format session identifier |
| USER_NAME | VARCHAR2(200) | APEX authenticated username |
| TITLE | VARCHAR2(500) | Auto-generated or user-renamed chat title |
| LAST_ACTIVE_AT | VARCHAR2(50) | ISO-8601 timestamp of last activity |
| COMPACTED_AT | VARCHAR2(50) | ISO-8601 timestamp of last compaction; NULL if never compacted |
| CTX_APP_ID | NUMBER | Last active APEX application ID context |
| CTX_PAGE_ID | NUMBER | Last active APEX page ID context |
| CTX_SCHEMA | VARCHAR2(128) | Last active schema context |
| Column | Type | Description |
| --- | --- | --- |
| TURN_ID | NUMBER PK | Auto-increment turn identifier |
| SESSION_ID | VARCHAR2(128) FK | References APAG_SESSIONS.session_id |
| ROLE | VARCHAR2(20) | 'user' or 'assistant' |
| CONTENT | CLOB | Message content (truncated to 32,767 chars on load) |
| TOKENS_IN | NUMBER | Input tokens consumed (context window size at this turn) |
| TOKENS_OUT | NUMBER | Output tokens generated |
| CREATED_AT | VARCHAR2(50) | ISO-8601 timestamp |
| Column | Type | Description |
| --- | --- | --- |
| REQUEST_ID | NUMBER PK | Auto-increment queue entry ID |
| SESSION_ID | VARCHAR2(128) | Target session (NULL = auto-create new session) |
| USER_MESSAGE | VARCHAR2(32767) | The user's text prompt |
| STATUS | VARCHAR2(20) | 'PENDING' → 'PROCESSING' → 'DONE' / 'ERROR' |
| RESPONSE | CLOB | Streamed partial text (updated mid-processing) |
| FILE_DATA | BLOB | Binary file attachment (if any) |
| FILE_NAME | VARCHAR2(400) | Original filename |
| MIME_TYPE | VARCHAR2(100) | MIME type of attachment |
| CTX_APP_ID | NUMBER | APEX app context selected by user |
| CTX_PAGE_ID | NUMBER | APEX page context selected by user |
| CTX_SCHEMA | VARCHAR2(128) | Schema context selected by user |
| USER_NAME | VARCHAR2(200) | APEX username — used for daily limit check |
| STREAM_TEXT | CLOB | Partial streaming text (updated per chunk) |
| STREAM_SEQ | NUMBER | Monotonic sequence number for SSE-style polling |
| STREAM_TOOLS | VARCHAR2(4000) | Current tool status message |
| ERROR_MSG | VARCHAR2(4000) | Error details if STATUS='ERROR' |
| Column | Type | Description |
| --- | --- | --- |
| USER_NAME | VARCHAR2(200) PK | APEX username or '__DEFAULT__' for global default |
| DAILY_LIMIT | NUMBER | Max tokens (in+out) per calendar day; 0 = unlimited |
| ENABLED | VARCHAR2(1) | 'Y' to enforce; 'N' to skip |
| Variable | Default | Description |
| --- | --- | --- |
| CLAUDE_API_KEY / AZURE_ANTHROPIC_API_KEY | required | API key for Azure AI Foundry |
| CLAUDE_ENDPOINT / AZURE_ANTHROPIC_ENDPOINT | required | Full messages URL for Azure Claude endpoint |
| AGENT_MODEL | claude-opus-4-7 | Claude model ID (Azure deployment name) |
| AGENT_MAX_TOKENS | 8192 | Maximum tokens per Claude response |
| AGENT_DAILY_TOKEN_LIMIT | 1000000 | Default per-user daily token budget |
| AGENT_COMPACT_THRESHOLD | 150000 | tokens_in threshold to trigger auto-compact |
| AGENT_HOST | 0.0.0.0 | Worker HTTP server bind address |
| AGENT_PORT | 8766 | Worker HTTP server port |
| APEX_WORKSPACE_NAME | CC_CONVERSION | Oracle APEX workspace name |
| Process Name | Inputs | Description |
| --- | --- | --- |
| APEX_CHAT_SUBMIT | x01=message, x02=session_id, x03=mime, x04=filename, x05=app_id, x06=page_id, x07=schema, clob_01=base64_file | Server-side token guard, inserts into APAG_CHAT_QUEUE |
| APEX_CHAT_STREAM | x01=request_id, x02=last_seq | Polls queue row for streaming status/text/tools; returns JSON with status, stream_text, stream_seq, ctx |
| APEX_SESSION_LOAD | x01=session_id | Loads last 30 turns (content truncated to 32,767), returns turns array + ctx_tokens |
| APEX_SESSIONS_LIST | (none) | Returns last 50 sessions for current user, includes compacted flag |
| APEX_SESSION_COMPACT | x01=session_id | Queues __SYSTEM_COMPACT__ message; returns ok:Y |
| APEX_SESSION_RENAME | x01=session_id, x02=new_title | Updates session title |
| APEX_SESSION_DELETE | x01=session_id | Deletes session and all turns |
| APEX_USAGE_STATS | (none) | Returns today's token totals (in+out) and daily_limit for current user |
| APEX_APPS_LIST | (none) | Lists all APEX applications in workspace |
| APEX_PAGES_LIST | x01=app_id | Lists pages for a given application |
| APEX_SCHEMAS_LIST | (none) | Lists available DB schemas |
| Metric | Value |
| --- | --- |
| Maximum context window | 200,000 tokens (CTX_MAX) |
| Auto-compact threshold | 150,000 tokens input (AGENT_COMPACT_THRESHOLD) |
| Visual indicator | Orange SVG donut — center shows %, hover shows kK/200K | ~$X.XX |
| Token cost (Opus 4.7) | Input: $0.000015/token, Output: $0.000075/token |
| Compact trigger | Auto: on next send when tokens_in ≥ threshold. Manual: click donut or sidebar button |
| Metric | Value |
| --- | --- |
| Default daily limit | 1,000,000 tokens (in + out combined) |
| Quota reset | Midnight UTC |
| Per-user override | APAG_USER_LIMITS table (user-specific row beats __DEFAULT__) |
| Server-side guard | APEX_CHAT_SUBMIT checks usage before inserting to queue — returns HTTP error if exceeded |
| Visual indicator | Green animated bar — fills left to right; color shifts to yellow (70%), orange (85%), red (95%) |
| 1. Trigger: auto (tokens_in >= 150,000) or manual (__SYSTEM_COMPACT__ message)
2. compact_session() loads all turns from APAG_TURNS
3. Builds plain-text transcript and sends to Claude for summarisation
4. Deletes all existing turns
5. Inserts 2 new turns: user (compaction header + summary) + assistant (ack)
6. Sets APAG_SESSIONS.compacted_at to current UTC ISO-8601 timestamp
7. Purple dot appears on session in sidebar |
| --- |
| MIME Type | Notes |
| --- | --- |
| image/png, image/jpeg, image/webp | Auto-resized to max 1568px, quality 85% |
| image/gif | Accepted without resizing |
| application/pdf | Passed as-is to Claude |
| text/plain, text/csv, text/markdown | Text files |
| application/json | JSON data files |
| application/vnd.openxmlformats-officedocument.spreadsheetml.sheet | Excel (.xlsx) |
| Control | Implementation |
| --- | --- |
| Authentication | Oracle APEX native authentication — all pages require valid APEX session |
| Credential isolation | apex-mcp/.env is gitignored; never staged or echoed in logs |
| Per-user token limits | Server-side check in APEX_CHAT_SUBMIT before queue insert |
| Input validation | File MIME type allowlist, size limit 10MB, content length guards |
| DB access | Worker connects via DB wallet (OCI ADB); MCP server uses same pool |
| No direct DB exposure | Users interact only via APEX processes — no direct SQL exposure |
| Working-copy gate | MCP mutations default to dry_run=True; explicit approval required |
| # Start MCP daemon
cd /home/idmbe/apex-ai-agent
bash apex-mcp/scripts/start-daemon.sh start

# Start self-healing worker
bash /home/idmbe/apex-agent/scripts/watch-worker.sh &

# Check status
bash apex-mcp/scripts/start-daemon.sh status
curl -I http://127.0.0.1:8765/sse
curl -I http://127.0.0.1:8766/health |
| --- |
| # After editing apex_mcp/*.py — must restart daemon (long-lived process)
bash apex-mcp/scripts/start-daemon.sh restart

# After editing worker.py / compact.py / memory.py
# Kill current worker (watch script will auto-restart)
kill $(cat /tmp/apex-worker.pid) |
| --- |