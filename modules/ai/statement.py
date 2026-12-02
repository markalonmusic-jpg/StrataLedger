"""Reads a PDF bank or card statement in parts (build prompt 5; contract 4A). Nothing is written to any bank table.

The first call returns the header and the page count; each further call asks for the lines on a range of pages. A reply
cut off at the length limit is asked again on half the range, down to one page, and the smaller size is kept for the
pages that follow. A part whose reply is refused gets one retry. Every call, retries included, counts toward the limit.
All parts are joined before the tie-out; on any failure, nothing is returned but a fixed sentence.

A part whose pages all have usable text goes as that text, pulled out on this computer with pdfplumber (build prompt
8, Part B); a part with a page without text (scanned) goes as the whole file, as before. `before_call(pages_of_file)` may return a
refusal sentence, which stops the read with no call made; `after_call(tokens_in, tokens_out, outcome)` runs after every
call. statement_file.py puts the gate and the usage rows there.
"""
import re
from dataclasses import dataclass

from modules.ai import validator as V
from modules.ai.https import MAX_FILE_BYTES, TOO_BIG
from modules.ai.pages import known_page_count, visible_page_count
from modules.ai.pdf_text import page_texts, part_text
from modules.ai.provider import CutOffError, ProviderError
from modules.ai.statement_checks import statement_reasons, ties_out
from modules.ai.statement_fields import STATEMENT_KINDS, header_schema, lines_schema
from modules.ai.statement_validator import settle_line_dates, validate_header, validate_lines

# Planning figures (build prompt 5).
MAX_PAGES = 40
MAX_LINES = 2_000
MAX_CALLS = 20
PAGES_PER_CALL = 3            # 40 pages are 14 calls and the header, leaving 5 for smaller ranges and retries
CUT_OFF = "failed: cut_off"   # the outcome word of a cut-off call

PAGE_TOO_LONG = "This statement has a page too long to read."
NO_TIE_OUT = "This statement did not tie out. Import the CSV, OFX or QFX file instead."
TOO_MANY_PAGES = "This statement has more than 40 pages. Import the CSV, OFX or QFX file instead."
TOO_MANY_LINES = "This statement has more than 2,000 lines. Import the CSV, OFX or QFX file instead."
TOO_MANY_CALLS = "This statement takes too many calls to read. Import the CSV, OFX or QFX file instead."
NOT_A_STATEMENT = "This file is not a bank or card statement."
NOT_A_PDF = "Only a PDF statement can be read this way."
COULD_NOT_READ = "This statement could not be read. Import the CSV, OFX or QFX file instead."


@dataclass(frozen=True, repr=False)
class Statement:
    header: dict                  # name -> CheckedValue
    page_count: int
    lines: tuple                  # StatementLine
    reasons: tuple                # StatementReason
    ties_out: bool = True         # a statement that does not tie out is never returned


@dataclass(frozen=True)
class StatementResult:
    statement: object = None
    refusal: str = ""             # a fixed sentence
    status: object = None         # the provider's HTTP status, when it failed with one
    detail: str = ""              # a fixed phrase and a field path, never reply text
    calls: int = 0

    @property
    def ok(self):
        return self.statement is not None


class _Stop(Exception):
    def __init__(self, sentence, status=None, detail=""):
        super().__init__(sentence)
        self.status, self.detail = status, detail


def read_statement(provider, file_bytes, mime_type, *, today, date_order="MDY", account_last4=None, before_call=None,
                   after_call=None):
    """`account_last4` is the chosen account's last 4 digits, or None when the caller has none."""
    if account_last4 is not None and not (isinstance(account_last4, str) and re.fullmatch("[0-9]{4}", account_last4)):
        raise ValueError("account_last4 is 4 digits")
    V._options(date_order, today)                          # a caller's mistake is a ValueError, not a failed read
    if not isinstance(file_bytes, (bytes, bytearray)) or len(file_bytes) > MAX_FILE_BYTES:
        return StatementResult(refusal=TOO_BIG)
    if mime_type != "application/pdf":
        return StatementResult(refusal=NOT_A_PDF)
    reading = _Reading(provider, bytes(file_bytes), mime_type, before_call, after_call)
    try:
        statement = _read(reading, today, date_order, account_last4)
        return StatementResult(statement=statement, calls=reading.calls)
    except _Stop as stop:
        return StatementResult(refusal=str(stop), status=stop.status, detail=stop.detail, calls=reading.calls)


