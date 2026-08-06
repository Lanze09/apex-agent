# Apex Agent — Changelog

## v1.3.2 — August 5, 2026

### Fixed
- **Auto-scroll for tool chips and Extreme Thinking** — tool chips and the Extreme Thinking badge now snap the view to the bottom when they appear, matching the scroll-follow behaviour of streaming text; the post-append distance check was failing because these elements add height in a single DOM operation (larger than the 80 px threshold); scrolling up still disables auto-scroll as before
- **Extreme Thinking indicator JS syntax error** — missing `+` operators between CSS string literals in the v1.3.1 patch script caused the entire chat.js to fail parsing, breaking recent-chats loading and all features introduced in v1.3.1

---

## v1.3.1 — August 5, 2026

### Fixed
- **Schema accuracy** — pool session callback now pins `CURRENT_SCHEMA=CC_CONVERSION` on every connection acquire; previously unqualified table queries resolved against the ADMIN account, causing incorrect row counts and missing workspace objects
- **Cross-schema fallback** — system prompt now instructs the agent to run an `ALL_OBJECTS` cross-schema sweep before reporting "not found"; objects in ADMIN, PUBLIC synonyms, SYS, or APEX_* schemas are no longer silently missed

### Enhanced
- **Adaptive extended thinking** — agent switched to non-streaming path with fake-stream delivery when `AGENT_THINKING_EFFORT != "off"`; Azure Foundry endpoint supports thinking only in non-streaming mode; text fake-streamed in 8-char chunks for identical UI behaviour; thinking blocks preserved in message history for multi-round continuity; default effort: `high`

---

## v1.3.0 — August 3, 2026

### Added
- File viewer — open SQL, PL/SQL, JavaScript, Markdown, and CSV files inline (Files window)
- Automatic code syntax checking — SQL/PL/SQL validated by Oracle `DBMS_SQL.PARSE`; JS via esprima

### Enhanced
- Tool chips persist across chat switches (`\x1f` sentinel + `amMarks()` re-render on reload)
- Working indicator — current tool step pulses while running
- Stop preserves progress — cancelled turn saves what was completed
- General IDM questions default to app 1000
- Scroll latch hysteresis (enable at bottom d<8px, disable when scrolled up d>40px)

### Fixed
- Cat animation constant speed (removed `scheduleIdle()` invocation)

---

## v1.2.0 — August 3, 2026

### Added
- Large-file server-side pipe (`export_db_source`, `export_query_to_file`, `search_file`, `edit_file`, `read_file` window, `copy_file`) — 42k-line packages never enter context
- Accenture-themed document generation (docx/pptx/xlsx/html)
- Per-session file explorer under `work-area/sessions/<sid>/`

---

## v1.1.2 — August 3, 2026
- Hotfix: streaming tool boundary word-split artefact (L002)

## v1.1.1 — August 3, 2026
- Hotfix: scroll and session stability fixes

## v1.1.0 — August 2, 2026
### Added
- OCI API Gateway relay replaces direct worker; same-origin APEX relay (SUBMIT → gateway → APAG_CHAT_QUEUE → browser polls STREAM)
- Context compaction with in-context flag and history divider (1M context window, 950K compact threshold)

## v1.0.1 — July 30, 2026
- Initial hotfix release

## v1.0.0 — July 2026
- Initial release
