"""The statement tie-out and the other checks (contract 4A.2 and 4A.3). Integer cents, no tolerance."""
from dataclasses import dataclass

from modules.ai import validator as V


@dataclass(frozen=True)
class StatementReason:
    code: str
    message: str


_HEADER_LABELS = {"institution_name": "bank name", "period_start": "period start", "period_end": "period end",
                  "beginning_balance": "beginning balance", "ending_balance": "ending balance",
                  "total_in": "printed total in", "total_out": "printed total out", "document_kind": "document kind"}
_LINE_LABELS = {"date": "date", "description": "description", "check_number": "check number",
                "balance_after": "balance", "amount": "amount", "page": "page number"}
_ISSUES = {V.CUT: "was too long and was cut", V.UNREADABLE: "could not be read",
           V.AMBIGUOUS_DATE: "can be read two ways", V.PRINTED_MISMATCH: "does not agree with its printed text",
           V.FAR_DATE: "is more than 2 years from today",
           V.PAGE_RANGE: "is given a page the file does not have"}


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
    reasons = [StatementReason(code, f"The {_HEADER_LABELS.get(name, 'account number')} {_ISSUES[code]}.")
               for name, value in header.fields.items() for code in value.issues
               if name in _HEADER_LABELS or code == V.PAGE_RANGE]
    reasons += [StatementReason(code, f"The {_LINE_LABELS[key]} of line {i} {_ISSUES[code]}.")
                for i, line in enumerate(lines, 1) for key, code in line.issues]
    return reasons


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
                            "the statement period.") for line in lines if not start <= line.date <= end]


def _account(header, account_last4):
    read = header.fields["account_last4"].value
    if account_last4 is not None and read == account_last4:
        return []
    if account_last4 is not None and read is not None:
        return [StatementReason("account_differs", f"The statement's account ends in {read}, not {account_last4}. "
                                "Confirm the account.")]
    return [StatementReason("confirm_account", "The last 4 digits could not be compared. Confirm the account.")]
