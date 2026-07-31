# Apex Agent — End-to-End Request Flow

**Version:** 1.0.1  
**Last Updated:** July 30, 2026  
**Maintained by:** Lanze Avellanoza, Accenture  

---

## Table of Contents

1. [Overview](#1-overview)
2. [Flow A: Standard Text Message](#2-flow-a-standard-text-message)
3. [Flow B: File and Image Attachment](#3-flow-b-file-and-image-attachment)
4. [Flow C: Session Compaction](#4-flow-c-session-compaction)
5. [Flow D: Auto-Compact Trigger](#5-flow-d-auto-compact-trigger)
6. [Flow E: MCP Tool Invocation](#6-flow-e-mcp-tool-invocation)
7. [JS Function Reference](#7-js-function-reference)
8. [APEX Process Reference Quick Table](#8-apex-process-reference-quick-table)

---

## 1. Overview

This document traces every code path from a user action in the browser to the final rendered response, naming exact JavaScript functions, APEX process names, Python worker steps, and API call shapes. It is intended for developers debugging issues, extending the system, or learning the internals.

### Component Key

| Symbol | Component |
|---|---|
| `[JS]` | Browser-side JavaScript (`chat.js` APEX static file) |
| `[PL/SQL]` | Oracle APEX On Demand PL/SQL process |
| `[DB]` | Oracle ADB SQL operation |
| `[PY]` | Python worker (`worker.py`) |
| `[MCP]` | MCP SSE daemon (`apex-mcp/`, port 8765) |
| `[AI]` | Azure AI Foundry — Claude Opus 4.7 |
| `[QUART]` | Quart HTTP server (`server.py`, port 8766) — used in API Gateway flow |

---

## 2. Flow A: Standard Text Message

This is the most common flow: user types a question and presses Enter or the Send button.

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

### Step 3 — APEX On Demand — Submit

```
[JS] send() → apex.server.process('APEX_CHAT_SUBMIT', {...})
```

8. `apex.server.process()` fires a POST to the APEX engine with:
   ```
   x01: message text
   x02: file data (base64, may be empty)
   x03: file name
   x04: MIME type
   x05: ctx_app_id
   x06: ctx_page_id
   x07: ctx_schema
   ```
9. `[PL/SQL] APEX_CHAT_SUBMIT` runs:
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
   - If `token_sum >= daily_limit`: returns JSON `{"error": "Daily token limit exceeded. Resets at midnight UTC."}` and exits
   - Generates a UUID `request_id`
   - INSERTs into `APAG_CHAT_QUEUE`:
     ```sql
     INSERT INTO apag_chat_queue
       (request_id, session_id, user_message, status, response,
        sequence_num, file_data, file_name, mime_type,
        ctx_app_id, ctx_page_id, ctx_schema, user_name, created_at)
     VALUES
       (:req_id, :sess_id, :msg, 'PENDING', NULL,
        0, :file_data, :file_name, :mime_type,
        :app_id, :page_id, :schema, :app_user, SYSTIMESTAMP)
     ```
   - Returns JSON `{"request_id": "<uuid>", "error": null}`

10. `[JS] send()` receives the response:
    - On error: shows a red toast, re-enables input
    - On success: stores `request_id` in a module variable, calls `streamPoll(request_id)`

### Step 4 — Worker Claims the Row

```
[PY] _poll_queue() → _process_request(row)
```

11. The worker's asyncio loop calls `_claim_next()` on a fixed interval (`POLL_INTERVAL = 1.0` second when the queue is empty)
12. `_claim_next()` executes:
    ```sql
    SELECT request_id, session_id, user_message, file_data, mime_type, file_name,
           ctx_app_id, ctx_page_id, ctx_schema, user_name
    FROM   CC_CONVERSION.APAG_CHAT_QUEUE
    WHERE  status = 'PENDING'
    ORDER  BY created_at
    FETCH  FIRST 1 ROW ONLY
    ```
13. If a row is found, the worker immediately UPDATEs `STATUS='PROCESSING'` and commits; if a concurrent worker claimed it first, the UPDATE affects 0 rows and the row is skipped
14. `_process(row)` is called with the row data

### Step 5 — Build Conversation History

```
[PY] _process_request() → _load_history(session_id)
```

15. `_load_history()` queries `APAG_TURNS`:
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
[PY] _process_request() → anthropic.messages.stream(...)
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

### Step 8 — JS Polls for Deltas

```
[JS] streamPoll(requestId) → apex.server.process('APEX_CHAT_STREAM', {...})
```

22. `streamPoll()` fires on a timer via `setInterval()`
23. It calls `APEX_CHAT_STREAM` with:
    ```
    x01: request_id
    x02: last_stream_seq seen (starts at 0)
    ```
24. `[PL/SQL] APEX_CHAT_STREAM` executes:
    ```sql
    SELECT stream_text, stream_seq, stream_tools, status, session_id, error_msg
    FROM   CC_CONVERSION.APAG_CHAT_QUEUE
    WHERE  request_id = :req_id
    ```
    Returns:
    ```json
    {
      "text": "<full accumulated response so far>",
      "seq": 14,
      "tools": "Reading page 5 of App 1000",
      "done": false,
      "session_id": "<uuid>",
      "error": null
    }
    ```
    The JS replaces (not appends to) the assistant bubble with the full `text` when `seq` has changed since the last poll. The `session_id` field allows new sessions to update `localStorage` on the first poll.

25. `[JS] streamPoll()` receives the response:
    - If `seq` has increased: replaces the assistant bubble with the new `text`; updates tool indicator from `tools`
    - Stores the new `seq` for the next poll
    - If `done: true`: calls `finalizeStream()`
    - If `error` is non-null: calls `showError(error)`, stops polling

### Step 9 — Finalize

```
[JS] finalizeStream()
[PY] _finalize_request(row, full_response, usage)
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

### Step B3 — Queue Row with File Data

During `APEX_CHAT_SUBMIT` (Flow A, Step 3), the `FILE_DATA`, `FILE_NAME`, and `MIME_TYPE` columns are populated in `APAG_CHAT_QUEUE`.

### Step B4 — Worker Builds Vision Block

```
[PY] _build_messages(row) → messages with image block
```

4. When the worker reads the queue row and `FILE_DATA` is non-null:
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
5. Inserts a special `COMPACT_REQUEST` row into `APAG_CHAT_QUEUE` with `STATUS='PENDING'` and a synthetic marker in `USER_MESSAGE`
6. Returns `{"request_id": "<uuid>", "compact": true}`

### Step C3 — Worker Compact Handler

```
[PY] _process_request(row) → _compact_session(session_id)
```

7. Worker detects the `COMPACT_REQUEST` marker in the queue row
8. `_compact_session()` loads the full turn history (same as `_load_history()`)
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
[PY] _process_request(row) → _estimate_tokens(messages)
```

1. After loading history and building the `messages[]` array, the worker estimates the token count:
   ```python
   estimated_tokens = sum(len(m['content']) // 4 for m in messages)
   ```
   (Rough approximation; the Anthropic SDK also exposes a `count_tokens()` endpoint for precision)

2. If `estimated_tokens >= settings.AGENT_COMPACT_THRESHOLD` (default 150,000):
   - Worker calls `_compact_session(session_id)` before proceeding with the Claude API call
   - After compaction completes, worker reloads history (`_load_history()`) with the compacted turns
   - The new `messages[]` array is far shorter (just the compact summary + the current user message)
   - Worker proceeds to Step 6 of Flow A with the reduced context

3. The user experience: there is a slightly longer pause before the first streamed token, but no error or interruption

---

## 6. Flow E: MCP Tool Invocation

This flow occurs mid-stream when Claude decides to call an APEX tool (e.g., to answer "What regions are on page 5 of app 1000?").

### Step E1 — Tool Call in Stream

```
[AI] → tool_use content block
[PY] _process_request() → tool call detection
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
2. `[JS]` calls an APEX On Demand process (e.g. `APEX_CHAT_CANCEL`) with the `request_id`
3. `[PL/SQL]` sets `APAG_CHAT_QUEUE.CANCEL_FLAG = 'Y'`
4. `[PY]` worker's streaming loop calls `check_cancel()` (a DB poll on `CANCEL_FLAG`) periodically; when it returns `True`, the worker emits a `cancelled` event and breaks the stream
5. Worker flushes any partial text accumulated so far and saves a partial assistant turn with `"(— interrupted)"` appended
6. Queue row is set to `STATUS = 'DONE'` with the partial response

---

## 8. JS Function Reference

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

---

## 9. APEX Process Reference Quick Table

| Process Name | Trigger | Inputs | Outputs |
|---|---|---|---|
| `APEX_CHAT_SUBMIT` | Send button | message, file data, context | `request_id` or error |
| `APEX_CHAT_STREAM` | Poll timer | `request_id`, last seq | delta, sequence, done/error |
| `APEX_SESSION_LOAD` | Session click | `session_id` | array of turns |
| `APEX_SESSIONS_LIST` | Page load / sidebar refresh | — | array of sessions |
| `APEX_SESSION_COMPACT` | Compact button | `session_id` | `ok`, summary preview |
| `APEX_SESSION_RENAME` | Rename action | `session_id`, new title | `ok` |
| `APEX_SESSION_DELETE` | Delete action | `session_id` | `ok` |
| `APEX_USAGE_STATS` | After each turn / page load | — | context %, daily %, limits |
| `APEX_APPS_LIST` | Context selector open | — | array of apps |
| `APEX_PAGES_LIST` | App selected in context | `ctx_app_id` | array of pages |
| `APEX_SCHEMAS_LIST` | Context selector open | — | array of schemas |

---

*End of End-to-End Flow*
