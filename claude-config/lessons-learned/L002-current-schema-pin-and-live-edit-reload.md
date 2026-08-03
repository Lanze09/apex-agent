# L002 — Pin CURRENT_SCHEMA to the workspace, and edit live-imported modules atomically

**Date:** 2026-08-03
**Area:** `apex_mcp/db.py` (connection pool), `src/system_prompt.py`
**Severity:** medium (correctness of ad-hoc SQL) + operational (live server crash)

## Symptom that surfaced it

During reasoning stress-testing, the agent was asked *"which APAG_ table holds the most rows?"* It ran a live `COUNT(*)`, found only four tables (`APAG_FEEDBACK`, `APAG_FEEDBACK_REPLIES`, `APAG_FEEDBACK_FILES`, `APAG_FEEDBACK_REPLY_FILES`, ≤6 rows) and stated they were *"in the CC_CONVERSION schema I can read."* Both claims were wrong:

- Those four tables are owned by **ADMIN**, not CC_CONVERSION.
- The pool authenticates as **ADMIN** (`DB_APEX_USER`), so unqualified names and `USER_TABLES` resolve against **ADMIN**, not the workspace. The real workspace tables (IDM app 1000, DQA, and this app's own `APAG_KB_VECTORS` = 5,010 rows, etc.) live in **CC_CONVERSION** and were invisible to an unqualified query.

Net effect: any user asking the agent to count/query a workspace table by **unqualified** name (`SELECT COUNT(*) FROM CC_CNV_MAPPING_RULES_TBL`) would get `ORA-00942`, and the agent misreported its own schema.

## Root cause

The pool connects as the ADB admin account but never sets a session default schema, so `CURRENT_SCHEMA = ADMIN`. All *internal* SQL happens to work because it is explicitly `CC_CONVERSION.`-qualified everywhere (memory, compact, worker, knowledge_store, rag). Only the **user-facing** `query_sql`/`list_tables`/`describe_table` paths, which take unqualified names, were affected.

## Fix

1. **Pin the session default schema.** Added a pool `session_callback` (`_init_session`) in `apex_mcp/db.py` that runs `ALTER SESSION SET CURRENT_SCHEMA = CC_CONVERSION` on every acquire. Schema comes from `DB_APP_SCHEMA` (default `CC_CONVERSION`), validated against a plain-identifier regex before concatenation (CURRENT_SCHEMA takes no bind variable). Guarded so a bad value can never break connection handout. Purely additive: qualified internal SQL is unaffected; APEX views are public synonyms; nothing in the codebase references the ADMIN-owned `APAG_FEEDBACK*` tables.
2. **Correct the agent's self-model.** `system_prompt.py` Environment now states the session default schema is CC_CONVERSION, that `USER_TABLES` reflects the *authenticated* account (use `ALL_TABLES WHERE owner='CC_CONVERSION'` to enumerate workspace tables, never `USER_TABLES`), and to never claim a different current schema.

Verified: `SYS_CONTEXT('USERENV','CURRENT_SCHEMA')='CC_CONVERSION'` while `SESSION_USER='ADMIN'`; unqualified `COUNT(*)` on `APAG_KB_VECTORS`→5,010 and, end-to-end through the live chat, `CC_CNV_MAPPING_RULES_TBL`→88,305 (exact live count, no ORA-00942).

> Note: `USER_TABLES`-based tools (`list_tables`/`describe_table`) still key off the authenticated account (ADMIN) — `CURRENT_SCHEMA` does not change `USER_*` views. The prompt now steers those to `ALL_TABLES … owner='CC_CONVERSION'`. If a future change wants them schema-correct by default, switch them to `ALL_TABLES`/`ALL_TAB_COLUMNS` filtered by `SYS_CONTEXT('USERENV','CURRENT_SCHEMA')`.

## Operational lesson (the part that bit)

`src/server.py` runs `db.py` in a long-lived process. The edit added a use of `re` (`re.match`) and its `import re` in **two separate edits**. In the gap between them the server got restarted and crashed at import: `NameError: name 're' is not defined` — taking the live chat down until a manual restart.

**Rule:** when editing a module imported by a live long-running service, keep each saved state runnable. Add the `import` in the *same* edit as (or before) the code that uses it; never leave the file in a state where a restart/reload would hit an undefined name. After editing such a module, do a real import test (`python -c "import apex_mcp.db"`), not just `py_compile` (which passes on forward-reference NameErrors), then restart and confirm `/api/health` → 200.
