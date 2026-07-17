"""Protocol wrapper for write tools.

Every mutating tool goes through :func:`protocol_write`. The wrapper:

* Forces ``dry_run=True`` as the default on the exposed MCP signature.
* Flips the DB into dry-run mode when ``dry_run=True``, so the underlying
  ``db_apex.plsql(...)`` calls inside the tool body record their PL/SQL
  into ``get_dry_run_log()`` instead of executing.
* Restores the prior dry-run state on exit, so nested / concurrent calls
  don't leak mode state.
* Captures the generated PL/SQL (in dry-run) or commits the mutation
  (when ``dry_run=False``).
* Returns a uniform shape: ``{ok, dry_run, plsql_log?, result}``.

The Working-Copy check (WORKSPACE_CHANGE_PROTOCOL.md §3.2) remains Claude's
responsibility, not the wrapper's — the wrapper is transport plumbing, not
policy enforcement. The protocol doc is authoritative.
"""
from __future__ import annotations

import functools
import logging
from typing import Any, Callable

from .db import db_apex
from .exceptions import ApexMCPError

_log = logging.getLogger("apex_mcp.protocol")


def protocol_write(tool_name: str) -> Callable:
    """Decorator: wrap a write-path function with dry-run + uniform-shape handling.

    Args:
        tool_name: label used in logs / error messages.

    The decorated function is expected to:
      * Return a dict describing what it did (``{ok: bool, ...}`` shape).
      * Call ``db_apex.plsql(...)`` for each mutation it wants to emit.

    The wrapper adds the ``dry_run`` kwarg and handles it transparently.
    """

    def decorator(fn: Callable[..., dict]) -> Callable[..., dict]:
        @functools.wraps(fn)
        def wrapper(*args: Any, dry_run: bool = True, **kwargs: Any) -> dict:
            prev_dry_run = db_apex.dry_run
            if dry_run:
                db_apex.enable_dry_run()
            try:
                try:
                    result = fn(*args, **kwargs)
                except ApexMCPError as e:
                    return {
                        "ok": False,
                        "dry_run": dry_run,
                        "tool": tool_name,
                        "error": str(e),
                        "error_type": type(e).__name__,
                    }
                except Exception as e:
                    _log.exception("protocol_write %s failed: %s", tool_name, e)
                    return {
                        "ok": False,
                        "dry_run": dry_run,
                        "tool": tool_name,
                        "error": str(e),
                        "error_type": type(e).__name__,
                    }

                response: dict = {
                    "ok": bool(result.get("ok", True)) if isinstance(result, dict) else True,
                    "dry_run": dry_run,
                    "tool": tool_name,
                    "result": result,
                }
                if dry_run:
                    response["plsql_log"] = db_apex.get_dry_run_log()
                    response["plsql_count"] = len(response["plsql_log"])
                    response["message"] = (
                        f"{tool_name}: dry-run captured {response['plsql_count']} PL/SQL statement(s). "
                        "Review plsql_log, then re-call with dry_run=False to apply. "
                        "Per WORKSPACE_CHANGE_PROTOCOL.md, UI-level writes must target a Working Copy."
                    )
                return response
            finally:
                if dry_run and not prev_dry_run:
                    db_apex.disable_dry_run()
                elif not dry_run and prev_dry_run:
                    db_apex.enable_dry_run()

        return wrapper

    return decorator
