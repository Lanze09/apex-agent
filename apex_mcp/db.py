"""Oracle APEX database wrapper — pool-backed with transient-error retry + batch mode.

Public surface (used by tools.py):
* ``db_apex.execute_query(sql, params)`` — SELECT → list[dict] (lowercase keys, CLOBs read)
* ``db_apex.execute_plsql_clob(body, params)`` — PL/SQL anonymous block returning a CLOB via :out_clob
* ``db_apex.test_connection()`` — quick health check returning version/user/timestamp

New methods added alongside the above:
* ``execute_safe(sql, params, timeout_sec, max_rows)`` — SELECT with per-call timeout and row cap
* ``plsql(body, params)`` — PL/SQL block, honours dry-run and batch modes
* ``begin_batch() / commit_batch(rollback_on_error) / rollback_batch()`` — transactional grouping
* ``column_exists(view, col) / safe_col(view, col, fallback) / clear_col_cache()`` — version-safe column access
* ``health_metrics()`` — diagnostic snapshot of connection + pool state
"""
from __future__ import annotations

import logging
import os
import re
import threading
import time
from typing import Optional

import oracledb
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

# The pool authenticates as DB_APEX_USER (an ADB admin), but the APEX workspace,
# all application data (IDM app 1000, DQA, …) and this project's own APAG_*
# backing tables live in the *workspace* schema below — NOT in the admin schema.
# Pin it as the session default so unqualified object references in ad-hoc
# queries resolve against the workspace schema instead of the admin schema.
# Internal SQL is already explicitly CC_CONVERSION.-qualified and is unaffected.
_APP_SCHEMA = (os.getenv("DB_APP_SCHEMA", "CC_CONVERSION") or "").strip()
# Identifier guard — CURRENT_SCHEMA takes no bind variable, so the name is
# concatenated; only accept a plain Oracle identifier so a stray env value can
# never inject SQL.
_SCHEMA_OK = bool(re.match(r"^[A-Za-z][A-Za-z0-9_$#]*$", _APP_SCHEMA))


def _init_session(connection, requested_tag):
    """Pool session_callback — pin CURRENT_SCHEMA to the workspace schema.

    Runs on every connection acquire (cheap, idempotent single ALTER SESSION).
    Guarded so a bad/empty schema name can never break connection handout.
    """
    if not (_APP_SCHEMA and _SCHEMA_OK):
        return
    try:
        with connection.cursor() as cur:
            cur.execute("ALTER SESSION SET CURRENT_SCHEMA = " + _APP_SCHEMA)
    except Exception as e:  # never let a schema-pin failure break acquire
        logger.warning("CURRENT_SCHEMA pin to %s failed: %s", _APP_SCHEMA, e)


# Oracle error codes classified as transient connection failures that are safe
# to retry after re-establishing the connection. DPY-6005 (python-oracledb's
# "cannot connect to database ... timed out") typically wraps one of these.
#
# Last updated: 2026-04-28 — added 12506 (listener rejected on ACL/stopped
# instance — fires when Autonomous DB is idle-stopped and waking up) and
# 12537 (connection closed during wake). Also added DPY-6005 recognition so
# the python-oracledb thin-client wrapper itself is treated as retryable.
_TRANSIENT_ORA_CODES = frozenset({
    "03113",  # end-of-file on communication channel
    "03114",  # not connected to ORACLE
    "03135",  # connection lost contact
    "12170",  # TNS:connect timeout occurred
    "12506",  # TNS:listener rejected connection (ACL / stopped ADB instance)
    "12514",  # TNS:listener does not know of service
    "12528",  # TNS:listener: all appropriate instances are blocking
    "12537",  # TNS:connection closed
    "12541",  # TNS:no listener
    "12543",  # TNS:destination host unreachable
    "25408",  # cannot safely replay call
    "01033",  # ORACLE initialization or shutdown in progress
    "01089",  # immediate shutdown or close in progress
})

