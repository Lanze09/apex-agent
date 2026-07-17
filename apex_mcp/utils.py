"""Shared utility helpers for write-path tools.

Ported from the external apex-mcp (MIT). Write tools build PL/SQL strings
dynamically from user input; these helpers centralise the quoting + block
wrapping so we don't repeat escape bugs across 80+ tools.
"""
from __future__ import annotations

from typing import Any


def _esc(value: str) -> str:
    """Escape single quotes for safe embedding in a PL/SQL string literal.

    Doubles every ``'`` so ``O'Brien`` becomes ``O''Brien`` inside ``'...'``.
    Callers must still avoid concatenating untrusted input directly into
    executable PL/SQL — this only handles the literal-quote case.
    """
    return (value or "").replace("'", "''")


def _blk(sql: str) -> str:
    """Wrap PL/SQL statements in an anonymous ``begin ... end;`` block."""
    return f"begin\n{sql}\nend;"


def _sql_to_varchar2(sql: str) -> str:
    """Convert multi-line SQL to a ``wwv_flow_string.join(wwv_flow_t_varchar2(...))`` expression.

    APEX import scripts store long SQL sources as arrays of varchar2 lines.
    This helper reproduces that format, escaping single quotes along the way.
    """
    lines = (sql or "").replace("'", "''").splitlines()
    if not lines:
        return "''"
    quoted = [f"'{line}'" for line in lines]
    return "wwv_flow_string.join(wwv_flow_t_varchar2(\n" + ",\n".join(quoted) + "))"


def _json_dict_result(ok: bool, **fields: Any) -> dict:
    """Shape a consistent result dict. ``ok`` controls the success flag."""
    return {"ok": ok, **fields}
