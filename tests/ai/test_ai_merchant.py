"""Build prompt 6, part B: the merchant look-up (setting, cache, gate, usage), both adapters' requests, the privacy
tests of item 8, and the smoke tool's --categorize. No network: every transport here is a fake."""
import getpass
import json
import socket
from dataclasses import replace

import pytest

from modules import platform_support
from modules.ai import banklines as B
from modules.ai import gate
from modules.ai import merchant as M
from modules.ai.ai_key import FakeKeyStore
from modules.ai.claude import ClaudeReader
from modules.ai.gemini import GeminiReader
from modules.ai.instructions import LOOKUP_INSTRUCTIONS
from modules.ai.ports import (AiPorts, AiSettings, InMemoryPrices, InMemorySettings, InMemoryUsage, Price,
                              cost_millicents)
from modules.ai.provider import ProviderError
from tests.authz_world import world  # noqa: F401  (fixture)
from tools import ai_smoke_read

TODAY = "2026-12-01"
PRICE = Price(input_cents_per_million=100, output_cents_per_million=500)
ON = AiSettings(provider="gemini", assistant_on=True, paid_plan_confirmed=True, model="m-1", secret_ref="c1", lookup_merchants=True)
COMPANY_NAME = "Made-Up Builders LLC"


@pytest.fixture
def setup(world):
    user = world.user("ana")
    world.role("PARENT", "USES_AI", ["ai.use"])
    world.grant(user, "PARENT", "USES_AI")
    context = replace(world.ctx(user, "PARENT", origin="Agent"), now=TODAY + "T15:04:05+00:00", today=TODAY)
    company = world.company_id("PARENT")
    ports = AiPorts(settings=InMemorySettings({company: ON}), usage=InMemoryUsage(),
                    prices=InMemoryPrices({("gemini", "m-1"): PRICE}), key=FakeKeyStore("k-1"))
    return context, ports, company


def look(setup, provider, name="Joes Supply", cache=None, settings=None):
    context, ports, company = setup
    if settings is not None:
        ports = replace(ports, settings=InMemorySettings({company: settings}))
    return M.lookup_merchant(context, ports, provider, name, cache=cache or M.InMemoryMerchantCache())


# --- The look-up: setting, cache, gate, usage -----------------------------------------------------------------------

def test_a_look_up_passes_the_gate_and_writes_one_row(setup):
    fake = M.FakeMerchantProvider({"Joes Supply": "building_materials"})
    assert look(setup, fake) == "building_materials" and fake.asked == ["Joes Supply"]
    [row] = setup[1].usage.rows
    assert (row.form_code, row.outcome, row.input_tokens, row.output_tokens, row.model) == \
        ("lookup.merchant", "read", 400, 20, "m-1")
    assert M.FORM_CODE == "lookup.merchant" and M.SETTING_LABEL == "Look up merchants on the web"


def test_with_the_setting_off_no_call_is_made(setup):
    fake = M.FakeMerchantProvider({"Joes Supply": "fuel"})
    assert look(setup, fake, settings=replace(ON, lookup_merchants=False)) is None
    assert fake.asked == [] and setup[1].usage.rows == []
    assert AiSettings().lookup_merchants is False                    # off by default


def test_each_merchant_is_asked_once_and_the_answer_reused(setup):
    fake, cache = M.FakeMerchantProvider({"Joes Supply": "fuel", "Acme": "nonsense"}), M.InMemoryMerchantCache()
    assert [look(setup, fake, n, cache) for n in ("Joes Supply", "JOES SUPPLY", "Acme", "Acme")] == \
        ["fuel", "fuel", "unknown", "unknown"]
    assert fake.asked == ["Joes Supply", "Acme"] and len(setup[1].usage.rows) == 2


def test_the_cache_is_per_company():
    cache = M.InMemoryMerchantCache()
    cache.put(1, "Joes Supply", "fuel")
    assert cache.get(1, "joes supply") == "fuel" and cache.get(2, "Joes Supply") is None


@pytest.mark.parametrize("settings", [replace(ON, assistant_on=False), replace(ON, paid_plan_confirmed=False),
                                      replace(ON, model=None), replace(ON, model="no-price"),
                                      replace(ON, company_cap_cents=0)])
def test_the_gate_refuses_and_no_call_is_made(setup, settings):
    fake = M.FakeMerchantProvider({"Joes Supply": "fuel"})
    assert look(setup, fake, settings=settings) is None and fake.asked == [] and setup[1].usage.rows == []


