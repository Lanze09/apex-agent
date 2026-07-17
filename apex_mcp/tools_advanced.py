"""Advanced region tools ported from external apex-mcp (MIT).

Composite regions: inline notifications, interactive grid, search bar wired to an
IR, timeline list, breadcrumb navigation. Each goes through ``protocol_write``
via its server-level registration.
"""
from __future__ import annotations

from typing import Optional

from .db import db_apex
from .ids import ids
from .session import session, RegionInfo, ItemInfo
from .templates import (
    REGION_TMPL_STANDARD, REGION_TMPL_IR, REGION_TMPL_BLANK,
    ITEM_TEXT, ITEM_HIDDEN, LABEL_OPTIONAL, ITEM_SELECT, PROC_PLSQL,
)
from .utils import _esc, _blk, _sql_to_varchar2


# ── Notification / alert region ──────────────────────────────────────────────

def add_notification_region(
    page_id: int,
    region_name: str,
    message: str = "",
    message_sql: str = "",
    notification_type: str = "info",
    dismissible: bool = True,
    sequence: int = 5,
    condition_item: str = "",
) -> dict:
    """Add an inline alert region (info | success | warning | error).

    Static ``message`` or dynamic ``message_sql`` (a SELECT returning a VARCHAR2).
    ``dismissible`` adds an X close button. ``condition_item`` gates the region.
    """
    if not session.import_begun:
        return {"ok": False, "error": "No import session. Call create_app first."}
    if page_id not in session.pages:
        return {"ok": False, "error": f"Page {page_id} not in session."}

    type_styles = {
        "info":    ("#1e88e5", "#e3f2fd", "#bbdefb", "fa-info-circle"),
        "success": ("#2e7d32", "#e8f5e9", "#c8e6c9", "fa-check-circle"),
        "warning": ("#e65100", "#fff3e0", "#ffe0b2", "fa-exclamation-triangle"),
        "error":   ("#c62828", "#ffebee", "#ffcdd2", "fa-times-circle"),
    }
    txt_color, bg_color, border_color, icon = type_styles.get(
        notification_type, type_styles["info"]
    )
    dismiss_btn = (
        f'<button onclick="this.parentElement.remove()" '
        f'style="float:right;background:none;border:none;cursor:pointer;'
        f'color:{txt_color};font-size:16px;">&times;</button>'
        if dismissible else ""
    )

    if message_sql:
        plsql_body = f"""DECLARE
  v_msg VARCHAR2(4000);
BEGIN
  BEGIN EXECUTE IMMEDIATE '{_esc(message_sql)}' INTO v_msg;
  EXCEPTION WHEN OTHERS THEN v_msg := '';
  END;
  IF v_msg IS NOT NULL THEN
    sys.htp.p('<div style="background:{bg_color};border:1px solid {border_color};border-radius:8px;padding:12px 16px;margin-bottom:12px;color:{txt_color};">');
    sys.htp.p('{_esc(dismiss_btn)}');
    sys.htp.p('<span class="fa {icon}" style="margin-right:8px;"></span>' || APEX_ESCAPE.HTML(v_msg));
    sys.htp.p('</div>');
  END IF;
END;"""
    else:
        safe_msg = _esc(message or "Notification")
        plsql_body = f"""BEGIN
  sys.htp.p('<div style="background:{bg_color};border:1px solid {border_color};border-radius:8px;padding:12px 16px;margin-bottom:12px;color:{txt_color};">');
  sys.htp.p('{_esc(dismiss_btn)}');
  sys.htp.p('<span class="fa {icon}" style="margin-right:8px;"></span>{safe_msg}');
  sys.htp.p('</div>');
END;"""

    cond_line = (
        f"\n,p_plug_display_condition_type=>'ITEM_IS_NOT_NULL'"
        f"\n,p_plug_display_when_condition=>'{_esc(condition_item)}'"
        if condition_item else ""
    )
    region_id = ids.next(f"notif_region_{page_id}_{_esc(region_name)}")
    try:
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_plug(
 p_id=>wwv_flow_imp.id({region_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_plug_name=>'{_esc(region_name)}'
,p_region_template_options=>'#DEFAULT#:t-Region--noPadding:t-Region--hideHeader'
,p_plug_template=>{REGION_TMPL_BLANK}
,p_plug_display_sequence=>{sequence}
,p_plug_display_point=>'BODY'
,p_plug_source=>'{_esc(plsql_body)}'
,p_plug_source_type=>'NATIVE_PLSQL'
,p_plug_query_options=>'DERIVED_REPORT_COLUMNS'
{cond_line}
);"""))
        session.regions[region_id] = RegionInfo(
            region_id=region_id, page_id=page_id,
            region_name=region_name, region_type="notification",
        )
        session.track_component("region", region_id)
        return {
            "ok": True,
            "region_id": region_id,
            "notification_type": notification_type,
            "page_id": page_id,
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ── Interactive Grid ─────────────────────────────────────────────────────────

def add_interactive_grid(
    page_id: int,
    region_name: str,
    table_name: str,
    sql_query: str = "",
    editable: bool = True,
    add_row: bool = True,
    sequence: int = 10,
) -> dict:
    """Add an Interactive Grid region (spreadsheet-like inline editing)."""
    if not session.import_begun:
        return {"ok": False, "error": "No import session. Call create_app first."}
    if page_id not in session.pages:
        return {"ok": False, "error": f"Page {page_id} not in session."}

    upper_table = table_name.upper()
    ig_sql = sql_query or f"SELECT * FROM {upper_table}"
    # Last updated: 2026-04-28 — p_is_editable is BOOLEAN (not VARCHAR2 'Y'/'N').
    # Previously interpolated as Y/N without quotes which raised
    # "PLS-00201: identifier 'Y' must be declared".
    edit_enabled = "true" if editable else "false"
    region_id = ids.next(f"ig_region_{page_id}_{_esc(region_name)}")
    ig_id = ids.next(f"ig_def_{page_id}_{_esc(region_name)}")

    try:
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_plug(
 p_id=>wwv_flow_imp.id({region_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_plug_name=>'{_esc(region_name)}'
,p_region_template_options=>'#DEFAULT#'
,p_plug_template=>{REGION_TMPL_STANDARD}
,p_plug_display_sequence=>{sequence}
,p_plug_display_point=>'BODY'
,p_query_type=>'SQL'
,p_plug_source=>'{_esc(ig_sql)}'
,p_plug_source_type=>'NATIVE_IG'
);"""))
        # Last updated: 2026-04-28 — adjusted to match APEX 24.2 signature.
        # Removed p_max_rows (not a valid arg; use p_max_row_count), removed
        # p_pagination_max_rows (not a real arg), corrected p_add_row_if_empty
        # to BOOLEAN false instead of 'N' string, and added p_region_id binding.
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_interactive_grid(
 p_id=>wwv_flow_imp.id({ig_id})
,p_flow_id=>wwv_flow.g_flow_id
,p_page_id=>{page_id}
,p_region_id=>wwv_flow_imp.id({region_id})
,p_internal_uid=>{ig_id}
,p_is_editable=>{edit_enabled}
,p_edit_operations=>'{"iud" if editable else "r"}'
,p_lost_update_check_type=>'VALUES'
,p_add_row_if_empty=>false
,p_submit_checked_rows=>false
,p_lazy_loading=>false
,p_requires_filter=>false
,p_max_row_count=>100
,p_show_nulls_as=>'-'
,p_pagination_type=>'SCROLL'
,p_show_total_row_count=>true
,p_show_toolbar=>true
,p_toolbar_buttons=>'{"SEARCH,SAVE,ADD_ROW" if add_row else "SEARCH,SAVE"}'
,p_enable_save_public_report=>false
,p_enable_subscriptions=>false
,p_enable_flashback=>false
,p_define_chart_view=>false
,p_enable_download=>true
,p_download_formats=>'CSV:HTML:XLSX'
,p_enable_mail_download=>true
,p_fixed_row_height=>true
,p_show_icon_view=>false
,p_show_detail_view=>false
);"""))
        session.regions[region_id] = RegionInfo(
            region_id=region_id, page_id=page_id,
            region_name=region_name, region_type="NATIVE_IG",
        )
        session.track_component("region", region_id)
        return {
            "ok": True,
            "region_id": region_id,
            "ig_id": ig_id,
            "table": upper_table,
            "editable": editable,
            "page_id": page_id,
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ── Search bar (wires up to an IR region) ────────────────────────────────────

def add_search_bar(
    page_id: int,
    region_name: str,
    target_region_name: str,
    search_item_name: str = "SEARCH",
    search_label: str = "Search",
    placeholder: str = "Type to search...",
    sequence: int = 5,
) -> dict:
    """Text input that filters an Interactive Report on keyup via a Dynamic Action."""
    if not session.import_begun:
        return {"ok": False, "error": "No import session. Call create_app first."}
    if page_id not in session.pages:
        return {"ok": False, "error": f"Page {page_id} not in session."}

    full_item_name = f"P{page_id}_{search_item_name.upper()}"
    search_region_id = ids.next(f"search_region_{page_id}")
    item_id = ids.next(f"item_{page_id}_{search_item_name.lower()}")
    da_id = ids.next(f"da_search_{page_id}")
    da_action_id = ids.next(f"da_action_search_{page_id}")

    da_js = (
        f"var $ir = apex.region(\"{_esc(target_region_name)}\");"
        f"if ($ir) {{ $ir.widget().interactiveReport(\"search\", "
        f"apex.item(\"{full_item_name}\").getValue()); }}"
    )
    try:
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_plug(
 p_id=>wwv_flow_imp.id({search_region_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_plug_name=>'{_esc(region_name)}'
,p_region_template_options=>'#DEFAULT#:t-Region--noPadding:t-Region--hideHeader'
,p_plug_template=>{REGION_TMPL_BLANK}
,p_plug_display_sequence=>{sequence}
,p_plug_display_point=>'BODY'
,p_plug_source_type=>'NATIVE_STATIC'
);"""))
        session.regions[search_region_id] = RegionInfo(
            region_id=search_region_id, page_id=page_id,
            region_name=region_name, region_type="search",
        )

        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_item(
 p_id=>wwv_flow_imp.id({item_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_flow_step_id=>{page_id}
,p_name=>'{_esc(full_item_name)}'
,p_item_sequence=>10
,p_item_plug_id=>wwv_flow_imp.id({search_region_id})
,p_prompt=>'{_esc(search_label)}'
,p_placeholder=>'{_esc(placeholder)}'
,p_display_as=>'{ITEM_TEXT}'
,p_cSize=>40
,p_label_alignment=>'RIGHT'
,p_field_template=>{LABEL_OPTIONAL}
,p_item_template_options=>'#DEFAULT#'
);"""))
        session.items[full_item_name] = ItemInfo(
            item_id=item_id, page_id=page_id,
            item_name=full_item_name, item_type=ITEM_TEXT,
        )

        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_da_event(
 p_id=>wwv_flow_imp.id({da_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_name=>'Search Filter'
,p_event_sequence=>10
,p_triggering_element_type=>'ITEM'
,p_triggering_element=>'{_esc(full_item_name)}'
,p_bind_type=>'bind'
,p_execution_type=>'IMMEDIATE'
,p_bind_event_type=>'keyup'
);"""))
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_da_action(
 p_id=>wwv_flow_imp.id({da_action_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_event_id=>wwv_flow_imp.id({da_id})
,p_event_result=>'TRUE'
,p_action_sequence=>10
,p_execute_on_page_init=>'N'
,p_action=>'NATIVE_JAVASCRIPT_CODE'
,p_attribute_01=>'{_esc(da_js)}'
);"""))
        session.track_component("region", search_region_id)
        return {
            "ok": True,
            "search_region_id": search_region_id,
            "search_item": full_item_name,
            "target_region": target_region_name,
            "page_id": page_id,
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ── Timeline ─────────────────────────────────────────────────────────────────

def add_timeline(
    page_id: int,
    region_name: str,
    sql_query: str,
    date_col: str,
    title_col: str,
    body_col: str,
    icon_col: str = "",
    sequence: int = 10,
) -> dict:
    """Vertical timeline — renders ``t-Timeline`` markup over rows from ``sql_query``."""
    if not session.import_begun:
        return {"ok": False, "error": "No import session. Call create_app first."}
    if page_id not in session.pages:
        return {"ok": False, "error": f"Page {page_id} not in session."}

    dc = date_col.upper()
    tc = title_col.upper()
    bc = body_col.upper()
    ic = icon_col.upper() if icon_col else ""
    icon_expr = f"NVL(r.{ic}, 'fa-circle')" if ic else "'fa-circle'"

    plsql_body = (
        f"DECLARE\n"
        f"  CURSOR c IS {sql_query};\n"
        f"  r c%ROWTYPE;\n"
        f"BEGIN\n"
        f"  sys.htp.p('<ul class=\"t-Timeline\">');\n"
        f"  OPEN c;\n"
        f"  LOOP FETCH c INTO r; EXIT WHEN c%NOTFOUND;\n"
        f"    sys.htp.p('<li class=\"t-Timeline-item\">');\n"
        f"    sys.htp.p('<div class=\"t-Timeline-wrap\">');\n"
        f"    sys.htp.p('<div class=\"t-Timeline-info\"><span class=\"t-Timeline-date\">'"
        f" || APEX_ESCAPE.HTML(TO_CHAR(r.{dc})) || '</span></div>');\n"
        f"    sys.htp.p('<div class=\"t-Timeline-content\">');\n"
        f"    sys.htp.p('<div class=\"t-Timeline-typeWrap\"><div class=\"t-Timeline-type\">'||"
        f"'<span class=\"t-Icon fa '|| {icon_expr} ||'\"></span></div></div>');\n"
        f"    sys.htp.p('<div class=\"t-Timeline-body\">');\n"
        f"    sys.htp.p('<h3 class=\"t-Timeline-title\">' || APEX_ESCAPE.HTML(r.{tc}) || '</h3>');\n"
        f"    sys.htp.p('<p>' || APEX_ESCAPE.HTML(r.{bc}) || '</p>');\n"
        f"    sys.htp.p('</div></div></div></li>');\n"
        f"  END LOOP; CLOSE c;\n"
        f"  sys.htp.p('</ul>');\n"
        f"END;"
    )

    region_id = ids.next(f"timeline_region_{page_id}_{_esc(region_name)}")
    try:
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_plug(
 p_id=>wwv_flow_imp.id({region_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_plug_name=>'{_esc(region_name)}'
,p_region_template_options=>'#DEFAULT#'
,p_plug_template=>{REGION_TMPL_STANDARD}
,p_plug_display_sequence=>{sequence}
,p_plug_display_point=>'BODY'
,p_plug_source=>'{_esc(plsql_body)}'
,p_plug_source_type=>'NATIVE_PLSQL'
,p_plug_query_options=>'DERIVED_REPORT_COLUMNS'
);"""))
        session.regions[region_id] = RegionInfo(
            region_id=region_id, page_id=page_id,
            region_name=region_name, region_type="timeline",
        )
        session.track_component("region", region_id)
        return {
            "ok": True,
            "region_id": region_id,
            "page_id": page_id,
            "columns": {
                "date": dc, "title": tc, "body": bc,
                "icon": ic or "(default fa-circle)",
            },
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ── Breadcrumb ───────────────────────────────────────────────────────────────

def add_breadcrumb(
    page_id: int,
    region_name: str,
    entries: list[dict],
    sequence: int = 1,
) -> dict:
    """Breadcrumb nav in the BREADCRUMB_BAR position.

    Each ``entries`` item: ``{"label": str, "page_id": int | None}``.
    ``page_id=None`` marks that entry as the active (current) page.
    """
    if not session.import_begun:
        return {"ok": False, "error": "No import session. Call create_app first."}
    if page_id not in session.pages:
        return {"ok": False, "error": f"Page {page_id} not in session."}
    if not entries:
        return {"ok": False, "error": "At least one breadcrumb entry required."}

    li_parts: list[str] = []
    for entry in entries:
        label = _esc(entry.get("label", ""))
        target = entry.get("page_id")
        if target is not None:
            li_parts.append(
                f'<li class="t-Breadcrumb-item">'
                f'<a href="f?p=&APP_ID.:{target}:&SESSION.::&DEBUG.:::">'
                f'{label}</a></li>'
            )
        else:
            li_parts.append(
                f'<li class="t-Breadcrumb-item is-active"><span>{label}</span></li>'
            )
    li_html = "".join(li_parts)

    plsql_body = (
        "BEGIN\n"
        '  sys.htp.p(\'<nav aria-label="breadcrumb" class="t-BreadcrumbRegion-body">\');\n'
        f"  sys.htp.p('<ul class=\"t-Breadcrumb\">{li_html}</ul>');\n"
        "  sys.htp.p('</nav>');\n"
        "END;"
    )

    region_id = ids.next(f"breadcrumb_region_{page_id}_{_esc(region_name)}")
    try:
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_plug(
 p_id=>wwv_flow_imp.id({region_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_plug_name=>'{_esc(region_name)}'
,p_region_template_options=>'#DEFAULT#:t-Region--noPadding:t-Region--hideHeader'
,p_plug_template=>{REGION_TMPL_BLANK}
,p_plug_display_sequence=>{sequence}
,p_plug_display_point=>'BREADCRUMB_BAR'
,p_plug_source=>'{_esc(plsql_body)}'
,p_plug_source_type=>'NATIVE_PLSQL'
,p_plug_query_options=>'DERIVED_REPORT_COLUMNS'
);"""))
        session.regions[region_id] = RegionInfo(
            region_id=region_id, page_id=page_id,
            region_name=region_name, region_type="breadcrumb",
        )
        session.track_component("region", region_id)
        return {
            "ok": True,
            "region_id": region_id,
            "page_id": page_id,
            "entries_count": len(entries),
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ── Master-detail (two IR regions + click DA) ────────────────────────────────

def add_master_detail(
    page_id: int,
    master_region_name: str,
    master_sql: str,
    detail_region_name: str,
    detail_sql: str,
    link_column: str,
    page_item_name: str,
    sequence: int = 10,
) -> dict:
    """Master IR + detail IR on one page. Click a master row → set hidden item → refresh detail."""
    if not session.import_begun:
        return {"ok": False, "error": "No import session. Call create_app first."}
    if page_id not in session.pages:
        return {"ok": False, "error": f"Page {page_id} not in session."}

    prefix = f"P{page_id}_"
    full_item = page_item_name.upper() if page_item_name.upper().startswith(prefix) else f"{prefix}{page_item_name.upper()}"
    created: list[str] = []

    try:
        master_region_id = ids.next(f"master_region_{page_id}_{_esc(master_region_name)}")
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_plug(
 p_id=>wwv_flow_imp.id({master_region_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_plug_name=>'{_esc(master_region_name)}'
,p_region_template_options=>'#DEFAULT#'
,p_plug_template=>{REGION_TMPL_IR}
,p_plug_display_sequence=>{sequence}
,p_plug_display_point=>'BODY'
,p_query_type=>'SQL'
,p_plug_source=>'{_esc(master_sql)}'
,p_plug_source_type=>'NATIVE_IR'
);"""))
        session.regions[master_region_id] = RegionInfo(
            region_id=master_region_id, page_id=page_id,
            region_name=master_region_name, region_type="NATIVE_IR",
        )
        created.append(f"region:{master_region_name}")

        master_ws_id = ids.next(f"master_ws_{page_id}")
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_worksheet(
 p_id=>wwv_flow_imp.id({master_ws_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_no_data_found_message=>'No data found.'
,p_pagination_type=>'ROWS_X_TO_Y'
,p_pagination_display_pos=>'BOTTOM_RIGHT'
,p_report_list_mode=>'TABS'
,p_show_detail_link=>'N'
,p_download_formats=>'CSV:HTML:XLSX'
,p_internal_uid=>{master_ws_id}
);"""))

        hidden_item_id = ids.next(f"item_{page_id}_{full_item.lower()}")
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_item(
 p_id=>wwv_flow_imp.id({hidden_item_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_flow_step_id=>{page_id}
,p_name=>'{_esc(full_item)}'
,p_item_sequence=>10
,p_item_plug_id=>wwv_flow_imp.id({master_region_id})
,p_display_as=>'{ITEM_HIDDEN}'
,p_label_alignment=>'RIGHT'
,p_field_template=>{LABEL_OPTIONAL}
,p_item_template_options=>'#DEFAULT#'
);"""))
        session.items[full_item] = ItemInfo(
            item_id=hidden_item_id, page_id=page_id,
            item_name=full_item, item_type="hidden",
        )
        created.append(f"item:{full_item}")

        detail_region_id = ids.next(f"detail_region_{page_id}_{_esc(detail_region_name)}")
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_plug(
 p_id=>wwv_flow_imp.id({detail_region_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_plug_name=>'{_esc(detail_region_name)}'
,p_region_template_options=>'#DEFAULT#'
,p_plug_template=>{REGION_TMPL_IR}
,p_plug_display_sequence=>{sequence + 10}
,p_plug_display_point=>'BODY'
,p_query_type=>'SQL'
,p_plug_source=>'{_esc(detail_sql)}'
,p_plug_source_type=>'NATIVE_IR'
);"""))
        session.regions[detail_region_id] = RegionInfo(
            region_id=detail_region_id, page_id=page_id,
            region_name=detail_region_name, region_type="NATIVE_IR",
        )
        created.append(f"region:{detail_region_name}")

        detail_ws_id = ids.next(f"detail_ws_{page_id}")
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_worksheet(
 p_id=>wwv_flow_imp.id({detail_ws_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_no_data_found_message=>'Select a row above to see details.'
,p_pagination_type=>'ROWS_X_TO_Y'
,p_pagination_display_pos=>'BOTTOM_RIGHT'
,p_report_list_mode=>'TABS'
,p_show_detail_link=>'N'
,p_download_formats=>'CSV:HTML:XLSX'
,p_internal_uid=>{detail_ws_id}
);"""))

        da_id = ids.next(f"da_md_{page_id}")
        da_set_id = ids.next(f"da_md_set_{page_id}")
        da_refresh_id = ids.next(f"da_md_refresh_{page_id}")

        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_da_event(
 p_id=>wwv_flow_imp.id({da_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_name=>'Master Row Click - {_esc(master_region_name)}'
,p_event_sequence=>{sequence}
,p_triggering_element_type=>'REGION'
,p_triggering_region_id=>wwv_flow_imp.id({master_region_id})
,p_bind_type=>'bind'
,p_execution_type=>'IMMEDIATE'
,p_bind_event_type=>'apexafterclosedialog'
);"""))

        set_js = (
            f"var col = this.data ? this.data.model.getValue(this.data.record, "
            f"'{link_column.upper()}') : '';"
            f"apex.item('{full_item}').setValue(col);"
        )
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_da_action(
 p_id=>wwv_flow_imp.id({da_set_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_event_id=>wwv_flow_imp.id({da_id})
,p_event_result=>'TRUE'
,p_action_sequence=>10
,p_execute_on_page_init=>'N'
,p_action=>'NATIVE_JAVASCRIPT_CODE'
,p_attribute_01=>'{_esc(set_js)}'
);"""))
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_da_action(
 p_id=>wwv_flow_imp.id({da_refresh_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_event_id=>wwv_flow_imp.id({da_id})
,p_event_result=>'TRUE'
,p_action_sequence=>20
,p_execute_on_page_init=>'N'
,p_action=>'NATIVE_REFRESH'
,p_affected_elements_type=>'REGION'
,p_affected_region_id=>wwv_flow_imp.id({detail_region_id})
);"""))
        session.track_component("region", master_region_id)
        session.track_component("region", detail_region_id)
        return {
            "ok": True,
            "page_id": page_id,
            "master_region_id": master_region_id,
            "detail_region_id": detail_region_id,
            "hidden_item": full_item,
            "link_column": link_column.upper(),
            "da_id": da_id,
            "created": created,
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ── Faceted search (filter items + IR + submit-on-change DAs) ────────────────

def add_faceted_search(
    page_id: int,
    region_name: str,
    sql_query: str,
    facets: list[dict],
    sequence: int = 10,
) -> dict:
    """Left-sidebar filter items + right-side IR. Each facet → SELECT with 'All' + submit-on-change DA.

    The ``sql_query`` should use `:P{page_id}_{COLUMN}` bind variables for each facet.
    """
    if not session.import_begun:
        return {"ok": False, "error": "No import session. Call create_app first."}
    if page_id not in session.pages:
        return {"ok": False, "error": f"Page {page_id} not in session."}
    if not facets:
        return {"ok": False, "error": "At least one facet required."}

    created: list[str] = []
    try:
        filter_region_id = ids.next(f"facet_filter_{page_id}_{_esc(region_name)}")
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_plug(
 p_id=>wwv_flow_imp.id({filter_region_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_plug_name=>'Filters'
,p_region_template_options=>'#DEFAULT#:t-Form--stretchInputs:t-Form--labelsAbove'
,p_plug_template=>{REGION_TMPL_STANDARD}
,p_plug_display_sequence=>{sequence}
,p_plug_display_point=>'BODY'
,p_plug_source_type=>'NATIVE_STATIC'
,p_plug_column_width=>'300px'
);"""))
        session.regions[filter_region_id] = RegionInfo(
            region_id=filter_region_id, page_id=page_id,
            region_name="Filters", region_type="filter",
        )
        created.append("region:Filters")

        ir_region_id = ids.next(f"facet_ir_{page_id}_{_esc(region_name)}")
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_plug(
 p_id=>wwv_flow_imp.id({ir_region_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_plug_name=>'{_esc(region_name)}'
,p_region_template_options=>'#DEFAULT#'
,p_plug_template=>{REGION_TMPL_IR}
,p_plug_display_sequence=>{sequence + 10}
,p_plug_display_point=>'BODY'
,p_query_type=>'SQL'
,p_plug_source=>'{_esc(sql_query)}'
,p_plug_source_type=>'NATIVE_IR'
);"""))
        session.regions[ir_region_id] = RegionInfo(
            region_id=ir_region_id, page_id=page_id,
            region_name=region_name, region_type="NATIVE_IR",
        )
        created.append(f"region:{region_name}")

        ws_id = ids.next(f"facet_ws_{page_id}")
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_worksheet(
 p_id=>wwv_flow_imp.id({ws_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_no_data_found_message=>'No data found.'
,p_pagination_type=>'ROWS_X_TO_Y'
,p_pagination_display_pos=>'BOTTOM_RIGHT'
,p_report_list_mode=>'TABS'
,p_show_detail_link=>'N'
,p_download_formats=>'CSV:HTML:XLSX'
,p_internal_uid=>{ws_id}
);"""))

        filter_items_created: list[str] = []
        da_ids: list[int] = []

        for seq_n, facet in enumerate(facets, start=1):
            col = facet.get("column", f"COL{seq_n}").upper()
            label = facet.get("label", col.replace("_", " ").title())
            lov_sql = facet.get(
                "lov",
                f"SELECT DISTINCT {col} AS d, {col} AS r "
                f"FROM ({sql_query.split('WHERE')[0].strip()}) ORDER BY 1",
            )
            item_name = f"P{page_id}_{col}"
            item_id = ids.next(f"facet_item_{page_id}_{col.lower()}")
            db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_item(
 p_id=>wwv_flow_imp.id({item_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_flow_step_id=>{page_id}
,p_name=>'{_esc(item_name)}'
,p_item_sequence=>{seq_n * 10}
,p_item_plug_id=>wwv_flow_imp.id({filter_region_id})
,p_prompt=>'{_esc(label)}'
,p_display_as=>'{ITEM_SELECT}'
,p_label_alignment=>'RIGHT'
,p_field_template=>{LABEL_OPTIONAL}
,p_item_template_options=>'#DEFAULT#'
,p_lov=>'{_esc(lov_sql)}'
,p_lov_display_null=>'YES'
,p_lov_null_text=>'- All -'
);"""))
            session.items[item_name] = ItemInfo(
                item_id=item_id, page_id=page_id,
                item_name=item_name, item_type="select",
            )
            filter_items_created.append(item_name)
            created.append(f"item:{item_name}")

            da_id = ids.next(f"da_facet_{page_id}_{col.lower()}")
            da_act_id = ids.next(f"da_facet_act_{page_id}_{col.lower()}")
            db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_da_event(
 p_id=>wwv_flow_imp.id({da_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_name=>'Facet Filter {_esc(label)}'
,p_event_sequence=>{seq_n * 10}
,p_triggering_element_type=>'ITEM'
,p_triggering_element=>'{_esc(item_name)}'
,p_bind_type=>'bind'
,p_execution_type=>'IMMEDIATE'
,p_bind_event_type=>'change'
);"""))
            db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_da_action(
 p_id=>wwv_flow_imp.id({da_act_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_event_id=>wwv_flow_imp.id({da_id})
,p_event_result=>'TRUE'
,p_action_sequence=>10
,p_execute_on_page_init=>'N'
,p_action=>'NATIVE_SUBMIT_PAGE'
);"""))
            da_ids.append(da_id)
            created.append(f"da:Facet Filter {label}")

        session.track_component("region", filter_region_id)
        session.track_component("region", ir_region_id)
        return {
            "ok": True,
            "page_id": page_id,
            "filter_region_id": filter_region_id,
            "ir_region_id": ir_region_id,
            "filter_items": filter_items_created,
            "da_ids": da_ids,
            "created": created,
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ── Chart drilldown DA (from chart click → set item → refresh IR) ────────────

def add_chart_drilldown(
    page_id: int,
    chart_region_name: str,
    target_item_name: str,
    filter_column: str,
    target_region_name: str,
    sequence: int = 10,
) -> dict:
    """DA that captures a JET chart click label → sets a hidden item → refreshes the target IR.

    The detail IR's SQL must reference the hidden item as a bind variable in WHERE.
    """
    if not session.import_begun:
        return {"ok": False, "error": "No import session. Call create_app first."}
    if page_id not in session.pages:
        return {"ok": False, "error": f"Page {page_id} not in session."}

    chart_region_id = None
    detail_region_id = None
    for reg in session.regions.values():
        if reg.page_id == page_id and reg.region_name == chart_region_name:
            chart_region_id = reg.region_id
        if reg.page_id == page_id and reg.region_name == target_region_name:
            detail_region_id = reg.region_id

    prefix = f"P{page_id}_"
    full_item = target_item_name.upper() if target_item_name.upper().startswith(prefix) else f"{prefix}{target_item_name.upper()}"

    try:
        if full_item not in session.items and chart_region_id is not None:
            hidden_item_id = ids.next(f"item_{page_id}_{full_item.lower()}")
            db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_item(
 p_id=>wwv_flow_imp.id({hidden_item_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_flow_step_id=>{page_id}
,p_name=>'{_esc(full_item)}'
,p_item_sequence=>5
,p_item_plug_id=>wwv_flow_imp.id({chart_region_id})
,p_display_as=>'{ITEM_HIDDEN}'
,p_label_alignment=>'RIGHT'
,p_field_template=>{LABEL_OPTIONAL}
,p_item_template_options=>'#DEFAULT#'
);"""))
            session.items[full_item] = ItemInfo(
                item_id=hidden_item_id, page_id=page_id,
                item_name=full_item, item_type="hidden",
            )

        da_id = ids.next(f"da_drilldown_{page_id}_{_esc(chart_region_name)}")
        da_js_id = ids.next(f"da_drilldown_js_{page_id}")
        da_refresh_id = ids.next(f"da_drilldown_ref_{page_id}")

        trigger_lines = ""
        if chart_region_id is not None:
            trigger_lines = (
                f",p_triggering_element_type=>'REGION'"
                f"\n,p_triggering_region_id=>wwv_flow_imp.id({chart_region_id})"
            )

        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_da_event(
 p_id=>wwv_flow_imp.id({da_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_name=>'Drilldown {_esc(chart_region_name)} by {_esc(filter_column)}'
,p_event_sequence=>{sequence}
{trigger_lines}
,p_bind_type=>'bind'
,p_execution_type=>'IMMEDIATE'
,p_bind_event_type=>'custom'
,p_bind_event_type_custom=>'apexchartsclick'
);"""))

        drilldown_js = (
            f"var label = (this.data && this.data.groupLabel) ? this.data.groupLabel : "
            f"(this.data && this.data.label ? this.data.label : '');"
            f"apex.item('{full_item}').setValue(label);"
        )
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_da_action(
 p_id=>wwv_flow_imp.id({da_js_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_event_id=>wwv_flow_imp.id({da_id})
,p_event_result=>'TRUE'
,p_action_sequence=>10
,p_execute_on_page_init=>'N'
,p_action=>'NATIVE_JAVASCRIPT_CODE'
,p_attribute_01=>'{_esc(drilldown_js)}'
);"""))

        if detail_region_id is not None:
            refresh_attr = (
                f",p_affected_elements_type=>'REGION'"
                f"\n,p_affected_region_id=>wwv_flow_imp.id({detail_region_id})"
            )
        else:
            refresh_attr = (
                f",p_affected_elements_type=>'JQUERY_SELECTOR'"
                f"\n,p_affected_elements=>'[data-region-id=\"{_esc(target_region_name)}\"]'"
            )
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_da_action(
 p_id=>wwv_flow_imp.id({da_refresh_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_event_id=>wwv_flow_imp.id({da_id})
,p_event_result=>'TRUE'
,p_action_sequence=>20
,p_execute_on_page_init=>'N'
,p_action=>'NATIVE_REFRESH'
{refresh_attr}
);"""))

        return {
            "ok": True,
            "page_id": page_id,
            "da_id": da_id,
            "chart_region_name": chart_region_name,
            "target_item": full_item,
            "target_region": target_region_name,
            "filter_column": filter_column,
            "note": (
                f"The detail IR SQL must reference :{full_item} in its WHERE clause. "
                "Fires on custom event 'apexchartsclick'."
            ),
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ── File upload item + MERGE-to-BLOB process ─────────────────────────────────

def add_file_upload(
    page_id: int,
    region_name: str,
    item_name: str,
    label: str,
    table_name: str,
    pk_item: str,
    blob_col: str,
    filename_col: str,
    mimetype_col: str,
    sequence: int = 10,
) -> dict:
    """FILE_BROWSE item + after-submit process that MERGEs the uploaded BLOB into table_name.

    MERGE joins on ``table_name.ID = :pk_item``. If your PK column is not ``ID``, edit
    the generated process source after creation.
    """
    if not session.import_begun:
        return {"ok": False, "error": "No import session. Call create_app first."}
    if page_id not in session.pages:
        return {"ok": False, "error": f"Page {page_id} not in session."}

    region_id = None
    for reg in session.regions.values():
        if reg.page_id == page_id and reg.region_name == region_name:
            region_id = reg.region_id
            break
    if region_id is None:
        return {"ok": False, "error": f"Region '{region_name}' not found on page {page_id}."}

    prefix = f"P{page_id}_"
    full_item = item_name.upper() if item_name.upper().startswith(prefix) else f"{prefix}{item_name.upper()}"
    full_pk = pk_item.upper() if pk_item.upper().startswith(prefix) else f"{prefix}{pk_item.upper()}"
    upper_table = table_name.upper()
    upper_blob = blob_col.upper()
    upper_fname = filename_col.upper()
    upper_mime = mimetype_col.upper()
    created: list[str] = []

    try:
        item_id = ids.next(f"fb_item_{page_id}_{full_item.lower()}")
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_item(
 p_id=>wwv_flow_imp.id({item_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_flow_step_id=>{page_id}
,p_name=>'{_esc(full_item)}'
,p_item_sequence=>{sequence}
,p_item_plug_id=>wwv_flow_imp.id({region_id})
,p_prompt=>'{_esc(label)}'
,p_display_as=>'NATIVE_FILE_BROWSE'
,p_label_alignment=>'RIGHT'
,p_field_template=>{LABEL_OPTIONAL}
,p_item_template_options=>'#DEFAULT#'
,p_attribute_01=>'APEX_APPLICATION_TEMP_FILES'
,p_attribute_02=>'attachment'
);"""))
        session.items[full_item] = ItemInfo(
            item_id=item_id, page_id=page_id,
            item_name=full_item, item_type="file_browse",
        )
        created.append(f"item:{full_item}")

        process_name = f"Upload File {item_name.upper()}"
        upload_plsql = (
            "DECLARE\n"
            f"  v_pk VARCHAR2(4000) := :{full_pk};\n"
            "BEGIN\n"
            f"  IF :{full_item} IS NOT NULL AND v_pk IS NOT NULL THEN\n"
            f"    MERGE INTO {upper_table} tgt\n"
            "    USING (\n"
            "      SELECT f.blob_content AS blob_content,\n"
            "             f.filename AS filename,\n"
            "             f.mime_type AS mime_type\n"
            "        FROM apex_application_temp_files f\n"
            f"       WHERE f.name = :{full_item}\n"
            "         AND rownum = 1\n"
            "    ) src ON (tgt.ID = v_pk)\n"
            "    WHEN MATCHED THEN\n"
            f"      UPDATE SET tgt.{upper_blob}=src.blob_content,"
            f" tgt.{upper_fname}=src.filename, tgt.{upper_mime}=src.mime_type\n"
            "    WHEN NOT MATCHED THEN\n"
            f"      INSERT (ID, {upper_blob}, {upper_fname}, {upper_mime})\n"
            f"      VALUES (v_pk, src.blob_content, src.filename, src.mime_type);\n"
            "    COMMIT;\n  END IF;\nEND;"
        )

        proc_id = ids.next(f"proc_upload_{page_id}_{_esc(item_name)}")
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_process(
 p_id=>wwv_flow_imp.id({proc_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_flow_step_id=>{page_id}
,p_process_sequence=>{sequence}
,p_process_point=>'AFTER_SUBMIT'
,p_process_type=>'{PROC_PLSQL}'
,p_process_name=>'{_esc(process_name)}'
,p_process_sql_clob=>{_sql_to_varchar2(upload_plsql)}
,p_process_clob_language=>'PLSQL'
,p_error_display_location=>'INLINE_IN_NOTIFICATION'
,p_process_success_message=>'File uploaded successfully.'
);"""))
        created.append(f"process:{process_name}")

        return {
            "ok": True,
            "page_id": page_id,
            "item_name": full_item,
            "pk_item": full_pk,
            "process_name": process_name,
            "table_name": upper_table,
            "blob_col": upper_blob,
            "filename_col": upper_fname,
            "mimetype_col": upper_mime,
            "created": created,
            "note": (
                f"The MERGE assumes the PK column is named 'ID'. "
                "If your PK differs, edit the generated process source."
            ),
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}
