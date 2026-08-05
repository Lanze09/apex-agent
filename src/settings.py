"""Apex Agent — environment-driven settings.

Loads from .env in this project root. Import this module FIRST before any
apex_mcp imports so load_dotenv runs before apex_mcp.db picks up the env vars.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from dotenv import load_dotenv

# Load from the .env file at the project root (one level above src/)
_ENV_FILE = Path(__file__).resolve().parent.parent / ".env"
load_dotenv(_ENV_FILE, override=False)


@dataclass(frozen=True)
class Settings:
    # Claude / Azure Foundry
    api_key: str
    api_endpoint: str           # full messages URL, e.g. https://.../anthropic/v1/messages
    model: str
    max_tokens: int
    daily_token_limit: int      # max tokens (in+out) per user per day; 0 = unlimited
    compact_threshold: int      # auto-compact when last session tokens_in exceeds this
    thinking_effort: str        # adaptive thinking effort: off | low | medium | high | max

    # Server
    host: str
    port: int
    debug: bool

    # APEX
    apex_workspace: str


def load() -> Settings:
    api_key = os.getenv("CLAUDE_API_KEY") or os.getenv("AZURE_ANTHROPIC_API_KEY") or ""
    api_endpoint = (
        os.getenv("CLAUDE_ENDPOINT")
        or os.getenv("AZURE_ANTHROPIC_ENDPOINT")
        or ""
    )
    if not api_key:
        raise RuntimeError("CLAUDE_API_KEY / AZURE_ANTHROPIC_API_KEY not set in .env")
    if not api_endpoint:
        raise RuntimeError("CLAUDE_ENDPOINT / AZURE_ANTHROPIC_ENDPOINT not set in .env")

    return Settings(
        api_key=api_key,
        api_endpoint=api_endpoint,
        model=os.getenv("AGENT_MODEL", "claude-opus-4-7"),
        max_tokens=int(os.getenv("AGENT_MAX_TOKENS", "8192")),
        daily_token_limit=int(os.getenv("AGENT_DAILY_TOKEN_LIMIT", "1000000")),
        compact_threshold=int(os.getenv("AGENT_COMPACT_THRESHOLD", "60000")),
        thinking_effort=os.getenv("AGENT_THINKING_EFFORT", "high"),
        host=os.getenv("AGENT_HOST", "0.0.0.0"),
        port=int(os.getenv("AGENT_PORT", "8766")),
        debug=os.getenv("AGENT_DEBUG", "0") == "1",
        apex_workspace=os.getenv("APEX_WORKSPACE_NAME", "CC_CONVERSION"),
    )


settings = load()
