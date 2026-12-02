"""The one entry point for reading a file the person sent (build prompt 2, B5).

    read_file(context, ports, provider, key_provider, file_bytes, mime_type, type_hint)

The gate, the read (with its one retry), the usage rows, the checks, the result. The gate runs before every call,
the retry included (owner 12/01 21:30, build prompt 8 A2): a refusal makes no call and writes no row, and a refusal
before the retry stops the read there with the cap's sentence. Every call that was made writes its own row with what
it used, whatever its outcome; a cut-off reply with no count is recorded at the estimate, as statements are (build
prompt 9, item 3). Today's date comes from the context (H2). Nothing here writes a draft: that is the
capture service's job, with `serialize.to_fields_json`.

A refused read (`is_refused`) is read ONCE more with the same provider's fallback model (build prompt 10, Part C):
the gate checks the cap before that call with the fallback model's own price, its calls write their own rows, and the
result names the model that made the read. A fallback stopped by the gate returns the first read with the gate's
sentence. A read with "Check this" marks is a good read and does not fall back.

The estimate for one call is sized from the file (planning figures, statement_file.py's per-page tokens): a PDF's
pages when the page tree shows them, else one page per started PDF_BYTES_PER_PAGE; an image is one page per started
IMAGE_BYTES_PER_PAGE. They err high, so the cap errs safe.
"""
from dataclasses import dataclass, replace

from modules.ai import gate
from modules.ai import validator as V
from modules.ai.gemini import MAX_FILE_BYTES, TOO_BIG
from modules.ai.https import DECLINED, REFUSED
from modules.ai.pages import visible_page_count
from modules.ai.ports import api_provider, estimate_millicents, usage_millicents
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
    model: str = None                 # the model whose read this is (build prompt 10, Part C)
    fell_back: bool = False           # True when the stronger model made the read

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
    tokens = FIXED_INPUT_TOKENS + pages * TOKENS_PER_PAGE.get(api_provider(provider_name), TOKENS_PER_PAGE_DEFAULT)
    return tokens, ESTIMATE_OUTPUT_TOKENS


def is_refused(outcome):
    """A refused read (build prompt 10, Part C): the validator refused it (both attempts, or a failure it does not
    retry), or the provider or the model refused it. Busy, offline, server faults, cut-offs and a gate stop are not
    refusals: a stronger model would not change them. A read with "Check this" marks is a good read."""
    if outcome.ok:
        return False
    result = outcome.result
    if result.kind == STOPPED:
        return False
    if result.kind == V.PROVIDER:
        return result.message in (DECLINED, REFUSED)
    return True


def read_file(context, ports, provider, key_provider, file_bytes, mime_type, type_hint=None, fallback_provider=None):
    """`fallback_provider` is the reader for the settings' `fallback_model` (the same provider's stronger model). When
    the read is refused and both are given, ONE more read is made with it: the gate checks the cap first with that
    model's own price, and its calls write their own usage rows. Never another provider."""
    if type_hint not in FORM_CODES:
        raise ValueError("Unknown document type hint")
    if not isinstance(file_bytes, (bytes, bytearray)) or len(file_bytes) > MAX_FILE_BYTES:
        return ReadFileResult(refusal=TOO_BIG)
    ports = replace(ports, key=key_provider)
    settings = ports.settings.get(context.company_id)
    tokens = estimate_tokens(settings.provider, file_bytes, mime_type)
    rows = []

    def one_read(reader, model):
        price = ports.prices.get(settings.provider, model) if model else None
        estimate = estimate_millicents(price, *tokens)  # None: no price, or too long for its price (prompt 12)

        def before_call():
            return gate.check_before_read(context, ports, estimate).refusal

        def after_call(tokens_in, tokens_out, outcome_word):
            if outcome_word == CUT_OFF:         # no count from the provider: the estimate, never zero (prompt 9, 3)
                tokens_in, tokens_out = tokens_in or tokens[0], tokens_out or tokens[1]
            rows.append(gate.record_usage(context, ports, provider=settings.provider, model=model,
                                          form_code=FORM_CODES[type_hint], input_tokens=tokens_in,
                                          output_tokens=tokens_out,
                                          cost_millicents=usage_millicents(price, tokens_in, tokens_out),
                                          outcome=outcome_word))

        return read_document(reader, bytes(file_bytes), mime_type, today=context.today, type_hint=type_hint,
                             date_order=settings.date_order, before_call=before_call, after_call=after_call)

    def stopped_sentence(outcome):
        return outcome.result.message if not outcome.ok and outcome.result.kind == STOPPED else ""

    outcome, model, fell_back = one_read(provider, settings.model), settings.model, False
    if stopped_sentence(outcome) and outcome.attempts == 0:
        return ReadFileResult(refusal=outcome.result.message, model=model)      # nothing was sent
    refusal = stopped_sentence(outcome)
    if fallback_provider is not None and settings.fallback_model and is_refused(outcome):
        second = one_read(fallback_provider, settings.fallback_model)    # the cap, with the fallback model's price
        if stopped_sentence(second) and second.attempts == 0:
            refusal = second.result.message                 # the cap (or a missing price) stopped the fallback
        else:
            outcome, model, fell_back, refusal = second, settings.fallback_model, True, stopped_sentence(second)
    summary = summary_for(outcome.result) if outcome.ok else None
    return ReadFileResult(refusal=refusal, outcome=outcome, summary=summary, usage=rows[-1] if rows else None,
                          rows=tuple(rows), model=model, fell_back=fell_back)
