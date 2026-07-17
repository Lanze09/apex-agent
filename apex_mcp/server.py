"""MCP server entrypoint. Exposes APEX tools over stdio for Claude Code.

Every tool call is auto-logged to apex-mcp/logs/actions.jsonl (category=auto).
Claude may also record narrative entries (category=analysis/decision/action/observation)
via the `log_entry` tool.
"""
from typing import Optional

from mcp.server.fastmcp import FastMCP

from . import (
    logging_util, tools, tools_inspect, tools_write,
    tools_visual, tools_generators, tools_advanced, tools_ui,
    tools_direct_dml, tools_charts, tools_setup, tools_advanced2,
)
from .protocol import protocol_write

mcp = FastMCP("apex-mcp")


def _auto(tool_name: str, args: dict, result):
    """Fire-and-forget: write the auto-log record. Failures must never break the tool."""
    try:
        logging_util.auto_log_call(
            tool=tool_name, args=args, result=result, start_iso=args.pop("_started_at", "")
        )
    except Exception:
        pass
    return result


# Last verified: 2026-04-28
@mcp.tool()
def test_connection() -> dict:
    """Verify the APEX database connection and return version + user + server time."""
    started = logging_util.now_iso()
    result = tools.test_connection()
    return _auto("test_connection", {"_started_at": started}, result)


# Last verified: 2026-04-28
@mcp.tool()
def list_applications(workspace: Optional[str] = None) -> list[dict]:
    """List APEX applications visible to the configured DB user.

    workspace: Workspace name filter. Defaults to APEX_WORKSPACE_NAME env var.
    """
    started = logging_util.now_iso()
    result = tools.list_applications(workspace=workspace)
    return _auto("list_applications", {"workspace": workspace, "_started_at": started}, result)


# Last verified: 2026-04-28
@mcp.tool()
def get_page(application_id: int, page_id: int) -> dict:
    """Return a structured snapshot of a page.

    Includes regions, items, buttons, dynamic actions, processes, validations, branches.
    """
    started = logging_util.now_iso()
    result = tools.get_page(application_id=application_id, page_id=page_id)
    return _auto(
        "get_page",
        {"application_id": application_id, "page_id": page_id, "_started_at": started},
        result,
    )


# Last verified: 2026-04-28
@mcp.tool()
def trace_lov(application_id: int, lov_name: str) -> dict:
    """Return the source definition of a named LOV (SQL query or static entries)."""
    started = logging_util.now_iso()
    result = tools.trace_lov(application_id=application_id, lov_name=lov_name)
    return _auto(
        "trace_lov",
        {"application_id": application_id, "lov_name": lov_name, "_started_at": started},
        result,
    )


# Last verified: 2026-04-28
@mcp.tool()
def export_page(application_id: int, page_id: int) -> dict:
    """Export a single page's source via apex_export (read-only; basis for a patch → install cycle)."""
    started = logging_util.now_iso()
    result = tools.export_page(application_id=application_id, page_id=page_id)
    return _auto(
        "export_page",
        {"application_id": application_id, "page_id": page_id, "_started_at": started},
        result,
    )


# Last verified: 2026-04-28
@mcp.tool()
def install_page(application_id: int, page_id: int, source: str, dry_run: bool = True) -> dict:
    """Install a patched page export back into APEX (MUTATION — approval required).

    Defaults to dry_run=True: validates and plans only, no DB writes. Pass dry_run=False
    ONLY after the human has reviewed the diff and explicitly approved the change.

    Typical cycle: export_page → patch locally → install_page(..., dry_run=True) to verify →
    install_page(..., dry_run=False) after approval.
    """
    started = logging_util.now_iso()
    result = tools.install_page(
        application_id=application_id, page_id=page_id, source=source, dry_run=dry_run
    )
    return _auto(
        "install_page",
        {
            "application_id": application_id,
            "page_id": page_id,
            "source": source,
            "dry_run": dry_run,
            "_started_at": started,
        },
        result,
    )


# Last verified: 2026-04-28
@mcp.tool()
def execute_sql(sql: str, dry_run: bool = True) -> dict:
    """Execute a single SQL statement or anonymous PL/SQL block (MUTATION — approval required).

    Classifies the statement; refuses SELECTs. Destructive DDL (DROP / TRUNCATE / RENAME) is
    allowed but flagged in the response. Defaults to dry_run=True.
    """
    started = logging_util.now_iso()
    result = tools.execute_sql(sql=sql, dry_run=dry_run)
    return _auto(
        "execute_sql",
        {"sql": sql, "dry_run": dry_run, "_started_at": started},
        result,
    )


# Last verified: 2026-04-28
@mcp.tool()
def clone_application(
    source_app_id: int,
    new_name: str,
    new_alias: Optional[str] = None,
    dry_run: bool = True,
) -> dict:
    """Clone an APEX application to create a new one (MUTATION — approval required).

    Picks the next free application_id (max existing + a small gap), generates a unique alias
    if none given, and re-installs the source's export with apex_application_install.set_*.
    Defaults to dry_run=True.
    """
    started = logging_util.now_iso()
    result = tools.clone_application(
        source_app_id=source_app_id, new_name=new_name, new_alias=new_alias, dry_run=dry_run
    )
    return _auto(
        "clone_application",
        {
            "source_app_id": source_app_id,
            "new_name": new_name,
            "new_alias": new_alias,
            "dry_run": dry_run,
            "_started_at": started,
        },
        result,
    )


# Last verified: 2026-04-28
@mcp.tool()
def create_working_copy(
    source_app_id: int,
    working_copy_name: str,
    description: Optional[str] = None,
    new_app_id: Optional[int] = None,
    dry_run: bool = True,
) -> dict:
    """Create a proper APEX Working Copy of a source app (MUTATION — approval required).

    Unlike clone_application (independent new app), this preserves the merge-back relationship
    so APEX Builder can diff and merge changes back to the source. Defaults to dry_run=True.
    """
    started = logging_util.now_iso()
    result = tools.create_working_copy(
        source_app_id=source_app_id,
        working_copy_name=working_copy_name,
        description=description,
        new_app_id=new_app_id,
        dry_run=dry_run,
    )
    return _auto(
        "create_working_copy",
        {
            "source_app_id": source_app_id,
            "working_copy_name": working_copy_name,
            "description": description,
            "new_app_id": new_app_id,
            "dry_run": dry_run,
            "_started_at": started,
        },
        result,
    )


# Last verified: 2026-04-28
@mcp.tool()
def log_entry(
    category: str,
    summary: str,
    application_id: Optional[int] = None,
    page_id: Optional[int] = None,
    region_names: Optional[list[str]] = None,
    item_names: Optional[list[str]] = None,
    action_performed: Optional[str] = None,
    impact: Optional[str] = None,
    observation: Optional[str] = None,
    rollback_plan: Optional[str] = None,
    references: Optional[list[str]] = None,
) -> dict:
    """Record a narrative log entry (analysis / decision / action / observation).

    Use this after meaningful steps to capture what `auto` entries can't infer:
    impact assessments, root-cause observations, rollback plans, and lists of
    affected region/item names.

    category: one of "analysis", "decision", "action", "observation".
    references: log_ids of earlier auto entries this narrative relates to.
    """
    allowed = {"analysis", "decision", "action", "observation"}
    if category not in allowed:
        return {"ok": False, "error": f"category must be one of {sorted(allowed)}"}
    import os
    log_id = logging_util.append({
        "category": category,
        "summary": summary,
        "workspace": os.getenv("APEX_WORKSPACE_NAME"),
        "schema": logging_util._current_schema(),
        "app_id": application_id,
        "page_id": page_id,
        "region_names": region_names,
        "item_names": item_names,
        "action_performed": action_performed,
        "impact": impact,
        "observation": observation,
        "rollback_plan": rollback_plan,
        "references": references,
    })
    return {"ok": True, "log_id": log_id}


# Last verified: 2026-04-28
@mcp.tool()
def get_logs(
    limit: int = 50,
    log_id: Optional[str] = None,
    since_utc: Optional[str] = None,
    category: Optional[str] = None,
    application_id: Optional[int] = None,
) -> list[dict]:
    """Retrieve the most recent log entries, optionally filtered.

    limit: max records to return (most recent last).
    log_id: fetch one specific entry.
    since_utc: ISO-8601 cutoff; only entries at/after this timestamp.
    category: "auto" | "analysis" | "decision" | "action" | "observation".
    application_id: filter by app id.
    """
    return logging_util.read(
        limit=limit,
        log_id=log_id,
        since_utc=since_utc,
        category=category,
        app_id=application_id,
    )


# ─────────────────────────────────────────────────────────────────────────────
# Read-only inspection tools (ported from external apex-mcp, MIT).
# No dry-run gate needed — these only query APEX and Oracle dictionary views.
# ─────────────────────────────────────────────────────────────────────────────


# Last verified: 2026-04-28
@mcp.tool()
def list_tables(
    pattern: str = "%",
    include_columns: bool = True,
    object_type: str = "TABLE",
) -> dict:
    """List tables/views in the schema. Use before generating CRUD pages.

    pattern: SQL LIKE filter (e.g. "EMP%", "%DEPT%"). Default "%" = all.
    include_columns: when True, returns columns per object.
    object_type: "TABLE" | "VIEW" | "ALL".
    """
    started = logging_util.now_iso()
    result = tools_inspect.list_tables(
        pattern=pattern, include_columns=include_columns, object_type=object_type
    )
    return _auto(
        "list_tables",
        {"pattern": pattern, "include_columns": include_columns,
         "object_type": object_type, "_started_at": started},
        result,
    )


# Last verified: 2026-04-28
@mcp.tool()
def describe_table(table_name: str, force_refresh: bool = False) -> dict:
    """Full table metadata: columns, PK, FKs, indexes, sequences, triggers, row count.

    Cached for 5 minutes per table. Pass force_refresh=True to bypass the cache
    (e.g. after DDL changes).
    """
    started = logging_util.now_iso()
    result = tools_inspect.describe_table(table_name=table_name, force_refresh=force_refresh)
    return _auto(
        "describe_table",
        {"table_name": table_name, "force_refresh": force_refresh, "_started_at": started},
        result,
    )


# Last verified: 2026-04-28
@mcp.tool()
def list_pages(application_id: int) -> dict:
    """Enumerate all pages in an APEX application."""
    started = logging_util.now_iso()
    result = tools_inspect.list_pages(application_id=application_id)
    return _auto(
        "list_pages",
        {"application_id": application_id, "_started_at": started},
        result,
    )


# Last verified: 2026-04-28
@mcp.tool()
def get_app_details(application_id: int) -> dict:
    """Complete APEX app metadata: pages, items, processes, auth schemes, nav lists, LOVs."""
    started = logging_util.now_iso()
    result = tools_inspect.get_app_details(application_id=application_id)
    return _auto(
        "get_app_details",
        {"application_id": application_id, "_started_at": started},
        result,
    )


