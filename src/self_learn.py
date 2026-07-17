"""Self-learning module — agent captures lessons and strategies in real time.

Two entry points:
  capture(category, title, content)    — explicit store + embed (called by log_learning tool)
  maybe_capture(session_id, q, a)      — heuristic: store if response looks educational

Stored documents get immediately chunked, embedded, and added to the knowledge graph,
so subsequent queries benefit right away.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

# Keywords that signal a response contains new knowledge worth preserving
_LEARN_SIGNALS = re.compile(
    r"\b(root cause|workaround|discovered|fixed by|the fix was|"
    r"lesson|strategy|pattern|never use|always use|"
    r"important:|note:|warning:|gotcha|pitfall|"
    r"ORA-\d{4,5}|PLS-\d{5}|DPY-\d{4})\b",
    re.IGNORECASE,
)


def _ts() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")


def capture(category: str, title: str, content: str) -> str:
    """Store + embed a lesson or strategy immediately.

    category: 'lesson' | 'strategy' | 'pattern'
    Returns the source_path key used for storage.
    """
    import knowledge_store as ks
    import knowledge_graph as kg

    valid_cats = {"lesson", "strategy", "pattern", "system", "self"}
    cat = category.lower() if category.lower() in valid_cats else "self"

    path = f"self-learned/{cat}/{_ts()}-{title[:60].replace(' ', '-').lower()}"
    doc_id = ks.store_document(path, title, cat, content)
    kg.build_from_doc(doc_id, title, cat, content)
    logger.info("self-learn: captured %s '%s' (doc_id=%d)", cat, title, doc_id)
    return path


def maybe_capture(session_id: str, question: str, answer: str) -> bool:
    """Heuristically decide if an exchange is worth preserving.

    Looks for error-and-fix patterns, workarounds, or explicit lesson signals.
    Returns True if something was stored.
    """
    if len(answer) < 200:
        return False

    matches = _LEARN_SIGNALS.findall(answer)
    if len(matches) < 2:
        return False

    # Derive a title from the first signal + snippet of question
    first_signal = matches[0]
    q_snippet = question[:60].strip().rstrip("?")
    title = f"Auto: {first_signal} — {q_snippet}"
    content = f"## Question\n{question}\n\n## Agent response\n{answer}"
    capture("self", title, content)
    return True
