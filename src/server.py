"""Apex Agent — Quart web server.

Routes:
  GET  /api/health                  — liveness check
  POST /api/sessions                — create a new chat session
  GET  /api/sessions                — list recent sessions
  GET  /api/sessions/<id>           — get session info + history
  DELETE /api/sessions/<id>         — delete session
  POST /api/chat                    — stream a chat response (SSE)

All /api/chat responses are Server-Sent Events (text/event-stream).
"""
from __future__ import annotations

# settings MUST be imported first to run load_dotenv before apex_mcp
import settings  # noqa: F401  — side effect: load_dotenv

import asyncio
import json
import logging

from quart import Quart, request, Response
from quart_cors import cors

import memory
from agent import stream_response, pop_last_run

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("apex-agent")

app = Quart(__name__)
app = cors(app, allow_origin="*")  # open for dev; tighten for prod


# ── Health ────────────────────────────────────────────────────────────────────

@app.get("/api/health")
async def health():
    return {"status": "ok", "service": "apex-agent"}


# ── Sessions ──────────────────────────────────────────────────────────────────

@app.post("/api/sessions")
async def create_session():
    body = await request.get_json(silent=True) or {}
    title = body.get("title", "New Chat")
    sid = await asyncio.to_thread(memory.create_session, title)
    return {"session_id": sid, "title": title}, 201


@app.get("/api/sessions")
async def list_sessions():
    user = request.args.get("user", "").strip()
    sessions = await asyncio.to_thread(memory.list_sessions, 50, user)
    return {"sessions": sessions}


@app.get("/api/sessions/<session_id>")
async def get_session(session_id: str):
    session = await asyncio.to_thread(memory.get_session, session_id)
    if not session:
        return {"error": "Session not found"}, 404
    turns = await asyncio.to_thread(memory.load_turns, session_id)
    return {"session": session, "turns": turns}


@app.delete("/api/sessions/<session_id>")
async def delete_session(session_id: str):
    await asyncio.to_thread(memory.delete_session, session_id)
    return {"deleted": session_id}


# ── Chat (sync — for APEX PL/SQL / APEX_WEB_SERVICE callers) ─────────────────

@app.post("/api/chat/sync")
async def chat_sync():
    """Non-streaming chat endpoint. Returns full response as JSON.
    Useful for APEX AJAX processes and APEX_WEB_SERVICE.MAKE_REST_REQUEST calls.
    """
    body = await request.get_json(silent=True) or {}
    session_id: str = body.get("session_id", "")
    user_message: str = (body.get("message") or "").strip()

    if not user_message:
        return {"error": "message is required"}, 400

    if not session_id:
        session_id = await asyncio.to_thread(memory.create_session, user_message[:60])
    else:
        session = await asyncio.to_thread(memory.get_session, session_id)
        if not session:
            session_id = await asyncio.to_thread(memory.create_session, user_message[:60])

    await asyncio.to_thread(memory.save_turn, session_id, "user", user_message)
    await asyncio.to_thread(memory.touch_session, session_id)

    history = await asyncio.to_thread(memory.load_turns, session_id)
    if history and history[-1]["role"] == "user" and history[-1]["content"] == user_message:
        history = history[:-1]

    # Drain the async generator to collect the full response
    full_text = ""
    async for chunk in stream_response(session_id, user_message, history):
        pass  # events are accumulated in _last_run

    run = pop_last_run(session_id)
    if run["text"]:
        await asyncio.to_thread(
            memory.save_turn, session_id, "assistant",
            run["text"], run["input_tokens"], run["output_tokens"],
        )

    return {
        "session_id": session_id,
        "response": run["text"],
        "input_tokens": run["input_tokens"],
        "output_tokens": run["output_tokens"],
    }


# ── Chat (streaming SSE — for browser EventSource callers) ─────────────────────────────────────────────────────────────────────

@app.post("/api/chat")
async def chat():
    body = await request.get_json(silent=True) or {}
    session_id: str = body.get("session_id", "")
    user_message: str = (body.get("message") or "").strip()

    if not user_message:
        return {"error": "message is required"}, 400

    # Resolve or create session
    if not session_id:
        session_id = await asyncio.to_thread(
            memory.create_session,
            user_message[:60],  # use first 60 chars as title
        )
    else:
        session = await asyncio.to_thread(memory.get_session, session_id)
        if not session:
            session_id = await asyncio.to_thread(memory.create_session, user_message[:60])

    # Persist user turn
    await asyncio.to_thread(memory.save_turn, session_id, "user", user_message)
    await asyncio.to_thread(memory.touch_session, session_id)

    # Load history (excluding the turn we just saved, which is appended in agent.py)
    history = await asyncio.to_thread(memory.load_turns, session_id)
    # Remove the last item (user turn we just saved — agent.py will re-add it)
    if history and history[-1]["role"] == "user" and history[-1]["content"] == user_message:
        history = history[:-1]

    async def generate():
        # Emit session_id as first event so the client can track it
        yield f"data: {json.dumps({'type': 'session', 'session_id': session_id})}\n\n"

        async for chunk in stream_response(session_id, user_message, history):
            yield chunk

        # Persist assistant turn after stream completes
        run = pop_last_run(session_id)
        if run["text"]:
            await asyncio.to_thread(
                memory.save_turn,
                session_id,
                "assistant",
                run["text"],
                run["input_tokens"],
                run["output_tokens"],
            )

    return Response(
        generate(),
        content_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Access-Control-Allow-Origin": "*",
        },
    )


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    s = settings.settings
    logger.info("Apex Agent starting on %s:%s", s.host, s.port)
    app.run(host=s.host, port=s.port, debug=s.debug)
