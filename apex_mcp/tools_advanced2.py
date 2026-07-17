"""Phase 4 advanced batch 2: bulk_add_items + extra composite regions.

Contains the remaining advanced composite tools that didn't fit tools_advanced.py:
* bulk_add_items — add many form items to a region in one call.

The external repo's ``add_master_detail``, ``add_faceted_search``,
``add_chart_drilldown`` and ``add_file_upload`` tools are larger compositions
(~200 lines each); they are deferred to a later batch. They can be composed
today by calling existing tools in sequence (e.g. two ``add_region(type="ir")``
calls for master-detail).
"""
from __future__ import annotations

from typing import Any

from .db import db_apex
from .ids import ids
from .session import session, ItemInfo
from .templates import (
    ITEM_TEXT, ITEM_NUMBER, ITEM_DATE, ITEM_SELECT,
    ITEM_TEXTAREA, ITEM_HIDDEN, ITEM_YES_NO, ITEM_PASSWORD,
    LABEL_OPTIONAL, LABEL_REQUIRED,
)
from .utils import _esc, _blk


def bulk_add_items(
    page_id: int,
    region_name: str,
    items: list[dict[str, Any]],
    start_sequence: int = 10,
) -> dict:
    """Add multiple form items to a region in one call.

    Each dict in ``items`` supports: name (required, auto-prefixed with P{page_id}_),
    label, type (text|number|date|select|textarea|hidden|yes_no|password),
    required, lov (SQL for select), default, placeholder, colspan.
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

    type_map = {
        "text": ITEM_TEXT, "number": ITEM_NUMBER, "date": ITEM_DATE,
        "select": ITEM_SELECT, "textarea": ITEM_TEXTAREA, "hidden": ITEM_HIDDEN,
        "yes_no": ITEM_YES_NO, "password": ITEM_PASSWORD,
    }
    items_created: list[str] = []
    errors: list[str] = []
    seq = start_sequence
    prefix = f"P{page_id}_"

    for item in items:
        raw_name = item.get("name", "")
        if not raw_name:
            errors.append("Skipped item with no name")
            continue
        item_name = raw_name.upper() if raw_name.upper().startswith(prefix) else f"{prefix}{raw_name.upper()}"
        label = item.get("label") or raw_name.replace("_", " ").title()
        item_type = type_map.get(item.get("type", "text"), ITEM_TEXT)
        label_tmpl = LABEL_REQUIRED if item.get("required") else LABEL_OPTIONAL
        lov = item.get("lov", "")
        default = item.get("default", "")
        placeholder = item.get("placeholder", "")
        colspan = item.get("colspan", 1)

        try:
            item_id = ids.next(f"bulk_item_{page_id}_{raw_name.lower()}")
            lov_line = (
                f",p_lov=>'{_esc(lov)}'\n,p_lov_display_null=>'YES'"
                "\n,p_lov_null_text=>'- Select -'"
                if lov else ""
            )
            default_line = f",p_item_default=>'{_esc(default)}'" if default else ""
            placeholder_line = f",p_placeholder=>'{_esc(placeholder)}'" if placeholder else ""
            colspan_line = f",p_grid_column_span=>{colspan}" if colspan and colspan > 1 else ""
            date_attrs = (
                ",p_attributes=>wwv_flow_t_plugin_attributes(wwv_flow_t_varchar2("
                "'display_as','POPUP','max_date','NONE','min_date','NONE',"
                "'multiple_months','N','show_time','N','use_defaults','Y')).to_clob"
            ) if item_type == ITEM_DATE else ""

            db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_item(
 p_id=>wwv_flow_imp.id({item_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_flow_step_id=>{page_id}
,p_name=>'{_esc(item_name)}'
,p_item_sequence=>{seq}
,p_item_plug_id=>wwv_flow_imp.id({region_id})
,p_prompt=>'{_esc(label)}'
,p_display_as=>'{item_type}'
,p_label_alignment=>'RIGHT'
,p_field_template=>{label_tmpl}
,p_item_template_options=>'#DEFAULT#'
{lov_line}
{default_line}
{placeholder_line}
{colspan_line}
{date_attrs}
);"""))
            session.items[item_name] = ItemInfo(
                item_id=item_id, page_id=page_id,
                item_name=item_name, item_type=item_type,
            )
            items_created.append(item_name)
            session.track_component("item", item_id)
            seq += 10
        except Exception as e:
            errors.append(f"{item_name}: {e}")

    return {
        "ok": len(errors) == 0,
        "items_created": items_created,
        "errors": errors,
        "count": len(items_created),
    }
