"""The reader test-set harness (contract section 7).

Runs a folder of cases through the provider port, the validator and the checks, and prints a score table:

    python -m tests.ai.harness                 (the bundled fixtures)
    python -m tests.ai.harness <folder>

A case is one JSON file in a group folder (vendor_bill, delivery_ticket, vendor_intake, poisoned):
    {"type_hint": null, "possible_duplicate": false,
     "replies": [<reply object>, {"__raw__": "<raw text>"}, ...],     one per provider call, in order
     "expect": {"outcome": "read" | "failure", "type": ..., "failure_kind": ..., "attempts": 1,
                "label": "All match" | "N to check", "check_codes": [...],
                "values": {"total": 460500, "lines[0].amount": 460500, "tin": "123456789"},
                "mapped": {"vendor_1099": true}}}

Replies are JSON fixtures, not real documents. A real provider can be passed to `run` later; the cases then hold
the expected fields and the documents sit beside them.
"""
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from modules.ai import fields as F
from modules.ai.provider import FakeProvider
from modules.ai.reader import read_document, summary_for
from modules.ai.vendor_intake import map_to_new_vendor

FIXTURES = Path(__file__).resolve().parent / "fixtures"
GROUPS = ("vendor_bill", "delivery_ticket", "vendor_intake", "poisoned")
RAW = "__raw__"
FAKE_FILE = b"%PDF-1.4 fixture"
TODAY = "2026-12-01"           # the fixtures' documents are dated around November 2026


@dataclass
class CaseResult:
    group: str
    name: str
    passed: bool
    problems: list
    provider_calls: int


def load_cases(folder=FIXTURES):
    folder = Path(folder)
    cases = []
    for group in GROUPS:
        for path in sorted((folder / group).glob("*.json")):
            cases.append((group, path.stem, json.loads(path.read_text(encoding="utf-8"))))
    return cases


def _reply_text(reply):
    if isinstance(reply, dict) and set(reply) == {RAW}:
        return reply[RAW]
    return json.dumps(reply)


def _value_at(read, path):
    """A value by path: "total", "lines[0].amount", "ready_mix.yards"."""
    node = read.fields
    for part in re.findall(r"[^.\[\]]+|\[\d+\]", path):
        node = node[int(part[1:-1])] if part.startswith("[") else node[part]
    value = node.value
    return value.reveal() if isinstance(value, F.TaxId) else value


def run_case(group, name, case, provider=None):
    expect = case["expect"]
    provider = provider or FakeProvider([_reply_text(r) for r in case["replies"]])
    outcome = read_document(provider, FAKE_FILE, "application/pdf", today=TODAY, type_hint=case.get("type_hint"))
    problems = []

    def same(what, got, wanted):
        if got != wanted:
            problems.append(f"{what}: got {got!r}, expected {wanted!r}")

    same("attempts", outcome.attempts, expect.get("attempts", 1))
    if expect["outcome"] == "failure":
        if outcome.ok:
            problems.append("expected a failure, got a read")
        else:
            same("failure kind", outcome.result.kind, expect["failure_kind"])
    elif not outcome.ok:
        problems.append(f"expected a read, got failure {outcome.result.kind}")
    else:
        read = outcome.result
        same("type", read.doc_type, expect["type"])
        summary = summary_for(read, possible_duplicate=case.get("possible_duplicate", False))
        same("label", summary.label, expect["label"])
        same("check codes", sorted(c.code for c in summary.checks), expect["check_codes"])
        for path, wanted in expect.get("values", {}).items():
            same(path, _value_at(read, path), wanted)
        if expect.get("mapped"):
            mapped = map_to_new_vendor(read, case.get("possible_duplicate", False)).fields
            for name_, wanted in expect["mapped"].items():
                got = mapped[name_].value
                same(f"mapped {name_}", got.reveal() if isinstance(got, F.TaxId) else got, wanted)
    calls = len(getattr(provider, "calls", []))
    return CaseResult(group, name, not problems, problems, calls)


def run(folder=FIXTURES, provider_for=None):
    """Every case in the folder. `provider_for(case)` may supply a real provider; by default the fake is used."""
    return [run_case(g, n, c, provider_for(c) if provider_for else None) for g, n, c in load_cases(folder)]


def score_table(results):
    lines = ["| Group | Cases | Passed | Failed |", "|---|---|---|---|"]
    for group in GROUPS:
        rows = [r for r in results if r.group == group]
        passed = sum(r.passed for r in rows)
        lines.append(f"| {group} | {len(rows)} | {passed} | {len(rows) - passed} |")
    passed = sum(r.passed for r in results)
    lines.append(f"| **all** | {len(results)} | {passed} | {len(results) - passed} |")
    for r in results:
        for problem in r.problems:
            lines.append(f"- {r.group}/{r.name}: {problem}")
    return "\n".join(lines)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    results = run(argv[0] if argv else FIXTURES)
    print(score_table(results))
    return 0 if all(r.passed for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
