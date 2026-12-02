"""Build prompt 8, Part D: merchant search only when unsure (owner 12/02 1:22 AM). Model knowledge first; one Claude
web search (max_uses 1, no dynamic filtering) only for a merchant it cannot place, with the Admin switch on; only the
cleaned name is searched; Gemini makes no search call. The gate runs before the search with the search fee in its
estimate; the usage row records the search count; the result is cached per company, a failed search is not."""
import json
from dataclasses import replace

import pytest

from modules.ai import banklines as B
from modules.ai import gate
from modules.ai import merchant as M
from modules.ai.ai_key import FakeKeyStore
from modules.ai.claude import WEB_SEARCH_TOOL, ClaudeReader
from modules.ai.gemini import GeminiReader
from modules.ai.instructions import LOOKUP_INSTRUCTIONS, LOOKUP_SEARCH_TEXT
from modules.ai.ports import InMemoryPrices, InMemorySettings, Price, UsageRow, cost_millicents
from modules.ai.provider import ProviderError
from tests.ai.test_ai_merchant import ON, TODAY, setup  # noqa: F401  (fixture)
from tests.authz_world import world  # noqa: F401  (fixture)

PRICE = Price(input_cents_per_million=100, output_cents_per_million=500, web_search_cents_per_thousand=1_000)


@pytest.fixture
def priced(setup):
    context, ports, company = setup
    return context, replace(ports, prices=InMemoryPrices({("Google Gemini", "m-1"): PRICE})), company


def look(setup, provider, name="Joes Supply", cache=None, settings=None):
    context, ports, company = setup
    if settings is not None:
        ports = replace(ports, settings=InMemorySettings({company: settings}))
    return M.lookup_merchant(context, ports, provider, name, cache=cache or M.InMemoryMerchantCache())


# --- The four cases of the prompt ------------------------------------------------------------------------------------

def test_a_known_name_makes_no_search(priced):
    fake = M.FakeMerchantProvider({"Joes Supply": "building_materials"}, search={"Joes Supply": "fuel"})
    assert look(priced, fake) == "building_materials" and fake.searched == []
    assert [r.form_code for r in priced[1].usage.rows] == ["lookup.merchant"]


def test_an_unknown_name_with_the_switch_on_makes_one_search(priced):
    fake, cache = M.FakeMerchantProvider({}, search={"Joes Supply": "building_materials"}), M.InMemoryMerchantCache()
    assert look(priced, fake, cache=cache) == "building_materials"
    assert fake.asked == fake.searched == ["Joes Supply"]
    first, second = priced[1].usage.rows
    assert (first.form_code, first.web_searches) == ("lookup.merchant", 0)
    assert (second.form_code, second.web_searches, second.input_tokens, second.output_tokens) == \
        ("lookup.merchant_search", 1, 9_000, 30)
    assert second.cost_millicents == cost_millicents(PRICE, 9_000, 30) + 1_000          # the fee: 1 cent a search
    assert look(priced, fake, "JOES SUPPLY", cache) == "building_materials"            # cached for the company
    assert fake.asked == fake.searched == ["Joes Supply"]


def test_with_the_switch_off_no_search_and_no_call(priced):
    fake = M.FakeMerchantProvider({}, search={"Joes Supply": "fuel"})
    assert look(priced, fake, settings=replace(ON, lookup_merchants=False)) is None
    assert fake.asked == fake.searched == [] and priced[1].usage.rows == []


def test_with_the_cap_reached_before_the_search_no_search(priced, monkeypatch):
    context, ports, _ = priced
    estimate = cost_millicents(PRICE, M.SEARCH_INPUT_TOKENS, M.SEARCH_OUTPUT_TOKENS, web_searches=1)
    seen, real = [], gate.check_before_read
    monkeypatch.setattr(gate, "check_before_read", lambda c, p, e: seen.append(e) or real(c, p, e))
    knowledge = cost_millicents(PRICE, 400, 20)
    ports.usage.append(UsageRow(context.now, context.company_id, 999, "Google Gemini", "m-1", "read.any", 1, 1,
                                2_500_000 - knowledge - estimate + 1, "read", "2026-12"))    # room for one call only
    fake, cache = M.FakeMerchantProvider({}, search={"Joes Supply": "fuel"}), M.InMemoryMerchantCache()
    assert look(priced, fake, cache=cache) == B.UNKNOWN
    assert fake.asked == ["Joes Supply"] and fake.searched == []
    assert seen[1] == estimate and estimate > cost_millicents(PRICE, M.SEARCH_INPUT_TOKENS, M.SEARCH_OUTPUT_TOKENS)
    assert cache.entries == {}                                         # not cached: a later line asks again


# --- Failures, Gemini, the price --------------------------------------------------------------------------------------

def test_a_failed_search_is_recorded_and_not_cached(priced):
    fake = M.FakeMerchantProvider({}, search={}, search_error=ProviderError("x", status=503))
    cache = M.InMemoryMerchantCache()
    assert look(priced, fake, cache=cache) == B.UNKNOWN and cache.entries == {}
    assert [r.outcome for r in priced[1].usage.rows] == ["read", "failed: provider 503"]


def test_a_search_that_still_does_not_know_is_cached_as_unknown(priced):
    fake, cache = M.FakeMerchantProvider({}, search={"Joes Supply": "no idea"}), M.InMemoryMerchantCache()
    assert look(priced, fake, cache=cache) == B.UNKNOWN and len(cache.entries) == 1
    look(priced, fake, cache=cache)
    assert fake.searched == ["Joes Supply"]


