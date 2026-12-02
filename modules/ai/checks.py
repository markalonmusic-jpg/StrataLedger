"""Checks that set "Check this", and the tray's count (contract sections 2.3, 3.3, 4.3; owner O17).

A check is a fixed code, the field it concerns and a plain reason. The tray label is worked out only from these:
"All match" or "N to check", with the reasons listed on hover. Nothing from the model about its own confidence is
accepted or stored (the reply schema has no place for it).

This module holds the checks that need nothing but the checked reply. The ones that need the books (vendor match,
PO and receipt match, duplicate bill, locked period, job required) arrive with the services in a later step and
add their own Check rows to the same list.
"""
from dataclasses import dataclass
from decimal import Decimal

from modules.ai import fields as F
from modules.ai import validator as V

ALL_MATCH = "All match"


@dataclass(frozen=True)
class Check:
    code: str
    field: object          # a field path such as "total" or "lines[2].amount", or None for the whole document
    reason: str            # a fixed sentence; never a value from the document


@dataclass(frozen=True)
class CheckSummary:
    label: str             # "All match" or "N to check"
    count: int
    reasons: tuple         # the reasons, in order, for the hover list
    checks: tuple

    @property
    def all_match(self):
        return self.count == 0


def summarize(checks):
    """The tray label for a list of checks. Repeated checks (same code and field) count once."""
    unique = tuple(dict.fromkeys(checks))
    count = len(unique)
    return CheckSummary(ALL_MATCH if count == 0 else f"{count} to check", count,
                        tuple(c.reason for c in unique), unique)


_ISSUE_REASONS = {
    V.CUT: "The text was longer than the field allows and was cut.",
    V.UNREADABLE: "This value could not be read from the document.",
    V.AMBIGUOUS_DATE: "The printed date can be read two ways; the company's date order was used.",
    V.PRINTED_MISMATCH: "The value read does not match the printed text.",
    V.FAR_DATE: "This date is far from today.",
    V.PLACEHOLDER: "The signature line holds only placeholder wording.",
}


def value_checks(read):
    """One Check per issue on a value, plus every required field the document did not show."""
    found = []
    doc = F.DOCUMENT_TYPES.get(read.doc_type)
    if doc is None:
        return found
    for entry in doc.fields:
        item = read.fields.get(entry.name)
        if isinstance(entry, F.ListField):
            for i, row in enumerate(item or []):
                found.extend(_issue_checks(row, f"{entry.name}[{i}]."))
        elif isinstance(entry, F.GroupField):
            found.extend(_issue_checks(item or {}, f"{entry.name}."))
        else:
            found.extend(_issue_checks({entry.name: item}, ""))
            if entry.required and not item.found:
                found.append(Check("required_missing", entry.name, "A required value was not found on the document."))
    for path, issue in read.notes:
        found.append(Check(issue, path.removeprefix("fields."), _ISSUE_REASONS.get(issue, "Check this value.")))
    cleared = _pages_cleared(read.fields)
    if cleared:
        found.append(Check(V.PAGE_RANGE, None, pages_cleared_reason(cleared)))
    return found


def pages_cleared_reason(count):
    """The one reason for every page the file does not have (live W-9 re-run): a count, never a value."""
    if count == 1:
        return "1 value was given a page the file does not have; its page was cleared."
    return f"{count} values were given a page the file does not have; their pages were cleared."


def _pages_cleared(item):
    if isinstance(item, V.CheckedValue):
        return int(V.PAGE_RANGE in item.issues)
    if isinstance(item, dict):
        return sum(_pages_cleared(value) for value in item.values())
    if isinstance(item, list):
        return sum(_pages_cleared(value) for value in item)
    return 0


def _issue_checks(values, prefix):
    """A cleared page is not a mark on its field; value_checks reports it once for the document."""
    return [Check(issue, prefix + name, _ISSUE_REASONS[issue])
            for name, value in values.items() for issue in value.issues if issue != V.PAGE_RANGE]


# --- Vendor bill ---------------------------------------------------------------------------------------------

def bill_checks(read):
    """Kind and arithmetic (contract 2.2 items 1 and 7): each line, the lines against a printed subtotal, and the
    total. A failed sum is always flagged, never corrected (contract section 7)."""
    found = []
    kind = read.fields["document_kind"].value
    if kind is not None and kind not in F.BILL_KINDS_THAT_BECOME_A_BILL:
        found.append(Check("not_a_bill", "document_kind",
                           "This looks like a statement, quote or order, not a bill; it can be kept as a supporting "
                           "document."))
    lines = read.fields["lines"]
    for i, line in enumerate(lines):
        qty, price, amount = line["quantity"].value, line["unit_price"].value, line["amount"].value
        if qty is not None and price is not None and amount is not None:
            if V.cents_of(str(Decimal(qty) * Decimal(price))) != amount:
                found.append(Check("line_math", f"lines[{i}].amount",
                                   "Quantity times unit price does not equal the line amount."))
    subtotal = read.fields["subtotal"].value
    if lines and subtotal is not None:              # owner 12/01 21:30: marked even when the total ties
        amounts = [line["amount"].value for line in lines]
        if None not in amounts and sum(amounts) != subtotal:
            found.append(Check("subtotal_math", "subtotal", "The lines do not add up to the subtotal."))
    total = read.fields["total"].value
    if total is not None:
        extras = [read.fields[name].value or 0 for name in ("tax_amount", "freight_amount")]
        if lines:
            amounts = [line["amount"].value for line in lines]
            parts = None if None in amounts else sum(amounts)
        else:
            parts = read.fields["subtotal"].value
        if parts is None:
            found.append(Check("total_unchecked", "total", "The lines could not be added up to check the total."))
        elif parts + sum(extras) != total:
            found.append(Check("total_math", "total", "The lines, tax and freight do not add up to the total."))
    return found


# --- Delivery ticket -----------------------------------------------------------------------------------------

def ticket_checks(read):
    """Notes on the ticket and on a line become a question to the PM (contract 3.3). The PO is never changed."""
    found = []
    yards = (read.fields.get("ready_mix") or {}).get("yards")
    delivered = any(line["quantity_delivered"].value is not None for line in read.fields["lines"])
    if not delivered and (yards is None or yards.value is None):     # no lines, or none delivered (prompts 9 and 10)
        found.append(Check("no_quantities", None, "No quantities were read."))
    if read.fields["notes_on_ticket"].value:
        found.append(Check("ticket_note", "notes_on_ticket",
                           "The ticket has a note (damage or shortage); ask the PM."))
    for i, line in enumerate(read.fields["lines"]):
        if line["condition_note"].value:
            found.append(Check("condition_note", f"lines[{i}].condition_note",
                               "A line has a condition note; ask the PM."))
    return found
