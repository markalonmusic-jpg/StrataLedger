"""Checks one part of a statement read: the header reply, or the lines of one page range (contract 4A).

The same boundary as validator.py, built from its helpers: unknown, missing and repeated keys are refused, digits are
0 to 9 only, money becomes integer cents, dates YYYY-MM-DD, control characters are stripped. Neither function raises to
the caller; a failure holds fixed phrases and paths, never reply text.

A line has no room for "no value": a line with no readable date or amount, an amount that is not above zero, or a page
outside the range asked for refuses the whole part.
"""
import re
from dataclasses import dataclass, replace
from datetime import date

from modules.ai import validator as V
from modules.ai.statement_fields import DIRECTIONS, LINE_KEYS, LINES_CODE, STATEMENT

DESCRIPTION_MAX = 500
OUTSIDE_EITHER_WAY = "date_outside_period"   # a line date outside the period read either way (one reason)
CHECK_NUMBER_MAX = 40


@dataclass(frozen=True, repr=False)
class Header:
    page_count: int
    fields: dict                  # name -> CheckedValue


@dataclass(frozen=True, repr=False)
class StatementLine:
    date: str
    description: str
    amount_cents: int             # always above zero; `direction` says which way
    direction: str                # in or out
    check_number: object          # text, or None when not printed
    balance_after_cents: object   # or None when not printed
    page: object                  # None when it is above the file's page count
    issues: tuple = ()            # (key, issue code)


def _guarded(check, attempt):
    try:
        return check()
    except V._Refused as refusal:
        return V.ReadFailure(refusal.kind, retry_allowed=attempt == 1 and refusal.kind in V.RETRYABLE,
                             detail=str(refusal))
    except Exception:  # noqa: BLE001  (the boundary: no reply can make the caller fail)
        return V.ReadFailure(V.INTERNAL, retry_allowed=False, detail="the reply could not be checked")


def validate_header(raw, *, today, date_order="MDY", attempt=1, page_count=None):
    """`page_count` is the file's own count when it is known; else the one in the reply is used."""
    return _guarded(lambda: _header(raw, V._options(date_order, today, page_count)), attempt)


def validate_lines(raw, pages, *, today, attempt=1, page_count=None):
    """`pages` is (first, last), the range asked for. A date that can be read two ways is settled later, over the
    whole statement (`settle_line_dates`)."""
    return _guarded(lambda: _lines(raw, pages, V._options("MDY", today, page_count)), attempt)


def _is_page(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1


def _header(raw, opts):
    data = V._load_reply(raw)
    V._expect_keys(data, "reply", {"type", "page_count", "fields"})
    if data["type"] != STATEMENT.code:
        raise V._Refused("reply.type", "is not an allowed type")
    if not _is_page(data["page_count"]):
        raise V._Refused("reply.page_count", "is not a page count")
    opts = replace(opts, page_count=opts.page_count or data["page_count"])
    values = V._ssn_masked(V._check_object(data["fields"], STATEMENT.fields, "fields", opts, []))
    values["account_last4"] = _last4(values["account_last4"])
    return Header(data["page_count"], values)


def _last4(checked):
    """Four digits or nothing. The printed text could hold a whole account number, so it is never kept."""
    page_issue = tuple(code for code in checked.issues if code == V.PAGE_RANGE)
    if checked.value is not None and re.fullmatch(r"[0-9]{4}", checked.value):
        return V.CheckedValue(checked.value, None, checked.page, True, (), page_issue)
    return V.CheckedValue(None, None, checked.page, checked.found, (),
                          ((V.UNREADABLE,) if checked.found else ()) + page_issue)


def _lines(raw, pages, opts):
    data = V._load_reply(raw)
    V._expect_keys(data, "reply", {"type", "lines"})
    if data["type"] != LINES_CODE:
        raise V._Refused("reply.type", "is not an allowed type")
    if not isinstance(data["lines"], list):
        raise V._Refused("reply.lines", "is not a list")
    return [_line(item, f"lines[{i}]", pages, opts) for i, item in enumerate(data["lines"])]


def settle_line_dates(lines, period):
    """A line has no printed text, so a date's second reading is the value with month and day swapped.

    If any line of the statement has a day above 12, that fixes the order for every line and nothing is swapped
    (build prompt 6, A4). Otherwise the reading inside `period` (start, end) is taken. When both fit, or the period was
    not read, the line keeps its value and is marked AMBIGUOUS_DATE; when neither fits, it keeps its value and is
    marked OUTSIDE_EITHER_WAY, one reason in place of two (A3)."""
    if any(date.fromisoformat(line.date).day > 12 for line in lines):
        return list(lines)
    return [_settled(line, period or (None, None)) for line in lines]


def _settled(line, period):
    read = date.fromisoformat(line.date)
    if read.day == read.month:
        return line
    other = date(read.year, read.day, read.month).isoformat()
    start, end = period
    if start is None or end is None:
        return replace(line, issues=line.issues + (("date", V.AMBIGUOUS_DATE),))
    inside = [d for d in (line.date, other) if start <= d <= end]
    if len(inside) == 1:
        return replace(line, date=inside[0])
    code = V.AMBIGUOUS_DATE if inside else OUTSIDE_EITHER_WAY
    return replace(line, issues=line.issues + (("date", code),))


def _line(item, path, pages, opts):
    V._expect_keys(item, path, set(LINE_KEYS))
    for key in LINE_KEYS:
        if key != "page" and not isinstance(item[key], str):
            raise V._Refused(f"{path}.{key}", "is not text")
    if not _is_page(item["page"]) or not pages[0] <= item["page"] <= pages[1]:
        raise V._Refused(f"{path}.page", "is outside the page range asked for")
    if item["direction"] not in DIRECTIONS:
        raise V._Refused(f"{path}.direction", "is not one of the allowed choices")
    issues = []

    def text(key, limit):
        found = []
        cleaned = V._clean_text(item[key], limit, found)
        issues.extend((key, code) for code in found)
        return cleaned

    amount = V._money_cents(text("amount", 60))
    if amount is None or amount <= 0:
        raise V._Refused(f"{path}.amount", "is not an amount above zero")
    date_issues = []
    day, _ = V._date(item["date"], None, (), opts, date_issues)
    if day is None:
        raise V._Refused(f"{path}.date", "is not a date")
    issues.extend(("date", code) for code in date_issues)
    balance_text = text("balance_after", 60)
    balance = V._money_cents(balance_text)
    if balance_text is not None and balance is None:
        issues.append(("balance_after", V.UNREADABLE))
    check_number = text("check_number", CHECK_NUMBER_MAX)
    if check_number is not None and V._has_other_digits(check_number):
        check_number = None
        issues.append(("check_number", V.UNREADABLE))
    page_issues = []
    page = V._page_or_none(item["page"], opts, page_issues)
    issues.extend(("page", code) for code in page_issues)
    description = V._mask_ssn(text("description", DESCRIPTION_MAX)) or ""
    return StatementLine(day, description, amount, item["direction"], check_number,
                         balance, page, tuple(issues))
