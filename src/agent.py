"""Apex Agent — agentic Claude loop with streaming and tool dispatch.

Runs the standard Claude tool-use loop:
  1. Build messages from session history + new user turn.
  2. Call Claude (streaming for text, non-streaming for tool rounds).
  3. Yield SSE-formatted events to the caller.
  4. When tool_use blocks arrive, dispatch them, add results, loop.
  5. On end_turn, persist the assistant turn and close the stream.
"""
from __future__ import annotations

import asyncio
import datetime
import json
import logging
from typing import AsyncGenerator

import anthropic

import settings as _s
from tools import TOOL_SCHEMAS, dispatch as tool_dispatch

logger = logging.getLogger(__name__)


def _ts() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _blocks_to_dicts(content) -> list[dict]:
    """Convert assistant content blocks to plain dicts for JSON serialization.

    Handles text, tool_use, and thinking blocks. Thinking blocks must be
    included when replaying the conversation in subsequent rounds — the API
    rejects a messages[] array that references a thinking block's signature
    without the block itself.
    """
    out: list[dict] = []
    for b in content:
        bt = getattr(b, "type", None)
        if bt == "text":
            out.append({"type": "text", "text": b.text})
        elif bt == "tool_use":
            out.append({"type": "tool_use", "id": b.id, "name": b.name, "input": b.input})
        elif bt == "thinking":
            out.append({"type": "thinking", "thinking": b.thinking, "signature": b.signature})
    return out


# ── Claude client ─────────────────────────────────────────────────────────────

def _build_client() -> anthropic.Anthropic:
    """Build an Anthropic client pointed at the Azure Foundry endpoint."""
    endpoint = _s.settings.api_endpoint
    # The SDK wants the base URL (without /messages); strip it if present.
    base_url = endpoint.rstrip("/")
    if base_url.endswith("/messages"):
        base_url = base_url[: -len("/messages")]
    # The Anthropic SDK appends "/v1/messages" itself; strip a trailing "/v1"
    # so we don't end up calling ".../anthropic/v1/v1/messages" (404).
    base_url = base_url.rstrip("/")
    if base_url.endswith("/v1"):
        base_url = base_url[: -len("/v1")]
    if not base_url.endswith("/"):
        base_url += "/"

    # Try Foundry/Azure subclasses first (some SDK versions expose them),
    # fall back to plain Anthropic with a custom base_url.
    for cls_path in [
        ("anthropic", "AnthropicFoundry"),
        ("anthropic", "AnthropicAzure"),
    ]:
        try:
            mod = __import__(cls_path[0], fromlist=[cls_path[1]])
            cls = getattr(mod, cls_path[1])
            logger.info("apex-agent: using %s.%s", *cls_path)
            # max_retries: ride out transient 429s / 5xx with the SDK's exponential
            # backoff (honours Retry-After) instead of failing the turn. Raised from
            # the default 2 so brief Azure Foundry rate-limit blips self-heal.
            return cls(api_key=_s.settings.api_key, base_url=base_url, max_retries=4)
        except (ImportError, AttributeError):
            continue

    logger.info("apex-agent: using anthropic.Anthropic with custom base_url")
    return anthropic.Anthropic(api_key=_s.settings.api_key, base_url=base_url, max_retries=4)


_client: anthropic.Anthropic | None = None


def _get_client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        _client = _build_client()
    return _client


# ── SSE helpers ───────────────────────────────────────────────────────────────

