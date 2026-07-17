"""Embedding model singleton — sentence-transformers all-MiniLM-L6-v2.

384-dimensional normalized embeddings. Model is loaded once and reused.
Call embed() for single texts, embed_batch() for bulk ingestion.
"""
from __future__ import annotations

import json
import logging
from functools import lru_cache

logger = logging.getLogger(__name__)
_MODEL_NAME = "all-MiniLM-L6-v2"


@lru_cache(maxsize=1)
def _model():
    from sentence_transformers import SentenceTransformer
    logger.info("Loading embedding model %s (first call — downloads if needed)...", _MODEL_NAME)
    m = SentenceTransformer(_MODEL_NAME)
    logger.info("Embedding model loaded.")
    return m


def embed(text: str) -> list[float]:
    """Return 384-dim normalized embedding as a list of floats."""
    vec = _model().encode(text, normalize_embeddings=True)
    return vec.tolist()


def embed_batch(texts: list[str], batch_size: int = 32) -> list[list[float]]:
    """Batch embed for efficiency during ingestion."""
    vecs = _model().encode(
        texts,
        normalize_embeddings=True,
        batch_size=batch_size,
        show_progress_bar=False,
    )
    return vecs.tolist()


def vec_to_str(vec: list[float]) -> str:
    """Serialize a float list to Oracle TO_VECTOR() compatible JSON string."""
    return json.dumps(vec)
