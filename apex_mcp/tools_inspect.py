"""Read-only inspection tools ported from the external apex-mcp repo (MIT).

All tools are pure queries against APEX and Oracle dictionary views — no writes,
no dry-run gate needed, no protocol concerns. They expand Claude's visibility
into APEX state and the underlying schema.

Adaptations from the source:
* Uses ``db_apex`` (our pool-backed ``Database``) instead of ``db`` (their single-conn ``ConnectionManager``).
* Returns ``dict`` not JSON string (FastMCP serialises for us).
* Uses our lowercase column-key convention everywhere.
* Uses ``db_apex.safe_col`` where the external repo hardcoded columns that may
  not exist on every APEX version.
"""
from __future__ import annotations

import threading
import time
from typing import Optional

from .db import db_apex

# Module-level TTL cache for describe_table to avoid hammering dictionary views.
_describe_cache: dict[str, tuple[float, dict]] = {}
_describe_cache_lock = threading.Lock()
_CACHE_TTL = 300  # 5 min


def clear_schema_cache() -> None:
    """Drop the describe_table cache. Call after DDL changes."""
    with _describe_cache_lock:
        _describe_cache.clear()


# ── Schema discovery ─────────────────────────────────────────────────────────

def list_tables(
    pattern: str = "%",
    include_columns: bool = True,
    object_type: str = "TABLE",
) -> dict:
    """List tables/views in the current schema with optional column detail."""
    ot = object_type.upper()
    if ot not in ("TABLE", "VIEW", "ALL"):
        return {"ok": False, "error": "object_type must be 'TABLE', 'VIEW', or 'ALL'."}

    try:
        if ot == "TABLE":
            sql = """
                SELECT table_name AS object_name, 'TABLE' AS object_type, num_rows
                  FROM user_tables WHERE table_name LIKE :pattern ORDER BY table_name
            """
        elif ot == "VIEW":
            sql = """
                SELECT view_name AS object_name, 'VIEW' AS object_type, NULL AS num_rows
                  FROM user_views WHERE view_name LIKE :pattern ORDER BY view_name
            """
        else:
            sql = """
                SELECT table_name AS object_name, 'TABLE' AS object_type, num_rows
                  FROM user_tables WHERE table_name LIKE :pattern
                UNION ALL
                SELECT view_name AS object_name, 'VIEW' AS object_type, NULL AS num_rows
                  FROM user_views WHERE view_name LIKE :pattern
                ORDER BY 1
            """

        object_rows = db_apex.execute_query(sql, {"pattern": pattern.upper()})

        if not include_columns:
            return {"ok": True, "data": object_rows, "count": len(object_rows)}

        col_rows = db_apex.execute_query("""
            SELECT table_name, column_name, data_type, nullable,
                   data_length, data_precision, data_scale, column_id
              FROM user_tab_columns
             WHERE table_name LIKE :pattern
             ORDER BY table_name, column_id
        """, {"pattern": pattern.upper()})

        cols_by_table: dict[str, list[dict]] = {}
        for c in col_rows:
            cols_by_table.setdefault(c["table_name"], []).append({
                "column_name": c["column_name"],
                "data_type": c["data_type"],
                "nullable": c["nullable"],
                "data_length": c["data_length"],
                "data_precision": c["data_precision"],
            })

        result = [
            {**r, "columns": cols_by_table.get(r["object_name"], [])}
            for r in object_rows
        ]
        return {"ok": True, "data": result, "count": len(result)}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def describe_table(table_name: str, force_refresh: bool = False) -> dict:
    """Full metadata for a table: columns, PK, FKs, indexes, sequences, triggers, row count."""
    upper_name = table_name.upper().strip()

    if not force_refresh:
        with _describe_cache_lock:
            cached = _describe_cache.get(upper_name)
            if cached:
                ts, result = cached
                if time.time() - ts < _CACHE_TTL:
                    return result

    try:
        # Last updated: 2026-04-28 — removed data_default (LONG datatype) which
        # python-oracledb can't return alongside other columns without a
        # roundtrip through TO_LOB. Caused ORA-00932 LONG/CHAR mismatch.
        col_rows = db_apex.execute_query("""
            SELECT column_name, data_type, data_length, data_precision, data_scale,
                   nullable, column_id
              FROM user_tab_columns
             WHERE table_name = :tname
             ORDER BY column_id
        """, {"tname": upper_name})

        if not col_rows:
            return {"ok": False, "error": f"Table '{upper_name}' not found or has no columns."}

        pk_rows = db_apex.execute_query("""
            SELECT constraint_name FROM user_constraints
             WHERE table_name = :tname AND constraint_type = 'P'
        """, {"tname": upper_name})
        primary_key: Optional[dict] = None
        if pk_rows:
            pk_name = pk_rows[0]["constraint_name"]
            pk_col_rows = db_apex.execute_query("""
                SELECT column_name FROM user_cons_columns
                 WHERE constraint_name = :cname ORDER BY position
            """, {"cname": pk_name})
            primary_key = {
                "constraint_name": pk_name,
                "columns": [r["column_name"] for r in pk_col_rows],
            }

        fk_rows = db_apex.execute_query("""
            SELECT c.constraint_name, r.table_name AS references_table
              FROM user_constraints c
              JOIN user_constraints r ON r.constraint_name = c.r_constraint_name
             WHERE c.table_name = :tname AND c.constraint_type = 'R'
             ORDER BY c.constraint_name
        """, {"tname": upper_name})
        foreign_keys = []
        for fk in fk_rows:
            name = fk["constraint_name"]
            fk_cols = db_apex.execute_query("""
                SELECT column_name FROM user_cons_columns
                 WHERE constraint_name = :cname ORDER BY position
            """, {"cname": name})
            pk_cols = db_apex.execute_query("""
                SELECT cc.column_name
                  FROM user_constraints c
                  JOIN user_cons_columns cc ON cc.constraint_name = c.r_constraint_name
                 WHERE c.constraint_name = :cname
                 ORDER BY cc.position
            """, {"cname": name})
            foreign_keys.append({
                "constraint_name": name,
                "columns": [r["column_name"] for r in fk_cols],
                "references_table": fk["references_table"],
                "references_columns": [r["column_name"] for r in pk_cols],
            })

        idx_rows = db_apex.execute_query("""
            SELECT index_name, uniqueness FROM user_indexes
             WHERE table_name = :tname ORDER BY index_name
        """, {"tname": upper_name})
        indexes = []
        for idx in idx_rows:
            idx_cols = db_apex.execute_query("""
                SELECT column_name FROM user_ind_columns
                 WHERE index_name = :iname ORDER BY column_position
            """, {"iname": idx["index_name"]})
            indexes.append({
                "index_name": idx["index_name"],
                "uniqueness": idx["uniqueness"],
                "columns": [r["column_name"] for r in idx_cols],
            })

        seq_rows = db_apex.execute_query("""
            SELECT sequence_name, min_value, max_value, increment_by,
                   cycle_flag, order_flag, cache_size, last_number
              FROM user_sequences
             WHERE sequence_name LIKE :prefix OR sequence_name LIKE :suffix
             ORDER BY sequence_name
        """, {"prefix": upper_name + "%", "suffix": "%" + upper_name})

        trg_rows = db_apex.execute_query("""
            SELECT trigger_name, trigger_type, triggering_event, status
              FROM user_triggers WHERE table_name = :tname ORDER BY trigger_name
        """, {"tname": upper_name})

        rc_rows = db_apex.execute_query(
            "SELECT num_rows FROM user_tables WHERE table_name = :tname",
            {"tname": upper_name},
        )

        result = {
            "ok": True,
            "table_name": upper_name,
            "columns": col_rows,
            "primary_key": primary_key,
            "foreign_keys": foreign_keys,
            "indexes": indexes,
            "sequences": seq_rows,
            "triggers": trg_rows,
            "row_count": rc_rows[0]["num_rows"] if rc_rows else None,
        }

        with _describe_cache_lock:
            _describe_cache[upper_name] = (time.time(), result)
        return result
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ── App / page inventory ─────────────────────────────────────────────────────

