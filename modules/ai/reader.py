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
from modules.ai.provider import CutOffError, ProviderError
from modules.ai.vendor_intake import intake_checks
from modules.ai.wave1 import document_checks

MAX_ATTEMPTS = 2
STOPPED = "stopped"           # the kind of a read stopped before a call by `before_call` (build prompt 8, A2)
CUT_OFF = "failed: cut_off"   # the outcome word of a cut-off call, as statement.CUT_OFF (build prompt 9, item 3)


@dataclass(frozen=True)
class ReadOutcome:
    result: object             # CheckedRead or ReadFailure
    attempts: int
    input_tokens: int
    output_tokens: int

    @property
    def ok(self):
        return isinstance(self.result, V.CheckedRead)


def read_document(provider, file_bytes, mime_type, *, today, type_hint=None, date_order="MDY", before_call=None,
                  after_call=None):
    """`today` is the company's date (YYYY-MM-DD) from the caller's ServiceContext; the package never reads the
    clock (H2). `before_call()` runs before every call, the retry included, and may return a refusal sentence: the
    read then stops with kind STOPPED and that sentence, and `attempts` counts only the calls made.
    `after_call(tokens_in, tokens_out, outcome)` runs after every call with what that call used."""
    before_call = before_call or (lambda: "")
    after_call = after_call or (lambda tokens_in, tokens_out, outcome: None)
    schema = F.reply_schema(type_hint)
    page_count = known_page_count(bytes(file_bytes or b""), mime_type)
    tokens_in = tokens_out = 0
    result = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        refusal = before_call()
        if refusal:
            stopped = V.ReadFailure(STOPPED, retry_allowed=False, detail="stopped before the call", message=refusal)
            return ReadOutcome(stopped, attempt - 1, tokens_in, tokens_out)
        note = result.retry_note if isinstance(result, V.ReadFailure) and result.retry_note else None
        try:
            reply = provider.read_document(schema, file_bytes, mime_type, type_hint, retry_note=note)
        except ProviderError as error:            # the provider's own fixed sentence and status (prompt 3, item 5)
            failure = V.ReadFailure(V.PROVIDER, retry_allowed=False, detail="the provider did not answer",
                                    message=str(error), status=error.status)
            used_in, used_out = int(getattr(error, "input_tokens", 0) or 0), int(getattr(error, "output_tokens", 0) or 0)
            after_call(used_in, used_out, CUT_OFF if isinstance(error, CutOffError) else outcome_word(failure))
            return ReadOutcome(failure, attempt, tokens_in + used_in, tokens_out + used_out)
        tokens_in += int(reply.input_tokens or 0)
        tokens_out += int(reply.output_tokens or 0)
        result = V.validate_reply(reply.text, type_hint=type_hint, attempt=attempt, date_order=date_order,
                                  today=today, page_count=page_count)
        after_call(int(reply.input_tokens or 0), int(reply.output_tokens or 0), outcome_word(result))
        if isinstance(result, V.CheckedRead) or not result.retry_allowed:
            return ReadOutcome(result, attempt, tokens_in, tokens_out)
    return ReadOutcome(result, MAX_ATTEMPTS, tokens_in, tokens_out)


def outcome_word(result):
    """The usage row's outcome for one call: "read", or "failed: <kind>" with the provider's status when it had one."""
    if isinstance(result, V.CheckedRead):
        return "read"
    return f"failed: {result.kind}" + (f" {result.status}" if result.status is not None else "")


def checks_for(read, *, possible_duplicate=False, today=None):
    """Every check that needs only the read itself, for its type. `today` (the company's date) is for a certificate's
    expiry; without it none is checked."""
    if read.doc_type == "vendor_bill":
        return C.value_checks(read) + C.bill_checks(read)
    if read.doc_type == "delivery_ticket":
        return C.value_checks(read) + C.ticket_checks(read)
    if read.doc_type == "vendor_intake":
        return intake_checks(read, possible_duplicate)
    if read.doc_type in F.WAVE1_CODES:              # build prompt 25: the contract's checks on the document alone
        return document_checks(read, today)
    return [C.Check("other_type", None, "This file is not a bill, delivery ticket or vendor form.")]


def summary_for(read, *, possible_duplicate=False, today=None):
    return C.summarize(checks_for(read, possible_duplicate=possible_duplicate, today=today))
