"""Tests for apex_mcp.guards — mock-based, no live DB."""
from __future__ import annotations

import pytest

from apex_mcp import guards


def test_require_connection_ok_when_connected(monkeypatch):
    from apex_mcp.db import db_apex
    monkeypatch.setattr(db_apex, "is_connected", lambda: True)
    assert guards.require_connection() is None


def test_require_connection_error_when_down(monkeypatch):
    from apex_mcp.db import db_apex
    monkeypatch.setattr(db_apex, "is_connected", lambda: False)
    def boom():
        raise RuntimeError("wallet missing")
    monkeypatch.setattr(db_apex, "connect", boom)
    err = guards.require_connection()
    assert err is not None
    assert err["ok"] is False
    assert "wallet missing" in err["error"]


def test_require_connection_error_when_still_down_after_connect(monkeypatch):
    from apex_mcp.db import db_apex
    state = {"connected": False}
    monkeypatch.setattr(db_apex, "is_connected", lambda: state["connected"])
    monkeypatch.setattr(db_apex, "connect", lambda: None)
    err = guards.require_connection()
    assert err is not None
    assert err["ok"] is False
    assert "not connected" in err["error"].lower()


@pytest.mark.parametrize("v", [True, False])
def test_require_dry_run_first_accepts_bool(v):
    assert guards.require_dry_run_first(v, "install_page") is None


def test_require_dry_run_first_rejects_non_bool():
    err = guards.require_dry_run_first("yes", "install_page")  # type: ignore[arg-type]
    assert err is not None
    assert "install_page" in err["error"]


def test_require_workspace_env_ok(monkeypatch):
    monkeypatch.setenv("APEX_WORKSPACE_NAME", "CC_CONVERSION")
    assert guards.require_workspace_env() is None


def test_require_workspace_env_missing(monkeypatch):
    monkeypatch.delenv("APEX_WORKSPACE_NAME", raising=False)
    err = guards.require_workspace_env()
    assert err is not None
    assert "APEX_WORKSPACE_NAME" in err["error"]
