"""Reusable pre-condition checks for MCP tool implementations.

Each function returns ``None`` on success or a ready-to-return error dict on
failure. The calling tool can do:

    err = require_connection()
    if err:
        return err

keeping individual tool bodies free of repetitive state checks.
"""
from __future__ import annotations

from typing import Optional

from .db import db_apex


def require_connection() -> Optional[dict]:
    """Return an error dict if the APEX DB is not reachable, else ``None``."""
    try:
        if not db_apex.is_connected():
            db_apex.connect()
        if not db_apex.is_connected():
            return {"ok": False, "error": "APEX database is not connected."}
    except Exception as e:
        return {"ok": False, "error": f"APEX database connection failed: {e}"}
    return None


def require_dry_run_first(dry_run: bool, tool: str) -> Optional[dict]:
    """Guard for mutating tools: require an explicit ``dry_run`` argument.

    We do not enforce the approval handshake here — that is still Claude's
    responsibility per WORKSPACE_CHANGE_PROTOCOL.md — but we do reject calls
    that omit the flag entirely (caught by the signature) and surface an
    explicit message when ``dry_run=False`` is passed so the caller knows
    the path they're taking.
    """
    if dry_run is False:
        return None  # caller has opted into apply; protocol enforcement is upstream
    if dry_run is True:
        return None
    return {
        "ok": False,
        "error": f"{tool}: dry_run must be an explicit boolean (True to plan, False to apply).",
    }


def require_workspace_env() -> Optional[dict]:
    """Return an error dict if the workspace env vars are missing."""
    import os
    missing = [k for k in ("APEX_WORKSPACE_NAME",) if not os.getenv(k)]
    if missing:
        return {
            "ok": False,
            "error": f"Missing required env vars: {missing}. Set them in apex-mcp/.env.",
        }
    return None