def test_a_provider_that_cannot_search_keeps_unknown_as_not_sure(priced):
    """Gemini: no search call; its unknown is cached as before and the proposal stays Not sure."""
    assert not hasattr(GeminiReader("m-1", FakeKeyStore("k-1")), "search_merchant")
    fake = M.FakeMerchantProvider({})
    assert look(priced, fake) == B.UNKNOWN and [r.form_code for r in priced[1].usage.rows] == ["lookup.merchant"]
    ports = B.BankLinePorts(B.InMemoryMatches(), B.InMemoryRules(), B.InMemoryHistory(), lambda merchant: B.UNKNOWN)
    assert B.propose_coding(B.BankLine("2026-11-10", "SQ *JOES SUPPLY", 100, "out"), ports).basis == B.NOT_SURE


def test_no_search_price_means_no_search(setup):
    """The price table holds the search fee; with none set the cap cannot be checked, so no search is made."""
    fake = M.FakeMerchantProvider({}, search={"Joes Supply": "fuel"})
    assert Price(1, 1).web_search_cents_per_thousand is None
    assert look(setup, fake) == B.UNKNOWN and fake.searched == []
    with pytest.raises(ValueError):
        cost_millicents(Price(1, 1), 1, 1, web_searches=1)


# --- The Claude search request and reply ----------------------------------------------------------------------------------

class Wire:
    def __init__(self, *replies):
        self.replies, self.bodies = list(replies), []

    def __call__(self, method, url, headers, body, timeout):
        self.bodies.append(body)
        return self.replies.pop(0)


def search_reply(*texts, searches=1, stop="end_turn"):
    content = [{"type": "server_tool_use", "id": "s1", "name": "web_search", "input": {"query": "made up"}},
               {"type": "web_search_tool_result", "tool_use_id": "s1", "content": []}]
    content += [{"type": "text", "text": t} for t in texts]
    return 200, json.dumps({"content": content, "stop_reason": stop,
                            "usage": {"input_tokens": 7000, "output_tokens": 12,
                                      "server_tool_use": {"web_search_requests": searches}}}).encode()


def test_the_search_request_is_the_instruction_the_list_and_the_name_and_one_basic_search():
    wire = Wire(search_reply("building_materials"))
    reader = ClaudeReader("m-1", FakeKeyStore("k-1"), transport=wire)
    assert reader.search_merchant("Joes Supply") == ("building_materials", 7000, 12, 1)
    body = json.loads(wire.bodies[0])
    assert set(body) == {"model", "max_tokens", "system", "messages", "tools"}       # no reply schema, no other data
    assert body["tools"] == [{"type": "web_search_20250305", "name": "web_search", "max_uses": 1}] == [WEB_SEARCH_TOOL]
    assert body["system"] == [{"type": "text", "text": LOOKUP_INSTRUCTIONS},
                              {"type": "text", "text": LOOKUP_SEARCH_TEXT.format(categories=", ".join(B.CATEGORIES))}]
    assert body["messages"] == [{"role": "user", "content": [{"type": "text", "text": "Joes Supply"}]}]


@pytest.mark.parametrize("searches", [0, 1])
def test_the_search_count_is_what_the_reply_says(searches):
    """The model may answer without searching: then no search fee is recorded."""
    reader = ClaudeReader("m-1", FakeKeyStore("k-1"), transport=Wire(search_reply("fuel", searches=searches)))
    assert reader.search_merchant("Joes Supply")[3] == searches


def test_only_the_cleaned_name_is_searched():
    wire = Wire(search_reply("fuel"))
    ClaudeReader("m-1", FakeKeyStore("k-1"), transport=wire).search_merchant("Joe's Supply #4455 <script>")
    assert json.loads(wire.bodies[0])["messages"][0]["content"][0]["text"] == B.merchant_name("Joe's Supply #4455 <script>")


@pytest.mark.parametrize("texts, category", [
    (("I searched. ", "fuel"), "fuel"), (("Fuel.",), "fuel"), (("fuel, I think",), "unknown"),
    (("groceries",), "unknown"), ((), "unknown"), (("fuel", "telecom_internet"), "telecom_internet")])
def test_only_the_last_text_as_one_listed_word_counts(texts, category):
    reader = ClaudeReader("m-1", FakeKeyStore("k-1"), transport=Wire(search_reply(*texts)))
    assert reader.search_merchant("Joes Supply")[0] == category


@pytest.mark.parametrize("reply", [search_reply("fuel", stop="pause_turn"), search_reply("fuel", stop="max_tokens"),
                                   (500, b"{}"), (200, b"not json")])
def test_a_reply_that_did_not_finish_is_a_provider_error(reply):
    with pytest.raises(ProviderError):
        ClaudeReader("m-1", FakeKeyStore("k-1"), transport=Wire(reply)).search_merchant("Joes Supply")


def test_the_knowledge_call_still_has_no_tools():
    wire = Wire((200, json.dumps({"content": [{"type": "text", "text": json.dumps({"category": "unknown"})}],
                                  "stop_reason": "end_turn"}).encode()))
    ClaudeReader("m-1", FakeKeyStore("k-1"), transport=wire).categorize_merchant("Joes Supply")
    assert "tools" not in json.loads(wire.bodies[0])


def test_the_claude_reader_searches_through_lookup_merchant(priced):
    context, ports, company = priced
    knows_nothing = (200, json.dumps({"content": [{"type": "text", "text": json.dumps({"category": "unknown"})}],
                                      "stop_reason": "end_turn"}).encode())
    wire = Wire(knows_nothing, search_reply("equipment_rental"))
    reader = ClaudeReader("m-1", FakeKeyStore("k-1"), transport=wire)
    assert M.lookup_merchant(context, ports, reader, "Sunbelt Rentals", cache=M.InMemoryMerchantCache()) == \
        "equipment_rental"
    assert len(wire.bodies) == 2 and [r.web_searches for r in ports.usage.rows] == [0, 1]
