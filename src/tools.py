"""Read-only tool schemas (Anthropic format) + dispatch for Apex Agent.

All implementations delegate to apex_mcp — the bundled MCP library under apex_mcp/.
query_sql enforces SELECT-only; all other write surfaces are excluded.
"""
from __future__ import annotations

from typing import Any

from apex_mcp import tools as _t
from apex_mcp import tools_inspect as _ti
from apex_mcp import tools_generators as _tg
from apex_mcp import tools_setup as _ts
from apex_mcp import logging_util as _log

# ── Anthropic tool schemas ───────────────────────────────────────────────────

TOOL_SCHEMAS: list[dict] = [
    # ── Connection / health ──────────────────────────────────────────────────
    {
        "name": "health_check",
        "description": "Full health snapshot: DB connectivity, latency ms, workspace access, pool metrics.",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "test_connection",
        "description": "Quick DB ping — returns Oracle version, connected user, and server timestamp.",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "check_requirements",
        "description": (
            "Verify that all required packages, environment variables, wallet files, "
            "and database/APEX access are correctly configured. Use this for setup diagnostics."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "check_permissions",
        "description": (
            "Return a full permission matrix: which APEX dictionary views, internal tables, "
            "and packages the connected user can SELECT/EXECUTE. Use when tools fail with "
            "ORA-00942 or privilege errors."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },

    # ── Application discovery ─────────────────────────────────────────────────
    {
        "name": "list_applications",
        "description": "List all APEX applications visible in the workspace.",
        "input_schema": {
            "type": "object",
            "properties": {
                "workspace": {
                    "type": "string",
                    "description": "Workspace name filter. Omit to use the configured default (CC_CONVERSION).",
                }
            },
            "required": [],
        },
    },
    {
        "name": "get_app_details",
        "description": "Return application metadata: name, alias, auth scheme, theme, compatibility, build status.",
        "input_schema": {
            "type": "object",
            "properties": {
                "application_id": {"type": "integer", "description": "APEX application ID."}
            },
            "required": ["application_id"],
        },
    },
    {
        "name": "list_pages",
        "description": "List all pages in an APEX application with their titles and page types.",
        "input_schema": {
            "type": "object",
            "properties": {
                "application_id": {"type": "integer", "description": "APEX application ID."}
            },
            "required": ["application_id"],
        },
    },
    {
        "name": "diff_app",
        "description": (
            "Compare two APEX applications side-by-side: pages only in each, pages in both, "
            "region differences, and normalised item-name differences. Ideal for comparing "
            "a main app against a working copy."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "app_id_1": {"type": "integer", "description": "First application ID."},
                "app_id_2": {"type": "integer", "description": "Second application ID."},
            },
            "required": ["app_id_1", "app_id_2"],
        },
    },
    {
        "name": "generate_docs",
        "description": (
            "Generate a structured Markdown document for an APEX application: "
            "pages table, authorization schemes, and shared LOVs. Returns inline "
            "preview; pass output_path to save the full file to disk."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "application_id": {"type": "integer", "description": "APEX application ID."},
                "output_path": {
                    "type": "string",
                    "description": "Optional file path to save the full Markdown doc.",
                },
            },
            "required": ["application_id"],
        },
    },
    {
        "name": "generate_component_map",
        "description": (
            "Generate a Markdown component map of an entire APEX application: "
            "every page with its regions, items, buttons, and processes. "
            "Returns a preview; pass output_path to save to disk."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "application_id": {"type": "integer", "description": "APEX application ID."},
                "output_path": {
                    "type": "string",
                    "description": "Optional file path to save the full map.",
                },
            },
            "required": ["application_id"],
        },
    },
    {
        "name": "export_app",
        "description": (
            "Export an entire APEX application as a SQL install script via apex_export. "
            "Returns a 500-char preview and size. Pass output_path to save the full file."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "application_id": {"type": "integer", "description": "APEX application ID."},
                "output_path": {
                    "type": "string",
                    "description": "Optional path to write the full SQL export.",
                },
            },
            "required": ["application_id"],
        },
    },
    {
        "name": "list_reserved_ids",
        "description": (
            "List all page IDs and component identifiers reserved across the main app AND "
            "all its working copies. Use before assigning new IDs to avoid merge conflicts. "
            "Also returns the next safe page_id >= 100."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "application_id": {
                    "type": "integer",
                    "description": "Any app in the family (main or working copy).",
                },
                "component_types": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": (
                        "Optional filter. Subset of: pages, regions, items, buttons, "
                        "processes, computations, validations, branches, dynamic_actions, "
                        "app_items, app_processes, lovs, auth_schemes. Defaults to all."
                    ),
                },
            },
            "required": ["application_id"],
        },
    },

    # ── Page inspection ───────────────────────────────────────────────────────
    {
        "name": "get_page",
        "description": (
            "Return a rich structured snapshot of a page: regions, items, buttons, "
            "dynamic actions, processes, validations, and branches — all in one call. "
            "More structured than describe_page; use when you need all components together."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "application_id": {"type": "integer", "description": "APEX application ID."},
                "page_id": {"type": "integer", "description": "Page number."},
            },
            "required": ["application_id", "page_id"],
        },
    },
    {
        "name": "describe_page",
        "description": (
            "Full page snapshot: regions, items, buttons, processes, dynamic actions, "
            "validations, and branches. Use this first when exploring a page."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "application_id": {"type": "integer", "description": "APEX application ID."},
                "page_id": {"type": "integer", "description": "Page number."},
            },
            "required": ["application_id", "page_id"],
        },
    },
    {
        "name": "get_page_details",
        "description": "Deep structural dump of a page — more detail than describe_page. Use when you need exact component IDs, conditions, or source SQL.",
        "input_schema": {
            "type": "object",
            "properties": {
                "application_id": {"type": "integer", "description": "APEX application ID."},
                "page_id": {"type": "integer", "description": "Page number."},
            },
            "required": ["application_id", "page_id"],
        },
    },
    {
        "name": "preview_page",
        "description": (
            "Build the relative APEX f?p=APP:PAGE URL for a page. "
            "Returns the URL fragment and a hint showing how to prepend your APEX base URL "
            "to open it in a browser."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "application_id": {"type": "integer", "description": "APEX application ID."},
                "page_id": {"type": "integer", "description": "Page number."},
            },
            "required": ["application_id", "page_id"],
        },
    },
    {
        "name": "list_regions",
        "description": "List all regions on a page with their types, sources, and positions.",
        "input_schema": {
            "type": "object",
            "properties": {
                "application_id": {"type": "integer"},
                "page_id": {"type": "integer"},
            },
            "required": ["application_id", "page_id"],
        },
    },
    {
        "name": "list_items",
        "description": "List all page items (fields, selects, hidden items) on a page.",
        "input_schema": {
            "type": "object",
            "properties": {
                "application_id": {"type": "integer"},
                "page_id": {"type": "integer"},
                "region_name": {
                    "type": "string",
                    "description": "Filter to a specific region. Omit for all items.",
                },
            },
            "required": ["application_id", "page_id"],
        },
    },
    {
        "name": "list_processes",
        "description": "List all page processes (PL/SQL, DML, web service calls) on a page.",
        "input_schema": {
            "type": "object",
            "properties": {
                "application_id": {"type": "integer"},
                "page_id": {"type": "integer"},
            },
            "required": ["application_id", "page_id"],
        },
    },
    {
        "name": "list_dynamic_actions",
        "description": "List all dynamic actions on a page with their events, conditions, and true/false actions.",
        "input_schema": {
            "type": "object",
            "properties": {
                "application_id": {"type": "integer"},
                "page_id": {"type": "integer"},
            },
            "required": ["application_id", "page_id"],
        },
    },

    # ── App-level components ──────────────────────────────────────────────────
    {
        "name": "list_lovs",
        "description": "List all named LOVs (List of Values) defined at the application level.",
        "input_schema": {
            "type": "object",
            "properties": {
                "application_id": {"type": "integer"}
            },
            "required": ["application_id"],
        },
    },
    {
        "name": "list_auth_schemes",
        "description": "List authentication schemes defined for an application.",
        "input_schema": {
            "type": "object",
            "properties": {
                "application_id": {"type": "integer"}
            },
            "required": ["application_id"],
        },
    },
    {
        "name": "trace_lov",
        "description": "Resolve a named LOV to its source SQL query or static values.",
        "input_schema": {
            "type": "object",
            "properties": {
                "application_id": {"type": "integer"},
                "lov_name": {"type": "string", "description": "Exact LOV name as shown in APEX Builder."},
            },
            "required": ["application_id", "lov_name"],
        },
    },
    {
        "name": "export_page",
        "description": "Export the full APEX source for a single page as a SQL install script.",
        "input_schema": {
            "type": "object",
            "properties": {
                "application_id": {"type": "integer"},
                "page_id": {"type": "integer"},
            },
            "required": ["application_id", "page_id"],
        },
    },
    {
        "name": "validate_app",
        "description": "Run APEX validation checks on an application and return any errors or warnings.",
        "input_schema": {
            "type": "object",
            "properties": {
                "application_id": {"type": "integer"}
            },
            "required": ["application_id"],
        },
    },

    # ── Database inspection ───────────────────────────────────────────────────
    {
        "name": "list_tables",
        "description": "List all tables and views accessible in the database schema.",
        "input_schema": {
            "type": "object",
            "properties": {
                "filter": {
                    "type": "string",
                    "description": "Optional substring filter on table name (case-insensitive).",
                }
            },
            "required": [],
        },
    },
    {
        "name": "describe_table",
        "description": (
            "Full table description: columns with data types and nullability, "
            "primary key, foreign keys in/out, indexes, triggers, and estimated row count."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "table_name": {"type": "string", "description": "Table or view name (case-insensitive)."}
            },
            "required": ["table_name"],
        },
    },
    {
        "name": "query_sql",
        "description": (
            "Execute a SELECT query against the database and return rows as JSON. "
            "Non-SELECT statements are rejected. Use bind parameters for safety."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "sql": {"type": "string", "description": "SELECT statement to execute."},
                "max_rows": {
                    "type": "integer",
                    "description": "Maximum rows to return. Default 100.",
                    "default": 100,
                },
            },
            "required": ["sql"],
        },
    },
    {
        "name": "detect_relationships",
        "description": "Detect foreign-key and naming-convention relationships between a set of tables.",
        "input_schema": {
            "type": "object",
            "properties": {
                "tables": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "List of table names to analyse.",
                }
            },
            "required": ["tables"],
        },
    },
    {
        "name": "list_users",
        "description": "List APEX workspace users.",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },

    # ── Action log ────────────────────────────────────────────────────────────
    {
        "name": "log_entry",
        "description": (
            "Write a narrative entry to the structured action log (actions.jsonl). "
            "Use to record analyses, decisions, observations, and planned actions — "
            "not just tool calls. Entries are searchable by future queries."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "category": {
                    "type": "string",
                    "enum": ["analysis", "decision", "action", "observation"],
                    "description": "Entry category.",
                },
                "summary": {
                    "type": "string",
                    "description": "One-line human-readable description of what happened.",
                },
                "action_performed": {
                    "type": "string",
                    "description": "What was done or discovered (narrative).",
                },
                "impact": {
                    "type": "string",
                    "description": "Effect or consequence (narrative).",
                },
                "app_id": {"type": "integer", "description": "Related application ID (optional)."},
                "page_id": {"type": "integer", "description": "Related page ID (optional)."},
            },
            "required": ["category", "summary"],
        },
    },
    {
        "name": "get_logs",
        "description": (
            "Read recent entries from the action log. Use to review what was done "
            "in a session, debug a previous analysis, or understand past decisions."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "limit": {
                    "type": "integer",
                    "description": "Max entries to return (newest last). Default 50.",
                    "default": 50,
                },
                "category": {
                    "type": "string",
                    "description": "Filter by category: analysis, decision, action, observation, auto.",
                },
                "app_id": {
                    "type": "integer",
                    "description": "Filter entries related to a specific application.",
                },
            },
            "required": [],
        },
    },

    # ── File system & document generation ────────────────────────────────────
    # All paths are relative to the session's work-area folder:
    #   /home/idmbe/apex-agent/work-area/sessions/<session_id>/
    # Generated documents land in generated/ and are downloadable via
    #   GET /api/files/<session_id>/<path>
    {
        "name": "list_directory",
        "description": (
            "List files and directories in the current session's work-area. "
            "Use path='' (or omit) to see the session root; use 'generated' to see "
            "produced documents; use 'scratch' for in-progress work files."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Relative path within the session folder. Default is '' (root).",
                    "default": "",
                },
            },
            "required": [],
        },
    },
    {
        "name": "read_file",
        "description": (
            "Read a text file in the session work-area. For LARGE files, read a window "
            "with offset/limit instead of the whole file — this keeps your context small. "
            "With no offset/limit, only the head of a long file is returned (with a truncated flag). "
            "Use search_file first to find the line you want, then read around it."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Relative path within the session folder, e.g. 'scratch/notes.md'.",
                },
                "offset": {
                    "type": "integer",
                    "description": "1-based first line to return. Default 1 (start of file).",
                    "default": 0,
                },
                "limit": {
                    "type": "integer",
                    "description": "Number of lines to return. Default ~400. Use a window for big files.",
                    "default": 0,
                },
            },
            "required": ["path"],
        },
    },
    {
        "name": "search_file",
        "description": (
            "Grep for a pattern inside a work-area file, or recursively in a folder. Returns "
            "ONLY the matching lines with their line numbers — never the whole file. This is how "
            "you locate the spot to change in a huge extracted file without loading it into context. "
            "Then read_file(offset,limit) around the hit and edit_file to change it."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string",
                         "description": "File or folder (searched recursively), e.g. 'scratch/pkg.sql' or 'scratch'."},
                "pattern": {"type": "string",
                            "description": "Text to find. Literal substring unless regex=true."},
                "regex": {"type": "boolean", "description": "Treat pattern as a regex. Default false.",
                          "default": False},
                "ignore_case": {"type": "boolean", "description": "Case-insensitive. Default true.",
                                "default": True},
                "context": {"type": "integer",
                            "description": "Lines of surrounding context to include per match. Default 0.",
                            "default": 0},
                "max_matches": {"type": "integer", "description": "Cap on matches returned. Default 200.",
                                "default": 200},
            },
            "required": ["path", "pattern"],
        },
    },
    {
        "name": "edit_file",
        "description": (
            "Apply an exact find-and-replace to a work-area file, SERVER-SIDE. Only the small "
            "old_string/new_string cross your context — never the file itself — so you can modify a "
            "42,000-line package by carrying just the diff. old_string must match EXACTLY (whitespace "
            "included) and be UNIQUE unless replace_all=true. Ideal for editing large extracted source, "
            "then copy the result to generated/ as the deliverable."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Relative path of the file to edit."},
                "old_string": {"type": "string",
                               "description": "Exact text to replace (include enough surrounding lines to be unique)."},
                "new_string": {"type": "string", "description": "Replacement text."},
                "replace_all": {"type": "boolean",
                                "description": "Replace every occurrence. Default false (requires a unique match).",
                                "default": False},
            },
            "required": ["path", "old_string", "new_string"],
        },
    },
    {
        "name": "export_query_to_file",
        "description": (
            "Run a SELECT/WITH and stream its output STRAIGHT to a work-area file, server-side. "
            "The result set never passes through your context — only metadata + an 800-char preview "
            "come back. Use this for large extractions (big query dumps, source pulls) that would "
            "otherwise blow the context window. For a single column of source lines, the column's TEXT "
            "already carries newlines, so leave separator empty."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "sql": {"type": "string", "description": "A SELECT or WITH query (read-only)."},
                "filename": {"type": "string", "description": "Target filename, e.g. 'big_dump.sql' or 'rows.csv'."},
                "folder": {"type": "string", "enum": ["scratch", "generated", "input"],
                           "description": "Destination folder. Default 'scratch' for working files.",
                           "default": "scratch"},
                "column": {"type": "string",
                           "description": "Which result column to write. Default: the first column."},
                "separator": {"type": "string",
                              "description": "Text placed between row values. Default '' (for source lines). Use '\\n' for one value per line."},
                "header": {"type": "string", "description": "Optional text written once at the top."},
            },
            "required": ["sql", "filename"],
        },
    },
    {
        "name": "export_db_source",
        "description": (
            "Assemble an installable .sql for a stored PL/SQL object (PACKAGE, PACKAGE BODY, FUNCTION, "
            "PROCEDURE, TRIGGER, TYPE) from ALL_SOURCE, server-side. Stitches spec+body, prefixes "
            "CREATE OR REPLACE, terminates with '/'. Byte-faithful to compiled source, and even a "
            "42,000-line body costs almost nothing in context — only metadata + preview return. This is "
            "the RIGHT tool when the user asks to see/extract/modify a large database package."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "object_name": {"type": "string", "description": "Object name, e.g. 'CC_INT_CONVERSION_PKG'."},
                "object_type": {"type": "string",
                                "enum": ["PACKAGE", "PACKAGE BODY", "FUNCTION", "PROCEDURE", "TRIGGER", "TYPE", "TYPE BODY"],
                                "description": "Object type. 'PACKAGE' pulls spec+body by default.",
                                "default": "PACKAGE"},
                "owner": {"type": "string",
                          "description": "Schema owner. Default the workspace schema (CC_CONVERSION). Cross-schema objects live under their true owner."},
                "filename": {"type": "string", "description": "Optional target filename. Default '<object>.sql'."},
                "folder": {"type": "string", "enum": ["scratch", "generated", "input"],
                           "description": "Destination folder. Default 'scratch'.", "default": "scratch"},
                "include_spec": {"type": "boolean", "description": "Include the PACKAGE spec. Default true.",
                                 "default": True},
                "include_body": {"type": "boolean", "description": "Include the PACKAGE BODY. Default true.",
                                 "default": True},
            },
            "required": ["object_name"],
        },
    },
    {
        "name": "copy_file",
        "description": (
            "Copy a file (or folder) into another folder within the session work-area, server-side. "
            "Use this to promote a finished working file from 'scratch' to 'generated' as the "
            "deliverable — the content is copied on the server, so a huge file never passes through "
            "your context."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "src": {"type": "string", "description": "Source file path, e.g. 'scratch/pkg.sql'."},
                "dest_dir": {"type": "string", "description": "Destination folder, e.g. 'generated'."},
            },
            "required": ["src", "dest_dir"],
        },
    },
    {
        "name": "write_file",
        "description": (
            "Write text content to a file in the session work-area. "
            "Creates parent directories as needed. Use append=true to add to an existing file."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Relative path, e.g. 'scratch/outline.md' or 'generated/report.md'.",
                },
                "content": {
                    "type": "string",
                    "description": "Text content to write.",
                },
                "append": {
                    "type": "boolean",
                    "description": "If true, append to the file instead of overwriting. Default false.",
                    "default": False,
                },
            },
            "required": ["path", "content"],
        },
    },
    {
        "name": "delete_file",
        "description": "Delete a file from the session work-area.",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Relative path of the file to delete.",
                },
            },
            "required": ["path"],
        },
    },
    {
        "name": "check_syntax",
        "description": (
            "Validate the syntax of code you produced — a chat snippet OR a file's contents. "
            "Languages: javascript, python, json, sql, plsql. SQL SELECT/WITH and anonymous PL/SQL "
            "blocks are parsed by Oracle itself (real syntactic + semantic check, never executed); "
            "CREATE/DDL gets a structural check (balanced parens/quotes/BEGIN..END) since compiling it "
            "would create the object. Run this on ANY code before you present it, and fix what it flags."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "code": {"type": "string", "description": "The code to validate."},
                "language": {"type": "string", "enum": ["javascript", "python", "json", "sql", "plsql"],
                             "description": "Language of the code."},
            },
            "required": ["code", "language"],
        },
    },
    {
        "name": "generate_document",
        "description": (
            "Generate a formatted document in the session's generated/ folder. "
            "Supported formats: md, txt, csv, html, docx (Word), pptx (PowerPoint), xlsx (Excel). "
            "All formats use Accenture brand styling (purple palette, clean typography). "
            "The result includes a download_url for the user to retrieve the file. "
            "content can be a plain string or a structured dict:\n"
            "  docx dict: {title, subtitle?, sections:[{heading, level?, body?, bullets?[], table?:{headers, rows}}]}\n"
            "  pptx dict: {title, subtitle?, slides:[{title, content?, bullets?[]}]}\n"
            "  xlsx dict: {sheets:[{name, headers[], rows[[]]}]}\n"
            "  html dict: {title, subtitle?, sections:[{heading, level?, body?, bullets?[], table?:{headers, rows}}]}\n"
            "  For md/txt/csv: pass a plain string."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "filename": {
                    "type": "string",
                    "description": "Output filename (without path). Extension will be added if missing.",
                },
                "format": {
                    "type": "string",
                    "enum": ["md", "txt", "csv", "html", "docx", "pptx", "xlsx"],
                    "description": "Document format.",
                },
                "content": {
                    "description": (
                        "Content to put in the document. "
                        "String for md/txt/csv. String or dict for docx/pptx/xlsx (see tool description)."
                    ),
                },
                "folder": {
                    "type": "string",
                    "description": (
                        "Optional subfolder within the session work-area to save into "
                        "(created if needed). Default 'generated'. Use to organize multiple "
                        "outputs, e.g. 'reports' or 'data/raw'."
                    ),
                    "default": "generated",
                },
            },
            "required": ["filename", "format", "content"],
        },
    },
    {
        "name": "create_directory",
        "description": (
            "Create a folder in the session work-area to organize files. "
            "Parent folders are created as needed. Use this to structure output "
            "when generating multiple related files."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Relative folder path, e.g. 'reports' or 'data/raw'.",
                },
            },
            "required": ["path"],
        },
    },

    # ── Knowledge base ────────────────────────────────────────────────────────
    {
        "name": "log_learning",
        "description": (
            "Record a lesson, strategy, or pattern you just discovered — "
            "something non-obvious: a workaround, an error-and-fix cycle, "
            "a technique that worked when the obvious approach failed. "
            "Stored immediately in the vector knowledge base so future "
            "queries benefit from it. Call this proactively whenever you "
            "hit and solve a problem that a future agent would need to know."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "category": {
                    "type": "string",
                    "enum": ["lesson", "strategy", "pattern"],
                    "description": (
                        "lesson=error-and-fix or caveat; "
                        "strategy=multi-step playbook that worked; "
                        "pattern=reusable component recipe."
                    ),
                },
                "title": {
                    "type": "string",
                    "description": "Short descriptive title (max 80 chars).",
                },
                "content": {
                    "type": "string",
                    "description": (
                        "Full markdown body. For lessons: symptom, root cause, fix, "
                        "rule to apply going forward. For strategies: problem shape, "
                        "why obvious approaches fail, the playbook. "
                        "For patterns: what it creates, minimum viable code, gotchas."
                    ),
                },
            },
            "required": ["category", "title", "content"],
        },
    },
]

