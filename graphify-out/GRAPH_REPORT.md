# Graph Report - .  (2026-07-17)

## Corpus Check
- 62 files · ~80,831 words
- Verdict: corpus is large enough that graph structure adds value.

## Summary
- 980 nodes · 1897 edges · 106 communities (34 shown, 72 thin omitted)
- Extraction: 98% EXTRACTED · 2% INFERRED · 0% AMBIGUOUS · INFERRED: 37 edges (avg confidence: 0.8)
- Token cost: 0 input · 0 output

## Community Hubs (Navigation)
- Database Layer
- Session & Template Hub
- UI Component Tools
- Chart & ID Tools
- MCP Server Endpoints
- Architecture & API Gateway Docs
- Embedding & RAG
- Session State Management
- MCP Server Initialization
- Server Output & Logging
- Advanced Server Components
- Error Handling
- Session Compaction
- Page Generation & LOV
- Core APEX Tools
- Background Worker
- Logging Utilities
- Server Chart Components
- Input Validation
- Execution Guards
- Direct DML Tools
- Agent & Claude Client
- ID Generation
- HTTP Server
- Session Import
- Schema Inspection
- Queue & CLI Scripts
- Self-Learning
- Templates & Batch Tools
- App Resolution
- Configuration
- JSON Utilities
- App Item Component
- Auth Scheme Component
- Breadcrumb Component
- Button Component
- Dynamic Action Component
- Faceted Search Component
- File Upload Component
- Gauge Component
- Heatmap Grid Component
- Hero Banner Component
- Icon List Component
- Interactive Grid Component
- Item Component
- Item Computation Component
- Item Validation Component
- LOV Component
- Master Detail Component
- Metric Cards Component
- Page CSS Component
- Percent Bars Component
- Process Component
- Quick Links Component
- Search Bar Component
- Spotlight Metric Component
- Timeline Component
- Traffic Light Component
- Attach App Component
- Bulk Add Items Component
- Create App Component
- Delete Page Component
- Delete Region Component
- Finalize App Component
- Fix Permissions Component
- Generate From Schema Component
- Generate Report Page Component
- Generate REST Endpoints Component
- Update Item Component
- Undo Last Component
- Template Discovery
- Describe Page Inspection
- Describe Table Inspection
- Detect Relationships Inspection
- Diff App Inspection
- Export App Inspection
- Get App Details Inspection
- Get Page Details Inspection
- Health Check Inspection
- List Auth Schemes Inspection
- List Dynamic Actions Inspection
- List Items Inspection
- List LOVs Inspection
- List Pages Inspection
- List Processes Inspection
- List Regions Inspection
- List Users Inspection
- Preview Page Inspection
- Query SQL Inspection
- Validate App Inspection
- Check Permissions Setup
- Fix Permissions Setup
- Refresh Templates Setup
- Global CSS Tool
- Global JS Tool
- Commit Batch Tool
- Finalize App Tool
- Undo Last Tool
- Apex Agent Docs
- Watch Worker Script
- Startup Script
- Graphify Config
- Session State Docs
- APAG Reservations Table

## God Nodes (most connected - your core abstractions)
1. `_auto()` - 118 edges
2. `now_iso()` - 116 edges
3. `_esc()` - 79 edges
4. `_run_write()` - 78 edges
5. `_blk()` - 64 edges
6. `RegionInfo` - 52 edges
7. `Database` - 26 edges
8. `_plsql_region()` - 24 edges
9. `_precheck()` - 21 edges
10. `ItemInfo` - 18 edges

## Surprising Connections (you probably didn't know these)
- `Apex Agent Technical Documentation (converted from docx)` --semantically_similar_to--> `Apex Agent System`  [INFERRED] [semantically similar]
  graphify-out/converted/Apex_Agent_Technical_Documentation_62798a5f.md → docs/ARCHITECTURE_GUIDE.md
- `Apex Agent User Guide (converted from docx)` --semantically_similar_to--> `Working Copy Mutation Workflow (User-Facing)`  [INFERRED] [semantically similar]
  graphify-out/converted/Apex_Agent_User_Guide_1ef5ef2c.md → docs/USER_GUIDE.md
- `_to_bytes()` --indirect_call--> `read()`  [INFERRED]
  src/worker.py → apex_mcp/logging_util.py
- `mcp — Model Context Protocol library (>=1.2.0)` --references--> `MCP Server (apex-mcp SSE daemon, port 8765)`  [INFERRED]
  requirements.txt → docs/ARCHITECTURE_GUIDE.md
- `oracledb — python-oracledb Oracle driver (>=2.4.0)` --references--> `Oracle Autonomous Database (CC_CONVERSION schema)`  [INFERRED]
  requirements.txt → docs/ARCHITECTURE_GUIDE.md

