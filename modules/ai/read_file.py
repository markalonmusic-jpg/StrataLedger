"""The one entry point for reading a file the person sent (build prompt 2, B5).

    read_file(context, ports, provider, key_provider, file_bytes, mime_type, type_hint)

The gate, the read (with its one retry), the usage rows, the checks, the result. The gate runs before every call,
the retry included (owner 12/01 21:30, build prompt 8 A2): a refusal makes no call and writes no row, and a refusal
before the retry stops the read there with the cap's sentence. Every call that was made writes its own row with what
it used, whatever its outcome; a cut-off reply with no count is recorded at the estimate, as statements are (build
prompt 9, item 3). Today's date comes from the context (H2). Nothing here writes a draft: that is the
capture service's job, with `serialize.to_fields_json`.

The estimate for one call is sized from the file (planning figures, statement_file.py's per-page tokens): a PDF's
pages when the page tree shows them, else one page per started PDF_BYTES_PER_PAGE; an image is one page per started
IMAGE_BYTES_PER_PAGE. They err high, so the cap errs safe.
"""
from dataclasses import dataclass, replace

from modules.ai import gate
from modules.ai.gemini import MAX_FILE_BYTES, TOO_BIG
from modules.ai.pages import visible_page_count
from modules.ai.ports import cost_millicents
from modules.ai.reader import CUT_OFF, STOPPED, read_document, summary_for
from modules.ai.statement_file import FIXED_INPUT_TOKENS, TOKENS_PER_PAGE, TOKENS_PER_PAGE_DEFAULT

ESTIMATE_OUTPUT_TOKENS = 4_000
PDF_BYTES_PER_PAGE = 100_000       # a PDF whose page count cannot be read: a page per 100 KB errs high
IMAGE_BYTES_PER_PAGE = 1_000_000   # an image: a page per started MB
FORM_CODES = {None: "read.any", "vendor_bill": "read.vendor_bill", "delivery_ticket": "read.delivery_ticket",
              "vendor_intake": "read.vendor_intake"}


@dataclass(frozen=True)
class ReadFileResult:
    refusal: str = ""                 # a fixed sentence when nothing was sent
    outcome: object = None            # reader.ReadOutcome when a call was made
    summary: object = None            # checks.CheckSummary when the read succeeded
    usage: object = None              # the last UsageRow written
    rows: tuple = ()                  # every UsageRow written, one per call

    @property
    def ok(self):
        return self.outcome is not None and self.outcome.ok


def estimate_tokens(provider_name, file_bytes, mime_type):
    """(input tokens, output tokens) for one call, sized from the file."""
    size = len(file_bytes)
    if str(mime_type).startswith("image/"):
        pages = max(1, -(-size // IMAGE_BYTES_PER_PAGE))
    else:
        pages = visible_page_count(bytes(file_bytes)) or max(1, -(-size // PDF_BYTES_PER_PAGE))
    tokens = FIXED_INPUT_TOKENS + pages * TOKENS_PER_PAGE.get(provider_name, TOKENS_PER_PAGE_DEFAULT)
    return tokens, ESTIMATE_OUTPUT_TOKENS


def read_file(context, ports, provider, key_provider, file_bytes, mime_type, type_hint=None):
    if type_hint not in FORM_CODES:
        raise ValueError("Unknown document type hint")
    if not isinstance(file_bytes, (bytes, bytearray)) or len(file_bytes) > MAX_FILE_BYTES:
        return ReadFileResult(refusal=TOO_BIG)
    ports = replace(ports, key=key_provider)
    settings = ports.settings.get(context.company_id)
    price = ports.prices.get(settings.provider, settings.model) if settings.model else None
    tokens = estimate_tokens(settings.provider, file_bytes, mime_type)
    estimate = cost_millicents(price, *tokens) if price else None
    rows = []

    def before_call():
        return gate.check_before_read(context, ports, estimate).refusal

    def after_call(tokens_in, tokens_out, outcome_word):
        if outcome_word == CUT_OFF:             # no count from the provider: the estimate, never zero (prompt 9, 3)
            tokens_in, tokens_out = tokens_in or tokens[0], tokens_out or tokens[1]
        rows.append(gate.record_usage(context, ports, provider=settings.provider, model=settings.model,
                                      form_code=FORM_CODES[type_hint], input_tokens=tokens_in, output_tokens=tokens_out,
                                      cost_millicents=cost_millicents(price, tokens_in, tokens_out),
                                      outcome=outcome_word))

    outcome = read_document(provider, bytes(file_bytes), mime_type, today=context.today, type_hint=type_hint,
                            date_order=settings.date_order, before_call=before_call, after_call=after_call)
    stopped = outcome.result.kind == STOPPED if not outcome.ok else False
    if stopped and outcome.attempts == 0:
        return ReadFileResult(refusal=outcome.result.message)          # nothing was sent
    summary = summary_for(outcome.result) if outcome.ok else None
    return ReadFileResult(refusal=outcome.result.message if stopped else "", outcome=outcome, summary=summary,
                          usage=rows[-1] if rows else None, rows=tuple(rows))
