"""Build prompt 9 (2026-12-02): answers to the prompt 8 questions and one test-set finding.

1. A delivery ticket with no lines and no ready-mix yards is never "All match" (ticket_03_ready_mix.pdf on Haiku).
2. A Gusto, ADP or Paychex line that also says fee, invoice or service is `payroll_service`, not a payroll debit.
3. A cut-off document reply with no token count is recorded at the estimate, as statements are.
4. The knowledge step's `unknown` is cached on its own: a later line retries only the search.
5. The stand-in price table gives Claude a web search fee of 1,000 cents per 1,000 searches by default.
Plus the smoke tool's --categorize showing the search path, with --search."""
import json
from dataclasses import replace

import pytest

from modules.ai import banklines as B
from modules.ai import merchant as M
from modules.ai import read_file as RF
from modules.ai import schema_forms as SF
from modules.ai.ai_key import FakeKeyStore
from modules.ai.claude import ClaudeReader
from modules.ai.ports import SEARCH_PRICE_DEFAULTS, InMemoryPrices, Price, UsageRow, cost_millicents
from modules.ai.provider import CutOffError, FakeProvider, ProviderError
from modules.ai.reader import CUT_OFF, read_document, summary_for
from modules.ai.statement import CUT_OFF as STATEMENT_CUT_OFF
from tests.ai.test_ai_gate import PRICE as GATE_PRICE, good_reply, setup as gate_setup  # noqa: F401  (fixture)
from tests.ai.test_ai_merchant import Wire as LookupWire, claude_reply, offline  # noqa: F401  (fixture)
from tests.ai.test_ai_merchant import ON, setup  # noqa: F401  (fixture)
from tests.ai.test_ai_merchant_search import search_reply
from tests.ai.test_ai_test_set_fixes import TODAY, Wire, claude_body, nf, read, ticket_fields, ticket_line, v
from tests.authz_world import world  # noqa: F401  (fixture)
from tools import ai_smoke_read

NO_QUANTITIES = "No quantities were read."
PDF = b"%PDF-1.4 made up"


# --- 1. A ticket with no quantities ----------------------------------------------------------------------------------

def ticket_with(**values):
    return {**ticket_fields(), **values}


def ticket(**values):
    return read(json.dumps({"type": "delivery_ticket", "fields": ticket_with(**values)}), "delivery_ticket")


def test_the_haiku_finding_a_header_with_no_lines_and_an_empty_ready_mix_is_marked():
    for empty in (None, {"mix": nf(), "yards": nf(), "batch_time": nf(), "truck_number": nf()}):
        summary = summary_for(ticket(ready_mix=empty))
        assert not summary.all_match and summary.label == "1 to check"
        assert [(c.code, c.field, c.reason) for c in summary.checks] == [("no_quantities", None, NO_QUANTITIES)]


def test_ready_mix_yards_alone_is_accepted_without_the_mark():
    summary = summary_for(ticket(ready_mix={"mix": nf(), "yards": v("9.5"), "batch_time": nf(), "truck_number": nf()}))
    assert summary.all_match


def test_lines_alone_are_accepted_without_the_mark():
    assert summary_for(ticket(ready_mix=None, lines=[ticket_line()])).all_match


def test_lines_that_all_lack_a_delivered_quantity_are_marked_too():
    """Build prompt 10, Part 0: lines read but none with a delivered quantity is still no quantities."""
    empty = [ticket_line(quantity_delivered=""), ticket_line(quantity_delivered="", quantity_ordered="")]
    summary = summary_for(ticket(ready_mix=None, lines=empty))
    assert [(c.code, c.reason) for c in summary.checks] == [("no_quantities", NO_QUANTITIES)]
    one = [ticket_line(quantity_delivered=""), ticket_line()]                    # one line delivered: no mark
    assert summary_for(ticket(ready_mix=None, lines=one)).all_match
    yards = {"mix": nf(), "yards": v("9.5"), "batch_time": nf(), "truck_number": nf()}
    assert summary_for(ticket(ready_mix=yards, lines=empty)).all_match          # yards count as a quantity