## Import Cycles
- None detected.

## Hyperedges (group relationships)
- **Apex Agent Four Primary Components** — docs_architecture_guide_apex_chat_ui, docs_architecture_guide_python_worker, docs_architecture_guide_mcp_server, docs_architecture_guide_oracle_adb, docs_architecture_guide_azure_ai_foundry [EXTRACTED 1.00]
- **Standard Chat Turn Flow — All Participants** — docs_end_to_end_flow_send_function, docs_end_to_end_flow_apex_chat_submit, docs_technical_documentation_apag_chat_queue, docs_architecture_guide_python_worker, docs_end_to_end_flow_streampoll_function, docs_end_to_end_flow_apex_chat_stream, docs_end_to_end_flow_finalizestream_function [EXTRACTED 1.00]
- **Oracle ADB Data Model — APAG_* Tables** — docs_technical_documentation_apag_sessions, docs_technical_documentation_apag_turns, docs_technical_documentation_apag_chat_queue, docs_technical_documentation_apag_user_limits, docs_technical_documentation_apag_reservations [EXTRACTED 1.00]

## Communities (106 total, 72 thin omitted)

### Community 0 - "Database Layer"
Cohesion: 0.05
Nodes (32): Database, _is_transient(), _normalize_row(), Exception, Acquire a pooled connection, reinitialising the pool on transient failure., Release the current connection back to the pool., Return True iff we currently hold a live pooled connection., Execute a SELECT, returning list[dict] with lowercase keys and CLOBs read. (+24 more)

### Community 1 - "Session & Template Hub"
Cohesion: 0.07
Nodes (47): Oracle APEX database wrapper — pool-backed with transient-error retry + batch mo, ItemInfo, Universal Theme 42 template IDs for Oracle APEX 24.2.  The hardcoded IDs below a, bulk_add_items(), Any, Phase 4 advanced batch 2: bulk_add_items + extra composite regions.  Contains th, Add multiple form items to a region in one call.      Each dict in ``items`` sup, add_breadcrumb() (+39 more)

### Community 2 - "UI Component Tools"
Cohesion: 0.12
Nodes (48): RegionInfo, add_activity_stream(), add_alert_box(), add_collapsible_region(), add_comparison_panel(), add_data_card_grid(), add_heatmap_grid(), add_hero_banner() (+40 more)

### Community 3 - "Chart & ID Tools"
Cohesion: 0.07
Nodes (43): Unique ID generator for APEX import operations.  APEX component IDs must be larg, ChartInfo, add_animated_counter(), add_area_chart(), add_bubble_chart(), add_combo_chart(), add_gradient_donut(), add_mini_charts_row() (+35 more)

### Community 4 - "MCP Server Endpoints"
Cohesion: 0.04
Nodes (47): protocol_write(), Decorator: wrap a write-path function with dry-run + uniform-shape handling., add_activity_stream(), add_alert_box(), add_app_process(), add_calendar(), add_chart_drilldown(), add_comparison_panel() (+39 more)

### Community 5 - "Architecture & API Gateway Docs"
Cohesion: 0.06
Nodes (47): ADB Outbound HTTPS Constraint (ORA-20987 / ORA-29273), OCI API Gateway Design (Target Architecture), DB-Queue Polling Design (Current/Active Architecture), OCI API Gateway (DigiCert TLS, ADB-trusted), APAG_CHAT_QUEUE (Oracle DB Message Bus), APEX Chat UI (App 500, Page 1), Azure AI Foundry — Claude Opus 4.7, MCP Server (apex-mcp SSE daemon, port 8765) (+39 more)

### Community 6 - "Embedding & RAG"
Cohesion: 0.07
Nodes (41): Path, embed(), embed_batch(), _model(), Embedding model singleton — sentence-transformers all-MiniLM-L6-v2.  384-dimensi, Return 384-dim normalized embedding as a list of floats., Batch embed for efficiency during ingestion., Serialize a float list to Oracle TO_VECTOR() compatible JSON string. (+33 more)