# Last verified: 2026-04-28
@mcp.tool()
def list_regions(application_id: int, page_id: int) -> dict:
    """List all regions on a page."""
    started = logging_util.now_iso()
    result = tools_inspect.list_regions(application_id=application_id, page_id=page_id)
    return _auto(
        "list_regions",
        {"application_id": application_id, "page_id": page_id, "_started_at": started},
        result,
    )


# Last verified: 2026-04-28
@mcp.tool()
def list_items(application_id: int, page_id: int, region_name: str = "") -> dict:
    """List all items on a page, optionally filtered by region name."""
    started = logging_util.now_iso()
    result = tools_inspect.list_items(
        application_id=application_id, page_id=page_id, region_name=region_name
    )
    return _auto(
        "list_items",
        {"application_id": application_id, "page_id": page_id,
         "region_name": region_name, "_started_at": started},
        result,
    )


# Last verified: 2026-04-28
@mcp.tool()
def list_lovs(application_id: int) -> dict:
    """List all shared LOVs (Lists of Values) for an application."""
    started = logging_util.now_iso()
    result = tools_inspect.list_lovs(application_id=application_id)
    return _auto(
        "list_lovs",
        {"application_id": application_id, "_started_at": started},
        result,
    )


# Last verified: 2026-04-28
@mcp.tool()
def list_auth_schemes(application_id: int) -> dict:
    """List all authorization schemes for an application."""
    started = logging_util.now_iso()
    result = tools_inspect.list_auth_schemes(application_id=application_id)
    return _auto(
        "list_auth_schemes",
        {"application_id": application_id, "_started_at": started},
        result,
    )


# Last verified: 2026-04-28
@mcp.tool()
def list_processes(application_id: int, page_id: int) -> dict:
    """List all server-side processes on a page."""
    started = logging_util.now_iso()
    result = tools_inspect.list_processes(application_id=application_id, page_id=page_id)
    return _auto(
        "list_processes",
        {"application_id": application_id, "page_id": page_id, "_started_at": started},
        result,
    )


# Last verified: 2026-04-28
@mcp.tool()
def list_dynamic_actions(application_id: int, page_id: int) -> dict:
    """List Dynamic Actions on a page, each grouped with its action steps."""
    started = logging_util.now_iso()
    result = tools_inspect.list_dynamic_actions(application_id=application_id, page_id=page_id)
    return _auto(
        "list_dynamic_actions",
        {"application_id": application_id, "page_id": page_id, "_started_at": started},
        result,
    )


# Last verified: 2026-04-28
@mcp.tool()
def describe_page(application_id: int, page_id: int) -> dict:
    """Compact structured summary of a page. Faster/lighter than get_page_details.

    Use for quick overview; use get_page_details when you need full nested DA steps
    and joined region names on items.
    """
    started = logging_util.now_iso()
    result = tools_inspect.describe_page(application_id=application_id, page_id=page_id)
    return _auto(
        "describe_page",
        {"application_id": application_id, "page_id": page_id, "_started_at": started},
        result,
    )


# Last verified: 2026-04-28
@mcp.tool()
def get_page_details(application_id: int, page_id: int) -> dict:
    """Full page read: metadata, regions, items (joined to region names), buttons,
    processes, dynamic actions (with nested action steps), computations, validations.
    """
    started = logging_util.now_iso()
    result = tools_inspect.get_page_details(application_id=application_id, page_id=page_id)
    return _auto(
        "get_page_details",
        {"application_id": application_id, "page_id": page_id, "_started_at": started},
        result,
    )


# Last verified: 2026-04-28
@mcp.tool()
def detect_relationships(tables: list[str]) -> dict:
    """Detect FK relationships among a set of tables and suggest APEX components.

    tables: list of table names (case-insensitive).
    Returns relationships with suggested_component = "master_detail" or "select_lov".
    """
    started = logging_util.now_iso()
    result = tools_inspect.detect_relationships(tables=tables)
    return _auto(
        "detect_relationships",
        {"tables": tables, "_started_at": started},
        result,
    )


# Last verified: 2026-04-28
@mcp.tool()
def export_app(application_id: int, output_path: str = "") -> dict:
    """Export an APEX app as a SQL script via apex_export.get_application.

    If output_path is given, writes the full script and returns a 500-char preview.
    Otherwise returns just the preview.
    """
    started = logging_util.now_iso()
    result = tools_inspect.export_app(application_id=application_id, output_path=output_path)
    return _auto(
        "export_app",
        {"application_id": application_id, "output_path": output_path, "_started_at": started},
        result,
    )


# Last verified: 2026-04-28
@mcp.tool()
def diff_app(app_id_1: int, app_id_2: int) -> dict:
    """Compare two APEX applications by pages, regions, and items (prefix-normalised)."""
    started = logging_util.now_iso()
    result = tools_inspect.diff_app(app_id_1=app_id_1, app_id_2=app_id_2)
    return _auto(
        "diff_app",
        {"app_id_1": app_id_1, "app_id_2": app_id_2, "_started_at": started},
        result,
    )


# Last verified: 2026-04-28
@mcp.tool()
def validate_app(application_id: int) -> dict:
    """Heuristic validation of an APEX app. Returns 0-100 score, issues, warnings, summary."""
    started = logging_util.now_iso()
    result = tools_inspect.validate_app(application_id=application_id)
    return _auto(
        "validate_app",
        {"application_id": application_id, "_started_at": started},
        result,
    )


# Last verified: 2026-04-28
@mcp.tool()
def preview_page(application_id: int, page_id: int) -> dict:
    """Build the relative APEX URL (f?p=APP:PAGE) for opening a page in the browser."""
    started = logging_util.now_iso()
    result = tools_inspect.preview_page(application_id=application_id, page_id=page_id)
    return _auto(
        "preview_page",
        {"application_id": application_id, "page_id": page_id, "_started_at": started},
        result,
    )


# Last verified: 2026-04-28
@mcp.tool()
def list_users(workspace_id: Optional[int] = None) -> dict:
    """List APEX workspace users."""
    started = logging_util.now_iso()
    result = tools_inspect.list_users(workspace_id=workspace_id)
    return _auto(
        "list_users",
        {"workspace_id": workspace_id, "_started_at": started},
        result,
    )


# Last verified: 2026-04-28
@mcp.tool()
def query_sql(sql: str, max_rows: int = 100, bind_params: Optional[dict] = None) -> dict:
    """Run a SELECT / WITH query with a per-call timeout and row cap.

    For mutations (DML/DDL/PL/SQL), use execute_sql, which goes through the dry-run gate.
    """
    started = logging_util.now_iso()
    result = tools_inspect.query_sql(sql=sql, max_rows=max_rows, bind_params=bind_params)
    return _auto(
        "query_sql",
        {"sql": sql, "max_rows": max_rows, "bind_params": bind_params, "_started_at": started},
        result,
    )


# Last verified: 2026-04-28
@mcp.tool()
def health_check() -> dict:
    """MCP + DB health snapshot: connectivity, latency, workspace access, pool metrics."""
    started = logging_util.now_iso()
    result = tools_inspect.health_check()
    return _auto("health_check", {"_started_at": started}, result)


# Last verified: 2026-04-28
@mcp.tool()
def list_reserved_ids(
    application_id: int,
    component_types: Optional[list[str]] = None,
) -> dict:
    """List page IDs and component identifiers reserved across the main app + ALL its working copies.

    Use this BEFORE creating a new page / region / item to pick an ID that won't
    collide with another developer's working copy when changes are merged back.
    Pass any app id (main or WC); the tool resolves to the main app and walks every WC.
    """
    started = logging_util.now_iso()
    result = tools_inspect.list_reserved_ids(
        application_id=application_id, component_types=component_types
    )
    return _auto(
        "list_reserved_ids",
        {"application_id": application_id, "component_types": component_types,
         "_started_at": started},
        result,
    )


# Last verified: 2026-04-28
@mcp.tool()
def generate_component_map(application_id: int, output_path: str = "") -> dict:
    """Generate a Markdown component map for an APEX application — pages, regions, items, etc.

    Cheap to re-run; meant to be regenerated rather than hand-edited. Returns the
    Markdown inline if output_path is empty.
    """
    started = logging_util.now_iso()
    result = tools_inspect.generate_component_map(
        application_id=application_id, output_path=output_path
    )
    return _auto(
        "generate_component_map",
        {"application_id": application_id, "output_path": output_path,
         "_started_at": started},
        result,
    )


# ─────────────────────────────────────────────────────────────────────────────
# Write tools (ported from external apex-mcp, MIT) — all go through
# protocol_write which forces dry_run=True by default and captures the PL/SQL
# log. Applying requires dry_run=False + explicit user approval per
# WORKSPACE_CHANGE_PROTOCOL.md. UI-level writes must target a Working Copy.
# ─────────────────────────────────────────────────────────────────────────────


def _run_write(tool_name: str, fn, dry_run: bool, **kwargs) -> dict:
    return protocol_write(tool_name)(fn)(**kwargs, dry_run=dry_run)


# Last verified: 2026-04-28
@mcp.tool()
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
    dry_run: bool = True,
) -> dict:
    """Scaffold a new APEX application (flow + UT42 theme + auth + nav menu + nav bar).

    After create_app, add pages/regions/items/..., then call finalize_app.
    MUTATION — defaults to dry_run=True.
    """
    started = logging_util.now_iso()
    result = _run_write(
        "create_app", tools_write.create_app, dry_run,
        app_id=app_id, app_name=app_name, app_alias=app_alias,
        login_page=login_page, home_page=home_page, schema=schema,
        language=language, date_format=date_format,
        auth_type=auth_type, theme_style=theme_style,
    )
    return _auto(
        "create_app",
        {"app_id": app_id, "app_name": app_name, "dry_run": dry_run, "_started_at": started},
        result,
    )


# Last verified: 2026-04-28
@mcp.tool()
def attach_app(application_id: int, dry_run: bool = True) -> dict:
    """Attach to an existing APEX app so add_*/generate_* tools can mutate it.

    Unlike create_app (which scaffolds a brand-new app), attach_app opens an
    import session against an existing application_id. After this call,
    add_page / generate_analytics_page / generate_crud / etc. will all target
    the existing app. Finish with finalize_app.

    UI-level writes still require a Working Copy target per
    WORKSPACE_CHANGE_PROTOCOL.md §3.2 — this tool does not classify the target.
    """
    started = logging_util.now_iso()
    result = _run_write(
        "attach_app", tools_write.attach_app, dry_run,
        application_id=application_id,
    )
    return _auto(
        "attach_app",
        {"app_id": application_id, "dry_run": dry_run, "_started_at": started},
        result,
    )


# Last verified: 2026-04-28
@mcp.tool()
def finalize_app(dry_run: bool = True) -> dict:
    """Commit the current import session (wwv_flow_imp.import_end). Call after all components added."""
    started = logging_util.now_iso()
    result = _run_write("finalize_app", tools_write.finalize_app, dry_run)
    return _auto("finalize_app", {"dry_run": dry_run, "_started_at": started}, result)


# Last verified: 2026-04-28
@mcp.tool()
def delete_app(app_id: int, dry_run: bool = True) -> dict:
    """Permanently delete an APEX application. MUTATION — defaults to dry_run=True."""
    started = logging_util.now_iso()
    result = _run_write("delete_app", tools_write.delete_app, dry_run, app_id=app_id)
    return _auto("delete_app", {"app_id": app_id, "dry_run": dry_run, "_started_at": started}, result)


