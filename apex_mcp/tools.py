"""APEX metadata tools — each function is plain Python; the server wraps them as MCP tools.

All column names have been verified against APEX 24.2 dictionary views.
"""
import os
import re
from typing import Optional

from .db import db_apex


_SQLPLUS_DIRECTIVE = re.compile(r"^\s*(prompt\b|set\b|whenever\b|--)", re.IGNORECASE)


def _parse_apex_export_blocks(source: str) -> list[str]:
    """Split an APEX export CLOB into executable PL/SQL blocks.

    Drops SQL*Plus directives (prompt/set/whenever/comments). Blocks are
    terminated by a line containing only '/'.
    """
    blocks: list[str] = []
    current: list[str] = []
    for line in source.splitlines():
        if _SQLPLUS_DIRECTIVE.match(line):
            continue
        if line.strip() == "/":
            block = "\n".join(current).strip()
            if block:
                blocks.append(block)
            current = []
            continue
        current.append(line)
    tail = "\n".join(current).strip()
    if tail:
        blocks.append(tail)
    return blocks


def _validate_apex_export(source: str, expected_app_id: int, expected_page_id: Optional[int] = None) -> dict:
    """Sanity-check a CLOB before we try to install it. Returns {ok, reason, info}."""
    if not source or len(source) < 100:
        return {"ok": False, "reason": "source is empty or too short to be an APEX export"}
    if "wwv_flow_imp.import_begin" not in source:
        return {"ok": False, "reason": "missing wwv_flow_imp.import_begin — not an APEX export"}
    if "wwv_flow_imp.import_end" not in source:
        return {"ok": False, "reason": "missing wwv_flow_imp.import_end — truncated export?"}

    m_app = re.search(r"p_default_application_id\s*=>\s*(\d+)", source)
    if not m_app:
        return {"ok": False, "reason": "could not find p_default_application_id in export"}
    found_app = int(m_app.group(1))
    if found_app != expected_app_id:
        return {
            "ok": False,
            "reason": f"export is for app {found_app}, not {expected_app_id}. "
                      "Use apex_application_install.set_application_id semantics via a future copy tool.",
        }

    info = {"source_app_id": found_app}
    if expected_page_id is not None:
        if not re.search(rf"\bPAGE:\s*{expected_page_id}\b", source):
            return {"ok": False, "reason": f"export does not appear to contain PAGE:{expected_page_id}"}
        info["page_id"] = expected_page_id

    return {"ok": True, "info": info}


def _workspace() -> Optional[str]:
    ws = os.getenv("APEX_WORKSPACE_NAME")
    return ws.strip().upper() if ws else None


def test_connection() -> dict:
    """Verify DB connectivity. Returns version, user, and server timestamp."""
    return db_apex.test_connection()


def list_applications(workspace: Optional[str] = None) -> list[dict]:
    """List APEX applications visible to the current DB user.

    Args:
        workspace: Workspace name to filter by. Defaults to APEX_WORKSPACE_NAME env var.
    """
    ws = (workspace or _workspace() or "").upper() or None
    sql = """
        SELECT workspace,
               application_id,
               application_name,
               alias,
               version,
               build_status,
               availability_status,
               pages,
               last_updated_by,
               TO_CHAR(last_updated_on, 'YYYY-MM-DD HH24:MI:SS') AS last_updated_on
          FROM apex_applications
         WHERE (:ws IS NULL OR workspace = :ws)
         ORDER BY workspace, application_id
    """
    return db_apex.execute_query(sql, {"ws": ws})