class _Reading:
    """The calls of one read: the limit, the two hooks, and the one retry of a refused part."""

    def __init__(self, provider, file_bytes, mime_type, before_call, after_call):
        self.provider, self.file_bytes, self.mime_type = provider, file_bytes, mime_type
        self.before_call = before_call or (lambda pages: "")
        self.after_call = after_call or (lambda tokens_in, tokens_out, outcome: None)
        self.calls = 0
        self.pages = visible_page_count(file_bytes)
        self.known_pages = known_page_count(file_bytes, mime_type)
        self.texts = page_texts(file_bytes)

    def part(self, schema, pages, validate):
        result = None
        for attempt in (1, 2):
            if self.calls >= MAX_CALLS:
                raise _Stop(TOO_MANY_CALLS)
            refusal = self.before_call(self.pages or MAX_PAGES)
            if refusal:
                raise _Stop(refusal)
            self.calls += 1
            try:
                note = result.retry_note if isinstance(result, V.ReadFailure) and result.retry_note else None
                reply = self.provider.read_statement_part(schema, self.file_bytes, self.mime_type, pages,
                                                          retry_note=note, page_text=part_text(self.texts, pages))
            except CutOffError as error:
                self.after_call(error.input_tokens, error.output_tokens, CUT_OFF)
                raise
            except ProviderError as error:
                word = f"failed: {V.PROVIDER}" + (f" {error.status}" if error.status is not None else "")
                self.after_call(0, 0, word)
                raise _Stop(str(error), error.status, "the provider did not answer") from None
            result = validate(reply.text, attempt)
            failed = isinstance(result, V.ReadFailure)
            self.after_call(int(reply.input_tokens or 0), int(reply.output_tokens or 0),
                            f"failed: {result.kind}" if failed else "read")
            if not failed:
                return result
            if not result.retry_allowed:
                break
        raise _Stop(COULD_NOT_READ, detail=result.detail)


def _read(reading, today, date_order, account_last4):
    if (reading.pages or 0) > MAX_PAGES:
        raise _Stop(TOO_MANY_PAGES)
    try:
        header = reading.part(header_schema(), None,
                              lambda raw, n: validate_header(raw, today=today, date_order=date_order, attempt=n,
                                                              page_count=reading.known_pages))
    except CutOffError as error:
        raise _Stop(str(error)) from None
    if header.fields["document_kind"].value not in STATEMENT_KINDS:
        raise _Stop(NOT_A_STATEMENT)
    page_count = max(header.page_count, reading.pages or 0)     # never fewer pages than the file itself shows
    if page_count > MAX_PAGES:
        raise _Stop(TOO_MANY_PAGES)
    reading.pages = page_count
    lines = settle_line_dates(_all_lines(reading, page_count, today),
                              (header.fields["period_start"].value, header.fields["period_end"].value))
    if not ties_out(header, lines):
        raise _Stop(NO_TIE_OUT)
    return Statement(header.fields, page_count, tuple(lines), statement_reasons(header, lines, account_last4))


def _all_lines(reading, page_count, today):
    lines, first, size = [], 1, PAGES_PER_CALL
    while first <= page_count:
        pages = (first, min(first + size - 1, page_count))
        try:
            lines += reading.part(lines_schema(), pages,
                                  lambda raw, n, asked=pages: validate_lines(raw, asked, today=today, attempt=n,
                                                                      page_count=reading.known_pages))
        except CutOffError:
            if pages[0] == pages[1]:
                raise _Stop(PAGE_TOO_LONG) from None
            size = (pages[1] - pages[0] + 1) // 2
            continue
        if len(lines) > MAX_LINES:
            raise _Stop(TOO_MANY_LINES)
        first = pages[1] + 1
    return lines
