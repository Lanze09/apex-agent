"""Knowledge store — chunk, embed, and persist documents to Oracle 26ai.

Uses APAG_KB_DOCS / APAG_KB_CHUNKS / APAG_KB_VECTORS.
Vectors stored as VECTOR(384, FLOAT32) via Oracle TO_VECTOR().
SHA256 checksum prevents re-embedding unchanged files.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
from pathlib import Path

from apex_mcp.db import db_apex
from embed import embed_batch, vec_to_str

logger = logging.getLogger(__name__)

# ── Known tool names for metadata extraction ──────────────────────────────────

_KNOWN_TOOLS = {
    "install_page", "export_page", "describe_page", "get_page", "get_page_details",
    "list_regions", "list_items", "list_processes", "list_dynamic_actions",
    "list_lovs", "list_auth_schemes", "list_pages", "list_tables", "list_applications",
    "list_users", "describe_table", "query_sql", "execute_sql", "detect_relationships",
    "validate_app", "diff_app", "trace_lov", "health_check", "test_connection",
    "create_working_copy", "add_region", "add_process", "add_item", "add_button",
    "update_region", "update_item", "generate_docs", "log_learning",
}

_ERROR_RE = re.compile(r"(ORA-\d{4,5}|PLS-\d{5}|DPY-\d{4})")
_HEADING_RE = re.compile(r"^#{1,3}\s+(.+)$", re.MULTILINE)

# ── Chunking ──────────────────────────────────────────────────────────────────

_MAX_CHUNK = 800    # chars; split further if section exceeds this
_MIN_CHUNK = 80     # discard chunks shorter than this


def _extract_metadata(text: str) -> str:
    tools = sorted({t for t in _KNOWN_TOOLS if t in text})
    errors = sorted(set(_ERROR_RE.findall(text)))
    return json.dumps({"tools": tools, "errors": errors})


def _chunk_markdown(text: str) -> list[dict]:
    """Split markdown at ## headings; further split long sections at blank lines."""
    sections: list[tuple[str, str]] = []  # (heading, body)
    current_heading = ""
    current_lines: list[str] = []

    for line in text.splitlines():
        m = re.match(r"^#{1,3}\s+(.+)$", line)
        if m:
            if current_lines:
                sections.append((current_heading, "\n".join(current_lines).strip()))
            current_heading = m.group(1).strip()
            current_lines = []
        else:
            current_lines.append(line)
    if current_lines:
        sections.append((current_heading, "\n".join(current_lines).strip()))

    chunks: list[dict] = []
    seq = 0
    for heading, body in sections:
        if not body:
            continue
        # Add heading prefix so standalone chunk retains context
        full = (f"## {heading}\n\n{body}" if heading else body)
        if len(full) <= _MAX_CHUNK:
            if len(full) >= _MIN_CHUNK:
                chunks.append({"seq": seq, "heading": heading, "text": full})
                seq += 1
        else:
            # Split at blank lines
            paragraphs = re.split(r"\n{2,}", full)
            buf = ""
            for para in paragraphs:
                if len(buf) + len(para) + 2 > _MAX_CHUNK and len(buf) >= _MIN_CHUNK:
                    chunks.append({"seq": seq, "heading": heading, "text": buf.strip()})
                    seq += 1
                    buf = para
                else:
                    buf = (buf + "\n\n" + para).strip() if buf else para
            if buf and len(buf) >= _MIN_CHUNK:
                chunks.append({"seq": seq, "heading": heading, "text": buf.strip()})
                seq += 1

    return chunks


# ── Storage ───────────────────────────────────────────────────────────────────

