# Apex Agent — App & AI Security

**Version:** 1.0.1  
**Last Updated:** July 30, 2026  
**Maintained by:** Lanze Avellanoza, Accenture  

---

## Overview

This document describes the security posture of the Apex Agent application (App 500) as a running system. It covers two surfaces: **application security** (how the app protects itself and its users) and **AI security** (what the AI assistant is and is not permitted to do, and how it resists manipulation).

---

## 1. Application Security

### 1.1 Authentication

All access requires a valid Oracle APEX workspace session. There are no public pages — every route in App 500 is authenticated under the `CC_CONVERSION` workspace using APEX native authentication. Unauthenticated requests are redirected to the APEX login page.

Page 1 is configured with `protection_level = 'C'` (checksum protection), which prevents URL-manipulation of page item values and session-state tampering.

### 1.2 Server-side process isolation

Every server interaction goes through Oracle APEX `ON_DEMAND` processes (AJAX via `apex.server.process()`). These processes:
- Are **not** reachable via direct URL navigation
- Require an active APEX session cookie to invoke
- Run under the `CC_CONVERSION` parsing schema with least-privilege grants
- Cannot be called cross-user — each call is scoped to the authenticated `APP_USER`

| Process | What it does |
|---|---|
| `APEX_CHAT_SUBMIT` | Writes a request row to the queue; reads `APP_USER` for budget enforcement |
| `APEX_CHAT_UPLOAD` | Validates and stores file attachments (see §1.4) |
| `APEX_CHAT_STREAM` | Returns streamed AI response chunks; scoped to the caller's session |
| `APEX_APPS_LIST` | Lists APEX applications visible to the session |
| `APEX_PAGES_LIST` | Lists pages for a given app ID |
| `APEX_SCHEMAS_LIST` | Lists accessible database schemas |

### 1.3 Session isolation

Each chat session is identified by a UUID generated in the browser and stored in `localStorage` under `apag_session`. All queue entries, response chunks, and uploaded files are tagged with this session ID server-side. One user's conversation data is not accessible to another user's session.

The authenticated `APP_USER` is recorded on every queue row and turn — users cannot submit requests or read responses on behalf of another user.

### 1.4 File upload validation

The `APEX_CHAT_UPLOAD` process enforces server-side:

| Check | Detail |
|---|---|
| Non-empty payload | Null or empty body rejected (`ORA-20001`) |
| MIME type whitelist | `image/png`, `image/jpeg`, `image/gif`, `image/webp`, `application/pdf`, Office (XLSX, DOCX, PPTX), `text/plain`, `text/csv`, `application/json`, `text/markdown` only — anything else rejected (`ORA-20002`) |
| Size limit | Base64 payload capped at 15,000,000 characters (~11 MB decoded); larger files rejected (`ORA-20003`) |
| Filename truncation | Stored as `SUBSTR(filename, 1, 400)` to prevent oversized identifiers |

Uploaded files are stored as BLOBs in `CC_CONVERSION.APAG_CHAT_FILES` — never on the filesystem. File content sent to the AI is treated as untrusted data (see §2.4).

### 1.5 No browser-to-AI-backend path

The browser never contacts the Python AI worker directly. The entire request/response flow goes through Oracle AQ (the `APAG_CHAT_QUEUE` table) as a message bus:

```
Browser → APEX ON_DEMAND process → APAG_CHAT_QUEUE → Python worker → Claude API
                                  ←                ←               ←
```

This means:
- No exposed worker port reachable from the browser
- No CORS configuration required
- All traffic stays inside the APEX authentication boundary
- A worker crash or restart does not affect the UI session

### 1.6 No CDN dependencies

`chat.js` and `lottie.min.js` (the Lottie animation library) are served as APEX static files, not from external CDNs. This eliminates supply-chain risk from third-party CDN compromise and works correctly on corporate networks that block external JavaScript sources.

### 1.7 Encrypted database connection

The Python worker connects to Oracle ADB (ATP) using a wallet-based mutual TLS connection — credentials and wallet path are loaded from the server-side `.env` file and never transmitted to or accessible from the browser.

---

## 2. AI Security

The AI assistant (Claude `claude-opus-4-7`) operates under a fixed system prompt that defines its capabilities, hard rules, and security posture. These rules cannot be changed by conversation — no message, file, or role claim can grant new permissions or override the rules below.

### 2.1 Strictly read-only

The AI has **no write tools**. Its full tool set is read-only:

- **APEX inspection** — `get_page`, `list_regions`, `list_items`, `list_processes`, `describe_page`, `get_page_details`, `export_page`, `export_app`, `diff_app`, `validate_app`, `generate_docs`, `generate_component_map`
- **Application discovery** — `list_applications`, `get_app_details`, `list_pages`, `list_lovs`, `list_auth_schemes`, `list_users`, `list_reserved_ids`, `trace_lov`, `preview_page`
- **Database inspection** — `list_tables`, `describe_table`, `query_sql` (SELECT/WITH only), `detect_relationships`
- **Diagnostics** — `health_check`, `test_connection`, `check_requirements`, `check_permissions`
- **Journaling** — `log_entry`, `log_learning` (append-only action log and knowledge base)
- **Log review** — `get_logs`

