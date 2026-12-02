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


def validate_lines(raw, pages, *, today, attempt=1, page_count=None, period=None):
    """`pages` is (first, last), the range asked for. `period` is (start, end) as read from the header, either part
    None when it was not read; it settles a line date that can be read two ways."""
    return _guarded(lambda: _lines(raw, pages, V._options("MDY", today, page_count), period), attempt)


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
    values = V._check_object(data["fields"], STATEMENT.fields, "fields", opts, [])
    values["account_last4"] = _last4(values["account_last4"])
    return Header(data["page_count"], values)


def _last4(checked):
    """Four digits or nothing. The printed text could hold a whole account number, so it is never kept."""
    page_issue = tuple(code for code in checked.issues if code == V.PAGE_RANGE)
    if checked.value is not None and re.fullmatch(r"[0-9]{4}", checked.value):
        return V.CheckedValue(checked.value, None, checked.page, True, (), page_issue)
    return V.CheckedValue(None, None, checked.page, checked.found, (),
                          ((V.UNREADABLE,) if checked.found else ()) + page_issue)


def _lines(raw, pages, opts, period=None):
    data = V._load_reply(raw)
    V._expect_keys(data, "reply", {"type", "lines"})
    if data["type"] != LINES_CODE:
        raise V._Refused("reply.type", "is not an allowed type")
    if not isinstance(data["lines"], list):
        raise V._Refused("reply.lines", "is not a list")
    return [_line(item, f"lines[{i}]", pages, opts, period) for i, item in enumerate(data["lines"])]


def _line_date(day, period):
    """A line has no printed text, so its second reading is the value with month and day swapped (live W-9 re-run).
    The reading inside the statement period is taken; when both or neither fit, the value stays and is marked."""
    read = date.fromisoformat(day)
    if read.day > 12 or read.day == read.month:
        return day, False
    other = date(read.year, read.day, read.month).isoformat()
    start, end = period or (None, None)
    if start is None or end is None:
        return day, True
    inside = [d for d in (day, other) if start <= d <= end]
    return (inside[0], False) if len(inside) == 1 else (day, True)


def _line(item, path, pages, opts, period=None):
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
    day, two_ways = _line_date(day, period)
    issues.extend(("date", code) for code in date_issues + ([V.AMBIGUOUS_DATE] if two_ways else []))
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
    return StatementLine(day, text("description", DESCRIPTION_MAX) or "", amount, item["direction"], check_number,
                         balance, page, tuple(issues))
