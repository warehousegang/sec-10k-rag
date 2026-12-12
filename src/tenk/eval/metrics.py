"""Retrieval metrics over evidence-level relevance.

For a question with E evidence items and a ranked list of k chunks:

* ``relevance[i]`` is the set of evidence items chunk i supports (often empty).
* recall@k: share of evidence items supported by at least one of the top k chunks. For a
  multi-hop question this is what matters: half the evidence is half an answer.
* hit@k: 1 if any evidence item is found in the top k.
* MRR: 1 / rank of the first chunk supporting any evidence item.
* nDCG@k: binary gain, counted only the first time an evidence item is covered (so ten
  near-identical chunks for one fact don't look like a perfect ranking), normalised by
  the ideal ranking that covers every item in the first min(E, k) positions.
"""

from __future__ import annotations

import math
from collections.abc import Sequence


def recall_at_k(relevance: Sequence[set[int]], n_evidence: int, k: int) -> float:
    found = set().union(*relevance[:k]) if relevance[:k] else set()
    return len(found) / n_evidence


def hit_at_k(relevance: Sequence[set[int]], k: int) -> float:
    return float(any(relevance[:k]))


def reciprocal_rank(relevance: Sequence[set[int]]) -> float:
    for rank, rel in enumerate(relevance, start=1):
        if rel:
            return 1.0 / rank
    return 0.0


def ndcg_at_k(relevance: Sequence[set[int]], n_evidence: int, k: int) -> float:
    seen: set[int] = set()
    dcg = 0.0
    for rank, rel in enumerate(relevance[:k], start=1):
        new = rel - seen
        if new:
            dcg += 1.0 / math.log2(rank + 1)
            seen |= new
    ideal = sum(1.0 / math.log2(r + 1) for r in range(1, min(n_evidence, k) + 1))
    return dcg / ideal if ideal else 0.0
