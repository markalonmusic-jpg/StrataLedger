"""Build prompt 8, Part A: the owner's rules of 2026-12-01 21:30 (prompt 7 items 8, 9, 11, 12 and 13). The subtotal
against the lines, the cap before every call with an estimate sized from the file, a choice's capital letters the same
on both providers, one local month for usage, and the owner's date example. Item 10 (delivered more than ordered) is
not built: it waits for PO matching."""
import json
from dataclasses import replace

import pytest

from modules.ai import gate
from modules.ai import read_file as RF
from modules.ai import schema_forms as SF
from modules.ai import statement_validator as SV
from modules.ai import validator as V
from modules.ai.ai_key import FakeKeyStore
from modules.ai.claude import ClaudeReader
from modules.ai.gemini import GeminiReader
from modules.ai.ports import UsageRow, cost_millicents
from modules.ai.provider import FakeProvider, ProviderReply
from modules.ai.reader import STOPPED, read_document, summary_for
from modules.ai.statement_file import FIXED_INPUT_TOKENS, TOKENS_PER_PAGE
from tests.ai.test_ai_gate import NOW, PRICE, good_reply, setup  # noqa: F401  (fixture)
from tests.ai.test_ai_test_set_fixes import (BILL, TODAY, Wire, bill_fields, bill_line, claude_body, gemini_body, read,
                                             reply, v)
from tests.authz_world import world  # noqa: F401  (fixture)

PDF = b"%PDF-1.4 made up"


def codes(result):
    return sorted(c.code for c in summary_for(result).checks)


# --- A1. The subtotal against the lines -----------------------------------------------------------------------------

SUBTOTAL_REASON = "The lines do not add up to the subtotal."


def bill(subtotal, total, lines=None, **more):
    return read(reply(fields=bill_fields(lines=[bill_line()] if lines is None else lines, subtotal=v(subtotal),
                                         total=v(total), **more)))


def test_lines_that_do_not_add_up_to_the_subtotal_mark_it_even_when_the_total_ties():
    result = bill("4000.00", "4605.00")                       # the lines make 4605.00, as does the total
    assert codes(result) == ["subtotal_math"]
    (check,) = summary_for(result).checks
    assert check.field == "subtotal" and check.reason == SUBTOTAL_REASON


def test_both_sums_fail_and_both_are_marked():
    assert codes(bill("4000.00", "4000.00")) == ["subtotal_math", "total_math"]


@pytest.mark.parametrize("subtotal, lines", [
    ("4605.00", None),                                         # the lines add up
    ("4000.00", []),                                           # no lines: nothing to add up
    ("4000.00", [bill_line(amount="abc")]),                    # a line amount unread: the total check says so
])
def test_no_subtotal_mark_when_it_cannot_or_need_not_be_checked(subtotal, lines):
    total = "4000.00" if lines == [] else "4605.00"
    assert "subtotal_math" not in codes(bill(subtotal, total, lines))


def test_no_printed_subtotal_is_not_marked():
    result = read(reply(fields=bill_fields(total=v("4605.00"))))
    assert "subtotal_math" not in codes(result)


# --- A2. The cap before every call, the estimate sized from the file ------------------------------------------------

def test_the_fixed_estimate_is_gone_and_the_estimate_is_sized_from_the_file():
    assert not hasattr(RF, "ESTIMATE_INPUT_TOKENS")
    per_page = TOKENS_PER_PAGE["Anthropic Claude"]
    three = b"%PDF-1.4 << /Type /Pages /Kids [] /Count 3 >>"
    assert RF.estimate_tokens("Anthropic Claude", three, "application/pdf")[0] == FIXED_INPUT_TOKENS + 3 * per_page
    unknown = b"%PDF-1.4 " + b"x" * 250_000                   # no page tree shown: a page per started 100 KB
    assert RF.estimate_tokens("Anthropic Claude", unknown, "application/pdf")[0] == FIXED_INPUT_TOKENS + 3 * per_page
    image = b"x" * 1_500_000                                    # a page per started MB
    assert RF.estimate_tokens("Google Gemini", image, "image/jpeg")[0] == \
        FIXED_INPUT_TOKENS + 2 * TOKENS_PER_PAGE["Google Gemini"]
    assert RF.estimate_tokens("Google Gemini", b"x", "image/png")[0] < \
        RF.estimate_tokens("Google Gemini", image, "image/png")[0]


def test_the_gate_sees_the_estimate_for_this_file(setup, monkeypatch):
    _, context, ports = setup
    seen, real = [], gate.check_before_read
    monkeypatch.setattr(gate, "check_before_read", lambda c, p, e: seen.append(e) or real(c, p, e))
    big = b"%PDF-1.4 << /Type /Pages /Kids [] /Count 9 >>"
    RF.read_file(context, ports, FakeProvider([good_reply()]), ports.key, big, "application/pdf", "vendor_bill")
    assert seen == [cost_millicents(PRICE, *RF.estimate_tokens("Google Gemini", big, "application/pdf"))]


def test_a_retry_that_would_go_over_the_cap_is_stopped_before_it_is_sent(setup):
    _, context, ports = setup
    estimate = cost_millicents(PRICE, *RF.estimate_tokens("Google Gemini", PDF, "application/pdf"))
    first_call = ProviderReply("not json", 100_000, 10_000)             # refused; its own cost is 5,500 millicents
    used = cost_millicents(PRICE, 100_000, 10_000)
    ports.usage.append(UsageRow(NOW, context.company_id, 999, "Google Gemini", "m", "read.any", 1, 1,
                                2_500_000 - estimate - used + 1, "read", "2026-12"))   # the first call fits, just
    fake = FakeProvider([first_call, good_reply()])
    result = RF.read_file(context, ports, fake, ports.key, PDF, "application/pdf", "vendor_bill")
    assert len(fake.calls) == 1                                                 # the retry was never sent
    assert result.refusal == gate.COMPANY_CAP and not result.ok and result.summary is None
    assert result.outcome.result.kind == STOPPED and result.outcome.attempts == 1
    assert [r.outcome for r in result.rows] == ["failed: not_json"] and result.usage == result.rows[0]
    assert len(ports.usage.rows) == 2


