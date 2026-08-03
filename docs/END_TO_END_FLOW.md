# Apex Agent — End-to-End Request Flow

**Version:** 1.1.1  
**Last Updated:** August 3, 2026  
**Maintained by:** Lanze Avellanoza, Accenture  

---

## Table of Contents

1. [Overview](#1-overview)
2. [Flow A: Standard Text Message](#2-flow-a-standard-text-message)
3. [Flow B: File and Image Attachment](#3-flow-b-file-and-image-attachment)
4. [Flow C: Session Compaction](#4-flow-c-session-compaction-user-initiated)
5. [Flow D: Auto-Compact Trigger](#5-flow-d-auto-compact-trigger)
6. [Flow E: MCP Tool Invocation](#6-flow-e-mcp-tool-invocation)
7. [Flow F: Cancel](#7-flow-f-cancel-user-stops-a-running-response)
8. [Flow G: File Generation & Download](#8-flow-g-file-generation--download)
9. [Flow H: File Upload & File-System Operations](#9-flow-h-file-upload--file-system-operations)
10. [JS Function Reference](#10-js-function-reference)
11. [APEX Process Reference Quick Table](#11-apex-process-reference-quick-table)

---

## 1. Overview

This document traces every code path from a user action in the browser to the final rendered response, naming exact JavaScript functions, APEX process names, in-server Python processing steps, and API call shapes. It is intended for developers debugging issues, extending the system, or learning the internals.

Because the APEX page is served under a global CSP (`default-src 'self'`), the browser can **never** call the Python API directly. Every hop to the backend goes through a **same-origin APEX ON-DEMAND process** that relays server-side (`apex_web_service.make_rest_request`) out to the **OCI API Gateway**, which forwards to the Python API. The DB queue (`APAG_CHAT_QUEUE`) is Python's internal streaming buffer — the browser reads it only through those relay processes, never with a direct query.

### Component Key

| Symbol | Component |
|---|---|
| `[JS]` | Browser-side JavaScript (`chat.js` + Files-explorer APEX static files) |
| `[PL/SQL]` | Oracle APEX ON-DEMAND process — the same-origin entry point; relays server-side via `apex_web_service.make_rest_request` |
| `[DB]` | Oracle ADB SQL operation (`APAG_*` tables) |
| `[GW]` | OCI API Gateway — server-to-server relay to the Python API (the browser CSP `default-src 'self'` blocks any direct call) |
| `[QUART]` | Python Quart/Hypercorn async API (`server.py`, port 5007) — the backend behind the gateway |
| `[PY]` | In-server turn processing (`worker._process`, run in-process by the API server) and file tooling (`file_tools.py`) |
| `[MCP]` | MCP SSE daemon (`apex-mcp/`, port 8765) |
| `[AI]` | Azure AI Foundry — Claude Opus 4.7 |

---

## 2. Flow A: Standard Text Message

This is the most common flow: user types a question and presses Enter or the Send button. Since v1.1.1 the whole round-trip runs against the **in-server API model**: the browser talks only to same-origin APEX ON-DEMAND processes, which relay through the OCI API Gateway to the Python API (`server.py`, port 5007). There is **no separate `worker.py` daemon** — the API server processes each turn in-process and streams tokens onto the `APAG_CHAT_QUEUE` row, which the browser polls (with delta paging) for live output.

### Step 1 — User Input Capture

```
[JS] send()
```

1. The `send()` function is bound to the Send button click event and the Enter keydown event (Shift+Enter inserts newline; bare Enter submits)
2. `send()` reads the textarea value (trimming whitespace)
3. If the trimmed value is empty, `send()` returns early with no action
4. `send()` reads the context selectors:
   - `P1_CTX_APP_ID` — selected app ID from the top bar dropdown
   - `P1_CTX_PAGE_ID` — selected page ID
   - `P1_CTX_SCHEMA` — selected schema
5. `send()` reads any pending file data from hidden item `P1_FILE_DATA` (empty string if no file)
6. The input textarea is disabled and the Send button shows a spinner

### Step 2 — Append User Bubble

```
[JS] send() → appendMessage('user', text)
```

7. Before the network call, `send()` immediately appends the user message to the chat area as a greyed-out "pending" bubble, so the UI feels instant

### Step 3 — APEX On Demand — Submit (same-origin → gateway relay)

```
[JS] send() → startTurn() → apex.server.process('APEX_CHAT_SUBMIT', {...})
```

8. `apex.server.process()` fires a **same-origin** POST to the APEX engine with:
   ```
   x01: message text
   x02: ctx_app_id
   x03: ctx_page_id
   x04: ctx_schema
   x05: file_ids (of any attachments already uploaded — see Flow B)
   ```
9. `[PL/SQL] APEX_CHAT_SUBMIT` runs server-side:
   - Reads `APP_USER` from the APEX environment
   - Queries `APAG_TURNS` for today's token sum:
     ```sql
     SELECT NVL(SUM(tokens_in + tokens_out), 0)
     FROM   apag_turns t
     JOIN   apag_sessions s ON s.session_id = t.session_id
     WHERE  s.user_name = :app_user
     AND    t.created_at >= TRUNC(SYSDATE)
     ```
   - Queries `APAG_USER_LIMITS` for the user's override limit; falls back to `AGENT_DAILY_TOKEN_LIMIT` application setting
   - If `token_sum >= daily_limit`: returns JSON `{"error": "Daily token limit reached. Resets at midnight UTC."}` and exits
   - INSERTs a `PENDING` row into `APAG_CHAT_QUEUE`, letting the DB assign the numeric `request_id` (an identity column — **not** a client UUID):
     ```sql
     INSERT INTO apag_chat_queue
       (session_id, user_message, status,
        ctx_app_id, ctx_page_id, ctx_schema, user_name)
     VALUES
       (:sess_id, :msg, 'PENDING',
        :app_id, :page_id, :schema, :app_user)
     RETURNING request_id INTO :rid
     ```
   - Fires the turn at the Python API — `POST /api/chat/submit` — via `apex_web_service.make_rest_request`, routed through the **OCI API Gateway** (server-to-server, so the browser CSP never applies)
   - Returns JSON `{"request_id": <number>}` (or an error object)

10. `[JS] send()` receives the response:
    - On error: shows a red toast, re-enables input
    - On success: stores `request_id` in a module variable, calls `streamPoll(request_id)`

### Step 4 — In-Server Claim & Process (no worker daemon)

```
[QUART] chat_submit() → _process_request_bg(request_id) → worker._process(row)
```

The standalone `worker.py` polling daemon is **retired**. Processing now happens **in-process** inside the API server:

11. On `POST /api/chat/submit` the API server atomically **claims** the row — flipping the single `PENDING` row to `PROCESSING` and checking `SQL%ROWCOUNT`, so each request is processed exactly once even if a sweeper races it:
    ```sql
    UPDATE CC_CONVERSION.APAG_CHAT_QUEUE
       SET status = 'PROCESSING', updated_at = SYSTIMESTAMP
     WHERE request_id = :rid AND status = 'PENDING';
    -- l_n := SQL%ROWCOUNT;   (1 ⇒ we won the claim)
    ```
12. If the claim is won, `_process_request_bg()` runs `worker._process(row)` under two asyncio semaphores: a **per-user cap** (`PER_USER_MAX = 2`) taken first, then the **global cap** (`MAX_CONCURRENT = 8`), so one user firing many heavy audits can't starve everyone else
13. The only safety nets are in-server background sweepers (no separate process): an **orphan sweeper** picks up any row still `PENDING` ~5 s after submit (a failed trigger); a **stall sweeper** marks a `PROCESSING` row with no progress for 420 s as `ERROR`; a **session-files sweeper** reconciles work-area folders against live sessions
14. `worker._process(row)` is called with the claimed row

### Step 5 — Build Conversation History

```
[PY] worker._process() → memory.load_turns(session_id)
```

15. `memory.load_turns()` queries `APAG_TURNS`:
    ```sql
    SELECT role, content
    FROM   apag_turns
    WHERE  session_id = :sess_id
    ORDER  BY created_at
    ```
16. Each row becomes an element in the `messages[]` list:
    ```python
    {"role": "user",      "content": "..."},
    {"role": "assistant", "content": "..."},
    ...
    ```
17. The new user message is appended as the final element
18. If context selectors (`ctx_app_id`, `ctx_page_id`, `ctx_schema`) are set, a system-prompt addendum is prepended:
    ```
    Context: App 1000, Page 5, Schema CC_CONVERSION.
    Use the APEX MCP tools to answer questions about this context.
    ```

### Step 6 — Claude API Streaming Call

```
[PY] worker._process() → client.messages.stream(...)
```

19. Worker calls the Anthropic SDK:
    ```python
    with client.messages.stream(
        model=settings.AGENT_MODEL,
        max_tokens=settings.AGENT_MAX_TOKENS,
        system=system_prompt,
        messages=messages,
        tools=mcp_tool_definitions
    ) as stream:
        for event in stream:
            ...
    ```
20. The `client` is initialised with `base_url=AZURE_ANTHROPIC_ENDPOINT` for Azure routing

### Step 7 — Stream Text Deltas to DB

```
[PY] → UPDATE apag_chat_queue (streaming)
```

21. The worker accumulates text deltas in memory. A flush is written to the DB when either 150 characters have accumulated or 0.5 seconds have elapsed since the last flush:
    ```sql
    UPDATE CC_CONVERSION.APAG_CHAT_QUEUE
    SET    stream_text  = :full_accumulated_text,
           stream_seq   = :incremented_seq,
           stream_tools = :current_tool_label,
           updated_at   = SYSTIMESTAMP
    WHERE  request_id   = :req_id
    ```
    `STREAM_TEXT` is the full accumulated response (overwrite, not append), and `STREAM_SEQ` is the monotonic counter used by the JS poller to detect new content. `STREAM_TOOLS` carries the human-readable label of the tool currently executing (e.g. "Reading page 5 of App 1000") — the UI shows this as a live tool-call indicator.

### Step 8 — JS Polls for Deltas (same-origin relay, delta paging)

```
[JS] streamPoll(requestId) → apex.server.process('APEX_CHAT_STREAM', {...})
```

22. `streamPoll()` fires on a timer via `setInterval()`
23. It calls the **same-origin** `APEX_CHAT_STREAM` with:
    ```
    x01: request_id
    x02: last_stream_seq seen (starts at -1)
    x03: from — the char offset the client already holds (delta paging)
    ```
24. `[PL/SQL] APEX_CHAT_STREAM` relays `GET /api/chat/stream/<request_id>?last_seq=..&from=..` via `apex_web_service.make_rest_request` → **OCI gateway**. The Python endpoint reads the queue row and, when `from` is supplied, returns only the `stream_text` **beyond that offset** (the delta) plus `stream_len` — so a long response no longer re-transfers the whole CLOB on every poll:
    ```json
    {
      "stream_seq": 14,
      "status": "PROCESSING",
      "stream_text": "<only the new chars since the client's offset>",
      "stream_len": 1024,
      "stream_tools": "Reading page 5 of App 1000",
      "session_id": "<uuid>",
      "ctx": { "app_id": 1000, "page_id": 5, "app_name": "…", "is_wc": "N" }
    }
    ```
    When `status` is `DONE` the payload instead carries `final` (the complete response); when `status` is `ERROR` it carries an error `final`. The `session_id` field lets a brand-new session update `localStorage` on the first poll.

25. `[JS] streamPoll()` receives the response:
    - If `stream_seq` increased: **appends** the returned delta (`appendDelta()`) to the assistant bubble and advances its char offset; updates the tool indicator from `stream_tools`
    - Stores the new `stream_seq` / offset for the next poll
    - If `status` is `DONE`: calls `finalizeStream()`
    - If `status` is `ERROR`: calls `showError()`, stops polling

### Step 9 — Finalize

```
[JS] finalizeStream()
[PY] worker._process() → worker._finish(row, full_response, usage)
```

**Worker side (Step 9a):**

26. After the Claude stream ends:
    - Both user and assistant turns were already saved to `APAG_TURNS` by `memory.save_turn()` (user turn saved before the API call; assistant turn saved after)
    - Token counts (`tokens_in`, `tokens_out`) are recorded on the assistant turn row
    - Usage is rolled up to `APAG_WEEKLY_USAGE` / `APAG_MONTHLY_USAGE` via `memory.record_usage()`
    - UPDATEs `APAG_CHAT_QUEUE.STATUS = 'DONE'` and writes the final `RESPONSE`
    - **Auto-title:** on the first turn of a new session (no prior history), the worker calls Claude with `max_tokens=20` to generate a concise 3–5 word title and updates `APAG_SESSIONS.TITLE`
    - **Self-learning:** `self_learn.maybe_capture()` is called on responses > 200 chars to heuristically capture notable exchanges into the knowledge base

**JS side (Step 9b):**

27. `finalizeStream()`:
    - Removes the "pending" state from the assistant bubble
    - Applies markdown rendering to the complete response (code blocks, bold, lists, etc.)
    - Re-enables the input textarea and Send button
    - Clears `P1_FILE_DATA` and the file attachment preview
    - Calls `refreshMeters()` → `APEX_USAGE_STATS` → updates the context donut and daily budget bar

---

## 3. Flow B: File and Image Attachment

This flow augments Flow A with file handling. Steps 1–9 all apply; the additional steps are listed here.

### Step B1 — File Selection

```
[JS] handleFileSelect(event)
```

1. User clicks the attach (paperclip) icon, which triggers a hidden `<input type="file">` click
2. On file selection, `handleFileSelect()` fires:
   - Validates MIME type against the allowed list (`image/*`, `application/pdf`, `text/*`, `application/json`)
   - Validates file size <= 10MB; shows an error toast if exceeded
   - For image files, calls `resizeImage(file)` (see Step B2)
   - For non-image files, calls `FileReader.readAsDataURL(file)` directly

### Step B2 — Client-Side Image Resize

```
[JS] resizeImage(file) → Promise<base64>
```

3. An offscreen `<canvas>` element is created
4. The image is drawn to the canvas at the original size
5. If `Math.max(width, height) > 1568`, the canvas is resized proportionally:
   ```javascript
   const scale = 1568 / Math.max(width, height);
   canvas.width  = Math.round(width  * scale);
   canvas.height = Math.round(height * scale);
   ```
6. `canvas.toDataURL('image/jpeg', 0.85)` produces the compressed base64 data URL
7. The base64 string is stored in the hidden page item `P1_FILE_DATA`
8. A thumbnail preview is shown in the input bar

### Step B3 — Pre-Upload & Queue Linking

Before the turn is submitted, each attachment is uploaded on its own via the `APEX_CHAT_UPLOAD` ON-DEMAND process (base64 in `p_clob_01`), which inserts a row into `APAG_CHAT_FILES` and returns a `file_id`. `send()` collects the `file_id`s and passes them to `APEX_CHAT_SUBMIT` (Flow A, Step 3, `x05`), which links them to the new queue row. This multi-file model replaces the old single-`FILE_DATA`-column approach.

### Step B4 — Processor Builds Vision Block

```
[PY] worker._process() → _build_attachment_blocks(file, mime, name)
```

4. For each file on the request (read from `APAG_CHAT_FILES`), the in-server processor builds an Anthropic content block:
   - For images: constructs an Anthropic vision block:
     ```python
     {
       "type": "image",
       "source": {
         "type": "base64",
         "media_type": row.mime_type,  # e.g. "image/jpeg"
         "data": base64_data           # stripped of data URL prefix
       }
     }
     ```
   - For PDFs: constructs a document block:
     ```python
     {
       "type": "document",
       "source": {
         "type": "base64",
         "media_type": "application/pdf",
         "data": base64_data
       }
     }
     ```
   - For text/JSON: decodes the base64, includes the decoded text inline as a text block

5. The file block is prepended to the user message content array:
   ```python
   messages.append({
     "role": "user",
     "content": [file_block, {"type": "text", "text": user_message}]
   })
   ```

### Step B5 — Mirror to the Session `input/` Folder

6. As it processes the turn, `worker._process()` also **mirrors every attachment into the session's Files workspace** — `file_tools.save_input_file()` writes each file to `work-area/sessions/<session_id>/input/` (idempotent, so retries never duplicate). Uploads therefore appear in the **Files explorer** (Flow H) next to any generated output.

---

## 4. Flow C: Session Compaction (User-Initiated)

### Step C1 — Trigger

```
[JS] compactSession(sessionId)
```

1. User clicks the compact button (⊞ icon) on a session row in the sidebar
2. `compactSession()` shows a confirmation dialog
3. On confirmation, calls `apex.server.process('APEX_SESSION_COMPACT', {x01: sessionId})`

### Step C2 — APEX Process

```
[PL/SQL] APEX_SESSION_COMPACT
```

4. Validates that `session_id` belongs to `APP_USER`
5. Inserts a `PENDING` row into `APAG_CHAT_QUEUE` whose `USER_MESSAGE` is the synthetic marker `__SYSTEM_COMPACT__`
6. Returns `{"request_id": <number>, "compact": true}`

### Step C3 — In-Server Compact Handler

```
[PY] worker._process(row) → _compact.compact_session(session_id)
```

7. `worker._process()` detects the `__SYSTEM_COMPACT__` marker in the queue row
8. `_compact.compact_session()` loads the full turn history (same as `memory.load_turns()`)
9. Sends a special one-shot Claude API call (non-streaming) with a compact system prompt:
   ```
   Summarise this conversation into a dense, structured reference. Preserve:
   - All APEX app/page/region/item names and IDs discussed
   - All decisions made and code generated
   - All errors encountered and their resolutions
   Omit pleasantries and repetition. Use markdown headers.
   ```
10. Receives the summary (typically 500–2,000 tokens)
11. DELETEs all existing turns for the session from `APAG_TURNS`
12. INSERTs two replacement turns:
    - `role='user', content='[Conversation summary — session compacted]'`
    - `role='assistant', content=<the_summary>`
13. UPDATEs `APAG_SESSIONS.COMPACTED_AT = SYSTIMESTAMP`
14. Sets the queue row `STATUS='DONE'` with the summary preview in `RESPONSE`

### Step C4 — UI Update

15. `[JS] finalizeStream()` calls `refreshSidebar()` — the session row now shows the compact dot (●)
16. The chat area is refreshed via `loadSession(sessionId)` → `APEX_SESSION_LOAD` → shows the compact summary

---

## 5. Flow D: Auto-Compact Trigger

Auto-compact fires transparently during a normal send operation when the context has grown too large.

### Step D1 — Token Count Check

```
[PY] worker._process(row) → _compact.needs_compact(session_id)
```

1. Before building the final `messages[]` array, `worker._process()` asks `_compact.needs_compact(session_id)`, which estimates the session's token footprint (roughly, characters ÷ 4 across the stored turns):
   ```python
   estimated_tokens = sum(len(m['content']) // 4 for m in messages)
   ```
   (Rough approximation; the Anthropic SDK also exposes a `count_tokens()` endpoint for precision)

2. If the estimate crosses `settings.AGENT_COMPACT_THRESHOLD` (default 150,000):
   - It calls `_compact.compact_session(session_id)` before proceeding with the Claude API call
   - After compaction completes, it reloads history (`memory.load_turns()`) with the compacted turns
   - The new `messages[]` array is far shorter (just the compact summary + the current user message)
   - Processing proceeds to Step 6 of Flow A with the reduced context

3. The user experience: there is a slightly longer pause before the first streamed token, but no error or interruption

---

## 6. Flow E: MCP Tool Invocation

This flow occurs mid-stream when Claude decides to call an APEX tool (e.g., to answer "What regions are on page 5 of app 1000?").

### Step E1 — Tool Call in Stream

```
[AI] → tool_use content block
[PY] worker._process() → tool call detection
```

1. Claude emits a `content_block_start` event with `type='tool_use'`, `name='list_regions'`, `input={"app_id": 1000, "page_id": 5}`
2. The worker detects this event type and pauses the streaming text rendering
3. The partial tool call is accumulated (tool calls can span multiple stream events)

### Step E2 — Dispatch to MCP

```
[PY] _execute_mcp_tool(tool_name, tool_input) → result
```

4. Worker serialises the tool call to the MCP SSE connection:
   ```json
   {
     "method": "tools/call",
     "params": {
       "name": "list_regions",
       "arguments": {"app_id": 1000, "page_id": 5}
     }
   }
   ```
5. `[MCP]` receives the call, executes the underlying Oracle query:
   ```sql
   SELECT region_id, region_name, region_type, display_sequence
   FROM   apex_application_page_regions
   WHERE  application_id = :app_id
   AND    page_id        = :page_id
   ORDER  BY display_sequence
   ```
6. MCP returns a structured result JSON object to the worker

### Step E3 — Tool Result Back to Claude

```
[PY] → continue stream with tool result
```

7. Worker appends the tool result to the `messages[]` array:
   ```python
   messages.append({
     "role": "user",
     "content": [{
       "type": "tool_result",
       "tool_use_id": tool_call.id,
       "content": json.dumps(mcp_result)
     }]
   })
   ```
8. Worker continues the Claude API stream call with the updated messages (the stream call is re-invoked, not resumed)
9. Claude incorporates the tool result and continues its text response (e.g., "Page 5 of app 1000 has the following regions: ...")
10. Worker resumes writing text deltas to `APAG_CHAT_QUEUE.RESPONSE` (Flow A, Step 7 continues)

### Step E4 — Multiple Tool Calls

If Claude needs to call multiple tools (common for complex questions), Steps E1–E3 repeat for each tool call within the same response. The worker handles up to `max_tool_rounds` iterations (default 10) before forcing the stream to end and returning the partial response.

---

## 7. Flow F: Cancel (User Stops a Running Response)

1. User clicks the stop/cancel button in the UI during an active stream
2. `[JS]` calls the same-origin `APEX_CHAT_CANCEL` process with the `request_id`
3. `[PL/SQL] APEX_CHAT_CANCEL` relays `POST /api/chat/cancel` through the gateway; `[QUART] chat_cancel()` sets `APAG_CHAT_QUEUE.CANCEL_FLAG = 'Y'` on the `PROCESSING` row
4. `[PY]` the in-server turn's streaming loop calls `check_cancel()` (a DB poll on `CANCEL_FLAG`) periodically; when it returns `True`, processing emits a `cancelled` event and breaks the stream
5. Any partial text accumulated so far is flushed and saved as a partial assistant turn with `"(— interrupted)"` appended
6. Queue row is set to `STATUS = 'DONE'` with the partial response

---

## 8. Flow G: File Generation & Download

During a normal turn (Flow A / Flow E), the agent can produce a downloadable, Accenture-branded file and hand it back as a one-click **download chip**. Generation is a server-side tool call; download is a same-origin relay that returns the bytes as base64 for the browser to rebuild locally.

### Step G1 — Agent Generates the File (tool call)

```
[AI] → tool_use: generate_document
[PY] file_tools.generate_document(session_id, filename, format, content)
```

1. Mid-turn, Claude calls the `generate_document` tool (registered in `file_tools.py`) with a `filename`, a `format` (`docx` / `pptx` / `xlsx` / `html` / `md` / `csv` / `txt`), and either a markdown string or a structured dict
2. `generate_document()` renders the file with the Accenture brand palette (`#A100FF` purple, `#460073` dark, Graphik/Calibri) and writes it into the session workspace:
   ```
   work-area/sessions/<session_id>/generated/<safe_name>.<ext>
   ```
   Filenames are sanitised to URL-safe ASCII (no spaces — the download relay URL-encodes a space to `+`, which would break the path lookup)
3. The tool returns a JSON result carrying a `download_url`:
   ```json
   {
     "ok": true,
     "filename": "Q3_Report.docx",
     "path": "generated/Q3_Report.docx",
     "download_url": "/api/files/<session_id>/generated/Q3_Report.docx"
   }
   ```
4. Claude references the file back in its reply as an ordinary markdown link, e.g. `[Q3_Report.docx](/api/files/<sid>/generated/Q3_Report.docx)`. The chat renderer detects the `/api/files/` link and renders it as an inline **download chip** (a small labelled button) instead of a plain hyperlink; the chip persists in the conversation history, so the file can be re-downloaded later

### Step G2 — User Clicks the Chip

```
[JS] download-chip click → apex.server.process('APEX_FS_DOWNLOAD', {...})
```

5. Clicking the chip (or the **Download** action on a file in the Files explorer) fires the same-origin `APEX_FS_DOWNLOAD` ON-DEMAND process with the `session_id` and the relative file path

### Step G3 — Server-Side Relay + Base64

```
[PL/SQL] APEX_FS_DOWNLOAD → apex_web_service.make_rest_request → [GW] → GET /api/files/<sid>/<path>
```

6. `APEX_FS_DOWNLOAD` calls `GET /api/files/<session_id>/<path>` via `apex_web_service.make_rest_request`, routed through the **OCI API Gateway** (server-to-server — the browser CSP does not apply)
7. `[QUART] serve_file()` resolves the path inside the session root (traversal is rejected by `file_tools._safe_path`), guesses the content type, and returns the raw file **bytes** with a `Content-Disposition: attachment` header
8. Back in PL/SQL, the returned BLOB is base64-encoded with `apex_web_service.blob2clobbase64` and wrapped in JSON for the browser:
   ```json
   { "ok": true, "filename": "Q3_Report.docx", "mime": "application/vnd…", "b64": "<base64 bytes>" }
   ```

### Step G4 — Browser Rebuilds the File

```
[JS] decode base64 → Blob → object URL → anchor download
```

9. The client base64-decodes `b64` into a byte array, wraps it in a `Blob` of the returned MIME type, creates an object URL, and triggers the save via a synthetic anchor click (filename taken from the payload)
10. A client guard checks the response first: if the file is missing (404 / no `b64`) it shows a clean error toast **instead of** saving a zero-byte / corrupt file

---

## 9. Flow H: File Upload & File-System Operations

Every chat has its own **Files workspace** (`work-area/sessions/<session_id>/`, with `generated/`, `input/`, and `scratch/` subfolders). The explorer reaches the backend through the same same-origin → gateway relay pattern; every operation is scoped to the session root, so path traversal is rejected at the boundary.

### Step H1 — Upload (button / paste / drag-drop)

```
[JS] Upload / clipboard paste / drop → base64 → apex.server.process('APEX_FS_UPLOAD', {...})
```

1. The Files-explorer **Upload** button, a clipboard **paste**, or a **drag-drop** onto the explorer reads the file with `FileReader` and base64-encodes it
2. It fires the same-origin `APEX_FS_UPLOAD` ON-DEMAND process with the `session_id`, target folder, filename, and the base64 payload (large data goes in `p_clob_01`)
3. `[PL/SQL] APEX_FS_UPLOAD` relays `POST /api/fs/<session_id>/upload` through the **OCI gateway**
4. `[QUART] fs_upload()` decodes the base64 (stripping any `data:` URL prefix), enforces the ~25 MB cap, and saves via `file_tools.save_uploaded_file()` under `<session>/<folder>/` (auto-suffixing on a name collision). The new entry then appears in the explorer listing

### Step H2 — File-System Operations (list / mkdir / rename / move / copy / delete)

```
[JS] explorer action → apex.server.process('APEX_FS', {op, …})
[PL/SQL] APEX_FS → [GW] → /api/fs/<sid>/<op>
```

5. All other explorer operations go through a **single `APEX_FS` dispatcher** process, which relays to the matching Python route — `/api/fs/<sid>/list`, `/mkdir`, `/rename`, `/move`, `/copy`, `/delete`. Each op is scoped to the session root by `file_tools._safe_path`

### Step H3 — Chat-Attachment Mirroring

6. Attachments sent with a chat message (Flow B, Step B5) are also **mirrored into the session's `input/` folder** by `worker._process()` (`file_tools.save_input_file()`, idempotent), so uploads sit in the Files explorer next to generated output

### Step H4 — Lifecycle

7. A session's Files workspace never outlives the conversation: **deleting a chat purges its entire work-area folder** (`file_tools.purge_session_files()` — via the `APEX_FS` purge route, or the in-server session-files sweeper reconciling folders against `APAG_SESSIONS`)

---

## 10. JS Function Reference

| Function | Description |
|---|---|
| `send()` | Main entry point for message submission; validates input, appends user bubble, calls `APEX_CHAT_SUBMIT` |
| `streamPoll(requestId)` | Sets up the polling interval; calls `APEX_CHAT_STREAM` every 500ms |
| `appendDelta(delta)` | Appends a streamed text delta to the active assistant message bubble |
| `finalizeStream()` | Called when streaming is done; renders markdown, re-enables input, calls `refreshMeters()` |
| `appendMessage(role, content)` | Creates and inserts a new message bubble in the chat area |
| `loadSession(sessionId)` | Switches the chat area to a different session; calls `APEX_SESSION_LOAD` |
| `refreshSidebar()` | Reloads the session list from `APEX_SESSIONS_LIST` |
| `refreshMeters()` | Calls `APEX_USAGE_STATS` and updates the context donut + daily bar charts |
| `compactSession(sessionId)` | Initiates user-triggered compaction |
| `renameSession(sessionId, newTitle)` | Calls `APEX_SESSION_RENAME` and updates the sidebar |
| `deleteSession(sessionId)` | Calls `APEX_SESSION_DELETE` with confirmation |
| `handleFileSelect(event)` | Processes file input change event; validates, resizes (images), stores base64 |
| `resizeImage(file)` | Returns a Promise resolving to a base64 JPEG string, max 1568px |
| `showError(message)` | Displays a red error toast/banner in the chat area |
| `showToast(message, type)` | Generic toast notification (type: 'success', 'error', 'info') |
| `updateContextBadge()` | Refreshes the WC badge based on whether the selected app is a working copy |
| `startTurn(msg, files)` | Uploads any pending attachments (`APEX_CHAT_UPLOAD`), then submits the turn (`APEX_CHAT_SUBMIT`) and begins polling |
| download-chip click handler | Calls `APEX_FS_DOWNLOAD`, base64-decodes the response into a `Blob`, and triggers the download (guards against a missing file) |
| Files-explorer upload | Reads a file / paste / drop, base64-encodes it, calls `APEX_FS_UPLOAD`, then refreshes the listing |

---

## 11. APEX Process Reference Quick Table

Every process below is an APEX ON-DEMAND callback. Those marked "relays …" call out to the Python API via `apex_web_service.make_rest_request` through the OCI gateway; the rest run purely in the DB.

| Process Name | Trigger | Inputs | Outputs |
|---|---|---|---|
| `APEX_CHAT_SUBMIT` | Send button | message, context, `file_ids` | relays `POST /api/chat/submit`; returns numeric `request_id` |
| `APEX_CHAT_STREAM` | Poll timer | `request_id`, last seq, `from` offset | relays `GET /api/chat/stream/<id>`; delta text (paged) + status |
| `APEX_CHAT_UPLOAD` | Attach file (pre-submit) | mime, name, session, base64 | `file_id` (new `APAG_CHAT_FILES` row) |
| `APEX_CHAT_CANCEL` | Stop button | `request_id` | relays `POST /api/chat/cancel`; sets `cancel_flag='Y'` |
| `APEX_SESSION_LOAD` | Session click | `session_id` | array of turns |
| `APEX_SESSIONS_LIST` | Page load / sidebar refresh | — | array of sessions |
| `APEX_SESSION_COMPACT` | Compact button | `session_id` | `ok`, summary preview |
| `APEX_SESSION_RENAME` | Rename action | `session_id`, new title | `ok` |
| `APEX_SESSION_DELETE` | Delete action | `session_id` | `ok` |
| `APEX_USAGE_STATS` | After each turn / page load | — | context %, daily %, limits |
| `APEX_APPS_LIST` | Context selector open | — | array of apps |
| `APEX_PAGES_LIST` | App selected in context | `ctx_app_id` | array of pages |
| `APEX_SCHEMAS_LIST` | Context selector open | — | array of schemas |
| `APEX_FS` | Files explorer op | `op`, path args | relays `POST /api/fs/<sid>/<op>` — list / mkdir / rename / move / copy / delete |
| `APEX_FS_UPLOAD` | Explorer upload / paste / drop | session, folder, name, base64 | relays `POST /api/fs/<sid>/upload`; saved file |
| `APEX_FS_DOWNLOAD` | Download chip / explorer download | session, path | relays `GET /api/files/<sid>/<path>`; base64 file bytes |

---

*End of End-to-End Flow*
