"""High-level generator tools ported from external apex-mcp (MIT).

Each function composes many `wwv_flow_imp_*` calls and shared-component
creations into one user-level operation: ``generate_crud`` builds a
list + form page pair for a DB table; ``generate_dashboard`` builds a KPI
card row + IR; ``generate_login`` builds a login page; ``generate_report_page``
builds an IR with filter items; ``generate_analytics_page`` composes metric
cards and JET charts.

Every function goes through ``protocol_write`` when exposed as an MCP tool.
"""
from __future__ import annotations

import logging
from typing import Any, Optional

from .db import db_apex
from .ids import ids
from .session import session, PageInfo, RegionInfo, ItemInfo, LovInfo
from .templates import (
    REGION_TMPL_STANDARD, REGION_TMPL_IR, REGION_TMPL_BLANK, REGION_TMPL_LOGIN,
    PAGE_TMPL_LOGIN, PROC_PLSQL,
    ITEM_TEXT, ITEM_NUMBER, ITEM_DATE, ITEM_SELECT, ITEM_HIDDEN,
    ITEM_TEXTAREA, ITEM_YES_NO, ITEM_PASSWORD, ITEM_DISPLAY,
    BTN_TMPL_TEXT, LABEL_OPTIONAL, LABEL_REQUIRED,
)
from .utils import _esc, _blk, _sql_to_varchar2
from .validators import validate_table_name
from .tools_write import _auth_required_role_expr

_log = logging.getLogger("apex_mcp.generators")

_AUDIT_COLUMNS: set[str] = {
    "CREATED_ON", "UPDATED_ON", "CREATED_BY", "UPDATED_BY",
    "CREATED_AT", "UPDATED_AT", "CREATED_DATE", "MODIFIED_DATE",
    "CREATION_DATE", "LAST_UPDATE_DATE", "LAST_UPDATED_BY",
}


def _humanize(name: str) -> str:
    return name.replace("_", " ").title()


def _col_to_item_type(col_info: dict) -> dict:
    col_name = col_info.get("column_name", "") or col_info.get("COLUMN_NAME", "")
    data_type = (col_info.get("data_type") or col_info.get("DATA_TYPE") or "").upper()
    data_length = col_info.get("data_length") or col_info.get("DATA_LENGTH") or 0
    upper = col_name.upper()

    if data_type == "BLOB":
        return {"type": ITEM_TEXT, "skip": True, "note": f"Column {col_name} (BLOB) omitted."}
    if data_type == "DATE" or data_type.startswith("TIMESTAMP"):
        return {"type": ITEM_DATE, "skip": False}
    if data_type in ("NUMBER", "FLOAT", "INTEGER", "INT", "SMALLINT",
                     "NUMERIC", "DECIMAL", "BINARY_FLOAT", "BINARY_DOUBLE"):
        return {"type": ITEM_NUMBER, "skip": False}
    if data_type in ("CLOB", "LONG", "NCLOB"):
        return {"type": ITEM_TEXTAREA, "skip": False, "height": 4}
    if upper.startswith("FL_") and data_type in ("CHAR", "VARCHAR2") and data_length <= 1:
        return {"type": ITEM_YES_NO, "skip": False, "lov_name": "YES_NO"}
    return {"type": ITEM_TEXT, "skip": False}


# ─────────────────────────────────────────────────────────────────────────────
# generate_crud
# ─────────────────────────────────────────────────────────────────────────────

