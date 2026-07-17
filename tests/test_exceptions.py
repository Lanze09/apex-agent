"""Tests for apex_mcp.exceptions."""
from __future__ import annotations

import pytest

from apex_mcp.exceptions import (
    ApexMCPError,
    DryRunRequired,
    NoSessionError,
    NotConnectedError,
    PageNotFoundError,
    ProtocolViolation,
    RegionNotFoundError,
    ValidationError,
)


def test_all_inherit_from_apex_mcp_error():
    for cls in (
        NotConnectedError,
        NoSessionError,
        PageNotFoundError,
        RegionNotFoundError,
        ValidationError,
        DryRunRequired,
        ProtocolViolation,
    ):
        assert issubclass(cls, ApexMCPError)
        assert issubclass(cls, Exception)


def test_page_not_found_carries_ids():
    err = PageNotFoundError(10, app_id=100)
    assert err.page_id == 10
    assert err.app_id == 100
    assert "Page 10" in str(err)
    assert "application 100" in str(err)


def test_page_not_found_without_app():
    err = PageNotFoundError(10)
    assert err.app_id is None
    assert "application" not in str(err)


def test_region_not_found_carries_fields():
    err = RegionNotFoundError(10, "Orders")
    assert err.page_id == 10
    assert err.region_name == "Orders"
    assert "Orders" in str(err) and "page 10" in str(err)


def test_validation_error_carries_fields():
    err = ValidationError("page_id", -1, "must be >= 0")
    assert err.field == "page_id"
    assert err.value == -1
    assert err.reason == "must be >= 0"
    assert "page_id=-1" in str(err)


def test_dry_run_required_carries_tool():
    err = DryRunRequired("install_page")
    assert err.tool == "install_page"
    assert "install_page" in str(err)


def test_raises_and_caught_as_base():
    with pytest.raises(ApexMCPError):
        raise NotConnectedError()
