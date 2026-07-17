"""Knowledge graph — auto-build from stored documents; query for related chunks.

Nodes: tools, errors, patterns, concepts, documents
Edges: solves, uses, related_to, caused_by, prevents

Used by rag.py to expand a query with graph-adjacent context.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Optional

from apex_mcp.db import db_apex

logger = logging.getLogger(__name__)

_ERROR_RE = re.compile(r"(ORA-\d{4,5}|PLS-\d{5}|DPY-\d{4})")
_TOOL_RE   = re.compile(
    r"\b(install_page|export_page|describe_page|get_page(?:_details)?|"
    r"list_(?:regions|items|processes|dynamic_actions|lovs|auth_schemes|"
    r"pages|tables|applications|users)|describe_table|query_sql|execute_sql|"
    r"detect_relationships|validate_app|diff_app|trace_lov|"
    r"create_working_copy|add_region|add_process|add_item|add_button|"
    r"update_region|update_item|log_learning)\b"
)


# ── Node helpers ──────────────────────────────────────────────────────────────

def _get_or_create_node(node_type: str, label: str, doc_id: Optional[int] = None) -> int:
    label = label[:200]  # guard against ORA-12899
    rows = db_apex.execute_query(
        "SELECT node_id FROM CC_CONVERSION.APAG_KG_NODES"
        " WHERE UPPER(label)=UPPER(:lbl) AND node_type=:t",
        {"lbl": label, "t": node_type},
    )
    if rows:
        return rows[0]["node_id"]
    db_apex.plsql(
        "BEGIN INSERT INTO CC_CONVERSION.APAG_KG_NODES"
        " (node_type, label, doc_id) VALUES (:t, :lbl, :d); END;",
        {"t": node_type, "lbl": label, "d": doc_id},
    )
    rows = db_apex.execute_query(
        "SELECT node_id FROM CC_CONVERSION.APAG_KG_NODES"
        " WHERE UPPER(label)=UPPER(:lbl) AND node_type=:t",
        {"lbl": label, "t": node_type},
    )
    return rows[0]["node_id"]


def _edge_exists(from_id: int, to_id: int, rel: str) -> bool:
    rows = db_apex.execute_query(
        "SELECT 1 FROM CC_CONVERSION.APAG_KG_EDGES"
        " WHERE from_node=:f AND to_node=:t AND relationship=:r",
        {"f": from_id, "t": to_id, "r": rel},
    )
    return bool(rows)


def _add_edge(from_id: int, to_id: int, rel: str, weight: float = 1.0) -> None:
    if _edge_exists(from_id, to_id, rel):
        return
    db_apex.plsql(
        "BEGIN INSERT INTO CC_CONVERSION.APAG_KG_EDGES"
        " (from_node, to_node, relationship, weight)"
        " VALUES (:f, :t, :r, :w); END;",
        {"f": from_id, "t": to_id, "r": rel, "w": weight},
    )


# ── Build graph from a stored document ───────────────────────────────────────

def build_from_doc(doc_id: int, title: str, category: str, content: str) -> None:
    """Create/update graph nodes and edges for a stored document."""
    # Node for the document itself
    doc_node = _get_or_create_node(category, title, doc_id)

    # Extract tools mentioned
    tools = set(_TOOL_RE.findall(content))
    for tool in tools:
        tool_node = _get_or_create_node("tool", tool)
        _add_edge(doc_node, tool_node, "uses")

    # Extract errors mentioned
    errors = set(_ERROR_RE.findall(content))
    for err in errors:
        err_node = _get_or_create_node("error", err)
        if category in ("lesson", "strategy"):
            _add_edge(doc_node, err_node, "solves")
        else:
            _add_edge(doc_node, err_node, "related_to")

    # Cross-link: if another doc node uses the same tool/error, add a related_to edge
    for tool in tools:
        rows = db_apex.execute_query(
            """SELECT n.node_id FROM CC_CONVERSION.APAG_KG_NODES n
               JOIN CC_CONVERSION.APAG_KG_EDGES e ON e.from_node = n.node_id
               JOIN CC_CONVERSION.APAG_KG_NODES t ON t.node_id = e.to_node
               WHERE UPPER(t.label) = UPPER(:lbl) AND n.node_id != :me""",
            {"lbl": tool, "me": doc_node},
        )
        for r in rows:
            _add_edge(doc_node, r["node_id"], "related_to", weight=0.5)

    logger.debug("graph: built nodes/edges for doc_id=%d (%s)", doc_id, title)


# ── Query graph ───────────────────────────────────────────────────────────────

def get_related_doc_ids(query: str, max_hops: int = 2) -> list[int]:
    """Return doc_ids reachable from nodes matching terms in query.

    Walk: query → matching node labels → neighbor nodes (up to max_hops)
          → collect doc_ids from all touched nodes.
    """
    # Find nodes whose label appears in the query
    seed_ids: list[int] = []

    tools = set(_TOOL_RE.findall(query))
    errors = set(_ERROR_RE.findall(query))
    terms = tools | errors

    for term in terms:
        rows = db_apex.execute_query(
            "SELECT node_id FROM CC_CONVERSION.APAG_KG_NODES"
            " WHERE UPPER(label)=UPPER(:lbl)",
            {"lbl": term},
        )
        seed_ids.extend(r["node_id"] for r in rows)

    if not seed_ids:
        return []

    visited: set[int] = set(seed_ids)
    frontier = list(seed_ids)

    for _ in range(max_hops):
        if not frontier:
            break
        # Expand one hop
        placeholders = ",".join(str(i) for i in frontier)
        rows = db_apex.execute_query(
            f"SELECT DISTINCT to_node FROM CC_CONVERSION.APAG_KG_EDGES"
            f" WHERE from_node IN ({placeholders})"
            f" UNION"
            f" SELECT DISTINCT from_node FROM CC_CONVERSION.APAG_KG_EDGES"
            f" WHERE to_node IN ({placeholders})",
        )
        new_nodes = [r.get("to_node") or r.get("from_node") for r in rows
                     if (r.get("to_node") or r.get("from_node")) not in visited]
        visited.update(new_nodes)
        frontier = new_nodes

    # Collect doc_ids from all visited nodes
    if not visited:
        return []
    phs = ",".join(str(i) for i in visited)
    rows = db_apex.execute_query(
        f"SELECT DISTINCT doc_id FROM CC_CONVERSION.APAG_KG_NODES"
        f" WHERE node_id IN ({phs}) AND doc_id IS NOT NULL",
    )
    return [r["doc_id"] for r in rows]