# Last verified: 2026-04-28
@mcp.tool()
def add_page(
    page_id: int,
    page_name: str,
    page_type: str = "blank",
    auth_scheme: Optional[str] = None,
    help_text: str = "",
    dry_run: bool = True,
) -> dict:
    """Add a page to the current APEX app.

    page_type: "blank" | "report" | "form" | "login" | "dashboard" | "modal" | "global".
    """
    started = logging_util.now_iso()
    result = _run_write(
        "add_page", tools_write.add_page, dry_run,
        page_id=page_id, page_name=page_name, page_type=page_type,
        auth_scheme=auth_scheme, help_text=help_text,
    )
    return _auto(
        "add_page",
        {"page_id": page_id, "page_name": page_name, "dry_run": dry_run, "_started_at": started},
        result,
    )


# Last verified: 2026-04-28
@mcp.tool()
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
    dry_run: bool = True,
) -> dict:
    """Add a region to a page. Types: static | html | ir | form | chart | plsql | cards | list | tree | map."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_region", tools_write.add_region, dry_run,
        page_id=page_id, region_name=region_name, region_type=region_type,
        sequence=sequence, source_sql=source_sql, static_content=static_content,
        template=template, grid_column=grid_column, download_formats=download_formats,
    )
    return _auto(
        "add_region",
        {"page_id": page_id, "region_name": region_name, "region_type": region_type,
         "dry_run": dry_run, "_started_at": started},
        result,
    )


# Last verified: 2026-04-28
@mcp.tool()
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
    dry_run: bool = True,
) -> dict:
    """Add a form item to a region. Auto-prefixes item_name with P{page_id}_ if missing."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_item", tools_write.add_item, dry_run,
        page_id=page_id, region_name=region_name, item_name=item_name,
        item_type=item_type, label=label, sequence=sequence,
        source_column=source_column, lov_name=lov_name, is_required=is_required,
        placeholder=placeholder, default_value=default_value,
        read_only=read_only, colspan=colspan,
    )
    return _auto(
        "add_item",
        {"page_id": page_id, "region_name": region_name, "item_name": item_name,
         "item_type": item_type, "dry_run": dry_run, "_started_at": started},
        result,
    )


# Last verified: 2026-04-28
@mcp.tool()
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
    dry_run: bool = True,
) -> dict:
    """Add a button to a region. action: submit | redirect | da."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_button", tools_write.add_button, dry_run,
        page_id=page_id, region_name=region_name, button_name=button_name,
        label=label, action=action, sequence=sequence, position=position,
        hot=hot, icon=icon, url=url, condition_type=condition_type,
        condition_expr=condition_expr,
    )
    return _auto(
        "add_button",
        {"page_id": page_id, "region_name": region_name, "button_name": button_name,
         "action": action, "dry_run": dry_run, "_started_at": started},
        result,
    )


# Last verified: 2026-04-28
@mcp.tool()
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
    dry_run: bool = True,
) -> dict:
    """Add a page process. process_type: dml | plsql | ajax | close_dialog | clear_cache."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_process", tools_write.add_process, dry_run,
        page_id=page_id, process_name=process_name, process_type=process_type,
        sequence=sequence, source=source, table_name=table_name,
        return_pk_item=return_pk_item, condition_button=condition_button,
        success_message=success_message, error_message=error_message, point=point,
    )
    return _auto(
        "add_process",
        {"page_id": page_id, "process_name": process_name, "process_type": process_type,
         "dry_run": dry_run, "_started_at": started},
        result,
    )


# Last verified: 2026-04-28
@mcp.tool()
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
    dry_run: bool = True,
) -> dict:
    """Add a Dynamic Action (client-side event handler).

    event: click | change | page-load | keydown | custom.
    action_type: execute_javascript | submit_page | set_value | show | hide | enable | disable | refresh | plsql.
    """
    started = logging_util.now_iso()
    result = _run_write(
        "add_dynamic_action", tools_write.add_dynamic_action, dry_run,
        page_id=page_id, da_name=da_name, event=event,
        trigger_element=trigger_element, action_type=action_type,
        javascript_code=javascript_code, plsql_code=plsql_code,
        affected_element=affected_element, sequence=sequence, fire_on_init=fire_on_init,
    )
    return _auto(
        "add_dynamic_action",
        {"page_id": page_id, "da_name": da_name, "event": event, "action_type": action_type,
         "dry_run": dry_run, "_started_at": started},
        result,
    )


# Last verified: 2026-04-28
@mcp.tool()
def add_lov(
    lov_name: str,
    lov_type: str = "sql",
    sql_query: str = "",
    static_values: Optional[list[dict]] = None,
    dry_run: bool = True,
) -> dict:
    """Create a shared List of Values. lov_type: sql | static."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_lov", tools_write.add_lov, dry_run,
        lov_name=lov_name, lov_type=lov_type,
        sql_query=sql_query, static_values=static_values,
    )
    return _auto(
        "add_lov",
        {"lov_name": lov_name, "lov_type": lov_type, "dry_run": dry_run, "_started_at": started},
        result,
    )


# Last verified: 2026-04-28
@mcp.tool()
def add_auth_scheme(
    scheme_name: str,
    function_body: str,
    error_message: str = "Access denied.",
    caching: str = "BY_USER_BY_SESSION",
    dry_run: bool = True,
) -> dict:
    """Create an Authorization Scheme (PL/SQL function returning BOOLEAN)."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_auth_scheme", tools_write.add_auth_scheme, dry_run,
        scheme_name=scheme_name, function_body=function_body,
        error_message=error_message, caching=caching,
    )
    return _auto(
        "add_auth_scheme",
        {"scheme_name": scheme_name, "caching": caching, "dry_run": dry_run, "_started_at": started},
        result,
    )


