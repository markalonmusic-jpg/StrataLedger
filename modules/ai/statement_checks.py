"""The statement tie-out and the other checks (contract 4A.2 and 4A.3). Integer cents, no tolerance."""
from dataclasses import dataclass

from modules.ai import validator as V
from modules.ai.checks import pages_cleared_reason
from modules.ai.statement_validator import OUTSIDE_EITHER_WAY


@dataclass(frozen=True)
class StatementReason:
    code: str
    message: str


_HEADER_LABELS = {"institution_name": "bank name", "period_start": "period start", "period_end": "period end",
                  "beginning_balance": "beginning balance", "ending_balance": "ending balance",
                  "total_in": "printed total in", "total_out": "printed total out", "document_kind": "document kind"}
_LINE_LABELS = {"date": "date", "description": "description", "check_number": "check number",
                "balance_after": "balance", "amount": "amount"}
_ISSUES = {V.CUT: "was too long and was cut", V.UNREADABLE: "could not be read",
           V.AMBIGUOUS_DATE: "can be read two ways", V.PRINTED_MISMATCH: "does not agree with its printed text",
           V.FAR_DATE: "is more than 2 years from today"}


def money(cents):
    return f"{'-' if cents < 0 else ''}{abs(cents) // 100:,}.{abs(cents) % 100:02d}"


def signed(kind, line):
    """A bank balance rises with money in; a card balance rises with charges (out)."""
    up = "out" if kind == "card_statement" else "in"
    return line.amount_cents if line.direction == up else -line.amount_cents


def ties_out(header, lines):
    begin, end = (header.fields[n].value for n in ("beginning_balance", "ending_balance"))
    if begin is None or end is None:
        return False
    return begin + sum(signed(header.fields["document_kind"].value, line) for line in lines) == end


def statement_reasons(header, lines, account_last4):
    return tuple(_marks(header, lines) + _totals(header, lines) + _running(header, lines) + _period(header, lines)
                 + _account(header, account_last4))


def _marks(header, lines):
    reasons = [StatementReason(code, f"The {_HEADER_LABELS[name]} {_ISSUES[code]}.")
               for name, value in header.fields.items() for code in value.issues
               if name in _HEADER_LABELS and code != V.PAGE_RANGE]
    reasons += [StatementReason(code, _line_reason(i, key, code))
                for i, line in enumerate(lines, 1) for key, code in line.issues if code != V.PAGE_RANGE]
    cleared = sum(V.PAGE_RANGE in value.issues for value in header.fields.values()) + \
        sum(code == V.PAGE_RANGE for line in lines for _, code in line.issues)
    if cleared:                                     # once for the statement, never per value (live W-9 re-run)
        reasons.append(StatementReason(V.PAGE_RANGE, pages_cleared_reason(cleared)))
    return reasons


def _line_reason(i, key, code):
    if key == "date" and code == V.AMBIGUOUS_DATE:
        return f"The date of line {i} can be read two ways, and the statement period does not settle which."
    if key == "date" and code == OUTSIDE_EITHER_WAY:
        return f"The date of line {i} is outside the statement period, read either way."
    return f"The {_LINE_LABELS[key]} of line {i} {_ISSUES[code]}."


def _totals(header, lines):
    reasons = []
    for name, direction in (("total_in", "in"), ("total_out", "out")):
        printed = header.fields[name].value
        total = sum(line.amount_cents for line in lines if line.direction == direction)
        if printed is not None and printed != total:
            reasons.append(StatementReason(f"{name}_differs", f"The statement prints a total {direction} of "
                                           f"{money(printed)}, but its lines add up to {money(total)}."))
    return reasons


def _running(header, lines):
    """Starts from the beginning balance; lines that print no balance are carried to the next one that does."""
    kind, balance = header.fields["document_kind"].value, header.fields["beginning_balance"].value
    for line in lines:
        balance += signed(kind, line)
        if line.balance_after_cents is not None and line.balance_after_cents != balance:
            return [StatementReason("running_balance", f"The running balance does not follow at the line of "
                                    f"{line.date} for {money(line.amount_cents)}.")]
    return []


def _period(header, lines):
    start, end = header.fields["period_start"].value, header.fields["period_end"].value
    if start is None or end is None:
        return [StatementReason("period_unknown",
                                "The statement period was not read, so the line dates are not checked.")]
    return [StatementReason("date_outside_period", f"The line of {line.date} for {money(line.amount_cents)} is outside "
                            "the statement period.") for line in lines
            if not start <= line.date <= end and ("date", OUTSIDE_EITHER_WAY) not in line.issues]


def _account(header, account_last4):
    read = header.fields["account_last4"].value
    if account_last4 is not None and read == account_last4:
        return []
    if account_last4 is not None and read is not None:
        return [StatementReason("account_differs", f"The statement's account ends in {read}, not {account_last4}. "
                                "Confirm the account.")]
    return [StatementReason("confirm_account", "The last 4 digits could not be compared. Confirm the account.")]
