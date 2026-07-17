"""Unique ID generator for APEX import operations.

APEX component IDs must be large integers that are unique within an import
session. Formula: ``8_900_000_000_000_000 + (salt % 1_000_000) * 1_000_000 + counter``.
Ported from the external apex-mcp (MIT).
"""
from __future__ import annotations

import os
import threading


class IdGenerator:
    """Session-scoped unique ID generator with a named registry.

    Thread-safe: all public methods acquire ``_lock`` before mutating state.
    """

    _BASE: int = 8_900_000_000_000_000
    _lock: threading.Lock = threading.Lock()

    def __init__(self) -> None:
        self._salt: int = int.from_bytes(os.urandom(4), "big") % 1_000_000
        self._counter: int = 0
        self._registry: dict[str, int] = {}

    def reset(self) -> None:
        """Reset counter + registry + salt — call at the start of a new app session."""
        with self._lock:
            self._salt = int.from_bytes(os.urandom(4), "big") % 1_000_000
            self._counter = 0
            self._registry = {}

    def next(self, name: str | None = None) -> int:
        """Generate (and optionally register) a new unique ID."""
        with self._lock:
            self._counter += 1
            new_id = self._BASE + self._salt * 1_000_000 + self._counter
            if name:
                self._registry[name] = new_id
            return new_id

    def get(self, name: str) -> int:
        """Return a previously-registered ID; raise ``KeyError`` if unknown."""
        with self._lock:
            if name not in self._registry:
                raise KeyError(f"No ID registered under '{name}'. Call next('{name}') first.")
            return self._registry[name]

    def register(self, name: str, value: int) -> int:
        """Manually register a fixed ID (e.g. ``AUTH = 1000``)."""
        with self._lock:
            self._registry[name] = value
            return value

    def has(self, name: str) -> bool:
        with self._lock:
            return name in self._registry

    def __call__(self, name: str | None = None) -> int:
        return self.next(name)


ids: IdGenerator = IdGenerator()
