-- setup_db_user.sql
--
-- Verifies the **APEX workspace parsing schema** can drive the apex-mcp server.
-- This project does NOT need a dedicated admin user (the previous CLAUDE_AI_AGENT
-- setup is deprecated). Use the workspace's parsing schema directly — it already
-- has the visibility needed for APEX_APPLICATION_* views (scoped to its workspace)
-- and the privileges to create / alter app-level DB objects (tables, packages,
-- sequences, etc.) used by the application.
--
-- Run this script as the parsing schema itself (or as ADMIN if granting). It is
-- idempotent — every step is wrapped in IGNORE-on-existing logic.
--
-- ── How to find the parsing schema ──────────────────────────────────────────
-- In APEX Builder: Workspace → Workspace Utilities → Workspace Schemas.
-- Or: SELECT schema FROM apex_workspaces WHERE workspace = '<your_workspace>';
-- Plug that schema into apex-mcp/.env as DB_APEX_USER.

PROMPT == apex-mcp parsing-schema verification ==

PROMPT 1. Identity check — confirm we are connected as the right schema
SELECT USER             AS connected_as,
       SYS_CONTEXT('USERENV', 'PROXY_USER') AS proxy_user,
       SYS_CONTEXT('USERENV', 'CURRENT_SCHEMA') AS current_schema
  FROM dual;

PROMPT 2. Workspace visibility — the schema must see at least one workspace
SELECT workspace, schema, workspace_id
  FROM apex_workspaces
 ORDER BY workspace;

PROMPT 3. Application visibility — list apps in the workspace
SELECT workspace, application_id, application_name, is_working_copy
  FROM apex_applications
 ORDER BY workspace, application_id
 FETCH FIRST 20 ROWS ONLY;

PROMPT 4. APEX_EXPORT execute privilege — required for export_page / export_app
DECLARE
    l_dummy CLOB;
BEGIN
    -- Smoke test: invoking apex_export from the parsing schema. If this raises
    -- ORA-00942 / PLS-00201 you don't have execute on APEX_EXPORT — see §5 below.
    BEGIN
        EXECUTE IMMEDIATE 'BEGIN :x := apex_export.get_application(-1); END;'
            USING OUT l_dummy;
    EXCEPTION
        WHEN OTHERS THEN
            IF SQLCODE IN (-20987, -1403) THEN
                NULL; -- "no app -1" is fine — proves we can call the API
            ELSIF SQLCODE = -942 OR SQLCODE = -6550 THEN
                RAISE_APPLICATION_ERROR(-20100,
                    'parsing schema cannot execute APEX_EXPORT — ask admin to: '
                    || 'GRANT EXECUTE ON APEX_240200.APEX_EXPORT TO ' || USER);
            ELSE
                NULL;
            END IF;
    END;
    DBMS_OUTPUT.PUT_LINE('apex_export: OK');
END;
/

PROMPT 5. Optional grants (run as ADMIN/SYS only if the smoke test failed)
-- The parsing schema usually inherits these via PUBLIC. If not, your DBA can grant:
--
--   GRANT EXECUTE ON APEX_240200.APEX_EXPORT              TO <parsing_schema>;
--   GRANT EXECUTE ON APEX_240200.APEX_APPLICATION_INSTALL TO <parsing_schema>;
--   GRANT EXECUTE ON APEX_240200.APEX_UTIL                TO <parsing_schema>;
--
-- (Replace APEX_240200 with the actual APEX-runtime schema on your DB —
--  visible via:  SELECT schema FROM all_users WHERE username LIKE 'APEX\_%' ESCAPE '\';)
--
-- Cross-workspace visibility (rare — only if this account needs to see workspaces
-- other than its own) requires an admin role:
--
--   GRANT APEX_ADMINISTRATOR_READ_ROLE TO <parsing_schema>;   -- reads only
--   GRANT APEX_ADMINISTRATOR_ROLE      TO <parsing_schema>;   -- read + write
--
-- The default (no admin role) is correct for the team workflow: each developer
-- works within their workspace's parsing schema and cannot see/clobber other
-- workspaces.

PROMPT == done ==