def test_the_same_read_with_room_for_the_retry_goes_ahead(setup):
    _, context, ports = setup
    fake = FakeProvider([ProviderReply("not json", 100_000, 10_000), good_reply()])
    result = RF.read_file(context, ports, fake, ports.key, PDF, "application/pdf", "vendor_bill")
    assert result.ok and len(fake.calls) == 2 and [r.outcome for r in result.rows] == ["failed: not_json", "read"]


def test_read_document_asks_before_every_call():
    asked = []
    fake = FakeProvider([ProviderReply("not json", 1, 1), ProviderReply(reply(), 1, 1)])
    outcome = read_document(fake, PDF, "application/pdf", today=TODAY, type_hint="vendor_bill",
                            before_call=lambda: asked.append(1) or "")
    assert outcome.ok and len(asked) == 2 == len(fake.calls)
    stopped = read_document(FakeProvider([]), PDF, "application/pdf", today=TODAY, before_call=lambda: "No.")
    assert stopped.result.kind == STOPPED and stopped.result.message == "No." and stopped.attempts == 0


# --- A3. A choice's capital letters, the same on both providers -----------------------------------------------------

def with_kind(kind):
    fields = dict(BILL["fields"], document_kind=v(kind))
    return json.dumps({"document": {"type": "vendor_bill", "fields": fields}})


def read_with(adapter, body, text, monkeypatch):
    monkeypatch.setattr(SF, "ACCEPTED_FORMS", {})                 # the same reply text on both providers
    wire = Wire(body(text), body(text))
    return read_document(adapter("m-1", FakeKeyStore("k-1"), transport=wire), PDF, "application/pdf", today=TODAY,
                         type_hint="vendor_bill")


@pytest.mark.parametrize("adapter, body", [(ClaudeReader, claude_body), (GeminiReader, gemini_body)])
@pytest.mark.parametrize("kind", ["Invoice", "INVOICE", "invoice"])
def test_a_choice_differing_only_in_capitals_is_that_code_on_each_provider(monkeypatch, adapter, body, kind):
    outcome = read_with(adapter, body, with_kind(kind), monkeypatch)
    assert outcome.ok and outcome.result.fields["document_kind"].value == "invoice"


@pytest.mark.parametrize("adapter, body", [(ClaudeReader, claude_body), (GeminiReader, gemini_body)])
@pytest.mark.parametrize("kind", ["Invoices", "in voice", " invoice", "bill"])
def test_any_other_choice_is_refused_on_each_provider(monkeypatch, adapter, body, kind):
    outcome = read_with(adapter, body, with_kind(kind), monkeypatch)
    assert not outcome.ok and outcome.result.kind == V.SCHEMA and outcome.attempts == 2


def test_the_validator_itself_takes_the_code_not_the_adapter():
    assert V.choice_of("Invoice", ("invoice", "credit_memo")) == "invoice"
    assert V.choice_of("Invoice", ("invoice", "INVOICE")) is None          # two codes would fit: refused
    assert V.choice_of(None, ("invoice",)) is None and V.choice_of(1, ("1",)) is None
    result = read(reply(fields=bill_fields(document_kind=v("Invoice"))))
    assert result.fields["document_kind"].value == "invoice"


def test_a_statement_lines_direction_too():
    line = dict(date="2026-11-10", description="x", amount="5.00", direction="OUT", check_number="", balance_after="",
                page=1)
    [got] = SV.validate_lines(json.dumps({"type": "bank_statement_lines", "lines": [line]}), (1, 1), today=TODAY)
    assert got.direction == "out"


# --- A4. One month for usage ------------------------------------------------------------------------------------------

def test_a_call_late_on_the_last_local_evening_counts_in_that_local_month(setup):
    _, context, ports = setup
    evening = replace(context, today="2026-11-30", now="2026-12-01T05:30:00+00:00")   # 9:30 PM Pacific
    row = gate.record_usage(evening, ports, provider="Google Gemini", model="m", form_code="read.any",
                            input_tokens=1, output_tokens=1, cost_millicents=2_500_000, outcome="read")
    assert row.month == "2026-11" and row.used_at == "2026-12-01T05:30:00+00:00"
    assert ports.usage.month_to_date(context.company_id, "2026-11") == 2_500_000
    assert ports.usage.month_to_date(context.company_id, "2026-12") == 0
    assert gate.check_before_read(evening, ports, 1).refusal == gate.COMPANY_CAP     # the cap sees the same month
    assert gate.check_before_read(context, ports, 1).ok                              # December, locally, is new


# --- A5. Dates: the owner's example ------------------------------------------------------------------------------------

def test_the_owners_example_printed_11_12_2026_read_as_december_11_is_marked():
    """Printed "11/12/2026" read as 2026-12-11 in a month-first company is marked "Check this"."""
    result = read(reply(fields=bill_fields(bill_date=v("2026-12-11", "11/12/2026"))))
    date = result.fields["bill_date"]
    assert date.issues and date.value == "2026-11-12"                  # read in the company's order, and marked
    assert any(c.field == "bill_date" for c in summary_for(result).checks)


def test_a_date_that_differs_from_its_printed_text_is_marked():
    result = read(reply(fields=bill_fields(bill_date=v("2026-03-04", "04/05/2026"))))
    assert V.PRINTED_MISMATCH in result.fields["bill_date"].issues
