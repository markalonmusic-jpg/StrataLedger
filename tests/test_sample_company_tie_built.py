"""The tie check on the BUILT books (read through the ledger service), not the data files (owner 12/04 00:22).
The data-file check stays in test_sample_company_extract.py."""
from datetime import date

import pytest

from tests.sample_company_world import book_balances, build_into, extracted, manual_entries

GL_1310 = 21485000                                   # $214,850.00 Inventory, from the mockups' trial balance


@pytest.fixture(scope="module")
def mockup(tmp_path_factory):
    return build_into(tmp_path_factory.mktemp("sample_tie_built"), date(2026, 11, 12))


@pytest.mark.parametrize("through", ["2026-10-31", "2026-11-12"])
def test_gl_1310_inventory_is_214850_in_the_built_wsb_books(mockup, through):
    assert book_balances(mockup, "WSB", through)["1310"] == GL_1310


def test_the_built_trial_balance_is_zero_and_the_other_companies_are_empty(mockup):
    for through in ("2026-10-31", "2026-11-12"):
        assert sum(book_balances(mockup, "WSB", through).values()) == 0
    for code in ("WSBAZ", "WEQ"):
        assert book_balances(mockup, code, "2026-11-12") == {}


def test_the_built_books_agree_with_the_data_files_at_both_dates(mockup):
    """The built balances are the opening balances plus the buildable entries to that date, from the data files."""
    from tests.test_sample_company_extract import trial_balance
    for through, mock_day in (("2026-10-31", "10/31/2026"), ("2026-11-12", "11/12/2026")):
        built = {k: v for k, v in book_balances(mockup, "WSB", through).items() if v}
        manual_only = {e["no"] for e in manual_entries()}
        # The data-file trial balance includes the documents the builder cannot make yet, so compare only the
        # accounts those entries do not touch, plus the exact figure of the entries that were built.
        expected = {o["account"]: o["cents"] for o in extracted("opening_balances")}
        for e in manual_entries():
            if e["date"] <= mock_day or _key(e["date"]) <= _key(mock_day):
                for ln in e["lines"]:
                    expected[ln[0]] = expected.get(ln[0], 0) + ln[1] - ln[2]
        assert built == {k: v for k, v in expected.items() if v}, through
        assert manual_only
        assert trial_balance(mock_day)["1310"] == built["1310"]


def _key(text):
    month, day, year = text.split("/")
    return (int(year), int(month), int(day))


@pytest.mark.xfail(strict=True, reason="mockup data gap (the 10/31 WIP entry): GL 1200 is not the $65,775.00 the page states")
def test_gl_1200_underbilling_at_10_31_is_65775_in_the_built_books(mockup):
    assert book_balances(mockup, "WSB", "2026-10-31")["1200"] == 6577500


def test_the_built_gl_1200_is_what_the_data_files_give(mockup):
    """Same figure the extractor's tie check reports ($535,253.08), so the gap is the data's, not the builder's."""
    assert book_balances(mockup, "WSB", "2026-10-31")["1200"] == 53525308
