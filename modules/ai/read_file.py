"""The one entry point for reading a file the person sent (build prompt 2, B5).

    read_file(context, ports, provider, key_provider, file_bytes, mime_type, type_hint)

The gate, the read (with its one retry), the usage row, the checks, the result. A refusal by the gate makes no
provider call and writes no usage row. Every provider call that was made writes one row, whatever its outcome.
Today's date comes from the context (H2). Nothing here writes a draft: that is the capture service's job, with
`serialize.to_fields_json`.

Estimate before the call (planning figures): ESTIMATE_INPUT_TOKENS and ESTIMATE_OUTPUT_TOKENS for one attempt.
The usage row records the actual tokens of every attempt.
"""
from dataclasses import dataclass, replace

from modules.ai import gate
from modules.ai.gemini import MAX_FILE_BYTES, TOO_BIG
from modules.ai.ports import cost_millicents
from modules.ai.reader import read_document, summary_for

ESTIMATE_INPUT_TOKENS = 12_000     # about 30 pages at 258 tokens each, plus the instruction and the schema
ESTIMATE_OUTPUT_TOKENS = 4_000
FORM_CODES = {None: "read.any", "vendor_bill": "read.vendor_bill", "delivery_ticket": "read.delivery_ticket",
              "vendor_intake": "read.vendor_intake"}


@dataclass(frozen=True)
class ReadFileResult:
    refusal: str = ""                 # a fixed sentence when nothing was sent
    outcome: object = None            # reader.ReadOutcome when a call was made
    summary: object = None            # checks.CheckSummary when the read succeeded
    usage: object = None              # the UsageRow written

    @property
    def ok(self):
        return self.outcome is not None and self.outcome.ok


def read_file(context, ports, provider, key_provider, file_bytes, mime_type, type_hint=None):
    if type_hint not in FORM_CODES:
        raise ValueError("Unknown document type hint")
    if not isinstance(file_bytes, (bytes, bytearray)) or len(file_bytes) > MAX_FILE_BYTES:
        return ReadFileResult(refusal=TOO_BIG)
    ports = replace(ports, key=key_provider)
    settings = ports.settings.get(context.company_id)
    price = ports.prices.get(settings.provider, settings.model) if settings.model else None
    estimate = cost_millicents(price, ESTIMATE_INPUT_TOKENS, ESTIMATE_OUTPUT_TOKENS) if price else None
    verdict = gate.check_before_read(context, ports, estimate)
    if not verdict.ok:
        return ReadFileResult(refusal=verdict.refusal)

    outcome = read_document(provider, bytes(file_bytes), mime_type, today=context.today, type_hint=type_hint,
                            date_order=settings.date_order)
    if outcome.ok:
        result_word = "read"
    elif outcome.result.status is not None:
        result_word = f"failed: {outcome.result.kind} {outcome.result.status}"
    else:
        result_word = f"failed: {outcome.result.kind}"
    row = gate.record_usage(context, ports, provider=settings.provider, model=settings.model,
                            form_code=FORM_CODES[type_hint], input_tokens=outcome.input_tokens,
                            output_tokens=outcome.output_tokens,
                            cost_millicents=cost_millicents(price, outcome.input_tokens, outcome.output_tokens),
                            outcome=result_word)
    summary = summary_for(outcome.result) if outcome.ok else None
    return ReadFileResult(outcome=outcome, summary=summary, usage=row)