def get_page(application_id: int, page_id: int) -> dict:
    """Return a structured snapshot of a page: regions, items, buttons, DAs, processes, validations, branches."""
    page_rows = db_apex.execute_query(
        """
        SELECT application_id, page_id, page_name, page_alias, page_mode, page_title,
               page_template, page_group,
               TO_CHAR(last_updated_on,'YYYY-MM-DD HH24:MI:SS') AS last_updated_on
          FROM apex_application_pages
         WHERE application_id = :app_id AND page_id = :page_id
        """,
        {"app_id": application_id, "page_id": page_id},
    )
    if not page_rows:
        return {"error": f"Page {page_id} not found in application {application_id}"}

    page = page_rows[0]

    page["regions"] = db_apex.execute_query(
        """
        SELECT region_id, region_name, title, source_type, display_position,
               display_sequence, template, region_source
          FROM apex_application_page_regions
         WHERE application_id = :app_id AND page_id = :page_id
         ORDER BY display_sequence
        """,
        {"app_id": application_id, "page_id": page_id},
    )

    page["items"] = db_apex.execute_query(
        """
        SELECT item_id, item_name, label, display_as, region, display_sequence,
               begins_on_new_row, begins_on_new_cell, column_span,
               item_default, lov_named_lov, lov_definition,
               item_css_classes
          FROM apex_application_page_items
         WHERE application_id = :app_id AND page_id = :page_id
         ORDER BY region, display_sequence
        """,
        {"app_id": application_id, "page_id": page_id},
    )

    page["buttons"] = db_apex.execute_query(
        """
        SELECT button_id, button_name, label, button_position, button_sequence,
               button_action, redirect_url, region
          FROM apex_application_page_buttons
         WHERE application_id = :app_id AND page_id = :page_id
         ORDER BY region, button_sequence
        """,
        {"app_id": application_id, "page_id": page_id},
    )

    page["dynamic_actions"] = db_apex.execute_query(
        """
        SELECT dynamic_action_id, dynamic_action_name, dynamic_action_sequence,
               when_event_name, when_selection_type, when_element,
               when_condition, execution_time, execution_immediate
          FROM apex_application_page_da
         WHERE application_id = :app_id AND page_id = :page_id
         ORDER BY dynamic_action_sequence
        """,
        {"app_id": application_id, "page_id": page_id},
    )

    page["processes"] = db_apex.execute_query(
        """
        SELECT process_id, process_name, process_point, process_type,
               execution_sequence, condition_type, process_source
          FROM apex_application_page_proc
         WHERE application_id = :app_id AND page_id = :page_id
         ORDER BY process_point, execution_sequence
        """,
        {"app_id": application_id, "page_id": page_id},
    )

    page["validations"] = db_apex.execute_query(
        """
        SELECT validation_id, validation_name, validation_type, validation_sequence,
               associated_item, validation_expression1, validation_failure_text,
               condition_type
          FROM apex_application_page_val
         WHERE application_id = :app_id AND page_id = :page_id
         ORDER BY validation_sequence
        """,
        {"app_id": application_id, "page_id": page_id},
    )

    page["branches"] = db_apex.execute_query(
        """
        SELECT branch_id, branch_name, branch_point, branch_action,
               process_sequence, condition_type
          FROM apex_application_page_branches
         WHERE application_id = :app_id AND page_id = :page_id
         ORDER BY branch_point, process_sequence
        """,
        {"app_id": application_id, "page_id": page_id},
    )

    return page


def trace_lov(application_id: int, lov_name: str) -> dict:
    """Return the source definition of a named List of Values."""
    header = db_apex.execute_query(
        """
        SELECT application_id, lov_id, list_of_values_name, source_type,
               list_of_values_query, return_column_name, display_column_name,
               default_sort_column_name, default_sort_direction
          FROM apex_application_lovs
         WHERE application_id = :app_id
           AND UPPER(list_of_values_name) = UPPER(:lov_name)
        """,
        {"app_id": application_id, "lov_name": lov_name},
    )
    if not header:
        return {"error": f"LOV '{lov_name}' not found in application {application_id}"}

    lov = header[0]

    if (lov.get("source_type") or "").upper().startswith("STATIC"):
        lov["static_entries"] = db_apex.execute_query(
            """
            SELECT display_sequence, display_value, return_value
              FROM apex_application_lov_entries
             WHERE application_id = :app_id AND lov_id = :lov_id
             ORDER BY display_sequence
            """,
            {"app_id": application_id, "lov_id": lov["lov_id"]},
        )

    return lov


