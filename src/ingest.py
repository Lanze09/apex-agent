"""One-time (and incremental) ingestion of knowledge into the agent KB.

Sources (checked in priority order — standalone-first, then apex-ai-agent sibling):

  Standalone docs/
    docs/*.md                                          → category='system'

  From apex-ai-agent sibling repo (skipped gracefully if not present):
    claude-config/strategies/*.md                    → category='strategy'
    claude-config/lessons-learned/*.md               → category='lesson'
    claude-config/apex-patterns/*.md                 → category='pattern'
    docs/CODING_STANDARDS.md                         → category='standard'
    docs/CAPABILITIES.md                             → category='system'
    docs/COMPONENT_MAP.md                            → category='system'
    claude-config/IDM-ref/architecture/*.md          → category='idm'
    claude-config/IDM-ref/blueprint/*.md             → category='idm'
    claude-config/IDM-ref/high-level-description/*.md → category='idm'
    claude-config/IDM-ref/purposes_functionalities/*.md → category='idm'
    claude-config/IDM-ref/end-to-end_flow/*.md       → category='idm'
    claude-config/IDM-ref/user-guide/*.md            → category='idm'
    claude-config/IDM-ref/backend-objects/*.md       → category='idm'
    claude-config/IDM-ref/back-end-features/*.md     → category='idm'
    claude-config/IDM-ref/user-features/*.md         → category='idm'
    claude-config/IDM-ref/external-connections/*.md  → category='idm'
    claude-config/IDM-ref/INDEX.md                   → category='idm'

Run:  python ingest.py
Re-run anytime — unchanged files (same SHA256) are skipped automatically.
"""
from __future__ import annotations

# settings must load first
import settings  # noqa: F401

import logging
from pathlib import Path

import knowledge_store as ks
import knowledge_graph as kg

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("ingest")

# Standalone agent root — src/ is inside the project root
_AGENT_ROOT = Path(__file__).resolve().parent.parent

# Sibling apex-ai-agent repo — optional; skipped gracefully if absent
_AI_AGENT = _AGENT_ROOT.parent / "apex-ai-agent"
_IDM = _AI_AGENT / "claude-config" / "IDM-ref"


def _source_path_label(path: Path) -> str:
    """Produce a stable source-path label for store_document."""
    for base, prefix in [(_AGENT_ROOT, "apex-agent"), (_AI_AGENT, "apex-ai-agent")]:
        try:
            return f"{prefix}/{path.relative_to(base)}"
        except ValueError:
            continue
    return str(path)


def _ingest_file(path: Path, category: str) -> bool:
    try:
        content = path.read_text(encoding="utf-8", errors="replace")
        if len(content.strip()) < 50:
            return False

        # Use first H1 heading as title, fallback to filename stem
        title = path.stem
        for line in content.splitlines():
            if line.startswith("# "):
                title = line[2:].strip()
                break
            if line.startswith("title:"):
                title = line[6:].strip().strip('"').strip("'")
                break

        source_path = _source_path_label(path)
        doc_id = ks.store_document(source_path, title, category, content)
        kg.build_from_doc(doc_id, title, category, content)
        return True
    except Exception:
        logger.exception("failed to ingest %s", path)
        return False


def run() -> None:
    total = 0
    skipped = 0

    # ── 1. Standalone docs/ ──────────────────────────────────────────────────
    standalone_docs = _AGENT_ROOT / "docs"
    if standalone_docs.exists():
        md_files = sorted(f for f in standalone_docs.glob("*.md")
                          if f.name not in ("INDEX.md", "README.md"))
        logger.info("ingesting %d files from standalone docs/ (system)", len(md_files))
        for f in md_files:
            ok = _ingest_file(f, "system")
            if ok:
                total += 1
            else:
                skipped += 1

    # ── 2. apex-ai-agent sibling (skip gracefully if absent) ─────────────────
    if not _AI_AGENT.exists():
        logger.warning("apex-ai-agent not found at %s — skipping sibling sources", _AI_AGENT)
    else:
        # Directory sources
        dir_sources: list[tuple[Path, str]] = [
            (_AI_AGENT / "claude-config" / "strategies",        "strategy"),
            (_AI_AGENT / "claude-config" / "lessons-learned",   "lesson"),
            (_AI_AGENT / "claude-config" / "apex-patterns",     "pattern"),
            # IDM reference — overview and structural docs
            (_IDM / "architecture",              "idm"),
            (_IDM / "blueprint",                 "idm"),
            (_IDM / "high-level-description",    "idm"),
            (_IDM / "purposes_functionalities",  "idm"),
            (_IDM / "end-to-end_flow",           "idm"),
            (_IDM / "user-guide",                "idm"),
            (_IDM / "backend-objects",           "idm"),
            # Feature-level docs
            (_IDM / "back-end-features",         "idm"),
            (_IDM / "user-features",             "idm"),
            (_IDM / "external-connections",      "idm"),
        ]

        for dir_path, category in dir_sources:
            if not dir_path.exists():
                logger.warning("source dir not found: %s", dir_path)
                continue
            glob_fn = dir_path.rglob if category == "idm" else dir_path.glob
            md_files = sorted(f for f in glob_fn("*.md")
                              if f.name not in ("INDEX.md", "README.md"))
            logger.info("ingesting %d files from %s (%s)", len(md_files), dir_path.name, category)
            for f in md_files:
                ok = _ingest_file(f, category)
                if ok:
                    total += 1
                else:
                    skipped += 1

        # Single docs
        single_docs: list[tuple[Path, str, str]] = [
            (_AI_AGENT / "docs" / "CODING_STANDARDS.md",  "Coding Standards",    "standard"),
            (_AI_AGENT / "docs" / "CAPABILITIES.md",       "Capabilities",        "system"),
            (_AI_AGENT / "docs" / "COMPONENT_MAP.md",      "Component Map",       "system"),
            (_AI_AGENT / "docs" / "TECHNICAL.md",          "Technical Notes",     "system"),
            (_IDM / "INDEX.md",                            "IDM Reference Index", "idm"),
        ]
        for path, title, category in single_docs:
            if not path.exists():
                logger.warning("doc not found: %s", path)
                continue
            try:
                content = path.read_text(encoding="utf-8", errors="replace")
                if len(content.strip()) < 50:
                    continue
                source_path = _source_path_label(path)
                doc_id = ks.store_document(source_path, title, category, content)
                kg.build_from_doc(doc_id, title, category, content)
                total += 1
            except Exception:
                logger.exception("failed to ingest %s", path)
                skipped += 1

    # ── 3. Agent system prompt ───────────────────────────────────────────────
    sp_path = _AGENT_ROOT / "system_prompt.py"
    if sp_path.exists():
        content = sp_path.read_text()
        doc_id = ks.store_document("apex-agent/system_prompt.py",
                                   "Agent System Prompt", "system", content)
        kg.build_from_doc(doc_id, "Agent System Prompt", "system", content)
        total += 1

    logger.info("ingestion complete: %d stored, %d skipped/failed", total, skipped)


if __name__ == "__main__":
    run()
