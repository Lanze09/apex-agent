"""Call an MCP tool on the local apex_mcp daemon via SSE+JSON-RPC.

Goes through the live MCP transport (no DB-direct shortcut, no gate bypass).

Usage:
  python scripts/mcp_call.py <tool_name> <args_json_path> [--out <result_json_path>]

Designed for tools whose arguments include large CLOBs (e.g. install_page) where
embedding the CLOB inline as a tool argument is awkward — the args payload is
loaded from a JSON file on disk.

The apex_mcp SSE daemon must be running on localhost:8765 (start it with
scripts/start-daemon.sh or: python -m apex_mcp.server).
"""
from __future__ import annotations
import argparse, json, queue, sys, threading, time, uuid
from urllib.parse import urljoin
import urllib.request

import httpx

DAEMON = "http://127.0.0.1:8765"
SSE_URL = f"{DAEMON}/sse"


def open_sse_session() -> tuple[str, queue.Queue, threading.Thread]:
    events: queue.Queue = queue.Queue()
    endpoint_url: list[str] = []

    def reader():
        with httpx.stream("GET", SSE_URL, timeout=None,
                          headers={"Accept": "text/event-stream"}) as r:
            event = None
            data_lines: list[str] = []
            for line in r.iter_lines():
                if line == "":
                    if event and data_lines:
                        events.put((event, "\n".join(data_lines)))
                    event = None
                    data_lines = []
                    continue
                if line.startswith("event:"):
                    event = line.split(":", 1)[1].strip()
                elif line.startswith("data:"):
                    data_lines.append(line.split(":", 1)[1].strip())

    t = threading.Thread(target=reader, daemon=True)
    t.start()

    deadline = time.monotonic() + 5
    while not endpoint_url and time.monotonic() < deadline:
        try:
            ev, data = events.get(timeout=0.5)
        except queue.Empty:
            continue
        if ev == "endpoint":
            endpoint_url.append(urljoin(DAEMON, data))

    if not endpoint_url:
        raise RuntimeError("No 'endpoint' SSE event received within 5s — is the daemon running?")
    return endpoint_url[0], events, t


def post_rpc(endpoint: str, payload: dict) -> None:
    httpx.post(endpoint, json=payload, timeout=120.0).raise_for_status()


def wait_response(events: queue.Queue, msg_id: str, timeout: float = 120.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            ev, data = events.get(timeout=1.0)
        except queue.Empty:
            continue
        if ev != "message":
            continue
        msg = json.loads(data)
        if msg.get("id") == msg_id:
            return msg
    raise TimeoutError(f"No response for id={msg_id} within {timeout}s")


def main() -> int:
    p = argparse.ArgumentParser(description="Call an apex_mcp tool via SSE+JSON-RPC.")
    p.add_argument("tool", help="Tool name (e.g. health_check, list_applications)")
    p.add_argument("args_path", help="Path to a JSON file containing tool arguments")
    p.add_argument("--out", default=None, help="Write result JSON to this file")
    args = p.parse_args()

    with open(args.args_path, "r", encoding="utf-8") as f:
        tool_args = json.load(f)

    endpoint, events, _t = open_sse_session()

    init_id = str(uuid.uuid4())
    post_rpc(endpoint, {
        "jsonrpc": "2.0", "id": init_id, "method": "initialize",
        "params": {"protocolVersion": "2024-11-05",
                   "capabilities": {}, "clientInfo": {"name": "mcp_call.py", "version": "0.1"}},
    })
    wait_response(events, init_id)
    post_rpc(endpoint, {"jsonrpc": "2.0", "method": "notifications/initialized"})

    call_id = str(uuid.uuid4())
    post_rpc(endpoint, {
        "jsonrpc": "2.0", "id": call_id, "method": "tools/call",
        "params": {"name": args.tool, "arguments": tool_args},
    })
    msg = wait_response(events, call_id, timeout=300.0)

    body = msg.get("result", msg)
    out_text = json.dumps(body, indent=2, default=str)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(out_text)
        print(f"wrote {args.out} ({len(out_text)} chars)")
    else:
        print(out_text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