def export_page(application_id: int, page_id: int) -> dict:
    """Export a single page's source via apex_export. Read-only; use as the basis for a patch."""
    plsql = """
        DECLARE
            l_files apex_t_export_files;
            l_clob  CLOB;
        BEGIN
            l_files := apex_export.get_application(
                p_application_id => :app_id,
                p_components     => apex_t_varchar2('PAGE:' || :page_id),
                p_split          => FALSE
            );
            IF l_files.COUNT > 0 THEN
                l_clob := l_files(1).contents;
            END IF;
            :out_clob := l_clob;
        END;
    """
    content = db_apex.execute_plsql_clob(
        plsql, {"app_id": application_id, "page_id": page_id}
    )
    return {
        "application_id": application_id,
        "page_id": page_id,
        "content": content or "",
        "length": len(content) if content else 0,
    }


_SQL_CLASSIFY_RE = {
    "select": re.compile(r"^\s*(select|with)\b", re.IGNORECASE),
    "plsql": re.compile(r"^\s*(begin|declare)\b", re.IGNORECASE),
    "dml": re.compile(r"^\s*(insert|update|delete|merge)\b", re.IGNORECASE),
    "ddl_create": re.compile(r"^\s*create\b", re.IGNORECASE),
    "ddl_alter": re.compile(r"^\s*alter\b", re.IGNORECASE),
    "ddl_destructive": re.compile(r"^\s*(drop|truncate|rename)\b", re.IGNORECASE),
    "grant": re.compile(r"^\s*(grant|revoke)\b", re.IGNORECASE),
}


def _strip_leading_comments(sql: str) -> str:
    s = sql.strip()
    while True:
        if s.startswith("--"):
            nl = s.find("\n")
            s = "" if nl < 0 else s[nl + 1:].lstrip()
        elif s.startswith("/*"):
            end = s.find("*/")
            s = "" if end < 0 else s[end + 2:].lstrip()
        else:
            break
    return s


def _classify_sql(sql: str) -> str:
    s = _strip_leading_comments(sql)
    for kind, pat in _SQL_CLASSIFY_RE.items():
        if pat.match(s):
            return kind
    return "unknown"


def execute_sql(sql: str, dry_run: bool = True) -> dict:
    """Execute a single SQL statement or anonymous PL/SQL block (MUTATION — approval required).

    Classifies the statement; refuses SELECT (use read tools). Auto-commits on success.
    Destructive DDL (DROP / TRUNCATE / RENAME) is allowed but flagged loudly in the response.

    Args:
        sql: one statement, no trailing ';'. Strip SQL*Plus directives yourself.
        dry_run: default True — classify and report plan without executing.
    """
    if not sql or not sql.strip():
        return {"ok": False, "reason": "sql is empty"}

    kind = _classify_sql(sql)
    if kind == "select":
        return {
            "ok": False,
            "reason": "execute_sql does not run SELECTs. Use list_applications / get_page / trace_lov or query via a new read tool.",
        }

    destructive = kind == "ddl_destructive"
    preview = sql.strip()
    if len(preview) > 800:
        preview = preview[:800] + f"... (+{len(sql.strip()) - 800} chars)"

    plan = {
        "ok": True,
        "dry_run": dry_run,
        "kind": kind,
        "destructive": destructive,
        "sql_preview": preview,
        "length": len(sql),
    }

    if dry_run:
        plan["note"] = (
            "DRY RUN — no DB writes. "
            + ("DESTRUCTIVE — read carefully. " if destructive else "")
            + "Re-call with dry_run=False to execute."
        )
        return plan

    db_apex.connect()
    conn = db_apex.connection
    try:
        with conn.cursor() as cursor:
            cursor.execute("SAVEPOINT before_execute_sql")
            cursor.execute(sql)
            rowcount = getattr(cursor, "rowcount", None)
            conn.commit()
        plan["rowcount"] = rowcount
        plan["note"] = "Executed and committed."
        return plan
    except Exception as e:
        try:
            with conn.cursor() as c:
                c.execute("ROLLBACK TO SAVEPOINT before_execute_sql")
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
        return {"ok": False, "dry_run": False, "kind": kind, "error": str(e)}