def generate_crud(
    table_name: str,
    list_page_id: int,
    form_page_id: int,
    list_page_name: str = "",
    form_page_name: str = "",
    auth_scheme: str = "",
    audit_columns: Optional[list[str]] = None,
    editable: bool = True,
    items_per_page: int = 15,
    button_labels: Optional[dict[str, str]] = None,
) -> dict:
    """Generate a list + form CRUD pair for a DB table.

    Introspects columns / PKs / FKs. Creates an Interactive Report list page with
    a New button and an edit link, and a form page with all non-audit columns as
    appropriate item types (hidden PK, select LOV for FKs, date picker, textarea,
    yes/no switch, etc.), Save/Cancel/Delete buttons, DML process, and redirect
    back to the list on success.
    """
    validate_table_name(table_name)
    if not session.import_begun:
        return {"ok": False, "error": "No import session. Call create_app first."}

    upper_table = table_name.upper()
    list_page_name = list_page_name or _humanize(upper_table)
    form_page_name = form_page_name or f"Edit {list_page_name}"
    effective_audit_cols = (
        {c.upper() for c in audit_columns} if audit_columns is not None else _AUDIT_COLUMNS
    )
    _btn = button_labels or {}
    _lbl_new = _btn.get("new", "New")
    _lbl_save = _btn.get("save", "Save")
    _lbl_cancel = _btn.get("cancel", "Cancel")
    _lbl_delete = _btn.get("delete", "Delete")
    _lbl_confirm_delete = _btn.get("confirm_delete", "Would you like to delete this record?")

    log: list[str] = []
    items_created: list[str] = []
    lovs_created: list[str] = []

    try:
        cols = db_apex.execute_query("""
            SELECT column_name, data_type, NVL(data_length, 0) AS data_length, nullable, column_id
              FROM user_tab_columns WHERE table_name = :t ORDER BY column_id
        """, {"t": upper_table})
        if not cols:
            return {"ok": False, "error": f"Table '{upper_table}' not found."}
        col_names = [c["column_name"] for c in cols]

        pk_rows = db_apex.execute_query("""
            SELECT cc.column_name FROM user_constraints c
              JOIN user_cons_columns cc ON cc.constraint_name = c.constraint_name
             WHERE c.table_name = :t AND c.constraint_type = 'P' ORDER BY cc.position
        """, {"t": upper_table})
        pk_columns = {r["column_name"] for r in pk_rows}
        pk_list = [r["column_name"] for r in pk_rows]
        primary_key = pk_list[0] if pk_list else (col_names[0] if col_names else "ID")
        pk_type = "composite" if len(pk_list) > 1 else "simple"

        fk_rows = db_apex.execute_query("""
            SELECT cc.column_name, rc.table_name AS ref_table, rcc.column_name AS ref_column
              FROM user_constraints c
              JOIN user_cons_columns cc ON cc.constraint_name = c.constraint_name
              JOIN user_constraints rc ON rc.constraint_name = c.r_constraint_name
              JOIN user_cons_columns rcc ON rcc.constraint_name = rc.constraint_name
             WHERE c.table_name = :t AND c.constraint_type = 'R' ORDER BY cc.position
        """, {"t": upper_table})
        fk_map = {r["column_name"]: r for r in fk_rows}
        fk_columns = set(fk_map.keys())

        lov_ids: dict[str, int] = {}
        for fk_col, fk_info in fk_map.items():
            ref_table = fk_info["ref_table"]
            ref_col = fk_info["ref_column"]
            disp_candidates = db_apex.execute_query("""
                SELECT column_name FROM user_tab_columns
                 WHERE table_name = :t
                   AND (column_name LIKE 'DS_%' OR column_name LIKE '%NAME%'
                        OR column_name LIKE '%DESCR%')
                   AND column_name != :refcol ORDER BY column_id
            """, {"t": ref_table, "refcol": ref_col})
            display_col = disp_candidates[0]["column_name"] if disp_candidates else ref_col
            lov_name = f"LOV_{fk_col}"
            lov_sql = f"SELECT {display_col} AS d, {ref_col} AS r FROM {ref_table} ORDER BY 1"
            if lov_name in session.lovs:
                lov_ids[fk_col] = session.lovs[lov_name].lov_id
                continue
            lov_id = ids.next(f"lov_{fk_col.lower()}")
            db_apex.plsql(_blk(f"""
wwv_flow_imp_shared.create_list_of_values(
 p_id=>wwv_flow_imp.id({lov_id})
,p_lov_name=>'{_esc(lov_name)}'
,p_lov_query=>'{_esc(lov_sql)}'
,p_source_type=>'SQL'
,p_version_scn=>1
);"""))
            lov_ids[fk_col] = lov_id
            lovs_created.append(lov_name)
            session.lovs[lov_name] = LovInfo(lov_id=lov_id, lov_name=lov_name)
            session.track_component("lov", lov_id)
        log.append(f"LOVs created: {len(lov_ids)}")

        def _auth_lines(scheme: str) -> str:
            role_expr = _auth_required_role_expr(scheme)
            if role_expr:
                return (
                    f",p_page_is_public_y_n=>'N'\n,p_protection_level=>'C'\n"
                    f",p_required_role=>{role_expr}"
                )
            return ",p_page_is_public_y_n=>'Y'\n,p_protection_level=>'C'"

        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page(
 p_id=>{list_page_id}
,p_name=>'{_esc(list_page_name)}'
,p_alias=>'{_esc(list_page_name.upper().replace(" ", "-"))}'
,p_step_title=>'{_esc(list_page_name)}'
,p_autocomplete_on_off=>'OFF'
,p_page_template_options=>'#DEFAULT#'
{_auth_lines(auth_scheme)}
);"""))
        session.pages[list_page_id] = PageInfo(page_id=list_page_id, page_name=list_page_name, page_type="report")
        session.track_component("page", list_page_id)

        if pk_type == "composite":
            pk_item_names = ",".join(f"P{form_page_id}_{pk}" for pk in pk_list)
            pk_item_vals = ",".join(f"#{pk}#" for pk in pk_list)
            edit_link = f"f?p=&APP_ID.:{form_page_id}:&SESSION.::&DEBUG.::{pk_item_names}:{pk_item_vals}"
        else:
            edit_link = (
                f"f?p=&APP_ID.:{form_page_id}:&SESSION.::&DEBUG.::"
                f"P{form_page_id}_{primary_key}:#ROWID#"
            )

        ir_region_id = ids.next(f"ir_region_{list_page_id}")
        col_csv = ", ".join(col_names)
        ir_sql = f"SELECT {col_csv} FROM {upper_table}"
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_plug(
 p_id=>wwv_flow_imp.id({ir_region_id})
,p_plug_name=>'{_esc(list_page_name)}'
,p_region_template_options=>'#DEFAULT#'
,p_plug_template=>{REGION_TMPL_IR}
,p_plug_display_sequence=>10
,p_plug_display_point=>'BODY'
,p_query_type=>'SQL'
,p_plug_source=>'{_esc(ir_sql)}'
,p_plug_source_type=>'NATIVE_IR'
);"""))
        session.regions[ir_region_id] = RegionInfo(
            region_id=ir_region_id, page_id=list_page_id,
            region_name=list_page_name, region_type="NATIVE_IR",
        )

        ws_id = ids.next(f"worksheet_{list_page_id}")
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_worksheet(
 p_id=>wwv_flow_imp.id({ws_id})
,p_max_row_count_message=>'The maximum row count for this report is #MAX_ROW_COUNT# rows. Please apply a filter.'
,p_no_data_found_message=>'No data found.'
,p_pagination_type=>'ROWS_X_TO_Y'
,p_pagination_display_pos=>'BOTTOM_RIGHT'
,p_report_list_mode=>'TABS'
,p_show_detail_link=>'C'
,p_detail_link=>'{_esc(edit_link)}'
,p_detail_link_text=>'<span aria-label="Edit"><span class="fa fa-edit" aria-hidden="true" title="Edit"></span></span>'
,p_internal_uid=>{ws_id}
);"""))

        for seq, col in enumerate(cols, start=10):
            wc_id = ids.next(f"wscol_{list_page_id}_{col['column_name']}")
            data_type = (col["data_type"] or "").upper()
            col_ui_type = ("NUMBER" if data_type in ("NUMBER", "INTEGER", "FLOAT")
                           else "DATE" if data_type == "DATE" or data_type.startswith("TIMESTAMP")
                           else "STRING")
            db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_worksheet_column(
 p_id=>wwv_flow_imp.id({wc_id})
,p_db_column_name=>'{_esc(col["column_name"])}'
,p_display_order=>{seq * 10}
,p_column_identifier=>'{chr(64 + min(seq, 26))}'
,p_column_label=>'{_esc(_humanize(col["column_name"]))}'
,p_column_type=>'{col_ui_type}'
,p_tz_dependent=>'N'
);"""))

        wr_id = ids.next(f"wsrpt_{list_page_id}")
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_worksheet_rpt(
 p_id=>wwv_flow_imp.id({wr_id})
,p_flow_id=>wwv_flow.g_flow_id
,p_page_id=>{list_page_id}
,p_application_user=>'APXWS_DEFAULT'
,p_report_seq=>10
,p_report_alias=>'DEFAULT'
,p_status=>'PUBLIC'
,p_is_default=>'Y'
,p_display_rows=>{items_per_page}
,p_report_columns=>'{":".join(col_names)}'
,p_sort_column_1=>'{primary_key}'
,p_sort_direction_1=>'ASC'
);"""))

        new_btn_id = ids.next(f"btn_new_{list_page_id}")
        new_link = f"f?p=&APP_ID.:{form_page_id}:&SESSION.::&DEBUG.:::"
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_button(
 p_id=>wwv_flow_imp.id({new_btn_id})
,p_button_sequence=>10
,p_button_plug_id=>wwv_flow_imp.id({ir_region_id})
,p_button_name=>'CREATE'
,p_button_action=>'REDIRECT_URL'
,p_button_template_options=>'#DEFAULT#'
,p_button_template_id=>{BTN_TMPL_TEXT}
,p_button_is_hot=>'Y'
,p_button_image_alt=>'{_esc(_lbl_new)}'
,p_button_position=>'RIGHT_OF_IR_SEARCH_BAR'
,p_button_redirect_url=>'{_esc(new_link)}'
);"""))

        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page(
 p_id=>{form_page_id}
,p_name=>'{_esc(form_page_name)}'
,p_alias=>'{_esc(form_page_name.upper().replace(" ", "-"))}'
,p_step_title=>'{_esc(form_page_name)}'
,p_autocomplete_on_off=>'OFF'
,p_page_template_options=>'#DEFAULT#'
{_auth_lines(auth_scheme)}
);"""))
        session.pages[form_page_id] = PageInfo(page_id=form_page_id, page_name=form_page_name, page_type="form")
        session.track_component("page", form_page_id)

        form_region_id = ids.next(f"form_region_{form_page_id}")
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_plug(
 p_id=>wwv_flow_imp.id({form_region_id})
,p_plug_name=>'{_esc(form_page_name)}'
,p_region_template_options=>'#DEFAULT#'
,p_plug_template=>{REGION_TMPL_STANDARD}
,p_plug_display_sequence=>10
,p_plug_display_point=>'BODY'
,p_plug_source_type=>'NATIVE_FORM'
);"""))
        session.regions[form_region_id] = RegionInfo(
            region_id=form_region_id, page_id=form_page_id,
            region_name=form_page_name, region_type="NATIVE_FORM",
        )

        item_seq = 10
        skipped_blobs: list[str] = []
        for col in cols:
            col_name = col["column_name"]
            if col_name.upper() in effective_audit_cols:
                continue
            if col_name.upper() in pk_columns:
                item_type = ITEM_HIDDEN
                col_descriptor = {"type": ITEM_HIDDEN, "skip": False}
            elif col_name.upper() in fk_columns:
                item_type = ITEM_SELECT
                col_descriptor = {"type": ITEM_SELECT, "skip": False}
            else:
                col_descriptor = _col_to_item_type(col)
                item_type = col_descriptor["type"]
            if col_descriptor.get("skip"):
                skipped_blobs.append(col_name)
                continue
            if not editable and item_type != ITEM_HIDDEN:
                item_type = ITEM_DISPLAY

            item_name = f"P{form_page_id}_{col_name.upper()}"
            label = _humanize(col_name)
            is_required = col["nullable"] == "N" and col_name.upper() not in pk_columns and editable
            label_tmpl = LABEL_REQUIRED if is_required else LABEL_OPTIONAL
            item_id = ids.next(f"item_{form_page_id}_{col_name.lower()}")

            lov_clause = ""
            if item_type == ITEM_SELECT and col_name.upper() in lov_ids:
                lov_clause = (
                    f",p_lov=>wwv_flow_imp.id({lov_ids[col_name.upper()]})"
                    "\n,p_lov_display_null=>'YES'\n,p_lov_null_text=>'-Select-'"
                )
            extra_attrs = ""
            if item_type == ITEM_TEXTAREA:
                extra_attrs = f",p_display_height=>{col_descriptor.get('height', 4)}"
            elif item_type == ITEM_DATE:
                extra_attrs = (
                    ",p_attributes=>wwv_flow_t_plugin_attributes(wwv_flow_t_varchar2("
                    "'display_as','POPUP','max_date','NONE','min_date','NONE',"
                    "'multiple_months','N','show_time','N','use_defaults','Y')).to_clob"
                )

            db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_item(
 p_id=>wwv_flow_imp.id({item_id})
,p_name=>'{_esc(item_name)}'
,p_item_sequence=>{item_seq}
,p_item_plug_id=>wwv_flow_imp.id({form_region_id})
,p_prompt=>'{_esc(label)}'
,p_source=>'{_esc(col_name)}'
,p_source_type=>'DB_COLUMN'
,p_display_as=>'{item_type}'
,p_label_alignment=>'RIGHT'
,p_field_template=>{label_tmpl}
,p_item_template_options=>'#DEFAULT#'
{lov_clause}{extra_attrs}
);"""))
            session.items[item_name] = ItemInfo(
                item_id=item_id, page_id=form_page_id,
                item_name=item_name, item_type=item_type,
            )
            items_created.append(item_name)
            item_seq += 10

        cancel_url = f"f?p=&APP_ID.:{list_page_id}:&SESSION.::&DEBUG.:::"
        cancel_btn_id = ids.next(f"btn_cancel_{form_page_id}")
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_button(
 p_id=>wwv_flow_imp.id({cancel_btn_id})
,p_button_sequence=>10
,p_button_plug_id=>wwv_flow_imp.id({form_region_id})
,p_button_name=>'CANCEL'
,p_button_action=>'REDIRECT_URL'
,p_button_template_options=>'#DEFAULT#'
,p_button_template_id=>{BTN_TMPL_TEXT}
,p_button_is_hot=>'N'
,p_button_image_alt=>'{_esc(_lbl_cancel)}'
,p_button_position=>'CLOSE'
,p_button_redirect_url=>'{_esc(cancel_url)}'
);"""))
        session.buttons[f"{form_page_id}:CANCEL"] = cancel_btn_id

        if editable:
            delete_btn_id = ids.next(f"btn_delete_{form_page_id}")
            pk_item = f"P{form_page_id}_{primary_key}"
            if pk_type == "composite":
                pk_not_null_expr = " AND ".join(f":P{form_page_id}_{pk} IS NOT NULL" for pk in pk_list)
                delete_condition_type = "PLSQL_EXPRESSION"
                delete_condition_value = pk_not_null_expr
            else:
                delete_condition_type = "ITEM_IS_NOT_NULL"
                delete_condition_value = pk_item
            db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_button(
 p_id=>wwv_flow_imp.id({delete_btn_id})
,p_button_sequence=>20
,p_button_plug_id=>wwv_flow_imp.id({form_region_id})
,p_button_name=>'DELETE'
,p_button_action=>'SUBMIT'
,p_button_template_options=>'#DEFAULT#'
,p_button_template_id=>{BTN_TMPL_TEXT}
,p_button_is_hot=>'N'
,p_button_image_alt=>'{_esc(_lbl_delete)}'
,p_button_position=>'DELETE'
,p_button_condition_type=>'{delete_condition_type}'
,p_button_condition=>'{_esc(delete_condition_value)}'
,p_confirm_message=>'{_esc(_lbl_confirm_delete)}'
);"""))
            session.buttons[f"{form_page_id}:DELETE"] = delete_btn_id

            save_btn_id = ids.next(f"btn_save_{form_page_id}")
            db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_button(
 p_id=>wwv_flow_imp.id({save_btn_id})
,p_button_sequence=>30
,p_button_plug_id=>wwv_flow_imp.id({form_region_id})
,p_button_name=>'SAVE'
,p_button_action=>'SUBMIT'
,p_button_template_options=>'#DEFAULT#'
,p_button_template_id=>{BTN_TMPL_TEXT}
,p_button_is_hot=>'Y'
,p_button_image_alt=>'{_esc(_lbl_save)}'
,p_button_position=>'CREATE'
);"""))
            session.buttons[f"{form_page_id}:SAVE"] = save_btn_id

            proc_id = ids.next(f"proc_dml_{form_page_id}")
            db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_process(
 p_id=>wwv_flow_imp.id({proc_id})
,p_process_sequence=>10
,p_process_point=>'AFTER_SUBMIT'
,p_region_id=>wwv_flow_imp.id({form_region_id})
,p_process_type=>'NATIVE_FORM_DML'
,p_process_name=>'Process Form {_esc(upper_table)}'
,p_attribute_01=>'REGION_SOURCE'
,p_attribute_05=>'Y'
,p_attribute_06=>'Y'
,p_attribute_08=>'Y'
,p_error_display_location=>'INLINE_IN_NOTIFICATION'
);"""))
            redirect_proc_id = ids.next(f"proc_redirect_{form_page_id}")
            db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_process(
 p_id=>wwv_flow_imp.id({redirect_proc_id})
,p_process_sequence=>30
,p_process_point=>'AFTER_SUBMIT'
,p_process_type=>'NATIVE_SESSION_STATE'
,p_process_name=>'Return to List'
,p_attribute_01=>'CLEAR_CACHE_FOR_PAGES'
,p_attribute_02=>'{list_page_id}'
,p_error_display_location=>'INLINE_IN_NOTIFICATION'
,p_process_when=>'SAVE,DELETE'
,p_process_when_type=>'REQUEST_IN_CONDITION'
);"""))

        return {
            "ok": True,
            "table": upper_table,
            "list_page_id": list_page_id,
            "form_page_id": form_page_id,
            "pages_created": [list_page_id, form_page_id],
            "items_created": items_created,
            "lovs_created": lovs_created,
            "pk_columns": pk_list,
            "pk_type": pk_type,
            "summary": {
                "columns_found": len(cols),
                "pk_columns": pk_list,
                "fk_columns": list(fk_columns),
                "items_on_form": len(items_created),
                "lovs": len(lovs_created),
                "skipped_blobs": skipped_blobs,
            },
            "log": log,
        }
    except Exception as e:
        return {"ok": False, "error": str(e), "log": log}


