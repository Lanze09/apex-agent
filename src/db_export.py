"""Server-side DB → file streaming exports.

The whole point: run a SELECT (or assemble stored source) and write the output
straight to the session's workspace ON THE SERVER, returning only metadata plus
a short preview. The result set never travels through the model's context
window — this is the "server-side pipe" that a chunked ``query_sql`` →
``write_file`` loop could never be (there, every byte crosses the tool boundary
twice, once in the query result and once in the write payload).

Use this for large extractions — PL/SQL package bodies, big data dumps — that
would otherwise blow the context window shuttling text in and back out. Pair
with file_tools.search_file / read_file(offset,limit) / edit_file to inspect and
modify the extracted file without ever loading the whole thing into context.
"""
from __future__ import annotations

from typing import Any, Optional

import file_tools as _ft
from apex_mcp.db import db_apex

try:
    import settings as _s
    _DEFAULT_OWNER = (_s.settings.apex_workspace or "CC_CONVERSION").upper()
except Exception:  # pragma: no cover - settings always present at runtime
    _DEFAULT_OWNER = "CC_CONVERSION"

_PREVIEW_CHARS = 800
_MAX_ROWS = 5_000_000          # hard safety cap on rows materialised server-side
_SOURCE_TYPES = {
    "PACKAGE", "PACKAGE BODY", "FUNCTION", "PROCEDURE",
    "TRIGGER", "TYPE", "TYPE BODY",
}


# ── helpers ───────────────────────────────────────────────────────────────────

def _coerce_text(v: Any) -> str:
    """Turn any column value (incl. CLOB/LOB) into a plain string."""
    if v is None:
        return ""
    if isinstance(v, str):
        return v
    reader = getattr(v, "read", None)          # oracledb LOB (defensive; thin mode usually materialises)
    if callable(reader):
        try:
            return _coerce_text(reader())
        except Exception:
            return str(v)
    if isinstance(v, bytes):
        try:
            return v.decode("utf-8", "replace")
        except Exception:
            return str(v)
    return str(v)


def _guard_select(sql: str) -> Optional[str]:
    """Mirror query_sql's guard: SELECT / WITH only. Returns an error string or None."""
    s = (sql or "").strip().upper()
    if not (s.startswith("SELECT") or s.startswith("WITH")):
        return "Only SELECT / WITH queries are allowed. This tool reads and exports — it never mutates."
    return None


def _finalise(session_id: str, folder: str, filename: str, text: str,
              append: bool, ext: str, extra: Optional[dict] = None) -> dict:
    """Write text to <folder>/<safe filename> in the session workspace, URL-safe.

    Returns metadata + a short preview only — never the full body."""
    if not session_id:
        return {"ok": False, "error": "No active session — cannot write files."}
    folder = (folder or "scratch").strip("/") or "scratch"
    if folder not in ("scratch", "generated", "input"):
        folder = "scratch"
    safe = _ft._safe_name(filename, ext)
    rel = f"{folder}/{safe}"
    try:
        target = _ft._safe_path(session_id, rel, create=True)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a" if append else "w", encoding="utf-8") as fh:
            fh.write(text)
        size = target.stat().st_size
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    except OSError as exc:
        return {"ok": False, "error": f"Write failed: {exc}"}
    preview = text[:_PREVIEW_CHARS]
    out = {
        "ok": True,
        "path": rel,
        "download_url": _ft._dl_url(session_id, rel),
        "bytes": size,
        "lines": text.count("\n") + (1 if text and not text.endswith("\n") else 0),
        "preview": preview,
        "preview_truncated": len(text) > _PREVIEW_CHARS,
        "note": ("Written server-side — the full content did NOT pass through your context. "
                 "Use search_file / read_file(offset,limit) / edit_file to work with it."),
    }
    if extra:
        out.update(extra)
    return out


# ── public tools ──────────────────────────────────────────────────────────────