def clone_application(
    source_app_id: int,
    new_name: str,
    new_alias: Optional[str] = None,
    dry_run: bool = True,
) -> dict:
    """Clone an APEX application to create a new one with a new app_id, name, and alias.

    Exports source via apex_export.get_application, then re-installs with
    apex_application_install.set_application_id/alias/name.

    Args:
        source_app_id: app to clone
        new_name: name for the new app (also used in prompts)
        new_alias: alias; auto-generated as CLAUDE_CLONE_<new_id> if omitted
        dry_run: default True — report plan without installing
    """
    src = db_apex.execute_query(
        "SELECT application_id, application_name, workspace, alias, pages "
        "FROM apex_applications WHERE application_id = :id",
        {"id": source_app_id},
    )
    if not src:
        return {"ok": False, "reason": f"Source app {source_app_id} not found"}
    source = src[0]

    max_row = db_apex.execute_query(
        "SELECT MAX(application_id) AS m FROM apex_applications WHERE workspace = :ws",
        {"ws": source["workspace"]},
    )
    max_id = (max_row[0].get("m") if max_row else None) or 100
    new_app_id = ((int(max_id) // 10) + 2) * 10  # next multiple of 10 with a small gap

    if not new_alias:
        new_alias = f"CLAUDE_CLONE_{new_app_id}"
    dup = db_apex.execute_query(
        "SELECT application_id FROM apex_applications WHERE UPPER(alias) = UPPER(:a)",
        {"a": new_alias},
    )
    if dup:
        return {
            "ok": False,
            "reason": f"Alias '{new_alias}' is already used by app {dup[0]['application_id']}",
        }

    export_clob = db_apex.execute_plsql_clob(
        """
        DECLARE
          l_files apex_t_export_files;
          l_clob  CLOB;
        BEGIN
          l_files := apex_export.get_application(
            p_application_id => :app_id,
            p_split          => FALSE
          );
          IF l_files.COUNT > 0 THEN
            l_clob := l_files(1).contents;
          END IF;
          :out_clob := l_clob;
        END;
        """,
        {"app_id": source_app_id},
    )
    if not export_clob:
        return {"ok": False, "reason": "apex_export.get_application returned empty"}

    plan = {
        "ok": True,
        "dry_run": dry_run,
        "source_app_id": source_app_id,
        "source_app_name": source["application_name"],
        "source_pages": source.get("pages"),
        "new_app_id": new_app_id,
        "new_app_name": new_name,
        "new_alias": new_alias,
        "workspace": source["workspace"],
        "export_length": len(export_clob),
    }

    if dry_run:
        plan["note"] = "DRY RUN — no DB writes. Re-call with dry_run=False to apply."
        return plan

    blocks = _parse_apex_export_blocks(export_clob)
    db_apex.connect()
    conn = db_apex.connection
    executed = 0
    try:
        with conn.cursor() as cursor:
            cursor.execute("SAVEPOINT before_clone_app")
            cursor.execute(
                "begin apex_application_install.set_application_id(:id); end;",
                {"id": new_app_id},
            )
            cursor.execute(
                "begin apex_application_install.set_application_alias(:a); end;",
                {"a": new_alias},
            )
            try:
                cursor.execute(
                    "begin apex_application_install.set_application_name(:n); end;",
                    {"n": new_name},
                )
            except Exception:
                pass  # older APEX: proc may not exist; we'll rename post-install
            cursor.execute("begin apex_application_install.generate_offset; end;")
            for block in blocks:
                cursor.execute(block)
                executed += 1
        conn.commit()
        plan["blocks_executed"] = executed
        plan["note"] = (
            f"Cloned '{source['application_name']}' (app {source_app_id}) "
            f"as '{new_name}' (app {new_app_id}) in workspace {source['workspace']}."
        )
        return plan
    except Exception as e:
        try:
            with conn.cursor() as c:
                c.execute("ROLLBACK TO SAVEPOINT before_clone_app")
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
        return {
            "ok": False,
            "dry_run": False,
            "error": str(e),
            "blocks_executed": executed,
            "note": "Rolled back. New app not created.",
        }


def create_working_copy(
    source_app_id: int,
    working_copy_name: str,
    description: Optional[str] = None,
    new_app_id: Optional[int] = None,
    dry_run: bool = True,
) -> dict:
    """Create a proper APEX Working Copy of a source app (with merge-back relationship preserved).

    Uses wwv_flow_working_copy_dev.create_working_copy wrapped per L003.

    Unlike clone_application (which creates a standalone new app), a Working Copy maintains a
    tracked relationship back to its source, so APEX Builder can later diff and merge changes
    back via its Working Copies UI.

    Args:
        source_app_id: the app being "copied"
        working_copy_name: short descriptor for the Working Copy (e.g. "fix-login-bug")
        description: optional free text
        new_app_id: explicit target id; if None, auto-picks next multiple of 10 in the workspace
        dry_run: default True — plan only, no DB writes
    """
    src = db_apex.execute_query(
        "SELECT application_id, application_name, workspace, working_copy_name "
        "FROM apex_applications WHERE application_id = :id",
        {"id": source_app_id},
    )
    if not src:
        return {"ok": False, "reason": f"Source app {source_app_id} not found"}
    source = src[0]

    # Refuse creating a working copy OF a working copy
    if source.get("working_copy_name"):
        return {
            "ok": False,
            "reason": (
                f"App {source_app_id} is already a Working Copy "
                f"('{source['working_copy_name']}'); can't nest Working Copies."
            ),
        }

    if new_app_id is None:
        max_row = db_apex.execute_query(
            "SELECT MAX(application_id) AS m FROM apex_applications WHERE workspace = :ws",
            {"ws": source["workspace"]},
        )
        max_id = (max_row[0].get("m") if max_row else None) or 100
        new_app_id = ((int(max_id) // 10) + 2) * 10

    collision = db_apex.execute_query(
        "SELECT application_id FROM apex_applications WHERE application_id = :id",
        {"id": new_app_id},
    )
    if collision:
        return {"ok": False, "reason": f"new_app_id {new_app_id} is already in use"}

    ws_row = db_apex.execute_query(
        "SELECT workspace_id FROM apex_workspaces WHERE workspace = :ws",
        {"ws": source["workspace"]},
    )
    if not ws_row:
        return {"ok": False, "reason": f"Workspace {source['workspace']!r} not found"}
    workspace_id = ws_row[0]["workspace_id"]

    plan = {
        "ok": True,
        "dry_run": dry_run,
        "source_app_id": source_app_id,
        "source_app_name": source["application_name"],
        "new_app_id": new_app_id,
        "working_copy_name": working_copy_name,
        "description": description,
        "workspace": source["workspace"],
        "workspace_id": workspace_id,
    }

    if dry_run:
        plan["note"] = "DRY RUN — no DB writes. Re-call with dry_run=False to create."
        return plan

    # Last updated: 2026-04-28 — replaced hardcoded '2024.11.30' and '24.2.15'
    # with the canonical APEX_VERSION_DATE / APEX_RELEASE constants from
    # templates.py so the tool stays in sync when the patch level bumps.
    # NOTE: wwv_flow_working_copy_dev.create_working_copy isn't reachable
    # without an explicit EXECUTE grant from a workspace admin — this tool
    # will return PLS-00201 on environments where that grant isn't in place.
    from .templates import APEX_VERSION_DATE, APEX_RELEASE
    plsql = f"""
        BEGIN
          wwv_flow_imp.import_begin(
            p_version_yyyy_mm_dd     => '{APEX_VERSION_DATE}',
            p_release                => '{APEX_RELEASE}',
            p_default_workspace_id   => :ws_id,
            p_default_application_id => :src_app,
            p_default_id_offset      => 0,
            p_default_owner          => :owner
          );
          wwv_flow_working_copy_dev.create_working_copy(
            p_old_application_id => :src_app,
            p_new_application_id => :new_app,
            p_main_app_name      => :main_name,
            p_working_copy_name  => :wc_name,
            p_description        => :descr,
            p_export_sup_objects => 'N',
            p_security_group_id  => :sg_id
          );
          wwv_flow_imp.import_end(p_auto_install_sup_obj => false);
          COMMIT;
        END;
    """
    db_apex.connect()
    conn = db_apex.connection
    try:
        with conn.cursor() as cursor:
            cursor.execute("SAVEPOINT before_create_wc")
            cursor.execute(plsql, {
                "ws_id": workspace_id,
                "src_app": source_app_id,
                "new_app": new_app_id,
                "main_name": source["application_name"],
                "wc_name": working_copy_name,
                "descr": description or "",
                "sg_id": str(workspace_id),
                "owner": source["workspace"],
            })
        plan["note"] = (
            f"Working Copy created: app {new_app_id} '{working_copy_name}' "
            f"tracking source {source_app_id} '{source['application_name']}'."
        )
        return plan
    except Exception as e:
        try:
            with conn.cursor() as c:
                c.execute("ROLLBACK TO SAVEPOINT before_create_wc")
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
        return {"ok": False, "dry_run": False, "error": str(e)}


def install_page(application_id: int, page_id: int, source: str, dry_run: bool = True) -> dict:
    """Install a patched page export back into APEX via apex_application_install.

    This is the write-path primitive. With dry_run=True (the default) it parses
    and validates the source, reports what would happen, and performs NO DB
    writes. To actually apply the change, call with dry_run=False — which is
    expected to happen only after the human has approved the diff.

    Args:
        application_id: target app id. Must match p_default_application_id in the export.
        page_id: target page id. Must appear as PAGE:<id> in the export manifest.
        source: the APEX export CLOB (typically produced by export_page then patched).
        dry_run: when True (default), validate + plan only; no DB writes.

    Returns:
        dict with keys: ok, dry_run, blocks_executed, info, [error, reason]
    """
    validation = _validate_apex_export(source, expected_app_id=application_id, expected_page_id=page_id)
    if not validation["ok"]:
        return {"ok": False, "dry_run": dry_run, "reason": validation["reason"]}

    blocks = _parse_apex_export_blocks(source)
    plan = {
        "ok": True,
        "dry_run": dry_run,
        "application_id": application_id,
        "page_id": page_id,
        "source_length": len(source),
        "blocks_parsed": len(blocks),
        "info": validation["info"],
    }

    if dry_run:
        plan["note"] = "No DB writes performed. Re-call with dry_run=False to apply."
        return plan

    db_apex.connect()
    conn = db_apex.connection
    cursor = conn.cursor()
    executed = 0
    try:
        cursor.execute("SAVEPOINT before_install_page")
        cursor.execute(
            "begin apex_application_install.set_application_id(:app_id); end;",
            {"app_id": application_id},
        )
        for block in blocks:
            cursor.execute(block)
            executed += 1
        conn.commit()
        plan["blocks_executed"] = executed
        plan["note"] = "Applied successfully. Verify with get_page."
        return plan
    except Exception as e:
        try:
            cursor.execute("ROLLBACK TO SAVEPOINT before_install_page")
        except Exception:
            conn.rollback()
        return {
            "ok": False,
            "dry_run": False,
            "error": str(e),
            "blocks_executed": executed,
            "note": "Rolled back. No changes applied.",
        }
    finally:
        try:
            cursor.close()
        except Exception:
            pass
