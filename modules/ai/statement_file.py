"""The entry point for reading a PDF statement in the app: every call passes the gate and writes its own usage row.

    read_bank_statement(context, ports, provider, key_provider, file_bytes, mime_type, account_last4)

The gate runs before each call with that call's own estimate, so a cap reached part-way stops the read and nothing is
returned. Rows have form `read.bank_statement`. A cut-off reply is recorded with the tokens it used, or with the
estimate when the provider gave no count, so a cut reply is never free against the cap.

Estimates (planning figures, per page of the WHOLE file, because the whole file goes with each call; provider pages
read 2026-12-01, Strata_Teams/ai_design/ai_build_plan_step3.md). They err high, so the cap errs safe.
"""
from dataclasses import replace

from modules.ai import gate
from modules.ai.ports import api_provider, estimate_millicents, usage_millicents
from modules.ai.statement import CUT_OFF, read_statement

FORM_CODE = "read.bank_statement"
TOKENS_PER_PAGE = {"gemini": 1_120, "claude": 4_568}   # by provider code (build prompt 10)
TOKENS_PER_PAGE_DEFAULT = 4_568     # OpenAI, and any other: OpenAI sends each PDF page as text and an image; no per-page
#                                     figure was read, so the larger known one is used (errs high)
FIXED_INPUT_TOKENS = 2_000          # the instruction, the schema and the request text
OUTPUT_TOKENS = 16_000              # the larger of the two adapters' output limits


def estimate_tokens(provider, pages):
    per_page = TOKENS_PER_PAGE.get(api_provider(provider), TOKENS_PER_PAGE_DEFAULT)   # Claude Code: Claude's (prompt 11)
    return FIXED_INPUT_TOKENS + pages * per_page, OUTPUT_TOKENS


def read_bank_statement(context, ports, provider, key_provider, file_bytes, mime_type, account_last4=None):
    ports = replace(ports, key=key_provider)
    settings = ports.settings.get(context.company_id)
    price = ports.prices.get(settings.provider, settings.model) if settings.model else None
    estimate = [0, 0]

    def before_call(pages):
        estimate[:] = estimate_tokens(settings.provider, pages)
        return gate.check_before_read(context, ports, estimate_millicents(price, *estimate)).refusal

    def after_call(tokens_in, tokens_out, outcome):
        if outcome == CUT_OFF:
            tokens_in, tokens_out = tokens_in or estimate[0], tokens_out or estimate[1]
        gate.record_usage(context, ports, provider=settings.provider, model=settings.model, form_code=FORM_CODE,
                          input_tokens=tokens_in, output_tokens=tokens_out,
                          cost_millicents=usage_millicents(price, tokens_in, tokens_out), outcome=outcome)

    return read_statement(provider, file_bytes, mime_type, today=context.today, date_order=settings.date_order,
                          account_last4=account_last4, before_call=before_call, after_call=after_call)
