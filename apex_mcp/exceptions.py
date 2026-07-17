"""Domain-specific exceptions for apex-mcp.

Using typed exceptions instead of bare ``Exception`` lets callers distinguish
between connection issues, session state problems, and validation errors
without string-matching on error messages.

Ported from the external apex-mcp project (MIT licensed).
"""
from __future__ import annotations


class ApexMCPError(Exception):
    """Base class for all apex-mcp errors."""


class NotConnectedError(ApexMCPError):
    """Raised when a tool requires an active database connection."""

    def __init__(self, msg: str = "Not connected to the APEX database.") -> None:
        super().__init__(msg)


class NoSessionError(ApexMCPError):
    """Raised when a tool requires an active import/build session."""

    def __init__(
        self,
        msg: str = "No active build session. Start one with a session-opening tool before calling this.",
    ) -> None:
        super().__init__(msg)


class PageNotFoundError(ApexMCPError):
    """Raised when a referenced page does not exist in the current session or app."""

    def __init__(self, page_id: int, app_id: int | None = None) -> None:
        ctx = f"application {app_id}, " if app_id is not None else ""
        super().__init__(f"Page {page_id} not found in {ctx}current session.")
        self.page_id = page_id
        self.app_id = app_id


class RegionNotFoundError(ApexMCPError):
    """Raised when a referenced region does not exist on a page."""

    def __init__(self, page_id: int, region_name: str) -> None:
        super().__init__(
            f"Region '{region_name}' not found on page {page_id}. Create it first."
        )
        self.page_id = page_id
        self.region_name = region_name


class ValidationError(ApexMCPError):
    """Raised when an input fails validation. Wraps ``ValueError`` contextually."""

    def __init__(self, field: str, value: object, reason: str) -> None:
        super().__init__(f"{field}={value!r}: {reason}")
        self.field = field
        self.value = value
        self.reason = reason


class DryRunRequired(ApexMCPError):
    """Raised when a mutating tool is called with ``dry_run=False`` without prior approval.

    Used by the workspace-change protocol gate: a caller must observe a successful
    dry_run=True → approval → dry_run=False sequence for each mutation.
    """

    def __init__(self, tool: str) -> None:
        super().__init__(
            f"{tool}: dry_run=False requires a prior dry_run=True and explicit approval."
        )
        self.tool = tool


class ProtocolViolation(ApexMCPError):
    """Raised when a workspace-change protocol rule is violated.

    e.g. attempting a UI-level change on a source app (must target a Working Copy),
    batching multiple pages into one install_page call, etc.
    """