# Last verified: 2026-04-28
@mcp.tool()
def add_nav_item(
    item_name: str,
    target_page: int,
    sequence: int = 10,
    icon: str = "fa-circle",
    auth_scheme: str = "",
    parent_item: str = "",
    dry_run: bool = True,
) -> dict:
    """Add an item to the Navigation Menu (side nav)."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_nav_item", tools_write.add_nav_item, dry_run,
        item_name=item_name, target_page=target_page, sequence=sequence,
        icon=icon, auth_scheme=auth_scheme, parent_item=parent_item,
    )
    return _auto(
        "add_nav_item",
        {"item_name": item_name, "target_page": target_page,
         "dry_run": dry_run, "_started_at": started},
        result,
    )


# Last verified: 2026-04-28
@mcp.tool()
def undo_last(steps: int = 1, dry_run: bool = True) -> dict:
    """Undo the last N tracked component creations in reverse (LIFO)."""
    started = logging_util.now_iso()
    result = _run_write("undo_last", tools_write.undo_last, dry_run, steps=steps)
    return _auto(
        "undo_last",
        {"steps": steps, "dry_run": dry_run, "_started_at": started},
        result,
    )


# Last verified: 2026-04-28
@mcp.tool()
def begin_batch() -> dict:
    """Enter batch mode — subsequent plsql calls queue instead of executing.

    Not gated by dry_run (state change only). Call commit_batch to flush.
    """
    started = logging_util.now_iso()
    result = tools_write.begin_batch()
    return _auto("begin_batch", {"_started_at": started}, result)


# Last verified: 2026-04-28
@mcp.tool()
def commit_batch(rollback_on_error: bool = True) -> dict:
    """Flush the batch queue: execute all queued statements and commit (or rollback on error)."""
    started = logging_util.now_iso()
    result = tools_write.commit_batch(rollback_on_error=rollback_on_error)
    return _auto(
        "commit_batch",
        {"rollback_on_error": rollback_on_error, "_started_at": started},
        result,
    )


# ─────────────────────────────────────────────────────────────────────────────
# App-level writes
# ─────────────────────────────────────────────────────────────────────────────


# Last verified: 2026-04-28
@mcp.tool()
def add_app_item(
    item_name: str,
    protection: str = "I",
    session_state_function: str = "",
    dry_run: bool = True,
) -> dict:
    """Create an Application Item (session-level variable). protection: I (restricted) or C (checksum)."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_app_item", tools_write.add_app_item, dry_run,
        item_name=item_name, protection=protection,
        session_state_function=session_state_function,
    )
    return _auto("add_app_item",
                 {"item_name": item_name, "protection": protection,
                  "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def add_app_process(
    process_name: str,
    plsql_body: str,
    point: str = "ON_NEW_INSTANCE",
    sequence: int = 10,
    condition_type: str = "",
    condition_expr: str = "",
    dry_run: bool = True,
) -> dict:
    """Create an Application Process. point: ON_NEW_INSTANCE | ON_SUBMIT | BEFORE_LOGIN | AFTER_LOGIN."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_app_process", tools_write.add_app_process, dry_run,
        process_name=process_name, plsql_body=plsql_body, point=point,
        sequence=sequence, condition_type=condition_type, condition_expr=condition_expr,
    )
    return _auto("add_app_process",
                 {"process_name": process_name, "point": point,
                  "dry_run": dry_run, "_started_at": started},
                 result)


# ─────────────────────────────────────────────────────────────────────────────
# Validation + computation
# ─────────────────────────────────────────────────────────────────────────────


# Last verified: 2026-04-28
@mcp.tool()
def add_item_validation(
    page_id: int,
    item_name: str,
    validation_name: str,
    validation_type: str = "not_null",
    validation_expression: str = "",
    error_message: str = "",
    sequence: int = 10,
    condition_item: str = "",
    dry_run: bool = True,
) -> dict:
    """Add a validation to a page item.

    validation_type: not_null | max_length | min_length | regex |
        plsql_expression | plsql_function | item_not_null_or_zero.
    """
    started = logging_util.now_iso()
    result = _run_write(
        "add_item_validation", tools_write.add_item_validation, dry_run,
        page_id=page_id, item_name=item_name, validation_name=validation_name,
        validation_type=validation_type, validation_expression=validation_expression,
        error_message=error_message, sequence=sequence, condition_item=condition_item,
    )
    return _auto("add_item_validation",
                 {"page_id": page_id, "item_name": item_name,
                  "validation_type": validation_type,
                  "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def add_item_computation(
    page_id: int,
    item_name: str,
    computation_type: str = "static_value",
    computation_expression: str = "",
    computation_point: str = "BEFORE_HEADER",
    sequence: int = 10,
    condition_item: str = "",
    dry_run: bool = True,
) -> dict:
    """Add a computation to derive a page item value.

    computation_type: static_value | plsql_expression | plsql_function | query | item_value | sequence.
    """
    started = logging_util.now_iso()
    result = _run_write(
        "add_item_computation", tools_write.add_item_computation, dry_run,
        page_id=page_id, item_name=item_name, computation_type=computation_type,
        computation_expression=computation_expression, computation_point=computation_point,
        sequence=sequence, condition_item=condition_item,
    )
    return _auto("add_item_computation",
                 {"page_id": page_id, "item_name": item_name,
                  "computation_type": computation_type,
                  "dry_run": dry_run, "_started_at": started},
                 result)


# ─────────────────────────────────────────────────────────────────────────────
# JS / CSS
# ─────────────────────────────────────────────────────────────────────────────


# Last verified: 2026-04-28
@mcp.tool()
def add_page_js(
    page_id: int,
    javascript_code: str,
    js_file_urls: str = "",
    dry_run: bool = True,
) -> dict:
    """Inject inline JavaScript (and optional external file URLs) into a page."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_page_js", tools_write.add_page_js, dry_run,
        page_id=page_id, javascript_code=javascript_code, js_file_urls=js_file_urls,
    )
    return _auto("add_page_js",
                 {"page_id": page_id, "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def add_page_css(
    page_id: int,
    css_code: str,
    css_file_urls: str = "",
    dry_run: bool = True,
) -> dict:
    """Inject inline CSS (and optional external stylesheet URLs) into a page."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_page_css", tools_write.add_page_css, dry_run,
        page_id=page_id, css_code=css_code, css_file_urls=css_file_urls,
    )
    return _auto("add_page_css",
                 {"page_id": page_id, "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def add_global_js(function_name: str, javascript_code: str, description: str = "") -> dict:
    """Prepare truly-global JS content + upload instructions for Shared Components > Static Files.

    Returns the prepared content and the exact upload steps — does NOT write to APEX.
    (Truly-global JS must be a static file referenced from App Properties.)
    """
    started = logging_util.now_iso()
    result = tools_write.add_global_js(
        function_name=function_name, javascript_code=javascript_code, description=description,
    )
    return _auto("add_global_js",
                 {"function_name": function_name, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def add_global_css(stylesheet_name: str, css_code: str, description: str = "") -> dict:
    """Prepare truly-global CSS content + upload instructions for Shared Components > Static Files."""
    started = logging_util.now_iso()
    result = tools_write.add_global_css(
        stylesheet_name=stylesheet_name, css_code=css_code, description=description,
    )
    return _auto("add_global_css",
                 {"stylesheet_name": stylesheet_name, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def generate_ajax_handler(
    page_id: int,
    callback_name: str,
    plsql_code: str,
    input_items: Optional[list[str]] = None,
    return_json: bool = True,
    auto_add_js: bool = True,
    dry_run: bool = True,
) -> dict:
    """Create an AJAX callback (ON_DEMAND PL/SQL) + generate/inject the JS caller function."""
    started = logging_util.now_iso()
    result = _run_write(
        "generate_ajax_handler", tools_write.generate_ajax_handler, dry_run,
        page_id=page_id, callback_name=callback_name, plsql_code=plsql_code,
        input_items=input_items, return_json=return_json, auto_add_js=auto_add_js,
    )
    return _auto("generate_ajax_handler",
                 {"page_id": page_id, "callback_name": callback_name,
                  "dry_run": dry_run, "_started_at": started},
                 result)


# ─────────────────────────────────────────────────────────────────────────────
# Page delete / copy via supported APIs (no direct DML on WWV_FLOW_*)
# ─────────────────────────────────────────────────────────────────────────────


# Last verified: 2026-04-28
@mcp.tool()
def delete_page(application_id: int, page_id: int, dry_run: bool = True) -> dict:
    """Delete a page via wwv_flow_page_dev.delete_page (supported API). Refuses page 0."""
    started = logging_util.now_iso()
    result = _run_write(
        "delete_page", tools_write.delete_page, dry_run,
        application_id=application_id, page_id=page_id,
    )
    return _auto("delete_page",
                 {"application_id": application_id, "page_id": page_id,
                  "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def copy_page(
    source_app_id: int,
    source_page_id: int,
    target_app_id: int,
    target_page_id: int,
    new_page_name: str = "",
    dry_run: bool = True,
) -> dict:
    """Copy a page via wwv_flow_copy.copy_page (supported API, with wwv_flow_utilities fallback)."""
    started = logging_util.now_iso()
    result = _run_write(
        "copy_page", tools_write.copy_page, dry_run,
        source_app_id=source_app_id, source_page_id=source_page_id,
        target_app_id=target_app_id, target_page_id=target_page_id,
        new_page_name=new_page_name,
    )
    return _auto("copy_page",
                 {"source_app_id": source_app_id, "source_page_id": source_page_id,
                  "target_app_id": target_app_id, "target_page_id": target_page_id,
                  "dry_run": dry_run, "_started_at": started},
                 result)


# ─────────────────────────────────────────────────────────────────────────────
# Visual region tools (JET charts + rich HTML cards/calendar)
# ─────────────────────────────────────────────────────────────────────────────


# Last verified: 2026-04-28
@mcp.tool()
def add_jet_chart(
    page_id: int,
    region_name: str,
    chart_type: str = "bar",
    sql_query: str = "",
    label_column: str = "LABEL",
    value_column: str = "VALUE",
    series_name: str = "",
    height: int = 400,
    y_axis_title: str = "",
    x_axis_title: str = "",
    legend_position: str = "end",
    orientation: str = "vertical",
    sequence: int = 20,
    extra_series: Optional[list[dict]] = None,
    dry_run: bool = True,
) -> dict:
    """Add an Oracle JET chart. chart_type: bar | bar_horizontal | line | area | pie | donut | combo."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_jet_chart", tools_visual.add_jet_chart, dry_run,
        page_id=page_id, region_name=region_name, chart_type=chart_type,
        sql_query=sql_query, label_column=label_column, value_column=value_column,
        series_name=series_name, height=height,
        y_axis_title=y_axis_title, x_axis_title=x_axis_title,
        legend_position=legend_position, orientation=orientation,
        sequence=sequence, extra_series=extra_series,
    )
    return _auto("add_jet_chart",
                 {"page_id": page_id, "region_name": region_name, "chart_type": chart_type,
                  "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def add_gauge(
    page_id: int,
    region_name: str,
    sql_query: str,
    value_column: str = "VALUE",
    min_value: float = 0,
    max_value: float = 100,
    height: int = 300,
    sequence: int = 20,
    dry_run: bool = True,
) -> dict:
    """Add a dial gauge for a single numeric KPI (e.g. completion %)."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_gauge", tools_visual.add_gauge, dry_run,
        page_id=page_id, region_name=region_name, sql_query=sql_query,
        value_column=value_column, min_value=min_value, max_value=max_value,
        height=height, sequence=sequence,
    )
    return _auto("add_gauge",
                 {"page_id": page_id, "region_name": region_name,
                  "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def add_funnel(
    page_id: int,
    region_name: str,
    sql_query: str,
    label_column: str = "LABEL",
    value_column: str = "VALUE",
    series_name: str = "",
    height: int = 380,
    sequence: int = 20,
    dry_run: bool = True,
) -> dict:
    """Add a funnel chart for pipeline / conversion stages."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_funnel", tools_visual.add_funnel, dry_run,
        page_id=page_id, region_name=region_name, sql_query=sql_query,
        label_column=label_column, value_column=value_column,
        series_name=series_name, height=height, sequence=sequence,
    )
    return _auto("add_funnel",
                 {"page_id": page_id, "region_name": region_name,
                  "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def add_calendar(
    page_id: int,
    region_name: str,
    sql_query: str,
    date_column: str,
    title_column: str,
    end_date_column: Optional[str] = None,
    display_as: str = "month",
    sequence: int = 10,
    dry_run: bool = True,
) -> dict:
    """Add a native CSS calendar region (month | week | day | list view)."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_calendar", tools_visual.add_calendar, dry_run,
        page_id=page_id, region_name=region_name, sql_query=sql_query,
        date_column=date_column, title_column=title_column,
        end_date_column=end_date_column, display_as=display_as, sequence=sequence,
    )
    return _auto("add_calendar",
                 {"page_id": page_id, "region_name": region_name, "display_as": display_as,
                  "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def add_metric_cards(
    page_id: int,
    region_name: str,
    metrics: list[dict],
    sequence: int = 10,
    columns: int = 4,
    style: str = "gradient",
    dry_run: bool = True,
) -> dict:
    """Add a row of metric cards with animated counters. style: gradient | white | dark."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_metric_cards", tools_visual.add_metric_cards, dry_run,
        page_id=page_id, region_name=region_name, metrics=metrics,
        sequence=sequence, columns=columns, style=style,
    )
    return _auto("add_metric_cards",
                 {"page_id": page_id, "region_name": region_name,
                  "metric_count": len(metrics), "style": style,
                  "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def add_sparkline(
    page_id: int,
    region_name: str,
    metrics: list[dict],
    sequence: int = 10,
    columns: int = 4,
    dry_run: bool = True,
) -> dict:
    """Add metric cards with inline mini bar-chart sparklines from a trend SQL."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_sparkline", tools_visual.add_sparkline, dry_run,
        page_id=page_id, region_name=region_name, metrics=metrics,
        sequence=sequence, columns=columns,
    )
    return _auto("add_sparkline",
                 {"page_id": page_id, "region_name": region_name,
                  "metric_count": len(metrics),
                  "dry_run": dry_run, "_started_at": started},
                 result)


# ─────────────────────────────────────────────────────────────────────────────
# High-level generators
# ─────────────────────────────────────────────────────────────────────────────


# Last verified: 2026-04-28
@mcp.tool()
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
    dry_run: bool = True,
) -> dict:
    """Generate a complete list + form CRUD pair for a DB table.

    Introspects the table (columns, PKs, FKs). Creates:
    - An IR list page with edit link + New button
    - A form page with typed items, auto-LOVs for FKs, Save/Cancel/Delete,
      DML process, and redirect to list on success.
    """
    started = logging_util.now_iso()
    result = _run_write(
        "generate_crud", tools_generators.generate_crud, dry_run,
        table_name=table_name, list_page_id=list_page_id, form_page_id=form_page_id,
        list_page_name=list_page_name, form_page_name=form_page_name,
        auth_scheme=auth_scheme, audit_columns=audit_columns, editable=editable,
        items_per_page=items_per_page, button_labels=button_labels,
    )
    return _auto("generate_crud",
                 {"table_name": table_name, "list_page_id": list_page_id,
                  "form_page_id": form_page_id, "editable": editable,
                  "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def generate_dashboard(
    page_id: int,
    page_name: str = "Dashboard",
    kpi_queries: Optional[list[dict]] = None,
    ir_sql: str = "",
    ir_title: str = "Recent Records",
    dry_run: bool = True,
) -> dict:
    """Generate a dashboard page: UT42 KPI card row + bottom Interactive Report."""
    started = logging_util.now_iso()
    result = _run_write(
        "generate_dashboard", tools_generators.generate_dashboard, dry_run,
        page_id=page_id, page_name=page_name, kpi_queries=kpi_queries,
        ir_sql=ir_sql, ir_title=ir_title,
    )
    return _auto("generate_dashboard",
                 {"page_id": page_id, "page_name": page_name,
                  "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def generate_login(
    page_id: int = 101,
    page_name: str = "Login",
    app_name: str = "",
    username_label: str = "Username",
    password_label: str = "Password",
    login_button_label: str = "Sign In",
    auth_process_plsql: str = "",
    dry_run: bool = True,
) -> dict:
    """Generate a centered login page: username + password + Sign In + auth process."""
    started = logging_util.now_iso()
    result = _run_write(
        "generate_login", tools_generators.generate_login, dry_run,
        page_id=page_id, page_name=page_name, app_name=app_name,
        username_label=username_label, password_label=password_label,
        login_button_label=login_button_label, auth_process_plsql=auth_process_plsql,
    )
    return _auto("generate_login",
                 {"page_id": page_id, "page_name": page_name,
                  "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def generate_report_page(
    page_id: int,
    page_name: str,
    sql_query: str,
    filter_items: Optional[list[dict]] = None,
    title: str = "",
    auth_scheme: str = "",
    include_export: bool = True,
    sequence: int = 10,
    dry_run: bool = True,
) -> dict:
    """Generate an Interactive Report page with optional filter items at the top."""
    started = logging_util.now_iso()
    result = _run_write(
        "generate_report_page", tools_generators.generate_report_page, dry_run,
        page_id=page_id, page_name=page_name, sql_query=sql_query,
        filter_items=filter_items, title=title, auth_scheme=auth_scheme,
        include_export=include_export, sequence=sequence,
    )
    return _auto("generate_report_page",
                 {"page_id": page_id, "page_name": page_name,
                  "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def generate_analytics_page(
    page_id: int,
    page_name: str = "Analytics",
    metrics: Optional[list[dict]] = None,
    charts: Optional[list[dict]] = None,
    auth_scheme: Optional[str] = None,
    dry_run: bool = True,
) -> dict:
    """Compose an analytics page from metric cards + JET charts in one call."""
    started = logging_util.now_iso()
    result = _run_write(
        "generate_analytics_page", tools_generators.generate_analytics_page, dry_run,
        page_id=page_id, page_name=page_name, metrics=metrics,
        charts=charts, auth_scheme=auth_scheme,
    )
    return _auto("generate_analytics_page",
                 {"page_id": page_id, "page_name": page_name,
                  "dry_run": dry_run, "_started_at": started},
                 result)


# ─────────────────────────────────────────────────────────────────────────────
# Advanced region tools
# ─────────────────────────────────────────────────────────────────────────────


# Last verified: 2026-04-28
@mcp.tool()
def add_notification_region(
    page_id: int,
    region_name: str,
    message: str = "",
    message_sql: str = "",
    notification_type: str = "info",
    dismissible: bool = True,
    sequence: int = 5,
    condition_item: str = "",
    dry_run: bool = True,
) -> dict:
    """Add an inline alert region. notification_type: info | success | warning | error."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_notification_region", tools_advanced.add_notification_region, dry_run,
        page_id=page_id, region_name=region_name, message=message,
        message_sql=message_sql, notification_type=notification_type,
        dismissible=dismissible, sequence=sequence, condition_item=condition_item,
    )
    return _auto("add_notification_region",
                 {"page_id": page_id, "region_name": region_name,
                  "notification_type": notification_type,
                  "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def add_interactive_grid(
    page_id: int,
    region_name: str,
    table_name: str,
    sql_query: str = "",
    editable: bool = True,
    add_row: bool = True,
    sequence: int = 10,
    dry_run: bool = True,
) -> dict:
    """Add an Interactive Grid (spreadsheet-like editable region)."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_interactive_grid", tools_advanced.add_interactive_grid, dry_run,
        page_id=page_id, region_name=region_name, table_name=table_name,
        sql_query=sql_query, editable=editable, add_row=add_row, sequence=sequence,
    )
    return _auto("add_interactive_grid",
                 {"page_id": page_id, "region_name": region_name, "table_name": table_name,
                  "editable": editable, "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def add_search_bar(
    page_id: int,
    region_name: str,
    target_region_name: str,
    search_item_name: str = "SEARCH",
    search_label: str = "Search",
    placeholder: str = "Type to search...",
    sequence: int = 5,
    dry_run: bool = True,
) -> dict:
    """Search input + Dynamic Action that filters an IR region on keyup."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_search_bar", tools_advanced.add_search_bar, dry_run,
        page_id=page_id, region_name=region_name,
        target_region_name=target_region_name, search_item_name=search_item_name,
        search_label=search_label, placeholder=placeholder, sequence=sequence,
    )
    return _auto("add_search_bar",
                 {"page_id": page_id, "region_name": region_name,
                  "target_region": target_region_name,
                  "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def add_timeline(
    page_id: int,
    region_name: str,
    sql_query: str,
    date_col: str,
    title_col: str,
    body_col: str,
    icon_col: str = "",
    sequence: int = 10,
    dry_run: bool = True,
) -> dict:
    """Vertical timeline from a SQL cursor. date_col / title_col / body_col are column names."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_timeline", tools_advanced.add_timeline, dry_run,
        page_id=page_id, region_name=region_name, sql_query=sql_query,
        date_col=date_col, title_col=title_col, body_col=body_col,
        icon_col=icon_col, sequence=sequence,
    )
    return _auto("add_timeline",
                 {"page_id": page_id, "region_name": region_name,
                  "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def add_breadcrumb(
    page_id: int,
    region_name: str,
    entries: list[dict],
    sequence: int = 1,
    dry_run: bool = True,
) -> dict:
    """Breadcrumb nav. entries: [{"label": str, "page_id": int | None (None = active)}]."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_breadcrumb", tools_advanced.add_breadcrumb, dry_run,
        page_id=page_id, region_name=region_name, entries=entries, sequence=sequence,
    )
    return _auto("add_breadcrumb",
                 {"page_id": page_id, "region_name": region_name,
                  "entries_count": len(entries),
                  "dry_run": dry_run, "_started_at": started},
                 result)