# ─────────────────────────────────────────────────────────────────────────────
# generate_dashboard
# ─────────────────────────────────────────────────────────────────────────────

def generate_dashboard(
    page_id: int,
    page_name: str = "Dashboard",
    kpi_queries: Optional[list[dict]] = None,
    ir_sql: str = "",
    ir_title: str = "Recent Records",
) -> dict:
    """Generate a dashboard page: KPI cards row (UT42 t-Cards) + bottom Interactive Report."""
    if not session.import_begun:
        return {"ok": False, "error": "No import session. Call create_app first."}

    if not kpi_queries:
        kpi_queries = [
            {"title": "Total Records", "sql": "SELECT COUNT(*) FROM dual",
             "icon": "fa-database", "color": "u-color-1"},
            {"title": "Active Users", "sql": "SELECT COUNT(*) FROM apex_workspace_apex_users",
             "icon": "fa-users", "color": "u-color-2"},
            {"title": "Today", "sql": "SELECT TO_NUMBER(TO_CHAR(SYSDATE,'DD')) FROM dual",
             "icon": "fa-calendar", "color": "u-color-3"},
            {"title": "System", "sql": "SELECT 1 FROM dual", "icon": "fa-cog", "color": "u-color-4"},
        ]
    default_ir_sql = ir_sql or "SELECT table_name, num_rows FROM user_tables ORDER BY table_name"

    try:
        if page_id not in session.pages:
            db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page(
 p_id=>{page_id}
,p_name=>'{_esc(page_name)}'
,p_alias=>'{_esc(page_name.upper().replace(" ", "-"))}'
,p_step_title=>'{_esc(page_name)}'
,p_autocomplete_on_off=>'OFF'
,p_page_template_options=>'#DEFAULT#'
,p_page_is_public_y_n=>'Y'
,p_protection_level=>'C'
);"""))
            session.pages[page_id] = PageInfo(page_id=page_id, page_name=page_name, page_type="dashboard")
            session.track_component("page", page_id)

        kpi_container_id = ids.next(f"kpi_container_{page_id}")
        kpi_lines = ["DECLARE", "  v_val VARCHAR2(200);", "BEGIN"]
        kpi_lines.append("  sys.htp.p('<ul class=\"t-Cards t-Cards--featured t-Cards--animColorFill"
                         " t-Cards--displayIcons t-Cards--cols apex-cards-region\">');\n")
        for idx, kpi in enumerate(kpi_queries, start=1):
            t = kpi.get("title", f"KPI {idx}")
            s = kpi.get("sql", "SELECT 0 FROM dual")
            ic = kpi.get("icon", "fa-info")
            cl = kpi.get("color", f"u-color-{idx}")
            kpi_lines.append("  BEGIN")
            kpi_lines.append(f"    EXECUTE IMMEDIATE '{_esc(s)}' INTO v_val;")
            kpi_lines.append("  EXCEPTION WHEN OTHERS THEN v_val := 'N/A'; END;")
            kpi_lines.append(
                "  sys.htp.p('<li class=\"t-Cards-item\">');\n"
                "  sys.htp.p('<div class=\"t-Card\">');\n"
                "  sys.htp.p('<div class=\"t-Card-wrap\">');\n"
                f"  sys.htp.p('<div class=\"t-Card-icon {cl}\">'||"
                f"'<span class=\"t-Icon {ic}\"></span></div>');\n"
                "  sys.htp.p('<div class=\"t-Card-titleWrap\">');\n"
                f"  sys.htp.p('<h3 class=\"t-Card-title\">'||APEX_ESCAPE.HTML('{_esc(t)}')||'</h3>');\n"
                "  sys.htp.p('<p class=\"t-Card-value\">'||APEX_ESCAPE.HTML(v_val)||'</p>');\n"
                "  sys.htp.p('</div>');\n"
                "  sys.htp.p('</div>');\n"
                "  sys.htp.p('</div>');\n"
                "  sys.htp.p('</li>');"
            )
        kpi_lines.append("  sys.htp.p('</ul>');")
        kpi_lines.append("END;")
        kpi_plsql = "\n".join(kpi_lines)

        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_plug(
 p_id=>wwv_flow_imp.id({kpi_container_id})
,p_plug_name=>'KPI Cards'
,p_region_template_options=>'#DEFAULT#:t-Region--noPadding:t-Region--hideHeader:t-Region--scrollBody'
,p_plug_template=>{REGION_TMPL_BLANK}
,p_plug_display_sequence=>10
,p_plug_display_point=>'BODY'
,p_plug_source=>'{_esc(kpi_plsql)}'
,p_plug_source_type=>'NATIVE_PLSQL'
);"""))
        session.regions[kpi_container_id] = RegionInfo(
            region_id=kpi_container_id, page_id=page_id,
            region_name="KPI Cards", region_type="NATIVE_PLSQL",
        )

        ir_region_id = ids.next(f"ir_region_{page_id}")
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_plug(
 p_id=>wwv_flow_imp.id({ir_region_id})
,p_plug_name=>'{_esc(ir_title)}'
,p_region_template_options=>'#DEFAULT#'
,p_plug_template=>{REGION_TMPL_IR}
,p_plug_display_sequence=>20
,p_plug_display_point=>'BODY'
,p_query_type=>'SQL'
,p_plug_source=>'{_esc(default_ir_sql)}'
,p_plug_source_type=>'NATIVE_IR'
);"""))
        session.regions[ir_region_id] = RegionInfo(
            region_id=ir_region_id, page_id=page_id,
            region_name=ir_title, region_type="NATIVE_IR",
        )

        ws_id = ids.next(f"ws_{page_id}")
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_worksheet(
 p_id=>wwv_flow_imp.id({ws_id})
,p_max_row_count_message=>'The maximum row count for this report is #MAX_ROW_COUNT# rows.'
,p_no_data_found_message=>'No data found.'
,p_pagination_type=>'ROWS_X_TO_Y'
,p_pagination_display_pos=>'BOTTOM_RIGHT'
,p_report_list_mode=>'TABS'
,p_show_detail_link=>'N'
,p_internal_uid=>{ws_id}
);"""))

        return {
            "ok": True,
            "page_id": page_id,
            "page_name": page_name,
            "kpi_count": len(kpi_queries),
            "components": {
                "kpi_container_region": kpi_container_id,
                "kpi_regions": len(kpi_queries),
                "ir_region": ir_region_id,
            },
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ─────────────────────────────────────────────────────────────────────────────
# generate_login
# ─────────────────────────────────────────────────────────────────────────────

def generate_login(
    page_id: int = 101,
    page_name: str = "Login",
    app_name: str = "",
    username_label: str = "Username",
    password_label: str = "Password",
    login_button_label: str = "Sign In",
    auth_process_plsql: str = "",
) -> dict:
    """Generate a centered login page (username + password + Sign In + auth process).

    Defaults to APEX-native authentication via ``apex_authentication.login``.
    """
    if not session.import_begun:
        return {"ok": False, "error": "No import session. Call create_app first."}

    username_item = f"P{page_id}_USERNAME"
    password_item = f"P{page_id}_PASSWORD"
    if not auth_process_plsql:
        auth_process_plsql = (
            f"apex_authentication.login(\n"
            f"  p_username => :{username_item},\n"
            f"  p_password => :{password_item}\n"
            f");"
        )
    effective_app_name = app_name or session.app_name or "Application"

    try:
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page(
 p_id=>{page_id}
,p_name=>'{_esc(page_name)}'
,p_alias=>'LOGIN'
,p_step_title=>'{_esc(page_name)}'
,p_autocomplete_on_off=>'OFF'
,p_step_template=>{PAGE_TMPL_LOGIN}
,p_page_template_options=>'#DEFAULT#'
,p_page_is_public_y_n=>'Y'
,p_protection_level=>'C'
);"""))
        session.pages[page_id] = PageInfo(page_id=page_id, page_name=page_name, page_type="login")
        session.track_component("page", page_id)

        login_region_id = ids.next(f"login_region_{page_id}")
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_plug(
 p_id=>wwv_flow_imp.id({login_region_id})
,p_plug_name=>'{_esc(effective_app_name)}'
,p_icon_css_classes=>'app-login-icon'
,p_region_template_options=>'#DEFAULT#'
,p_plug_template=>{REGION_TMPL_LOGIN}
,p_plug_display_sequence=>10
,p_plug_display_point=>'BODY'
);"""))
        session.regions[login_region_id] = RegionInfo(
            region_id=login_region_id, page_id=page_id,
            region_name=effective_app_name, region_type="LOGIN",
        )

        username_id = ids.next(f"item_{page_id}_username")
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_item(
 p_id=>wwv_flow_imp.id({username_id})
,p_name=>'{_esc(username_item)}'
,p_item_sequence=>10
,p_item_plug_id=>wwv_flow_imp.id({login_region_id})
,p_prompt=>'{_esc(username_label)}'
,p_placeholder=>'{_esc(username_label)}'
,p_display_as=>'{ITEM_TEXT}'
,p_cSize=>40
,p_cMaxlength=>100
,p_tag_attributes=>'autocomplete="username"'
,p_label_alignment=>'RIGHT'
,p_field_template=>{LABEL_OPTIONAL}
,p_item_template_options=>'#DEFAULT#'
);"""))
        session.items[username_item] = ItemInfo(
            item_id=username_id, page_id=page_id,
            item_name=username_item, item_type=ITEM_TEXT,
        )

        password_id = ids.next(f"item_{page_id}_password")
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_item(
 p_id=>wwv_flow_imp.id({password_id})
,p_name=>'{_esc(password_item)}'
,p_item_sequence=>20
,p_item_plug_id=>wwv_flow_imp.id({login_region_id})
,p_prompt=>'{_esc(password_label)}'
,p_placeholder=>'{_esc(password_label)}'
,p_display_as=>'{ITEM_PASSWORD}'
,p_cSize=>40
,p_cMaxlength=>100
,p_label_alignment=>'RIGHT'
,p_field_template=>{LABEL_OPTIONAL}
,p_item_template_options=>'#DEFAULT#'
,p_tag_attributes=>'autocomplete="current-password"'
);"""))
        session.items[password_item] = ItemInfo(
            item_id=password_id, page_id=page_id,
            item_name=password_item, item_type=ITEM_PASSWORD,
        )

        signin_btn_id = ids.next(f"btn_signin_{page_id}")
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_button(
 p_id=>wwv_flow_imp.id({signin_btn_id})
,p_button_sequence=>30
,p_button_plug_id=>wwv_flow_imp.id({login_region_id})
,p_button_name=>'LOGIN'
,p_button_action=>'SUBMIT'
,p_button_template_options=>'#DEFAULT#:t-Button--large:t-Button--stretch'
,p_button_template_id=>{BTN_TMPL_TEXT}
,p_button_is_hot=>'Y'
,p_button_image_alt=>'{_esc(login_button_label)}'
,p_button_position=>'NEXT'
);"""))
        session.buttons[f"{page_id}:LOGIN"] = signin_btn_id

        auth_proc_id = ids.next(f"proc_auth_{page_id}")
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_process(
 p_id=>wwv_flow_imp.id({auth_proc_id})
,p_process_sequence=>10
,p_process_point=>'AFTER_SUBMIT'
,p_process_type=>'NATIVE_PLSQL'
,p_process_name=>'Login'
,p_process_sql_clob=>'{_esc(auth_process_plsql)}'
,p_error_display_location=>'INLINE_IN_NOTIFICATION'
,p_process_when_button_id=>wwv_flow_imp.id({signin_btn_id})
);"""))

        return {
            "ok": True,
            "page_id": page_id,
            "page_name": page_name,
            "items_created": [username_item, password_item],
            "login_region_id": login_region_id,
            "auth_process_id": auth_proc_id,
            "note": f"Ensure create_app(login_page=...) matches page_id={page_id}.",
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ─────────────────────────────────────────────────────────────────────────────
# generate_report_page
# ─────────────────────────────────────────────────────────────────────────────

def generate_report_page(
    page_id: int,
    page_name: str,
    sql_query: str,
    filter_items: Optional[list[dict[str, Any]]] = None,
    title: str = "",
    auth_scheme: str = "",
    include_export: bool = True,
    sequence: int = 10,
) -> dict:
    """Generate a page with an Interactive Report + optional filter items at the top."""
    if not session.import_begun:
        return {"ok": False, "error": "No import session. Call create_app first."}

    ir_title = title or page_name
    items_created: list[str] = []

    try:
        if page_id not in session.pages:
            role_expr = _auth_required_role_expr(auth_scheme)
            auth_line = (
                f",p_required_role=>{role_expr}\n,p_page_is_public_y_n=>'N'\n"
                ",p_protection_level=>'C'"
                if role_expr else ",p_page_is_public_y_n=>'Y'\n,p_protection_level=>'C'"
            )
            db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page(
 p_id=>{page_id}
,p_name=>'{_esc(page_name)}'
,p_alias=>'{_esc(page_name.upper().replace(" ", "-"))}'
,p_step_title=>'{_esc(page_name)}'
,p_autocomplete_on_off=>'OFF'
,p_page_template_options=>'#DEFAULT#'
{auth_line}
);"""))
            session.pages[page_id] = PageInfo(page_id=page_id, page_name=page_name, page_type="report")
            session.track_component("page", page_id)

        if filter_items:
            filter_region_id = ids.next(f"filter_region_{page_id}")
            db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_plug(
 p_id=>wwv_flow_imp.id({filter_region_id})
,p_plug_name=>'Filters'
,p_region_template_options=>'#DEFAULT#:t-Form--stretchInputs:t-Form--labelsAbove'
,p_plug_template=>{REGION_TMPL_STANDARD}
,p_plug_display_sequence=>5
,p_plug_display_point=>'BODY'
,p_plug_source_type=>'NATIVE_STATIC'
);"""))
            session.regions[filter_region_id] = RegionInfo(
                region_id=filter_region_id, page_id=page_id,
                region_name="Filters", region_type="filter",
            )

            type_map = {"text": ITEM_TEXT, "select": ITEM_SELECT,
                        "date": ITEM_DATE, "number": ITEM_NUMBER}
            for seq_n, fi in enumerate(filter_items, start=10):
                fi_name = fi.get("name", f"FILTER{seq_n}")
                item_name = f"P{page_id}_{fi_name.upper()}"
                fi_label = fi.get("label", fi_name.replace("_", " ").title())
                fi_type = type_map.get(fi.get("type", "text"), ITEM_TEXT)
                fi_lov = fi.get("lov", "")
                item_id = ids.next(f"item_{page_id}_{fi_name.lower()}")
                lov_line = (
                    f",p_lov=>'{_esc(fi_lov)}'\n,p_lov_display_null=>'YES'"
                    "\n,p_lov_null_text=>'- All -'" if fi_lov else ""
                )
                date_attrs_fi = (
                    ",p_attributes=>wwv_flow_t_plugin_attributes(wwv_flow_t_varchar2("
                    "'display_as','POPUP','max_date','NONE','min_date','NONE',"
                    "'multiple_months','N','show_time','N','use_defaults','Y')).to_clob"
                    if fi_type == ITEM_DATE else ""
                )
                db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_item(
 p_id=>wwv_flow_imp.id({item_id})
,p_name=>'{_esc(item_name)}'
,p_item_sequence=>{seq_n * 10}
,p_item_plug_id=>wwv_flow_imp.id({filter_region_id})
,p_prompt=>'{_esc(fi_label)}'
,p_display_as=>'{fi_type}'
,p_label_alignment=>'RIGHT'
,p_field_template=>{LABEL_OPTIONAL}
,p_item_template_options=>'#DEFAULT#'
{lov_line}
{date_attrs_fi}
);"""))
                session.items[item_name] = ItemInfo(
                    item_id=item_id, page_id=page_id,
                    item_name=item_name, item_type=fi_type,
                )
                items_created.append(item_name)

            search_btn_id = ids.next(f"btn_search_{page_id}")
            db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_button(
 p_id=>wwv_flow_imp.id({search_btn_id})
,p_button_sequence=>10
,p_button_plug_id=>wwv_flow_imp.id({filter_region_id})
,p_button_name=>'SEARCH'
,p_button_action=>'SUBMIT'
,p_button_template_options=>'#DEFAULT#'
,p_button_template_id=>{BTN_TMPL_TEXT}
,p_button_is_hot=>'Y'
,p_button_image_alt=>'Search'
,p_button_position=>'BELOW_BOX'
);"""))

        ir_region_id = ids.next(f"ir_region_{page_id}")
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_plug(
 p_id=>wwv_flow_imp.id({ir_region_id})
,p_plug_name=>'{_esc(ir_title)}'
,p_region_template_options=>'#DEFAULT#'
,p_plug_template=>{REGION_TMPL_IR}
,p_plug_display_sequence=>{sequence}
,p_plug_display_point=>'BODY'
,p_query_type=>'SQL'
,p_plug_source=>'{_esc(sql_query)}'
,p_plug_source_type=>'NATIVE_IR'
);"""))
        session.regions[ir_region_id] = RegionInfo(
            region_id=ir_region_id, page_id=page_id,
            region_name=ir_title, region_type="NATIVE_IR",
        )

        ws_id = ids.next(f"ws_{page_id}")
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_worksheet(
 p_id=>wwv_flow_imp.id({ws_id})
,p_max_row_count_message=>'More than #MAX_ROW_COUNT# rows found - apply a filter.'
,p_no_data_found_message=>'No records found.'
,p_pagination_type=>'ROWS_X_TO_Y'
,p_pagination_display_pos=>'BOTTOM_RIGHT'
,p_report_list_mode=>'TABS'
,p_show_detail_link=>'N'
,p_download_formats=>'{"CSV:HTML:XLSX:PDF" if include_export else ""}'
,p_internal_uid=>{ws_id}
);"""))

        return {
            "ok": True,
            "page_id": page_id,
            "page_name": page_name,
            "ir_region_id": ir_region_id,
            "items_created": items_created,
            "filters": len(filter_items or []),
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ─────────────────────────────────────────────────────────────────────────────
# generate_analytics_page (composition of metric_cards + JET charts)
# ─────────────────────────────────────────────────────────────────────────────

def generate_analytics_page(
    page_id: int,
    page_name: str = "Analytics",
    metrics: Optional[list[dict[str, Any]]] = None,
    charts: Optional[list[dict[str, Any]]] = None,
    auth_scheme: Optional[str] = None,
) -> dict:
    """Create an analytics page composed of metric cards + JET charts.

    Delegates to ``tools_visual.add_metric_cards`` and ``tools_visual.add_jet_chart``.
    Creates the page first if it doesn't exist in the session.
    """
    from . import tools_visual, tools_write
    if not session.import_begun:
        return {"ok": False, "error": "No import session. Call create_app first."}

    log: list[str] = []
    regions_created = 0
    chart_count = 0

    try:
        if page_id not in session.pages:
            r = tools_write.add_page(
                page_id=page_id, page_name=page_name, page_type="blank",
                auth_scheme=auth_scheme,
            )
            if not r.get("ok"):
                return r
            log.append(f"Created page {page_id} '{page_name}'")

        seq = 10
        if metrics:
            r = tools_visual.add_metric_cards(
                page_id=page_id, region_name="KPIs", metrics=metrics, sequence=seq,
            )
            if not r.get("ok"):
                return r
            regions_created += 1
            seq += 10
            log.append(f"Added {len(metrics)} metric cards")

        for ch in (charts or []):
            r = tools_visual.add_jet_chart(
                page_id=page_id,
                region_name=ch.get("region_name", f"Chart {chart_count + 1}"),
                chart_type=ch.get("chart_type", "bar"),
                sql_query=ch.get("sql_query", "SELECT 'N/A' LABEL, 0 VALUE FROM DUAL"),
                label_column=ch.get("label_column", "LABEL"),
                value_column=ch.get("value_column", "VALUE"),
                series_name=ch.get("series_name", ""),
                height=ch.get("height", 400),
                y_axis_title=ch.get("y_axis_title", ""),
                x_axis_title=ch.get("x_axis_title", ""),
                legend_position=ch.get("legend_position", "end"),
                sequence=seq,
                extra_series=ch.get("extra_series"),
            )
            if not r.get("ok"):
                log.append(f"Chart '{ch.get('region_name')}' error: {r.get('error')}")
            else:
                chart_count += 1
                regions_created += 1
                seq += 10
                log.append(f"Added {ch.get('chart_type','bar')} chart '{ch.get('region_name')}'")

        return {
            "ok": True,
            "page_id": page_id,
            "page_name": page_name,
            "regions_created": regions_created,
            "charts_created": chart_count,
            "log": log,
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ─────────────────────────────────────────────────────────────────────────────
# generate_from_schema (full app from a list of tables)
# ─────────────────────────────────────────────────────────────────────────────

def generate_from_schema(
    tables: list[str],
    start_page_id: int = 10,
    include_dashboard: bool = True,
    nav_icon_map: Optional[dict[str, str]] = None,
) -> dict:
    """Generate a full app from a list of tables.

    For each table, calls :func:`generate_crud` to build a list+form pair.
    Optionally creates a dashboard page (1) with record counts. Adds nav menu
    entries for each generated CRUD. The highest-level generator — give it
    your tables and get a working app scaffold.
    """
    from . import tools_visual, tools_write
    if not session.import_begun:
        return {"ok": False, "error": "No import session. Call create_app first."}
    if not tables:
        return {"ok": False, "error": "At least one table required."}

    icon_map = nav_icon_map or {}
    log: list[str] = []
    all_pages: list[int] = []
    total_items = 0

    try:
        page_cursor = start_page_id

        if include_dashboard:
            colors = ["blue", "green", "orange", "purple", "teal", "indigo"]
            metrics = [
                {
                    "label": t.replace("_", " ").title(),
                    "sql": f"SELECT COUNT(*) FROM {t.upper()}",
                    "icon": icon_map.get(t.upper(), "fa-table"),
                    "color": colors[i % len(colors)],
                }
                for i, t in enumerate(tables)
            ]
            dash_id = 1
            if dash_id not in session.pages:
                r = tools_write.add_page(page_id=dash_id, page_name="Dashboard", page_type="blank")
                if not r.get("ok"):
                    return r
            r = tools_visual.add_metric_cards(
                page_id=dash_id, region_name="Record Counts",
                metrics=metrics, sequence=10,
                columns=min(len(tables), 4),
            )
            if r.get("ok"):
                log.append(f"Dashboard + {len(metrics)} KPI cards on page {dash_id}")
            all_pages.append(dash_id)
            r = tools_write.add_nav_item(
                item_name="Dashboard", target_page=dash_id, sequence=5, icon="fa-home"
            )

        for i, table in enumerate(tables):
            list_pg = page_cursor
            form_pg = page_cursor + 1
            page_cursor += 2
            r = generate_crud(table_name=table, list_page_id=list_pg, form_page_id=form_pg)
            if r.get("ok"):
                total_items += len(r.get("items_created", []))
                all_pages.extend([list_pg, form_pg])
                log.append(
                    f"CRUD for {table.upper()}: pages {list_pg}/{form_pg}, "
                    f"{len(r.get('items_created', []))} items"
                )
                tools_write.add_nav_item(
                    item_name=table.replace("_", " ").title(),
                    target_page=list_pg,
                    sequence=(i + 1) * 10 + 10,
                    icon=icon_map.get(table.upper(), "fa-table"),
                )
            else:
                log.append(f"CRUD for {table}: ERROR — {r.get('error')}")

        return {
            "ok": True,
            "tables": tables,
            "pages_created": all_pages,
            "total_items": total_items,
            "total_pages": len(all_pages),
            "log": log,
        }
    except Exception as e:
        return {"ok": False, "error": str(e), "log": log}


# ─────────────────────────────────────────────────────────────────────────────
# generate_docs (markdown documentation from APEX introspection)
# ─────────────────────────────────────────────────────────────────────────────

def generate_docs(application_id: int, output_path: str = "") -> dict:
    """Generate markdown documentation for an APEX app.

    Walks the app's pages, regions, items, processes, and LOVs via the APEX
    dictionary views, producing a structured markdown document. If
    ``output_path`` is given, writes the file; otherwise returns the content
    inline (truncated preview).

    Read-only — no ``dry_run`` gate needed.
    """
    try:
        # Last updated: 2026-04-28 — replaced non-existent theme_name with
        # theme_number (the actual column on APEX 24.2 apex_applications).
        apps = db_apex.execute_query("""
            SELECT application_id, application_name, alias, version,
                   theme_number, authentication_scheme, pages,
                   TO_CHAR(last_updated_on, 'YYYY-MM-DD HH24:MI') AS updated
              FROM apex_applications WHERE application_id = :a
        """, {"a": application_id})
        if not apps:
            return {"ok": False, "error": f"Application {application_id} not found."}
        app = apps[0]

        pages = db_apex.execute_query("""
            SELECT page_id, page_name, page_mode, authorization_scheme
              FROM apex_application_pages WHERE application_id = :a ORDER BY page_id
        """, {"a": application_id})

        lovs = db_apex.execute_query("""
            SELECT list_of_values_name AS lov_name, source_type
              FROM apex_application_lovs
             WHERE application_id = :a ORDER BY list_of_values_name
        """, {"a": application_id})

        auth_schemes = db_apex.execute_query("""
            SELECT authorization_scheme_name, scheme_type
              FROM apex_application_authorization
             WHERE application_id = :a ORDER BY authorization_scheme_name
        """, {"a": application_id})

        lines = [
            f"# {app['application_name']} (App {app['application_id']})",
            "",
            f"- **Alias:** `{app.get('alias') or '-'}`",
            f"- **Version:** {app.get('version') or '-'}",
            f"- **Theme:** {app.get('theme_number') or '-'}",
            f"- **Authentication:** {app.get('authentication_scheme') or '-'}",
            f"- **Pages:** {app.get('pages') or 0}",
            f"- **Last updated:** {app.get('updated') or '-'}",
            "",
            f"## Pages ({len(pages)})",
            "",
            "| # | Name | Mode | Auth |",
            "|---|------|------|------|",
        ]
        for p in pages:
            lines.append(
                f"| {p['page_id']} | {p.get('page_name') or '-'} | "
                f"{p.get('page_mode') or '-'} | {p.get('authorization_scheme') or '-'} |"
            )

        if auth_schemes:
            lines += ["", f"## Authorization Schemes ({len(auth_schemes)})", ""]
            for a in auth_schemes:
                lines.append(f"- **{a['authorization_scheme_name']}** ({a['scheme_type']})")

        if lovs:
            lines += ["", f"## Shared LOVs ({len(lovs)})", ""]
            for lv in lovs:
                lines.append(f"- **{lv['lov_name']}** ({lv['source_type']})")

        content = "\n".join(lines) + "\n"
        result = {
            "ok": True,
            "app_id": application_id,
            "content_size_chars": len(content),
            "content_preview": content[:1000],
        }
        if output_path:
            with open(output_path, "w", encoding="utf-8") as fh:
                fh.write(content)
            result["saved_to"] = output_path
        return result
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ─────────────────────────────────────────────────────────────────────────────
# generate_wizard (multi-step form pages with progress indicator)
# ─────────────────────────────────────────────────────────────────────────────

def generate_wizard(
    start_page_id: int,
    steps: list[dict[str, Any]],
    wizard_title: str = "Wizard",
    auth_scheme: str = "",
    finish_redirect_page: Optional[int] = None,
) -> dict:
    """Generate a 2-6 step wizard. Each step dict: {title, items: [{name, label, type, required?, lov?}]}."""
    if not session.import_begun:
        return {"ok": False, "error": "No import session. Call create_app first."}
    if not steps:
        return {"ok": False, "error": "At least one step required."}

    log: list[str] = []
    all_items: list[str] = []
    finish_page = finish_redirect_page or 1
    total_steps = len(steps)
    _role_expr = _auth_required_role_expr(auth_scheme)
    auth_line = (
        f",p_required_role=>{_role_expr}\n,p_page_is_public_y_n=>'N'\n,p_protection_level=>'C'"
        if _role_expr else ",p_page_is_public_y_n=>'Y'\n,p_protection_level=>'C'"
    )
    type_map = {
        "text": ITEM_TEXT, "select": ITEM_SELECT, "date": ITEM_DATE,
        "number": ITEM_NUMBER, "textarea": ITEM_TEXTAREA, "hidden": ITEM_HIDDEN,
    }

    try:
        for step_idx, step in enumerate(steps):
            page_id = start_page_id + step_idx
            step_title = step.get("title", f"Step {step_idx + 1}")
            step_items = step.get("items", [])
            is_last = step_idx == total_steps - 1
            is_first = step_idx == 0
            next_page = page_id + 1 if not is_last else finish_page
            prev_page = page_id - 1 if not is_first else page_id

            db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page(
 p_id=>{page_id}
,p_name=>'{_esc(step_title)}'
,p_alias=>'WIZARD-STEP-{step_idx+1}'
,p_step_title=>'{_esc(step_title)}'
,p_autocomplete_on_off=>'OFF'
,p_page_template_options=>'#DEFAULT#'
{auth_line}
);"""))
            session.pages[page_id] = PageInfo(page_id=page_id, page_name=step_title, page_type="form")
            session.track_component("page", page_id)

            pct = int((step_idx + 1) / total_steps * 100)
            step_labels = "".join(
                f'<span class="wizard-step{" active" if i == step_idx else " done" if i < step_idx else ""}">{_esc(s.get("title","Step "+str(i+1)))}</span>'
                for i, s in enumerate(steps)
            )
            progress_plsql = f"""BEGIN
  sys.htp.p('<style>
    .wizard-header{{padding:16px 0 20px;}}
    .wizard-steps{{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:10px;}}
    .wizard-step{{flex:1;text-align:center;font-size:.75rem;padding:6px 4px;border-radius:4px;
      background:#f1f5f9;color:#64748b;border:1px solid #e2e8f0;}}
    .wizard-step.done{{background:#E8F5E9;color:#2E7D32;border-color:#A5D6A7;}}
    .wizard-step.active{{background:#1e88e5;color:#fff;font-weight:700;border-color:#1565c0;}}
    .wizard-progress{{height:8px;background:#e2e8f0;border-radius:4px;overflow:hidden;margin-top:8px;}}
    .wizard-progress-bar{{height:100%;background:linear-gradient(90deg,#1e88e5,#43A047);
      border-radius:4px;width:{pct}%;}}
  </style>');
  sys.htp.p('<div class="wizard-header">');
  sys.htp.p('<div class="wizard-steps">{step_labels}</div>');
  sys.htp.p('<div class="wizard-progress"><div class="wizard-progress-bar"></div></div>');
  sys.htp.p('</div>');
END;"""
            prog_region_id = ids.next(f"prog_region_{page_id}")
            db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_plug(
 p_id=>wwv_flow_imp.id({prog_region_id})
,p_plug_name=>'Progress'
,p_region_template_options=>'#DEFAULT#:t-Region--noPadding:t-Region--hideHeader'
,p_plug_template=>{REGION_TMPL_BLANK}
,p_plug_display_sequence=>5
,p_plug_display_point=>'BODY'
,p_plug_source=>'{_esc(progress_plsql)}'
,p_plug_source_type=>'NATIVE_PLSQL'
,p_plug_query_options=>'DERIVED_REPORT_COLUMNS'
);"""))

            form_region_id = ids.next(f"form_region_{page_id}")
            db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_plug(
 p_id=>wwv_flow_imp.id({form_region_id})
,p_plug_name=>'{_esc(step_title)}'
,p_region_template_options=>'#DEFAULT#:t-Region--accent1'
,p_plug_template=>{REGION_TMPL_STANDARD}
,p_plug_display_sequence=>10
,p_plug_display_point=>'BODY'
,p_plug_source_type=>'NATIVE_STATIC'
);"""))
            session.regions[form_region_id] = RegionInfo(
                region_id=form_region_id, page_id=page_id,
                region_name=step_title, region_type="form",
            )

            for seq_n, item in enumerate(step_items, start=10):
                item_raw = item.get("name", f"ITEM{seq_n}")
                item_name = f"P{page_id}_{item_raw.upper()}"
                item_label = item.get("label", item_raw.replace("_", " ").title())
                item_type = type_map.get(item.get("type", "text"), ITEM_TEXT)
                is_req = item.get("required", False)
                item_lov = item.get("lov", "")
                label_tmpl = LABEL_REQUIRED if is_req else LABEL_OPTIONAL
                item_id = ids.next(f"item_{page_id}_{item_raw.lower()}")
                lov_line = f",p_lov=>'{_esc(item_lov)}'\n,p_lov_display_null=>'YES'" if item_lov else ""
                date_attrs = (
                    ",p_attributes=>wwv_flow_t_plugin_attributes(wwv_flow_t_varchar2("
                    "'display_as','POPUP','max_date','NONE','min_date','NONE',"
                    "'multiple_months','N','show_time','N','use_defaults','Y')).to_clob"
                ) if item_type == ITEM_DATE else ""
                db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_item(
 p_id=>wwv_flow_imp.id({item_id})
,p_name=>'{_esc(item_name)}'
,p_item_sequence=>{seq_n * 10}
,p_item_plug_id=>wwv_flow_imp.id({form_region_id})
,p_prompt=>'{_esc(item_label)}'
,p_display_as=>'{item_type}'
,p_label_alignment=>'RIGHT'
,p_field_template=>{label_tmpl}
,p_item_template_options=>'#DEFAULT#'
{lov_line}
{date_attrs}
);"""))
                session.items[item_name] = ItemInfo(
                    item_id=item_id, page_id=page_id,
                    item_name=item_name, item_type=item_type,
                )
                all_items.append(item_name)

            if not is_first:
                prev_btn_id = ids.next(f"btn_prev_{page_id}")
                db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_button(
 p_id=>wwv_flow_imp.id({prev_btn_id})
,p_button_sequence=>10
,p_button_plug_id=>wwv_flow_imp.id({form_region_id})
,p_button_name=>'PREVIOUS'
,p_button_action=>'REDIRECT_URL'
,p_button_template_options=>'#DEFAULT#'
,p_button_template_id=>{BTN_TMPL_TEXT}
,p_button_is_hot=>'N'
,p_button_image_alt=>'< Previous'
,p_button_position=>'PREVIOUS'
,p_button_redirect_url=>'f?p=&APP_ID.:{prev_page}:&SESSION.::&DEBUG.:::'
);"""))
                session.buttons[f"{page_id}:PREVIOUS"] = prev_btn_id

            next_btn_id = ids.next(f"btn_next_{page_id}")
            next_label = "Finish >" if is_last else "Next >"
            db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_button(
 p_id=>wwv_flow_imp.id({next_btn_id})
,p_button_sequence=>20
,p_button_plug_id=>wwv_flow_imp.id({form_region_id})
,p_button_name=>'NEXT'
,p_button_action=>'SUBMIT'
,p_button_template_options=>'#DEFAULT#'
,p_button_template_id=>{BTN_TMPL_TEXT}
,p_button_is_hot=>'Y'
,p_button_image_alt=>'{next_label}'
,p_button_position=>'NEXT'
);"""))
            session.buttons[f"{page_id}:NEXT"] = next_btn_id

            branch_target = next_page if not is_last else finish_page
            branch_id = ids.next(f"branch_{page_id}")
            db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_branch(
 p_id=>wwv_flow_imp.id({branch_id})
,p_branch_name=>'Go to step {step_idx + 2 if not is_last else "finish"}'
,p_branch_action=>'f?p=&APP_ID.:{branch_target}:&SESSION.::&DEBUG.:::'
,p_branch_point=>'AFTER_PROCESSING'
,p_branch_type=>'REDIRECT_URL'
,p_branch_sequence=>10
,p_branch_condition_type=>'PLSQL_EXPRESSION'
,p_branch_condition=>':REQUEST = ''NEXT'''
);"""))
            log.append(f"Step {step_idx+1}: page {page_id} '{step_title}' ({len(step_items)} items)")

        return {
            "ok": True,
            "wizard_title": wizard_title,
            "steps": total_steps,
            "pages": list(range(start_page_id, start_page_id + total_steps)),
            "items_created": all_items,
            "finish_page": finish_page,
            "log": log,
        }
    except Exception as e:
        return {"ok": False, "error": str(e), "log": log}


# ─────────────────────────────────────────────────────────────────────────────
# generate_modal_form (dialog container region + PK item + save process)
# ─────────────────────────────────────────────────────────────────────────────

def generate_modal_form(
    page_id: int,
    region_name: str,
    table_name: str,
    pk_item_name: str,
    title: str = "",
    sequence: int = 10,
    auth_scheme: str = "",
) -> dict:
    """Inline dialog container + hidden PK item + MERGE-on-submit process. Open via apex.region(id).show()."""
    if not session.import_begun:
        return {"ok": False, "error": "No import session. Call create_app first."}
    if page_id not in session.pages:
        return {"ok": False, "error": f"Page {page_id} not in session."}

    modal_title = title or region_name
    static_id = "modal_" + region_name.lower().replace(" ", "_").replace("-", "_")
    prefix = f"P{page_id}_"
    full_pk_item = pk_item_name.upper() if pk_item_name.upper().startswith(prefix) else f"{prefix}{pk_item_name.upper()}"
    upper_table = table_name.upper()
    created: list[str] = []

    try:
        region_id = ids.next(f"modal_region_{page_id}_{_esc(region_name)}")
        dialog_plsql = (
            f"BEGIN\n"
            f"  sys.htp.p('<div class=\"t-DialogRegion APEX_50_MODAL js-regionDialog\" "
            f"id=\"{static_id}\" "
            f"data-dialog-title=\"{_esc(modal_title)}\" "
            f"data-dialog-max-width=\"600\" style=\"display:none;\">');\n"
            f"  sys.htp.p('<div class=\"t-DialogRegion-header\">');\n"
            f"  sys.htp.p('<span class=\"t-DialogRegion-title\">{_esc(modal_title)}</span>');\n"
            f"  sys.htp.p('</div>');\n"
            f"  sys.htp.p('<div class=\"t-DialogRegion-body\" id=\"{static_id}_body\">');\n"
            f"  sys.htp.p('<!-- form items rendered here by APEX -->');\n"
            f"  sys.htp.p('</div>');\n"
            f"  sys.htp.p('<div class=\"t-DialogRegion-buttons\">');\n"
            f"  sys.htp.p('<button type=\"button\" class=\"t-Button t-Button--hot\" "
            f"onclick=\"apex.submit(''SAVE_MODAL'');\">Save</button>');\n"
            f"  sys.htp.p('<button type=\"button\" class=\"t-Button\" "
            f"onclick=\"apex.region(''{static_id}'').hide();\">Close</button>');\n"
            f"  sys.htp.p('</div>');\n"
            f"  sys.htp.p('</div>');\n"
            f"END;"
        )
        auth_line = f"\n,p_plug_required_role=>'{_esc(auth_scheme)}'" if auth_scheme else ""
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_plug(
 p_id=>wwv_flow_imp.id({region_id})
,p_flow_id=>wwv_flow.g_flow_id
,p_page_id=>{page_id}
,p_plug_name=>'{_esc(region_name)}'
,p_region_template_options=>'#DEFAULT#:t-Region--noPadding:t-Region--hideHeader'
,p_plug_template=>{REGION_TMPL_BLANK}
,p_plug_display_sequence=>{sequence}
,p_plug_display_point=>'AFTER_FOOTER'
,p_plug_source=>'{_esc(dialog_plsql)}'
,p_plug_source_type=>'NATIVE_PLSQL'
,p_plug_query_options=>'DERIVED_REPORT_COLUMNS'
,p_region_attributes=>'id="{static_id}"'{auth_line}
);"""))
        session.regions[region_id] = RegionInfo(
            region_id=region_id, page_id=page_id,
            region_name=region_name, region_type="modal",
        )
        created.append(f"region:{region_name}")

        pk_item_id = ids.next(f"item_{page_id}_{full_pk_item.lower()}")
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_item(
 p_id=>wwv_flow_imp.id({pk_item_id})
,p_flow_id=>wwv_flow.g_flow_id
,p_flow_step_id=>{page_id}
,p_name=>'{_esc(full_pk_item)}'
,p_item_sequence=>10
,p_item_plug_id=>wwv_flow_imp.id({region_id})
,p_display_as=>'{ITEM_HIDDEN}'
,p_label_alignment=>'RIGHT'
,p_field_template=>{LABEL_OPTIONAL}
,p_item_template_options=>'#DEFAULT#'
);"""))
        session.items[full_pk_item] = ItemInfo(
            item_id=pk_item_id, page_id=page_id,
            item_name=full_pk_item, item_type="hidden",
        )
        created.append(f"item:{full_pk_item}")

        save_proc_id = ids.next(f"proc_modal_save_{page_id}_{_esc(region_name)}")
        save_plsql = (
            "BEGIN\n"
            f"  IF :{full_pk_item} IS NULL THEN\n"
            f"    INSERT INTO {upper_table} (ID) VALUES (sys_guid()) RETURNING ID INTO :{full_pk_item};\n"
            "  END IF;\n"
            "  -- TODO: add column-level UPDATEs for your form items here\n"
            "  COMMIT;\nEND;"
        )
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_process(
 p_id=>wwv_flow_imp.id({save_proc_id})
,p_flow_id=>wwv_flow.g_flow_id
,p_flow_step_id=>{page_id}
,p_process_sequence=>{sequence}
,p_process_point=>'AFTER_SUBMIT'
,p_process_type=>'{PROC_PLSQL}'
,p_process_name=>'Save Modal {_esc(region_name)}'
,p_process_sql_clob=>{_sql_to_varchar2(save_plsql)}
,p_process_clob_language=>'PLSQL'
,p_error_display_location=>'INLINE_IN_NOTIFICATION'
,p_process_when=>'SAVE_MODAL'
,p_process_when_type=>'REQUEST_EQUALS_CONDITION'
,p_process_success_message=>'Record saved successfully.'
);"""))
        created.append(f"process:Save Modal {region_name}")

        return {
            "ok": True,
            "page_id": page_id,
            "region_id": region_id,
            "region_name": region_name,
            "region_static_id": static_id,
            "table_name": upper_table,
            "pk_item": full_pk_item,
            "created": created,
            "open_js": f"apex.region('{static_id}').show();",
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ─────────────────────────────────────────────────────────────────────────────
# generate_rest_endpoints (ORDS module with 5 standard CRUD handlers)
# ─────────────────────────────────────────────────────────────────────────────

def generate_rest_endpoints(
    table_name: str,
    base_path: Optional[str] = None,
    require_auth: bool = True,
    pk_column: Optional[str] = None,
    schema: Optional[str] = None,
) -> dict:
    """Create ORDS REST module for a table: GET list / POST / GET :id / PUT :id / DELETE :id.

    Uses ``ORDS.DEFINE_MODULE`` / ``DEFINE_TEMPLATE`` / ``DEFINE_HANDLER``. The PK
    column is auto-detected when not supplied. Non-PK columns feed the PUT handler.
    """
    validate_table_name(table_name)
    table_upper = table_name.upper()

    try:
        if schema is None:
            rows = db_apex.execute_query("SELECT USER AS u FROM DUAL")
            schema = rows[0]["u"] if rows else None

        if pk_column is None:
            pk_rows = db_apex.execute_query("""
                SELECT ucc.column_name FROM user_constraints uc
                  JOIN user_cons_columns ucc ON uc.constraint_name = ucc.constraint_name
                 WHERE uc.table_name = :t AND uc.constraint_type = 'P' ORDER BY ucc.position
            """, {"t": table_upper})
            if not pk_rows:
                return {"ok": False, "error": f"No PK on '{table_upper}'. Provide pk_column explicitly."}
            pk_column = pk_rows[0]["column_name"]
        pk_col = pk_column.upper()
        pk_col_lower = pk_col.lower()

        col_rows = db_apex.execute_query("""
            SELECT column_name FROM user_tab_columns
             WHERE table_name = :t AND column_name != :pk ORDER BY column_id
        """, {"t": table_upper, "pk": pk_col})
        non_pk_cols = [r["column_name"] for r in col_rows]
        if non_pk_cols:
            set_clause = ", ".join(f"{c} = :{c.lower()}" for c in non_pk_cols)
        else:
            set_clause = f"{pk_col} = :{pk_col_lower}"
        put_source = f"BEGIN UPDATE {table_upper} SET {set_clause} WHERE {pk_col} = :{pk_col_lower}; END;"

        effective_base = (base_path or table_name).lower().strip("/")
        module_name = effective_base

        insert_cols = ",".join(non_pk_cols) if non_pk_cols else pk_col
        insert_binds = ",".join(":" + c.lower() for c in non_pk_cols) if non_pk_cols else ":" + pk_col_lower
        post_source = (
            f"BEGIN INSERT INTO {table_upper} ({insert_cols}) VALUES ({insert_binds}); "
            f":status := 201; END;"
        )
        delete_source = f"BEGIN DELETE FROM {table_upper} WHERE {pk_col} = :{pk_col_lower}; END;"

        plsql_body = f"""
  ORDS.DEFINE_MODULE(
    p_module_name    => '{_esc(module_name)}',
    p_base_path      => '/{_esc(effective_base)}/',
    p_items_per_page => 25,
    p_status         => 'PUBLISHED',
    p_comments       => 'Auto-generated by apex-mcp'
  );
  ORDS.DEFINE_TEMPLATE(p_module_name => '{_esc(module_name)}', p_pattern => '.',
                       p_priority => 0, p_etag_type => 'HASH', p_comments => NULL);
  ORDS.DEFINE_HANDLER(p_module_name => '{_esc(module_name)}', p_pattern => '.',
    p_method => 'GET', p_source_type => ORDS.source_type_collection_feed,
    p_items_per_page => 25, p_mimes_allowed => NULL,
    p_comments => 'List all {_esc(table_upper)}',
    p_source => 'SELECT * FROM {_esc(table_upper)} ORDER BY {_esc(pk_col)}');
  ORDS.DEFINE_HANDLER(p_module_name => '{_esc(module_name)}', p_pattern => '.',
    p_method => 'POST', p_source_type => ORDS.source_type_plsql,
    p_mimes_allowed => 'application/json',
    p_comments => 'Create {_esc(table_upper)}',
    p_source => '{_esc(post_source)}');
  ORDS.DEFINE_TEMPLATE(p_module_name => '{_esc(module_name)}', p_pattern => ':{pk_col_lower}',
                       p_priority => 0, p_etag_type => 'HASH', p_comments => NULL);
  ORDS.DEFINE_HANDLER(p_module_name => '{_esc(module_name)}', p_pattern => ':{pk_col_lower}',
    p_method => 'GET', p_source_type => ORDS.source_type_collection_item,
    p_items_per_page => 1, p_mimes_allowed => NULL,
    p_comments => 'Get single {_esc(table_upper)}',
    p_source => 'SELECT * FROM {_esc(table_upper)} WHERE {_esc(pk_col)} = :{pk_col_lower}');
  ORDS.DEFINE_HANDLER(p_module_name => '{_esc(module_name)}', p_pattern => ':{pk_col_lower}',
    p_method => 'PUT', p_source_type => ORDS.source_type_plsql,
    p_mimes_allowed => 'application/json',
    p_comments => 'Update {_esc(table_upper)}',
    p_source => '{_esc(put_source)}');
  ORDS.DEFINE_HANDLER(p_module_name => '{_esc(module_name)}', p_pattern => ':{pk_col_lower}',
    p_method => 'DELETE', p_source_type => ORDS.source_type_plsql,
    p_mimes_allowed => NULL,
    p_comments => 'Delete {_esc(table_upper)}',
    p_source => '{_esc(delete_source)}');
  COMMIT;
"""
        db_apex.plsql(_blk(plsql_body))
        endpoints = [
            {"method": "GET", "path": f"/{effective_base}/", "description": "List all"},
            {"method": "POST", "path": f"/{effective_base}/", "description": "Create"},
            {"method": "GET", "path": f"/{effective_base}/:{pk_col_lower}", "description": "Get by PK"},
            {"method": "PUT", "path": f"/{effective_base}/:{pk_col_lower}", "description": "Update"},
            {"method": "DELETE", "path": f"/{effective_base}/:{pk_col_lower}", "description": "Delete"},
        ]
        return {
            "ok": True,
            "table_name": table_upper,
            "module_name": module_name,
            "base_path": f"/{effective_base}/",
            "pk_column": pk_col,
            "require_auth": require_auth,
            "endpoints": endpoints,
            "schema": schema,
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}