# ── Dispatch ─────────────────────────────────────────────────────────────────

def dispatch(name: str, args: dict, *, session_id: str = "") -> Any:
    """Call the named tool and return its result (serialisable)."""
    match name:
        # ── Connection / health ──────────────────────────────────────────────
        case "health_check":
            return _ti.health_check()
        case "test_connection":
            return _t.test_connection()
        case "check_requirements":
            return _ts.check_requirements()
        case "check_permissions":
            return _ts.check_permissions()

        # ── Application discovery ────────────────────────────────────────────
        case "list_applications":
            return _t.list_applications(workspace=args.get("workspace"))
        case "get_app_details":
            return _ti.get_app_details(application_id=args["application_id"])
        case "list_pages":
            return _ti.list_pages(application_id=args["application_id"])
        case "diff_app":
            return _ti.diff_app(
                app_id_1=args["app_id_1"],
                app_id_2=args["app_id_2"],
            )
        case "generate_docs":
            return _tg.generate_docs(
                application_id=args["application_id"],
                output_path=args.get("output_path", ""),
            )
        case "generate_component_map":
            return _ti.generate_component_map(
                application_id=args["application_id"],
                output_path=args.get("output_path", ""),
            )
        case "export_app":
            return _ti.export_app(
                application_id=args["application_id"],
                output_path=args.get("output_path", ""),
            )
        case "list_reserved_ids":
            return _ti.list_reserved_ids(
                application_id=args["application_id"],
                component_types=args.get("component_types"),
            )

        # ── Page inspection ──────────────────────────────────────────────────
        case "get_page":
            return _t.get_page(
                application_id=args["application_id"],
                page_id=args["page_id"],
            )
        case "describe_page":
            return _ti.describe_page(
                application_id=args["application_id"],
                page_id=args["page_id"],
            )
        case "get_page_details":
            return _ti.get_page_details(
                application_id=args["application_id"],
                page_id=args["page_id"],
            )
        case "preview_page":
            return _ti.preview_page(
                application_id=args["application_id"],
                page_id=args["page_id"],
            )
        case "list_regions":
            return _ti.list_regions(
                application_id=args["application_id"],
                page_id=args["page_id"],
            )
        case "list_items":
            return _ti.list_items(
                application_id=args["application_id"],
                page_id=args["page_id"],
                region_name=args.get("region_name", ""),
            )
        case "list_processes":
            return _ti.list_processes(
                application_id=args["application_id"],
                page_id=args["page_id"],
            )
        case "list_dynamic_actions":
            return _ti.list_dynamic_actions(
                application_id=args["application_id"],
                page_id=args["page_id"],
            )

        # ── App-level components ─────────────────────────────────────────────
        case "list_lovs":
            return _ti.list_lovs(application_id=args["application_id"])
        case "list_auth_schemes":
            return _ti.list_auth_schemes(application_id=args["application_id"])
        case "trace_lov":
            return _t.trace_lov(
                application_id=args["application_id"],
                lov_name=args["lov_name"],
            )
        case "export_page":
            return _t.export_page(
                application_id=args["application_id"],
                page_id=args["page_id"],
            )
        case "validate_app":
            return _ti.validate_app(application_id=args["application_id"])

        # ── Database inspection ──────────────────────────────────────────────
        case "list_tables":
            return _ti.list_tables(
                pattern=args.get("pattern", args.get("filter", "%")) or "%",
                include_columns=args.get("include_columns", True),
                object_type=args.get("object_type", "TABLE"),
            )
        case "describe_table":
            return _ti.describe_table(table_name=args["table_name"])
        case "query_sql":
            return _ti.query_sql(
                sql=args["sql"],
                max_rows=args.get("max_rows", 100),
            )
        case "detect_relationships":
            return _ti.detect_relationships(tables=args["tables"])
        case "list_users":
            return _ti.list_users()

        # ── Action log ───────────────────────────────────────────────────────
        case "log_entry":
            record = {
                "category": args.get("category", "observation"),
                "summary": args.get("summary", ""),
            }
            for field in ("action_performed", "impact", "observation", "app_id", "page_id"):
                if field in args:
                    record[field] = args[field]
            log_id = _log.append(record)
            return {"logged": True, "log_id": log_id}
        case "get_logs":
            entries = _log.read(
                limit=args.get("limit", 50),
                category=args.get("category"),
                app_id=args.get("app_id"),
            )
            return {"count": len(entries), "entries": entries}

        # ── File system & document generation ────────────────────────────────
        case "list_directory":
            import file_tools as _ft
            return _ft.list_directory(session_id, args.get("path", ""))
        case "read_file":
            import file_tools as _ft
            return _ft.read_file(
                session_id, args["path"],
                offset=args.get("offset", 0), limit=args.get("limit", 0),
            )
        case "search_file":
            import file_tools as _ft
            return _ft.search_file(
                session_id, args["path"], args["pattern"],
                regex=args.get("regex", False),
                ignore_case=args.get("ignore_case", True),
                max_matches=args.get("max_matches", 200),
                context=args.get("context", 0),
            )
        case "edit_file":
            import file_tools as _ft
            return _ft.edit_file(
                session_id, args["path"], args["old_string"], args["new_string"],
                replace_all=args.get("replace_all", False),
            )
        case "export_query_to_file":
            import db_export as _dx
            return _dx.export_query_to_file(
                session_id, args["sql"], args["filename"],
                folder=args.get("folder", "scratch"),
                column=args.get("column"),
                separator=args.get("separator", ""),
                header=args.get("header"),
            )
        case "export_db_source":
            import db_export as _dx
            return _dx.export_db_source(
                session_id, args["object_name"],
                object_type=args.get("object_type", "PACKAGE"),
                owner=args.get("owner"),
                filename=args.get("filename"),
                folder=args.get("folder", "scratch"),
                include_spec=args.get("include_spec", True),
                include_body=args.get("include_body", True),
            )
        case "copy_file":
            import file_tools as _ft
            return _ft.copy_path(session_id, args["src"], args["dest_dir"])
        case "check_syntax":
            import code_check as _cc
            return _cc.check_syntax(args["code"], args["language"])
        case "write_file":
            import file_tools as _ft
            return _ft.write_file(
                session_id, args["path"], args["content"],
                append=args.get("append", False),
            )
        case "delete_file":
            import file_tools as _ft
            return _ft.delete_file(session_id, args["path"])
        case "generate_document":
            import file_tools as _ft
            return _ft.generate_document(
                session_id,
                filename=args["filename"],
                format=args["format"],
                content=args["content"],
                folder=args.get("folder", "generated"),
            )
        case "create_directory":
            import file_tools as _ft
            return _ft.make_directory(session_id, args["path"])

        # ── Knowledge base ───────────────────────────────────────────────────
        case "log_learning":
            import self_learn
            path = self_learn.capture(
                category=args.get("category", "lesson"),
                title=args.get("title", "Untitled"),
                content=args.get("content", ""),
            )
            return {"stored": True, "path": path}

        case _:
            return {"error": f"Unknown tool: {name}"}
