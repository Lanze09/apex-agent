"""Write-path tools ported from external apex-mcp (MIT).

All tools in this module mutate APEX metadata via ``wwv_flow_imp_*`` APIs. They
are pure-Python functions; the MCP surface wraps each one with
:func:`apex_mcp.protocol.protocol_write` which:

* Enforces ``dry_run=True`` as the default.
* Routes all ``db_apex.plsql(...)`` calls into the dry-run log when
  ``dry_run=True``, so nothing hits the database.
* Returns a uniform ``{ok, dry_run, plsql_log?, result}`` shape.

Nothing in this module checks for Working-Copy targets — that remains Claude's
responsibility per [WORKSPACE_CHANGE_PROTOCOL.md](../../claude-config/WORKSPACE_CHANGE_PROTOCOL.md) §3.2.
"""
from __future__ import annotations

import os
from typing import Optional

from .db import db_apex
from .ids import ids
from .session import (
    session,
    PageInfo,
    RegionInfo,
    ItemInfo,
    ProcessInfo,
    LovInfo,
    AuthSchemeInfo,
    DynamicActionInfo,
)
from .templates import (
    PAGE_TMPL_STANDARD, PAGE_TMPL_LOGIN, PAGE_TMPL_DIALOG,
    THEME_STYLE_ID, CHECKSUM_SALT, APEX_VERSION_DATE, APEX_RELEASE, APEX_COMPAT_MODE,
    LIST_TMPL_SIDE_NAV, LIST_TMPL_NAVBAR,
    BTN_TMPL_TEXT, BTN_TMPL_ICON,
    REGION_TMPL_STANDARD, REGION_TMPL_IR, REGION_TMPL_BUTTONS,
    REPORT_TMPL_VALUE_ATTR,
    LABEL_OPTIONAL, LABEL_REQUIRED,
    ITEM_TEXT, ITEM_NUMBER, ITEM_DATE, ITEM_SELECT, ITEM_HIDDEN, ITEM_TEXTAREA,
    ITEM_YES_NO, ITEM_PASSWORD, ITEM_DISPLAY, ITEM_CHECKBOX, ITEM_RADIO,
    ITEM_RICH_TEXT, ITEM_COLOR_PICKER, ITEM_STAR_RATING, ITEM_RANGE_SLIDER, ITEM_QR_CODE,
    REGION_IR, REGION_FORM, REGION_STATIC, REGION_PLSQL, REGION_CHART,
    REGION_CARDS, REGION_LIST, REGION_TREE, REGION_MAP,
    BTN_ACTION_SUBMIT, BTN_ACTION_REDIRECT, BTN_ACTION_DEFINED,
    PROC_DML, PROC_PLSQL,
)
from .utils import _esc, _blk, _sql_to_varchar2
from .validators import validate_app_id, validate_page_id


def _workspace_id() -> Optional[int]:
    v = os.getenv("APEX_WORKSPACE_ID")
    return int(v) if v and v.isdigit() else None


def _apex_schema() -> str:
    return os.getenv("APEX_SCHEMA", "") or os.getenv("DB_APEX_USER", "").split("[")[-1].rstrip("]")


def _find_region_id(page_id: int, region_name: str) -> Optional[int]:
    for reg in session.regions.values():
        if reg.page_id == page_id and reg.region_name == region_name:
            return reg.region_id
    return None


def _ensure_item_prefix(item_name: str, page_id: int) -> str:
    expected = f"P{page_id}_"
    if not item_name.upper().startswith(expected.upper()):
        return f"{expected}{item_name}"
    return item_name


def _auth_required_role_expr(auth_scheme: Optional[str]) -> Optional[str]:
    """Render the PL/SQL expression for p_required_role from a scheme name.

    APEX's p_required_role parameter wants the authorization scheme's numeric
    ID, not its name. If the session has the name preloaded (e.g. via
    attach_app), return the numeric literal. Otherwise fall back to a quoted
    name string — which works only for create_app flows where the scheme was
    created in-session via add_auth_scheme.

    Returns None when no auth scheme was requested.
    """
    if not auth_scheme:
        return None
    info = session.auth_schemes.get(auth_scheme)
    if info and info.scheme_id:
        return str(info.scheme_id)
    return f"'{_esc(auth_scheme)}'"


# ─────────────────────────────────────────────────────────────────────────────
# App lifecycle
# ─────────────────────────────────────────────────────────────────────────────


