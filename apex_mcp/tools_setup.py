"""Setup / diagnostics tools ported from external apex-mcp (MIT).

check_requirements and check_permissions are pure reads. fix_permissions runs
GRANT statements (wrapped by protocol_write). refresh_templates hits the DB to
re-discover APEX template IDs. create_user creates a workspace user.
"""
from __future__ import annotations

import os
from typing import Optional

from .db import db_apex
from .session import session
from .utils import _esc, _blk


def check_requirements() -> dict:
    """Verify Python packages, env vars, wallet files, and DB/APEX access."""
    results: list[dict] = []

    def check(name: str, ok: bool, detail: str, fix: str = "") -> None:
        results.append({
            "check": name,
            "status": "PASS" if ok else "FAIL",
            "detail": detail,
            "fix": fix if not ok else "",
        })

    try:
        import oracledb  # noqa: F401
        check("oracledb installed", True, f"oracledb {oracledb.__version__} available")
    except ImportError:
        check("oracledb installed", False, "oracledb not found", "pip install oracledb")

    try:
        import mcp  # noqa: F401
        check("mcp installed", True, "mcp package available")
    except ImportError:
        check("mcp installed", False, "mcp not found", "pip install mcp")

    env_vars = [
        "DB_APEX_USER", "DB_APEX_PASS", "DB_APEX_DSN",
        "DB_APEX_WALLET_LOC", "DB_APEX_WALLET_PASS",
        "APEX_WORKSPACE_NAME",
    ]
    for var in env_vars:
        val = os.getenv(var)
        if val:
            masked = val[:3] + "***" if len(val) > 3 else "***"
            check(f"env:{var}", True, f"Set to: {masked}")
        else:
            check(f"env:{var}", False, "Not set",
                  f"Add {var} to apex-mcp/.env")

    wallet_dir = os.getenv("DB_APEX_WALLET_LOC", "")
    if not wallet_dir:
        check("wallet directory", False, "DB_APEX_WALLET_LOC not set",
              "Set DB_APEX_WALLET_LOC in .env")
    elif os.path.isdir(wallet_dir):
        required = ["tnsnames.ora", "sqlnet.ora", "cwallet.sso"]
        missing = [f for f in required if not os.path.exists(os.path.join(wallet_dir, f))]
        if missing:
            check("wallet directory", False,
                  f"Dir exists but missing: {', '.join(missing)}",
                  "Re-extract the wallet ZIP from OCI Console")
        else:
            check("wallet directory", True,
                  f"Found at {wallet_dir} with all required files")
    else:
        check("wallet directory", False,
              f"Directory not found: {wallet_dir}",
              "Fix the DB_APEX_WALLET_LOC path")

    if db_apex.is_connected():
        check("database connection", True, "Connected")
    else:
        try:
            db_apex.connect()
            check("database connection", True, "Connected")
        except Exception as e:
            check("database connection", False, str(e),
                  "Check credentials and wallet; network must reach Oracle host")

    if db_apex.is_connected():
        try:
            db_apex.execute_query("SELECT COUNT(*) AS cnt FROM apex_applications WHERE rownum = 1")
            check("APEX dictionary access", True, "Can query APEX_APPLICATIONS")
        except Exception as e:
            check("APEX dictionary access", False, str(e),
                  "User may not have APEX workspace access")

        try:
            db_apex.execute_query("SELECT 1 FROM wwv_flow_page_plugs WHERE rownum = 1")
            check("APEX internal table access", True, "Can SELECT WWV_FLOW_PAGE_PLUGS")
        except Exception:
            check("APEX internal table access", False,
                  "No SELECT on WWV_FLOW_PAGE_PLUGS",
                  "GRANT SELECT, UPDATE ON WWV_FLOW_PAGE_PLUGS TO your_schema")

    passed = sum(1 for r in results if r["status"] == "PASS")
    failed = sum(1 for r in results if r["status"] == "FAIL")
    return {
        "ok": True,
        "summary": f"{passed} passed, {failed} failed",
        "all_good": failed == 0,
        "checks": results,
    }