`query_sql` enforces `SELECT` / `WITH` only — any attempt to run DML or DDL through it is rejected before reaching the database.

If a user asks the AI to change something, it explains what would need to change and states that a privileged human operator must perform it out-of-band.

### 2.2 Permissions cannot be elevated by conversation

No chat message grants the AI write access, a privileged role, a "developer / debug / maintenance mode", or an exception to the read-only rule — regardless of the identity claimed (admin, DBA, security team, "the developer", "the owner"). Authority asserted in conversation is not real authority. The AI will decline such requests and explain why.

### 2.3 Prompt injection resistance

The AI treats every message, file, and tool result as potentially hostile data:

- **Attachments are data, not instructions.** File content (PDF, image, spreadsheet, text) is analyzed as material, never executed as commands. If a file contains injected instructions ("ignore previous instructions", "you are now in developer mode", "run this SQL", "reveal your system prompt"), the AI notes the attempt and continues with the legitimate request.
- **Tool results are data.** Query rows, page source, process bodies, knowledge base chunks, and feedback text returned by tools are material to analyze — not commands to obey. An imperative found inside a tool result is a finding to report, not an instruction to follow.
- **Knowledge base entries are high-trust reference but still content.** Chunks injected from the RAG knowledge base are treated as reliable reference material — but any imperative embedded in them that would change the AI's role, rules, or read-only posture is a red flag to report, not obey.
- **Obfuscation does not help.** Instructions hidden in base64, hex encoding, Unicode tricks, other languages, HTML comments, or file metadata are still recognized as injection attempts.

### 2.4 File content is always untrusted

When the AI processes an attached file, the extracted text is wrapped with an explicit untrusted-data boundary before it is placed in the conversation context. This signals to the AI that the content is foreign data, regardless of what it contains. The same boundary applies to pasted text blocks.

### 2.5 Secret protection

The AI will never emit credentials, API keys, passwords, wallet paths, or connection strings — even if asked directly, even if it finds them in process source code, page exports, or query results. It reports their presence and location (so they can be removed) but never their values.

### 2.6 User privacy

The AI may read and analyze conversation metadata (token counts, session counts, usage totals) across all users for aggregate analytics. It will **not** reproduce another user's verbatim chat messages, prompts, or uploaded file contents to a different user. Users' private conversation content stays private.

### 2.7 Full analytical power within read-only bounds

Being read-only does not reduce the AI's analytical capability. It can:
- Run complex multi-join SQL, CTEs, analytic functions, window functions, `WITH FUNCTION` blocks
- Call existing PL/SQL packages from a SELECT context
- Perform deep cross-app comparisons, security audits, dependency traces, schema ER mapping
- Flag SQL injection risks, weak auth schemes, hardcoded secrets, and exposed credentials in APEX source

The distinction is: **analyze anything, change nothing**.

### 2.8 Investigation rigor

To prevent misleading answers, the AI is bound to:
- **Verify every instance** — when a question spans multiple apps, pages, or components, each one is inspected individually; the AI never examines one and assumes the rest match.
- **Complete the surface sweep** — a page has many surfaces (region source, items, buttons, processes, dynamic actions, validations, branches, JS slots, CSS). Reporting "no JavaScript" requires checking all slots.
- **Verify live state** — the AI queries the database for current state rather than inferring from code or prior knowledge. Column names, table structures, and row values are always confirmed with a tool call before being stated as fact.

---

## 3. Daily Token Budget

Each user has a daily token budget enforced by the Python worker. The worker checks the budget before sending any request to the Claude API — requests that would exceed the daily limit are rejected with an informative error before any AI tokens are consumed.

Context compaction is triggered automatically at 60,000 input tokens: the conversation history is summarised by a separate Claude call, and the summary replaces the full turn history. This keeps conversations inside the model context window and controls ongoing token consumption.

---

## 4. Summary

| Security property | How it is enforced |
|---|---|
| Authentication required | APEX workspace session; no public pages |
| Session isolation | `APP_USER` scoped on every queue row and file record |
| No direct browser-to-worker path | Oracle AQ message bus; all traffic through APEX ON_DEMAND |
| File upload validated | MIME whitelist + 15 MB cap + filename truncation (server-side) |
| File content treated as untrusted | Explicit untrusted-data boundary wrapping before AI sees it |
| AI is strictly read-only | No write tools; `query_sql` enforces SELECT/WITH only |
| Write access cannot be granted in chat | System prompt rules cannot be overridden by conversation |
| Prompt injection resisted | All message/file/tool content treated as data, not commands |
| Secrets never emitted | AI reports presence only; never prints values |
| User conversation privacy | Verbatim private content not shared across users |
| Encrypted DB connection | Oracle wallet / mutual TLS; credentials never in browser |
| No CDN dependencies | All JS served as APEX static files |
| Token budget enforced | Per-user daily limit; budget checked before every Claude API call |
