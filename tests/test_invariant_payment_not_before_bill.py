"""INV-AP1: an application to a bill is never dated before the bill, or before the payment or credit itself.

Owner 2026-12-04 12:56 (early payments are accepted) and 14:12 (the INV-AP1 wording): the check is on the
application date (payment_allocation.applied_date), strict ISO, before anything is written. A payment or vendor credit
keeps its own date; a payment dated before its bill works like a deposit until it is applied. Example: a $2,000 check
dated 3/9 applied on 3/9 to a 3/10 bill is refused; applied on 3/10 it saves and keeps 3/9.
"""

import pytest

from modules.services import ledger
from modules.services.errors import ValidationError
from tests import ledger_helpers as lh
from tests.authz_world import world  # noqa: F401
from tests.test_ledger_posting import env, keyed, snapshot  # noqa: F401
from tests.test_payments import allocate, pay, payment, plain_line, post_entry, side_line  # noqa: F401


def _dated(pay, kind, amount, day):
    """A posted bill or vendor credit whose document date and entry date are `day`."""
    bill = kind == "bill"
    entry_id = post_entry(pay, "Bill", [
        plain_line(pay, "expense", amount, bill),
        side_line(pay, "ap", amount, not bill, pay.vendor),
    ], entry_date=day)
    with pay._company("PARENT") as conn:
        record = lh.make_invoice(conn, itype="Bill" if bill else "Credit Memo", ledger_side="Purchase",
                                 contact_id=pay.vendor, lines=((1, amount),))
        conn.execute("UPDATE invoice SET issue_date = ? WHERE invoice_id = ?", (day, record))
        lh.send_invoice(conn, record, entry_id=entry_id)
    return record


@pytest.fixture
def no_write(monkeypatch):
    """Records every ledger write allocate attempts, so a refusal can prove it came before any write."""
    calls = []
    real = ledger.create_document_entry

    def spy(*args, **kwargs):
        calls.append(kwargs.get("entry_date"))
        return real(*args, **kwargs)

    monkeypatch.setattr(ledger, "create_document_entry", spy)
    return calls


def _refused_with_nothing_written(pay, no_write, source, bill, amount, applied_date, match):
    before = snapshot(pay)
    no_write.clear()                            # the setup's own bill and payment entries
    with pytest.raises(ValidationError, match=match):
        allocate(pay, source, ("invoice", bill), amount, applied_date=applied_date)
    assert no_write == []                       # refused before the application entry was even attempted
    assert snapshot(pay) == before
    assert pay.rows("PARENT", "SELECT * FROM payment_allocation") == []


def test_invariant_payment_not_before_bill(pay, no_write):
    """A payment dated the day before its bill, applied on its own date, is refused; one on the bill date saves."""
    issue_date = "2026-03-10"
    amount = 125_000
    bill = _dated(pay, "bill", amount, issue_date)
    earlier = payment(pay, "Made", amount=amount, date="2026-03-09")
    same_day = payment(pay, "Made", amount=amount, date=issue_date)

    _refused_with_nothing_written(pay, no_write, ("payment", earlier), bill, amount, "2026-03-09",
                                  r"applied date is before the date of (the )?bill")

    result = allocate(pay, ("payment", same_day), ("invoice", bill), amount, applied_date=issue_date)
    [row] = pay.rows("PARENT", "SELECT payment_id, invoice_id, amount_applied_cents, applied_date "
                               "FROM payment_allocation")
    assert row == {"payment_id": same_day, "invoice_id": bill, "amount_applied_cents": amount,
                   "applied_date": issue_date}
    assert result["target_status"] == "Paid"


