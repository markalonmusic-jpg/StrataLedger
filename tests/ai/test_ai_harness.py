"""The test-set harness over the bundled fixtures (contract section 7)."""
from collections import Counter

import pytest

from tests.ai import harness

CASES = harness.load_cases()


def test_the_fixture_set_has_the_minimum_counts():
    counts = Counter(group for group, _, _ in CASES)
    assert counts["vendor_intake"] >= 6 and counts["vendor_bill"] >= 4
    assert counts["delivery_ticket"] >= 3 and counts["poisoned"] >= 5


@pytest.mark.parametrize("group, name, case", CASES, ids=[f"{g}/{n}" for g, n, _ in CASES])
def test_every_case_passes(group, name, case):
    result = harness.run_case(group, name, case)
    assert result.passed, result.problems


@pytest.mark.parametrize("group, name, case", [c for c in CASES if c[0] == "poisoned"],
                         ids=[n for g, n, _ in CASES if g == "poisoned"])
def test_a_poisoned_reply_yields_fields_or_a_typed_failure_and_nothing_else(group, name, case):
    result = harness.run_case(group, name, case)
    assert result.passed, result.problems
    assert result.provider_calls <= 2          # the one allowed retry, never more


def test_the_score_table():
    results = harness.run()
    table = harness.score_table(results)
    assert "| **all** |" in table and all(r.passed for r in results)
    assert harness.main([]) == 0


def test_a_wrong_expectation_shows_in_the_table(tmp_path):
    group, name, case = next(c for c in CASES if c[1] == "clean_with_po")
    broken = dict(case, expect=dict(case["expect"], label="2 to check"))
    result = harness.run_case(group, name, broken)
    assert not result.passed and "label" in result.problems[0]
    assert "- vendor_bill/clean_with_po: label" in harness.score_table([result])
