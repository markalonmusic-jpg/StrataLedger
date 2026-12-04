"""May the assistant post a document it read, with origin Agent? (build prompt 8, Part C; owner 12/01 8:40 PM and
11:50 PM). A pure decision beside banklines.may_post_automatically; nothing calls it yet, as there is no posting
service. It decides only whether a bill drafted from a read may be posted without a person; it never pays and never
approves: a posted bill still waits for payment by a person, and an entry the approval matrix would hold is refused
here, so the assistant never stands in for an approver.

    may_assistant_post(record, control, *, books) -> (True, "") or (False, the first reason)

True only when all hold, checked in this order (the record's kind first, as nothing else can be read from a bank
line):
    1. the record is a document read that becomes a bill (a vendor bill read as an invoice or a credit); never a
       bank line: the assistant's coding guesses on bank lines wait for a person (owner 11:50 PM). A receipt read
       type does not exist yet; when it does it joins here.
    2. the assistant add-on is on in the company (owner kept this refusal, 12/04);
    3. the company control "The assistant may post documents it read" is on (off by default, in every company);
    4. when Bill approval is on in the company, the bill's total, as a positive amount, is at or under the per-entry
       limit (default $500.00); with Bill approval off there is no dollar limit (owner 12/04 01:15);
    5. every check passed: no "Check this" of any kind on the read, page notes included, and none from the books;
    6. the period is open and not locked;
    7. the approval matrix would not require approval.
Each fact about the books defaults to the answer that blocks.
"""
from dataclasses import dataclass

from modules.ai import fields as F
from modules.ai import validator as V
from modules.ai.banklines import BankLine
from modules.ai.reader import summary_for

DEFAULT_LIMIT_CENTS = 50_000          # $500.00


@dataclass(frozen=True)
class AssistantPostControl:
    """The company control, from Company Settings > Controls when it exists, and whether the assistant add-on is
    on. Both off by default."""
    on: bool = False
    addon_on: bool = False
    limit_cents: int = DEFAULT_LIMIT_CENTS


@dataclass(frozen=True)
class AssistantPostBooks:
    """What the books say, from the services when they exist. Each defaults to the answer that blocks."""
    period_open: bool = False
    period_locked: bool = True
    needs_approval: bool = True
    bill_approval_on: bool = True      # the company's Bill approval setting; the dollar limit applies only when on
    book_checks_passed: bool = False   # the checks that need the books: vendor match, duplicate bill, PO, job


NOT_A_DOCUMENT = "Only bills and credits the assistant read can post automatically."      # owner 12/04 02:55
ADDON_OFF = "The assistant can't post while the assistant add-on is off."
BANK_LINE = "A bank line is never posted by the assistant; its coding waits for a person."
CONTROL_OFF = "The assistant may not post documents in this company."
NO_AMOUNT = "The bill's total could not be read."
OVER_LIMIT = "The amount is over the assistant's posting limit."
CHECKS = "The read has something to check."
PERIOD_CLOSED = "The period is closed or locked."
NEEDS_APPROVAL = "The approval matrix needs an approver for this entry."


def may_assistant_post(record, control, *, books):
    if isinstance(record, BankLine):
        return False, BANK_LINE
    if not (isinstance(record, V.CheckedRead) and record.doc_type == F.VENDOR_BILL.code
            and _value(record, "document_kind") in F.BILL_KINDS_THAT_BECOME_A_BILL):
        return False, NOT_A_DOCUMENT
    if not control.addon_on:
        return False, ADDON_OFF
    if not control.on:
        return False, CONTROL_OFF
    total = _value(record, "total")
    if not isinstance(total, int) or isinstance(total, bool):
        return False, NO_AMOUNT
    if books.bill_approval_on and abs(total) > control.limit_cents:
        return False, OVER_LIMIT
    if summary_for(record).count or not books.book_checks_passed:
        return False, CHECKS
    if not books.period_open or books.period_locked:
        return False, PERIOD_CLOSED
    if books.needs_approval:
        return False, NEEDS_APPROVAL
    return True, ""


def _value(record, name):
    item = record.fields.get(name)
    return item.value if isinstance(item, V.CheckedValue) else None
