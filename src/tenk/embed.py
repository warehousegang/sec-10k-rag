"""Embedding model wrapper (local ONNX via fastembed; no API key, no per-query cost)."""

from __future__ import annotations

from functools import lru_cache

import numpy as np
from fastembed import TextEmbedding

from tenk.config import get_settings

# BGE models are trained with this instruction on the query side only.
BGE_QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


@lru_cache
def _model() -> TextEmbedding:
    return TextEmbedding(get_settings().embedding_model)


def embed_passages(texts: list[str], batch_size: int = 64) -> np.ndarray:
    return np.array(list(_model().embed(texts, batch_size=batch_size)), dtype=np.float32)


def embed_query(text: str) -> np.ndarray:
    return np.array(next(iter(_model().embed([BGE_QUERY_PREFIX + text]))), dtype=np.float32)
