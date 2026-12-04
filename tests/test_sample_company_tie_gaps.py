"""The mockup data does not tie in eight places (Lane B tie check). Each gap is named here and expected to fail until the
mockup data is fixed (patch 14). Closing a gap makes its test pass unexpectedly, which fails loudly (strict xfail) so
this file is updated; a ninth gap fails the count."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import extract_sample_company as extractor  # noqa: E402

from tests.sample_company_world import extracted  # noqa: E402

GAPS = {
    "gl_1200_wip": "GL 1200 underbilling at 10/31/2026",
    "gl_2400_wip": "GL 2400 overbilling at 10/31/2026",
    "open_invoices_vs_gl_1110": "Open customer invoices in customer-data.js",
    "ri0001_billed": "Customer RI0001 billed",
    "ta0010_billed": "Customer TA0010 billed",
    "job_codes_missing": "Ledger lines use job codes not on the jobs list",
    "customers_stated_27": "customers.html says 27 customers",
    "jobs_stated_18": "jobs.html says 18 open jobs",
}


def gaps_now():
    data = {k: extracted(k) for k in ("accounts", "opening_balances", "journal_entries", "customers", "customer_invoices",
                                      "jobs")}
    gaps = extractor.tie_check(data)["gaps"]
    # The two "stated" counts come from the page text, which the extractor stores in _tie_check.json.
    gaps += [g for g in extracted("_tie_check")["gaps"] if g.startswith(("customers.html", "jobs.html"))]
    return gaps


def test_there_are_exactly_these_eight_gaps():
    gaps = gaps_now()
    unmatched = [g for g in gaps if not any(g.startswith(prefix) for prefix in GAPS.values())]
    assert not unmatched, f"a new gap: {unmatched}"
    assert len(gaps) == len(GAPS), gaps


@pytest.mark.xfail(strict=True, reason="mockup data gap; patch 14 fixes it, then remove this entry")
@pytest.mark.parametrize("name", sorted(GAPS))
def test_gap_is_closed(name):
    assert not any(g.startswith(GAPS[name]) for g in gaps_now())