### Community 7 - "Session State Management"
Cohesion: 0.07
Nodes (40): AuthSchemeInfo, BranchInfo, DynamicActionInfo, ProcessInfo, Import-session state tracking for multi-step APEX builds.  The :class:`ImportSes, add_auth_scheme(), add_button(), add_dynamic_action() (+32 more)

### Community 8 - "MCP Server Initialization"
Cohesion: 0.05
Nodes (37): add_collapsible_region(), add_global_js(), add_progress_tracker(), clone_application(), diff_app(), generate_ajax_handler(), generate_analytics_page(), generate_dashboard() (+29 more)

### Community 9 - "Server Output & Logging"
Cohesion: 0.05
Nodes (39): now_iso(), add_data_card_grid(), add_global_css(), add_region(), add_ribbon_stats(), check_permissions(), copy_page(), create_working_copy() (+31 more)

### Community 10 - "Advanced Server Components"
Cohesion: 0.05
Nodes (38): add_leaderboard(), add_status_matrix(), add_tabs_container(), _auto(), begin_batch(), check_requirements(), commit_batch(), delete_item() (+30 more)

### Community 11 - "Error Handling"
Cohesion: 0.11
Nodes (27): ApexMCPError, DryRunRequired, NoSessionError, NotConnectedError, PageNotFoundError, ProtocolViolation, Exception, Domain-specific exceptions for apex-mcp.  Using typed exceptions instead of bare (+19 more)

### Community 12 - "Session Compaction"
Cohesion: 0.09
Nodes (29): _build_client(), compact_session(), _get_client(), _last_tokens_in(), needs_compact(), Anthropic, Session compaction — summarise a long conversation to free context-window space., Return the tokens_in of the most recent assistant turn, or 0 if none. (+21 more)

### Community 13 - "Page Generation & LOV"
Cohesion: 0.11
Nodes (30): LovInfo, PageInfo, _col_to_item_type(), generate_analytics_page(), generate_crud(), generate_dashboard(), generate_from_schema(), generate_login() (+22 more)

### Community 14 - "Core APEX Tools"
Cohesion: 0.09
Nodes (27): _classify_sql(), clone_application(), create_working_copy(), execute_sql(), export_page(), get_page(), install_page(), list_applications() (+19 more)

### Community 15 - "Background Worker"
Cohesion: 0.13
Nodes (22): _build_attachment_blocks(), _check_cancel_db(), _claim_next(), _ctx_update(), _fail(), _finish(), _focus_hint(), main() (+14 more)

### Community 16 - "Logging Utilities"
Cohesion: 0.12
Nodes (20): append(), auto_log_call(), _current_schema(), _ensure_dir(), JSONL-backed action log for every MCP tool call and every narrative entry Claude, Log a tool call with extracted app_id/page_id and a one-line result summary., Best-effort lookup of the current DB session user. Cached after first call., Shrink giant CLOBs in args so the log stays small and greppable. (+12 more)

### Community 17 - "Server Chart Components"
Cohesion: 0.10
Nodes (21): add_animated_counter(), add_area_chart(), add_bubble_chart(), add_combo_chart(), add_gradient_donut(), add_mini_charts_row(), add_pareto_chart(), add_range_chart() (+13 more)

### Community 18 - "Input Validation"
Cohesion: 0.10
Nodes (13): Any, Input validation helpers for apex-mcp tools.  Each validator raises :class:`Valu, Accepts ``#RGB`` or ``#RRGGBB`` (case-insensitive); returns uppercased., APEX item name pattern: ``P{page_id}_{COLUMN_NAME}`` (e.g. P10_STATUS)., Minimal LOV-query check: must be a SELECT. (Column shape is checked at runtime.), Run a validator, returning ``default`` instead of raising on :class:`ValueError`, Basic sanity check: SQL must start with SELECT or WITH., safe_validate() (+5 more)

### Community 19 - "Execution Guards"
Cohesion: 0.17
Nodes (15): Reusable pre-condition checks for MCP tool implementations.  Each function retur, Return an error dict if the APEX DB is not reachable, else ``None``., Guard for mutating tools: require an explicit ``dry_run`` argument.      We do n, Return an error dict if the workspace env vars are missing., require_connection(), require_dry_run_first(), require_workspace_env(), Tests for apex_mcp.guards — mock-based, no live DB. (+7 more)

### Community 20 - "Direct DML Tools"
Cohesion: 0.19
Nodes (14): delete_button(), delete_item(), delete_region(), Direct-DML tools ported from external apex-mcp (MIT) with a mandatory 2-factor a, Direct UPDATE on WWV_FLOW_STEP_ITEMS. Requires allow_direct_dml=True., Direct UPDATE on WWV_FLOW_STEPS (page row). Requires allow_direct_dml=True., Direct DELETE of a region + its child items/buttons/sub-regions. Requires allow_, Direct DELETE from WWV_FLOW_STEP_ITEMS. Requires allow_direct_dml=True. (+6 more)

### Community 21 - "Agent & Claude Client"
Cohesion: 0.21
Nodes (13): _build_client(), _build_system(), _get_client(), Anthropic, Apex Agent — agentic Claude loop with streaming and tool dispatch.  Runs the sta, Yield SSE strings for the full agentic response to user_message.      history: l, Build an Anthropic client pointed at the Azure Foundry endpoint., Recursively convert non-JSON-serializable values before any json.dumps call. (+5 more)