def test_ready_mix_is_in_the_no_page_schema_claude_is_sent_for_a_ticket():
    assert SF.accepted_form("claude", "delivery_ticket") == SF.NO_PAGE
    fields = SF.form_type_schema("delivery_ticket", SF.NO_PAGE)["properties"]["fields"]
    assert "ready_mix" in fields["required"]
    group = fields["properties"]["ready_mix"]
    branch = next(b for b in group["anyOf"] if b.get("type") == "object")
    assert set(branch["properties"]) == {"mix", "yards", "batch_time", "truck_number"}
    assert "page" not in branch["properties"]["yards"]["properties"]
    yards_only = {"type": "delivery_ticket", "fields": ticket_with(ready_mix={
        "mix": {"value": None, "as_printed": None, "found": False}, "yards": {"value": "9.5", "as_printed": "9.5 yd",
                                                                             "found": True},
        "batch_time": {"value": None, "as_printed": None, "found": False},
        "truck_number": {"value": None, "as_printed": None, "found": False}})}
    wire = Wire(claude_body(json.dumps({"document": yards_only})))
    reader = ClaudeReader("m-1", FakeKeyStore("k-1"), transport=wire)
    outcome = read_document(reader, PDF, "application/pdf", today=TODAY, type_hint="delivery_ticket")
    sent = json.dumps(wire.sent[0]["output_config"]["format"]["schema"])
    assert '"ready_mix"' in sent and '"yards"' in sent
    assert outcome.ok and outcome.result.fields["ready_mix"]["yards"].value == "9.5"
    assert summary_for(outcome.result).all_match                       # yards and no lines: accepted, no mark


# --- 2. Payroll-provider fees ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("raw", [
    "GUSTO FEE 123456", "GUSTO SERVICE FEE", "ADP FEES", "ADP INVOICE 55123", "PAYCHEX INV 88213",
    "PAYCHEX SERVICES", "ACH DEBIT GUSTO INVOICES", "FEE GUSTO", "ADP PAYROLL FEES"])
def test_a_payroll_provider_fee_is_payroll_service(raw):
    assert B.local_kind(raw) == B.PAYROLL_SERVICE and B.clean_merchant(raw) is None
    proposal = B.propose_coding(B.BankLine("2026-11-10", raw, 9_500, "out"), B.BankLinePorts(
        B.InMemoryMatches(), B.InMemoryRules(), B.InMemoryHistory(), lambda merchant: pytest.fail("never looked up")))
    assert (proposal.basis, proposal.category, proposal.kind) == (B.ASSISTANT, "payroll_service", B.PAYROLL_SERVICE)
    assert proposal.coding.account_role == "payroll_service_fees"


@pytest.mark.parametrize("raw, kind", [
    ("GUSTO NET PAY", B.PAYROLL), ("ADP WAGE PAY", B.PAYROLL), ("PAYCHEX PAYROLL 1234", B.PAYROLL),
    ("GUSTO TAX 5521", B.PAYROLL), ("ADP TAX", B.PAYROLL), ("SERVICE FEE", B.BANK_FEE),
    ("MONTHLY SERVICE FEE", B.BANK_FEE), ("GUSTO FEEDBACK", B.PAYROLL)])
def test_other_payroll_and_fee_lines_are_unchanged(raw, kind):
    assert B.local_kind(raw) == kind


@pytest.mark.parametrize("raw", ["GUSTOSO FEE", "ADPX SERVICE", "PAYCHEXY INVOICE", "SERVICE ADPS"])
def test_a_word_that_only_contains_a_provider_name_is_not_one(raw):
    assert B.local_kind(raw) != B.PAYROLL_SERVICE


def test_payroll_service_is_a_local_kind_with_a_category():
    assert B.PAYROLL_SERVICE in B.LOCAL_KINDS
    assert B.LOCAL_KIND_CATEGORIES[B.PAYROLL_SERVICE] == "payroll_service"


# --- 3. A cut-off document reply is charged like a statement ---------------------------------------------------------

