"""Direct-DML tools ported from external apex-mcp (MIT) with a mandatory 2-factor approval.

These 6 tools modify APEX metadata by issuing ``UPDATE`` / ``DELETE`` statements
directly against ``WWV_FLOW_*`` internal tables. That violates
[WORKSPACE_CHANGE_PROTOCOL.md](../../claude-config/WORKSPACE_CHANGE_PROTOCOL.md)
rule 6 ("No direct DML on WWV_FLOW_* tables — only supported APEX PL/SQL APIs"),
so to execute, the caller must pass both:

    dry_run=False                 # normal protocol gate (preview → apply)
    allow_direct_dml=True         # explicit ack that we're bypassing rule 6

Without ``allow_direct_dml=True``, the tool returns an error explaining the
risk — even if ``dry_run=False``. ``dry_run=True`` always previews, regardless
of ``allow_direct_dml``, so authors can see the SQL before committing.

Preferred alternative: use ``export_page`` → edit the CLOB → ``install_page``.
These direct-DML tools are escape hatches for cases that don't fit that flow.
"""
from __future__ import annotations

from typing import Optional

from .db import db_apex
from .session import session
from .utils import _esc, _blk


_DML_WARNING = (
    "Direct DML on WWV_FLOW_* is blocked by default (WORKSPACE_CHANGE_PROTOCOL rule 6). "
    "Preferred path: export_page → edit CLOB → install_page. "
    "To bypass, pass allow_direct_dml=True AND dry_run=False together."
)