def _sanitize(obj):
    """Recursively convert non-JSON-serializable values before any json.dumps call."""
    if isinstance(obj, dict):
        return {k: _sanitize(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_sanitize(v) for v in obj]
    if isinstance(obj, (datetime.datetime, datetime.date)):
        return obj.isoformat()
    if isinstance(obj, bytes):
        return obj.decode("utf-8", errors="replace")
    if not isinstance(obj, (str, int, float, bool, type(None))):
        return str(obj)
    return obj

def _sse(event_type: str, data: dict) -> str:
    return f"data: {json.dumps(_sanitize({'type': event_type, **data}))}\n\n"


# ── Agentic loop ──────────────────────────────────────────────────────────────

from system_prompt import SYSTEM_PROMPT
import rag as _rag


def _build_system(user_message: str) -> str:
    """Augment the base system prompt with RAG-retrieved knowledge."""
    context = _rag.retrieve(user_message)
    if not context:
        return SYSTEM_PROMPT
    return (
        SYSTEM_PROMPT
        + "\n\n## Relevant knowledge retrieved for this query\n\n"
        + context
        + "\n\n---\n"
    )


async def stream_response(
    session_id: str,
    user_message: str,
    history: list[dict],
    attachment_blocks: list[dict] | None = None,
    on_context=None,
    check_cancel=None,
    on_step=None,
    on_checkpoint=None,
    resume_messages: list[dict] | None = None,
    resume_text: str | None = None,
    resume_note: str | None = None,
    resume_round: int = 0,
) -> AsyncGenerator[str, None]:
    """Yield SSE strings for the full agentic response to user_message.

    history: list of {"role": "user"|"assistant", "content": str} (ascending)
    attachment_blocks: optional Anthropic content blocks (image/document/text)
        built from a user-uploaded file. Treated as untrusted data by the model
        (see the security rule in the system prompt).
    on_step(round_no, kind, tool_name, tool_input_json, result_status, result_summary,
        started_at, ended_at, error): sync callback per tool round → action log.
    on_checkpoint(round_no, messages_json, accumulated_text, tokens_in, tokens_out):
        sync callback at each clean tool-round boundary → resumable checkpoint.
    resume_messages/resume_text/resume_round: when set, continue an interrupted turn from
        a saved checkpoint instead of rebuilding from history (tools already run are NOT repeated).
    resume_note: short orientation text appended to the system prompt on resume.
    """
    client = _get_client()
    if resume_messages:
        messages: list[dict] = list(resume_messages)
        accumulated_text = resume_text or ""
    else:
        if attachment_blocks:
            user_content: object = [{"type": "text", "text": user_message}] + attachment_blocks
        else:
            user_content = user_message
        messages = list(history) + [{"role": "user", "content": user_content}]
        accumulated_text = ""

    input_tokens = 0
    output_tokens = 0
    round_no = resume_round

    # Build RAG-augmented system prompt once per request (cheap — sync embed)
    system_prompt = await asyncio.to_thread(_build_system, user_message)
    if session_id:
        system_prompt += (
            f"\n\n[Work-area session: session_id={session_id!r}. "
            "When using file tools (list_directory, read_file, write_file, delete_file, "
            "generate_document), this session_id is automatically scoped — you do NOT pass "
            "it as a parameter. Files land under work-area/sessions/<session_id>/ and are "
            "downloadable via the download_url returned by each tool.]"
        )
    if resume_note:
        system_prompt += "\n\n" + resume_note

    # Thinking is adaptive: the model only generates thinking tokens when it
    # determines the question warrants it. Non-streaming is required on this
    # Azure Foundry endpoint — streaming returns 0 thinking_tokens regardless
    # of the effort level. We fake-stream text back in small chunks so the
    # UI behaves identically to the streaming path.
    _effort = _s.settings.thinking_effort or "off"
    _use_thinking = _effort != "off"
    _CHUNK = 8  # chars per fake-stream chunk

    # Agentic loop — may run multiple rounds when tools are called.
    while True:
        full_text = ""
        tool_uses: list[dict] = []
        stop_reason: str = ""
        _final_content: list = []  # populated by whichever path runs

        if _use_thinking:
            # ── Non-streaming path (extended thinking) ─────────────────────
            yield _sse("thinking_start", {})
            try:
                resp = await asyncio.to_thread(
                    client.messages.create,
                    model=_s.settings.model,
                    max_tokens=_s.settings.max_tokens,
                    system=system_prompt,
                    messages=messages,
                    tools=TOOL_SCHEMAS,
                    thinking={"type": "adaptive"},
                    output_config={"effort": _effort},
                )
            except anthropic.APIError as exc:
                logger.error("Claude API error (thinking): %s", exc)
                yield _sse("error", {"message": str(exc)})
                return

            stop_reason = resp.stop_reason or ""
            input_tokens = resp.usage.input_tokens
            output_tokens = resp.usage.output_tokens
            _final_content = resp.content

            thinking_tokens = 0
            try:
                thinking_tokens = resp.usage.output_tokens_details.thinking_tokens or 0
            except AttributeError:
                pass
            if thinking_tokens:
                logger.info("thinking: effort=%s thinking_tokens=%d", _effort, thinking_tokens)

            for block in resp.content:
                if block.type == "text":
                    full_text = block.text
                    accumulated_text += block.text
                    # Fake-stream text in small chunks so the UI renders live
                    for i in range(0, len(block.text), _CHUNK):
                        yield _sse("text_delta", {"text": block.text[i:i + _CHUNK]})
                elif block.type == "tool_use":
                    tool_uses.append({"id": block.id, "name": block.name, "input": block.input})

            # Check cancel after the (potentially long) thinking call
            if check_cancel and await asyncio.to_thread(check_cancel):
                yield _sse("cancelled", {})
                return

        else:
            # ── Streaming path (no extended thinking) ──────────────────────
            try:
                with client.messages.stream(
                    model=_s.settings.model,
                    max_tokens=_s.settings.max_tokens,
                    system=system_prompt,
                    messages=messages,
                    tools=TOOL_SCHEMAS,
                ) as stream:
                    _cancelled = False
                    _cancel_ev = 0
                    for event in stream:
                        # Poll cancel_flag every 20 events so stop takes effect
                        # within ~0.5 s of the user clicking the button.
                        _cancel_ev += 1
                        if _cancel_ev % 20 == 0 and check_cancel:
                            if await asyncio.to_thread(check_cancel):
                                _cancelled = True
                                break

                        if event.type == "content_block_delta":
                            delta = event.delta
                            if hasattr(delta, "text"):
                                full_text += delta.text
                                accumulated_text += delta.text
                                yield _sse("text_delta", {"text": delta.text})

                        elif event.type == "message_delta":
                            stop_reason = getattr(event.delta, "stop_reason", "") or ""

                    if _cancelled:
                        pass
                    else:
                        final_msg = stream.get_final_message()
                        stop_reason = final_msg.stop_reason or ""
                        input_tokens = final_msg.usage.input_tokens
                        output_tokens = final_msg.usage.output_tokens
                        _final_content = final_msg.content

                        for block in final_msg.content:
                            if block.type == "tool_use":
                                tool_uses.append({
                                    "id": block.id,
                                    "name": block.name,
                                    "input": block.input,
                                })

                if _cancelled:
                    yield _sse("cancelled", {})
                    return

            except anthropic.APIError as exc:
                logger.error("Claude API error: %s", exc)
                yield _sse("error", {"message": str(exc)})
                return

        # Emit usage (both paths)
        yield _sse("usage", {"input_tokens": input_tokens, "output_tokens": output_tokens})

        if stop_reason == "tool_use" and tool_uses:
            # Dispatch tools and loop
            round_no += 1
            tool_results = []
            for tu in tool_uses:
                yield _sse("tool_start", {"name": tu["name"], "input": tu["input"]})
                # Report the app/page the agent is touching (for the UI context bar)
                if on_context:
                    inp = tu["input"] or {}
                    aid = inp.get("application_id")
                    pid = inp.get("page_id")
                    if aid is not None or pid is not None:
                        try:
                            on_context(aid, pid)
                        except Exception:  # noqa: BLE001 — context is best-effort
                            logger.debug("on_context callback failed", exc_info=True)
                _started = _ts()
                result = _sanitize(await asyncio.to_thread(
                    tool_dispatch, tu["name"], tu["input"], session_id=session_id))
                yield _sse("tool_result", {"name": tu["name"], "result": result})
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": tu["id"],
                    "content": json.dumps(result),
                })
                # Action log (best-effort): one row per tool call
                if on_step:
                    _err = None
                    if isinstance(result, dict):
                        if result.get("error"):
                            _err = str(result["error"])
                        elif result.get("ok") is False:
                            _err = str(result.get("error") or "failed")
                    try:
                        await asyncio.to_thread(
                            on_step, round_no, "tool", tu["name"],
                            json.dumps(tu["input"])[:8000],
                            ("error" if _err else "ok"),
                            json.dumps(result)[:8000], _started, _ts(), _err)
                    except Exception:
                        logger.debug("on_step callback failed", exc_info=True)

            # Append assistant turn (with thinking blocks if any) + tool results
            messages.append({"role": "assistant", "content": _blocks_to_dicts(_final_content)})
            messages.append({"role": "user", "content": tool_results})

            # Checkpoint at this clean boundary (best-effort): the turn can resume from here
            if on_checkpoint:
                try:
                    await asyncio.to_thread(
                        on_checkpoint, round_no, json.dumps(messages),
                        accumulated_text, input_tokens, output_tokens)
                except Exception:
                    logger.debug("on_checkpoint callback failed", exc_info=True)

            # Check for cancellation between tool rounds
            if check_cancel:
                is_cancelled = await asyncio.to_thread(check_cancel)
                if is_cancelled:
                    yield _sse("cancelled", {})
                    break

            # Continue loop
            full_text = ""
            tool_uses = []

        else:
            # end_turn or max_tokens — we're done
            break

    yield _sse("done", {"session_id": session_id})

    # Return accumulated text and token counts for the caller to persist
    # (caller accesses these via the generator's close() or a side channel)
    # We store them on a module-level variable keyed by session for simplicity.
    _last_run[session_id] = {
        "text": accumulated_text,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
    }


# Side-channel for the route to pick up final stats after the stream closes.
_last_run: dict[str, dict] = {}


def pop_last_run(session_id: str) -> dict:
    return _last_run.pop(session_id, {"text": "", "input_tokens": 0, "output_tokens": 0})