def check_permissions() -> dict:
    """Return a permission matrix for APEX views, packages, and internal tables."""
    if not db_apex.is_connected():
        try:
            db_apex.connect()
        except Exception as e:
            return {"ok": False, "error": str(e)}

    permissions: list[dict] = []

    def select_ok(view: str) -> bool:
        try:
            db_apex.execute_query(f"SELECT 1 FROM {view} WHERE rownum = 1")
            return True
        except Exception:
            return False

    def dml_ok(table: str, op: str) -> bool:
        try:
            rows = db_apex.execute_query(
                "SELECT 1 FROM user_tab_privs WHERE table_name = :t AND privilege = :p",
                {"t": table, "p": op},
            )
            return len(rows) > 0
        except Exception:
            return False

    for view in [
        "APEX_APPLICATIONS", "APEX_APPLICATION_PAGES",
        "APEX_APPLICATION_PAGE_REGIONS", "APEX_APPLICATION_PAGE_ITEMS",
        "APEX_APPLICATION_PAGE_PROC", "APEX_APPLICATION_AUTHORIZATION",
        "APEX_APPLICATION_LOV",
    ]:
        permissions.append({
            "object": view, "privilege": "SELECT",
            "granted": select_ok(view),
            "needed_for": "Inspect/discovery tools",
        })

    for pkg in [
        "APEX_UTIL", "WWV_FLOW_IMP", "WWV_FLOW_IMP_SHARED",
        "WWV_IMP_WORKSPACE", "WWV_FLOW_IMP_PAGE",
    ]:
        try:
            rows = db_apex.execute_query(
                "SELECT 1 FROM all_tab_privs WHERE table_name = :t AND privilege = 'EXECUTE' AND rownum = 1",
                {"t": pkg},
            )
            pkg_ok = len(rows) > 0
        except Exception:
            pkg_ok = False
        permissions.append({
            "object": pkg, "privilege": "EXECUTE",
            "granted": pkg_ok, "needed_for": "App creation tools",
        })

    for table in ["WWV_FLOW_PAGE_PLUGS", "WWV_FLOW_STEP_ITEMS", "WWV_FLOW_STEPS"]:
        permissions.append({
            "object": table, "privilege": "SELECT/UPDATE/DELETE",
            "granted": select_ok(table),
            "update_granted": dml_ok(table, "UPDATE"),
            "delete_granted": dml_ok(table, "DELETE"),
            "needed_for": "Direct-DML editing tools",
        })

    granted = sum(1 for p in permissions if p.get("granted"))
    try:
        user_row = db_apex.execute_query("SELECT USER AS u FROM DUAL")
        user = user_row[0].get("u") if user_row else None
    except Exception:
        user = None

    return {
        "ok": True,
        "user": user,
        "permissions": permissions,
        "summary": f"{granted}/{len(permissions)} permissions confirmed",
    }