def export_query_to_file(session_id: str, sql: str, filename: str,
                         folder: str = "scratch", column: Optional[str] = None,
                         separator: str = "", header: Optional[str] = None,
                         append: bool = False) -> dict:
    """Run a SELECT/WITH and stream its output straight to a workspace file.

    The result set is written server-side; only metadata + an 800-char preview
    come back to you. Ideal for large extractions that would otherwise flood the
    context window.

    - column   : which column to write (default: the first column of each row).
    - separator: placed between row values ("" for source lines whose TEXT
                 already carries its own newline; "\\n" for one value per line).
    - header   : optional text written once at the top (before any rows).
    """
    err = _guard_select(sql)
    if err:
        return {"ok": False, "error": err}
    try:
        rows = db_apex.execute_query(sql, {})
    except Exception as exc:
        return {"ok": False, "error": f"Query failed: {exc}"}

    parts: list[str] = []
    if header:
        parts.append(header)
    n = 0
    for r in rows:
        if column is not None:
            if column not in r:
                return {"ok": False,
                        "error": f"Column {column!r} not in result. Columns: {list(r.keys())}"}
            val = r[column]
        else:
            val = next(iter(r.values())) if r else ""
        parts.append(_coerce_text(val))
        n += 1
        if n >= _MAX_ROWS:
            break

    body = "".join(parts) if not separator else separator.join(parts)
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "txt"
    return _finalise(session_id, folder, filename, body, append, ext,
                     extra={"rows": n})


def _fetch_source(owner: str, name: str, obj_type: str) -> tuple[str, int]:
    """Return (source_text, line_count) from ALL_SOURCE for one object, in order."""
    rows = db_apex.execute_query(
        """
        SELECT text FROM all_source
        WHERE owner = :o AND name = :n AND type = :t
        ORDER BY line
        """,
        {"o": owner, "n": name, "t": obj_type},
    )
    text = "".join(_coerce_text(r.get("text") if isinstance(r, dict) else r) for r in rows)
    return text, len(rows)


def export_db_source(session_id: str, object_name: str,
                     object_type: str = "PACKAGE", owner: Optional[str] = None,
                     filename: Optional[str] = None, folder: str = "scratch",
                     include_spec: bool = True, include_body: bool = True) -> dict:
    """Assemble an installable .sql for a stored PL/SQL object, server-side.

    For a PACKAGE this stitches the spec and/or body from ALL_SOURCE, prefixes
    each with CREATE OR REPLACE, and terminates each with a '/' — producing a
    file you can run as-is. Byte-faithful to what the database compiled.

    The source is streamed straight to disk; only metadata + preview return. So
    even a 42,000-line body costs you almost nothing in context.
    """
    owner = (owner or _DEFAULT_OWNER).upper()
    name = (object_name or "").upper().strip('"')
    otype = (object_type or "PACKAGE").upper().strip()
    if not name:
        return {"ok": False, "error": "object_name is required."}
    if otype not in _SOURCE_TYPES:
        return {"ok": False,
                "error": f"object_type must be one of {sorted(_SOURCE_TYPES)} "
                         f"(source-backed objects). For views/tables use export_query_to_file "
                         f"with DBMS_METADATA.GET_DDL."}

    segments: list[str] = []
    objects: list[dict] = []

    def _add(seg_type: str):
        text, lines = _fetch_source(owner, name, seg_type)
        if lines == 0:
            objects.append({"type": seg_type, "lines": 0, "found": False})
            return
        seg = text
        if not seg.lstrip().upper().startswith("CREATE"):
            seg = "CREATE OR REPLACE " + seg.lstrip("\n")
        if not seg.endswith("\n"):
            seg += "\n"
        seg += "/\n"
        segments.append(seg)
        objects.append({"type": seg_type, "lines": lines, "found": True})

    if otype == "PACKAGE":
        if include_spec:
            _add("PACKAGE")
        if include_body:
            _add("PACKAGE BODY")
    elif otype == "TYPE":
        if include_spec:
            _add("TYPE")
        if include_body:
            _add("TYPE BODY")
    else:
        _add(otype)

    if not segments:
        return {"ok": False,
                "error": f"No source found in ALL_SOURCE for {owner}.{name} "
                         f"({otype}). Check owner/name/type — cross-schema objects "
                         f"live under their true owner, not the connected user."}

    banner = (
        f"-- {owner}.{name} ({otype})\n"
        f"-- Extracted from ALL_SOURCE, server-side. Byte-faithful to compiled source.\n"
        f"-- Segments: " + ", ".join(f"{o['type']}={o['lines']}L" for o in objects if o["found"]) + "\n\n"
    )
    body = banner + "\n".join(segments)
    fname = filename or f"{name.lower()}.sql"
    return _finalise(session_id, folder, fname, body, append=False, ext="sql",
                     extra={"owner": owner, "object": name, "type": otype,
                            "objects": objects})
