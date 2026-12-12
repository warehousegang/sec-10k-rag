"""Paired comparison of two runs over the same questions, with bootstrap intervals.

With 30-70 questions per set, a difference of a few points is often noise. Resampling
questions (keeping each question's pair of scores together) gives an interval for the
mean difference that respects how unevenly hard the questions are.
"""

from __future__ import annotations

import json
import random
import statistics
from pathlib import Path


def load_scores(path: Path, metric: str) -> dict[str, float]:
    out = {}
    for line in path.read_text().splitlines():
        r = json.loads(line)
        out[r["id"]] = r["metrics"][metric]
    return out


def paired_bootstrap(a: dict[str, float], b: dict[str, float], n: int = 10_000,
                     seed: int = 0) -> tuple[float, float, float]:  # fmt: skip
    """Mean of (b - a) over shared questions, and its 95% percentile interval."""
    ids = sorted(a.keys() & b.keys())
    diffs = [b[i] - a[i] for i in ids]
    rng = random.Random(seed)
    means = sorted(statistics.fmean(rng.choices(diffs, k=len(diffs))) for _ in range(n))
    return statistics.fmean(diffs), means[int(0.025 * n)], means[int(0.975 * n) - 1]
