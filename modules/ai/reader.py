"""One reader call with its single retry, and the checks for what came back (contract section 1 items 1, 3, 8).

`read_document` sends the file through the provider port with the reply schema, validates the reply, and retries
once when the validator allows it. After a second failure the person sees the fixed sentence "This file could not
be read. Type it in; the file is attached." The file is kept either way (by the caller).

Not here yet (prompt 2): the gate (company and user from the session, authorize with origin Agent, the caps, the
removal list) and the usage row. The token counts are returned so the usage row can be written from them.
"""
from dataclasses import dataclass

from modules.ai import checks as C
from modules.ai import fields as F
from modules.ai import validator as V
from modules.ai.pages import known_page_count
from modules.ai.provider import ProviderError
from modules.ai.vendor_intake import intake_checks

MAX_ATTEMPTS = 2


@dataclass(frozen=True)
class ReadOutcome:
    result: object             # CheckedRead or ReadFailure
    attempts: int
    input_tokens: int
    output_tokens: int

    @property
    def ok(self):
        return isinstance(self.result, V.CheckedRead)


def read_document(provider, file_bytes, mime_type, *, today, type_hint=None, date_order="MDY"):
    """`today` is the company's date (YYYY-MM-DD) from the caller's ServiceContext; the package never reads the
    clock (H2)."""
    schema = F.reply_schema(type_hint)
    page_count = known_page_count(bytes(file_bytes or b""), mime_type)
    tokens_in = tokens_out = 0
    result = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        note = result.retry_note if isinstance(result, V.ReadFailure) and result.retry_note else None
        try:
            reply = provider.read_document(schema, file_bytes, mime_type, type_hint, retry_note=note)
        except ProviderError as error:            # the provider's own fixed sentence and status (prompt 3, item 5)
            failure = V.ReadFailure(V.PROVIDER, retry_allowed=False, detail="the provider did not answer",
                                    message=str(error), status=error.status)
            return ReadOutcome(failure, attempt, tokens_in, tokens_out)
        tokens_in += int(reply.input_tokens or 0)
        tokens_out += int(reply.output_tokens or 0)
        result = V.validate_reply(reply.text, type_hint=type_hint, attempt=attempt, date_order=date_order,
                                  today=today, page_count=page_count)
        if isinstance(result, V.CheckedRead) or not result.retry_allowed:
            return ReadOutcome(result, attempt, tokens_in, tokens_out)
    return ReadOutcome(result, MAX_ATTEMPTS, tokens_in, tokens_out)


def checks_for(read, *, possible_duplicate=False):
    """Every check that needs only the read itself, for its type."""
    if read.doc_type == "vendor_bill":
        return C.value_checks(read) + C.bill_checks(read)
    if read.doc_type == "delivery_ticket":
        return C.value_checks(read) + C.ticket_checks(read)
    if read.doc_type == "vendor_intake":
        return intake_checks(read, possible_duplicate)
    return [C.Check("other_type", None, "This file is not a bill, delivery ticket or vendor form.")]


def summary_for(read, *, possible_duplicate=False):
    return C.summarize(checks_for(read, possible_duplicate=possible_duplicate))