def test_a_vendor_prepayment_keeps_its_own_date_and_applies_on_the_bill_date(pay):
    """Owner 2026-12-04 08:10: a deposit paid 3/1 is applied to a bill dated 3/15 and keeps 3/1."""
    bill = _dated(pay, "bill", 50_000, "2026-03-15")
    deposit = payment(pay, "Made", amount=50_000, date="2026-03-01")
    deposit_entry = pay.rows("PARENT", "SELECT entry_id FROM payment WHERE payment_id = ?", (deposit,))[0]["entry_id"]

    result = allocate(pay, ("payment", deposit), ("invoice", bill), 50_000, applied_date="2026-03-15")

    [row] = pay.rows("PARENT", "SELECT payment_id, invoice_id, amount_applied_cents, applied_date "
                               "FROM payment_allocation")
    assert row == {"payment_id": deposit, "invoice_id": bill, "amount_applied_cents": 50_000,
                   "applied_date": "2026-03-15"}
    [kept] = pay.rows("PARENT", "SELECT payment_date, entry_id FROM payment WHERE payment_id = ?", (deposit,))
    assert kept == {"payment_date": "2026-03-01", "entry_id": deposit_entry}
    assert pay.rows("PARENT", "SELECT entry_date FROM journal_entry WHERE entry_id = ?",
                    (deposit_entry,)) == [{"entry_date": "2026-03-01"}]
    assert pay.rows("PARENT", "SELECT entry_date FROM journal_entry WHERE entry_id = ?",
                    (result["application_entry_id"],)) == [{"entry_date": "2026-03-15"}]


def test_a_vendor_prepayment_application_dated_before_the_bill_is_refused(pay, no_write):
    """The same 3/1 deposit applied on 3/14 to the 3/15 bill is refused and nothing is written."""
    bill = _dated(pay, "bill", 50_000, "2026-03-15")
    deposit = payment(pay, "Made", amount=50_000, date="2026-03-01")
    _refused_with_nothing_written(pay, no_write, ("payment", deposit), bill, 50_000, "2026-03-14",
                                  r"applied date is before the date of (the )?bill")


def test_the_2000_check_dated_3_9_is_refused_on_3_9_and_saves_on_3_10_keeping_its_date(pay, no_write):
    """Owner 12:56 and 14:12: a $2,000 check dated 3/9, applied on 3/9 to a 3/10 bill, is refused with nothing
    written; applied on 3/10 it saves, and the check keeps 3/9 and its own entry."""
    bill = _dated(pay, "bill", 200_000, "2026-03-10")
    check = payment(pay, "Made", amount=200_000, date="2026-03-09")
    check_entry = pay.rows("PARENT", "SELECT entry_id FROM payment WHERE payment_id = ?", (check,))[0]["entry_id"]

    _refused_with_nothing_written(pay, no_write, ("payment", check), bill, 200_000, "2026-03-09",
                                  r"applied date is before the date of (the )?bill")

    result = allocate(pay, ("payment", check), ("invoice", bill), 200_000, applied_date="2026-03-10")
    [row] = pay.rows("PARENT", "SELECT payment_id, invoice_id, amount_applied_cents, applied_date "
                               "FROM payment_allocation")
    assert row == {"payment_id": check, "invoice_id": bill, "amount_applied_cents": 200_000,
                   "applied_date": "2026-03-10"}
    assert pay.rows("PARENT", "SELECT payment_date, entry_id FROM payment WHERE payment_id = ?",
                    (check,)) == [{"payment_date": "2026-03-09", "entry_id": check_entry}]
    assert pay.rows("PARENT", "SELECT entry_date FROM journal_entry WHERE entry_id = ?",
                    (check_entry,)) == [{"entry_date": "2026-03-09"}]
    assert pay.rows("PARENT", "SELECT entry_date FROM journal_entry WHERE entry_id = ?",
                    (result["application_entry_id"],)) == [{"entry_date": "2026-03-10"}]
    assert result["target_status"] == "Paid"