def test_the_reader_names_a_cut_off_call_as_statements_do():
    assert CUT_OFF == STATEMENT_CUT_OFF
    words = []
    outcome = read_document(FakeProvider([CutOffError("cut", 0, 0)]), PDF, "application/pdf", today=TODAY,
                            type_hint="vendor_bill", after_call=lambda i, o, w: words.append((i, o, w)))
    assert words == [(0, 0, CUT_OFF)] and not outcome.ok
    other = []
    read_document(FakeProvider([ProviderError("x", status=503)]), PDF, "application/pdf", today=TODAY,
                  after_call=lambda i, o, w: other.append(w))
    assert other == ["failed: provider 503"]


def test_a_cut_off_reply_with_no_count_is_recorded_at_the_estimate(gate_setup):
    _, context, ports = gate_setup
    tokens = RF.estimate_tokens("Google Gemini", PDF, "application/pdf")
    result = RF.read_file(context, ports, FakeProvider([CutOffError("cut")]), ports.key, PDF, "application/pdf",
                          "vendor_bill")
    (row,) = result.rows
    assert (row.input_tokens, row.output_tokens, row.outcome) == (*tokens, CUT_OFF)
    assert row.cost_millicents == cost_millicents(GATE_PRICE, *tokens) > 0


def test_a_cut_off_reply_with_counts_keeps_them_and_fills_only_a_missing_one(gate_setup):
    _, context, ports = gate_setup
    tokens = RF.estimate_tokens("Google Gemini", PDF, "application/pdf")
    result = RF.read_file(context, ports, FakeProvider([CutOffError("cut", 700, 0)]), ports.key, PDF,
                          "application/pdf", "vendor_bill")
    assert (result.rows[0].input_tokens, result.rows[0].output_tokens) == (700, tokens[1])
    result = RF.read_file(context, ports, FakeProvider([CutOffError("cut", 700, 300)]), ports.key, PDF,
                          "application/pdf", "vendor_bill")
    assert (result.rows[0].input_tokens, result.rows[0].output_tokens) == (700, 300)


def test_another_failure_with_no_count_is_still_recorded_at_zero(gate_setup):
    _, context, ports = gate_setup
    result = RF.read_file(context, ports, FakeProvider([ProviderError("x", status=503)]), ports.key, PDF,
                          "application/pdf", "vendor_bill")
    assert (result.rows[0].input_tokens, result.rows[0].output_tokens, result.rows[0].cost_millicents) == (0, 0, 0)


# --- 4. The knowledge step's unknown is cached on its own ------------------------------------------------------------

SEARCH_PRICE = Price(input_cents_per_million=100, output_cents_per_million=500, web_search_cents_per_thousand=1_000)


@pytest.fixture
def priced(setup):
    context, ports, company = setup
    return context, replace(ports, prices=InMemoryPrices({("Google Gemini", "m-1"): SEARCH_PRICE})), company


def look(setup, provider, cache, name="Joes Supply"):
    context, ports, _ = setup
    return M.lookup_merchant(context, ports, provider, name, cache=cache)


class FailingThenAnswering(M.FakeMerchantProvider):
    def __init__(self, answer):
        super().__init__({}, search={"Joes Supply": answer}, search_error=ProviderError("x", status=503))

    def answer_next(self):
        self._search_error = None


def test_after_a_failed_search_a_later_line_retries_only_the_search(priced):
    fake, cache = FailingThenAnswering("building_materials"), M.InMemoryMerchantCache()
    assert look(priced, fake, cache) == B.UNKNOWN
    assert cache.entries == {} and cache.model_knew_nothing(priced[2], "JOES SUPPLY")
    fake.answer_next()
    assert look(priced, fake, cache) == "building_materials"
    assert fake.asked == ["Joes Supply"] and fake.searched == ["Joes Supply", "Joes Supply"]
    assert [r.form_code for r in priced[1].usage.rows] == \
        ["lookup.merchant", "lookup.merchant_search", "lookup.merchant_search"]
    assert look(priced, fake, cache) == "building_materials" and len(fake.searched) == 2     # now cached in full


