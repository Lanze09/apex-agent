"""Oracle-backed session and turn persistence for Apex Agent.

Tables (on CC_CONVERSION schema, idmdev01):
  APAG_SESSIONS  — one row per chat session
  APAG_TURNS     — one row per user/assistant turn
  APAG_MEMORY    — vector-enabled long-term memory (Oracle 23ai VECTOR)

Uses apex_mcp.db for connection pooling and retry.
SELECT queries → execute_query()
DML (INSERT/UPDATE/DELETE) → plsql() wrapped in BEGIN...END
All calls synchronous — use asyncio.to_thread() in async routes.
"""
from __future__ import annotations

import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from apex_mcp.db import db_apex


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


_ATTACH_PREFIX_RE = re.compile(
    r'^(?:\[image:data:[^\]]*\]\n|\[file:[^\]]*\]\n)+',
    re.DOTALL,
)


def _strip_image_prefix(content: str) -> str:
    """Strip all leading image/file attachment markers before feeding content to the AI."""
    return _ATTACH_PREFIX_RE.sub('', content, count=1)


def _plsql(sql: str, params: dict) -> None:
    """Execute a single DML statement wrapped in an anonymous PL/SQL block."""
    db_apex.plsql(f"BEGIN\n  {sql.strip()};\nEND;", params)


# ── Sessions ─────────────────────────────────────────────────────────────────

def create_session(title: str = "New Chat", user_name: str = "") -> str:
    sid = str(uuid.uuid4())
    _plsql(
        """INSERT INTO CC_CONVERSION.APAG_SESSIONS
             (session_id, title, created_at, last_active_at, user_name)
           VALUES (:sid, :title, :now1, :now2, :uname)""",
        {"sid": sid, "title": title[:255], "now1": _now(), "now2": _now(),
         "uname": user_name[:255] if user_name else None},
    )
    return sid


def touch_session(session_id: str) -> None:
    _plsql(
        "UPDATE CC_CONVERSION.APAG_SESSIONS SET last_active_at = :now WHERE session_id = :sid",
        {"now": _now(), "sid": session_id},
    )


def set_session_title(session_id: str, title: str) -> None:
    _plsql(
        "UPDATE CC_CONVERSION.APAG_SESSIONS SET title = :title WHERE session_id = :sid",
        {"title": title[:255], "sid": session_id},
    )


def list_sessions(limit: int = 50, user_name: str = "") -> list[dict]:
    if user_name:
        return db_apex.execute_query(
            """
            SELECT session_id, title, created_at, last_active_at
            FROM CC_CONVERSION.APAG_SESSIONS
            WHERE user_name = :uname
            ORDER BY last_active_at DESC
            FETCH FIRST :lim ROWS ONLY
            """,
            {"lim": limit, "uname": user_name},
        )
    return db_apex.execute_query(
        """
        SELECT session_id, title, created_at, last_active_at
        FROM CC_CONVERSION.APAG_SESSIONS
        ORDER BY last_active_at DESC
        FETCH FIRST :lim ROWS ONLY
        """,
        {"lim": limit},
    )


def get_session(session_id: str) -> Optional[dict]:
    rows = db_apex.execute_query(
        """
        SELECT session_id, title, created_at, last_active_at
        FROM CC_CONVERSION.APAG_SESSIONS
        WHERE session_id = :sid
        """,
        {"sid": session_id},
    )
    return rows[0] if rows else None


def delete_session(session_id: str) -> None:
    _plsql(
        "DELETE FROM CC_CONVERSION.APAG_TURNS WHERE session_id = :sid",
        {"sid": session_id},
    )
    _plsql(
        "DELETE FROM CC_CONVERSION.APAG_SESSIONS WHERE session_id = :sid",
        {"sid": session_id},
    )


# ── Turns ────────────────────────────────────────────────────────────────────

_HISTORY_CAP = 40  # max turns to load for context (user+assistant)


def save_turn(session_id: str, role: str, content: str,
              tokens_in: int = 0, tokens_out: int = 0) -> None:
    _plsql(
        """INSERT INTO CC_CONVERSION.APAG_TURNS
             (turn_id, session_id, role, content, created_at, tokens_in, tokens_out)
           VALUES (:tid, :sid, :role, :content, :now, :tin, :tout)""",
        {
            "tid": str(uuid.uuid4()),
            "sid": session_id,
            "role": role,
            "content": content,
            "now": _now(),
            "tin": tokens_in,
            "tout": tokens_out,
        },
    )


def load_all_turns(session_id: str) -> list[dict]:
    """Return ALL turns for a session in ascending order (no cap — for compaction only)."""
    rows = db_apex.execute_query(
        """
        SELECT role, content FROM CC_CONVERSION.APAG_TURNS
        WHERE session_id = :sid
        ORDER BY created_at ASC
        """,
        {"sid": session_id},
    )
    return [{"role": r["role"], "content": _strip_image_prefix(r["content"])} for r in rows]


