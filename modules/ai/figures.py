"""The figure check on every chat answer (build prompt 22, Part B; roadmap section 10: the model never types a figure
the books don't hold).

    unsourced(answer, sources, *, today, date_order="MDY", counts=(), nouns=()) -> the figures with no source

Before an answer is shown, every money amount, percent, count, number and date in it must appear in that question's
look-up results (the app's totals and counts included), in the person's question, or be today's date. Formatting
does not matter: "7,295.00", "$7,295" and "7295.00" are the same figure, "68%" matches "68.00", a sign is ignored
(a bank line of -38.12 may be called 38.12), and a date is the same date in any of its usual spellings
("2026-12-20", "12/20/2026", "Dec 20, 2026", "December 20", "20 December 2026"); a date written without a year
matches a source date on that month and day. A list marker at the start of a line ("1." or "2)") is not a figure.

Number words (build prompts 23, 24 and 28): "zero" to "ninety-nine", "a hundred", "a dozen" and "both" are checked
when they count a thing the menu's rows are called (`nouns`, menu.COUNTED_NOUNS: "three bills", "both open
invoices", "two POs"), with any words but "of" between the number and the noun, on one line. A count in digits
("3 open bills") is checked the same way, even when the person typed that number. They are checked against the app's counts only (`counts`,
menu.counts_in), never against an amount or another figure: "three bills" beside an amount of 3.00 and a count of 4
is sent back. "One" as a pronoun ("this one", "one of them") is not a count and is not checked. A miss fails safe:
the answer goes back once like any other.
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
_UNITS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
          "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen")
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
_WORD_VALUES = {**{word: n for n, word in enumerate(_UNITS)}, **_TENS,
                # build prompt 28: twenty-one to ninety-nine (with a hyphen or a space) and a hundred
                **{f"{ten}{joint}{unit}": value + n for ten, value in _TENS.items() for n, unit in enumerate(_UNITS)
                   if 1 <= n <= 9 for joint in ("-", " ")},
                "a hundred": 100, "one hundred": 100, "a dozen": 12, "both": 2}


def _on_one_line(words):
    return "|".join(re.escape(word).replace(r"\ ", r"[ \t]+") for word in sorted(words, key=len, reverse=True))


_PATTERNS = {}


def _number_word(nouns):
    """The pattern for a number word counting one of `nouns`: on one line ([ \t], not a line break); "one of the
    bills" is a pronoun, not a count."""
    if nouns not in _PATTERNS:
        _PATTERNS[nouns] = _compile(nouns)
    return _PATTERNS[nouns]


def _compile(nouns):
    """A count (a number word, or digits: build prompt 28) and a counted noun on the same line, with any number of
    words between them except "of" ("three of the bills" is a part, not the total)."""
    between = r"(?:[ \t]+(?!of\b)[a-z'-]+)*?[ \t]+(?:" + _on_one_line(nouns) + r")\b"
    words = re.compile(r"(?i)(?<![\w-])(" + _on_one_line(_WORD_VALUES) + r")(?![\w-])" + between)
    digits = re.compile(r"(?i)(?<![\w.,$/-])(\d{1,3}(?:,\d{3})+|\d+)(?![\w.,%/-]|[.,]\d)" + between)
    return words, digits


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


def number_words_in(text, nouns):
    """[(the words as written, the value as a plain decimal string), ...] for each number word that counts one of
    `nouns` ("three bills" -> ("three bills", "3")); none when there are no nouns."""
    if not nouns:
        return []
    words, _ = _number_word(tuple(nouns))
    return [(" ".join(match.group(0).split()), str(_WORD_VALUES[" ".join(match.group(1).casefold().split())]))
            for match in words.finditer(text) if not _a_pronoun(text, match)]


_POINTING = re.compile(r"(?i)\b(?:this|that|which|each|every|any|no|the|another|other)[ \t]+$")


def _a_pronoun(text, match):
    """"this one", "which one", "each one ... bill": "one" pointing at a thing, not counting things."""
    return match.group(1).casefold() == "one" and _POINTING.search(text[:match.start()]) is not None


def digit_counts_in(text, nouns):
    """[(the words as written, the count as a plain decimal string), ...] for each count written in digits before a
    counted noun ("There are 3 open bills" -> ("3 open bills", "3")); a list marker ("1." or "2)") is not one, since
    the digits must be followed by a space (build prompt 28)."""
    if not nouns:
        return []
    _, digits = _number_word(tuple(nouns))
    return [(" ".join(match.group(0).split()), str(int(match.group(1).replace(",", ""))))
            for match in digits.finditer(text)]


def unsourced(answer, sources, *, today, date_order="MDY", counts=(), nouns=()):
    """The answer's figures with no source in `sources` (the look-up results as JSON text and the questions), or
    today's date, and its number words counting one of `nouns` that are not one of the app's `counts` (decimal
    strings); [] when every figure has one."""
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
    counts = {str(count) for count in counts}
    missing += [written for written, value in number_words_in(answer_rest, nouns) if value not in counts]
    # A count in digits is checked against the app's counts too, even when the person typed that number: a typed
    # number is a source for amounts and dates, never for a count (build prompt 28).
    missing += [written for written, value in digit_counts_in(answer_rest, nouns) if value not in counts]
    return missing
