"""Syntax checking for agent-generated code (chat snippets or files).

- JavaScript → esprima (parse script, fall back to module)
- Python     → ast.parse
- JSON       → json.loads
- SQL/PL/SQL → DBMS_SQL.PARSE for SELECT/WITH and anonymous blocks (a real DB parse,
               syntactic + semantic, WITHOUT executing); a structural heuristic for DDL
               (CREATE/ALTER/…) so we never execute DDL and stay strictly read-only.

Returns {"ok": True|False|None, "language", "method", "error"?}. ok=None = language not
recognised (skip, don't block).
"""
from __future__ import annotations

import ast
import json as _json
import re

_EXT_LANG = {
    "js": "javascript", "mjs": "javascript", "cjs": "javascript",
    "py": "python", "json": "json",
    "sql": "sql", "pks": "sql", "pkb": "sql", "plsql": "sql", "prc": "sql", "fnc": "sql", "trg": "sql",
}


def lang_for_ext(ext: str) -> str | None:
    return _EXT_LANG.get((ext or "").lower().lstrip("."))


def check_syntax(code: str, language: str) -> dict:
    lang = (language or "").lower().strip()
    if lang in ("js", "javascript", "ecmascript"):
        return _check_js(code)
    if lang in ("py", "python"):
        return _check_python(code)
    if lang == "json":
        return _check_json(code)
    if lang in ("sql", "plsql", "pl/sql", "pls"):
        return _check_sql(code)
    return {"ok": None, "language": lang, "error": f"No syntax checker for language {lang!r}."}


def _check_js(code: str) -> dict:
    try:
        import esprima
    except Exception:
        return {"ok": None, "language": "javascript", "error": "esprima not installed"}
    try:
        esprima.parseScript(code)
        return {"ok": True, "language": "javascript", "method": "esprima(script)"}
    except Exception as e1:
        try:
            esprima.parseModule(code)
            return {"ok": True, "language": "javascript", "method": "esprima(module)"}
        except Exception:
            return {"ok": False, "language": "javascript", "method": "esprima", "error": str(e1)}


def _check_python(code: str) -> dict:
    try:
        ast.parse(code)
        return {"ok": True, "language": "python", "method": "ast.parse"}
    except SyntaxError as e:
        return {"ok": False, "language": "python", "method": "ast.parse",
                "error": f"line {e.lineno}: {e.msg}"}


def _check_json(code: str) -> dict:
    try:
        _json.loads(code)
        return {"ok": True, "language": "json", "method": "json.loads"}
    except ValueError as e:
        return {"ok": False, "language": "json", "method": "json.loads", "error": str(e)}


def _check_sql(code: str) -> dict:
    s = (code or "").strip()
    if not s:
        return {"ok": False, "language": "sql", "error": "empty statement"}
    s = re.sub(r"\s*/\s*$", "", s).strip()   # drop a trailing SQL*Plus '/' terminator
    up = s.upper()
    # Safe to DB-parse (these do NOT execute on PARSE): queries + anonymous PL/SQL blocks.
    if up.startswith(("SELECT", "WITH")):
        return _db_parse(s.rstrip().rstrip(";").rstrip())   # PARSE rejects a trailing ';' on a query
    if up.startswith(("DECLARE", "BEGIN")):
        block = s if s.rstrip().endswith(";") else s.rstrip() + ";"  # a block needs its END; terminator
        return _db_parse(block)
    # DDL / CREATE … — never DB-parse (PARSE executes DDL). Structural heuristic only.
    return _plsql_structural(s)


def _db_parse(stmt: str) -> dict:
    """Real Oracle parse via DBMS_SQL.PARSE — compiles/validates without executing."""
    from apex_mcp.db import db_apex
    try:
        db_apex.plsql(
            "DECLARE c INTEGER; BEGIN c := DBMS_SQL.OPEN_CURSOR; "
            "BEGIN DBMS_SQL.PARSE(c, :stmt, DBMS_SQL.NATIVE); DBMS_SQL.CLOSE_CURSOR(c); "
            "EXCEPTION WHEN OTHERS THEN DBMS_SQL.CLOSE_CURSOR(c); RAISE; END; END;",
            {"stmt": stmt},
        )
        return {"ok": True, "language": "sql", "method": "DBMS_SQL.PARSE (validated against live schema)"}
    except Exception as e:
        return {"ok": False, "language": "sql", "method": "DBMS_SQL.PARSE", "error": str(e).splitlines()[0]}


def _plsql_structural(stmt: str) -> dict:
    """Lightweight structural checks for DDL we won't execute: balanced (), quotes,
    and BEGIN/END counts. Catches gross errors; not a full compile."""
    # strip string/comment noise for bracket counting
    no_str = re.sub(r"'(?:''|[^'])*'", "''", stmt)
    no_str = re.sub(r"/\*.*?\*/", " ", no_str, flags=re.DOTALL)
    no_str = re.sub(r"--[^\n]*", " ", no_str)
    problems = []
    if no_str.count("(") != no_str.count(")"):
        problems.append(f"unbalanced parentheses ({no_str.count('(')} '(' vs {no_str.count(')')} ')')")
    if stmt.count("'") % 2 != 0:
        problems.append("odd number of single quotes (unterminated string literal)")
    words = re.findall(r"\b[A-Za-z_]+\b", no_str.upper())
    begins = words.count("BEGIN")
    ends = words.count("END")
    if ends < begins:
        problems.append(f"more BEGIN ({begins}) than END ({ends}) — missing END")
    if problems:
        return {"ok": False, "language": "sql", "method": "structural (DDL, not executed)",
                "error": "; ".join(problems)}
    return {"ok": True, "language": "sql", "method": "structural (DDL not executed — balanced () , quotes, BEGIN/END)",
            "note": "DDL is structurally sound; a full compile would require creating the object."}
