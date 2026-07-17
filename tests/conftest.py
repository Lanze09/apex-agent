"""Pytest fixtures and markers for apex-agent.

Two tiers of tests:

* Unit tests (default): mock-only, no DB. Always safe to run.
* Integration tests (``-m integration``): require a live Oracle ADB connection
  and the same env vars the agent reads (DB_APEX_*, APEX_WORKSPACE_NAME).
  Skipped automatically if DB_APEX_WALLET_LOC is missing or not a live connection.

Run:
    pytest                          # unit tests only
    pytest -m integration           # integration tests only
    pytest -m "not integration"     # same as default
"""
from __future__ import annotations

import os
import pytest
from dotenv import load_dotenv

# Load the local .env so DB credentials are available for integration tests
load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))


def pytest_configure(config):
    config.addinivalue_line("markers", "integration: requires live Oracle ADB connection")
    config.addinivalue_line("markers", "slow: long-running tests")


def pytest_collection_modifyitems(config, items):
    """Skip integration tests when the wallet dir is absent (or we're not using one)."""
    wallet_dir = os.getenv("DB_APEX_WALLET_LOC", "")
    if wallet_dir and os.path.isdir(wallet_dir):
        return
    # No wallet doesn't always mean no connection (thin mode with ssl_server_dn_match=no)
    # but we still skip integration tests unless explicitly enabled
    skip_integration = pytest.mark.skip(
        reason="DB_APEX_WALLET_LOC not set/missing; run with live DB or set APEX_TEST_LIVE=1"
    )
    if not os.getenv("APEX_TEST_LIVE"):
        for item in items:
            if "integration" in item.keywords:
                item.add_marker(skip_integration)


@pytest.fixture(scope="session")
def db():
    """Return the live Database singleton. Use only in integration tests."""
    from apex_mcp.db import db_apex
    yield db_apex
    try:
        db_apex.close()
    except Exception:
        pass


@pytest.fixture
def fresh_db():
    """Return a freshly-instantiated Database with no pool, for unit tests."""
    from apex_mcp.db import Database
    return Database()