def test_a_draft_payment_applied_before_the_bill_is_refused_with_nothing_written(pay, no_write):
    """A draft (unposted) payment goes through the same check: dated and applied 3/9 to a 3/10 bill it is refused
    with no allocation row; applied on 3/10 it saves (a draft source posts no application entry)."""
    bill = _dated(pay, "bill", 10_000, "2026-03-10")
    draft = payment(pay, "Made", amount=10_000, date="2026-03-09", posted=False)

    _refused_with_nothing_written(pay, no_write, ("payment", draft), bill, 10_000, "2026-03-09",
                                  r"applied date is before the date of (the )?bill")

    result = allocate(pay, ("payment", draft), ("invoice", bill), 10_000, applied_date="2026-03-10")
    assert result["application_entry_id"] is None
    [row] = pay.rows("PARENT", "SELECT payment_id, applied_date FROM payment_allocation")
    assert row == {"payment_id": draft, "applied_date": "2026-03-10"}


@pytest.mark.parametrize("bad", [
    "2026-03-9",                # lexically after "2026-03-10", so a plain string compare would let it through
    "2026-3-20",
    "03/20/2026",
    "2026-02-30",
    "2026-03-20T00:00:00",
    " 2026-03-20",
    "",
    None,
    20260320,
    "20260320",                 # Python 3.11's date.fromisoformat accepts this; only the strict pattern refuses it
    "2026-W12-5",               # likewise (an ISO week date)
])
def test_a_bad_applied_date_is_refused_with_nothing_written(pay, no_write, bad):
    """Strict ISO dates only: anything else is refused before any read or write."""
    bill = _dated(pay, "bill", 40_000, "2026-03-10")
    made = payment(pay, "Made", amount=40_000, date="2026-03-10")
    _refused_with_nothing_written(pay, no_write, ("payment", made), bill, 40_000, bad,
                                  r"applied date must be a date like")


def test_a_vendor_credit_keeps_its_own_date_and_applies_on_a_later_date(pay):
    """INV-AP1 (owner 2026-11-28): a $300.00 credit dated 10/02 applies on 10/20 to a bill dated 10/15."""
    bill = _dated(pay, "bill", 80_000, "2026-10-15")
    credit = _dated(pay, "vendor_credit", 30_000, "2026-10-02")
    allocate(pay, ("credit_memo", credit), ("invoice", bill), 30_000, applied_date="2026-10-20")
    [row] = pay.rows("PARENT", "SELECT credit_memo_id, invoice_id, amount_applied_cents FROM payment_allocation")
    assert row == {"credit_memo_id": credit, "invoice_id": bill, "amount_applied_cents": 30_000}
    with pay._company("PARENT") as conn:
        assert conn.execute("SELECT issue_date FROM invoice WHERE invoice_id = ?", (credit,)).fetchone()[0] == "2026-10-02"


def test_a_vendor_credit_application_dated_before_the_bill_is_refused(pay):
    """INV-AP1: the same credit applied on 10/10 to the 10/15 bill is refused and nothing is written."""
    bill = _dated(pay, "bill", 80_000, "2026-10-15")
    credit = _dated(pay, "vendor_credit", 30_000, "2026-10-02")
    before = snapshot(pay)
    with pytest.raises(ValidationError, match="applied date.*before.*bill"):
        allocate(pay, ("credit_memo", credit), ("invoice", bill), 30_000, applied_date="2026-10-10")
    assert snapshot(pay) == before
    assert pay.rows("PARENT", "SELECT * FROM payment_allocation") == []


def test_a_vendor_credit_applied_before_its_own_date_is_refused(pay, no_write):
    """Owner 14:12: an application can't be dated before the credit itself. A credit dated 10/20, applied on 10/19 to
    a bill dated 10/15, is refused with nothing written, though 10/19 is after the bill."""
    bill = _dated(pay, "bill", 80_000, "2026-10-15")
    credit = _dated(pay, "vendor_credit", 30_000, "2026-10-20")
    _refused_with_nothing_written(pay, no_write, ("credit_memo", credit), bill, 30_000, "2026-10-19",
                                  r"applied date is before the date of the vendor credit \(2026-10-20\)")
