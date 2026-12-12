from datetime import date

from tenk.retrieval.base import Hit
from tenk.retrieval.pipeline import _interleave, rrf
from tenk.retrieval.query import ScopeResolver, find_companies, find_years


def test_companies_are_found_by_common_name_in_order_of_mention():
    assert find_companies("Which had more employees, Alphabet or Meta?") == ["GOOGL", "META"]
    assert find_companies("Did Bank of America or Verizon employ more?") == ["BAC", "VZ"]
    assert find_companies("How did McDonald’s grow?") == ["MCD"]


def test_short_aliases_need_capitals_and_word_boundaries():
    assert find_companies("the ups and downs of demand") == []
    assert find_companies("How many employees does UPS have?") == ["UPS"]
    assert find_companies("a general merchandise retailer") == []


def test_years_flag_fiscal_labels():
    assert find_years("between fiscal 2025 and 2026") == [(2025, True), (2026, False)]


def test_two_digit_fiscal_years():
    assert find_years("Starbucks segment income in FY25") == [(2025, True)]
    assert find_years("results for fiscal '24 and FY'25") == [(2024, True), (2025, True)]
    assert find_years("a 25% increase") == []


class _Resolver(ScopeResolver):
    def __init__(self, soft_years: bool = False):
        self.soft_years = soft_years
        ends = {("MSFT", 2025): date(2025, 6, 30), ("MSFT", 2026): date(2026, 6, 30),
                ("KO", 2024): date(2024, 12, 31), ("KO", 2025): date(2025, 12, 31)}  # fmt: skip
        self.period_end = ends
        self.filings = {}
        for i, (t, y) in enumerate(sorted(ends)):
            self.filings.setdefault(t, {})[y] = i


def test_calendar_year_reaches_the_fiscal_year_that_covers_it():
    r = _Resolver()
    assert r.resolve("Microsoft headcount in 2025").filings == [("MSFT", 2025), ("MSFT", 2026)]
    assert r.resolve("Microsoft headcount in fiscal 2025").filings == [("MSFT", 2025)]
    assert r.resolve("Coca-Cola employees in 2025").filings == [("KO", 2025)]


def test_no_year_searches_every_filing_and_prefers_the_latest():
    r = _Resolver()
    s = r.resolve("How many people work at Coca-Cola?")
    assert s.filings == [("KO", 2024), ("KO", 2025)] and s.year_defaulted
    assert s.preferred_doc_ids == [r.filings["KO"][2025]]


def test_soft_years_prefer_the_named_filing_without_excluding_others():
    s = _Resolver(soft_years=True).resolve("Coca-Cola employees in 2024")
    assert s.filings == [("KO", 2024), ("KO", 2025)] and not s.year_defaulted
    assert s.preferred_doc_ids == [_Resolver().filings["KO"][2024]]


def _hit(i: int) -> Hit:
    return Hit(i, 0.0, "X", "X", 2025, "a", "1", "", 1, 1, "text", f"t{i}", "u")


def test_rrf_rewards_agreement_between_rankings():
    fused = rrf({"dense": [_hit(1), _hit(2), _hit(3)], "bm25": [_hit(3), _hit(4)]})
    assert fused[0].chunk_id == 3  # ranked by both
    assert fused[0].debug["dense_rank"] == 3 and fused[0].debug["bm25_rank"] == 1


def test_interleave_takes_turns_between_sub_searches():
    out = _interleave([[_hit(1), _hit(2)], [_hit(3), _hit(4)]])
    assert [h.chunk_id for h in out] == [1, 3, 2, 4]


def test_sub_queries_drop_the_other_company():
    from tenk.retrieval.query import without_other_companies

    q = "Which had more employees at the end of 2025, Alphabet or Meta?"
    assert (
        without_other_companies(q, "META")
        == "Which had more employees at the end of 2025, or Meta?"
    )


class _LLMResolver(_Resolver):
    def __init__(self, decision):
        super().__init__()
        self.system, self.decision = "", decision

    def resolve(self, question, prefer_latest=True):
        import tenk.retrieval.llm_scope as m

        class Fake:
            def json(_, **kw):
                return self.decision, m.CallStats()

        orig, m.get_llm = m.get_llm, lambda: Fake()
        try:
            return m.LLMScopeResolver.resolve(self, question, prefer_latest)
        finally:
            m.get_llm = orig


def test_llm_scope_filters_hard_only_when_certain():
    certain = _LLMResolver({"companies": ["KO"], "fiscal_years": [2024],
                            "year_certainty": "certain"}).resolve("q")
    assert certain.filings == [("KO", 2024)] and certain.preferred_doc_ids == []
    likely = _LLMResolver({"companies": ["KO"], "fiscal_years": [2024],
                           "year_certainty": "likely"}).resolve("q")
    assert likely.filings == [("KO", 2024), ("KO", 2025)]
    assert likely.preferred_doc_ids == [_Resolver().filings["KO"][2024]]


def test_llm_scope_ignores_unknown_tickers_and_defaults_to_latest():
    s = _LLMResolver({"companies": ["F", "KO"], "fiscal_years": [],
                      "year_certainty": "none"}).resolve("q")
    assert s.tickers == ["KO"] and s.year_defaulted
    assert s.preferred_doc_ids == [_Resolver().filings["KO"][2025]]