def test_a_role_without_ai_use_is_refused(world):
    user = world.user("bo")
    context = replace(world.ctx(user, "PARENT", origin="Agent"), now=TODAY + "T15:04:05+00:00", today=TODAY)
    ports = AiPorts(settings=InMemorySettings({world.company_id("PARENT"): ON}), usage=InMemoryUsage(),
                    prices=InMemoryPrices({("gemini", "m-1"): PRICE}), key=FakeKeyStore("k-1"))
    fake = M.FakeMerchantProvider({"Joes Supply": "fuel"})
    assert M.lookup_merchant(context, ports, fake, "Joes Supply", cache=M.InMemoryMerchantCache()) is None
    assert fake.asked == []


def test_the_gate_gets_this_look_ups_estimate(setup, monkeypatch):
    seen, real = [], gate.check_before_read
    monkeypatch.setattr(gate, "check_before_read", lambda c, p, e: seen.append(e) or real(c, p, e))
    look(setup, M.FakeMerchantProvider({}))
    assert seen == [cost_millicents(PRICE, M.INPUT_TOKENS, M.OUTPUT_TOKENS)]


def test_a_failed_call_is_recorded_and_not_cached(setup):
    cache = M.InMemoryMerchantCache()
    failing = M.FakeMerchantProvider(error=ProviderError("The AI service did not answer.", status=503))
    assert look(setup, failing, cache=cache) is None
    assert [r.outcome for r in setup[1].usage.rows] == ["failed: provider 503"] and cache.entries == {}
    assert look(setup, M.FakeMerchantProvider({"Joes Supply": "fuel"}), cache=cache) == "fuel"


@pytest.mark.parametrize("name", [None, ""])
def test_no_name_no_look_up(setup, name):
    fake = M.FakeMerchantProvider({})
    assert look(setup, fake, name=name) is None and fake.asked == []


# --- Both adapters: the request holds the cleaned name and the category list only ----------------------------------

def claude_reply(category):
    return json.dumps({"content": [{"type": "text", "text": json.dumps({"category": category})}],
                       "stop_reason": "end_turn", "usage": {"input_tokens": 310, "output_tokens": 9}}).encode()


def gemini_reply(category):
    return json.dumps({"candidates": [{"content": {"parts": [{"text": json.dumps({"category": category})}]},
                                       "finishReason": "STOP"}],
                       "usageMetadata": {"promptTokenCount": 290, "candidatesTokenCount": 8}}).encode()


class Wire:
    """A fake transport that keeps every request body sent."""

    def __init__(self, reply):
        self.reply, self.bodies, self.urls = reply, [], []

    def __call__(self, method, url, headers, body, timeout):
        self.urls.append(url)
        self.bodies.append(body)
        return 200, self.reply


ADAPTERS = [(ClaudeReader, claude_reply), (GeminiReader, gemini_reply)]


def expected_body(adapter, name):
    schema = B.lookup_schema()
    if adapter is ClaudeReader:
        return {"model": "m-1", "max_tokens": B.LOOKUP_MAX_TOKENS, "system": [{"type": "text", "text": LOOKUP_INSTRUCTIONS}],
                "messages": [{"role": "user", "content": [{"type": "text", "text": name}]}],
                "output_config": {"format": {"type": "json_schema", "schema": schema}}}
    return {"systemInstruction": {"parts": [{"text": LOOKUP_INSTRUCTIONS}]},
            "contents": [{"role": "user", "parts": [{"text": name}]}],
            "generationConfig": {"responseMimeType": "application/json", "responseJsonSchema": schema,
                                 "maxOutputTokens": B.LOOKUP_MAX_TOKENS}, "store": False}


@pytest.mark.parametrize("adapter, reply", ADAPTERS)
def test_the_request_is_exactly_the_name_and_the_list(adapter, reply):
    wire = Wire(reply("fuel"))
    reader = adapter("m-1", FakeKeyStore("k-1"), transport=wire)
    assert reader.categorize_merchant("Joes Supply")[0] == "fuel"
    [sent] = wire.bodies
    assert json.loads(sent) == expected_body(adapter, "Joes Supply")
    assert "tools" not in json.loads(sent) and b"google_search" not in sent and b"web_search" not in sent
    assert B.lookup_schema()["properties"]["category"]["enum"] == list(B.CATEGORIES)