def create_app(
    app_id: int,
    app_name: str,
    app_alias: Optional[str] = None,
    login_page: int = 101,
    home_page: int = 1,
    schema: Optional[str] = None,
    language: str = "en",
    date_format: str = "DD/MM/YYYY",
    auth_type: str = "NATIVE_APEX_ACCOUNTS",
    theme_style: str = "REDWOOD_LIGHT",
) -> dict:
    """Create a new APEX application (flow + UT42 theme + auth + nav menu + nav bar)."""
    validate_app_id(app_id)
    effective_schema = schema or _apex_schema()
    effective_ws_id = _workspace_id()
    if not effective_ws_id:
        return {"ok": False, "error": "APEX_WORKSPACE_ID env var not set."}

    alias = app_alias or app_name.upper().replace(" ", "-")
    log: list[str] = []

    session.reset()
    ids.reset()

    ID_AUTH = ids.next("auth")
    ID_UI = ids.next("ui")
    ID_THEME = ids.next("theme")
    ID_NAV_MENU = ids.next("nav_menu")
    ID_NAV_BAR = ids.next("nav_bar")
    ID_NAV_BAR_USER = ids.next("nav_bar_user")
    ID_NAV_BAR_LOGOUT = ids.next("nav_bar_logout")

    theme_style_map = {
        "REDWOOD_LIGHT": THEME_STYLE_ID,
        "VITA":          "3354259454235268394",
        "VITA_SLATE":    "2578598055068865363",
        "VITA_DARK":     "2578621213771425854",
        "SUMMIT":        "7030604500012966363",
    }
    effective_theme_style = theme_style_map.get(theme_style.upper(), THEME_STYLE_ID)

    try:
        db_apex.plsql(_blk(f"""
wwv_flow_imp.import_begin (
 p_version_yyyy_mm_dd=>'{APEX_VERSION_DATE}'
,p_release=>'{APEX_RELEASE}'
,p_default_workspace_id=>{effective_ws_id}
,p_default_application_id=>{app_id}
,p_default_id_offset=>0
,p_default_owner=>'{effective_schema}'
);"""))
        log.append("import_begin: OK")

        try:
            db_apex.plsql(_blk(
                "begin wwv_flow_imp.remove_flow(wwv_flow.g_flow_id); "
                "exception when others then null; end;"
            ))
            log.append("remove_flow: OK (or no prior app)")
        except Exception:
            log.append("remove_flow: skipped")

        db_apex.plsql(_blk(f"""
wwv_imp_workspace.create_flow(
 p_id=>wwv_flow.g_flow_id
,p_owner=>nvl(wwv_flow_application_install.get_schema,'{effective_schema}')
,p_name=>nvl(wwv_flow_application_install.get_application_name,'{_esc(app_name)}')
,p_alias=>nvl(wwv_flow_application_install.get_application_alias,'{alias}')
,p_page_view_logging=>'YES'
,p_page_protection_enabled_y_n=>'Y'
,p_checksum_salt=>'{CHECKSUM_SALT}'
,p_bookmark_checksum_function=>'SH512'
,p_max_session_length_sec=>28800
,p_max_session_idle_sec=>3600
,p_compatibility_mode=>'{APEX_COMPAT_MODE}'
,p_flow_language=>'{language}'
,p_flow_language_derived_from=>'FLOW_PRIMARY_LANGUAGE'
,p_allow_feedback_yn=>'N'
,p_date_format=>'{date_format}'
,p_timestamp_format=>'{date_format} HH24:MI'
,p_timestamp_tz_format=>'DS'
,p_flow_image_prefix => nvl(wwv_flow_application_install.get_image_prefix,'')
,p_authentication_id=>wwv_flow_imp.id({ID_AUTH})
,p_application_tab_set=>0
,p_logo_type=>'T'
,p_logo_text=>'{_esc(app_name)}'
,p_public_user=>'APEX_PUBLIC_USER'
,p_proxy_server=>nvl(wwv_flow_application_install.get_proxy,'')
,p_no_proxy_domains=>nvl(wwv_flow_application_install.get_no_proxy_domains,'')
,p_flow_version=>'{APEX_COMPAT_MODE}.0'
,p_flow_status=>'AVAILABLE_W_EDIT_LINK'
,p_flow_unavailable_text=>'System temporarily unavailable.'
,p_exact_substitutions_only=>'Y'
,p_browser_cache=>'N'
,p_browser_frame=>'S'
,p_deep_linking=>'Y'
,p_rejoin_existing_sessions=>'N'
,p_csv_encoding=>'Y'
,p_auto_time_zone=>'N'
,p_substitution_string_01=>'APP_NAME'
,p_substitution_value_01=>'{_esc(app_name)}'
,p_file_prefix => nvl(wwv_flow_application_install.get_static_app_file_prefix,'')
,p_files_version=>1
,p_version_scn=>1
,p_print_server_type=>'INSTANCE'
,p_file_storage=>'DB'
,p_is_pwa=>'N'
);"""))
        log.append("create_flow: OK")

        db_apex.plsql(_blk(f"""
wwv_flow_imp_shared.create_theme(
 p_id=>wwv_flow_imp.id({ID_THEME})
,p_theme_id=>42
,p_theme_name=>'Universal Theme'
,p_theme_internal_name=>'UNIVERSAL_THEME'
,p_version_identifier=>'{APEX_COMPAT_MODE}'
,p_navigation_type=>'L'
,p_nav_bar_type=>'LIST'
,p_reference_id=>4072363937200175119
,p_is_locked=>false
,p_current_theme_style_id=>{effective_theme_style}
,p_default_page_template=>{PAGE_TMPL_STANDARD}
,p_default_dialog_template=>{PAGE_TMPL_DIALOG}
,p_error_template=>{PAGE_TMPL_LOGIN}
,p_printer_friendly_template=>{PAGE_TMPL_STANDARD}
,p_login_template=>{PAGE_TMPL_LOGIN}
,p_default_button_template=>{BTN_TMPL_TEXT}
,p_default_region_template=>{REGION_TMPL_STANDARD}
,p_default_chart_template=>{REGION_TMPL_STANDARD}
,p_default_form_template=>{REGION_TMPL_STANDARD}
,p_default_reportr_template=>{REGION_TMPL_STANDARD}
,p_default_tabform_template=>{REGION_TMPL_STANDARD}
,p_default_wizard_template=>{REGION_TMPL_STANDARD}
,p_default_menur_template=>2531463326621247859
,p_default_listr_template=>{REGION_TMPL_STANDARD}
,p_default_irr_template=>{REGION_TMPL_IR}
,p_default_report_template=>{REPORT_TMPL_VALUE_ATTR}
,p_default_label_template=>{LABEL_OPTIONAL}
,p_default_menu_template=>4072363345357175094
,p_default_calendar_template=>4072363550766175095
,p_default_list_template=>4072361143931175087
,p_default_nav_list_template=>2526754704087354841
,p_default_top_nav_list_temp=>2526754704087354841
,p_default_side_nav_list_temp=>{LIST_TMPL_SIDE_NAV}
,p_default_nav_list_position=>'SIDE'
,p_default_dialogbtnr_template=>{REGION_TMPL_BUTTONS}
,p_default_dialogr_template=>4501440665235496320
,p_default_option_label=>{LABEL_OPTIONAL}
,p_default_required_label=>{LABEL_REQUIRED}
,p_default_navbar_list_template=>{LIST_TMPL_NAVBAR}
,p_file_prefix => nvl(wwv_flow_application_install.get_static_theme_file_prefix(42),'#APEX_FILES#themes/theme_42/{APEX_COMPAT_MODE}/')
,p_files_version=>64
,p_icon_library=>'FONTAPEX'
,p_javascript_file_urls=>wwv_flow_string.join(wwv_flow_t_varchar2(
'#APEX_FILES#libraries/apex/#MIN_DIRECTORY#widget.stickyWidget#MIN#.js?v=#APEX_VERSION#'
,'#THEME_FILES#js/theme42#MIN#.js?v=#APEX_VERSION#'))
,p_css_file_urls=>'#THEME_FILES#css/Core#MIN#.css?v=#APEX_VERSION#'
);"""))
        log.append("create_theme: OK")

        db_apex.plsql(_blk(f"""
wwv_flow_imp_shared.create_authentication(
 p_id=>wwv_flow_imp.id({ID_AUTH})
,p_name=>'App Authentication'
,p_scheme_type=>'{auth_type}'
,p_invalid_session_type=>'LOGIN'
,p_use_secure_cookie_yn=>'N'
,p_ras_mode=>0
,p_version_scn=>1
);"""))
        log.append("create_authentication: OK")

        db_apex.plsql(_blk(f"""
wwv_flow_imp_shared.create_list(
 p_id=>wwv_flow_imp.id({ID_NAV_MENU})
,p_name=>'Navigation Menu'
,p_list_status=>'PUBLIC'
,p_version_scn=>1
);"""))
        log.append("create_list(nav_menu): OK")

        db_apex.plsql(_blk(f"""
wwv_flow_imp_shared.create_list(
 p_id=>wwv_flow_imp.id({ID_NAV_BAR})
,p_name=>'Navigation Bar'
,p_list_status=>'PUBLIC'
,p_version_scn=>1
);"""))
        db_apex.plsql(_blk(f"""
wwv_flow_imp_shared.create_list_item(
 p_id=>wwv_flow_imp.id({ID_NAV_BAR_USER})
,p_list_id=>wwv_flow_imp.id({ID_NAV_BAR})
,p_list_item_display_sequence=>10
,p_list_item_link_text=>'&APP_USER.'
,p_list_item_link_target=>'#'
,p_list_item_icon=>'fa-user'
,p_list_item_current_type=>'NEVER'
);"""))
        db_apex.plsql(_blk(f"""
wwv_flow_imp_shared.create_list_item(
 p_id=>wwv_flow_imp.id({ID_NAV_BAR_LOGOUT})
,p_list_id=>wwv_flow_imp.id({ID_NAV_BAR})
,p_list_item_display_sequence=>20
,p_list_item_link_text=>'Logout'
,p_list_item_link_target=>'&LOGOUT_URL.'
,p_list_item_icon=>'fa-sign-out'
,p_parent_list_item_id=>wwv_flow_imp.id({ID_NAV_BAR_USER})
,p_list_item_current_type=>'NEVER'
);"""))
        log.append("create_list(nav_bar): OK")

        db_apex.plsql(_blk(f"""
wwv_flow_imp_shared.create_user_interface(
 p_id=>wwv_flow_imp.id({ID_UI})
,p_theme_id=>42
,p_home_url=>'f?p=&APP_ID.:{home_page}:&APP_SESSION.::&DEBUG.:::'
,p_login_url=>'f?p=&APP_ID.:{login_page}:&APP_SESSION.::&DEBUG.:::'
,p_theme_style_by_user_pref=>false
,p_built_with_love=>false
,p_navigation_list_id=>wwv_flow_imp.id({ID_NAV_MENU})
,p_navigation_list_position=>'SIDE'
,p_navigation_list_template_id=>{LIST_TMPL_SIDE_NAV}
,p_nav_list_template_options=>'#DEFAULT#:js-defaultCollapsed:js-navCollapsed--hidden:t-TreeNav--styleA'
,p_nav_bar_type=>'LIST'
,p_nav_bar_list_id=>wwv_flow_imp.id({ID_NAV_BAR})
,p_nav_bar_list_template_id=>{LIST_TMPL_NAVBAR}
,p_nav_bar_template_options=>'#DEFAULT#'
);"""))
        log.append("create_user_interface: OK")

        session.app_id = app_id
        session.app_name = app_name
        session.workspace_id = effective_ws_id
        session.import_begun = True

        result = {
            "ok": True,
            "app_id": app_id,
            "app_name": app_name,
            "home_page": home_page,
            "log": log,
            "next_step": "Add pages with add_page, components with add_region/add_item/..., then finalize_app.",
        }
        if home_page not in session.pages:
            result["warning"] = (
                f"home_page={home_page} is not yet registered. Call add_page({home_page}, ...) before finalize_app, "
                "otherwise APEX redirects to a non-existent page (HTTP 404)."
            )
        return result
    except Exception as e:
        try:
            db_apex.plsql("begin wwv_flow_imp.import_end(p_auto_install_sup_obj=>false); end;")
        except Exception:
            pass
        session.reset()
        ids.reset()
        return {"ok": False, "error": str(e), "log": log, "cleanup": "session reset"}


