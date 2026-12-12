import pytest

from tenk.eval.golden import Evidence, matches, quote_coverage
from tenk.eval.metrics import hit_at_k, ndcg_at_k, recall_at_k, reciprocal_rank


def test_recall_and_hit():
    rel = [set(), {0}, {0}, set(), {1}]
    assert recall_at_k(rel, 2, 3) == 0.5
    assert recall_at_k(rel, 2, 5) == 1.0
    assert hit_at_k(rel, 1) == 0.0 and hit_at_k(rel, 2) == 1.0


def test_mrr():
    assert reciprocal_rank([set(), set(), {0}]) == pytest.approx(1 / 3)
    assert reciprocal_rank([set()]) == 0.0


def test_ndcg_counts_each_evidence_once():
    perfect = [{0}, {1}, set()]
    assert ndcg_at_k(perfect, 2, 10) == pytest.approx(1.0)
    redundant = [{0}, {0}, {1}]
    assert ndcg_at_k(redundant, 2, 10) < 1.0


def test_quote_matching_is_robust_to_formatting():
    passage = (
        "| Net sales | $4,200 | $3,750 |\nNet sales increased 12% to $4.2 billion in fiscal 2025."
    )
    assert quote_coverage("Net sales increased 12% to $4.2 billion", passage) == 1.0
    ev = Evidence("ACME", 2025, "net sales increased 12% to $4.2 billion in fiscal 2025")
    assert matches(ev, "ACME", 2025, passage)
    assert not matches(ev, "ACME", 2024, passage)


def test_quote_matching_ignores_sentence_final_periods():
    from tenk.eval.golden import quote_coverage

    passage = "As of 2025, we employed approximately 1,576,000 employees. We also use contractors."
    assert quote_coverage("we employed approximately 1,576,000 employees", passage) == 1.0
    assert quote_coverage("ratio was 14.6%", "the ratio was 14.6% at year end") == 1.0
