"""Session compaction — summarise a long conversation to free context-window space.

Called automatically by the worker when a session's last recorded tokens_in
exceeds settings.compact_threshold (default 120 000).

Also handles the manual '__SYSTEM_COMPACT__' queue message when the user
clicks the Compact button in the UI.

Uses the configured model (Opus) for quality; runs once per compaction so
the cost is negligible compared to what it saves.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

import anthropic

import settings as _s
import memory

logger = logging.getLogger(__name__)


def _build_client() -> anthropic.Anthropic:
    endpoint = _s.settings.api_endpoint
    base_url = endpoint.rstrip("/")
    if base_url.endswith("/messages"):
        base_url = base_url[: -len("/messages")]
    base_url = base_url.rstrip("/")
    if base_url.endswith("/v1"):
        base_url = base_url[: -len("/v1")]
    if not base_url.endswith("/"):
        base_url += "/"
    for cls_path in [("anthropic", "AnthropicFoundry"), ("anthropic", "AnthropicAzure")]:
        try:
            mod = __import__(cls_path[0], fromlist=[cls_path[1]])
            cls = getattr(mod, cls_path[1])
            return cls(api_key=_s.settings.api_key, base_url=base_url)
        except (ImportError, AttributeError):
            continue
    return anthropic.Anthropic(api_key=_s.settings.api_key, base_url=base_url)


_client: anthropic.Anthropic | None = None


def _get_client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        _client = _build_client()
    return _client


def _last_tokens_in(session_id: str) -> int:
    """Return the tokens_in of the most recent assistant turn, or 0 if none."""
    from apex_mcp.db import db_apex
    rows = db_apex.execute_query(
        """
        SELECT tokens_in FROM CC_CONVERSION.APAG_TURNS
        WHERE session_id = :sid AND role = 'assistant'
        ORDER BY created_at DESC
        FETCH FIRST 1 ROW ONLY
        """,
        {"sid": session_id},
    )
    return int(rows[0].get("tokens_in") or 0) if rows else 0


def needs_compact(session_id: str) -> bool:
    """True when the session's last context window exceeded the configured threshold."""
    threshold = _s.settings.compact_threshold
    return threshold > 0 and _last_tokens_in(session_id) >= threshold


def compact_session(session_id: str) -> bool:
    """Summarise and replace all turns for session_id.

    Deletes all existing APAG_TURNS rows for the session and replaces them
    with a compacted user/assistant pair that contains a prose summary of the
    full conversation history. Sets APAG_SESSIONS.compacted_at.

    Returns True on success, False if there was nothing to compact or an error.
    """
    from apex_mcp.db import db_apex

    all_turns = memory.load_all_turns(session_id)
    if len(all_turns) < 4:
        logger.info("compact_session: %s has only %d turns — skipping", session_id, len(all_turns))
        return False

    turn_count = len(all_turns)
    total_tokens = _last_tokens_in(session_id)

    # Build a plain-text transcript for the summariser
    lines = []
    for t in all_turns:
        role_label = "USER" if t["role"] == "user" else "ASSISTANT"
        lines.append(f"[{role_label}]\n{t['content']}")
    transcript = "\n\n---\n\n".join(lines)

    # Fold in the per-action log of the most recent turn(s) so the summary captures
    # what the agent actually DID (tools, queries, edits) — not just the chat bubbles.
    # Critical when compaction happens mid-work: the running turn's steps are preserved.
    try:
        steps = memory.load_recent_steps(session_id, turns=1)
    except Exception:
        steps = []
    if steps:
        act_lines = []
        for s in steps:
            nm = (s.get("tool_name") or s.get("kind") or "step").strip()
            stt = s.get("result_status") or ""
            summ = (s.get("result_summary") or s.get("error_msg") or "")
            summ = summ.replace("\n", " ")[:220]
            act_lines.append(f"- {nm} [{stt}]: {summ}")
        transcript += ("\n\n---\n\n[TOOL ACTIONS IN THE MOST RECENT TURN — "
                       "what the agent was doing; preserve these]\n" + "\n".join(act_lines))

    summary_prompt = (
        "You are a conversation archiver for an Oracle APEX AI assistant. "
        "Summarise the following development conversation into a compact but "
        "complete reference document. Preserve:\n"
        "- Every decision made and the reasoning behind it\n"
        "- All findings: table names, column names, page IDs, region IDs, "
        "process names, item names, LOV names\n"
        "- The tool actions taken in the most recent turn (what was inspected, "
        "queried, generated, or changed) — see the TOOL ACTIONS section\n"
        "- Errors encountered and how they were resolved\n"
        "- Current task state: what is done, what is in progress, what is next\n"
        "- Important SQL, PL/SQL, or JavaScript snippets\n"
        "- Any warnings or constraints the user set\n\n"
        "Organise the summary with clear section headings. Be thorough — this "
        "document replaces the full conversation history.\n\n"
        "CONVERSATION:\n\n" + transcript
    )

    try:
        client = _get_client()
        resp = client.messages.create(
            model=_s.settings.model,
            max_tokens=8192,
            messages=[{"role": "user", "content": summary_prompt}],
        )
        summary_text = resp.content[0].text
    except Exception as exc:
        logger.error("compact_session: summarisation failed for %s: %s", session_id, exc)
        return False

    now = datetime.now(timezone.utc).isoformat()
    header = (
        f"[COMPACTED HISTORY — {turn_count} turns, ~{total_tokens:,} input tokens, "
        f"summarised on {now[:10]}]\n\n"
    )
    user_msg = (
        header
        + "The following is a complete summary of our conversation so far. "
        + "Please acknowledge and continue from this point.\n\n"
        + summary_text
    )
    assistant_msg = (
        "Acknowledged. I have reviewed the compacted conversation history above "
        "and am fully oriented. I am ready to continue from where we left off."
    )

    try:
        # Keep every turn for on-screen history — just flag them out of the
        # model's context. The transcript stays visible; the model will now see
        # the compact summary (inserted below) plus anything sent afterwards.
        db_apex.plsql(
            "BEGIN UPDATE CC_CONVERSION.APAG_TURNS "
            "SET in_context = 'N' WHERE session_id = :sid; END;",
            {"sid": session_id},
        )
        db_apex.plsql(
            """BEGIN
                 UPDATE CC_CONVERSION.APAG_SESSIONS
                    SET compacted_at  = :ts,
                        last_active_at = :ts
                  WHERE session_id = :sid;
               END;""",
            {"ts": now, "sid": session_id},
        )
    except Exception as exc:
        logger.error("compact_session: DB update failed for %s: %s", session_id, exc)
        return False

    # The summary pair becomes the new in-context head (in_context='Y').
    memory.save_turn(session_id, "user", user_msg, in_context="Y")
    memory.save_turn(session_id, "assistant", assistant_msg, in_context="Y")

    logger.info(
        "compact_session: %s compacted — %d turns archived for display, "
        "model context reset to summary (was ~%d input tokens)",
        session_id, turn_count, total_tokens,
    )
    return True
