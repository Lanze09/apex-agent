"""Universal Theme 42 template IDs for Oracle APEX 24.2.

The hardcoded IDs below are the defaults for APEX 24.2.13 / Universal Theme 42.
Call :func:`discover_template_ids` after connecting to refresh them from the
live database — recommended when running against a different APEX version or
a workspace whose UT42 import used different IDs.

Ported from the external apex-mcp (MIT).
"""
from __future__ import annotations

import logging

_log = logging.getLogger("apex_mcp.templates")


# ── Page Templates ────────────────────────────────────────────────────────────
PAGE_TMPL_STANDARD = 4072355960268175073
PAGE_TMPL_LOGIN = 2101157952850466385
PAGE_TMPL_DIALOG = 2100407606326202693
PAGE_TMPL_MODAL = 2100407606326202693

# ── Region Templates ──────────────────────────────────────────────────────────
REGION_TMPL_STANDARD = 4072358936313175081
REGION_TMPL_IR = 2100526641005906379
REGION_TMPL_HERO = None
REGION_TMPL_BLANK = 2600971555240739962
REGION_TMPL_BUTTONS = 2126429139436695430
REGION_TMPL_CARDS = 2538654340625403440
REGION_TMPL_LOGIN = 2101018444965420270

# ── Button Templates ──────────────────────────────────────────────────────────
BTN_TMPL_TEXT = 4072362960822175091
BTN_TMPL_ICON = 4072363219559175092

# ── Label Templates ───────────────────────────────────────────────────────────
LABEL_OPTIONAL = 1609121967514267634
LABEL_REQUIRED = 1609122147107268652

# ── List Templates ────────────────────────────────────────────────────────────
LIST_TMPL_SIDE_NAV = 2467739217141810545
LIST_TMPL_TOP_NAV = 2526754704087354841
LIST_TMPL_NAVBAR = 2847543055748234966

# ── Theme style ───────────────────────────────────────────────────────────────
THEME_STYLE_ID = 2721322117358710262  # Redwood Light

# ── Report Templates ──────────────────────────────────────────────────────────
REPORT_TMPL_VALUE_ATTR = 2538654340625403440

# ── APEX version / compatibility ──────────────────────────────────────────────
# Last updated: 2026-04-28 — split APEX_COMPAT_MODE into APEX_RELEASE (full
# patch level for p_release) and APEX_COMPAT_MODE (major.minor for
# p_compatibility_mode). The COMPATIBILITY_MODE column on WWV_FLOWS is
# VARCHAR2(4) — passing "24.2.13" raised ORA-12899 "value too large".
APEX_VERSION_DATE = "20240000"  # p_version_yyyy_mm_dd passed to wwv_flow_imp.import_begin
APEX_RELEASE = "24.2.13"        # p_release (full patch level)
APEX_COMPAT_MODE = "24.2"       # p_compatibility_mode (max 4 chars)

# ── Checksum salt ─────────────────────────────────────────────────────────────
CHECKSUM_SALT = "A1B2C3D4E5F6789012345678901234567890ABCDEF1234567890ABCDEF123456"

# ── Item types (APEX native) ──────────────────────────────────────────────────
ITEM_TEXT = "NATIVE_TEXT_FIELD"
ITEM_NUMBER = "NATIVE_NUMBER_FIELD"
ITEM_DATE = "NATIVE_DATE_PICKER_APEX"
ITEM_SELECT = "NATIVE_SELECT_LIST"
ITEM_HIDDEN = "NATIVE_HIDDEN"
ITEM_TEXTAREA = "NATIVE_TEXTAREA"
ITEM_YES_NO = "NATIVE_YES_NO"
ITEM_PASSWORD = "NATIVE_PASSWORD"
ITEM_DISPLAY = "NATIVE_DISPLAY_ONLY"
ITEM_CHECKBOX = "NATIVE_CHECKBOX"
ITEM_RADIO = "NATIVE_RADIOGROUP"
ITEM_RICH_TEXT = "NATIVE_RICH_TEXT_EDITOR"
ITEM_COLOR_PICKER = "NATIVE_COLOR_PICKER"
ITEM_STAR_RATING = "NATIVE_STAR_RATING"
ITEM_RANGE_SLIDER = "NATIVE_RANGE_SLIDER"
ITEM_QR_CODE = "NATIVE_QR_CODE"

# ── Region types ──────────────────────────────────────────────────────────────
REGION_IR = "NATIVE_IR"
REGION_FORM = "NATIVE_FORM"
REGION_STATIC = "NATIVE_STATIC"
REGION_PLSQL = "NATIVE_PLSQL"
REGION_CHART = "NATIVE_JET_CHART"
REGION_CARDS = "NATIVE_CARDS"
REGION_LIST = "NATIVE_LIST"
REGION_TREE = "NATIVE_TREE"
REGION_MAP = "NATIVE_MAP_REGION"

# ── Button actions ────────────────────────────────────────────────────────────
BTN_ACTION_SUBMIT = "SUBMIT"
BTN_ACTION_REDIRECT = "REDIRECT_URL"
BTN_ACTION_DEFINED = "DEFINED_BY_DA"

# ── Process types ─────────────────────────────────────────────────────────────
PROC_DML = "NATIVE_FORM_DML"
PROC_PLSQL = "NATIVE_PLSQL"

# ── Dynamic Action events ─────────────────────────────────────────────────────
DA_CLICK = "click"
DA_CHANGE = "change"
DA_LOAD = "page-load"