def finalize_app() -> dict:
    """Commit the current import session via ``wwv_flow_imp.import_end`` + COMMIT."""
    if not session.import_begun:
        return {"ok": False, "error": "No import session active. Call create_app first."}
    if session.import_ended:
        return {"ok": False, "error": "Import already finalized. Start a new session with create_app."}
    try:
        db_apex.plsql(
            "begin wwv_flow_imp.import_end(p_auto_install_sup_obj=>nvl("
            "wwv_flow_application_install.get_auto_install_sup_obj,false)); end;"
        )
        session.import_ended = True
        return {
            "ok": True,
            "app_id": session.app_id,
            "apex_url": f"f?p={session.app_id}",
            "summary": session.summary(),
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


def attach_app(application_id: int) -> dict:
    """Attach to an existing APEX app so add_*/generate_* tools can mutate it.

    Unlike create_app, this does NOT recreate flow/theme/auth — it only calls
    wwv_flow_imp.import_begin with the existing app's workspace + id_offset=0,
    so subsequent wwv_flow_imp_page.* calls target that app. Session state is
    populated with existing pages/auth schemes to prevent id_offset collisions.

    Typical flow:
      attach_app(135) -> add_page(136, ...) or generate_analytics_page(136, ...) ->
      finalize_app().

    Any UI-level write still requires a Working Copy target — see
    [WORKSPACE_CHANGE_PROTOCOL.md](../../claude-config/WORKSPACE_CHANGE_PROTOCOL.md) §3.2.
    """
    validate_app_id(application_id)

    rows = db_apex.execute_query(
        """SELECT application_id, application_name, workspace, workspace_id, owner
             FROM apex_applications
            WHERE application_id = :app_id""",
        {"app_id": application_id},
    )
    if not rows:
        return {"ok": False, "error": f"Application {application_id} not found."}
    app_row = rows[0]
    ws_id = app_row["workspace_id"]
    owner = app_row["owner"]

    session.reset()
    ids.reset()

    try:
        db_apex.plsql(_blk(f"""
wwv_flow_imp.import_begin (
 p_version_yyyy_mm_dd=>'{APEX_VERSION_DATE}'
,p_release=>'{APEX_RELEASE}'
,p_default_workspace_id=>{ws_id}
,p_default_application_id=>{application_id}
,p_default_id_offset=>0
,p_default_owner=>'{owner}'
);"""))
    except Exception as e:
        session.reset()
        ids.reset()
        return {"ok": False, "error": f"import_begin failed: {e}"}

    session.app_id = application_id
    session.app_name = app_row["application_name"]
    session.workspace_id = ws_id
    session.import_begun = True

    pages = db_apex.execute_query(
        """SELECT page_id, page_name, page_mode
             FROM apex_application_pages
            WHERE application_id = :app_id""",
        {"app_id": application_id},
    )
    for p in pages:
        session.pages[p["page_id"]] = PageInfo(
            page_id=p["page_id"],
            page_name=p["page_name"] or "",
            page_type=(p["page_mode"] or "").lower() or "blank",
        )

    auth_rows: list[dict] = []
    try:
        auth_rows = db_apex.execute_query(
            """SELECT authorization_scheme_name, authorization_scheme_id
                 FROM apex_application_authorization
                WHERE application_id = :app_id""",
            {"app_id": application_id},
        )
        for a in auth_rows:
            name = a["authorization_scheme_name"]
            sid = int(a["authorization_scheme_id"] or 0)
            session.auth_schemes[name] = AuthSchemeInfo(scheme_id=sid, scheme_name=name)
    except Exception:
        pass  # non-critical — auth scheme preload is nice-to-have

    # Last updated: 2026-04-27 — also preload regions/items/buttons so that
    # tools like add_item, add_button, bulk_add_items, add_file_upload (which
    # look up an existing region/item by name from session.regions/items)
    # work against existing pages on a Working Copy. Previously they only
    # found components created in the same session, breaking the
    # "attach + add component to existing page" workflow on real apps.
    region_rows: list[dict] = []
    item_rows: list[dict] = []
    button_rows: list[dict] = []
    try:
        region_rows = db_apex.execute_query(
            """SELECT region_id, page_id, region_name, source_type
                 FROM apex_application_page_regions
                WHERE application_id = :app_id""",
            {"app_id": application_id},
        )
        for r in region_rows:
            rid = int(r["region_id"] or 0)
            session.regions[rid] = RegionInfo(
                region_id=rid,
                page_id=int(r["page_id"] or 0),
                region_name=r["region_name"] or "",
                region_type=(r["source_type"] or "").lower() or "static",
            )
    except Exception:
        pass

    try:
        item_rows = db_apex.execute_query(
            """SELECT item_id, page_id, item_name, display_as
                 FROM apex_application_page_items
                WHERE application_id = :app_id""",
            {"app_id": application_id},
        )
        for it in item_rows:
            nm = it["item_name"] or ""
            session.items[nm] = ItemInfo(
                item_id=int(it["item_id"] or 0),
                page_id=int(it["page_id"] or 0),
                item_name=nm,
                item_type=(it["display_as"] or "").lower() or "text",
            )
    except Exception:
        pass

    try:
        button_rows = db_apex.execute_query(
            """SELECT button_id, page_id, button_name
                 FROM apex_application_page_buttons
                WHERE application_id = :app_id""",
            {"app_id": application_id},
        )
        for b in button_rows:
            key = f"{int(b['page_id'] or 0)}:{b['button_name'] or ''}"
            session.buttons[key] = int(b["button_id"] or 0)
    except Exception:
        pass

    return {
        "ok": True,
        "app_id": application_id,
        "app_name": app_row["application_name"],
        "workspace_id": ws_id,
        "existing_pages": len(pages),
        "existing_regions": len(region_rows),
        "existing_items": len(item_rows),
        "existing_buttons": len(button_rows),
        "existing_auth_schemes": len(auth_rows),
        "note": "Attached. Call add_page / generate_* next, then finalize_app to commit.",
    }


def delete_app(app_id: int) -> dict:
    """Permanently delete an APEX application."""
    effective_ws_id = _workspace_id()
    effective_schema = _apex_schema()
    if not effective_ws_id:
        return {"ok": False, "error": "APEX_WORKSPACE_ID env var not set."}
    try:
        db_apex.plsql(_blk(f"""
  wwv_flow_imp.import_begin (
   p_version_yyyy_mm_dd=>'{APEX_VERSION_DATE}'
  ,p_release=>'{APEX_RELEASE}'
  ,p_default_workspace_id=>{effective_ws_id}
  ,p_default_application_id=>{app_id}
  ,p_default_id_offset=>0
  ,p_default_owner=>'{effective_schema}'
  );"""))
        db_apex.plsql(_blk(
            "begin wwv_flow_imp.remove_flow(wwv_flow.g_flow_id); "
            "exception when others then null; end;"
        ))
        db_apex.plsql("begin wwv_flow_imp.import_end(p_auto_install_sup_obj=>false); end;")
        if session.app_id == app_id:
            session.reset()
        return {"ok": True, "app_id": app_id, "message": f"Application {app_id} deleted."}
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ─────────────────────────────────────────────────────────────────────────────
# Pages
# ─────────────────────────────────────────────────────────────────────────────


def add_page(
    page_id: int,
    page_name: str,
    page_type: str = "blank",
    auth_scheme: Optional[str] = None,
    help_text: str = "",
) -> dict:
    """Add a page to the current APEX application."""
    validate_page_id(page_id)
    if not session.import_begun:
        return {"ok": False, "error": "No import session. Call create_app first."}
    if page_id in session.pages:
        existing = session.pages[page_id]
        return {
            "ok": False,
            "error": f"Page {page_id} already exists ('{existing.page_name}').",
        }

    page_alias = page_name.upper().replace(" ", "-")
    page_type_lower = page_type.lower()

    required_role_expr = _auth_required_role_expr(auth_scheme)
    if required_role_expr:
        auth_line = (
            f",p_page_is_public_y_n=>'N'\n"
            f",p_protection_level=>'C'\n,p_required_role=>{required_role_expr}"
        )
    else:
        auth_line = ",p_page_is_public_y_n=>'Y'\n,p_protection_level=>'C'"

    help_line = f",p_help_text=>'{_esc(help_text)}'" if help_text else ""
    mode_line = ",p_page_mode=>'MODAL'" if page_type_lower == "modal" else ""
    step_tmpl_line = f",p_step_template=>{PAGE_TMPL_LOGIN}" if page_type_lower == "login" else ""

    try:
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page(
 p_id=>{page_id}
,p_name=>'{_esc(page_name)}'
,p_alias=>'{_esc(page_alias)}'
,p_step_title=>'{_esc(page_name)}'
,p_autocomplete_on_off=>'OFF'
{mode_line}{step_tmpl_line}
,p_page_template_options=>'#DEFAULT#'
{auth_line}{help_line}
);"""))

        if page_type_lower == "global" or page_id == 0:
            region_id = ids.next(f"page_{page_id}_global_region")
            db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_plug(
 p_id=>wwv_flow_imp.id({region_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_plug_name=>'Global Page'
,p_region_template_options=>'#DEFAULT#'
,p_plug_template=>{REGION_TMPL_STANDARD}
,p_plug_display_sequence=>10
,p_plug_display_point=>'BODY'
);"""))

        session.pages[page_id] = PageInfo(
            page_id=page_id, page_name=page_name, page_type=page_type_lower
        )
        session.track_component("page", page_id)
        return {
            "ok": True,
            "page_id": page_id,
            "page_name": page_name,
            "page_type": page_type_lower,
            "auth_scheme": auth_scheme,
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ─────────────────────────────────────────────────────────────────────────────
# Components (region, item, button, process, dynamic action)
# ─────────────────────────────────────────────────────────────────────────────


def add_region(
    page_id: int,
    region_name: str,
    region_type: str = "static",
    sequence: int = 10,
    source_sql: str = "",
    static_content: str = "",
    template: Optional[str] = None,
    grid_column: str = "BODY",
    download_formats: str = "CSV:HTML:XLSX:PDF",
) -> dict:
    """Add a region (static / IR / form / chart / plsql / cards / list / tree / map) to a page."""
    if not session.import_begun:
        return {"ok": False, "error": "No import session. Call create_app first."}

    region_type_lower = region_type.lower()
    type_map = {
        "static": (REGION_STATIC, REGION_TMPL_STANDARD),
        "html":   (REGION_STATIC, REGION_TMPL_STANDARD),
        "ir":     (REGION_IR,     REGION_TMPL_IR),
        "form":   (REGION_FORM,   REGION_TMPL_STANDARD),
        "chart":  (REGION_CHART,  REGION_TMPL_STANDARD),
        "plsql":  (REGION_PLSQL,  REGION_TMPL_STANDARD),
        "cards":  (REGION_CARDS,  REGION_TMPL_STANDARD),
        "list":   (REGION_LIST,   REGION_TMPL_STANDARD),
        "tree":   (REGION_TREE,   REGION_TMPL_STANDARD),
        "map":    (REGION_MAP,    REGION_TMPL_STANDARD),
    }
    apex_region_type, default_tmpl = type_map.get(region_type_lower, (REGION_STATIC, REGION_TMPL_STANDARD))

    tmpl_id = default_tmpl
    if template:
        try:
            tmpl_id = int(template)
        except ValueError:
            pass

    region_id = ids.next(f"region_{page_id}_{_esc(region_name)}")

    source_line = ""
    if region_type_lower in ("static", "html") and static_content:
        source_line = f",p_plug_source=>'{_esc(static_content)}'"
    elif region_type_lower in ("ir", "plsql", "chart") and source_sql:
        source_line = f",p_plug_source=>'{_esc(source_sql)}'"

    plug_tmpl_line = f",p_plug_template=>{tmpl_id}" if tmpl_id else ""

    try:
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_plug(
 p_id=>wwv_flow_imp.id({region_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_plug_name=>'{_esc(region_name)}'
,p_region_template_options=>'#DEFAULT#'
{plug_tmpl_line}
,p_plug_display_sequence=>{sequence}
,p_plug_display_point=>'{grid_column}'
,p_plug_source_type=>'{apex_region_type}'
{source_line}
);"""))

        if region_type_lower == "ir" and source_sql:
            ws_id = ids.next(f"worksheet_{page_id}_{region_id}")
            db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_worksheet(
 p_id=>wwv_flow_imp.id({ws_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_max_row_count_message=>'The maximum row count for this report is #MAX_ROW_COUNT# rows. Please apply a filter to reduce the number of records.'
,p_no_data_found_message=>'No data found.'
,p_pagination_type=>'ROWS_X_TO_Y'
,p_pagination_display_pos=>'BOTTOM_RIGHT'
,p_report_list_mode=>'TABS'
,p_lazy_loading=>false
,p_show_detail_link=>'N'
,p_show_notify=>'Y'
,p_download_formats=>'{_esc(download_formats)}'
,p_enable_mail_download=>'Y'
,p_internal_uid=>{ws_id}
);"""))

        session.regions[region_id] = RegionInfo(
            region_id=region_id, page_id=page_id,
            region_name=region_name, region_type=region_type_lower,
        )
        session.track_component("region", region_id)
        return {
            "ok": True,
            "region_id": region_id,
            "page_id": page_id,
            "region_name": region_name,
            "region_type": region_type_lower,
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


def add_item(
    page_id: int,
    region_name: str,
    item_name: str,
    item_type: str = "text",
    label: str = "",
    sequence: int = 10,
    source_column: str = "",
    lov_name: str = "",
    is_required: bool = False,
    placeholder: str = "",
    default_value: str = "",
    read_only: bool = False,
    colspan: int = 1,
) -> dict:
    """Add a form item (input field) to a region."""
    if not session.import_begun:
        return {"ok": False, "error": "No import session. Call create_app first."}

    item_name = _ensure_item_prefix(item_name, page_id)
    region_id = _find_region_id(page_id, region_name)
    if region_id is None:
        return {
            "ok": False,
            "error": f"Region '{region_name}' not found on page {page_id}. Create it first with add_region.",
        }

    item_type_lower = item_type.lower()
    item_type_map = {
        "text": ITEM_TEXT, "number": ITEM_NUMBER, "date": ITEM_DATE,
        "select": ITEM_SELECT, "hidden": ITEM_HIDDEN, "textarea": ITEM_TEXTAREA,
        "yes_no": ITEM_YES_NO, "password": ITEM_PASSWORD, "display": ITEM_DISPLAY,
        "checkbox": ITEM_CHECKBOX, "radio": ITEM_RADIO, "rich_text": ITEM_RICH_TEXT,
        "color_picker": ITEM_COLOR_PICKER, "star_rating": ITEM_STAR_RATING,
        "switch": ITEM_YES_NO, "slider": ITEM_RANGE_SLIDER, "qr_code": ITEM_QR_CODE,
    }
    apex_item_type = item_type_map.get(item_type_lower, ITEM_TEXT)

    if not label:
        raw = item_name.split("_", 1)[-1] if "_" in item_name else item_name
        label = raw.replace("_", " ").title()

    label_tmpl = LABEL_REQUIRED if is_required else LABEL_OPTIONAL
    item_id = ids.next(f"item_{page_id}_{item_name}")

    _lov_up = lov_name.strip().upper() if lov_name else ""
    if _lov_up.startswith("SELECT") or _lov_up.startswith("WITH"):
        lov_line = f",p_lov=>'{_esc(lov_name)}'"
    elif lov_name:
        lov_line = f",p_named_lov=>'{_esc(lov_name)}'"
    else:
        lov_line = ""

    source_line = (
        f",p_source=>'{_esc(source_column)}'\n,p_source_type=>'DB_COLUMN'"
        if source_column else ""
    )
    placeholder_line = f",p_placeholder=>'{_esc(placeholder)}'" if placeholder else ""
    default_line = f",p_item_default=>'{_esc(default_value)}'" if default_value else ""
    readonly_line = ",p_read_only_when_type=>'ALWAYS'" if read_only else ""
    colspan_line = f",p_grid_column_span=>{colspan}" if colspan and colspan != 1 else ""

    attrs_line = ""
    if item_type_lower == "date":
        attrs_line = (
            ",p_attributes=>wwv_flow_t_plugin_attributes(wwv_flow_t_varchar2("
            "'display_as','POPUP','max_date','NONE','min_date','NONE',"
            "'multiple_months','N','show_time','N','use_defaults','Y')).to_clob"
        )

    try:
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_item(
 p_id=>wwv_flow_imp.id({item_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_flow_step_id=>{page_id}
,p_name=>'{item_name}'
,p_item_sequence=>{sequence}
,p_item_plug_id=>wwv_flow_imp.id({region_id})
,p_prompt=>'{_esc(label)}'
,p_display_as=>'{apex_item_type}'
,p_label_alignment=>'RIGHT'
,p_field_template=>{label_tmpl}
,p_item_template_options=>'#DEFAULT#'
{lov_line}
{source_line}
{placeholder_line}
{default_line}
{readonly_line}
{colspan_line}
{attrs_line}
);"""))
        session.items[item_name] = ItemInfo(
            item_id=item_id, page_id=page_id,
            item_name=item_name, item_type=item_type_lower,
        )
        session.track_component("item", item_id)
        return {
            "ok": True,
            "item_id": item_id,
            "item_name": item_name,
            "page_id": page_id,
            "region_name": region_name,
            "item_type": item_type_lower,
            "label": label,
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


def add_button(
    page_id: int,
    region_name: str,
    button_name: str,
    label: str,
    action: str = "submit",
    sequence: int = 10,
    position: str = "BELOW_BOX",
    hot: bool = False,
    icon: str = "",
    url: str = "",
    condition_type: str = "",
    condition_expr: str = "",
) -> dict:
    """Add a button to a region."""
    if not session.import_begun:
        return {"ok": False, "error": "No import session. Call create_app first."}

    region_id = _find_region_id(page_id, region_name)
    if region_id is None:
        return {"ok": False, "error": f"Region '{region_name}' not found on page {page_id}."}

    action_lower = action.lower()
    action_map = {
        "submit": BTN_ACTION_SUBMIT,
        "redirect": BTN_ACTION_REDIRECT,
        "da": BTN_ACTION_DEFINED,
    }
    apex_action = action_map.get(action_lower, BTN_ACTION_SUBMIT)
    btn_tmpl = BTN_TMPL_ICON if icon else BTN_TMPL_TEXT
    btn_options = "#DEFAULT#:t-Button--hot" if hot else "#DEFAULT#"
    button_id = ids.next(f"btn_{page_id}_{button_name}")

    redirect_line = f",p_button_redirect_url=>'{_esc(url)}'" if (action_lower == "redirect" and url) else ""
    icon_line = f",p_icon_css_classes=>'{_esc(icon)}'" if icon else ""
    condition_lines = ""
    if condition_type:
        condition_lines = f",p_condition_type=>'{_esc(condition_type)}'"
        if condition_expr:
            condition_lines += f"\n,p_condition_expression1=>'{_esc(condition_expr)}'"

    try:
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_button(
 p_id=>wwv_flow_imp.id({button_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_flow_step_id=>{page_id}
,p_button_sequence=>{sequence}
,p_button_plug_id=>wwv_flow_imp.id({region_id})
,p_button_name=>'{_esc(button_name.upper())}'
,p_button_action=>'{apex_action}'
,p_button_template_options=>'{btn_options}'
,p_button_template_id=>{btn_tmpl}
,p_button_is_hot=>'{"Y" if hot else "N"}'
,p_button_image_alt=>'{_esc(label)}'
,p_button_position=>'{position}'
{redirect_line}
{icon_line}
{condition_lines}
);"""))
        session.buttons[f"{page_id}:{button_name.upper()}"] = button_id
        session.track_component("button", button_id)
        return {
            "ok": True,
            "button_id": button_id,
            "button_name": button_name.upper(),
            "page_id": page_id,
            "region_name": region_name,
            "hot": hot,
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


def add_process(
    page_id: int,
    process_name: str,
    process_type: str = "dml",
    sequence: int = 10,
    source: str = "",
    table_name: str = "",
    return_pk_item: str = "",
    condition_button: str = "",
    success_message: str = "",
    error_message: str = "",
    point: str = "AFTER_SUBMIT",
) -> dict:
    """Add a page process (DML / PL/SQL / AJAX / close_dialog / clear_cache)."""
    if not session.import_begun:
        return {"ok": False, "error": "No import session. Call create_app first."}

    process_type_lower = process_type.lower()
    type_map = {
        "dml": PROC_DML,
        "plsql": PROC_PLSQL,
        "ajax": PROC_PLSQL,
        "close_dialog": "NATIVE_CLOSE_WINDOW",
        "clear_cache": "NATIVE_CLEAR_CACHE",
    }
    apex_proc_type = type_map.get(process_type_lower, PROC_PLSQL)
    exec_point = "ON_DEMAND" if process_type_lower == "ajax" else point
    process_id = ids.next(f"proc_{page_id}_{_esc(process_name)}")

    attr_lines = ""
    if process_type_lower == "dml" and table_name:
        attr_lines = (
            f",p_attribute_01=>'NOT_IDENTIFIED_BY_PRIMARY_KEY'"
            f"\n,p_attribute_04=>'{_esc(table_name.upper())}'"
        )
        if return_pk_item:
            pk_item = _ensure_item_prefix(return_pk_item, page_id)
            attr_lines += f"\n,p_attribute_05=>'{_esc(pk_item)}'"
    elif process_type_lower in ("plsql", "ajax") and source:
        attr_lines = (
            f",p_process_sql_clob=>{_sql_to_varchar2(source)}"
            f"\n,p_process_clob_language=>'PLSQL'"
        )

    condition_lines = ""
    if condition_button:
        btn_id = session.buttons.get(f"{page_id}:{condition_button.upper()}")
        if btn_id:
            condition_lines = f",p_process_when_button_id=>wwv_flow_imp.id({btn_id})"

    success_line = f",p_process_success_message=>'{_esc(success_message)}'" if success_message else ""
    error_line = ",p_error_display_location=>'INLINE_IN_NOTIFICATION'" if error_message else ""

    try:
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_process(
 p_id=>wwv_flow_imp.id({process_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_flow_step_id=>{page_id}
,p_process_sequence=>{sequence}
,p_process_point=>'{exec_point}'
,p_process_type=>'{apex_proc_type}'
,p_process_name=>'{_esc(process_name)}'
{attr_lines}
{condition_lines}
{success_line}
{error_line}
);"""))
        session.processes[process_id] = ProcessInfo(
            process_id=process_id, page_id=page_id,
            process_name=process_name, process_type=apex_proc_type, exec_point=exec_point,
        )
        session.track_component("process", process_id)
        return {
            "ok": True,
            "process_id": process_id,
            "process_name": process_name,
            "page_id": page_id,
            "exec_point": exec_point,
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


def add_dynamic_action(
    page_id: int,
    da_name: str,
    event: str = "click",
    trigger_element: str = "",
    action_type: str = "execute_javascript",
    javascript_code: str = "",
    plsql_code: str = "",
    affected_element: str = "",
    sequence: int = 10,
    fire_on_init: bool = False,
) -> dict:
    """Add a Dynamic Action (client-side event handler) to a page."""
    if not session.import_begun:
        return {"ok": False, "error": "No import session. Call create_app first."}

    event_map = {"click": "click", "change": "change", "page-load": "ready", "keydown": "keydown", "custom": "custom"}
    apex_event = event_map.get(event.lower(), event.lower())

    action_map = {
        "execute_javascript": "NATIVE_JAVASCRIPT_CODE",
        "submit_page": "NATIVE_SUBMIT_PAGE",
        "set_value": "NATIVE_SET_VALUE",
        "show": "NATIVE_SHOW", "hide": "NATIVE_HIDE",
        "enable": "NATIVE_ENABLE", "disable": "NATIVE_DISABLE",
        "refresh": "NATIVE_REFRESH", "plsql": "NATIVE_PLSQL",
    }
    apex_action_type = action_map.get(action_type.lower(), "NATIVE_JAVASCRIPT_CODE")

    da_id = ids.next(f"da_{page_id}_{_esc(da_name)}")
    da_act_id = ids.next(f"da_act_{page_id}_{_esc(da_name)}")

    trigger_lines = ""
    if trigger_element:
        if trigger_element.upper().startswith("P") and "_" in trigger_element:
            trigger_lines = (
                ",p_triggering_element_type=>'ITEM'"
                f"\n,p_triggering_element=>'{_esc(trigger_element)}'"
            )
        else:
            trigger_lines = (
                ",p_triggering_element_type=>'JQUERY_SELECTOR'"
                f"\n,p_triggering_element=>'{_esc(trigger_element)}'"
            )

    action_attr_lines = ""
    action_lower = action_type.lower()
    if action_lower == "execute_javascript" and javascript_code:
        action_attr_lines = f",p_attribute_01=>'{_esc(javascript_code)}'"
    elif action_lower == "plsql" and plsql_code:
        action_attr_lines = f",p_attribute_01=>'{_esc(plsql_code)}'"

    affected_lines = ""
    if affected_element:
        if affected_element.upper().startswith("P") and "_" in affected_element:
            affected_lines = (
                ",p_affected_elements_type=>'ITEM'"
                f"\n,p_affected_elements=>'{_esc(affected_element)}'"
            )
        else:
            affected_lines = (
                ",p_affected_elements_type=>'REGION'"
                f"\n,p_affected_region_id=>'{_esc(affected_element)}'"
            )

    try:
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_da_event(
 p_id=>wwv_flow_imp.id({da_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_name=>'{_esc(da_name)}'
,p_event_sequence=>{sequence}
{trigger_lines}
,p_bind_type=>'bind'
,p_execution_type=>'IMMEDIATE'
,p_bind_event_type=>'{apex_event}'
);"""))
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_da_action(
 p_id=>wwv_flow_imp.id({da_act_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_event_id=>wwv_flow_imp.id({da_id})
,p_event_result=>'TRUE'
,p_action_sequence=>{sequence}
,p_execute_on_page_init=>'{"Y" if fire_on_init else "N"}'
,p_action=>'{apex_action_type}'
{action_attr_lines}
{affected_lines}
);"""))
        session.dynamic_actions[da_id] = DynamicActionInfo(
            da_id=da_id, page_id=page_id, da_name=da_name, event=apex_event,
        )
        session.track_component("dynamic_action", da_id)
        return {
            "ok": True,
            "da_id": da_id,
            "da_name": da_name,
            "page_id": page_id,
            "event": apex_event,
            "action_type": apex_action_type,
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ─────────────────────────────────────────────────────────────────────────────
# Shared components (LOV / auth / nav / app-level)
# ─────────────────────────────────────────────────────────────────────────────


def add_lov(
    lov_name: str,
    lov_type: str = "sql",
    sql_query: str = "",
    static_values: Optional[list[dict]] = None,
) -> dict:
    """Create a shared List of Values (SQL-backed or static pairs)."""
    if not session.import_begun:
        return {"ok": False, "error": "No import session. Call create_app first."}

    lov_id = ids.next(f"lov_{lov_name}")
    lov_type_lower = lov_type.lower()

    if lov_type_lower == "static":
        if not static_values:
            return {"ok": False, "error": "static_values is required for lov_type='static'."}
        union_parts = [
            f"SELECT '{_esc(str(p.get('display', '')))}' d, "
            f"'{_esc(str(p.get('return', '')))}' r FROM dual"
            for p in static_values
        ]
        effective_query = " UNION ALL ".join(union_parts)
    else:
        if not sql_query:
            return {"ok": False, "error": "sql_query is required for lov_type='sql'."}
        effective_query = sql_query

    lov_query_expr = _sql_to_varchar2(effective_query)

    try:
        db_apex.plsql(_blk(f"""
wwv_flow_imp_shared.create_list_of_values(
 p_id=>wwv_flow_imp.id({lov_id})
,p_lov_name=>'{_esc(lov_name)}'
,p_lov_query=>{lov_query_expr}
,p_source_type=>'LEGACY_SQL'
,p_version_scn=>1
);"""))
        session.lovs[lov_name] = LovInfo(lov_id=lov_id, lov_name=lov_name)
        session.track_component("lov", lov_id)
        return {"ok": True, "lov_name": lov_name, "lov_id": lov_id, "lov_type": lov_type_lower}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def add_auth_scheme(
    scheme_name: str,
    function_body: str,
    error_message: str = "Access denied.",
    caching: str = "BY_USER_BY_SESSION",
) -> dict:
    """Create an Authorization Scheme (PL/SQL function body returning BOOLEAN)."""
    if not session.import_begun:
        return {"ok": False, "error": "No import session. Call create_app first."}

    scheme_id = ids.next(f"auth_scheme_{scheme_name}")
    try:
        db_apex.plsql(_blk(f"""
wwv_flow_imp_shared.create_security_scheme(
 p_id=>wwv_flow_imp.id({scheme_id})
,p_name=>'{_esc(scheme_name)}'
,p_scheme_type=>'NATIVE_FUNCTION_BODY'
,p_attribute_01=>'{_esc(function_body)}'
,p_error_message=>'{_esc(error_message)}'
,p_caching=>'{caching}'
,p_version_scn=>1
);"""))
        session.auth_schemes[scheme_name] = AuthSchemeInfo(scheme_id=scheme_id, scheme_name=scheme_name)
        session.track_component("auth_scheme", scheme_id)
        return {"ok": True, "scheme_name": scheme_name, "scheme_id": scheme_id, "caching": caching}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def add_nav_item(
    item_name: str,
    target_page: int,
    sequence: int = 10,
    icon: str = "fa-circle",
    auth_scheme: str = "",
    parent_item: str = "",
) -> dict:
    """Add an item to the Navigation Menu (side nav)."""
    if not session.import_begun:
        return {"ok": False, "error": "No import session. Call create_app first."}
    if not ids.has("nav_menu"):
        return {"ok": False, "error": "Navigation Menu not registered. Call create_app first."}

    nav_menu_id = ids.get("nav_menu")
    nav_item_id = ids.next(f"nav_item_{item_name}")
    target_url = f"f?p=&APP_ID.:{target_page}:&APP_SESSION.::&DEBUG.:::"

    parent_line = ""
    if parent_item:
        if not ids.has(f"nav_item_{parent_item}"):
            return {"ok": False, "error": f"Parent nav item '{parent_item}' not found."}
        parent_id = ids.get(f"nav_item_{parent_item}")
        parent_line = f"\n,p_parent_list_item_id=>wwv_flow_imp.id({parent_id})"

    auth_line = f"\n,p_required_role=>'{_esc(auth_scheme)}'" if auth_scheme else ""

    try:
        db_apex.plsql(_blk(f"""
wwv_flow_imp_shared.create_list_item(
 p_id=>wwv_flow_imp.id({nav_item_id})
,p_list_id=>wwv_flow_imp.id({nav_menu_id})
,p_list_item_display_sequence=>{sequence}
,p_list_item_link_text=>'{_esc(item_name)}'
,p_list_item_link_target=>'{target_url}'
,p_list_item_icon=>'{_esc(icon)}'{parent_line}{auth_line}
,p_list_item_current_type=>'TARGET_PAGE'
);"""))
        session.nav_items.append({
            "item_name": item_name, "target_page": target_page, "sequence": sequence,
            "icon": icon, "auth_scheme": auth_scheme, "parent_item": parent_item,
        })
        session.track_component("nav_item", nav_item_id)
        return {"ok": True, "item_name": item_name, "nav_item_id": nav_item_id, "target_page": target_page}
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ─────────────────────────────────────────────────────────────────────────────
# Safety / batch
# ─────────────────────────────────────────────────────────────────────────────


def undo_last(steps: int = 1) -> dict:
    """Undo the last N tracked component creations in reverse (LIFO)."""
    if not session.import_begun:
        return {"ok": False, "error": "No active session. Nothing to undo."}
    if session.import_ended:
        return {"ok": False, "error": "Session already finalized."}
    log = session._created_components
    if not log:
        return {"ok": False, "error": "No tracked components to undo."}

    steps = min(steps, len(log))
    undone: list[dict] = []
    for _ in range(steps):
        comp_type, comp_id = log.pop()
        try:
            if comp_type == "region":
                db_apex.plsql(f"BEGIN wwv_flow_imp_page.remove_page_plug(p_id => {comp_id}); END;")
                session.regions.pop(comp_id, None)
            elif comp_type == "item":
                db_apex.plsql(f"BEGIN wwv_flow_imp_page.remove_page_item(p_id => {comp_id}); END;")
                session.items = {k: v for k, v in session.items.items() if v.item_id != comp_id}
            elif comp_type == "button":
                db_apex.plsql(f"BEGIN wwv_flow_imp_page.remove_page_button(p_id => {comp_id}); END;")
                session.buttons = {k: v for k, v in session.buttons.items() if v != comp_id}
            elif comp_type == "process":
                db_apex.plsql(f"BEGIN wwv_flow_imp_page.remove_page_process(p_id => {comp_id}); END;")
                session.processes.pop(comp_id, None)
            elif comp_type == "page":
                db_apex.plsql(
                    f"BEGIN wwv_flow_api.remove_page(p_flow_id => {session.app_id}, "
                    f"p_page_id => {comp_id}); END;"
                )
                session.pages.pop(comp_id, None)
            elif comp_type == "dynamic_action":
                db_apex.plsql(f"BEGIN wwv_flow_imp_page.remove_page_da_event(p_id => {comp_id}); END;")
                session.dynamic_actions.pop(comp_id, None)
            else:
                undone.append({"type": comp_type, "id": comp_id, "status": "skipped", "reason": "unknown type"})
                continue
            undone.append({"type": comp_type, "id": comp_id, "status": "deleted"})
        except Exception as e:
            undone.append({"type": comp_type, "id": comp_id, "status": "error", "error": str(e)})
    return {"ok": True, "undone": undone, "remaining_tracked": len(log)}


def begin_batch() -> dict:
    """Enter batch mode — subsequent plsql calls queue instead of executing."""
    db_apex.begin_batch()
    return {"ok": True, "message": "Batch mode active. Call commit_batch to flush."}


def commit_batch(rollback_on_error: bool = True) -> dict:
    """Execute all queued PL/SQL statements and commit (or rollback on any error)."""
    log = db_apex.commit_batch(rollback_on_error=rollback_on_error)
    ok_count = sum(1 for e in log if e.startswith("OK"))
    err_count = sum(1 for e in log if e.startswith("ERR"))
    return {
        "ok": err_count == 0,
        "executed": len(log),
        "ok_count": ok_count,
        "errors": err_count,
        "log": log,
    }


# ─────────────────────────────────────────────────────────────────────────────
# App-level components (items, processes) — shared APIs
# ─────────────────────────────────────────────────────────────────────────────


def add_app_item(
    item_name: str,
    protection: str = "I",
    session_state_function: str = "",
) -> dict:
    """Create an Application Item (session-level variable accessible on all pages).

    protection: "I" (restricted, recommended) or "C" (checksum-required).
    """
    if not session.import_begun:
        return {"ok": False, "error": "No import session. Call create_app first."}

    item_id = ids.next(f"app_item_{item_name}")
    session_state_line = (
        f"\n,p_session_state_code=>'{_esc(session_state_function)}'"
        if session_state_function else ""
    )
    try:
        db_apex.plsql(_blk(f"""
wwv_flow_imp_shared.create_flow_item(
 p_id=>wwv_flow_imp.id({item_id})
,p_name=>'{_esc(item_name.upper())}'
,p_protection_level=>'{protection}'{session_state_line}
,p_version_scn=>1
);"""))
        session.app_items.append(item_name.upper())
        session.track_component("app_item", item_id)
        return {
            "ok": True,
            "item_name": item_name.upper(),
            "item_id": item_id,
            "protection": protection,
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


def add_app_process(
    process_name: str,
    plsql_body: str,
    point: str = "ON_NEW_INSTANCE",
    sequence: int = 10,
    condition_type: str = "",
    condition_expr: str = "",
) -> dict:
    """Create an Application Process (runs at app/session level).

    point: ON_NEW_INSTANCE | ON_SUBMIT | BEFORE_LOGIN | AFTER_LOGIN.
    """
    if not session.import_begun:
        return {"ok": False, "error": "No import session. Call create_app first."}

    process_id = ids.next(f"app_process_{process_name}")
    condition_lines = ""
    if condition_type:
        condition_lines = f"\n,p_condition_type=>'{_esc(condition_type)}'"
        if condition_expr:
            condition_lines += f"\n,p_condition_expression1=>'{_esc(condition_expr)}'"
    try:
        db_apex.plsql(_blk(f"""
wwv_flow_imp_shared.create_flow_process(
 p_id=>wwv_flow_imp.id({process_id})
,p_process_sequence=>{sequence}
,p_process_point=>'{point}'
,p_process_type=>'NATIVE_PLSQL'
,p_process_name=>'{_esc(process_name)}'
,p_process_sql_clob=>'{_esc(plsql_body)}'{condition_lines}
,p_version_scn=>1
);"""))
        session.app_processes.append(process_name)
        session.track_component("app_process", process_id)
        return {
            "ok": True,
            "process_name": process_name,
            "process_id": process_id,
            "point": point,
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ─────────────────────────────────────────────────────────────────────────────
# Validation + computation
# ─────────────────────────────────────────────────────────────────────────────


def add_item_validation(
    page_id: int,
    item_name: str,
    validation_name: str,
    validation_type: str = "not_null",
    validation_expression: str = "",
    error_message: str = "",
    sequence: int = 10,
    condition_item: str = "",
) -> dict:
    """Add a validation rule to a page item.

    validation_type: not_null | max_length | min_length | regex |
        plsql_expression | plsql_function | item_not_null_or_zero.
    """
    if not session.import_begun:
        return {"ok": False, "error": "No import session. Call create_app first."}

    item_name = _ensure_item_prefix(item_name, page_id)
    type_map = {
        "not_null": "ITEM_NOT_NULL",
        "max_length": "MAX_LENGTH",
        "min_length": "MIN_LENGTH",
        "regex": "REGULAR_EXPRESSION",
        "plsql_expression": "PLSQL_EXPRESSION",
        "plsql_function": "PLSQL_FUNCTION_RETURNING_ERROR_TEXT",
        "item_not_null_or_zero": "ITEM_NOT_NULL_OR_ZERO",
    }
    apex_val_type = type_map.get(validation_type.lower(), "ITEM_NOT_NULL")

    if not error_message:
        label = item_name.split("_", 1)[-1].replace("_", " ").title()
        defaults = {
            "not_null": f"{label} is required.",
            "max_length": f"{label} must not exceed {validation_expression} characters.",
            "min_length": f"{label} must have at least {validation_expression} characters.",
            "regex": f"{label} has an invalid format.",
        }
        error_message = defaults.get(validation_type.lower(), f"{label} is invalid.")

    val_id = ids.next(f"val_{page_id}_{_esc(validation_name)}")
    if apex_val_type in ("ITEM_NOT_NULL", "ITEM_NOT_NULL_OR_ZERO"):
        expr_lines = f",p_validation=>'{_esc(item_name)}'"
    elif validation_expression:
        expr_lines = f",p_validation=>'{_esc(validation_expression)}'"
    else:
        expr_lines = ""
    condition_line = ""
    if condition_item:
        condition_line = (
            f",p_condition_type=>'ITEM_IS_NOT_NULL'"
            f"\n,p_condition_expression1=>'{_esc(condition_item)}'"
        )
    try:
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_validation(
 p_id=>wwv_flow_imp.id({val_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_flow_step_id=>{page_id}
,p_validation_name=>'{_esc(validation_name)}'
,p_validation_sequence=>{sequence}
,p_validation_type=>'{apex_val_type}'
{expr_lines}
,p_error_message=>'{_esc(error_message)}'
,p_error_display_location=>'INLINE_WITH_FIELD_AND_NOTIFICATION'
{condition_line}
);"""))
        session.track_component("validation", val_id)
        return {
            "ok": True,
            "validation_id": val_id,
            "validation_name": validation_name,
            "validation_type": apex_val_type,
            "item_name": item_name,
            "page_id": page_id,
            "error_message": error_message,
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


def add_item_computation(
    page_id: int,
    item_name: str,
    computation_type: str = "static_value",
    computation_expression: str = "",
    computation_point: str = "BEFORE_HEADER",
    sequence: int = 10,
    condition_item: str = "",
) -> dict:
    """Add a computation to derive or pre-populate a page item value.

    computation_type: static_value | plsql_expression | plsql_function | query | item_value | sequence.
    computation_point: BEFORE_HEADER | AFTER_SUBMIT | BEFORE_BOX_BODY.
    """
    if not session.import_begun:
        return {"ok": False, "error": "No import session. Call create_app first."}

    item_name = _ensure_item_prefix(item_name, page_id)
    type_map = {
        "static_value": "STATIC_ASSIGNMENT",
        "plsql_expression": "PLSQL_EXPRESSION",
        "plsql_function": "PLSQL_FUNCTION_BODY",
        "query": "QUERY",
        "item_value": "ITEM_VALUE",
        "sequence": "SEQUENCE",
    }
    apex_comp_type = type_map.get(computation_type.lower(), "STATIC_ASSIGNMENT")
    point_map = {
        "before_header": "BEFORE_HEADER",
        "after_submit": "AFTER_SUBMIT",
        "before_box_body": "BEFORE_BOX_BODY",
    }
    apex_point = point_map.get(computation_point.lower(), "BEFORE_HEADER")
    comp_id = ids.next(f"comp_{page_id}_{_esc(item_name)}")
    condition_line = ""
    if condition_item:
        condition_line = (
            f",p_condition_type=>'ITEM_IS_NOT_NULL'"
            f"\n,p_condition_expression1=>'{_esc(condition_item)}'"
        )
    try:
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_computation(
 p_id=>wwv_flow_imp.id({comp_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_flow_step_id=>{page_id}
,p_computation_sequence=>{sequence}
,p_computation_item=>'{_esc(item_name)}'
,p_computation_point=>'{apex_point}'
,p_computation_type=>'{apex_comp_type}'
,p_computation=>'{_esc(computation_expression)}'
{condition_line}
);"""))
        session.track_component("computation", comp_id)
        return {
            "ok": True,
            "computation_id": comp_id,
            "item_name": item_name,
            "computation_type": apex_comp_type,
            "computation_point": apex_point,
            "page_id": page_id,
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ─────────────────────────────────────────────────────────────────────────────
# Page JS / CSS injection (via hidden static region with sys.htp.p)
# ─────────────────────────────────────────────────────────────────────────────


def _inject_page_asset(page_id: int, content: str, kind: str, file_urls: str = "") -> dict:
    """Shared helper: inject a <script> or <style> block into a page via a hidden NATIVE_PLSQL region.

    kind must be "js" or "css".
    """
    if not session.import_begun:
        return {"ok": False, "error": "No import session. Call create_app first."}
    if page_id not in session.pages:
        return {"ok": False, "error": f"Page {page_id} not in current session."}

    esc_content = _esc(content)
    tag_name = "script" if kind == "js" else "style"
    tag_type = "text/javascript" if kind == "js" else "text/css"

    file_tag_template = (
        '<script src="{url}" type="text/javascript"></script>' if kind == "js"
        else '<link rel="stylesheet" href="{url}" type="text/css"/>'
    )

    file_lines = ""
    if file_urls.strip():
        for url in file_urls.strip().splitlines():
            url = url.strip()
            if url:
                file_lines += f"  sys.htp.p('{file_tag_template.format(url=url)}');\n"
    inline_line = (
        f"  sys.htp.p('<{tag_name} type=\"{tag_type}\">\n{esc_content}\n</{tag_name}>');"
        if content else ""
    )
    stored_plsql = f"begin\n{file_lines}{inline_line}\nend;"

    region_id = ids.next(f"{kind}_region_{page_id}_{ids.next()}")
    try:
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_plug(
 p_id=>wwv_flow_imp.id({region_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_plug_name=>'Page {kind.upper()}'
,p_plug_template=>{REGION_TMPL_STANDARD}
,p_plug_display_sequence=>9999
,p_plug_display_point=>'BODY'
,p_plug_source=>'{_esc(stored_plsql)}'
,p_plug_source_type=>'NATIVE_PLSQL'
,p_plug_query_options=>'DERIVED_REPORT_COLUMNS'
);"""))
        session.track_component("region", region_id)
        return {
            "ok": True,
            "page_id": page_id,
            "region_id": region_id,
            "kind": kind,
            "has_file_urls": bool(file_urls.strip()),
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


def add_page_js(page_id: int, javascript_code: str, js_file_urls: str = "") -> dict:
    """Inject inline JavaScript + optional external file URLs into a page."""
    return _inject_page_asset(page_id, javascript_code, "js", js_file_urls)


def add_page_css(page_id: int, css_code: str, css_file_urls: str = "") -> dict:
    """Inject inline CSS + optional external stylesheet URLs into a page."""
    return _inject_page_asset(page_id, css_code, "css", css_file_urls)


def add_global_js(function_name: str, javascript_code: str, description: str = "") -> dict:
    """Return prepared JS content + upload instructions for Shared Components > Static Application Files.

    Does not write to the database — APEX truly-global JS must be a static file
    referenced in App Properties. This tool prepares the content and the exact
    upload steps. For quick alternatives, use ``add_page_js(page_id=0, ...)``
    on the global page.
    """
    if not function_name or not function_name.strip():
        return {"ok": False, "error": "function_name is required."}
    if not javascript_code or not javascript_code.strip():
        return {"ok": False, "error": "javascript_code is required."}

    stripped = javascript_code.strip()
    already_iife = stripped.startswith("(function") or stripped.startswith("(()") or stripped.startswith(";(")
    already_module = stripped.startswith(("var ", "let ", "const "))

    header = f"/* {function_name}" + (f" — {description}" if description else "") + " */\n"
    if not already_iife and not already_module:
        prepared = (
            header
            + "(function() {\n"
            + "  'use strict';\n\n"
            + javascript_code
            + "\n})();"
        )
    else:
        prepared = header + javascript_code

    filename = function_name.lower().replace("_", "-") + ".js"
    return {
        "ok": True,
        "function_name": function_name,
        "filename": filename,
        "description": description,
        "js_content": prepared,
        "reference_url": f"#APP_FILES#{filename}",
        "upload_instructions": [
            "1. Shared Components > Files and Reports > Static Application Files.",
            f"2. Upload '{filename}' with the js_content payload.",
            "3. App Properties > User Interface > Attributes > JavaScript > File URLs.",
            f"4. Add '#APP_FILES#{filename}' on a new line.",
            "5. Save. The JS is available on all pages.",
        ],
        "alternative": f"add_page_js(page_id=0, javascript_code=...) to avoid file upload.",
    }


def add_global_css(stylesheet_name: str, css_code: str, description: str = "") -> dict:
    """Return prepared CSS content + upload instructions for Shared Components > Static Application Files."""
    if not stylesheet_name or not stylesheet_name.strip():
        return {"ok": False, "error": "stylesheet_name is required."}
    if not css_code or not css_code.strip():
        return {"ok": False, "error": "css_code is required."}

    header = f"/* {stylesheet_name}" + (f" — {description}" if description else "") + " */\n"
    prepared = header + css_code
    filename = stylesheet_name.lower().replace("_", "-") + ".css"
    return {
        "ok": True,
        "stylesheet_name": stylesheet_name,
        "filename": filename,
        "description": description,
        "css_content": prepared,
        "reference_url": f"#APP_FILES#{filename}",
        "upload_instructions": [
            "1. Shared Components > Files and Reports > Static Application Files.",
            f"2. Upload '{filename}' with the css_content payload.",
            "3. App Properties > User Interface > Attributes > Cascading Style Sheets > File URLs.",
            f"4. Add '#APP_FILES#{filename}' on a new line.",
            "5. Save. The CSS applies to all pages.",
        ],
        "alternative": f"add_page_css(page_id=0, css_code=...) to avoid file upload.",
    }


def generate_ajax_handler(
    page_id: int,
    callback_name: str,
    plsql_code: str,
    input_items: Optional[list[str]] = None,
    return_json: bool = True,
    auto_add_js: bool = True,
) -> dict:
    """Create an AJAX callback (ON_DEMAND PL/SQL process) + generate the JS caller function.

    When ``auto_add_js=True`` (default), also injects the JS caller into the
    page so it's available at runtime without any manual step.
    """
    if not session.import_begun:
        return {"ok": False, "error": "No import session. Call create_app first."}
    if page_id not in session.pages:
        return {"ok": False, "error": f"Page {page_id} not in current session."}
    if not callback_name.strip():
        return {"ok": False, "error": "callback_name is required."}
    if not plsql_code.strip():
        return {"ok": False, "error": "plsql_code is required."}

    upper_callback = callback_name.strip().upper()
    items = input_items or []

    stripped = plsql_code.strip()
    if not stripped.upper().startswith(("BEGIN", "DECLARE")):
        full_plsql = f"BEGIN\n{stripped}\nEND;"
    else:
        full_plsql = stripped if stripped.rstrip().endswith(";") else stripped + ";"

    if return_json and "EXCEPTION" not in full_plsql.upper():
        full_plsql = full_plsql.rstrip().rstrip(";")
        full_plsql += (
            "\nEXCEPTION\n  WHEN OTHERS THEN\n"
            "    apex_json.open_object;\n"
            "    apex_json.write('status', 'error');\n"
            "    apex_json.write('error', SQLERRM);\n"
            "    apex_json.close_object;\nEND;"
        )

    proc_id = ids.next(f"ajax_{page_id}_{upper_callback.lower()}")
    try:
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_process(
 p_id=>wwv_flow_imp.id({proc_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_flow_step_id=>{page_id}
,p_process_sequence=>10
,p_process_point=>'ON_DEMAND'
,p_process_type=>'NATIVE_PLSQL'
,p_process_name=>'{_esc(upper_callback)}'
,p_process_sql_clob=>'{_esc(full_plsql)}'
,p_error_display_location=>'INLINE_IN_NOTIFICATION'
);"""))
        session.track_component("ajax_callback", proc_id)

        parts = upper_callback.lower().split("_")
        camel = parts[0] + "".join(p.capitalize() for p in parts[1:])
        js_func_name = f"call{camel[0].upper() + camel[1:]}"
        page_items_line = (
            f"            pageItems: '#{',#'.join(items)}',"
            if items else "            // No page items to send"
        )
        success_body = (
            "                console.log(data);\n"
            "                if (data.status === 'error') {\n"
            "                    apex.message.showErrors([{type: 'error', message: data.error}]);\n"
            "                } else {\n"
            "                    apex.message.showPageSuccess('Done!');\n"
            "                }"
            if return_json
            else "                console.log(data);\n                apex.message.showPageSuccess('Done!');"
        )
        javascript_caller = (
            f"function {js_func_name}() {{\n"
            f"    apex.server.process(\n"
            f"        '{upper_callback}',\n"
            f"        {{\n{page_items_line}\n        }},\n"
            f"        {{\n"
            f"            dataType: '{'json' if return_json else 'text'}',\n"
            f"            success: function(data) {{\n{success_body}\n            }},\n"
            f"            error: function(jqXHR, textStatus, errorThrown) {{\n"
            f"                apex.message.showErrors([{{type: 'error', message: errorThrown}}]);\n"
            f"            }}\n        }}\n    );\n}}"
        )

        result = {
            "ok": True,
            "page_id": page_id,
            "callback_name": upper_callback,
            "process_id": proc_id,
            "javascript_caller": javascript_caller,
            "usage_example": f"{js_func_name}();",
            "js_auto_added": False,
        }
        if auto_add_js:
            js_result = _inject_page_asset(page_id, javascript_caller, "js")
            result["js_auto_added"] = bool(js_result.get("ok"))
            if not js_result.get("ok"):
                result["js_add_error"] = js_result.get("error")
        return result
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ─────────────────────────────────────────────────────────────────────────────
# Page deletion / copy via supported APIs (no direct DML on WWV_FLOW_* tables)
# ─────────────────────────────────────────────────────────────────────────────


def delete_page(application_id: int, page_id: int) -> dict:
    """Delete a page via ``wwv_flow_imp_page.remove_page`` (APEX-supported API).

    Refuses page 0 (global). Does **not** fall back to direct DML on WWV_FLOW_*
    tables — that would violate WORKSPACE_CHANGE_PROTOCOL.md. If the supported
    API fails, the failure is propagated so the caller can open an SR.

    Last updated: 2026-04-27 — switched from wwv_flow_page_dev.delete_page
    (PLS-00201 "must be declared" on APEX 24.2 with the CLAUDE_AI_AGENT user)
    to wwv_flow_imp_page.remove_page, which is the import-API equivalent and
    is reachable through the same role grants we already use for create_page.
    """
    if page_id == 0:
        return {"ok": False, "error": "Cannot delete page 0 (required global page)."}
    try:
        existing = db_apex.execute_query(
            """SELECT page_id, page_name FROM apex_application_pages
                WHERE application_id = :a AND page_id = :p""",
            {"a": application_id, "p": page_id},
        )
        if not existing:
            return {"ok": False, "error": f"Page {page_id} not found in app {application_id}."}
        page_name = existing[0].get("page_name") or str(page_id)

        db_apex.plsql(_blk(f"""
  wwv_flow_imp_page.remove_page(
    p_flow_id => {application_id},
    p_page_id => {page_id}
  );"""))
        if session.app_id == application_id and page_id in session.pages:
            session.pages.pop(page_id, None)
        return {
            "ok": True,
            "app_id": application_id,
            "page_id": page_id,
            "page_name": page_name,
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


def copy_page(
    source_app_id: int,
    source_page_id: int,
    target_app_id: int,
    target_page_id: int,
    new_page_name: str = "",
) -> dict:
    """Copy a page via ``wwv_flow_copy_page.copy_page`` (APEX-supported API).

    Uses ``wwv_flow_copy_page.copy_page`` for same-app copies and
    ``wwv_flow_copy_page.copy_from_other_app`` for cross-app copies. Both are
    APEX import-API equivalents reachable through the standard role grants.

    Last updated: 2026-04-28 — switched from wwv_flow_copy.copy_page (PLS-00201
    "must be declared" — that package isn't reachable through our role grants)
    to wwv_flow_copy_page, which is the public copy API in APEX 24.2.
    """
    try:
        src = db_apex.execute_query(
            """SELECT page_id, page_name FROM apex_application_pages
                WHERE application_id = :a AND page_id = :p""",
            {"a": source_app_id, "p": source_page_id},
        )
        if not src:
            return {"ok": False, "error": f"Source page {source_page_id} not found in app {source_app_id}."}
        orig_name = src[0].get("page_name") or str(source_page_id)
        resolved_name = new_page_name or f"Copy of {orig_name}"

        tgt = db_apex.execute_query(
            """SELECT page_id FROM apex_application_pages
                WHERE application_id = :a AND page_id = :p""",
            {"a": target_app_id, "p": target_page_id},
        )
        if tgt:
            return {
                "ok": False,
                "error": f"Target page {target_page_id} already exists in app {target_app_id}.",
            }

        if source_app_id == target_app_id:
            db_apex.plsql(_blk(f"""
  wwv_flow_copy_page.copy_page(
    p_flow_id_from => {source_app_id},
    p_page_id_from => {source_page_id},
    p_flow_id_to   => {target_app_id},
    p_page_id_to   => {target_page_id},
    p_page_name_to => '{_esc(resolved_name)}',
    p_subscribe    => false
  );"""))
        else:
            db_apex.plsql(_blk(f"""
  wwv_flow_copy_page.copy_from_other_app(
    p_flow_id_from => {source_app_id},
    p_page_id_from => {source_page_id},
    p_flow_id_to   => {target_app_id},
    p_page_id_to   => {target_page_id},
    p_page_name_to => '{_esc(resolved_name)}',
    p_subscribe    => false
  );"""))
        return {
            "ok": True,
            "source_app_id": source_app_id,
            "source_page_id": source_page_id,
            "target_app_id": target_app_id,
            "target_page_id": target_page_id,
            "new_page_name": resolved_name,
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}
