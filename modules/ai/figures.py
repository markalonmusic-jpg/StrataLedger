"""The figure check on every chat answer (build prompt 22, Part B; roadmap section 10: the model never types a figure
the books don't hold).

    unsourced(answer, sources, *, today, date_order="MDY") -> the answer's figures that have no source, in order

Before an answer is shown, every money amount, percent, count, number and date in it must appear in that question's
look-up results (the app's totals and counts included), in the person's question, or be today's date. Formatting
does not matter: "7,295.00", "$7,295" and "7295.00" are the same figure, "68%" matches "68.00", a sign is ignored
(a bank line of -38.12 may be called 38.12), and a date is the same date in any of its usual spellings
("2026-12-20", "12/20/2026", "Dec 20, 2026", "December 20", "20 December 2026"); a date written without a year
matches a source date on that month and day. A list marker at the start of a line ("1." or "2)") is not a figure.
Words for numbers ("two") are not checked; the app's counts are there for the model to use.
"""
import re
from datetime import date
from decimal import Decimal, InvalidOperation

_MONTH_NAMES = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
                "november", "december")
_MONTH_NUMBERS = {**{name: n for n, name in enumerate(_MONTH_NAMES, 1)},
                  **{name[:3]: n for n, name in enumerate(_MONTH_NAMES, 1)}, "sept": 9}
_MONTH = "(" + "|".join(sorted(_MONTH_NUMBERS, key=len, reverse=True)) + r")\b\.?"
_ISO = re.compile(r"(?<![\d])(\d{4})-(\d{1,2})-(\d{1,2})(?![\d])")
_SLASH = re.compile(r"(?<![\d/])(\d{1,2})/(\d{1,2})(?:/(\d{4}|\d{2}))?(?![\d/])")
_MONTH_FIRST = re.compile(r"(?i)\b" + _MONTH + r"\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(\d{4}))?(?![\d])")
_DAY_FIRST = re.compile(r"(?i)(?<![\d])(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?" + _MONTH + r"(?:,?\s+(\d{4}))?(?![\d])")
_NUMBER = re.compile(r"(?<![\w.])[$]?\d[\d,]*(?:\.\d+)?%?")
_LIST_MARKER = re.compile(r"(?m)^\s*\d{1,3}[.)](?=\s)")


def _day(year, month, day):
    """(year or None, month, day) when it is a real day, else None."""
    try:
        date(year or 2000, month, day)             # 2000 is a leap year, so 29 February without a year passes
    except ValueError:
        return None
    return (year, month, day)


def _year(text):
    if not text:
        return None
    number = int(text)
    return number + 2000 if number < 100 else number


def dates_in(text, date_order="MDY"):
    """[(year or None, month, day), ...] and the text with the dates blanked out."""
    found = []

    def take(match, value):
        if value is not None:
            found.append(value)
            return " " * len(match.group(0))
        return match.group(0)

    text = _ISO.sub(lambda m: take(m, _day(int(m.group(1)), int(m.group(2)), int(m.group(3)))), text)

    def slash(m):
        a, b = int(m.group(1)), int(m.group(2))
        month, day = (b, a) if date_order == "DMY" else (a, b)
        return take(m, _day(_year(m.group(3)), month, day))
    text = _SLASH.sub(slash, text)
    text = _MONTH_FIRST.sub(lambda m: take(m, _day(_year(m.group(3)), _MONTH_NUMBERS[m.group(1).lower()],
                                                    int(m.group(2)))), text)
    text = _DAY_FIRST.sub(lambda m: take(m, _day(_year(m.group(3)), _MONTH_NUMBERS[m.group(2).lower()],
                                                  int(m.group(1)))), text)
    return found, text


def numbers_in(text):
    """[(the figure as written, its value as a plain decimal string), ...], sign and formatting ignored."""
    found = []
    for match in _NUMBER.finditer(_LIST_MARKER.sub(" ", text)):
        written = match.group(0).rstrip(",")
        try:
            value = Decimal(written.lstrip("$").rstrip("%").replace(",", ""))
        except InvalidOperation:
            continue
        found.append((written, format(value.normalize(), "f") if value else "0"))
    return found


def unsourced(answer, sources, *, today, date_order="MDY"):
    """The answer's figures with no source in `sources` (the look-up results as JSON text and the question), or
    today's date; [] when every figure has one."""
    source_dates, rest = dates_in(sources, date_order)
    today_day = date.fromisoformat(today)
    source_dates.append((today_day.year, today_day.month, today_day.day))
    source_numbers = {value for _, value in numbers_in(rest)}
    for year, _, _ in source_dates:                  # a year written alone ("in 2026"); never a month or day number,
        if year is not None:                         # which would let any small figure through
            source_numbers.add(str(year))
    answer_dates, answer_rest = dates_in(answer, date_order)
    missing = []
    for year, month, day in answer_dates:
        if not any((m, d) == (month, day) and (year is None or y == year) for y, m, d in source_dates):
            missing.append(f"{year or ''}-{month:02d}-{day:02d}".lstrip("-"))
    missing += [written for written, value in numbers_in(answer_rest) if value not in source_numbers]
    return missing
