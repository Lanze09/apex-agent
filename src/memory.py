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


_TM_SEP = "\x1f"  # separates an assistant turn's text from its persisted tool-marks JSON


def _strip_marks(content: str) -> str:
    """Drop the trailing tool-marks sentinel (kept in the DB so the browser can re-render
    tool chips on reload) so the model never sees it."""
    return content.split(_TM_SEP, 1)[0] if content and _TM_SEP in content else content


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

_HISTORY_CAP = 200  # max IN-CONTEXT turns to load for the model (raised to match the ~1M window;
                    # token-based auto-compaction is the real ceiling — this just bounds row count)


def save_turn(session_id: str, role: str, content: str,
              tokens_in: int = 0, tokens_out: int = 0,
              in_context: str = "Y") -> None:
    """Persist a turn. in_context='Y' means it feeds the model's context window;
    'N' means it is kept for on-screen history only (set on pre-compaction turns
    so the transcript stays visible while the model sees just the summary)."""
    _plsql(
        """INSERT INTO CC_CONVERSION.APAG_TURNS
             (turn_id, session_id, role, content, created_at, tokens_in, tokens_out, in_context)
           VALUES (:tid, :sid, :role, :content, :now, :tin, :tout, :inctx)""",
        {
            "tid": str(uuid.uuid4()),
            "sid": session_id,
            "role": role,
            "content": content,
            "now": _now(),
            "tin": tokens_in,
            "tout": tokens_out,
            "inctx": "Y" if in_context != "N" else "N",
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
    return [{"role": r["role"], "content": _strip_image_prefix(_strip_marks(r["content"]))} for r in rows]


def load_turns(session_id: str) -> list[dict]:
    """Return the last N IN-CONTEXT turns for the MODEL, ascending.

    Only turns with in_context='Y' are sent to the model — after a compaction the
    pre-compaction turns are flagged 'N' (kept for display, hidden from the model),
    so the model sees the compact summary plus everything since, not the full
    history. Use load_display_turns for what the screen should show."""
    rows = db_apex.execute_query(
        """
        SELECT role, content FROM (
            SELECT role, content, created_at
            FROM CC_CONVERSION.APAG_TURNS
            WHERE session_id = :sid AND in_context = 'Y'
            ORDER BY created_at DESC
            FETCH FIRST :cap ROWS ONLY
        ) ORDER BY created_at ASC
        """,
        {"sid": session_id, "cap": _HISTORY_CAP},
    )
    return [{"role": r["role"], "content": _strip_image_prefix(_strip_marks(r["content"]))} for r in rows]


def load_display_turns(session_id: str) -> list[dict]:
    """Return ALL turns for on-screen display, ascending — including pre-compaction
    turns (in_context='N'). Compaction never removes bubbles from the transcript;
    it only flags older turns out of the model's context. Each row carries its
    in_context flag so the UI can draw a 'context compacted' divider at the boundary."""
    rows = db_apex.execute_query(
        """
        SELECT role, content, in_context FROM CC_CONVERSION.APAG_TURNS
        WHERE session_id = :sid
        ORDER BY created_at ASC
        """,
        {"sid": session_id},
    )
    return [
        {"role": r["role"], "content": _strip_image_prefix(_strip_marks(r["content"])),
         "in_context": (r.get("in_context") or "Y")}
        for r in rows
    ]


# ── Turn action-log + checkpoint (checkpoint / resume / forensics) ────────────
# APAG_TURN_STEP     : append-only, one row per round — the "what the agent did" log.
# APAG_TURN_CHECKPOINT: one row per turn — the resumable messages[] at the last
#                       clean tool-round boundary. Retention: last N turns/session
#                       (prune_turn_logs); ON DELETE CASCADE clears rows when a
#                       session is deleted. See docs/DESIGN_turn_checkpoint_resume.md.

def save_step(request_id: str, session_id: str, round_no: int, kind: str,
              tool_name: Optional[str] = None, tool_input: Optional[str] = None,
              result_status: Optional[str] = None, result_summary: Optional[str] = None,
              started_at: Optional[str] = None, ended_at: Optional[str] = None,
              error_msg: Optional[str] = None) -> None:
    """Append one action-log row (an LLM step or a tool call)."""
    _plsql(
        """INSERT INTO CC_CONVERSION.APAG_TURN_STEP
             (step_id, request_id, session_id, round_no, kind, tool_name,
              tool_input, result_status, result_summary, started_at, ended_at, error_msg)
           VALUES (:id,:rid,:sid,:rn,:k,:tn,:ti,:rs,:sm,:st,:en,:err)""",
        {"id": str(uuid.uuid4()), "rid": request_id, "sid": session_id, "rn": round_no,
         "k": kind, "tn": (tool_name or None),
         "ti": (tool_input[:8000] if tool_input else None),
         "rs": (result_status or None),
         "sm": (result_summary[:8000] if result_summary else None),
         "st": started_at or _now(), "en": ended_at,
         "err": (error_msg[:2000] if error_msg else None)},
    )


def save_checkpoint(request_id: str, session_id: str, round_no: int,
                    messages_json: str, accumulated_text: str = "",
                    tokens_in: int = 0, tokens_out: int = 0,
                    status: str = "OPEN") -> None:
    """Upsert the single resumable-state row for a turn."""
    now = _now()
    db_apex.plsql(
        """BEGIN
             UPDATE CC_CONVERSION.APAG_TURN_CHECKPOINT
                SET round_no=:rn, messages_json=:mj, accumulated_text=:atx,
                    tokens_in=:tin, tokens_out=:tout, status=:stt, updated_at=:now
              WHERE request_id=:rid;
             IF SQL%ROWCOUNT = 0 THEN
               INSERT INTO CC_CONVERSION.APAG_TURN_CHECKPOINT
                 (request_id, session_id, round_no, messages_json, accumulated_text,
                  tokens_in, tokens_out, status, auto_resumed, created_at, updated_at)
               VALUES (:rid,:sid,:rn,:mj,:atx,:tin,:tout,:stt,'N',:now,:now);
             END IF;
           END;""",
        {"rid": request_id, "sid": session_id, "rn": round_no, "mj": messages_json,
         "atx": (accumulated_text or None), "tin": tokens_in, "tout": tokens_out,
         "stt": status, "now": now},
    )


def set_checkpoint_status(request_id: str, status: str,
                          auto_resumed: Optional[str] = None) -> None:
    if auto_resumed is None:
        _plsql("UPDATE CC_CONVERSION.APAG_TURN_CHECKPOINT SET status=:stt, updated_at=:now "
               "WHERE request_id=:rid", {"stt": status, "now": _now(), "rid": request_id})
    else:
        _plsql("UPDATE CC_CONVERSION.APAG_TURN_CHECKPOINT SET status=:stt, auto_resumed=:ar, "
               "updated_at=:now WHERE request_id=:rid",
               {"stt": status, "ar": auto_resumed, "now": _now(), "rid": request_id})


def load_checkpoint(request_id: str) -> Optional[dict]:
    """Return the resumable checkpoint for a turn, or None."""
    rows = db_apex.execute_query(
        """SELECT request_id, session_id, round_no, messages_json, accumulated_text,
                  tokens_in, tokens_out, status, auto_resumed
             FROM CC_CONVERSION.APAG_TURN_CHECKPOINT WHERE request_id=:rid""",
        {"rid": request_id},
    )
    if not rows:
        return None
    r = rows[0]
    return {
        "request_id": r["request_id"], "session_id": r["session_id"],
        "round_no": int(r.get("round_no") or 0),
        "messages_json": r.get("messages_json") or "[]",
        "accumulated_text": r.get("accumulated_text") or "",
        "tokens_in": int(r.get("tokens_in") or 0),
        "tokens_out": int(r.get("tokens_out") or 0),
        "status": r.get("status") or "OPEN",
        "auto_resumed": r.get("auto_resumed") or "N",
    }


def clear_checkpoint(request_id: str) -> None:
    """Remove the checkpoint once its turn has succeeded (resume no longer needed)."""
    _plsql("DELETE FROM CC_CONVERSION.APAG_TURN_CHECKPOINT WHERE request_id=:rid",
           {"rid": str(request_id)})


def latest_resumable_ckpt(session_id: str) -> Optional[dict]:
    """The session's most-recent RESUMABLE checkpoint (a turn that failed and can resume).
    Used to make the Retry button continue where it left off: if the user re-sends the same
    message, the worker matches it to this checkpoint and resumes instead of starting over."""
    rows = db_apex.execute_query(
        """SELECT request_id, session_id, round_no, messages_json, accumulated_text,
                  tokens_in, tokens_out, status, auto_resumed
             FROM CC_CONVERSION.APAG_TURN_CHECKPOINT
            WHERE session_id = :sid AND status = 'RESUMABLE' AND round_no > 0
            ORDER BY updated_at DESC FETCH FIRST 1 ROWS ONLY""",
        {"sid": session_id},
    )
    if not rows:
        return None
    r = rows[0]
    return {
        "request_id": r["request_id"], "session_id": r["session_id"],
        "round_no": int(r.get("round_no") or 0),
        "messages_json": r.get("messages_json") or "[]",
        "accumulated_text": r.get("accumulated_text") or "",
        "tokens_in": int(r.get("tokens_in") or 0),
        "tokens_out": int(r.get("tokens_out") or 0),
        "status": r.get("status") or "OPEN",
        "auto_resumed": r.get("auto_resumed") or "N",
    }


def load_steps(request_id: str) -> list[dict]:
    """Return the action-log rows for a turn, in order (for the forensic report / error detail)."""
    return db_apex.execute_query(
        """SELECT round_no, kind, tool_name, result_status, result_summary,
                  error_msg, started_at, ended_at
             FROM CC_CONVERSION.APAG_TURN_STEP WHERE request_id=:rid
            ORDER BY round_no, started_at""",
        {"rid": request_id},
    )


def load_recent_steps(session_id: str, turns: int = 1) -> list[dict]:
    """Return the action-log rows for the most recent `turns` turns of a session,
    in order — so compaction can summarise what the agent actually DID, not just
    the visible chat bubbles."""
    return db_apex.execute_query(
        """SELECT request_id, round_no, kind, tool_name, result_status,
                  result_summary, error_msg, started_at
             FROM CC_CONVERSION.APAG_TURN_STEP
            WHERE session_id = :sid AND request_id IN (
              SELECT request_id FROM (
                SELECT request_id, ROW_NUMBER() OVER (ORDER BY mx DESC) rn FROM (
                  SELECT request_id, MAX(started_at) mx
                    FROM CC_CONVERSION.APAG_TURN_STEP WHERE session_id = :sid
                   GROUP BY request_id))
              WHERE rn <= :t)
            ORDER BY started_at""",
        {"sid": session_id, "t": turns},
    )


def prune_turn_logs(session_id: str, keep: int = 3) -> None:
    """Keep only the last `keep` turns' log/checkpoint rows per session; delete older."""
    db_apex.plsql(
        """BEGIN
             FOR t IN (
               SELECT request_id FROM (
                 SELECT request_id, ROW_NUMBER() OVER (ORDER BY mx DESC) rn FROM (
                   SELECT request_id, MAX(started_at) mx
                     FROM CC_CONVERSION.APAG_TURN_STEP WHERE session_id=:sid
                    GROUP BY request_id))
               WHERE rn > :keep) LOOP
               DELETE FROM CC_CONVERSION.APAG_TURN_STEP       WHERE request_id=t.request_id;
               DELETE FROM CC_CONVERSION.APAG_TURN_CHECKPOINT WHERE request_id=t.request_id;
             END LOOP;
           END;""",
        {"sid": session_id, "keep": keep},
    )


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
