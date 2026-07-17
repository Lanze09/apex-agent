"""RAG retrieval — hybrid vector search + knowledge graph traversal.

At query time:
  1. Embed the user query (384-dim)
  2. Vector similarity search against APAG_KB_VECTORS (top-K by cosine distance)
  3. Graph traversal via knowledge_graph.get_related_doc_ids() for structured expansion
  4. Merge, deduplicate, rank, format into a context string for the system prompt
"""
from __future__ import annotations

import json
import logging
from typing import Optional

from apex_mcp.db import db_apex
from embed import embed, vec_to_str
import knowledge_graph as kg

logger = logging.getLogger(__name__)

_VECTOR_TOP_K = 8      # candidates from pure vector search
_GRAPH_TOP_K  = 4      # extra chunks from graph-adjacent docs
_MAX_CONTEXT_CHARS = 5000   # cap injected context to protect token budget


def _vector_search(q_str: str, top_k: int) -> list[dict]:
    """Return top-K chunks by cosine similarity."""
    return db_apex.execute_query(
        """SELECT c.chunk_id, c.chunk_text, c.heading, c.metadata,
                  d.title, d.category,
                  VECTOR_DISTANCE(v.embedding,
                      TO_VECTOR(:q, 384, FLOAT32), COSINE) AS dist
             FROM CC_CONVERSION.APAG_KB_CHUNKS c
             JOIN CC_CONVERSION.APAG_KB_VECTORS v ON v.chunk_id = c.chunk_id
             JOIN CC_CONVERSION.APAG_KB_DOCS    d ON d.doc_id   = c.doc_id
            ORDER BY dist
            FETCH FIRST :k ROWS ONLY""",
        {"q": q_str, "k": top_k},
    )


def _graph_chunks(doc_ids: list[int], exclude_chunk_ids: set[int], top_k: int) -> list[dict]:
    """Return top-K chunks from graph-adjacent docs, excluding already-fetched ones."""
    if not doc_ids:
        return []
    phs = ",".join(str(i) for i in doc_ids[:20])  # safety cap
    rows = db_apex.execute_query(
        f"""SELECT c.chunk_id, c.chunk_text, c.heading, c.metadata,
                   d.title, d.category, 0.5 AS dist
              FROM CC_CONVERSION.APAG_KB_CHUNKS c
              JOIN CC_CONVERSION.APAG_KB_DOCS   d ON d.doc_id = c.doc_id
             WHERE c.doc_id IN ({phs})
             ORDER BY d.updated_at DESC, c.chunk_seq
             FETCH FIRST :k ROWS ONLY""",
        {"k": top_k * 3},
    )
    return [r for r in rows if r["chunk_id"] not in exclude_chunk_ids][:top_k]


def _format_chunk(row: dict) -> str:
    category = (row.get("category") or "").upper()
    title    = row.get("title") or ""
    heading  = row.get("heading") or ""
    text     = row.get("chunk_text") or ""
    if heading and heading not in text:
        return f"[{category}: {title} > {heading}]\n{text}"
    return f"[{category}: {title}]\n{text}"


def retrieve(query: str, top_k: int = 5) -> str:
    """Return a formatted context string of the most relevant knowledge chunks.

    Returns empty string if no relevant knowledge is found or tables are empty.
    """
    try:
        q_vec = embed(query)
        q_str = vec_to_str(q_vec)

        # 1. Vector search
        vector_rows = _vector_search(q_str, _VECTOR_TOP_K)

        # 2. Graph expansion
        related_doc_ids = kg.get_related_doc_ids(query, max_hops=1)
        seen_chunks = {r["chunk_id"] for r in vector_rows}
        graph_rows = _graph_chunks(related_doc_ids, seen_chunks, _GRAPH_TOP_K)

        all_rows = vector_rows + graph_rows
        if not all_rows:
            return ""

        # 3. Filter by relevance threshold (cosine distance < 0.5 is close)
        relevant = [r for r in all_rows if (r.get("dist") or 0) < 0.55]
        if not relevant:
            relevant = all_rows[:3]  # fallback: take top 3 regardless of distance

        # 4. Deduplicate and format
        seen: set[int] = set()
        formatted: list[str] = []
        total_chars = 0
        for row in relevant:
            cid = row["chunk_id"]
            if cid in seen:
                continue
            seen.add(cid)
            block = _format_chunk(row)
            if total_chars + len(block) > _MAX_CONTEXT_CHARS:
                break
            formatted.append(block)
            total_chars += len(block)

        if not formatted:
            return ""

        return "\n\n---\n\n".join(formatted)

    except Exception:
        logger.debug("RAG retrieval failed — skipping context injection", exc_info=True)
        return ""