@pytest.mark.parametrize("adapter, reply", ADAPTERS)
@pytest.mark.parametrize("answer, category", [("fuel", "fuel"), ("groceries", "unknown"), ("FUEL", "unknown")])
def test_a_reply_outside_the_list_is_unknown_on_both(adapter, reply, answer, category):
    reader = adapter("m-1", FakeKeyStore("k-1"), transport=Wire(reply(answer)))
    assert reader.categorize_merchant("Joes Supply")[0] == category


def test_gemini_keeps_its_schema_style_for_the_look_up():
    wire = Wire(gemini_reply("fuel"))
    GeminiReader("m-1", FakeKeyStore("k-1"), transport=wire, schema_style="responseFormat").categorize_merchant("Acme")
    config = json.loads(wire.bodies[0])["generationConfig"]
    assert config["responseFormat"]["text"] == {"mimeType": "APPLICATION_JSON", "schema": B.lookup_schema()}


@pytest.mark.parametrize("adapter, reply", ADAPTERS)
def test_a_provider_error_reaches_the_look_up_as_a_failure(adapter, reply, setup):
    reader = adapter("m-1", FakeKeyStore("k-1"), transport=lambda *a: (500, b""))
    assert look(setup, reader) is None and setup[1].usage.rows[0].outcome.startswith("failed: provider")


LINE = B.BankLine("2026-11-10", "SQ *JOES SUPPLY 4455 REF 77120 11/10 TACOMA WA 1234", 4_605, "out",
                  bank_account_id=7, reference="77120")


def coding_ports(setup, reader, cache=None):
    context, ports, _ = setup
    cache = cache or M.InMemoryMerchantCache()
    lookup = lambda name: M.lookup_merchant(context, ports, reader, name, cache=cache)  # noqa: E731
    return B.BankLinePorts(B.InMemoryMatches(), B.InMemoryRules(), B.InMemoryHistory(), lookup)


@pytest.mark.parametrize("adapter, reply", ADAPTERS)
def test_item_8_the_look_up_holds_nothing_from_the_books(adapter, reply, setup):
    wire = Wire(reply("building_materials"))
    proposal = B.propose_coding(LINE, coding_ports(setup, adapter("m-1", FakeKeyStore("k-1"), transport=wire)))
    assert (proposal.basis, proposal.category) == (B.ASSISTANT, "building_materials")
    [sent] = wire.bodies
    assert json.loads(sent) == expected_body(adapter, "Joes Supply")
    for leak in ("4605", "46.05", "2026-11-10", "11/10", "4455", "77120", "1234", "TACOMA", "Tacoma", "SQ *",
                 COMPANY_NAME, "PARENT", "Bearer", "k-1"):
        assert leak.encode() not in sent, leak


@pytest.mark.parametrize("adapter, reply", ADAPTERS)
@pytest.mark.parametrize("raw", ["ZELLE TO JOHN SMITH", "Zelle payment from Maria Lopez 8812", "VENMO JANE DOE",
                                 "CHECK 1043", "ATM WITHDRAWAL", "ONLINE TRANSFER TO SAV 4455", "GUSTO NET PAY",
                                 "IRS USATAXPYMT", "SBA LN PMT", "INTEREST PAYMENT", "MONTHLY SERVICE FEE",
                                 "FEDWIRE CREDIT VIA ABC BANK"])
def test_item_8_no_look_up_for_the_local_kinds(adapter, reply, raw, setup):
    wire = Wire(reply("fuel"))
    line = B.BankLine("2026-11-10", raw, 100, "out")
    B.propose_coding(line, coding_ports(setup, adapter("m-1", FakeKeyStore("k-1"), transport=wire)))
    assert wire.bodies == [] and setup[1].usage.rows == []


@pytest.mark.parametrize("adapter, reply", ADAPTERS)
def test_item_8_with_the_setting_off_no_call(adapter, reply, setup):
    wire = Wire(reply("fuel"))
    context, ports, company = setup
    ports = replace(ports, settings=InMemorySettings({company: replace(ON, lookup_merchants=False)}))
    lookup = lambda name: M.lookup_merchant(context, ports, adapter("m-1", FakeKeyStore("k-1"), transport=wire), name,  # noqa: E731
                                            cache=M.InMemoryMerchantCache())
    proposal = B.propose_coding(LINE, B.BankLinePorts(B.InMemoryMatches(), B.InMemoryRules(), B.InMemoryHistory(),
                                                      lookup))
    assert proposal.basis == B.NOT_SURE and wire.bodies == []


