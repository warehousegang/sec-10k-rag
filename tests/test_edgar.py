from tenk.ingest.edgar import Filing, fiscal_year_offsets


def _filing(report_date: str, focus: int | None) -> Filing:
    return Filing("X", 1, "X Corp", "10-K", "a", "2026-03-01", report_date, "x.htm", focus)


def test_fiscal_year_follows_the_company_convention_not_one_bad_tag():
    # Salesforce-style: label = calendar year of the January year-end, one filing mis-tagged.
    filings = [
        _filing("2026-01-31", 2025),
        _filing("2025-01-31", 2025),
        _filing("2024-01-31", 2024),
    ]
    assert fiscal_year_offsets(filings) == 0
    # Home Depot-style: label = previous calendar year.
    filings = [
        _filing("2026-02-01", 2025),
        _filing("2025-02-02", 2024),
        _filing("2024-01-28", 2023),
    ]
    assert fiscal_year_offsets(filings) == -1


def test_untagged_filings_default_to_the_period_end_year():
    assert fiscal_year_offsets([_filing("2025-12-31", None)]) == 0