def _checksum(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()


def _get_doc_id(source_path: str) -> int | None:
    rows = db_apex.execute_query(
        """SELECT d.doc_id, d.checksum,
                  (SELECT COUNT(*) FROM CC_CONVERSION.APAG_KB_CHUNKS c
                   WHERE c.doc_id = d.doc_id) AS chunk_count
             FROM CC_CONVERSION.APAG_KB_DOCS d
            WHERE d.source_path = :p""",
        {"p": source_path},
    )
    return rows[0] if rows else None


def _delete_doc_chunks(doc_id: int) -> None:
    db_apex.plsql(
        "BEGIN DELETE FROM CC_CONVERSION.APAG_KB_CHUNKS WHERE doc_id = :d; END;",
        {"d": doc_id},
    )


def store_document(
    source_path: str,
    title: str,
    category: str,
    content: str,
) -> int:
    """Insert or update a document, re-chunk and re-embed only if content changed.

    Returns doc_id.
    """
    cs = _checksum(content)
    existing = _get_doc_id(source_path)

    if existing and existing["checksum"] == cs and existing.get("chunk_count", 0) > 0:
        logger.debug("skip %s — unchanged", source_path)
        return existing["doc_id"]

    if existing:
        doc_id = existing["doc_id"]
        logger.info("updating %s (doc_id=%d)", source_path, doc_id)
        db_apex.plsql(
            """BEGIN
                 UPDATE CC_CONVERSION.APAG_KB_DOCS
                    SET title=:t, category=:cat, content=:c, checksum=:cs,
                        updated_at=SYSTIMESTAMP
                  WHERE doc_id=:d;
               END;""",
            {"t": title[:500], "cat": category[:50], "c": content,
             "cs": cs, "d": doc_id},
        )
        _delete_doc_chunks(doc_id)
    else:
        db_apex.plsql(
            """BEGIN
                 INSERT INTO CC_CONVERSION.APAG_KB_DOCS
                   (source_path, title, category, content, checksum)
                 VALUES (:p, :t, :cat, :c, :cs);
               END;""",
            {"p": source_path[:1000], "t": title[:500], "cat": category[:50],
             "c": content, "cs": cs},
        )
        r = db_apex.execute_query(
            "SELECT doc_id FROM CC_CONVERSION.APAG_KB_DOCS WHERE source_path=:p",
            {"p": source_path},
        )
        doc_id = r[0]["doc_id"]
        logger.info("inserted %s (doc_id=%d)", source_path, doc_id)

    chunks = _chunk_markdown(content)
    if not chunks:
        logger.warning("no chunks extracted from %s", source_path)
        return doc_id

    # Batch embed all chunks at once
    texts = [c["text"] for c in chunks]
    vecs = embed_batch(texts)

    for i, (chunk, vec) in enumerate(zip(chunks, vecs)):
        meta = _extract_metadata(chunk["text"])
        # Insert chunk
        db_apex.plsql(
            """BEGIN
                 INSERT INTO CC_CONVERSION.APAG_KB_CHUNKS
                   (doc_id, chunk_seq, chunk_text, heading, metadata)
                 VALUES (:d, :seq, :txt, :h, :meta);
               END;""",
            {"d": doc_id, "seq": chunk["seq"], "txt": chunk["text"],
             "h": chunk["heading"][:500] if chunk["heading"] else None,
             "meta": meta},
        )
        # Get the chunk_id just inserted
        cr = db_apex.execute_query(
            """SELECT chunk_id FROM CC_CONVERSION.APAG_KB_CHUNKS
               WHERE doc_id=:d AND chunk_seq=:seq""",
            {"d": doc_id, "seq": chunk["seq"]},
        )
        chunk_id = cr[0]["chunk_id"]
        # Insert vector using Oracle TO_VECTOR()
        db_apex.plsql(
            """BEGIN
                 INSERT INTO CC_CONVERSION.APAG_KB_VECTORS (chunk_id, embedding)
                 VALUES (:cid, TO_VECTOR(:v, 384, FLOAT32));
               END;""",
            {"cid": chunk_id, "v": vec_to_str(vec)},
        )

    logger.info("stored %d chunks for %s", len(chunks), source_path)
    return doc_id


def store_raw(
    source_path: str,
    title: str,
    category: str,
    content: str,
) -> int:
    """Convenience wrapper used by self_learn — same as store_document."""
    return store_document(source_path, title, category, content)