def test_item_8_a_persons_name_after_zelle_never_reaches_the_provider(setup):
    wires = [Wire(claude_reply("fuel")), Wire(gemini_reply("fuel"))]
    for wire, adapter in zip(wires, (ClaudeReader, GeminiReader)):
        reader = adapter("m-1", FakeKeyStore("k-1"), transport=wire)
        for raw in ("ZELLE TO JOHN SMITH", "SQ *ZELLE JOHN SMITH", "JOHN SMITH ZELLE"):
            B.propose_coding(B.BankLine("2026-11-10", raw, 100, "out"), coding_ports(setup, reader))
        assert wire.bodies == []
    assert B.clean_merchant("ZELLE TO JOHN SMITH") is None


# --- The smoke tool: --categorize -----------------------------------------------------------------------------------

@pytest.fixture
def offline(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("nothing may be asked for or sent here")
    monkeypatch.setattr(getpass, "getpass", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    return forbidden


def test_the_tool_prints_only_the_merchant_without_a_key(offline, monkeypatch, capsys):
    monkeypatch.setattr(ai_smoke_read, "AiKeyStore", lambda credentials, ref: FakeKeyStore(None))
    assert ai_smoke_read.main(["--categorize", "SQ *JOES SUPPLY TACOMA WA 1234", "--test-data-only", "--model", "m-1"]) == 0
    assert capsys.readouterr().out == "Merchant: Joes Supply\n"


def test_the_tool_without_test_data_only_reads_no_key(offline, monkeypatch, capsys):
    monkeypatch.setattr(platform_support, "credential_read", offline)
    assert ai_smoke_read.main(["--categorize", "SQ *JOES SUPPLY TACOMA WA 1234", "--model", "m-1"]) == 0
    assert capsys.readouterr().out == "Merchant: Joes Supply\n"


@pytest.mark.parametrize("raw, line", [("ZELLE TO JOHN SMITH", "Merchant: none (person to person; no look-up is made).\n"),
                                       ("12/04 #1234", "Merchant: none (no name found; no look-up is made).\n")])
def test_the_tool_prints_no_merchant_for_a_local_kind(offline, monkeypatch, capsys, raw, line):
    monkeypatch.setattr(platform_support, "credential_read", offline)
    assert ai_smoke_read.main(["--categorize", raw, "--test-data-only", "--model", "m-1"]) == 0
    assert capsys.readouterr().out == line


@pytest.mark.parametrize("provider, reply", [("claude", claude_reply), ("gemini", gemini_reply)])
def test_the_tool_with_a_key_prints_the_category(offline, monkeypatch, capsys, provider, reply):
    wire = Wire(reply("building_materials"))
    monkeypatch.setattr(ai_smoke_read, "AiKeyStore", lambda credentials, ref: FakeKeyStore("k-1"))
    real = ai_smoke_read.reader_for
    monkeypatch.setattr(ai_smoke_read, "reader_for", lambda p, m, s, **o: real(p, m, s, transport=wire, **o))
    assert ai_smoke_read.main(["--categorize", "SQ *JOES SUPPLY TACOMA WA 1234", "--test-data-only", "--model", "m-1",
                               "--provider", provider]) == 0
    out = capsys.readouterr().out
    assert out.startswith("Merchant: Joes Supply\nKnowledge step: answered. Tokens: ")
    assert out.endswith("Search: not needed.\nCategory: building_materials.\n")
    assert json.loads(wire.bodies[0]) == expected_body(ClaudeReader if provider == "claude" else GeminiReader,
                                                       "Joes Supply")
    assert "k-1" not in out


class Answers:
    """A provider whose raw answer has not been checked against the list."""

    def __init__(self, answer):
        self.answer = answer

    def categorize_merchant(self, name):
        return self.answer, 10, 1


@pytest.mark.parametrize("answer", ["groceries", None, 3, "Fuel"])
def test_the_look_up_itself_turns_an_answer_outside_the_list_into_unknown(setup, answer):
    cache = M.InMemoryMerchantCache()
    assert look(setup, Answers(answer), cache=cache) == "unknown"
    assert cache.get(setup[2], "Joes Supply") == "unknown"


def test_the_tool_never_sends_without_test_data_only_even_with_a_key(offline, monkeypatch, capsys):
    monkeypatch.setattr(ai_smoke_read, "AiKeyStore", lambda credentials, ref: FakeKeyStore("k-1"))
    monkeypatch.setattr(ai_smoke_read, "reader_for", offline)
    assert ai_smoke_read.main(["--categorize", "SQ *JOES SUPPLY TACOMA WA 1234", "--model", "m-1"]) == 0
    assert capsys.readouterr().out == "Merchant: Joes Supply\n"