# python-oracledb thin-client error codes that wrap the ORA codes above.
# DPY-6005 is the umbrella "cannot connect to database" error; DPY-4011 and
# DPY-1001 fire on dropped/closed connections during ADB wake-up.
_TRANSIENT_DPY_CODES = frozenset({"DPY-6005", "DPY-4011", "DPY-1001"})


def _is_transient(exc: Exception) -> bool:
    """Return True if the error message references a known transient code.

    Recognizes both ORA-XXXXX (Oracle server side) and DPY-XXXX
    (python-oracledb thin-client side). Cold-start of an Autonomous DB
    typically surfaces as DPY-6005 wrapping ORA-12506; we treat both as
    transient so the existing retry loop rides through the wake-up.
    """
    msg = str(exc)
    if any(f"ORA-{code}" in msg for code in _TRANSIENT_ORA_CODES):
        return True
    return any(dpy in msg for dpy in _TRANSIENT_DPY_CODES)


def _normalize_row(row):
    """Read CLOBs/LOBs to strings so the MCP can serialize them to JSON."""
    out = []
    for v in row:
        if hasattr(v, "read") and callable(v.read):
            try:
                out.append(v.read())
                continue
            except Exception:
                pass
        out.append(v)
    return out


class Database:
    """Pool-backed APEX database wrapper with retry + batch + column cache.

    Thread-safety: ``_conn_lock`` guards acquire/release of ``self.connection``.
    Batch mode acquires the connection for the duration of the batch to keep
    all queued statements on a single session (required for a consistent
    ROLLBACK).
    """

    # Column cache is class-level so it persists across instances / reconnects
    _col_cache: dict[str, set[str]] = {}
    _col_cache_lock: threading.Lock = threading.Lock()

    def __init__(self):
        self.connection: Optional[oracledb.Connection] = None
        self.pool: Optional[oracledb.ConnectionPool] = None
        # Last updated: 2026-04-28 — bumped from (3, 1s) to (8, 2s base) so
        # the connect-retry loop survives an Autonomous DB cold-start (which
        # typically takes 30–90s to wake from idle-stopped). Combined with
        # exponential backoff in connect(), max wait is ~2+4+8+16+32+60+60+60
        # ≈ 4 minutes — long enough for ADB to spin back up.
        self.max_retries = 8
        self.retry_delay = 2
        self._conn_lock = threading.RLock()

        # Batch-mode state. dry_run takes precedence over batch_mode in plsql().
        self.dry_run: bool = False
        self._dry_run_log: list[str] = []
        self.batch_mode: bool = False
        self._batch_queue: list[tuple[str, Optional[dict]]] = []

    # ── Pool + connection management ─────────────────────────────────────────

    def _init_pool(self):
        if self.pool:
            return
        try:
            self.pool = oracledb.create_pool(
                user=os.getenv("DB_APEX_USER"),
                password=os.getenv("DB_APEX_PASS"),
                dsn=os.getenv("DB_APEX_DSN"),
                config_dir=os.getenv("DB_APEX_WALLET_LOC"),
                wallet_location=os.getenv("DB_APEX_WALLET_LOC"),
                wallet_password=os.getenv("DB_APEX_WALLET_PASS"),
                min=1,
                max=5,
                increment=1,
                getmode=oracledb.POOL_GETMODE_WAIT,
                wait_timeout=10000,
                max_lifetime_session=1800,
                ping_interval=60,
                session_callback=_init_session,
            )
            logger.info(
                "APEX Database connection pool initialized (CURRENT_SCHEMA=%s)",
                _APP_SCHEMA if _SCHEMA_OK else "<admin default>",
            )
        except Exception as e:
            logger.error(f"Failed to initialize APEX connection pool: {e}")
            raise

    def connect(self):
        """Acquire a pooled connection, reinitialising the pool on transient failure.

        Last updated: 2026-04-28 — added exponential backoff capped at 60s per
        attempt (was a flat retry_delay). With max_retries=8 and base=2, the
        sleep schedule is 2,4,8,16,32,60,60 (≈3 min total) — enough for an
        Autonomous DB to come back from idle-stopped without giving up.
        Also catches the broader `oracledb.Error` umbrella (DPY-* errors are
        not always DatabaseError instances).
        """
        last_exc: Optional[Exception] = None
        for attempt in range(self.max_retries):
            try:
                if not self.pool:
                    self._init_pool()
                with self._conn_lock:
                    if not self.connection or not self._is_connection_alive():
                        if self.connection:
                            try:
                                self.connection.close()
                            except Exception as e:
                                logger.warning(f"Error closing stale connection: {e}")
                        self.connection = self.pool.acquire()
                return
            except oracledb.Error as e:
                last_exc = e
                transient = _is_transient(e)
                logger.warning(
                    f"APEX connect attempt {attempt + 1}/{self.max_retries} failed "
                    f"({'transient' if transient else 'non-transient'}): {e}"
                )
                if attempt == self.max_retries - 1 or not transient:
                    raise
                # Exponential backoff capped at 60s per attempt.
                delay = min(self.retry_delay * (2 ** attempt), 60)
                logger.info(f"Retrying in {delay}s (ADB may be cold-starting)")
                time.sleep(delay)
                # Tear down the pool so the next attempt rebuilds it from scratch
                try:
                    if self.pool:
                        self.pool.close()
                except Exception:
                    pass
                self.pool = None
        if last_exc is not None:
            raise last_exc  # pragma: no cover

    def _is_connection_alive(self) -> bool:
        try:
            if self.connection:
                with self.connection.cursor() as cursor:
                    cursor.execute("SELECT 1 FROM DUAL")
                    return True
            return False
        except Exception:
            return False

    def close(self):
        """Release the current connection back to the pool."""
        with self._conn_lock:
            if self.connection:
                try:
                    self.pool.release(self.connection)
                except Exception as e:
                    logger.warning(f"Error releasing APEX connection: {e}")
                finally:
                    self.connection = None

    def is_connected(self) -> bool:
        """Return True iff we currently hold a live pooled connection."""
        with self._conn_lock:
            return self.connection is not None and self._is_connection_alive()

    # ── Read path ────────────────────────────────────────────────────────────

    def execute_query(self, query: str, params: Optional[dict] = None) -> list[dict]:
        """Execute a SELECT, returning list[dict] with lowercase keys and CLOBs read.

        Retries only on transient Oracle errors (see ``_TRANSIENT_ORA_CODES``).
        """
        last_exc: Optional[Exception] = None
        for attempt in range(self.max_retries):
            try:
                self.connect()
                with self.connection.cursor() as cursor:
                    cursor.execute(query, params or {})
                    columns = [c[0].lower() for c in cursor.description]
                    rows = cursor.fetchall()
                    return [dict(zip(columns, _normalize_row(row))) for row in rows]
            except oracledb.DatabaseError as e:
                last_exc = e
                transient = _is_transient(e)
                logger.error(
                    f"APEX DB error on attempt {attempt + 1} "
                    f"({'transient, retrying' if transient else 'non-transient, raising'}): {e}"
                )
                if attempt == self.max_retries - 1 or not transient:
                    raise
                time.sleep(self.retry_delay)
                try:
                    self.close()
                except Exception:
                    pass
        if last_exc is not None:
            raise last_exc  # pragma: no cover

    def execute_safe(
        self,
        query: str,
        params: Optional[dict] = None,
        timeout_sec: int = 30,
        max_rows: int = 10000,
    ) -> list[dict]:
        """Run a SELECT with a per-call timeout and hard row cap.

        Preferred over ``execute_query`` for user-facing queries where a runaway
        query or an accidental unbounded result set could wedge the daemon.
        Logs a warning (and truncates) if the result exceeds ``max_rows``.
        """
        last_exc: Optional[Exception] = None
        for attempt in range(self.max_retries):
            try:
                self.connect()
                with self.connection.cursor() as cursor:
                    cursor.callTimeout = timeout_sec * 1000
                    try:
                        cursor.execute(query, params or {})
                        columns = [c[0].lower() for c in cursor.description]
                        rows = cursor.fetchmany(max_rows)
                        result = [dict(zip(columns, _normalize_row(row))) for row in rows]
                        if cursor.fetchone() is not None:
                            logger.warning(
                                f"execute_safe: query exceeded max_rows={max_rows}, result truncated"
                            )
                        return result
                    finally:
                        cursor.callTimeout = 0
            except oracledb.DatabaseError as e:
                last_exc = e
                if _is_transient(e) and attempt < self.max_retries - 1:
                    logger.warning(f"execute_safe transient error on attempt {attempt + 1}: {e}")
                    time.sleep(self.retry_delay)
                    try:
                        self.close()
                    except Exception:
                        pass
                    continue
                raise
        if last_exc is not None:
            raise last_exc  # pragma: no cover

    # ── Write path (PL/SQL) ──────────────────────────────────────────────────

    def plsql(self, body: str, params: Optional[dict] = None) -> None:
        """Execute a PL/SQL anonymous block and commit.

        Mode precedence:
        * ``dry_run=True`` → append to ``_dry_run_log``, do not execute
        * ``batch_mode=True`` → append to ``_batch_queue``, do not execute
        * otherwise → execute + commit immediately with transient-error retry
        """
        if self.dry_run:
            self._dry_run_log.append(body)
            return
        if self.batch_mode:
            self._batch_queue.append((body, params))
            return

        last_exc: Optional[Exception] = None
        for attempt in range(self.max_retries):
            try:
                self.connect()
                with self.connection.cursor() as cursor:
                    cursor.execute(body, params or {})
                self.connection.commit()
                return
            except oracledb.DatabaseError as e:
                last_exc = e
                if _is_transient(e) and attempt < self.max_retries - 1:
                    logger.warning(f"plsql transient error on attempt {attempt + 1}: {e}")
                    time.sleep(self.retry_delay)
                    try:
                        self.close()
                    except Exception:
                        pass
                    continue
                raise
        if last_exc is not None:
            raise last_exc  # pragma: no cover

    def execute_plsql_clob(self, plsql_block: str, params: Optional[dict] = None):
        """Execute a PL/SQL block returning a CLOB via bind ``:out_clob`` and read its value."""
        self.connect()
        with self.connection.cursor() as cursor:
            out_clob = cursor.var(oracledb.DB_TYPE_CLOB)
            bind = {"out_clob": out_clob}
            if params:
                bind.update(params)
            cursor.execute(plsql_block, bind)
            clob = out_clob.getvalue()
            return clob.read() if clob else None

    # ── Dry-run mode ─────────────────────────────────────────────────────────

    def enable_dry_run(self) -> None:
        """Turn on dry-run: plsql() calls are logged but not executed."""
        self.dry_run = True
        self._dry_run_log = []

    def disable_dry_run(self) -> None:
        """Return to normal execution."""
        self.dry_run = False

    def get_dry_run_log(self) -> list[str]:
        """Return a copy of the PL/SQL blocks collected while dry-run was active."""
        return list(self._dry_run_log)

    # ── Batch mode ───────────────────────────────────────────────────────────

    def begin_batch(self) -> None:
        """Start batch mode: subsequent plsql() calls are queued instead of executed.

        ``dry_run`` still takes precedence — if it is active, plsql() goes to
        ``_dry_run_log`` rather than ``_batch_queue``.
        """
        self.batch_mode = True
        self._batch_queue = []

    def commit_batch(self, rollback_on_error: bool = True) -> list[str]:
        """Execute all queued PL/SQL blocks on a single connection and commit once.

        Per-statement errors are captured in the returned log but do not abort
        the remaining queue. When any statement fails:
        * ``rollback_on_error=True`` (default): ROLLBACK + "ROLLBACK: ..." log line
        * ``rollback_on_error=False``: COMMIT + "COMMIT: partial commit..." log line
        """
        self.batch_mode = False
        queue = self._batch_queue
        self._batch_queue = []
        logger.info(f"Committing batch of {len(queue)} statements")
        if not queue:
            return []

        log: list[str] = []
        had_error = False
        self.connect()
        with self.connection.cursor() as cursor:
            for body, params in queue:
                try:
                    cursor.execute(body, params or {})
                    log.append(f"OK: {body[:60]}...")
                except Exception as e:
                    logger.error(f"Batch statement error: {e}")
                    log.append(f"ERR: {e} — {body[:60]}...")
                    had_error = True

        if had_error and rollback_on_error:
            self.connection.rollback()
            log.append("ROLLBACK: errors occurred, all changes rolled back.")
            logger.warning("Batch rolled back due to errors")
        else:
            self.connection.commit()
            if had_error:
                log.append("COMMIT: partial commit despite errors (rollback_on_error=False).")
        return log

    def rollback_batch(self) -> None:
        """Discard all queued batch operations without executing them."""
        self.batch_mode = False
        self._batch_queue = []

    # ── Column cache ─────────────────────────────────────────────────────────

    def column_exists(self, view_name: str, column_name: str) -> bool:
        """Return True if ``column_name`` exists on ``view_name`` (case-insensitive, cached).

        Fail-open: if the lookup itself fails (e.g. privilege error), returns True
        so we don't accidentally gate a correct query behind a cache miss.
        """
        vn = view_name.upper()
        cn = column_name.upper()
        with self._col_cache_lock:
            cached = self._col_cache.get(vn)
        if cached is None:
            try:
                rows = self.execute_query(
                    "SELECT column_name FROM all_tab_columns WHERE table_name = :v ORDER BY column_id",
                    {"v": vn},
                )
                cached = {r["column_name"].upper() for r in rows if r.get("column_name")}
                with self._col_cache_lock:
                    self._col_cache[vn] = cached
            except Exception:
                return True  # fail open
        return cn in cached

    def safe_col(self, view_name: str, column_name: str, fallback: str = "NULL") -> str:
        """Return ``column_name`` if it exists on ``view_name``, else ``fallback``.

        Intended for SELECT lists that need to degrade gracefully across APEX
        versions where a column may have been added, removed, or renamed.
        """
        return column_name if self.column_exists(view_name, column_name) else fallback

    def clear_col_cache(self) -> None:
        """Drop the column cache (call after an APEX upgrade)."""
        with self._col_cache_lock:
            self._col_cache.clear()

    # ── Health ───────────────────────────────────────────────────────────────

    def test_connection(self) -> dict:
        """Quick connectivity check. Returns version, user, server timestamp."""
        try:
            self.connect()
            with self.connection.cursor() as cursor:
                cursor.execute("SELECT banner FROM v$version WHERE banner LIKE 'Oracle%'")
                version = cursor.fetchone()
                cursor.execute("SELECT USER FROM DUAL")
                user = cursor.fetchone()
                cursor.execute("SELECT SYSTIMESTAMP FROM DUAL")
                ts = cursor.fetchone()
                return {
                    "success": True,
                    "version": version[0] if version else None,
                    "user": user[0] if user else None,
                    "timestamp": str(ts[0]) if ts else None,
                }
        except Exception as e:
            return {"success": False, "error": str(e)}

    def health_metrics(self) -> dict:
        """Diagnostic snapshot: connection state + batch/dry-run flags + cache sizes."""
        metrics = {
            "connected": self.is_connected(),
            "dry_run": self.dry_run,
            "batch_mode": self.batch_mode,
            "batch_queue_size": len(self._batch_queue),
            "dry_run_log_size": len(self._dry_run_log),
            "col_cache_size": len(self._col_cache),
            "pool_initialized": self.pool is not None,
        }
        if self.connection is not None:
            try:
                metrics["oracle_version"] = self.connection.version
            except Exception:
                pass
        return metrics

    def __del__(self):
        try:
            self.close()
            if self.pool:
                self.pool.close()
        except Exception:
            pass


db_apex = Database()