# ─────────────────────────────────────────────────────────────────────────────
# Rich UI tools (HTML + inline CSS via NATIVE_PLSQL regions)
# ─────────────────────────────────────────────────────────────────────────────


# Last verified: 2026-04-28
@mcp.tool()
def add_hero_banner(
    page_id: int,
    title: str,
    subtitle: str = "",
    stats: Optional[list[dict]] = None,
    bg_color: str = "blue",
    button_label: str = "",
    button_url: str = "",
    title_size: str = "1.7rem",
    subtitle_size: str = "1rem",
    custom_css: str = "",
    sequence: int = 5,
    dry_run: bool = True,
) -> dict:
    """Full-width hero banner with title, subtitle, optional KPI stats, optional CTA."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_hero_banner", tools_ui.add_hero_banner, dry_run,
        page_id=page_id, title=title, subtitle=subtitle, stats=stats,
        bg_color=bg_color, button_label=button_label, button_url=button_url,
        title_size=title_size, subtitle_size=subtitle_size,
        custom_css=custom_css, sequence=sequence,
    )
    return _auto("add_hero_banner",
                 {"page_id": page_id, "title": title, "bg_color": bg_color,
                  "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def add_kpi_row(
    page_id: int,
    region_name: str,
    metrics: list[dict],
    value_size: str = "1.4rem",
    custom_css: str = "",
    sequence: int = 10,
    dry_run: bool = True,
) -> dict:
    """Compact horizontal KPI strip (3-6 metrics, one line). Lighter than metric_cards."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_kpi_row", tools_ui.add_kpi_row, dry_run,
        page_id=page_id, region_name=region_name, metrics=metrics,
        value_size=value_size, custom_css=custom_css, sequence=sequence,
    )
    return _auto("add_kpi_row",
                 {"page_id": page_id, "region_name": region_name,
                  "metric_count": len(metrics),
                  "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def add_progress_tracker(
    page_id: int,
    region_name: str,
    steps: list[str],
    current_step: int = 1,
    color: str = "blue",
    completed_label: str = "",
    custom_css: str = "",
    sequence: int = 10,
    dry_run: bool = True,
) -> dict:
    """Numbered horizontal progress tracker for wizards / multi-stage flows."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_progress_tracker", tools_ui.add_progress_tracker, dry_run,
        page_id=page_id, region_name=region_name, steps=steps,
        current_step=current_step, color=color,
        completed_label=completed_label, custom_css=custom_css, sequence=sequence,
    )
    return _auto("add_progress_tracker",
                 {"page_id": page_id, "region_name": region_name,
                  "current_step": current_step, "total_steps": len(steps),
                  "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def add_alert_box(
    page_id: int,
    message: str,
    alert_type: str = "info",
    title: str = "",
    dismissible: bool = True,
    icon: str = "",
    custom_css: str = "",
    sequence: int = 5,
    dry_run: bool = True,
) -> dict:
    """Styled alert box: alert_type = info | success | warning | error."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_alert_box", tools_ui.add_alert_box, dry_run,
        page_id=page_id, message=message, alert_type=alert_type, title=title,
        dismissible=dismissible, icon=icon, custom_css=custom_css, sequence=sequence,
    )
    return _auto("add_alert_box",
                 {"page_id": page_id, "alert_type": alert_type,
                  "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def add_stat_delta(
    page_id: int,
    region_name: str,
    metrics: list[dict],
    columns: int = 4,
    delta_label: str = "vs previous",
    custom_css: str = "",
    sequence: int = 10,
    dry_run: bool = True,
) -> dict:
    """Metric cards with current value + delta arrow (% change vs previous period)."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_stat_delta", tools_ui.add_stat_delta, dry_run,
        page_id=page_id, region_name=region_name, metrics=metrics,
        columns=columns, delta_label=delta_label,
        custom_css=custom_css, sequence=sequence,
    )
    return _auto("add_stat_delta",
                 {"page_id": page_id, "region_name": region_name,
                  "metric_count": len(metrics),
                  "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def add_quick_links(
    page_id: int,
    region_name: str,
    links: list[dict],
    columns: int = 4,
    custom_css: str = "",
    sequence: int = 10,
    dry_run: bool = True,
) -> dict:
    """Grid of quick-action icon buttons (label, url, icon, color, optional badge)."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_quick_links", tools_ui.add_quick_links, dry_run,
        page_id=page_id, region_name=region_name, links=links,
        columns=columns, custom_css=custom_css, sequence=sequence,
    )
    return _auto("add_quick_links",
                 {"page_id": page_id, "region_name": region_name,
                  "link_count": len(links),
                  "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def add_collapsible_region(
    page_id: int,
    region_name: str,
    content_html: str = "",
    content_sql: str = "",
    collapsed: bool = False,
    custom_css: str = "",
    sequence: int = 10,
    dry_run: bool = True,
) -> dict:
    """Titled panel that toggles open/closed. Body via content_html or content_sql."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_collapsible_region", tools_ui.add_collapsible_region, dry_run,
        page_id=page_id, region_name=region_name, content_html=content_html,
        content_sql=content_sql, collapsed=collapsed,
        custom_css=custom_css, sequence=sequence,
    )
    return _auto("add_collapsible_region",
                 {"page_id": page_id, "region_name": region_name,
                  "collapsed": collapsed,
                  "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def add_tabs_container(
    page_id: int,
    region_name: str,
    tabs: list[dict],
    color: str = "blue",
    custom_css: str = "",
    sequence: int = 10,
    dry_run: bool = True,
) -> dict:
    """Horizontal tab bar. tabs: [{label, icon?, html? | sql?}]."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_tabs_container", tools_ui.add_tabs_container, dry_run,
        page_id=page_id, region_name=region_name, tabs=tabs,
        color=color, custom_css=custom_css, sequence=sequence,
    )
    return _auto("add_tabs_container",
                 {"page_id": page_id, "region_name": region_name,
                  "tab_count": len(tabs),
                  "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def add_data_card_grid(
    page_id: int,
    region_name: str,
    sql_query: str,
    title_column: str = "TITLE",
    subtitle_column: str = "",
    value_column: str = "VALUE",
    badge_column: str = "",
    url_column: str = "",
    color: str = "blue",
    columns: int = 3,
    custom_css: str = "",
    sequence: int = 10,
    dry_run: bool = True,
) -> dict:
    """SQL-driven card grid — each row becomes a visual card (title/subtitle/value/badge/url)."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_data_card_grid", tools_ui.add_data_card_grid, dry_run,
        page_id=page_id, region_name=region_name, sql_query=sql_query,
        title_column=title_column, subtitle_column=subtitle_column,
        value_column=value_column, badge_column=badge_column,
        url_column=url_column, color=color, columns=columns,
        custom_css=custom_css, sequence=sequence,
    )
    return _auto("add_data_card_grid",
                 {"page_id": page_id, "region_name": region_name,
                  "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def add_percent_bars(
    page_id: int,
    region_name: str,
    sql_query: str,
    label_column: str = "LABEL",
    value_column: str = "VALUE",
    color: str = "blue",
    show_values: bool = True,
    custom_css: str = "",
    sequence: int = 10,
    dry_run: bool = True,
) -> dict:
    """Horizontal percent bars (pure HTML, values normalized to the max)."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_percent_bars", tools_ui.add_percent_bars, dry_run,
        page_id=page_id, region_name=region_name, sql_query=sql_query,
        label_column=label_column, value_column=value_column,
        color=color, show_values=show_values, custom_css=custom_css, sequence=sequence,
    )
    return _auto("add_percent_bars",
                 {"page_id": page_id, "region_name": region_name,
                  "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def add_icon_list(
    page_id: int,
    region_name: str,
    sql_query: str,
    label_column: str = "LABEL",
    value_column: str = "VALUE",
    icon_column: str = "",
    default_icon: str = "fa-circle",
    color: str = "blue",
    custom_css: str = "",
    sequence: int = 10,
    dry_run: bool = True,
) -> dict:
    """Vertical icon + label + value list from SQL. icon_column is optional."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_icon_list", tools_ui.add_icon_list, dry_run,
        page_id=page_id, region_name=region_name, sql_query=sql_query,
        label_column=label_column, value_column=value_column,
        icon_column=icon_column, default_icon=default_icon,
        color=color, custom_css=custom_css, sequence=sequence,
    )
    return _auto("add_icon_list",
                 {"page_id": page_id, "region_name": region_name,
                  "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def add_traffic_light(
    page_id: int,
    region_name: str,
    sql_query: str,
    label_column: str = "LABEL",
    status_column: str = "STATUS",
    custom_css: str = "",
    sequence: int = 10,
    dry_run: bool = True,
) -> dict:
    """Status grid. status values: GREEN/AMBER/RED or OK/WARNING/ERROR."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_traffic_light", tools_ui.add_traffic_light, dry_run,
        page_id=page_id, region_name=region_name, sql_query=sql_query,
        label_column=label_column, status_column=status_column,
        custom_css=custom_css, sequence=sequence,
    )
    return _auto("add_traffic_light",
                 {"page_id": page_id, "region_name": region_name,
                  "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def add_tag_cloud(
    page_id: int,
    region_name: str,
    sql_query: str,
    label_column: str = "LABEL",
    count_column: str = "CNT",
    custom_css: str = "",
    sequence: int = 10,
    dry_run: bool = True,
) -> dict:
    """Dynamic tag cloud — font size scales with count, colour rotates through a palette."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_tag_cloud", tools_ui.add_tag_cloud, dry_run,
        page_id=page_id, region_name=region_name, sql_query=sql_query,
        label_column=label_column, count_column=count_column,
        custom_css=custom_css, sequence=sequence,
    )
    return _auto("add_tag_cloud",
                 {"page_id": page_id, "region_name": region_name,
                  "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def add_leaderboard(
    page_id: int,
    region_name: str,
    sql_query: str,
    label_column: str = "LABEL",
    value_column: str = "VALUE",
    max_rows: int = 10,
    color: str = "blue",
    show_medals: bool = True,
    custom_css: str = "",
    sequence: int = 10,
    dry_run: bool = True,
) -> dict:
    """Ranked top-N list. Medal emojis for top 3 + proportional bar."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_leaderboard", tools_ui.add_leaderboard, dry_run,
        page_id=page_id, region_name=region_name, sql_query=sql_query,
        label_column=label_column, value_column=value_column,
        max_rows=max_rows, color=color, show_medals=show_medals,
        custom_css=custom_css, sequence=sequence,
    )
    return _auto("add_leaderboard",
                 {"page_id": page_id, "region_name": region_name,
                  "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def add_activity_stream(
    page_id: int,
    region_name: str,
    sql_query: str,
    text_column: str = "TEXT",
    date_column: str = "DT",
    icon_column: str = "",
    color_column: str = "",
    default_icon: str = "fa-circle",
    default_color: str = "blue",
    max_rows: int = 20,
    custom_css: str = "",
    sequence: int = 10,
    dry_run: bool = True,
) -> dict:
    """Scrollable audit/activity feed. Per-row icon+color columns optional."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_activity_stream", tools_ui.add_activity_stream, dry_run,
        page_id=page_id, region_name=region_name, sql_query=sql_query,
        text_column=text_column, date_column=date_column,
        icon_column=icon_column, color_column=color_column,
        default_icon=default_icon, default_color=default_color,
        max_rows=max_rows, custom_css=custom_css, sequence=sequence,
    )
    return _auto("add_activity_stream",
                 {"page_id": page_id, "region_name": region_name,
                  "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def add_status_matrix(
    page_id: int,
    region_name: str,
    sql_query: str,
    label_column: str = "LABEL",
    status_column: str = "STATUS",
    group_column: str = "",
    custom_css: str = "",
    sequence: int = 10,
    dry_run: bool = True,
) -> dict:
    """Card grid with status dots + colored badges. Status: ACTIVE/OK/PENDING/WARNING/ERROR/FAILED."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_status_matrix", tools_ui.add_status_matrix, dry_run,
        page_id=page_id, region_name=region_name, sql_query=sql_query,
        label_column=label_column, status_column=status_column,
        group_column=group_column, custom_css=custom_css, sequence=sequence,
    )
    return _auto("add_status_matrix",
                 {"page_id": page_id, "region_name": region_name,
                  "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def add_ribbon_stats(
    page_id: int,
    region_name: str,
    metrics: list[dict],
    bg_color: str = "#f8f9fa",
    custom_css: str = "",
    sequence: int = 10,
    dry_run: bool = True,
) -> dict:
    """Full-width ribbon with KPI stats side by side (icon + value + label per stat)."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_ribbon_stats", tools_ui.add_ribbon_stats, dry_run,
        page_id=page_id, region_name=region_name, metrics=metrics,
        bg_color=bg_color, custom_css=custom_css, sequence=sequence,
    )
    return _auto("add_ribbon_stats",
                 {"page_id": page_id, "region_name": region_name,
                  "metric_count": len(metrics),
                  "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def add_spotlight_metric(
    page_id: int,
    region_name: str,
    sql_query: str,
    label: str,
    color: str = "blue",
    icon: str = "fa-star",
    suffix: str = "",
    prefix: str = "",
    subtitle_sql: str = "",
    value_size: str = "3.2rem",
    icon_size: str = "2.4rem",
    custom_css: str = "",
    sequence: int = 10,
    dry_run: bool = True,
) -> dict:
    """Single large centered KPI spotlight: icon + big value + label + optional subtitle."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_spotlight_metric", tools_ui.add_spotlight_metric, dry_run,
        page_id=page_id, region_name=region_name, sql_query=sql_query, label=label,
        color=color, icon=icon, suffix=suffix, prefix=prefix,
        subtitle_sql=subtitle_sql, value_size=value_size, icon_size=icon_size,
        custom_css=custom_css, sequence=sequence,
    )
    return _auto("add_spotlight_metric",
                 {"page_id": page_id, "region_name": region_name,
                  "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def add_comparison_panel(
    page_id: int,
    region_name: str,
    left_label: str,
    left_metrics: list[dict],
    right_label: str,
    right_metrics: list[dict],
    left_color: str = "blue",
    right_color: str = "green",
    custom_css: str = "",
    sequence: int = 10,
    dry_run: bool = True,
) -> dict:
    """Side-by-side A vs B metrics panel."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_comparison_panel", tools_ui.add_comparison_panel, dry_run,
        page_id=page_id, region_name=region_name,
        left_label=left_label, left_metrics=left_metrics,
        right_label=right_label, right_metrics=right_metrics,
        left_color=left_color, right_color=right_color,
        custom_css=custom_css, sequence=sequence,
    )
    return _auto("add_comparison_panel",
                 {"page_id": page_id, "region_name": region_name,
                  "dry_run": dry_run, "_started_at": started},
                 result)


# ─────────────────────────────────────────────────────────────────────────────
# Direct-DML tools (UPDATE/DELETE on WWV_FLOW_* internal tables)
#
# These bypass WORKSPACE_CHANGE_PROTOCOL.md rule 6. In addition to the normal
# dry_run gate, they require the caller to explicitly pass allow_direct_dml=True
# to actually execute. Without that flag, the tool refuses (even when
# dry_run=False) and returns a warning. dry_run=True still shows a full preview.
#
# Prefer export_page → edit CLOB → install_page when the change fits that flow.
# ─────────────────────────────────────────────────────────────────────────────


# Last verified: 2026-04-28
@mcp.tool()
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
    dry_run: bool = True,
) -> dict:
    """Direct UPDATE on WWV_FLOW_PAGE_PLUGS. Needs allow_direct_dml=True to execute."""
    started = logging_util.now_iso()
    result = _run_write(
        "update_region", tools_direct_dml.update_region, dry_run,
        app_id=app_id, page_id=page_id, region_name=region_name,
        new_name=new_name, new_source_sql=new_source_sql,
        new_static_content=new_static_content, new_sequence=new_sequence,
        new_auth_scheme=new_auth_scheme, new_condition_type=new_condition_type,
        new_condition_expr=new_condition_expr, allow_direct_dml=allow_direct_dml,
    )
    return _auto("update_region",
                 {"app_id": app_id, "page_id": page_id, "region_name": region_name,
                  "dry_run": dry_run, "allow_direct_dml": allow_direct_dml,
                  "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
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
    dry_run: bool = True,
) -> dict:
    """Direct UPDATE on WWV_FLOW_STEP_ITEMS. Needs allow_direct_dml=True to execute."""
    started = logging_util.now_iso()
    result = _run_write(
        "update_item", tools_direct_dml.update_item, dry_run,
        app_id=app_id, page_id=page_id, item_name=item_name,
        new_label=new_label, new_item_type=new_item_type,
        new_default_value=new_default_value, new_source_column=new_source_column,
        new_lov_definition=new_lov_definition, new_is_required=new_is_required,
        new_placeholder=new_placeholder, new_read_only=new_read_only,
        allow_direct_dml=allow_direct_dml,
    )
    return _auto("update_item",
                 {"app_id": app_id, "page_id": page_id, "item_name": item_name,
                  "dry_run": dry_run, "allow_direct_dml": allow_direct_dml,
                  "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def update_page(
    app_id: int,
    page_id: int,
    new_name: Optional[str] = None,
    new_title: Optional[str] = None,
    new_auth_scheme: Optional[str] = None,
    new_page_mode: Optional[str] = None,
    allow_direct_dml: bool = False,
    dry_run: bool = True,
) -> dict:
    """Direct UPDATE on WWV_FLOW_STEPS (page row). Needs allow_direct_dml=True to execute."""
    started = logging_util.now_iso()
    result = _run_write(
        "update_page", tools_direct_dml.update_page, dry_run,
        app_id=app_id, page_id=page_id, new_name=new_name, new_title=new_title,
        new_auth_scheme=new_auth_scheme, new_page_mode=new_page_mode,
        allow_direct_dml=allow_direct_dml,
    )
    return _auto("update_page",
                 {"app_id": app_id, "page_id": page_id,
                  "dry_run": dry_run, "allow_direct_dml": allow_direct_dml,
                  "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def delete_region(
    app_id: int,
    page_id: int,
    region_name: str,
    allow_direct_dml: bool = False,
    dry_run: bool = True,
) -> dict:
    """Direct DELETE of a region + child items/buttons/sub-regions. Needs allow_direct_dml=True."""
    started = logging_util.now_iso()
    result = _run_write(
        "delete_region", tools_direct_dml.delete_region, dry_run,
        app_id=app_id, page_id=page_id, region_name=region_name,
        allow_direct_dml=allow_direct_dml,
    )
    return _auto("delete_region",
                 {"app_id": app_id, "page_id": page_id, "region_name": region_name,
                  "dry_run": dry_run, "allow_direct_dml": allow_direct_dml,
                  "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def delete_item(
    app_id: int,
    page_id: int,
    item_name: str,
    allow_direct_dml: bool = False,
    dry_run: bool = True,
) -> dict:
    """Direct DELETE from WWV_FLOW_STEP_ITEMS. Needs allow_direct_dml=True to execute."""
    started = logging_util.now_iso()
    result = _run_write(
        "delete_item", tools_direct_dml.delete_item, dry_run,
        app_id=app_id, page_id=page_id, item_name=item_name,
        allow_direct_dml=allow_direct_dml,
    )
    return _auto("delete_item",
                 {"app_id": app_id, "page_id": page_id, "item_name": item_name,
                  "dry_run": dry_run, "allow_direct_dml": allow_direct_dml,
                  "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def delete_button(
    app_id: int,
    page_id: int,
    button_name: str,
    allow_direct_dml: bool = False,
    dry_run: bool = True,
) -> dict:
    """Direct DELETE from WWV_FLOW_STEP_BUTTONS. Needs allow_direct_dml=True to execute."""
    started = logging_util.now_iso()
    result = _run_write(
        "delete_button", tools_direct_dml.delete_button, dry_run,
        app_id=app_id, page_id=page_id, button_name=button_name,
        allow_direct_dml=allow_direct_dml,
    )
    return _auto("delete_button",
                 {"app_id": app_id, "page_id": page_id, "button_name": button_name,
                  "dry_run": dry_run, "allow_direct_dml": allow_direct_dml,
                  "_started_at": started},
                 result)


# ─────────────────────────────────────────────────────────────────────────────
# Advanced chart tools
# ─────────────────────────────────────────────────────────────────────────────


def _chart_tool(name, fn):
    """Tiny helper to DRY up the ~identical @mcp.tool wrappers below."""
    def wrapper(**kwargs):
        dry_run = kwargs.pop("dry_run", True)
        started = logging_util.now_iso()
        result = _run_write(name, fn, dry_run, **kwargs)
        return _auto(name, {**kwargs, "dry_run": dry_run, "_started_at": started}, result)
    return wrapper


# Last verified: 2026-04-28
@mcp.tool()
def add_stacked_chart(
    page_id: int, region_name: str, sql_query: str,
    label_column: str = "LABEL", value_column: str = "VALUE",
    extra_series: Optional[list[dict]] = None, series_name: str = "",
    height: int = 380, y_axis_title: str = "", x_axis_title: str = "",
    sequence: int = 20, dry_run: bool = True,
) -> dict:
    """Stacked bar chart (base + extra_series stacked on top)."""
    return _chart_tool("add_stacked_chart", tools_charts.add_stacked_chart)(
        page_id=page_id, region_name=region_name, sql_query=sql_query,
        label_column=label_column, value_column=value_column,
        extra_series=extra_series, series_name=series_name, height=height,
        y_axis_title=y_axis_title, x_axis_title=x_axis_title,
        sequence=sequence, dry_run=dry_run,
    )


# Last verified: 2026-04-28
@mcp.tool()
def add_combo_chart(
    page_id: int, region_name: str, sql_query: str, line_series_sql: str,
    label_column: str = "LABEL", value_column: str = "VALUE",
    line_value_column: str = "VALUE", height: int = 400,
    y_axis_title: str = "", x_axis_title: str = "",
    sequence: int = 20, dry_run: bool = True,
) -> dict:
    """Combo chart: bar series (sql_query) + line series (line_series_sql)."""
    return _chart_tool("add_combo_chart", tools_charts.add_combo_chart)(
        page_id=page_id, region_name=region_name, sql_query=sql_query,
        line_series_sql=line_series_sql, label_column=label_column,
        value_column=value_column, line_value_column=line_value_column,
        height=height, y_axis_title=y_axis_title, x_axis_title=x_axis_title,
        sequence=sequence, dry_run=dry_run,
    )


# Last verified: 2026-04-28
@mcp.tool()
def add_area_chart(
    page_id: int, region_name: str, sql_query: str,
    label_column: str = "LABEL", value_column: str = "VALUE",
    series_name: str = "", height: int = 380,
    y_axis_title: str = "", x_axis_title: str = "",
    sequence: int = 20, dry_run: bool = True,
) -> dict:
    """Filled area chart."""
    return _chart_tool("add_area_chart", tools_charts.add_area_chart)(
        page_id=page_id, region_name=region_name, sql_query=sql_query,
        label_column=label_column, value_column=value_column,
        series_name=series_name, height=height,
        y_axis_title=y_axis_title, x_axis_title=x_axis_title,
        sequence=sequence, dry_run=dry_run,
    )


# Last verified: 2026-04-28
@mcp.tool()
def add_pareto_chart(
    page_id: int, region_name: str, sql_query: str,
    label_column: str = "LABEL", value_column: str = "VALUE",
    cumulative_column: str = "CUMULATIVE", height: int = 400,
    sequence: int = 20, dry_run: bool = True,
) -> dict:
    """Pareto chart: bars + cumulative % line. SQL must include cumulative_column."""
    return _chart_tool("add_pareto_chart", tools_charts.add_pareto_chart)(
        page_id=page_id, region_name=region_name, sql_query=sql_query,
        label_column=label_column, value_column=value_column,
        cumulative_column=cumulative_column, height=height,
        sequence=sequence, dry_run=dry_run,
    )


# Last verified: 2026-04-28
@mcp.tool()
def add_scatter_plot(
    page_id: int, region_name: str, sql_query: str,
    x_column: str = "X", y_column: str = "Y",
    series_name: str = "", height: int = 400,
    y_axis_title: str = "", x_axis_title: str = "",
    sequence: int = 20, dry_run: bool = True,
) -> dict:
    """Scatter plot — SQL returns X + Y columns."""
    return _chart_tool("add_scatter_plot", tools_charts.add_scatter_plot)(
        page_id=page_id, region_name=region_name, sql_query=sql_query,
        x_column=x_column, y_column=y_column, series_name=series_name,
        height=height, y_axis_title=y_axis_title, x_axis_title=x_axis_title,
        sequence=sequence, dry_run=dry_run,
    )


# Last verified: 2026-04-28
@mcp.tool()
def add_bubble_chart(
    page_id: int, region_name: str, sql_query: str,
    x_column: str = "X", y_column: str = "Y", z_column: str = "Z",
    series_name: str = "", height: int = 400, sequence: int = 20,
    dry_run: bool = True,
) -> dict:
    """Bubble chart — SQL returns X + Y + Z (size)."""
    return _chart_tool("add_bubble_chart", tools_charts.add_bubble_chart)(
        page_id=page_id, region_name=region_name, sql_query=sql_query,
        x_column=x_column, y_column=y_column, z_column=z_column,
        series_name=series_name, height=height, sequence=sequence,
        dry_run=dry_run,
    )


# Last verified: 2026-04-28
@mcp.tool()
def add_range_chart(
    page_id: int, region_name: str, sql_query: str,
    label_column: str = "LABEL", low_column: str = "LOW", high_column: str = "HIGH",
    height: int = 380, sequence: int = 20, dry_run: bool = True,
) -> dict:
    """Range bars showing min/max extents per label."""
    return _chart_tool("add_range_chart", tools_charts.add_range_chart)(
        page_id=page_id, region_name=region_name, sql_query=sql_query,
        label_column=label_column, low_column=low_column, high_column=high_column,
        height=height, sequence=sequence, dry_run=dry_run,
    )


# Last verified: 2026-04-28
@mcp.tool()
def add_animated_counter(
    page_id: int, region_name: str, sql_query: str, label: str,
    color: str = "blue", suffix: str = "", prefix: str = "",
    duration_ms: int = 1500, custom_css: str = "",
    sequence: int = 10, dry_run: bool = True,
) -> dict:
    """Single number that animates from 0 → target on page load (pure HTML+JS)."""
    return _chart_tool("add_animated_counter", tools_charts.add_animated_counter)(
        page_id=page_id, region_name=region_name, sql_query=sql_query,
        label=label, color=color, suffix=suffix, prefix=prefix,
        duration_ms=duration_ms, custom_css=custom_css,
        sequence=sequence, dry_run=dry_run,
    )


# Last verified: 2026-04-28
@mcp.tool()
def add_gradient_donut(
    page_id: int, region_name: str, sql_query: str,
    label_column: str = "LABEL", value_column: str = "VALUE",
    height: int = 320, sequence: int = 20, dry_run: bool = True,
) -> dict:
    """Donut chart (JET native)."""
    return _chart_tool("add_gradient_donut", tools_charts.add_gradient_donut)(
        page_id=page_id, region_name=region_name, sql_query=sql_query,
        label_column=label_column, value_column=value_column,
        height=height, sequence=sequence, dry_run=dry_run,
    )


# Last verified: 2026-04-28
@mcp.tool()
def add_mini_charts_row(
    page_id: int, region_name: str, charts: list[dict],
    columns: int = 3, sequence: int = 10, dry_run: bool = True,
) -> dict:
    """Row of small JET charts (each defined by a dict in ``charts``)."""
    return _chart_tool("add_mini_charts_row", tools_charts.add_mini_charts_row)(
        page_id=page_id, region_name=region_name, charts=charts,
        columns=columns, sequence=sequence, dry_run=dry_run,
    )


# ─────────────────────────────────────────────────────────────────────────────
# Setup / diagnostics tools
# ─────────────────────────────────────────────────────────────────────────────


# Last verified: 2026-04-28
@mcp.tool()
def check_requirements() -> dict:
    """Verify Python packages, env vars, wallet files, and DB/APEX access."""
    started = logging_util.now_iso()
    result = tools_setup.check_requirements()
    return _auto("check_requirements", {"_started_at": started}, result)


# Last verified: 2026-04-28
@mcp.tool()
def check_permissions() -> dict:
    """Return a permission matrix for APEX views, packages, and internal tables."""
    started = logging_util.now_iso()
    result = tools_setup.check_permissions()
    return _auto("check_permissions", {"_started_at": started}, result)


# Last verified: 2026-04-28
@mcp.tool()
def fix_permissions(dry_run: bool = True) -> dict:
    """GRANT SELECT/UPDATE/DELETE on the 3 WWV_FLOW_* editing tables. Usually needs ADMIN/SYS."""
    started = logging_util.now_iso()
    result = _run_write("fix_permissions", tools_setup.fix_permissions, dry_run)
    return _auto("fix_permissions",
                 {"dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def refresh_templates() -> dict:
    """Re-discover APEX UT42 template IDs from the connected workspace."""
    started = logging_util.now_iso()
    result = tools_setup.refresh_templates()
    return _auto("refresh_templates", {"_started_at": started}, result)


# Last verified: 2026-04-28
@mcp.tool()
def create_user(
    username: str,
    password: str,
    email: str = "",
    first_name: str = "",
    last_name: str = "",
    workspace_id: Optional[int] = None,
    dry_run: bool = True,
) -> dict:
    """Create an APEX workspace user (APEX Accounts auth)."""
    started = logging_util.now_iso()
    result = _run_write(
        "create_user", tools_setup.create_user, dry_run,
        username=username, password=password, email=email,
        first_name=first_name, last_name=last_name, workspace_id=workspace_id,
    )
    return _auto("create_user",
                 {"username": username, "email": email,
                  "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def bulk_add_items(
    page_id: int,
    region_name: str,
    items: list[dict],
    start_sequence: int = 10,
    dry_run: bool = True,
) -> dict:
    """Add many form items to a region in one call. Each dict: name, label?, type?, required?, lov?, default?, placeholder?, colspan?."""
    started = logging_util.now_iso()
    result = _run_write(
        "bulk_add_items", tools_advanced2.bulk_add_items, dry_run,
        page_id=page_id, region_name=region_name, items=items,
        start_sequence=start_sequence,
    )
    return _auto("bulk_add_items",
                 {"page_id": page_id, "region_name": region_name,
                  "item_count": len(items),
                  "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def generate_from_schema(
    tables: list[str],
    start_page_id: int = 10,
    include_dashboard: bool = True,
    nav_icon_map: Optional[dict[str, str]] = None,
    dry_run: bool = True,
) -> dict:
    """Build a full app from a list of tables: dashboard + CRUD per table + nav menu."""
    started = logging_util.now_iso()
    result = _run_write(
        "generate_from_schema", tools_generators.generate_from_schema, dry_run,
        tables=tables, start_page_id=start_page_id,
        include_dashboard=include_dashboard, nav_icon_map=nav_icon_map,
    )
    return _auto("generate_from_schema",
                 {"tables": tables, "start_page_id": start_page_id,
                  "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def generate_docs(application_id: int, output_path: str = "") -> dict:
    """Generate a markdown doc for an APEX app (pages, auth schemes, LOVs).

    Read-only. If output_path is given, writes the file and returns a 1000-char
    preview; otherwise returns just the preview.
    """
    started = logging_util.now_iso()
    result = tools_generators.generate_docs(
        application_id=application_id, output_path=output_path,
    )
    return _auto("generate_docs",
                 {"application_id": application_id, "output_path": output_path,
                  "_started_at": started},
                 result)


# ─────────────────────────────────────────────────────────────────────────────
# Previously-deferred generators + composites (now ported)
# ─────────────────────────────────────────────────────────────────────────────


# Last verified: 2026-04-28
@mcp.tool()
def generate_wizard(
    start_page_id: int,
    steps: list[dict],
    wizard_title: str = "Wizard",
    auth_scheme: str = "",
    finish_redirect_page: Optional[int] = None,
    dry_run: bool = True,
) -> dict:
    """Generate a 2-6 step wizard. steps: [{title, items: [{name, label, type, required?, lov?}]}]."""
    started = logging_util.now_iso()
    result = _run_write(
        "generate_wizard", tools_generators.generate_wizard, dry_run,
        start_page_id=start_page_id, steps=steps, wizard_title=wizard_title,
        auth_scheme=auth_scheme, finish_redirect_page=finish_redirect_page,
    )
    return _auto("generate_wizard",
                 {"start_page_id": start_page_id, "steps_count": len(steps),
                  "wizard_title": wizard_title,
                  "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def generate_modal_form(
    page_id: int,
    region_name: str,
    table_name: str,
    pk_item_name: str,
    title: str = "",
    sequence: int = 10,
    auth_scheme: str = "",
    dry_run: bool = True,
) -> dict:
    """Inline modal dialog container + hidden PK item + save process. Open via apex.region(id).show()."""
    started = logging_util.now_iso()
    result = _run_write(
        "generate_modal_form", tools_generators.generate_modal_form, dry_run,
        page_id=page_id, region_name=region_name, table_name=table_name,
        pk_item_name=pk_item_name, title=title, sequence=sequence, auth_scheme=auth_scheme,
    )
    return _auto("generate_modal_form",
                 {"page_id": page_id, "region_name": region_name, "table_name": table_name,
                  "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def generate_rest_endpoints(
    table_name: str,
    base_path: Optional[str] = None,
    require_auth: bool = True,
    pk_column: Optional[str] = None,
    schema: Optional[str] = None,
    dry_run: bool = True,
) -> dict:
    """Create ORDS REST module for a table (5 CRUD handlers: GET list/POST, GET :id/PUT/DELETE)."""
    started = logging_util.now_iso()
    result = _run_write(
        "generate_rest_endpoints", tools_generators.generate_rest_endpoints, dry_run,
        table_name=table_name, base_path=base_path, require_auth=require_auth,
        pk_column=pk_column, schema=schema,
    )
    return _auto("generate_rest_endpoints",
                 {"table_name": table_name, "base_path": base_path,
                  "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def add_master_detail(
    page_id: int,
    master_region_name: str,
    master_sql: str,
    detail_region_name: str,
    detail_sql: str,
    link_column: str,
    page_item_name: str,
    sequence: int = 10,
    dry_run: bool = True,
) -> dict:
    """Master IR + detail IR on one page; click master row → set hidden item → refresh detail."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_master_detail", tools_advanced.add_master_detail, dry_run,
        page_id=page_id, master_region_name=master_region_name, master_sql=master_sql,
        detail_region_name=detail_region_name, detail_sql=detail_sql,
        link_column=link_column, page_item_name=page_item_name, sequence=sequence,
    )
    return _auto("add_master_detail",
                 {"page_id": page_id, "master_region_name": master_region_name,
                  "detail_region_name": detail_region_name,
                  "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def add_faceted_search(
    page_id: int,
    region_name: str,
    sql_query: str,
    facets: list[dict],
    sequence: int = 10,
    dry_run: bool = True,
) -> dict:
    """Sidebar filter items + IR. facets: [{column, label, lov?}]. sql_query must use :P{page_id}_{COLUMN} binds."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_faceted_search", tools_advanced.add_faceted_search, dry_run,
        page_id=page_id, region_name=region_name, sql_query=sql_query,
        facets=facets, sequence=sequence,
    )
    return _auto("add_faceted_search",
                 {"page_id": page_id, "region_name": region_name,
                  "facet_count": len(facets),
                  "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def add_chart_drilldown(
    page_id: int,
    chart_region_name: str,
    target_item_name: str,
    filter_column: str,
    target_region_name: str,
    sequence: int = 10,
    dry_run: bool = True,
) -> dict:
    """DA: chart click label → set hidden item → refresh target IR. Detail IR binds to :P{page_id}_{target_item_name}."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_chart_drilldown", tools_advanced.add_chart_drilldown, dry_run,
        page_id=page_id, chart_region_name=chart_region_name,
        target_item_name=target_item_name, filter_column=filter_column,
        target_region_name=target_region_name, sequence=sequence,
    )
    return _auto("add_chart_drilldown",
                 {"page_id": page_id, "chart_region_name": chart_region_name,
                  "target_region_name": target_region_name,
                  "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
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
    dry_run: bool = True,
) -> dict:
    """FILE_BROWSE item + after-submit process that MERGEs uploaded BLOB into table_name (PK = 'ID')."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_file_upload", tools_advanced.add_file_upload, dry_run,
        page_id=page_id, region_name=region_name, item_name=item_name, label=label,
        table_name=table_name, pk_item=pk_item, blob_col=blob_col,
        filename_col=filename_col, mimetype_col=mimetype_col, sequence=sequence,
    )
    return _auto("add_file_upload",
                 {"page_id": page_id, "region_name": region_name, "item_name": item_name,
                  "table_name": table_name,
                  "dry_run": dry_run, "_started_at": started},
                 result)


# Last verified: 2026-04-28
@mcp.tool()
def add_heatmap_grid(
    page_id: int,
    region_name: str,
    sql_query: str,
    row_column: str = "ROW_LABEL",
    col_column: str = "COL_LABEL",
    value_column: str = "VALUE",
    color: str = "blue",
    custom_css: str = "",
    sequence: int = 10,
    dry_run: bool = True,
) -> dict:
    """Cross-tab heatmap matrix. SQL returns row/col/value. Cell opacity scales with value/max."""
    started = logging_util.now_iso()
    result = _run_write(
        "add_heatmap_grid", tools_ui.add_heatmap_grid, dry_run,
        page_id=page_id, region_name=region_name, sql_query=sql_query,
        row_column=row_column, col_column=col_column, value_column=value_column,
        color=color, custom_css=custom_css, sequence=sequence,
    )
    return _auto("add_heatmap_grid",
                 {"page_id": page_id, "region_name": region_name,
                  "dry_run": dry_run, "_started_at": started},
                 result)


def main():
    import os
    transport = os.getenv("APEX_MCP_TRANSPORT", "stdio").lower()
    if transport in ("sse", "streamable-http"):
        mcp.settings.host = os.getenv("APEX_MCP_HOST", "127.0.0.1")
        mcp.settings.port = int(os.getenv("APEX_MCP_PORT", "8765"))
        mcp.run(transport=transport)
    else:
        mcp.run()


if __name__ == "__main__":
    main()