def test_after_the_cap_stopped_the_search_a_later_line_retries_only_the_search(priced):
    context, ports, company = priced
    estimate = cost_millicents(SEARCH_PRICE, M.SEARCH_INPUT_TOKENS, M.SEARCH_OUTPUT_TOKENS, web_searches=1)
    knowledge = cost_millicents(SEARCH_PRICE, 400, 20)
    ports.usage.append(UsageRow(context.now, company, 999, "Google Gemini", "m-1", "read.any", 1, 1,
                                2_500_000 - knowledge - estimate + 1, "read", "2026-12"))
    fake, cache = M.FakeMerchantProvider({}, search={"Joes Supply": "fuel"}), M.InMemoryMerchantCache()
    assert look(priced, fake, cache) == B.UNKNOWN and fake.searched == []
    assert look(priced, fake, cache) == B.UNKNOWN                 # still no room: no knowledge call, no search
    assert fake.asked == ["Joes Supply"] and fake.searched == [] and len(ports.usage.rows) == 2


def test_the_knowledge_unknown_is_per_company(priced):
    fake, cache = FailingThenAnswering("fuel"), M.InMemoryMerchantCache()
    look(priced, fake, cache)
    assert not cache.model_knew_nothing(priced[2] + 1, "Joes Supply")


def test_with_the_switch_off_the_knowledge_unknown_makes_no_search(priced):
    context, ports, company = priced
    fake, cache = FailingThenAnswering("fuel"), M.InMemoryMerchantCache()
    look(priced, fake, cache)
    fake.answer_next()
    off = replace(ports, settings=type(ports.settings)({company: replace(ON, lookup_merchants=False)}))
    assert M.lookup_merchant(context, off, fake, "Joes Supply", cache=cache) is None
    assert fake.searched == ["Joes Supply"]


def test_a_known_answer_is_not_put_in_the_knowledge_cache(priced):
    fake, cache = M.FakeMerchantProvider({"Joes Supply": "fuel"}, search={}), M.InMemoryMerchantCache()
    assert look(priced, fake, cache) == "fuel" and cache.model_unknown == set()


def test_a_provider_that_cannot_search_caches_its_unknown_as_before(priced):
    fake, cache = M.FakeMerchantProvider({}), M.InMemoryMerchantCache()
    assert look(priced, fake, cache) == B.UNKNOWN
    assert cache.get(priced[2], "Joes Supply") == B.UNKNOWN and cache.model_unknown == set()


def test_a_failed_knowledge_call_is_not_cached_either_way(priced):
    fake = M.FakeMerchantProvider({}, error=ProviderError("x", status=503), search={"Joes Supply": "fuel"})
    cache = M.InMemoryMerchantCache()
    assert look(priced, fake, cache) is None and cache.entries == {} and cache.model_unknown == set()


# --- 5. The search price -----------------------------------------------------------------------------------------------

def test_claude_gets_the_search_fee_by_default_and_a_set_one_is_kept():
    assert SEARCH_PRICE_DEFAULTS == {"Anthropic Claude": 1_000}
    prices = InMemoryPrices({("Anthropic Claude", "m-1"): Price(100, 500), ("Anthropic Claude", "m-2"): Price(1, 1, 700),
                             ("Google Gemini", "g-1"): Price(100, 500)})
    assert prices.get("Anthropic Claude", "m-1").web_search_cents_per_thousand == 1_000
    assert cost_millicents(prices.get("Anthropic Claude", "m-1"), 0, 0, web_searches=1) == 1_000   # $10 / 1,000 = 1 cent
    assert prices.get("Anthropic Claude", "m-2").web_search_cents_per_thousand == 700
    assert prices.get("Google Gemini", "g-1").web_search_cents_per_thousand is None
    assert prices.get("Anthropic Claude", "unknown-model") is None                       # no price: no call, no search


def test_with_no_price_at_all_there_is_still_no_search(setup):
    context, ports, company = setup
    claude = replace(ports, prices=InMemoryPrices({}),
                     settings=type(ports.settings)({company: replace(ON, provider="Anthropic Claude")}))
    fake = M.FakeMerchantProvider({}, search={"Joes Supply": "fuel"})
    assert M.lookup_merchant(context, claude, fake, "Joes Supply", cache=M.InMemoryMerchantCache()) is None
    assert fake.asked == fake.searched == []


