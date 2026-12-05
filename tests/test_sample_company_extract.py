"""The extracted sample data: it is current with the mockups, ties to the mockups' figures, and says where it does not."""
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import extract_sample_company as extractor  # noqa: E402

from tests.sample_company_world import extracted  # noqa: E402

MOCKUPS = Path(extractor.DEFAULT_MOCKUPS)


def trial_balance(through):
    names = {a["no"] for a in extracted("accounts")}
    balance = {no: 0 for no in names}
    for o in extracted("opening_balances"):
        balance[o["account"]] += o["cents"]
    for e in extracted("journal_entries"):
        if extractor._key(e["date"]) <= extractor._key(through):
            for ln in e["lines"]:
                balance[ln[0]] += ln[1] - ln[2]
    return balance


@pytest.mark.skipif(not MOCKUPS.is_dir(), reason="the mockup folder is not on this machine")
def test_data_files_are_current_with_the_mockups():
    assert extractor.main(["--check"]) == 0


def test_js_literal_parser():
    parse = lambda text: extractor.JsLiteral(text).value()                         # noqa: E731
    assert parse(r"{a:1,'b':[2,3,],/* c */ d:'x\'y', e:null, f:-4.5}") == {"a": 1, "b": [2, 3], "d": "x'y", "e": None, "f": -4.5}
    assert extractor.literal_after("var X=[['a',1],['b',2]];", "var X=") == [["a", 1], ["b", 2]]


def test_every_record_type_has_a_file_and_the_coverage_table_counts_it():
    coverage = {c["record_type"]: c for c in extracted("_coverage") if c["extracted"]}
    for kind, row in coverage.items():
        rows = extracted(kind)
        assert row["count"] == (extractor.count_nodes(rows) if kind in ("cost_codes", "dimensions") else len(rows)), kind
        assert row["sources"], kind
    assert {k: v["count"] for k, v in coverage.items() if k in ("companies", "accounts", "journal_entries", "customers", "vendors", "people")} == \
        {"companies": 3, "accounts": 38, "journal_entries": 32, "customers": 10, "vendors": 14, "people": 24}


def test_the_mockup_ledger_balances_and_ties_at_both_dates():
    for through in ("10/31/2026", "11/12/2026"):
        balance = trial_balance(through)
        assert sum(balance.values()) == 0
        assert balance["1310"] == 21485000                    # GL 1310 Inventory $214,850.00, cent for cent
    for e in extracted("journal_entries"):
        assert sum(l[1] for l in e["lines"]) == sum(l[2] for l in e["lines"]), e["no"]


def test_the_tie_check_lists_the_gaps_it_found_and_changes_no_amount():
    tie = extracted("_tie_check")
    assert tie["checks"]["GL 1310 Inventory at 11/12/2026"]["ok"] is True
    wip = tie["checks"]["GL 1200 underbilling at 10/31/2026 (WIP, JE-000407)"]
    assert (wip["expected"], wip["got"], wip["ok"]) == (6577500, 53525308, False)     # $65,775.00 expected; the entry gives $535,253.08
    assert len(tie["gaps"]) == 8, tie["gaps"]
    assert extractor.tie_check({k: extracted(k) for k in ("accounts", "opening_balances", "journal_entries",
                                                          "customers", "customer_invoices", "jobs")})["gaps"][:3] == tie["gaps"][:3]


def test_customer_amounts_agree_with_their_invoices():
    """A customer's open balance is the sum of its open invoices (so one changed amount in a data file is caught
    even when the mockup folder is not here)."""
    invoices = extracted("customer_invoices")
    for c in extracted("customers"):
        mine = [i for i in invoices if i["customer"] == c["code"]]
        assert c["open"] == sum(i["open_cents"] for i in mine), c["code"]
    assert sum(i["open_cents"] for i in invoices) == 34560000


def test_dates_stay_as_the_mockups_write_them():
    for e in extracted("journal_entries"):
        assert len(e["date"]) == 10 and e["date"][2] == "/" and e["date"].endswith("2026")