### Community 22 - "ID Generation"
Cohesion: 0.15
Nodes (6): IdGenerator, Session-scoped unique ID generator with a named registry.      Thread-safe: all, Reset counter + registry + salt — call at the start of a new app session., Generate (and optionally register) a new unique ID., Return a previously-registered ID; raise ``KeyError`` if unknown., Manually register a fixed ID (e.g. ``AUTH = 1000``).

### Community 23 - "HTTP Server"
Cohesion: 0.18
Nodes (4): pop_last_run(), chat_sync(), Apex Agent — Quart web server.  Routes:   GET  /api/health                  — li, Non-streaming chat endpoint. Returns full response as JSON.     Useful for APEX

### Community 24 - "Session Import"
Cohesion: 0.22
Nodes (5): ImportSession, Any, Remember a created (component_type, component_id) for possible rollback., Return and clear the rollback log., Tracks state of the current APEX app build session.

### Community 25 - "Schema Inspection"
Cohesion: 0.25
Nodes (7): clear_schema_cache(), generate_component_map(), list_tables(), Read-only inspection tools ported from the external apex-mcp repo (MIT).  All to, Generate a Markdown component map for an APEX application.      Inventories page, Drop the describe_table cache. Call after DDL changes., List tables/views in the current schema with optional column detail.

### Community 26 - "Queue & CLI Scripts"
Cohesion: 0.43
Nodes (7): Queue, main(), open_sse_session(), post_rpc(), Call an MCP tool on the local apex_mcp daemon via SSE+JSON-RPC.  Goes through th, wait_response(), Thread

### Community 27 - "Self-Learning"
Cohesion: 0.38
Nodes (6): capture(), maybe_capture(), Self-learning module — agent captures lessons and strategies in real time.  Two, Store + embed a lesson or strategy immediately.      category: 'lesson' | 'strat, Heuristically decide if an exchange is worth preserving.      Looks for error-an, _ts()

### Community 28 - "Templates & Batch Tools"
Cohesion: 0.20
Nodes (6): generate_docs(), Generate markdown documentation for an APEX app.      Walks the app's pages, reg, check_requirements(), Verify Python packages, env vars, wallet files, and DB/APEX access., begin_batch(), Enter batch mode — subsequent plsql calls queue instead of executing.

### Community 29 - "App Resolution"
Cohesion: 0.50
Nodes (4): list_reserved_ids(), Given any app id (main or WC), return the main app row.      Returns None if app, List page IDs and component identifiers reserved across the main app + ALL its w, _resolve_main_app()

### Community 30 - "Configuration"
Cohesion: 0.67
Nodes (3): load(), Apex Agent — environment-driven settings.  Loads from .env in this project root., Settings

### Community 31 - "JSON Utilities"
Cohesion: 0.67
Nodes (3): _json_dict_result(), Any, Shape a consistent result dict. ``ok`` controls the success flag.

## Knowledge Gaps
- **21 isolated node(s):** `BranchInfo`, `watch-worker.sh script`, `start.sh script`, `Graphify Knowledge Graph Tool`, `OCI API Gateway (DigiCert TLS, ADB-trusted)` (+16 more)
  These have ≤1 connection - possible missing edges or undocumented components.
- **72 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `Database` connect `Database Layer` to `Session & Template Hub`?**
  _High betweenness centrality (0.084) - this node is a cross-community bridge._
- **Why does `_esc()` connect `Session & Template Hub` to `UI Component Tools`, `Chart & ID Tools`, `Session State Management`, `Page Generation & LOV`, `Direct DML Tools`?**
  _High betweenness centrality (0.027) - this node is a cross-community bridge._
- **What connects `BranchInfo`, `watch-worker.sh script`, `start.sh script` to the rest of the system?**
  _21 weakly-connected nodes found - possible documentation gaps or missing edges._
- **Should `Database Layer` be split into smaller, more focused modules?**
  _Cohesion score 0.05 - nodes in this community are weakly interconnected._
- **Should `Session & Template Hub` be split into smaller, more focused modules?**
  _Cohesion score 0.07164404223227752 - nodes in this community are weakly interconnected._
- **Should `UI Component Tools` be split into smaller, more focused modules?**
  _Cohesion score 0.11564625850340136 - nodes in this community are weakly interconnected._
- **Should `Chart & ID Tools` be split into smaller, more focused modules?**
  _Cohesion score 0.0730804810360777 - nodes in this community are weakly interconnected._