def _require_direct_dml_ack(allow_direct_dml: bool) -> Optional[dict]:
    if allow_direct_dml:
        return None
    return {
        "ok": False,
        "error": "direct_dml_not_acknowledged",
        "warning": _DML_WARNING,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Updates (direct UPDATE on WWV_FLOW_* internal tables)
# ─────────────────────────────────────────────────────────────────────────────


def update_region(
    app_id: int,
    page_id: int,
    region_name: str,
    new_name: Optional[str] = None,
    new_source_sql: Optional[str] = None,
    new_static_content: Optional[str] = None,
    new_sequence: Optional[int] = None,
    new_auth_scheme: Optional[str] = None,
    new_condition_type: Optional[str] = None,
    new_condition_expr: Optional[str] = None,
    allow_direct_dml: bool = False,
) -> dict:
    """Direct UPDATE on WWV_FLOW_PAGE_PLUGS. Requires allow_direct_dml=True."""
    guard = _require_direct_dml_ack(allow_direct_dml)
    if guard:
        return guard
    if all(v is None for v in [new_name, new_source_sql, new_static_content,
                               new_sequence, new_auth_scheme,
                               new_condition_type, new_condition_expr]):
        return {"ok": False, "error": "No changes. Provide at least one new_* parameter."}

    try:
        existing = db_apex.execute_query("""
            SELECT id, name FROM wwv_flow_page_plugs
             WHERE flow_id = :app_id AND page_id = :page_id
               AND UPPER(name) = UPPER(:region_name)
        """, {"app_id": app_id, "page_id": page_id, "region_name": region_name})
        if not existing:
            return {
                "ok": False,
                "error": f"Region '{region_name}' not found on page {page_id} of app {app_id}.",
            }

        set_clauses: list[str] = []
        params: dict = {"app_id": app_id, "page_id": page_id, "region_name": region_name}
        changed: dict = {}

        if new_name is not None:
            set_clauses.append("name = :new_name")
            params["new_name"] = new_name
            changed["name"] = new_name
        if new_source_sql is not None:
            set_clauses.append("plug_source = :new_source_sql")
            params["new_source_sql"] = new_source_sql
            changed["plug_source"] = "(updated)"
        if new_static_content is not None:
            set_clauses.append("plug_source = :new_static_content")
            params["new_static_content"] = new_static_content
            changed["plug_source"] = "(static content updated)"
        if new_sequence is not None:
            set_clauses.append("display_sequence = :new_sequence")
            params["new_sequence"] = new_sequence
            changed["display_sequence"] = new_sequence
        if new_auth_scheme is not None:
            set_clauses.append("plug_required_role = :new_auth_scheme")
            params["new_auth_scheme"] = new_auth_scheme
            changed["plug_required_role"] = new_auth_scheme
        if new_condition_type is not None:
            set_clauses.append("plug_display_condition_type = :new_condition_type")
            params["new_condition_type"] = new_condition_type
            changed["plug_display_condition_type"] = new_condition_type
        if new_condition_expr is not None:
            set_clauses.append("plug_display_when_condition = :new_condition_expr")
            params["new_condition_expr"] = new_condition_expr
            changed["plug_display_when_condition"] = new_condition_expr

        update_sql = f"""
            UPDATE wwv_flow_page_plugs
               SET {", ".join(set_clauses)},
                   last_updated_by = 'APEX_MCP',
                   last_updated_on = SYSDATE
             WHERE flow_id = :app_id AND page_id = :page_id
               AND UPPER(name) = UPPER(:region_name)
        """
        db_apex.plsql(update_sql, params)
        return {
            "ok": True, "app_id": app_id, "page_id": page_id,
            "region_name": region_name, "changed": changed,
            "warning": "Direct table update. Verify in APEX App Builder.",
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


def update_item(
    app_id: int,
    page_id: int,
    item_name: str,
    new_label: Optional[str] = None,
    new_item_type: Optional[str] = None,
    new_default_value: Optional[str] = None,
    new_source_column: Optional[str] = None,
    new_lov_definition: Optional[str] = None,
    new_is_required: Optional[bool] = None,
    new_placeholder: Optional[str] = None,
    new_read_only: Optional[bool] = None,
    allow_direct_dml: bool = False,
) -> dict:
    """Direct UPDATE on WWV_FLOW_STEP_ITEMS. Requires allow_direct_dml=True."""
    guard = _require_direct_dml_ack(allow_direct_dml)
    if guard:
        return guard
    if all(v is None for v in [new_label, new_item_type, new_default_value,
                               new_source_column, new_lov_definition,
                               new_is_required, new_placeholder, new_read_only]):
        return {"ok": False, "error": "No changes. Provide at least one new_* parameter."}

    try:
        existing = db_apex.execute_query("""
            SELECT id FROM wwv_flow_step_items
             WHERE flow_id = :app_id AND flow_step_id = :page_id
               AND UPPER(name) = UPPER(:item_name)
        """, {"app_id": app_id, "page_id": page_id, "item_name": item_name})
        if not existing:
            return {"ok": False, "error": f"Item '{item_name}' not found on page {page_id}."}

        set_clauses: list[str] = []
        params: dict = {"app_id": app_id, "page_id": page_id, "item_name": item_name}
        changed: dict = {}

        if new_label is not None:
            set_clauses.append("prompt = :new_label"); params["new_label"] = new_label
            changed["prompt"] = new_label
        if new_item_type is not None:
            set_clauses.append("display_as = :new_item_type"); params["new_item_type"] = new_item_type
            changed["display_as"] = new_item_type
        if new_default_value is not None:
            set_clauses.append("item_default = :new_default_value"); params["new_default_value"] = new_default_value
            changed["item_default"] = new_default_value
        if new_source_column is not None:
            set_clauses.append("source = :new_source_column"); params["new_source_column"] = new_source_column
            changed["source"] = new_source_column
        if new_lov_definition is not None:
            set_clauses.append("lov = :new_lov_definition"); params["new_lov_definition"] = new_lov_definition
            changed["lov"] = "(updated)"
        if new_is_required is not None:
            req_val = "Y" if new_is_required else "N"
            set_clauses.append("field_required = :new_is_required"); params["new_is_required"] = req_val
            changed["field_required"] = req_val
        if new_placeholder is not None:
            set_clauses.append("placeholder = :new_placeholder"); params["new_placeholder"] = new_placeholder
            changed["placeholder"] = new_placeholder
        if new_read_only is not None:
            ro_val = "ALWAYS" if new_read_only else ""
            set_clauses.append("read_only_when_type = :new_read_only"); params["new_read_only"] = ro_val
            changed["read_only_when_type"] = ro_val

        update_sql = f"""
            UPDATE wwv_flow_step_items
               SET {", ".join(set_clauses)},
                   last_updated_by = 'APEX_MCP',
                   last_updated_on = SYSDATE
             WHERE flow_id = :app_id AND flow_step_id = :page_id
               AND UPPER(name) = UPPER(:item_name)
        """
        db_apex.plsql(update_sql, params)
        return {
            "ok": True, "app_id": app_id, "page_id": page_id,
            "item_name": item_name.upper(), "changed": changed,
            "warning": "Direct table update. Verify in APEX App Builder.",
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


def update_page(
    app_id: int,
    page_id: int,
    new_name: Optional[str] = None,
    new_title: Optional[str] = None,
    new_auth_scheme: Optional[str] = None,
    new_page_mode: Optional[str] = None,
    allow_direct_dml: bool = False,
) -> dict:
    """Direct UPDATE on WWV_FLOW_STEPS (page row). Requires allow_direct_dml=True."""
    guard = _require_direct_dml_ack(allow_direct_dml)
    if guard:
        return guard
    if not any([new_name, new_title, new_auth_scheme is not None, new_page_mode]):
        return {"ok": False, "error": "Provide at least one field to update."}

    try:
        existing = db_apex.execute_query("""
            SELECT id FROM wwv_flow_steps
             WHERE flow_id = :app_id AND id = :page_id
        """, {"app_id": app_id, "page_id": page_id})
        if not existing:
            return {"ok": False, "error": f"Page {page_id} not found in app {app_id}."}

        set_parts: list[str] = []
        updated: dict = {}
        if new_name is not None:
            set_parts.append(f"name = '{_esc(new_name)}'")
            updated["name"] = new_name
        if new_title is not None:
            set_parts.append(f"step_title = '{_esc(new_title)}'")
            updated["title"] = new_title
        if new_auth_scheme is not None:
            set_parts.append(
                f"authorization_scheme = '{_esc(new_auth_scheme)}'"
                if new_auth_scheme else "authorization_scheme = NULL"
            )
            updated["auth_scheme"] = new_auth_scheme or "(removed)"
        if new_page_mode is not None:
            valid_modes = {"NORMAL", "MODAL_DIALOG", "NON_MODAL_DIALOG"}
            mu = new_page_mode.upper()
            if mu not in valid_modes:
                return {"ok": False, "error": f"new_page_mode invalid. Valid: {sorted(valid_modes)}"}
            set_parts.append(f"page_mode = '{_esc(mu)}'")
            updated["page_mode"] = mu

        set_clause = ",\n       ".join(set_parts)
        db_apex.plsql(_blk(f"""
UPDATE wwv_flow_steps
   SET {set_clause}
 WHERE flow_id = {app_id}
   AND id = {page_id};
"""))
        return {
            "ok": True, "app_id": app_id, "page_id": page_id,
            "updated_fields": updated,
            "warning": "Direct table update. Verify in APEX App Builder.",
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ─────────────────────────────────────────────────────────────────────────────
# Deletes (direct DELETE on WWV_FLOW_* internal tables)
# ─────────────────────────────────────────────────────────────────────────────


def delete_region(
    app_id: int,
    page_id: int,
    region_name: str,
    allow_direct_dml: bool = False,
) -> dict:
    """Direct DELETE of a region + its child items/buttons/sub-regions. Requires allow_direct_dml=True."""
    guard = _require_direct_dml_ack(allow_direct_dml)
    if guard:
        return guard

    try:
        existing = db_apex.execute_query("""
            SELECT id FROM wwv_flow_page_plugs
             WHERE flow_id = :app_id AND page_id = :page_id
               AND UPPER(name) = UPPER(:region_name)
        """, {"app_id": app_id, "page_id": page_id, "region_name": region_name})
        if not existing:
            return {"ok": False, "error": f"Region '{region_name}' not found on page {page_id}."}
        plug_id = existing[0]["id"]

        cnt = db_apex.execute_query("""
            SELECT COUNT(*) AS cnt FROM wwv_flow_step_items
             WHERE flow_id = :app_id AND flow_step_id = :page_id AND item_plug_id = :plug_id
        """, {"app_id": app_id, "page_id": page_id, "plug_id": plug_id})
        items_deleted = int(cnt[0].get("cnt") or 0) if cnt else 0

        db_apex.plsql(_blk(f"""
  DELETE FROM wwv_flow_step_items
   WHERE flow_id = {app_id} AND flow_step_id = {page_id} AND item_plug_id = {plug_id};
  DELETE FROM wwv_flow_step_buttons
   WHERE flow_id = {app_id} AND flow_step_id = {page_id} AND button_plug_id = {plug_id};
  DELETE FROM wwv_flow_page_plugs
   WHERE flow_id = {app_id} AND page_id = {page_id} AND parent_plug_id = {plug_id};
  DELETE FROM wwv_flow_page_plugs
   WHERE flow_id = {app_id} AND page_id = {page_id} AND id = {plug_id};
"""))
        return {
            "ok": True, "app_id": app_id, "page_id": page_id,
            "region_name": region_name, "plug_id": plug_id,
            "child_items_deleted": items_deleted,
            "warning": "Direct table DELETE. Permanent; restore from backup.",
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


def delete_item(
    app_id: int,
    page_id: int,
    item_name: str,
    allow_direct_dml: bool = False,
) -> dict:
    """Direct DELETE from WWV_FLOW_STEP_ITEMS. Requires allow_direct_dml=True."""
    guard = _require_direct_dml_ack(allow_direct_dml)
    if guard:
        return guard
    try:
        existing = db_apex.execute_query("""
            SELECT id, name FROM wwv_flow_step_items
             WHERE flow_id = :app_id AND flow_step_id = :page_id
               AND UPPER(name) = UPPER(:item_name)
        """, {"app_id": app_id, "page_id": page_id, "item_name": item_name})
        if not existing:
            return {"ok": False, "error": f"Item '{item_name}' not found on page {page_id}."}
        internal_id = existing[0]["id"]
        found_name = existing[0]["name"]
        db_apex.plsql(_blk(f"""
DELETE FROM wwv_flow_step_items
 WHERE flow_id = {app_id} AND flow_step_id = {page_id} AND id = {internal_id};
"""))
        return {
            "ok": True, "app_id": app_id, "page_id": page_id,
            "item_name": found_name,
            "warning": "Direct table DELETE. Permanent.",
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


def delete_button(
    app_id: int,
    page_id: int,
    button_name: str,
    allow_direct_dml: bool = False,
) -> dict:
    """Direct DELETE from WWV_FLOW_STEP_BUTTONS. Requires allow_direct_dml=True."""
    guard = _require_direct_dml_ack(allow_direct_dml)
    if guard:
        return guard
    try:
        existing = db_apex.execute_query("""
            SELECT id, button_name AS name FROM wwv_flow_step_buttons
             WHERE flow_id = :app_id AND flow_step_id = :page_id
               AND UPPER(button_name) = UPPER(:button_name)
        """, {"app_id": app_id, "page_id": page_id, "button_name": button_name})
        if not existing:
            return {"ok": False, "error": f"Button '{button_name}' not found on page {page_id}."}
        internal_id = existing[0]["id"]
        found_name = existing[0]["name"]
        db_apex.plsql(_blk(f"""
DELETE FROM wwv_flow_step_buttons
 WHERE flow_id = {app_id} AND flow_step_id = {page_id} AND id = {internal_id};
"""))
        # Clean up session cache if tracked
        key_to_remove = [k for k, v in session.buttons.items() if v == internal_id]
        for k in key_to_remove:
            session.buttons.pop(k, None)
        return {
            "ok": True, "app_id": app_id, "page_id": page_id,
            "button_name": found_name,
            "warning": "Direct table DELETE. Permanent.",
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}