def discover_template_ids(db=None) -> dict:
    """Refresh the module-level template constants from the live APEX workspace.

    Best called once, right after ``db_apex.connect()`` returns success, so
    subsequent write tools use the workspace's real IDs instead of the
    hard-coded 24.2.13 defaults.
    """
    global PAGE_TMPL_STANDARD, PAGE_TMPL_LOGIN, PAGE_TMPL_DIALOG
    global REGION_TMPL_STANDARD, REGION_TMPL_IR, REGION_TMPL_BLANK
    global REGION_TMPL_BUTTONS, REGION_TMPL_CARDS, REGION_TMPL_LOGIN
    global BTN_TMPL_TEXT, BTN_TMPL_ICON
    global LABEL_OPTIONAL, LABEL_REQUIRED
    global LIST_TMPL_SIDE_NAV, LIST_TMPL_TOP_NAV, LIST_TMPL_NAVBAR
    global THEME_STYLE_ID

    if db is None:
        try:
            from .db import db_apex as _db
            db = _db
        except Exception:
            return {}

    try:
        if not db.is_connected():
            db.connect()
    except Exception:
        return {}

    discovered: dict = {}

    def _set(name: str, value):
        discovered[name] = value

    try:
        rows = db.execute_query("""
            SELECT template_name, template_id FROM apex_application_templates
             WHERE theme_number = 42 AND template_type = 'PAGE'
               AND template_name IN ('Standard', 'Login', 'Modal Dialog')
        """)
        for r in rows:
            name = r.get("template_name") or ""
            tid = r.get("template_id")
            if not tid:
                continue
            if "Standard" in name:
                PAGE_TMPL_STANDARD = tid; _set("PAGE_TMPL_STANDARD", tid)
            elif "Login" in name:
                PAGE_TMPL_LOGIN = tid; _set("PAGE_TMPL_LOGIN", tid)
            elif "Dialog" in name:
                PAGE_TMPL_DIALOG = tid; _set("PAGE_TMPL_DIALOG", tid)

        rows = db.execute_query("""
            SELECT template_name, template_id FROM apex_application_templates
             WHERE theme_number = 42 AND template_type = 'REGION'
               AND template_name IN ('Standard', 'Interactive Report',
                                     'Blank with Attributes', 'Buttons Container',
                                     'Cards', 'Login')
        """)
        for r in rows:
            name = r.get("template_name") or ""
            tid = r.get("template_id")
            if not tid:
                continue
            if name == "Standard":
                REGION_TMPL_STANDARD = tid; _set("REGION_TMPL_STANDARD", tid)
            elif "Interactive Report" in name:
                REGION_TMPL_IR = tid; _set("REGION_TMPL_IR", tid)
            elif "Blank" in name:
                REGION_TMPL_BLANK = tid; _set("REGION_TMPL_BLANK", tid)
            elif "Buttons" in name:
                REGION_TMPL_BUTTONS = tid; _set("REGION_TMPL_BUTTONS", tid)
            elif "Cards" in name:
                REGION_TMPL_CARDS = tid; _set("REGION_TMPL_CARDS", tid)
            elif name == "Login":
                REGION_TMPL_LOGIN = tid; _set("REGION_TMPL_LOGIN", tid)

        rows = db.execute_query("""
            SELECT template_name, template_id FROM apex_application_templates
             WHERE theme_number = 42 AND template_type = 'BUTTON'
               AND template_name IN ('Text', 'Icon')
        """)
        for r in rows:
            name = r.get("template_name") or ""
            tid = r.get("template_id")
            if not tid:
                continue
            if name == "Text":
                BTN_TMPL_TEXT = tid; _set("BTN_TMPL_TEXT", tid)
            elif name == "Icon":
                BTN_TMPL_ICON = tid; _set("BTN_TMPL_ICON", tid)

        rows = db.execute_query("""
            SELECT template_name, template_id FROM apex_application_templates
             WHERE theme_number = 42 AND template_type = 'FIELD'
               AND template_name IN ('Optional', 'Required')
        """)
        for r in rows:
            name = r.get("template_name") or ""
            tid = r.get("template_id")
            if not tid:
                continue
            if name == "Optional":
                LABEL_OPTIONAL = tid; _set("LABEL_OPTIONAL", tid)
            elif name == "Required":
                LABEL_REQUIRED = tid; _set("LABEL_REQUIRED", tid)

        rows = db.execute_query("""
            SELECT theme_style_id FROM apex_application_theme_styles
             WHERE theme_number = 42 AND theme_style_name LIKE '%Redwood%'
               AND rownum = 1
        """)
        if rows and rows[0].get("theme_style_id"):
            THEME_STYLE_ID = rows[0]["theme_style_id"]
            _set("THEME_STYLE_ID", THEME_STYLE_ID)

        rows = db.execute_query("""
            SELECT template_name, template_id FROM apex_application_templates
             WHERE theme_number = 42 AND template_type = 'LIST'
               AND template_name IN ('Side Navigation Menu',
                                     'Top Navigation Menu', 'Navigation Bar')
        """)
        for r in rows:
            name = r.get("template_name") or ""
            tid = r.get("template_id")
            if not tid:
                continue
            if "Side" in name:
                LIST_TMPL_SIDE_NAV = tid; _set("LIST_TMPL_SIDE_NAV", tid)
            elif "Top" in name:
                LIST_TMPL_TOP_NAV = tid; _set("LIST_TMPL_TOP_NAV", tid)
            elif "Navigation Bar" in name:
                LIST_TMPL_NAVBAR = tid; _set("LIST_TMPL_NAVBAR", tid)

    except Exception as e:
        _log.warning("Template discovery failed: %s", e)

    return discovered