def list_pages(application_id: int) -> dict:
    """Enumerate pages in an APEX application."""
    try:
        rows = db_apex.execute_query("""
            SELECT page_id, page_name, page_mode, authorization_scheme,
                   TO_CHAR(created_on, 'YYYY-MM-DD HH24:MI') AS created_on,
                   TO_CHAR(last_updated_on, 'YYYY-MM-DD HH24:MI') AS updated_on
              FROM apex_application_pages
             WHERE application_id = :app_id
             ORDER BY page_id
        """, {"app_id": application_id})
        return {"ok": True, "data": rows, "count": len(rows)}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def get_app_details(application_id: int) -> dict:
    """Full APEX app metadata: settings, pages, items, processes, auth, nav lists, LOVs.

    Last updated: 2026-04-28 — replaced theme_id/theme_name (don't exist on
    APEX 24.2) with theme_number/themes (the actual columns).
    """
    try:
        apps = db_apex.execute_query("""
            SELECT application_id, application_name, alias,
                   build_status, availability_status,
                   compatibility_mode, owner, pages,
                   TO_CHAR(created_on, 'YYYY-MM-DD HH24:MI') AS created_on,
                   TO_CHAR(last_updated_on, 'YYYY-MM-DD HH24:MI') AS last_updated_on,
                   theme_number, themes, authentication_scheme, home_link, login_url
              FROM apex_applications WHERE application_id = :app_id
        """, {"app_id": application_id})
        if not apps:
            return {"ok": False, "error": f"Application {application_id} not found."}

        pages = db_apex.execute_query("""
            SELECT page_id, page_name, page_mode, authorization_scheme
              FROM apex_application_pages WHERE application_id = :app_id ORDER BY page_id
        """, {"app_id": application_id})

        # Last updated: 2026-04-28 — apex_application_items columns renamed
        # in APEX 24.2: item_scope→scope, item_protection_level→session_state_protection,
        # item_data_type→data_type, item_default removed (no longer exposed).
        app_items = db_apex.execute_query("""
            SELECT item_name, scope AS item_scope,
                   session_state_protection AS item_protection_level,
                   data_type AS item_data_type
              FROM apex_application_items WHERE application_id = :app_id ORDER BY item_name
        """, {"app_id": application_id})

        app_procs = db_apex.execute_query("""
            SELECT process_name, process_type, process_sequence, process_point, condition_type
              FROM apex_application_processes
             WHERE application_id = :app_id ORDER BY process_sequence
        """, {"app_id": application_id})

        auth_schemes = db_apex.execute_query("""
            SELECT authorization_scheme_name, scheme_type AS authorization_scheme_type,
                   error_message, caching
              FROM apex_application_authorization
             WHERE application_id = :app_id ORDER BY authorization_scheme_name
        """, {"app_id": application_id})

        # Last updated: 2026-04-28 — APEX 24.2 apex_application_lists no longer
        # exposes list_status/created_on/updated_on; only list_name and
        # last_updated_on remain. Same for apex_application_lov → apex_application_lovs.
        nav_lists = db_apex.execute_query("""
            SELECT list_name,
                   TO_CHAR(last_updated_on, 'YYYY-MM-DD') AS updated_on
              FROM apex_application_lists WHERE application_id = :app_id ORDER BY list_name
        """, {"app_id": application_id})

        lovs = db_apex.execute_query("""
            SELECT list_of_values_name AS lov_name, source_type,
                   list_of_values_query AS lov_query
              FROM apex_application_lovs WHERE application_id = :app_id
             ORDER BY list_of_values_name
        """, {"app_id": application_id})

        return {
            "ok": True,
            "app": apps[0],
            "pages": pages,
            "page_count": len(pages),
            "application_items": app_items,
            "application_processes": app_procs,
            "authorization_schemes": auth_schemes,
            "navigation_lists": nav_lists,
            "lovs": lovs,
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


def list_regions(application_id: int, page_id: int) -> dict:
    """All regions on a page with type, source, sequence, condition.

    Last updated: 2026-04-28 — replaced region_template (doesn't exist on APEX
    24.2) with template (the actual column).
    """
    try:
        parent_col = db_apex.safe_col("APEX_APPLICATION_PAGE_REGIONS", "PARENT_REGION")
        tmpl_opts_col = db_apex.safe_col("APEX_APPLICATION_PAGE_REGIONS", "REGION_TEMPLATE_OPTIONS")
        rows = db_apex.execute_query(f"""
            SELECT region_id, region_name,
                   source_type AS region_type,
                   display_sequence, display_column,
                   source_type, region_source, authorization_scheme,
                   condition_type, condition_expression1, condition_expression2,
                   template AS region_template,
                   {tmpl_opts_col} AS template_options,
                   {parent_col} AS parent_region
              FROM apex_application_page_regions
             WHERE application_id = :app_id AND page_id = :page_id
             ORDER BY display_sequence
        """, {"app_id": application_id, "page_id": page_id})
        return {"ok": True, "data": rows, "count": len(rows)}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def list_items(application_id: int, page_id: int, region_name: str = "") -> dict:
    """All page items, optionally filtered by region.

    Last updated: 2026-04-28 — replaced columns that no longer exist on APEX
    24.2: item_sequence → display_sequence, process_value_column → item_source,
    colspan → column_span. Removed item_is_persistent (no longer exposed).
    """
    try:
        params: dict = {"app_id": application_id, "page_id": page_id}
        region_filter = ""
        if region_name:
            region_filter = "AND UPPER(region) = UPPER(:region_name)"
            params["region_name"] = region_name

        rows = db_apex.execute_query(f"""
            SELECT item_name, label AS item_label, display_as AS item_type,
                   display_sequence AS sequence, region,
                   item_default AS default_value,
                   item_source AS source_column, format_mask,
                   lov_definition, placeholder,
                   column_span AS colspan, item_css_classes,
                   condition_type, condition_expression1
              FROM apex_application_page_items
             WHERE application_id = :app_id AND page_id = :page_id
               {region_filter}
             ORDER BY display_sequence
        """, params)
        return {"ok": True, "data": rows, "count": len(rows)}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def list_lovs(application_id: int) -> dict:
    """All shared LOVs for an application.

    Last updated: 2026-04-28 — switched from apex_application_lov (singular,
    doesn't exist on APEX 24.2) to apex_application_lovs (plural, real view).
    Renamed lov_name → list_of_values_name to match column. Removed
    created_on/updated_on (not present on this view).
    """
    try:
        rows = db_apex.execute_query("""
            SELECT list_of_values_name AS lov_name,
                   lov_type, source_type,
                   list_of_values_query AS lov_query
              FROM apex_application_lovs
             WHERE application_id = :app_id ORDER BY list_of_values_name
        """, {"app_id": application_id})
        return {"ok": True, "data": rows, "count": len(rows)}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def list_auth_schemes(application_id: int) -> dict:
    """All authorization schemes for an application.

    Last updated: 2026-04-28 — replaced authorization_scheme_type → scheme_type
    (the actual column on APEX 24.2; old name caused ORA-00904).
    """
    try:
        rows = db_apex.execute_query("""
            SELECT authorization_scheme_name, scheme_type AS authorization_scheme_type,
                   attribute_01, error_message, caching
              FROM apex_application_authorization
             WHERE application_id = :app_id
             ORDER BY authorization_scheme_name
        """, {"app_id": application_id})
        return {"ok": True, "data": rows, "count": len(rows)}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def list_processes(application_id: int, page_id: int) -> dict:
    """All server-side processes on a page.

    Last updated: 2026-04-28 — replaced process_sql → process_source,
    error_message → process_error_message (the real APEX 24.2 columns).
    process_sequence is fine since it's a column (verified via dictionary).
    """
    try:
        # process_sequence may be exposed as execution_sequence on some versions.
        seq_col = db_apex.safe_col("APEX_APPLICATION_PAGE_PROC", "PROCESS_SEQUENCE",
                                   fallback="EXECUTION_SEQUENCE")
        rows = db_apex.execute_query(f"""
            SELECT process_name, process_type, {seq_col} AS process_sequence,
                   process_point, process_source AS process_sql,
                   condition_type, condition_expression1, condition_expression2,
                   process_error_message AS error_message,
                   success_message, when_button_pressed
              FROM apex_application_page_proc
             WHERE application_id = :app_id AND page_id = :page_id
             ORDER BY {seq_col}
        """, {"app_id": application_id, "page_id": page_id})
        return {"ok": True, "data": rows, "count": len(rows)}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def list_dynamic_actions(application_id: int, page_id: int) -> dict:
    """Dynamic Actions on a page, each with their nested action steps.

    Last updated: 2026-04-28 — APEX 24.2 renamed several columns on
    apex_application_page_da: dynamic_action_id removed, event →
    when_event_name, triggering_element → when_element,
    triggering_element_type → when_selection_type,
    fire_on_page_load → execution_immediate.
    """
    try:
        events = db_apex.execute_query("""
            SELECT dynamic_action_id, dynamic_action_name,
                   when_event_name AS event,
                   when_element AS triggering_element,
                   when_selection_type AS triggering_element_type,
                   condition_type, when_condition AS condition_expression1,
                   execution_immediate AS fire_on_page_load
              FROM apex_application_page_da
             WHERE application_id = :app_id AND page_id = :page_id
             ORDER BY dynamic_action_name
        """, {"app_id": application_id, "page_id": page_id})

        acts = db_apex.execute_query("""
            SELECT dynamic_action_id, action_name, action_sequence,
                   affected_elements, affected_elements_type,
                   init_javascript_code AS javascript_code, attribute_01
              FROM apex_application_page_da_acts
             WHERE application_id = :app_id AND page_id = :page_id
             ORDER BY dynamic_action_id, action_sequence
        """, {"app_id": application_id, "page_id": page_id})

        acts_by_da: dict[str, list] = {}
        for a in acts:
            acts_by_da.setdefault(str(a["dynamic_action_id"]), []).append(a)

        result = []
        for ev in events:
            ev_copy = dict(ev)
            ev_copy["actions"] = acts_by_da.get(str(ev["dynamic_action_id"]), [])
            result.append(ev_copy)
        return {"ok": True, "data": result, "count": len(result)}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def describe_page(application_id: int, page_id: int) -> dict:
    """Compact structured summary of a page, with component counts. Good first read.

    Last updated: 2026-04-28 — replaced columns that no longer exist on APEX
    24.2: region_type → source_type, item_sequence → display_sequence,
    button_condition_type → condition_type, display_sequence → button_sequence
    (for buttons), process_sql → process_source, event → when_event_name.
    """
    try:
        pages = db_apex.execute_query("""
            SELECT page_id, page_name, page_template, page_group,
                   authorization_scheme, page_mode
              FROM apex_application_pages
             WHERE application_id = :app_id AND page_id = :page_id
        """, {"app_id": application_id, "page_id": page_id})
        if not pages:
            return {"ok": False, "error": f"Page {page_id} not found in app {application_id}."}

        regions = db_apex.execute_query("""
            SELECT region_id, region_name, source_type AS region_type,
                   display_sequence, source_type, region_source
              FROM apex_application_page_regions
             WHERE application_id = :app_id AND page_id = :page_id
             ORDER BY display_sequence
        """, {"app_id": application_id, "page_id": page_id})
        for r in regions:
            src = r.get("region_source") or ""
            if len(str(src)) > 200:
                r["region_source"] = str(src)[:200] + "..."

        items = db_apex.execute_query("""
            SELECT item_name, display_as AS item_type, display_sequence,
                   region_id, label, lov_definition, item_default
              FROM apex_application_page_items
             WHERE application_id = :app_id AND page_id = :page_id
             ORDER BY display_sequence
        """, {"app_id": application_id, "page_id": page_id})

        buttons = db_apex.execute_query("""
            SELECT button_name, label, button_action, button_sequence AS display_sequence,
                   button_position, condition_type AS button_condition_type
              FROM apex_application_page_buttons
             WHERE application_id = :app_id AND page_id = :page_id
             ORDER BY button_sequence
        """, {"app_id": application_id, "page_id": page_id})

        processes = db_apex.execute_query("""
            SELECT process_name, process_type, process_point,
                   execution_sequence AS process_sequence,
                   process_source AS process_sql
              FROM apex_application_page_proc
             WHERE application_id = :app_id AND page_id = :page_id
             ORDER BY execution_sequence
        """, {"app_id": application_id, "page_id": page_id})

        das = db_apex.execute_query("""
            SELECT dynamic_action_name, when_event_name AS triggering_event,
                   when_element AS triggering_element,
                   when_selection_type AS triggering_element_type
              FROM apex_application_page_da
             WHERE application_id = :app_id AND page_id = :page_id
             ORDER BY dynamic_action_name
        """, {"app_id": application_id, "page_id": page_id})

        return {
            "ok": True,
            "app_id": application_id,
            "page": pages[0],
            "regions": regions,
            "items": items,
            "buttons": buttons,
            "processes": processes,
            "dynamic_actions": das,
            "summary": {
                "regions": len(regions), "items": len(items),
                "buttons": len(buttons), "processes": len(processes),
                "dynamic_actions": len(das),
            },
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


def get_page_details(application_id: int, page_id: int) -> dict:
    """Full page read: metadata, regions, items (joined to region), buttons, processes,
    dynamic actions with nested steps, computations, validations.

    Prefer this over describe_page when you need to actually manipulate components.

    Last updated: 2026-04-28 — fixed css_inline → inline_css (the column was
    renamed in APEX 24.2; old name caused ORA-00904).
    """
    try:
        pages = db_apex.execute_query("""
            SELECT page_id, page_name, page_mode, page_template, authorization_scheme,
                   javascript_code, inline_css, help_text, reload_on_submit,
                   warn_on_unsaved_changes
              FROM apex_application_pages
             WHERE application_id = :app_id AND page_id = :page_id
        """, {"app_id": application_id, "page_id": page_id})
        if not pages:
            return {"ok": False, "error": f"Page {page_id} not found in app {application_id}."}

        regions = db_apex.execute_query("""
            SELECT region_id, region_name, source_type AS region_type,
                   display_sequence, display_column,
                   source_type, region_source, authorization_scheme,
                   condition_type, condition_expression1, condition_expression2,
                   template AS region_template
              FROM apex_application_page_regions
             WHERE application_id = :app_id AND page_id = :page_id
             ORDER BY display_sequence
        """, {"app_id": application_id, "page_id": page_id})

        items = db_apex.execute_query("""
            SELECT i.item_name, i.label AS item_label, i.display_as AS item_type,
                   i.display_sequence AS sequence, r.region_name AS region,
                   i.item_default AS default_value, i.item_source AS source_column,
                   i.format_mask, i.lov_definition, i.placeholder
              FROM apex_application_page_items i
              LEFT JOIN apex_application_page_regions r
                     ON r.application_id = i.application_id
                    AND r.page_id = i.page_id AND r.region_id = i.region_id
             WHERE i.application_id = :app_id AND i.page_id = :page_id
             ORDER BY i.display_sequence
        """, {"app_id": application_id, "page_id": page_id})

        buttons = db_apex.execute_query("""
            SELECT button_name, label AS button_label, button_action,
                   button_sequence AS sequence, region, button_position,
                   button_is_hot, redirect_url, condition_type, condition_expression1
              FROM apex_application_page_buttons
             WHERE application_id = :app_id AND page_id = :page_id
             ORDER BY button_sequence
        """, {"app_id": application_id, "page_id": page_id})

        processes = db_apex.execute_query("""
            SELECT process_name, process_type,
                   execution_sequence AS process_sequence,
                   process_point, process_source AS process_sql,
                   condition_type, condition_expression1,
                   process_error_message AS error_message, success_message
              FROM apex_application_page_proc
             WHERE application_id = :app_id AND page_id = :page_id
             ORDER BY execution_sequence
        """, {"app_id": application_id, "page_id": page_id})

        da_rows = db_apex.execute_query("""
            SELECT e.dynamic_action_name, e.when_event_name AS triggering_event,
                   e.when_element AS triggering_element,
                   e.when_selection_type AS triggering_element_type,
                   e.condition_type, e.when_condition AS condition_expression1,
                   e.execution_immediate AS fire_on_page_load,
                   a.action_name AS action, a.action_sequence AS action_seq,
                   a.attribute_01
              FROM apex_application_page_da e
              LEFT JOIN apex_application_page_da_acts a
                ON a.application_id = e.application_id AND a.page_id = e.page_id
               AND a.dynamic_action_id = e.dynamic_action_id
             WHERE e.application_id = :app_id AND e.page_id = :page_id
             ORDER BY e.dynamic_action_name, a.action_sequence
        """, {"app_id": application_id, "page_id": page_id})

        da_events: list[dict] = []
        seen: dict[str, dict] = {}
        for r in da_rows:
            name = r.get("dynamic_action_name") or ""
            if name not in seen:
                ev = {
                    "dynamic_action_name": name,
                    "triggering_event": r.get("triggering_event"),
                    "triggering_element": r.get("triggering_element"),
                    "triggering_element_type": r.get("triggering_element_type"),
                    "condition_type": r.get("condition_type"),
                    "condition_expression1": r.get("condition_expression1"),
                    "fire_on_page_load": r.get("fire_on_page_load"),
                    "actions": [],
                }
                seen[name] = ev
                da_events.append(ev)
            seen[name]["actions"].append({
                "action": r.get("action"),
                "sequence": r.get("action_seq"),
                "attribute_01": r.get("attribute_01"),
            })

        computations = db_apex.execute_query("""
            SELECT item_name, computation_type, computation,
                   execution_sequence AS computation_sequence,
                   computation_point, condition_type
              FROM apex_application_page_comp
             WHERE application_id = :app_id AND page_id = :page_id
             ORDER BY execution_sequence
        """, {"app_id": application_id, "page_id": page_id})

        validations = db_apex.execute_query("""
            SELECT validation_name, validation_type,
                   validation_expression1 AS validation, validation_sequence,
                   validation_failure_text AS error_message,
                   condition_type, associated_item
              FROM apex_application_page_val
             WHERE application_id = :app_id AND page_id = :page_id
             ORDER BY validation_sequence
        """, {"app_id": application_id, "page_id": page_id})

        return {
            "ok": True,
            "page": pages[0],
            "regions": regions,
            "items": items,
            "buttons": buttons,
            "processes": processes,
            "dynamic_actions": da_events,
            "computations": computations,
            "validations": validations,
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ── Schema relationships ─────────────────────────────────────────────────────

def detect_relationships(tables: list[str]) -> dict:
    """Detect FK relationships among a set of tables and suggest APEX components.

    Returns each FK with from/to columns, internal/external flag, and a component
    suggestion (``master_detail`` or ``select_lov``) based on row-count heuristics.
    """
    if not tables:
        return {"ok": False, "error": "At least one table name is required."}
    upper = [t.upper() for t in tables]
    upper_set = set(upper)

    try:
        all_fks: list[dict] = []
        for tbl in upper:
            fk_rows = db_apex.execute_query("""
                SELECT c.constraint_name, cc.column_name AS from_column,
                       rc.table_name AS to_table, rcc.column_name AS to_column
                  FROM user_constraints c
                  JOIN user_cons_columns cc ON cc.constraint_name = c.constraint_name AND cc.position = 1
                  JOIN user_constraints rc ON rc.constraint_name = c.r_constraint_name
                  JOIN user_cons_columns rcc ON rcc.constraint_name = rc.constraint_name AND rcc.position = 1
                 WHERE c.table_name = :tname AND c.constraint_type = 'R'
                 ORDER BY c.constraint_name
            """, {"tname": tbl})
            for r in fk_rows:
                all_fks.append({
                    "from_table": tbl,
                    "from_column": r["from_column"],
                    "to_table": r["to_table"],
                    "to_column": r["to_column"],
                    "constraint_name": r["constraint_name"],
                })

        seen: set[str] = set()
        unique: list[dict] = []
        for fk in all_fks:
            if fk["constraint_name"] not in seen:
                seen.add(fk["constraint_name"])
                unique.append(fk)

        involved = upper_set | {fk["to_table"] for fk in unique}
        row_counts: dict[str, int] = {}
        for t in involved:
            rc = db_apex.execute_query(
                "SELECT num_rows FROM user_tables WHERE table_name = :t", {"t": t}
            )
            row_counts[t] = int(rc[0]["num_rows"] or 0) if rc else 0

        relationships, suggestions = [], []
        for fk in unique:
            from_tbl, to_tbl = fk["from_table"], fk["to_table"]
            internal = to_tbl in upper_set
            from_rows, to_rows = row_counts.get(from_tbl, 0), row_counts.get(to_tbl, 0)

            if internal and to_rows > 0 and from_rows >= to_rows:
                suggested = "master_detail"
                txt = f"{from_tbl} -> {to_tbl}: consider master-detail page"
            elif internal:
                suggested = "select_lov"
                txt = f"{from_tbl} -> {to_tbl}: consider select LOV on {fk['from_column']}"
            else:
                suggested = "select_lov"
                txt = f"{from_tbl} -> {to_tbl}: external reference; add select LOV for {fk['from_column']}"

            relationships.append({**fk, "internal": internal, "suggested_component": suggested})
            suggestions.append(txt)

        return {"ok": True, "tables": upper, "relationships": relationships, "suggestions": suggestions}
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ── App export, diff, validate ───────────────────────────────────────────────

def export_app(application_id: int, output_path: str = "") -> dict:
    """Export an APEX application as a SQL script via ``apex_export.get_application``.

    If ``output_path`` is provided, writes the full script to that file and
    returns a 500-char preview. Otherwise returns just the preview.

    Last updated: 2026-04-28 — switched from a SELECT against
    TABLE(apex_export.get_application(...)) to an anonymous PL/SQL block that
    captures the export into an OUT CLOB. The TABLE() form raised ORA-14552
    "cannot perform a DDL, commit or rollback inside a query or DML" because
    apex_export.get_application internally COMMITs and the SELECT path
    forbids that. The PL/SQL block tolerates the internal commit.
    """
    try:
        plsql = """
            DECLARE
                l_files apex_t_export_files;
                l_clob  CLOB;
            BEGIN
                l_files := apex_export.get_application(
                    p_application_id         => :app_id,
                    p_split                  => FALSE,
                    p_with_date              => TRUE,
                    p_with_ir_public_reports => FALSE
                );
                IF l_files.COUNT > 0 THEN
                    l_clob := l_files(1).contents;
                END IF;
                :out_clob := l_clob;
            END;
        """
        content = db_apex.execute_plsql_clob(plsql, {"app_id": application_id}) or ""
        if not content:
            return {"ok": False, "error": f"No export data returned for application {application_id}."}

        result = {
            "ok": True,
            "app_id": application_id,
            "file_name": f"f{application_id}.sql",
            "content_size_chars": len(content),
            "content_preview": content[:500],
        }
        if output_path:
            with open(output_path, "w", encoding="utf-8") as fh:
                fh.write(content)
            result["saved_to"] = output_path
        return result
    except Exception as e:
        return {"ok": False, "error": str(e)}


def diff_app(app_id_1: int, app_id_2: int) -> dict:
    """Compare two APEX apps by pages, regions, and items (normalised item names)."""
    import re as _re
    _prefix = _re.compile(r"^P\d+_", _re.IGNORECASE)

    def _app_info(aid: int):
        rows = db_apex.execute_query("""
            SELECT application_id, application_name, pages AS page_count
              FROM apex_applications WHERE application_id = :app_id
        """, {"app_id": aid})
        return rows[0] if rows else None

    try:
        info_1, info_2 = _app_info(app_id_1), _app_info(app_id_2)
        if info_1 is None:
            return {"ok": False, "error": f"Application {app_id_1} not found."}
        if info_2 is None:
            return {"ok": False, "error": f"Application {app_id_2} not found."}

        def _pages(aid: int):
            return db_apex.execute_query("""
                SELECT page_id, page_name FROM apex_application_pages
                 WHERE application_id = :a ORDER BY page_id
            """, {"a": aid})

        p1 = {int(r["page_id"]): r["page_name"] or "" for r in _pages(app_id_1)}
        p2 = {int(r["page_id"]): r["page_name"] or "" for r in _pages(app_id_2)}
        p1_ids, p2_ids = set(p1), set(p2)

        pages_only_1 = [{"page_id": i, "page_name": p1[i]} for i in sorted(p1_ids - p2_ids)]
        pages_only_2 = [{"page_id": i, "page_name": p2[i]} for i in sorted(p2_ids - p1_ids)]
        pages_both = [
            {"page_id": i, "page_name_app_1": p1[i], "page_name_app_2": p2[i]}
            for i in sorted(p1_ids & p2_ids)
        ]

        def _regions(aid: int):
            return db_apex.execute_query("""
                SELECT page_id, region_name FROM apex_application_page_regions
                 WHERE application_id = :a ORDER BY page_id, region_name
            """, {"a": aid})

        r1 = {(int(r["page_id"]), (r["region_name"] or "").upper()) for r in _regions(app_id_1)}
        r2 = {(int(r["page_id"]), (r["region_name"] or "").upper()) for r in _regions(app_id_2)}

        def _items(aid: int):
            return db_apex.execute_query("""
                SELECT page_id, item_name FROM apex_application_page_items
                 WHERE application_id = :a ORDER BY page_id, item_name
            """, {"a": aid})

        def _norm(name: str) -> str:
            return _prefix.sub("", name or "").upper()

        i1 = {(int(r["page_id"]), _norm(r["item_name"])) for r in _items(app_id_1)}
        i2 = {(int(r["page_id"]), _norm(r["item_name"])) for r in _items(app_id_2)}

        return {
            "ok": True,
            "app_1": {"id": app_id_1, "name": info_1["application_name"], "pages": int(info_1.get("page_count") or 0)},
            "app_2": {"id": app_id_2, "name": info_2["application_name"], "pages": int(info_2.get("page_count") or 0)},
            "diff": {
                "pages": {
                    "only_in_app_1": pages_only_1,
                    "only_in_app_2": pages_only_2,
                    "in_both": pages_both,
                },
                "regions": {
                    "only_in_app_1": [{"page_id": k[0], "region_name": k[1]} for k in sorted(r1 - r2)],
                    "only_in_app_2": [{"page_id": k[0], "region_name": k[1]} for k in sorted(r2 - r1)],
                    "in_both_count": len(r1 & r2),
                },
                "items": {
                    "only_in_app_1": [{"page_id": k[0], "item_name": k[1]} for k in sorted(i1 - i2)],
                    "only_in_app_2": [{"page_id": k[0], "item_name": k[1]} for k in sorted(i2 - i1)],
                    "in_both_count": len(i1 & i2),
                },
            },
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


def validate_app(application_id: int) -> dict:
    """Run heuristic validation on an APEX app: empty pages, SELECTs w/o LOV,
    regions w/o SQL source, broken home-page links. Returns a 0-100 score.
    """
    try:
        issues: list[str] = []
        warnings: list[str] = []

        empty_pages = db_apex.execute_query("""
            SELECT p.page_id, p.page_name FROM apex_application_pages p
             WHERE p.application_id = :a
               AND p.page_id NOT IN (
                     SELECT r.page_id FROM apex_application_page_regions r
                      WHERE r.application_id = :a)
               AND p.page_id != 0 ORDER BY p.page_id
        """, {"a": application_id})
        for r in empty_pages:
            warnings.append(f"Page {r['page_id']} '{r['page_name']}' has no regions.")

        select_no_lov = db_apex.execute_query("""
            SELECT page_id, item_name, display_as FROM apex_application_page_items
             WHERE application_id = :a AND UPPER(display_as) LIKE '%SELECT%'
               AND (lov_named_lov IS NULL OR lov_named_lov = 'null')
               AND (lov_definition IS NULL OR TRIM(lov_definition) IS NULL)
             ORDER BY page_id, item_name
        """, {"a": application_id})
        for r in select_no_lov:
            warnings.append(f"Page {r['page_id']} item '{r['item_name']}' ({r['display_as']}) has no LOV.")

        empty_sql = db_apex.execute_query("""
            SELECT page_id, region_name, source_type FROM apex_application_page_regions
             WHERE application_id = :a
               AND UPPER(source_type) IN ('REPORT','SQL_QUERY','NATIVE_IR','NATIVE_IG','NATIVE_SQL_REPORT')
               AND (region_source IS NULL OR DBMS_LOB.GETLENGTH(region_source) = 0)
             ORDER BY page_id, region_name
        """, {"a": application_id})
        for r in empty_sql:
            issues.append(f"Page {r['page_id']} region '{r['region_name']}' ({r['source_type']}) has no SQL source.")

        home_rows = db_apex.execute_query(
            "SELECT home_link FROM apex_applications WHERE application_id = :a",
            {"a": application_id},
        )
        if home_rows:
            home_link = home_rows[0].get("home_link") or ""
            parts = home_link.split(":")
            if len(parts) >= 2 and parts[1].strip().isdigit():
                home_page_id = int(parts[1].strip())
                home_exists = db_apex.execute_query("""
                    SELECT COUNT(*) AS cnt FROM apex_application_pages
                     WHERE application_id = :a AND page_id = :p
                """, {"a": application_id, "p": home_page_id})
                if home_exists and int(home_exists[0].get("cnt") or 0) == 0:
                    issues.append(
                        f"Home page {home_page_id} does not exist. APEX will redirect to a non-existent page."
                    )

        totals = db_apex.execute_query("""
            SELECT
              (SELECT COUNT(*) FROM apex_application_pages WHERE application_id = :a AND page_id != 0) AS pages,
              (SELECT COUNT(*) FROM apex_application_page_regions WHERE application_id = :a) AS regions,
              (SELECT COUNT(*) FROM apex_application_page_items WHERE application_id = :a) AS items,
              (SELECT COUNT(*) FROM apex_application_page_buttons WHERE application_id = :a) AS buttons,
              (SELECT COUNT(*) FROM apex_application_page_proc WHERE application_id = :a) AS processes
            FROM dual
        """, {"a": application_id})
        summary = totals[0] if totals else {}
        score = max(0, min(100, 100 - len(issues) * 10 - len(warnings) * 2))

        return {
            "ok": True,
            "app_id": application_id,
            "score": score,
            "issues": issues,
            "warnings": warnings,
            "summary": {
                "pages": summary.get("pages", 0),
                "regions": summary.get("regions", 0),
                "items": summary.get("items", 0),
                "buttons": summary.get("buttons", 0),
                "processes": summary.get("processes", 0),
            },
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


def preview_page(application_id: int, page_id: int) -> dict:
    """Build the relative APEX URL for a page so a human can open it in a browser.

    The runtime base URL is environment-specific — callers should prepend their
    ORDS/APEX base (e.g. ``https://<adb>.oraclecloudapps.com/ords/<ws>``).
    """
    apex_url = f"f?p={application_id}:{page_id}"
    return {
        "ok": True,
        "app_id": application_id,
        "page_id": page_id,
        "apex_url": apex_url,
        "hint": (
            f"Prepend your APEX base URL. Example: "
            f"https://<your-adb>.oraclecloudapps.com/ords/<workspace>/{apex_url}"
        ),
    }


# ── Users + SQL + health ─────────────────────────────────────────────────────

def list_users(workspace_id: Optional[int] = None) -> dict:
    """List APEX workspace users.

    If ``workspace_id`` is None, returns every user the current session can see.

    Last updated: 2026-04-28 — replaced last_login → date_last_login (the
    actual column name on APEX 24.2 apex_workspace_apex_users; old name
    caused ORA-00904).
    """
    try:
        if workspace_id is not None:
            rows = db_apex.execute_query("""
                SELECT user_name, email,
                       TO_CHAR(date_created, 'YYYY-MM-DD HH24:MI') AS date_created,
                       TO_CHAR(date_last_login, 'YYYY-MM-DD HH24:MI') AS last_login,
                       account_locked
                  FROM apex_workspace_apex_users
                 WHERE workspace_id = :ws ORDER BY user_name
            """, {"ws": workspace_id})
        else:
            rows = db_apex.execute_query("""
                SELECT user_name, email,
                       TO_CHAR(date_created, 'YYYY-MM-DD HH24:MI') AS date_created,
                       TO_CHAR(date_last_login, 'YYYY-MM-DD HH24:MI') AS last_login,
                       account_locked
                  FROM apex_workspace_apex_users ORDER BY user_name
            """)
        return {"ok": True, "workspace_id": workspace_id, "count": len(rows), "users": rows}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def query_sql(sql: str, max_rows: int = 100, bind_params: Optional[dict] = None) -> dict:
    """Run a SELECT / WITH query with a per-call timeout and row cap.

    For mutations, use ``execute_sql`` (which has the dry-run gate).
    """
    stripped = sql.strip().upper()
    if not (stripped.startswith("SELECT") or stripped.startswith("WITH")):
        return {"ok": False, "error": "query_sql only accepts SELECT / WITH. Use execute_sql for DML/DDL."}
    max_rows = max(1, min(max_rows, 1000))
    try:
        rows = db_apex.execute_safe(sql, bind_params or {}, max_rows=max_rows)
        return {"ok": True, "rows": rows, "count": len(rows)}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def health_check() -> dict:
    """Snapshot of MCP + DB health: connectivity, latency, pool state, cache sizes."""
    import time
    checks = []
    overall = "pass"

    try:
        t0 = time.time()
        connected = db_apex.is_connected()
        latency_ms = None
        if not connected:
            db_apex.connect()
            connected = db_apex.is_connected()
        if connected:
            db_apex.execute_query("SELECT 1 FROM DUAL")
            latency_ms = round((time.time() - t0) * 1000)
        checks.append({
            "check": "db_connection",
            "status": "pass" if connected and (latency_ms is None or latency_ms < 500) else "warn",
            "detail": f"connected, latency {latency_ms}ms" if connected else "not connected",
        })
        if not connected:
            overall = "fail"
        elif latency_ms is not None and latency_ms >= 500:
            overall = "warn"
    except Exception as e:
        checks.append({"check": "db_connection", "status": "fail", "detail": str(e)})
        overall = "fail"

    try:
        import os
        ws = os.getenv("APEX_WORKSPACE_NAME")
        if ws and db_apex.is_connected():
            rows = db_apex.execute_query(
                "SELECT COUNT(*) cnt FROM apex_applications WHERE workspace = :ws",
                {"ws": ws},
            )
            cnt = int(rows[0].get("cnt") or 0) if rows else 0
            checks.append({
                "check": "apex_workspace",
                "status": "pass",
                "detail": f"workspace '{ws}' accessible, {cnt} apps visible",
            })
        else:
            checks.append({
                "check": "apex_workspace",
                "status": "warn",
                "detail": "APEX_WORKSPACE_NAME not set or DB not connected",
            })
            if overall == "pass":
                overall = "warn"
    except Exception as e:
        checks.append({"check": "apex_workspace", "status": "fail", "detail": str(e)})
        overall = "fail"

    checks.append({"check": "db_metrics", "status": "pass", "detail": db_apex.health_metrics()})
    return {"ok": True, "status": overall, "checks": checks}


# ── Reserved IDs across all working copies ───────────────────────────────────

def _resolve_main_app(application_id: int) -> Optional[dict]:
    """Given any app id (main or WC), return the main app row.

    Returns None if app not found. Uses APEX_APPLICATIONS.IS_WORKING_COPY +
    MAIN_APPLICATION_ID (APEX 24.2 columns, verified 2026-04-28).
    """
    rows = db_apex.execute_query(
        "SELECT application_id, application_name, workspace, "
        "       is_working_copy, main_application_id, working_copy_name "
        "  FROM apex_applications WHERE application_id = :id",
        {"id": application_id},
    )
    if not rows:
        return None
    app = rows[0]
    if str(app.get("is_working_copy") or "").upper().startswith("Y") and app.get("main_application_id"):
        main_rows = db_apex.execute_query(
            "SELECT application_id, application_name, workspace, "
            "       is_working_copy, main_application_id, working_copy_name "
            "  FROM apex_applications WHERE application_id = :id",
            {"id": app["main_application_id"]},
        )
        if main_rows:
            return main_rows[0]
    return app


def list_reserved_ids(application_id: int, component_types: Optional[list[str]] = None) -> dict:
    """List page IDs and component identifiers reserved across the main app + ALL its working copies.

    Picks a fresh ID without colliding with any working copy in flight, so future merges
    don't conflict. Pass any app id (main or WC); the tool resolves to the main app and
    enumerates every working copy descended from it.

    Args:
        application_id: any app in the family (main or WC). If a WC, follows MAIN_APPLICATION_ID.
        component_types: optional filter — subset of
            ['pages', 'regions', 'items', 'buttons', 'processes',
             'computations', 'validations', 'branches',
             'dynamic_actions', 'app_items', 'app_processes', 'lovs', 'auth_schemes'].
            Defaults to all.

    Returns:
        {
          ok: True,
          main_application_id: <id>,
          family: [{application_id, application_name, is_working_copy, working_copy_name}, ...],
          reserved: {
            pages: {ids: [...], by_app: {<app_id>: [...]}},
            regions: {static_ids: [...], names: [...], by_app: {<app_id>: [...]}},
            items: {names: [...], by_app: {<app_id>: [...]}},
            ...
          },
          next_safe: {
            page_id: <smallest page id >= 100 not reserved>,
          }
        }
    """
    main = _resolve_main_app(application_id)
    if not main:
        return {"ok": False, "error": f"Application {application_id} not found."}
    main_id = int(main["application_id"])

    family_rows = db_apex.execute_query(
        "SELECT application_id, application_name, is_working_copy, "
        "       main_application_id, working_copy_name "
        "  FROM apex_applications "
        " WHERE application_id = :id OR main_application_id = :id "
        " ORDER BY is_working_copy NULLS FIRST, application_id",
        {"id": main_id},
    )
    family_ids = [int(r["application_id"]) for r in family_rows]
    if not family_ids:
        return {"ok": False, "error": f"No app family found for {application_id}."}

    all_types = [
        "pages", "regions", "items", "buttons", "processes",
        "computations", "validations", "branches",
        "dynamic_actions", "app_items", "app_processes",
        "lovs", "auth_schemes",
    ]
    types = [t for t in (component_types or all_types) if t in all_types]

    # IN-list bind helper — cx_oracle/oracledb expects positional list expansion
    placeholders = ",".join(f":a{i}" for i in range(len(family_ids)))
    binds = {f"a{i}": v for i, v in enumerate(family_ids)}

    reserved: dict = {}

    def collect(key: str, sql: str, id_cols: list[str]) -> None:
        try:
            rows = db_apex.execute_query(sql, binds)
        except Exception as e:
            reserved[key] = {"error": str(e)}
            return
        # Aggregate
        agg: dict[str, set] = {c: set() for c in id_cols}
        by_app: dict[int, list[dict]] = {}
        for r in rows:
            app_id = int(r.get("application_id"))
            entry = {c: r.get(c) for c in id_cols if r.get(c) is not None}
            by_app.setdefault(app_id, []).append(entry)
            for c in id_cols:
                if r.get(c) is not None:
                    agg[c].add(r[c])
        reserved[key] = {
            **{f"{c}_set": sorted(agg[c]) for c in id_cols},
            "by_app": by_app,
            "count": len(rows),
        }

    if "pages" in types:
        collect(
            "pages",
            f"SELECT application_id, page_id FROM apex_application_pages "
            f" WHERE application_id IN ({placeholders}) ORDER BY application_id, page_id",
            ["page_id"],
        )
    if "regions" in types:
        collect(
            "regions",
            f"SELECT application_id, page_id, region_id, region_name, static_id "
            f"  FROM apex_application_page_regions "
            f" WHERE application_id IN ({placeholders})",
            ["region_id", "region_name", "static_id"],
        )
    if "items" in types:
        collect(
            "items",
            f"SELECT application_id, page_id, item_id, item_name "
            f"  FROM apex_application_page_items "
            f" WHERE application_id IN ({placeholders})",
            ["item_id", "item_name"],
        )
    if "buttons" in types:
        collect(
            "buttons",
            f"SELECT application_id, page_id, button_id, button_name, button_static_id "
            f"  FROM apex_application_page_buttons "
            f" WHERE application_id IN ({placeholders})",
            ["button_id", "button_name", "button_static_id"],
        )
    if "processes" in types:
        collect(
            "processes",
            f"SELECT application_id, page_id, process_id, process_name "
            f"  FROM apex_application_page_proc "
            f" WHERE application_id IN ({placeholders})",
            ["process_id", "process_name"],
        )
    if "computations" in types:
        collect(
            "computations",
            f"SELECT application_id, page_id, computation_id, item_name "
            f"  FROM apex_application_page_comp "
            f" WHERE application_id IN ({placeholders})",
            ["computation_id"],
        )
    if "validations" in types:
        collect(
            "validations",
            f"SELECT application_id, page_id, validation_id, validation_name "
            f"  FROM apex_application_page_val "
            f" WHERE application_id IN ({placeholders})",
            ["validation_id", "validation_name"],
        )
    if "branches" in types:
        collect(
            "branches",
            f"SELECT application_id, page_id, branch_id, branch_name "
            f"  FROM apex_application_page_branches "
            f" WHERE application_id IN ({placeholders})",
            ["branch_id", "branch_name"],
        )
    if "dynamic_actions" in types:
        collect(
            "dynamic_actions",
            f"SELECT application_id, page_id, dynamic_action_id, dynamic_action_name "
            f"  FROM apex_application_page_da "
            f" WHERE application_id IN ({placeholders})",
            ["dynamic_action_id", "dynamic_action_name"],
        )
    if "app_items" in types:
        collect(
            "app_items",
            f"SELECT application_id, application_item_id, item_name "
            f"  FROM apex_application_items "
            f" WHERE application_id IN ({placeholders})",
            ["application_item_id", "item_name"],
        )
    if "app_processes" in types:
        collect(
            "app_processes",
            f"SELECT application_id, application_process_id, process_name "
            f"  FROM apex_application_processes "
            f" WHERE application_id IN ({placeholders})",
            ["application_process_id", "process_name"],
        )
    if "lovs" in types:
        collect(
            "lovs",
            f"SELECT application_id, lov_id, list_of_values_name "
            f"  FROM apex_application_lovs "
            f" WHERE application_id IN ({placeholders})",
            ["lov_id", "list_of_values_name"],
        )
    if "auth_schemes" in types:
        collect(
            "auth_schemes",
            f"SELECT application_id, authorization_scheme_id, authorization_scheme_name "
            f"  FROM apex_application_auth "
            f" WHERE application_id IN ({placeholders})",
            ["authorization_scheme_id", "authorization_scheme_name"],
        )

    next_safe: dict = {}
    if "pages" in reserved and reserved["pages"].get("page_id_set"):
        page_ids = set(reserved["pages"]["page_id_set"])
        candidate = 100
        while candidate in page_ids:
            candidate += 1
        next_safe["page_id"] = candidate

    return {
        "ok": True,
        "main_application_id": main_id,
        "main_application_name": main.get("application_name"),
        "family": [
            {
                "application_id": int(r["application_id"]),
                "application_name": r.get("application_name"),
                "is_working_copy": r.get("is_working_copy"),
                "working_copy_name": r.get("working_copy_name"),
            }
            for r in family_rows
        ],
        "family_count": len(family_rows),
        "reserved": reserved,
        "next_safe": next_safe,
    }


# ── Component map (Markdown generator) ───────────────────────────────────────

def generate_component_map(application_id: int, output_path: str = "") -> dict:
    """Generate a Markdown component map for an APEX application.

    Inventories pages, regions, items, processes, dynamic actions, LOVs, and auth
    schemes — gives Claude (and humans) a single document to navigate where things
    live in the app. Regenerate any time the app changes; meant to be cheap to
    re-run, not a hand-curated reference.

    Args:
        application_id: target app
        output_path: optional path; if empty, returns the Markdown inline.
    """
    app_rows = db_apex.execute_query(
        "SELECT application_id, application_name, alias, workspace, "
        "       is_working_copy, main_application_id, working_copy_name "
        "  FROM apex_applications WHERE application_id = :id",
        {"id": application_id},
    )
    if not app_rows:
        return {"ok": False, "error": f"Application {application_id} not found."}
    app = app_rows[0]

    pages = db_apex.execute_query(
        "SELECT page_id, page_name, page_mode, page_alias, authorization_scheme "
        "  FROM apex_application_pages WHERE application_id = :id ORDER BY page_id",
        {"id": application_id},
    )
    regions = db_apex.execute_query(
        "SELECT page_id, region_id, region_name, static_id, region_source_type, "
        "       template_name, display_sequence "
        "  FROM apex_application_page_regions WHERE application_id = :id "
        " ORDER BY page_id, display_sequence, region_id",
        {"id": application_id},
    )
    items = db_apex.execute_query(
        "SELECT page_id, item_id, item_name, display_as, item_source_type "
        "  FROM apex_application_page_items WHERE application_id = :id "
        " ORDER BY page_id, item_id",
        {"id": application_id},
    )
    procs = db_apex.execute_query(
        "SELECT page_id, process_id, process_name, process_point, process_type "
        "  FROM apex_application_page_proc WHERE application_id = :id "
        " ORDER BY page_id, process_id",
        {"id": application_id},
    )
    das = db_apex.execute_query(
        "SELECT page_id, dynamic_action_id, dynamic_action_name, when_event_name "
        "  FROM apex_application_page_da WHERE application_id = :id "
        " ORDER BY page_id, dynamic_action_id",
        {"id": application_id},
    )
    lovs = db_apex.execute_query(
        "SELECT lov_id, list_of_values_name, source_type "
        "  FROM apex_application_lovs WHERE application_id = :id "
        " ORDER BY list_of_values_name",
        {"id": application_id},
    )
    auths = db_apex.execute_query(
        "SELECT authorization_scheme_id, authorization_scheme_name, scheme_type "
        "  FROM apex_application_auth WHERE application_id = :id "
        " ORDER BY authorization_scheme_name",
        {"id": application_id},
    )
    app_items = db_apex.execute_query(
        "SELECT application_item_id, item_name, scope "
        "  FROM apex_application_items WHERE application_id = :id "
        " ORDER BY item_name",
        {"id": application_id},
    )
    app_procs = db_apex.execute_query(
        "SELECT application_process_id, process_name, process_point, process_type "
        "  FROM apex_application_processes WHERE application_id = :id "
        " ORDER BY process_name",
        {"id": application_id},
    )

    # Group page-scoped components
    regions_by_page: dict[int, list[dict]] = {}
    for r in regions:
        regions_by_page.setdefault(int(r["page_id"]), []).append(r)
    items_by_page: dict[int, list[dict]] = {}
    for i in items:
        items_by_page.setdefault(int(i["page_id"]), []).append(i)
    procs_by_page: dict[int, list[dict]] = {}
    for p in procs:
        procs_by_page.setdefault(int(p["page_id"]), []).append(p)
    das_by_page: dict[int, list[dict]] = {}
    for d in das:
        das_by_page.setdefault(int(d["page_id"]), []).append(d)

    lines: list[str] = []
    lines.append(f"# Component map — {app['application_name']} (app {app['application_id']})")
    lines.append("")
    lines.append(
        f"_Workspace_: `{app['workspace']}` · "
        f"_Alias_: `{app['alias']}` · "
        f"_Working copy_: `{app['is_working_copy']}` "
        + (f"(of {app['main_application_id']}) " if app.get("main_application_id") else "")
        + (f"· _WC name_: `{app['working_copy_name']}`" if app.get("working_copy_name") else "")
    )
    lines.append("")
    lines.append("> Auto-generated by `mcp__apex__generate_component_map`. Re-run any time the app changes — never hand-edit.")
    lines.append("")

    # Summary
    lines.append("## Summary")
    lines.append("")
    lines.append(f"- Pages: **{len(pages)}**")
    lines.append(f"- Regions: **{len(regions)}**")
    lines.append(f"- Page items: **{len(items)}**")
    lines.append(f"- Page processes: **{len(procs)}**")
    lines.append(f"- Dynamic actions: **{len(das)}**")
    lines.append(f"- LOVs: **{len(lovs)}**")
    lines.append(f"- Authorization schemes: **{len(auths)}**")
    lines.append(f"- Application items: **{len(app_items)}**")
    lines.append(f"- Application processes: **{len(app_procs)}**")
    lines.append("")

    # Pages
    lines.append("## Pages")
    lines.append("")
    lines.append("| Page | Name | Mode | Alias | Auth |")
    lines.append("|---:|---|---|---|---|")
    for p in pages:
        lines.append(
            f"| {p['page_id']} | {p.get('page_name') or ''} | {p.get('page_mode') or ''} | "
            f"{p.get('page_alias') or ''} | {p.get('authorization_scheme') or ''} |"
        )
    lines.append("")

    # Per-page detail
    lines.append("## Page detail")
    lines.append("")
    for p in pages:
        pid = int(p["page_id"])
        lines.append(f"### Page {pid} — {p.get('page_name') or ''}")
        lines.append("")
        prs = regions_by_page.get(pid, [])
        if prs:
            lines.append("**Regions**")
            lines.append("")
            for r in prs:
                static = f" `static_id={r['static_id']}`" if r.get("static_id") else ""
                lines.append(
                    f"- `{r['region_name']}` ({r.get('region_source_type') or ''}, "
                    f"template `{r.get('template_name') or ''}`){static}"
                )
            lines.append("")
        pis = items_by_page.get(pid, [])
        if pis:
            lines.append("**Items**")
            lines.append("")
            lines.append(", ".join(f"`{i['item_name']}`" for i in pis))
            lines.append("")
        pps = procs_by_page.get(pid, [])
        if pps:
            lines.append("**Processes**")
            lines.append("")
            for pr in pps:
                lines.append(
                    f"- `{pr['process_name']}` "
                    f"({pr.get('process_point') or ''}, {pr.get('process_type') or ''})"
                )
            lines.append("")
        pds = das_by_page.get(pid, [])
        if pds:
            lines.append("**Dynamic actions**")
            lines.append("")
            for d in pds:
                lines.append(
                    f"- `{d['dynamic_action_name']}` (event: `{d.get('when_event_name') or ''}`)"
                )
            lines.append("")

    # Shared components
    lines.append("## Shared components")
    lines.append("")
    if app_items:
        lines.append("### Application items")
        lines.append("")
        lines.append(", ".join(f"`{i['item_name']}`" for i in app_items))
        lines.append("")
    if app_procs:
        lines.append("### Application processes")
        lines.append("")
        for p in app_procs:
            lines.append(
                f"- `{p['process_name']}` "
                f"({p.get('process_point') or ''}, {p.get('process_type') or ''})"
            )
        lines.append("")
    if lovs:
        lines.append("### LOVs")
        lines.append("")
        for l in lovs:
            lines.append(f"- `{l['list_of_values_name']}` ({l.get('source_type') or ''})")
        lines.append("")
    if auths:
        lines.append("### Authorization schemes")
        lines.append("")
        for a in auths:
            lines.append(
                f"- `{a['authorization_scheme_name']}` ({a.get('scheme_type') or ''})"
            )
        lines.append("")

    md = "\n".join(lines)

    if output_path:
        try:
            import os
            os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
            with open(output_path, "w", encoding="utf-8") as f:
                f.write(md)
            return {
                "ok": True,
                "application_id": int(app["application_id"]),
                "output_path": output_path,
                "bytes": len(md),
                "page_count": len(pages),
            }
        except Exception as e:
            return {"ok": False, "error": f"failed to write {output_path}: {e}"}

    return {
        "ok": True,
        "application_id": int(app["application_id"]),
        "markdown": md,
        "page_count": len(pages),
    }