def load_turns(session_id: str) -> list[dict]:
    """Return last N turns as [{"role": ..., "content": ...}] in ascending order."""
    rows = db_apex.execute_query(
        """
        SELECT role, content FROM (
            SELECT role, content, created_at
            FROM CC_CONVERSION.APAG_TURNS
            WHERE session_id = :sid
            ORDER BY created_at DESC
            FETCH FIRST :cap ROWS ONLY
        ) ORDER BY created_at ASC
        """,
        {"sid": session_id, "cap": _HISTORY_CAP},
    )
    return [{"role": r["role"], "content": _strip_image_prefix(r["content"])} for r in rows]


# ── Token usage tracking ─────────────────────────────────────────────────────

def get_today_token_usage(user_name: str) -> int:
    """Total tokens (in+out) used by user_name today (UTC date). Returns 0 if unknown."""
    if not user_name:
        return 0
    today = datetime.now(timezone.utc).date().isoformat()
    rows = db_apex.execute_query(
        """
        SELECT NVL(SUM(NVL(t.tokens_in,0) + NVL(t.tokens_out,0)), 0) AS total
        FROM CC_CONVERSION.APAG_TURNS t
        JOIN CC_CONVERSION.APAG_SESSIONS s ON s.session_id = t.session_id
        WHERE s.user_name = :uname
          AND SUBSTR(t.created_at, 1, 10) = :today
        """,
        {"uname": user_name, "today": today},
    )
    return int(rows[0]["total"]) if rows else 0


def record_usage(user_name: str, tokens_in: int, tokens_out: int) -> None:
    """MERGE tokens_in/out into the weekly and monthly summary tables."""
    if not user_name or (tokens_in == 0 and tokens_out == 0):
        return
    now = datetime.now(timezone.utc)
    # ISO week start (Monday)
    week_start = (now.date() - timedelta(days=now.weekday())).isoformat()
    month_key = now.strftime("%Y-%m")
    now_str = now.isoformat()
    try:
        db_apex.plsql(
            """
            BEGIN
              MERGE INTO CC_CONVERSION.APAG_WEEKLY_USAGE w
              USING DUAL
              ON (w.week_start = :wk AND w.user_name = :u)
              WHEN MATCHED THEN UPDATE SET
                total_in   = w.total_in   + :ti,
                total_out  = w.total_out  + :tot,
                turn_count = w.turn_count + 1,
                updated_at = :ts
              WHEN NOT MATCHED THEN INSERT
                (week_start, user_name, total_in, total_out, turn_count, updated_at)
                VALUES (:wk, :u, :ti, :tot, 1, :ts);

              MERGE INTO CC_CONVERSION.APAG_MONTHLY_USAGE m
              USING DUAL
              ON (m.month_key = :mk AND m.user_name = :u)
              WHEN MATCHED THEN UPDATE SET
                total_in   = m.total_in   + :ti,
                total_out  = m.total_out  + :tot,
                turn_count = m.turn_count + 1,
                updated_at = :ts
              WHEN NOT MATCHED THEN INSERT
                (month_key, user_name, total_in, total_out, turn_count, updated_at)
                VALUES (:mk, :u, :ti, :tot, 1, :ts);

              COMMIT;
            END;
            """,
            {"wk": week_start, "mk": month_key, "u": user_name,
             "ti": tokens_in, "tot": tokens_out, "ts": now_str},
        )
    except Exception:  # noqa: BLE001 — usage tracking is non-critical
        pass


# ── Long-term memory (vector-ready) ──────────────────────────────────────────

def save_memory(session_id: str, content: str, tags: str = "") -> str:
    mid = str(uuid.uuid4())
    _plsql(
        """INSERT INTO CC_CONVERSION.APAG_MEMORY
             (memory_id, session_id, content, tags, created_at)
           VALUES (:mid, :sid, :content, :tags, :now)""",
        {"mid": mid, "sid": session_id, "content": content, "tags": tags, "now": _now()},
    )
    return mid


def search_memory(query: str, limit: int = 5) -> list[dict]:
    """Keyword search on memory content. Vector search reserved for future."""
    rows = db_apex.execute_query(
        """
        SELECT memory_id, session_id, content, tags, created_at
        FROM CC_CONVERSION.APAG_MEMORY
        WHERE UPPER(content) LIKE UPPER(:q)
        ORDER BY created_at DESC
        FETCH FIRST :lim ROWS ONLY
        """,
        {"q": f"%{query}%", "lim": limit},
    )
    return list(rows)
