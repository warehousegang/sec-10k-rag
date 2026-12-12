"""Configurable retrieval pipeline, so every stage can be switched on and off and measured.

    question
      -> scope        companies and fiscal years named in the question -> filings to search
      -> decompose    one sub-search per filing in scope, results interleaved, so a comparison
                      of two companies (or two years) gets evidence from each
      -> retrieve     dense (pgvector) and/or sparse (BM25), each returning `depth` candidates
      -> fuse         reciprocal rank fusion when both are on
      -> rerank       cross-encoder over the fused candidates

Each hit carries per-stage scores and ranks in ``hit.debug`` for the retrieval trace.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from functools import lru_cache

import psycopg
from fastembed.rerank.cross_encoder import TextCrossEncoder

from tenk.embed import onnx_threads
from tenk.llm import CallStats
from tenk.retrieval.base import Hit
from tenk.retrieval.dense import DenseRetriever
from tenk.retrieval.llm_scope import LLMScopeResolver
from tenk.retrieval.query import QueryScope, ScopeResolver, without_other_companies
from tenk.retrieval.sparse import SparseRetriever

RRF_K = 60  # the constant from Cormack et al. (2009); damps the head of each ranking
RERANKERS = {
    "minilm": "Xenova/ms-marco-MiniLM-L-6-v2",
    "minilm12": "Xenova/ms-marco-MiniLM-L-12-v2",
    "bge": "BAAI/bge-reranker-base",
}


@lru_cache(maxsize=2)
def _cross_encoder(model: str) -> TextCrossEncoder:
    return TextCrossEncoder(model, threads=onnx_threads())


def rrf(rankings: dict[str, list[Hit]], k: int = RRF_K) -> list[Hit]:
    """Reciprocal rank fusion: score(d) = sum over rankings of 1 / (k + rank)."""
    fused: dict[int, Hit] = {}
    scores: dict[int, float] = {}
    for stage, hits in rankings.items():
        for rank, h in enumerate(hits, start=1):
            keep = fused.setdefault(h.chunk_id, h)
            keep.debug.update(h.debug)
            keep.debug[f"{stage}_rank"] = rank
            scores[h.chunk_id] = scores.get(h.chunk_id, 0.0) + 1.0 / (k + rank)
    out = sorted(fused.values(), key=lambda h: -scores[h.chunk_id])
    for h in out:
        h.score = scores[h.chunk_id]
        h.debug["rrf"] = round(h.score, 5)
    return out


def _interleave(groups: list[list[Hit]]) -> list[Hit]:
    out, seen = [], set()
    for i in range(max((len(g) for g in groups), default=0)):
        for g in groups:
            if i < len(g) and g[i].chunk_id not in seen:
                seen.add(g[i].chunk_id)
                out.append(g[i])
    return out


@dataclass
class PipelineConfig:
    chunker: str = "structured"
    dense: bool = True
    sparse: bool = False
    scope: str | None = None  # "rules" / "rules-soft" (query.py) or "llm" (llm_scope.py)
    decompose: bool = False
    rerank: str | None = None  # key of RERANKERS
    depth: int = 50  # candidates per retriever (and per sub-search)
    rerank_depth: int = 30

    @property
    def name(self) -> str:
        parts = ["hybrid" if self.dense and self.sparse else "dense" if self.dense else "bm25"]
        if self.scope:
            parts.append(
                {"rules": "filters", "rules-soft": "soft-filters"}.get(self.scope, "llm-scope")
            )
        if self.decompose:
            parts.append("decompose")
        if self.rerank:
            parts.append(f"rerank:{self.rerank}")
        return " + ".join(parts) + f" [{self.chunker}]"


@dataclass
class Trace:
    scope: dict = field(default_factory=dict)
    sub_searches: int = 1
    llm: CallStats = field(default_factory=CallStats)  # cost of LLM steps in this search
    timings_ms: dict[str, float] = field(default_factory=dict)  # stage -> wall time

    def time(self, stage: str, start: float) -> None:
        elapsed = (time.perf_counter() - start) * 1000
        self.timings_ms[stage] = round(self.timings_ms.get(stage, 0.0) + elapsed, 1)


class RetrievalPipeline:
    def __init__(self, conn: psycopg.Connection, config: PipelineConfig):
        self.config = config
        self.name = config.name
        self.dense = DenseRetriever(conn, config.chunker) if config.dense else None
        self.sparse = SparseRetriever(conn, config.chunker) if config.sparse else None
        resolvers = {
            "rules": ScopeResolver,
            "rules-soft": lambda conn: ScopeResolver(conn, soft_years=True),
            "llm": LLMScopeResolver,
        }
        self.resolver = resolvers[config.scope](conn) if config.scope else None
        self.last_trace = Trace()

    def _candidates(
        self, query: str, doc_ids: list[int] | None, preferred: list[int] | None = None
    ) -> list[Hit]:
        """Candidates from `doc_ids`. `preferred` filings get a second, restricted search
        whose ranking is fused in too, so they are favoured without excluding the rest."""
        c = self.config
        start = time.perf_counter()
        rankings = {}
        if self.dense:
            rankings["dense"] = self.dense.search(query, c.depth, doc_ids)
        if self.sparse:
            rankings["bm25"] = self.sparse.search(query, c.depth, doc_ids)
        if preferred and set(preferred) != set(doc_ids or []):
            if self.dense:
                rankings["dense_latest"] = self.dense.search(query, c.depth, preferred)
            if self.sparse:
                rankings["bm25_latest"] = self.sparse.search(query, c.depth, preferred)
        hits = rrf(rankings) if len(rankings) > 1 else next(iter(rankings.values()))
        self.last_trace.time("retrieve", start)
        if c.rerank:
            start = time.perf_counter()
            hits = self._rerank(query, hits[: c.rerank_depth])
            self.last_trace.time("rerank", start)
        return hits

    def _rerank(self, query: str, hits: list[Hit]) -> list[Hit]:
        if not hits:
            return hits
        docs = [f"{h.company} {h.fiscal_year} Form 10-K. {h.heading}\n{h.text}" for h in hits]
        scores = list(_cross_encoder(RERANKERS[self.config.rerank]).rerank(query, docs))
        for rank, (h, s) in enumerate(zip(hits, scores, strict=True), start=1):
            h.debug["pre_rerank_rank"] = rank
            h.debug["pre_rerank_score"] = round(h.score, 5)
            h.score = float(s)
            h.debug["rerank"] = round(h.score, 4)
        return sorted(hits, key=lambda h: -h.score)

    def search(self, query: str, k: int = 10) -> list[Hit]:
        start = time.perf_counter()
        scope = self.resolver.resolve(query) if self.resolver else QueryScope()
        self.last_trace = Trace(scope=scope.describe())
        self.last_trace.time("scope", start)
        if isinstance(self.resolver, LLMScopeResolver):
            self.last_trace.scope["llm_decision"] = self.resolver.last_decision
            self.last_trace.llm = self.resolver.last_stats
        if not scope.tickers:
            return self._candidates(query, None)[:k]
        preferred = scope.preferred_doc_ids
        if self.config.decompose and len(scope.all_doc_ids) > 1:
            # One sub-search per filing the question names ("2024 vs 2025"), or per company
            # when no year was given (its filings searched together, latest preferred).
            groups = []
            for ticker, ids in scope.doc_ids.items():
                sub_query = without_other_companies(query, ticker)
                pref = [d for d in preferred if d in ids]
                if pref:
                    groups.append(self._candidates(sub_query, ids, pref))
                else:
                    groups.extend(self._candidates(sub_query, [d]) for d in ids)
            self.last_trace.sub_searches = len(groups)
            return _interleave(groups)[:k]
        return self._candidates(query, scope.all_doc_ids, preferred)[:k]


# Named presets for `tenk eval --variant`, each a function of the chunker.
VARIANTS = {
    "dense": lambda c: PipelineConfig(chunker=c),
    "bm25": lambda c: PipelineConfig(chunker=c, dense=False, sparse=True),
    "hybrid": lambda c: PipelineConfig(chunker=c, sparse=True),
    "dense+filters": lambda c: PipelineConfig(chunker=c, scope="rules"),
    "bm25+filters": lambda c: PipelineConfig(chunker=c, dense=False, sparse=True, scope="rules"),
    "hybrid+filters": lambda c: PipelineConfig(chunker=c, sparse=True, scope="rules"),
    "hybrid+filters+decompose": lambda c: PipelineConfig(
        chunker=c, sparse=True, scope="rules", decompose=True
    ),
    "dense+filters+rerank": lambda c: PipelineConfig(chunker=c, scope="rules", rerank="minilm"),
    "hybrid+filters+rerank": lambda c: PipelineConfig(
        chunker=c, sparse=True, scope="rules", rerank="minilm"
    ),
    "hybrid+filters+decompose+rerank": lambda c: PipelineConfig(
        chunker=c, sparse=True, scope="rules", decompose=True, rerank="minilm"
    ),
    "hybrid+filters+decompose+rerank12": lambda c: PipelineConfig(
        chunker=c, sparse=True, scope="rules", decompose=True, rerank="minilm12"
    ),
    "hybrid+rerank": lambda c: PipelineConfig(chunker=c, sparse=True, rerank="minilm"),
    "hybrid+softfilters+rerank": lambda c: PipelineConfig(
        chunker=c, sparse=True, scope="rules-soft", rerank="minilm"
    ),
    "dense+softfilters": lambda c: PipelineConfig(chunker=c, scope="rules-soft"),
    "dense+llmscope": lambda c: PipelineConfig(chunker=c, scope="llm"),
    "hybrid+llmscope+rerank": lambda c: PipelineConfig(
        chunker=c, sparse=True, scope="llm", rerank="minilm"
    ),
}

# The best measured configuration (see README, "Retrieval ablations").
DEFAULT_VARIANT = "hybrid+filters+rerank"
