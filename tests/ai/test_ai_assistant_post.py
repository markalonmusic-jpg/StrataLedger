"""Build prompt 8, Part C: may the assistant post a document it read (owner 12/01 8:40 PM and 11:50 PM). A pure
decision; nothing calls it yet. Bank lines never post with origin Agent; it never pays or approves."""
import ast
import json
from dataclasses import replace
from pathlib import Path

import pytest

from modules.ai import assistant_post as AP
from modules.ai import banklines as B
from modules.ai.reader import summary_for
from tests.ai.test_ai_test_set_fixes import bill_fields, bill_line, nf, read, reply, ticket_fields, v

ON = AP.AssistantPostControl(on=True, addon_on=True)
CLEAR = AP.AssistantPostBooks(period_open=True, period_locked=False, needs_approval=False, book_checks_passed=True)


def bill(amount="240.00", **changes):
    fields = bill_fields(total=v(amount), lines=[bill_line(quantity="1", unit_price=amount, amount=amount)], **changes)
    return read(reply(fields=fields))


def test_the_owners_examples():
    assert summary_for(bill()).count == 0
    assert AP.may_assistant_post(bill(), ON, books=CLEAR) == (True, "")                          # $240.00 posts
    assert AP.may_assistant_post(bill("610.00"), ON, books=CLEAR) == (False, AP.OVER_LIMIT)    # $610.00 waits
    amber = bill(bill_date=v("2026-12-11", "11/12/2026"))                                       # one "Check this"
    assert summary_for(amber).count == 1
    assert AP.may_assistant_post(amber, ON, books=CLEAR) == (False, AP.CHECKS)
    line = B.BankLine("2026-11-10", "SQ *JOES SUPPLY", 24_000, "out", bank_account_id=7)
    assert B.propose_coding(line, B.BankLinePorts(
        matches=B.InMemoryMatches(), rules=B.InMemoryRules(), history=B.InMemoryHistory(),
        lookup=lambda merchant: "building_materials")).basis == B.ASSISTANT
    assert AP.may_assistant_post(line, ON, books=CLEAR) == (False, AP.BANK_LINE)              # never, any setting


def test_the_defaults_block():
    control, books = AP.AssistantPostControl(), AP.AssistantPostBooks()
    assert (control.on, control.addon_on, control.limit_cents) == (False, False, 50_000)
    assert (books.period_open, books.period_locked, books.needs_approval, books.book_checks_passed) == \
        (False, True, True, False)
    assert AP.may_assistant_post(bill(), control, books=CLEAR) == (False, AP.ADDON_OFF)
    assert AP.may_assistant_post(bill(), replace(control, addon_on=True), books=CLEAR) == (False, AP.CONTROL_OFF)
    assert AP.may_assistant_post(bill(), ON, books=books)[0] is False


def test_the_limit_is_at_or_under():
    assert AP.may_assistant_post(bill("500.00"), ON, books=CLEAR) == (True, "")
    assert AP.may_assistant_post(bill("500.01"), ON, books=CLEAR) == (False, AP.OVER_LIMIT)
    assert AP.may_assistant_post(bill("50.00"), replace(ON, limit_cents=4_999), books=CLEAR) == (False, AP.OVER_LIMIT)


def test_a_credit_counts_by_its_size():
    credit = bill("(610.00)", document_kind=v("credit"))
    assert AP.may_assistant_post(credit, ON, books=CLEAR) == (False, AP.OVER_LIMIT)
    assert AP.may_assistant_post(bill("(240.00)", document_kind=v("credit")), ON, books=CLEAR) == (True, "")


@pytest.mark.parametrize("change, reason", [
    ({"period_open": False}, AP.PERIOD_CLOSED),
    ({"period_locked": True}, AP.PERIOD_CLOSED),
    ({"needs_approval": True}, AP.NEEDS_APPROVAL),
    ({"book_checks_passed": False}, AP.CHECKS),
])
def test_each_fact_from_the_books_blocks(change, reason):
    assert AP.may_assistant_post(bill(), ON, books=replace(CLEAR, **change)) == (False, reason)


def test_a_page_note_is_a_check_too():
    fields = bill_fields(total=v("240.00"), lines=[bill_line(quantity="1", unit_price="240.00", amount="240.00")],
                         vendor_name=v("Sunbelt", page=7))
    noted = read(reply(fields=fields), page_count=3)
    assert [c.code for c in summary_for(noted).checks] == ["page_range"]
    assert AP.may_assistant_post(noted, ON, books=CLEAR) == (False, AP.CHECKS)


def test_no_total_is_not_posted():
    no_total = read(reply(fields=bill_fields(total=nf(), lines=[bill_line(quantity="1", unit_price="240.00",
                                                                          amount="240.00")])))
    assert AP.may_assistant_post(no_total, ON, books=CLEAR) == (False, AP.NO_AMOUNT)


@pytest.mark.parametrize("kind", ["statement", "quote", "order_confirmation", "other"])
def test_a_bill_read_that_does_not_become_a_bill_is_not_posted(kind):
    assert AP.may_assistant_post(bill(document_kind=v(kind)), ON, books=CLEAR) == (False, AP.NOT_A_DOCUMENT)


def test_only_a_bill_read_ticket_and_intake_and_other_records_are_not():
    ticket = read(json.dumps({"type": "delivery_ticket", "fields": ticket_fields()}), "delivery_ticket")
    assert AP.may_assistant_post(ticket, ON, books=CLEAR) == (False, AP.NOT_A_DOCUMENT)
    assert AP.may_assistant_post({"total": 1}, ON, books=CLEAR) == (False, AP.NOT_A_DOCUMENT)
    assert AP.may_assistant_post(None, ON, books=CLEAR) == (False, AP.NOT_A_DOCUMENT)


def test_a_bank_line_never_posts_whatever_its_basis_or_the_settings():
    line = B.BankLine("2026-11-10", "CHECK 1043", 100, "out", check_number="1043")
    for control in (ON, replace(ON, limit_cents=10**9), AP.AssistantPostControl()):
        assert AP.may_assistant_post(line, control, books=CLEAR) == (False, AP.BANK_LINE)


def test_it_never_pays_or_approves_and_writes_nothing():
    """The decision returns (bool, sentence) only; the module imports no service and calls nothing that writes."""
    source = Path(AP.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | \
        {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert not any(m.startswith("modules.services") or m == "modules.database" for m in imported)
    called = {getattr(n.func, "attr", None) or getattr(n.func, "id", None) for n in ast.walk(tree)
              if isinstance(n, ast.Call)}
    assert not called & {"pay", "approve", "post", "post_entry", "submit_for_approval", "execute", "commit"}
    result = AP.may_assistant_post(bill(), ON, books=CLEAR)
    assert isinstance(result, tuple) and len(result) == 2
