"""Embedding model wrapper (local ONNX via fastembed; no API key, no per-query cost)."""

from __future__ import annotations

import math
from functools import lru_cache
from pathlib import Path

import numpy as np
from fastembed import TextEmbedding

from tenk.config import get_settings

# BGE and Arctic-embed models are trained with this instruction on the query side only.
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


@lru_cache
def onnx_threads() -> int | None:
    """ONNX intra-op threads: the ONNX_THREADS setting, else the cgroup CPU quota (rounded
    up), else None (onnxruntime's default of one thread per visible core)."""
    if configured := get_settings().onnx_threads:
        return configured
    try:
        quota, period = Path("/sys/fs/cgroup/cpu.max").read_text().split()[:2]
        if quota != "max":
            return max(1, math.ceil(int(quota) / int(period)))
    except (OSError, ValueError):
        pass
    return None


@lru_cache
def _model() -> TextEmbedding:
    return TextEmbedding(get_settings().embedding_model, threads=onnx_threads())


def embed_passages(texts: list[str], batch_size: int = 32) -> np.ndarray:
    """Embed passages, batching similar lengths together.

    Each batch is padded to its longest member, and on CPU the transformer's cost grows with
    padded length, so sorting by length first makes indexing markedly faster.
    """
    if not texts:
        return np.zeros((0, get_settings().embedding_dim), dtype=np.float32)
    order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
    vectors = list(_model().embed([texts[i] for i in order], batch_size=batch_size))
    out = np.empty((len(texts), len(vectors[0])), dtype=np.float32)
    for dst, vec in zip(order, vectors, strict=True):
        out[dst] = vec
    return out


def embed_query(text: str) -> np.ndarray:
    return np.array(next(iter(_model().embed([QUERY_PREFIX + text]))), dtype=np.float32)
