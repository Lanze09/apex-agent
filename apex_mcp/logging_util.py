"""JSONL-backed action log for every MCP tool call and every narrative entry Claude records.

One record per line. File path is configurable via APEX_MCP_LOG_DIR; defaults to
`<package_parent>/logs/actions.jsonl`. The directory is gitignored.

Record schema (all fields optional except log_id, timestamp_utc, category, summary):

    log_id          str   UUIDv4
    timestamp_utc   str   ISO-8601 in UTC
    category        str   "auto" | "analysis" | "decision" | "action" | "observation"
    summary         str   one-line human-readable description
    tool            str   MCP tool name (auto entries)
    args            dict  sanitized args (large CLOBs replaced with {length, sha256})
    workspace       str   APEX_WORKSPACE_NAME env value
    schema          str   DB session user (from SELECT USER FROM DUAL)
    app_id          int
    page_id         int
    region_names    list[str]
    item_names      list[str]
    action_performed str  (narrative)
    impact          str   (narrative)
    observation     str   (narrative)
    rollback_plan   str   (narrative)
    references      list[str]  log_ids this entry relates to
    result_ok       bool  (auto entries only)
    error           str   (auto entries only, on failure)
"""
import hashlib
import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

_PKG_DIR = Path(__file__).resolve().parent
_DEFAULT_LOG_DIR = _PKG_DIR.parent / "logs"
LOG_DIR = Path(os.getenv("APEX_MCP_LOG_DIR", str(_DEFAULT_LOG_DIR)))
LOG_FILE = LOG_DIR / "actions.jsonl"

_MAX_INLINE_STR = 500  # args strings longer than this are replaced with a fingerprint


def _sanitize_args(args: dict) -> dict:
    """Shrink giant CLOBs in args so the log stays small and greppable."""
    out = {}
    for k, v in args.items():
        if isinstance(v, str) and len(v) > _MAX_INLINE_STR:
            h = hashlib.sha256(v.encode("utf-8", errors="replace")).hexdigest()[:12]
            out[k] = {"__elided__": True, "length": len(v), "sha256_12": h}
        else:
            out[k] = v
    return out


def _ensure_dir():
    LOG_DIR.mkdir(parents=True, exist_ok=True)


def append(record: dict) -> str:
    """Append one record. Returns the log_id."""
    _ensure_dir()
    rec = {
        "log_id": str(uuid.uuid4()),
        "timestamp_utc": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        **record,
    }
    with LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, default=str, ensure_ascii=False) + "\n")
    return rec["log_id"]


def read(
    limit: int = 50,
    log_id: str | None = None,
    since_utc: str | None = None,
    category: str | None = None,
    app_id: int | None = None,
) -> list[dict]:
    """Return the most recent `limit` records matching filters (newest last)."""
    _ensure_dir()
    if not LOG_FILE.exists():
        return []
    out = []
    with LOG_FILE.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if log_id and rec.get("log_id") != log_id:
                continue
            if since_utc and rec.get("timestamp_utc", "") < since_utc:
                continue
            if category and rec.get("category") != category:
                continue
            if app_id is not None and rec.get("app_id") != app_id:
                continue
            out.append(rec)
    return out[-limit:]


def auto_log_call(tool: str, args: dict, result, start_iso: str) -> str:
    """Log a tool call with extracted app_id/page_id and a one-line result summary."""
    workspace = os.getenv("APEX_WORKSPACE_NAME")
    app_id = args.get("application_id")
    page_id = args.get("page_id")

    # Derive result summary without echoing CLOBs
    result_ok = True
    error = None
    summary = f"{tool}("
    summary += ", ".join(f"{k}={v}" for k, v in args.items() if not isinstance(v, str) or len(v) <= 40)
    summary += ")"
    if isinstance(result, dict):
        if result.get("ok") is False or "error" in result:
            result_ok = False
            error = result.get("error") or result.get("reason")
    elif result is None:
        result_ok = False
        error = "returned None"

    schema = _current_schema()

    return append({
        "category": "auto",
        "tool": tool,
        "args": _sanitize_args(args),
        "action_performed": summary,
        "workspace": workspace,
        "schema": schema,
        "app_id": app_id,
        "page_id": page_id,
        "result_ok": result_ok,
        "error": error,
        "started_utc": start_iso,
    })


_cached_schema: str | None = None


def _current_schema() -> str | None:
    """Best-effort lookup of the current DB session user. Cached after first call."""
    global _cached_schema
    if _cached_schema is not None:
        return _cached_schema
    try:
        from .db import db_apex
        rows = db_apex.execute_query("SELECT USER AS u FROM DUAL")
        if rows:
            _cached_schema = rows[0].get("u")
    except Exception:
        _cached_schema = None
    return _cached_schema


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")