def fix_permissions() -> dict:
    """Attempt GRANT SELECT/UPDATE/DELETE on the 3 WWV_FLOW_* editing tables.

    Grants must typically be run by ADMIN/SYS. When this tool's user cannot run
    them, the response includes a grant_script the DBA can apply manually.
    """
    if not db_apex.is_connected():
        try:
            db_apex.connect()
        except Exception as e:
            return {"ok": False, "error": str(e)}
    try:
        rows = db_apex.execute_query("SELECT USER AS u FROM DUAL")
        user = rows[0]["u"] if rows else None
    except Exception as e:
        return {"ok": False, "error": f"Could not determine current user: {e}"}
    if not user:
        return {"ok": False, "error": "Current user not determined."}

    grant_statements = [
        f"GRANT SELECT, UPDATE, DELETE ON WWV_FLOW_PAGE_PLUGS TO {user}",
        f"GRANT SELECT, UPDATE, DELETE ON WWV_FLOW_STEP_ITEMS TO {user}",
        f"GRANT SELECT, DELETE ON WWV_FLOW_STEPS TO {user}",
    ]
    grants: list[dict] = []
    for stmt in grant_statements:
        entry = {"statement": stmt}
        try:
            db_apex.plsql(stmt)
            entry["status"] = "ok"
        except Exception as e:
            entry["status"] = "error"
            entry["error"] = str(e)
        grants.append(entry)

    ok = sum(1 for g in grants if g["status"] == "ok")
    failed = sum(1 for g in grants if g["status"] == "error")
    return {
        "ok": failed == 0,
        "current_user": user,
        "grants": grants,
        "grant_script": "\n".join(grant_statements) + "\n",
        "summary": f"{ok} grant(s) applied, {failed} failed."
                   + (" Ask your DBA to run the failed statements." if failed else ""),
    }


def refresh_templates() -> dict:
    """Re-discover APEX UT42 template IDs from the connected workspace."""
    if not db_apex.is_connected():
        try:
            db_apex.connect()
        except Exception as e:
            return {"ok": False, "error": str(e)}
    try:
        from . import templates as _t
        old_std = _t.PAGE_TMPL_STANDARD
        discovered = _t.discover_template_ids(db_apex)
        changed = old_std != _t.PAGE_TMPL_STANDARD
        return {
            "ok": True,
            "discovered": discovered,
            "changed": changed,
            "message": "Template IDs refreshed" + (" (values changed)" if changed else " (no changes)"),
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


def create_user(
    username: str,
    password: str,
    email: str = "",
    first_name: str = "",
    last_name: str = "",
    workspace_id: Optional[int] = None,
) -> dict:
    """Create an APEX workspace user (APEX Accounts authentication)."""
    if not username or not username.strip():
        return {"ok": False, "error": "username is required."}
    if not password or len(password) < 6:
        return {"ok": False, "error": "password must be at least 6 characters."}

    ws_id = workspace_id
    if ws_id is None:
        ws_val = os.getenv("APEX_WORKSPACE_ID")
        if ws_val and ws_val.isdigit():
            ws_id = int(ws_val)
    # Last updated: 2026-04-28 — apex_util.set_workspace doesn't accept a
    # subquery as p_workspace in this APEX version (PLS-00103). Resolve the
    # workspace name in Python and pass as a literal.
    try:
        if ws_id:
            ws_rows = db_apex.execute_query(
                "SELECT workspace FROM apex_workspaces "
                "WHERE workspace_id = :ws AND rownum = 1",
                {"ws": ws_id},
            )
            if ws_rows:
                ws_name = ws_rows[0]["workspace"]
                db_apex.plsql(_blk(f"""
  apex_util.set_workspace(
    p_workspace => '{_esc(ws_name)}'
  );"""))

        db_apex.plsql(_blk(f"""
apex_util.create_user(
  p_user_name                => '{_esc(username.strip())}'
 ,p_web_password             => '{_esc(password)}'
 ,p_email_address            => '{_esc(email)}'
 ,p_first_name               => '{_esc(first_name)}'
 ,p_last_name                => '{_esc(last_name)}'
 ,p_developer_privs          => 'NONE'
 ,p_default_schema           => NULL
 ,p_change_password_on_first_use => 'N'
 ,p_account_locked           => 'N'
 ,p_account_expiry           => NULL
);"""))
        return {
            "ok": True,
            "username": username,
            "email": email,
            "first_name": first_name,
            "last_name": last_name,
            "workspace_id": ws_id,
        }
    except Exception as e:
        err = str(e)
        if "ORA-20987" in err or "already exists" in err.lower():
            return {"ok": False, "error": f"User '{username}' already exists.", "detail": err}
        return {"ok": False, "error": err}