def test_a_claude_price_with_no_search_fee_of_its_own_can_search(setup):
    context, ports, company = setup
    claude = replace(ports, prices=InMemoryPrices({("Anthropic Claude", "m-1"): Price(100, 500)}),
                     settings=type(ports.settings)({company: replace(ON, provider="Anthropic Claude")}))
    fake = M.FakeMerchantProvider({}, search={"Joes Supply": "fuel"})
    assert M.lookup_merchant(context, claude, fake, "Joes Supply", cache=M.InMemoryMerchantCache()) == "fuel"
    assert claude.usage.rows[-1].web_searches == 1 and claude.usage.rows[-1].cost_millicents >= 1_000


# --- The smoke tool ------------------------------------------------------------------------------------------------------

class TwoReplies:
    def __init__(self, *replies):
        self.replies, self.bodies = list(replies), []

    def __call__(self, method, url, headers, body, timeout):
        self.bodies.append(json.loads(body))
        return 200, self.replies.pop(0)


def smoke(monkeypatch, wire, *extra, provider="claude"):
    monkeypatch.setattr(ai_smoke_read, "AiKeyStore", lambda credentials, ref: FakeKeyStore("k-1"))
    real = ai_smoke_read.reader_for
    monkeypatch.setattr(ai_smoke_read, "reader_for", lambda p, m, s, **o: real(p, m, s, transport=wire, **o))
    return ai_smoke_read.main(["--categorize", "SQ *JOES SUPPLY TACOMA WA 1234", "--test-data-only", "--model", "m-1",
                               "--provider", provider, *extra])


def test_the_tool_with_search_shows_the_knowledge_step_the_search_and_the_category(offline, monkeypatch, capsys):
    wire = TwoReplies(claude_reply("unknown"), search_reply("building_materials")[1])
    assert smoke(monkeypatch, wire, "--search", "--price-in", "100", "--price-out", "500") == 0
    out = capsys.readouterr().out
    assert out.splitlines() == [
        "Merchant: Joes Supply", "Knowledge step: did not know. Tokens: 310 in, 9 out.",
        "Search: ran (1 searches). Tokens: 7000 in, 12 out.", "Category: building_materials.",
        f"Estimated cost: {(cost_millicents(Price(100, 500), 310, 9) + cost_millicents(Price(100, 500, 1000), 7000, 12, 1)) / 1000:.3f} cents."]
    assert "tools" not in wire.bodies[0] and wire.bodies[1]["tools"][0]["name"] == "web_search"
    assert "k-1" not in out


def test_the_tool_without_search_runs_none(offline, monkeypatch, capsys):
    wire = TwoReplies(claude_reply("unknown"))
    assert smoke(monkeypatch, wire) == 0
    assert capsys.readouterr().out.splitlines()[2:] == ["Search: not run (add --search to allow one).",
                                                         "Category: unknown."]
    assert len(wire.bodies) == 1


def test_the_tool_on_gemini_makes_no_search_even_with_the_flag(offline, monkeypatch, capsys):
    from tests.ai.test_ai_merchant import gemini_reply
    wire = TwoReplies(gemini_reply("unknown"))
    assert smoke(monkeypatch, wire, "--search", provider="gemini") == 0
    assert "Search: not run (Google Gemini makes no search call)." in capsys.readouterr().out
    assert len(wire.bodies) == 1


def test_the_tool_does_not_search_a_merchant_the_model_knew(offline, monkeypatch, capsys):
    wire = TwoReplies(claude_reply("fuel"))
    assert smoke(monkeypatch, wire, "--search") == 0
    assert capsys.readouterr().out.splitlines()[1:] == ["Knowledge step: answered. Tokens: 310 in, 9 out.",
                                                         "Search: not needed.", "Category: fuel."]
    assert len(wire.bodies) == 1


def test_the_tool_reports_a_failed_search(offline, monkeypatch, capsys):
    wire = TwoReplies(claude_reply("unknown"), b"not json")
    assert smoke(monkeypatch, wire, "--search") == 1
    out = capsys.readouterr().out
    assert "Search: failed: " in out and out.endswith("Category: unknown.\n")
