"""Build prompt 10, Part B: the provider is the Admin's choice, with no default (owner 12/02: "Admin picks, no
default"). With none chosen every gate check refuses with one fixed sentence and no call is made; each provider has
its own key entry; the usage row and the cap use the chosen provider's prices, and the price table has all three."""
from dataclasses import replace

import pytest

from modules.ai import gate
from modules.ai import read_file as RF
from modules.ai.ai_key import AiKeyStore, TARGET_PREFIX
from modules.ai.ports import (LOCAL_PROVIDERS, PROVIDER_CODES, SEED_PRICES, AiSettings, InMemoryPrices, InMemorySettings, Price,
                              cost_millicents)
from modules.ai.provider import FakeProvider
from modules.ai.providers import DISPLAY_NAMES, PROVIDERS, key_ref, key_store
from tests.ai.test_ai_gate import ON, PRICE, good_reply, setup  # noqa: F401  (fixture)
from tests.authz_world import world  # noqa: F401  (fixture)

PDF = b"%PDF-1.4 made up"
NO_PROVIDER = "Choose an AI provider and enter its key on the AI settings page."
API_CODES = tuple(p for p in PROVIDER_CODES if p not in LOCAL_PROVIDERS)   # the three with a key (prompt 11 adds a local one)


def test_no_provider_by_default():
    assert AiSettings().provider is None
    assert API_CODES == ("claude", "gemini", "openai") and set(PROVIDER_CODES) == set(PROVIDERS)
    assert PROVIDER_CODES == API_CODES + ("claude_code_local", "codex_local")    # build prompts 11 and 13


@pytest.mark.parametrize("provider", [None, "", "Google Gemini", "mistral"])
def test_with_no_provider_chosen_the_gate_refuses_and_no_call_is_made(setup, provider):
    _, context, ports = setup
    ports = replace(ports, settings=InMemorySettings({context.company_id: replace(ON, provider=provider)}))
    assert gate.NO_PROVIDER == NO_PROVIDER
    assert gate.check_before_read(context, ports, 1) == gate.GateResult(False, NO_PROVIDER)
    fake = FakeProvider([good_reply()])
    result = RF.read_file(context, ports, fake, ports.key, PDF, "application/pdf", "vendor_bill")
    assert result.refusal == NO_PROVIDER and fake.calls == [] and ports.usage.rows == []


def test_no_provider_is_refused_before_every_other_setting(setup):
    """Assistant off, no key, no plan, no model: the sentence is still the provider's."""
    _, context, ports = setup
    bare = replace(ports, settings=InMemorySettings({context.company_id: AiSettings()}))
    assert gate.check_before_read(context, bare, None).refusal == NO_PROVIDER


@pytest.mark.parametrize("provider", API_CODES)
def test_any_of_the_three_passes_that_check(setup, provider):
    _, context, ports = setup
    ports = replace(ports, settings=InMemorySettings({context.company_id: replace(ON, provider=provider)}),
                    prices=InMemoryPrices({(provider, ON.model): PRICE}))
    assert gate.check_before_read(context, ports, 1).ok


# --- One key per provider ------------------------------------------------------------------------------------------------

class Credentials:
    """A fake credential store that records every call by target."""

    def __init__(self, entries=None):
        self.entries, self.calls = dict(entries or {}), []

    def read(self, target):
        self.calls.append(("read", target))
        return self.entries.get(target)

    def write(self, target, secret):
        self.calls.append(("write", target))
        self.entries[target] = secret

    def delete(self, target):
        self.calls.append(("delete", target))
        return self.entries.pop(target, None) is not None


def test_each_provider_has_its_own_key_entry():
    assert {key_ref(p, "melara-ai") for p in API_CODES} == \
        {"melara-ai.claude", "melara-ai.gemini", "melara-ai.openai"}


def test_changing_the_provider_never_reads_or_deletes_another_providers_key():
    creds = Credentials({TARGET_PREFIX + "melara-ai.claude": "claude-key-1234",
                         TARGET_PREFIX + "melara-ai.gemini": "gemini-key-5678"})
    store = key_store(creds, replace(ON, provider="openai", secret_ref="melara-ai"))
    assert isinstance(store, AiKeyStore) and not store.has_key()
    store.set("openai-key-9012")
    store.delete()
    touched = {target for _, target in creds.calls}
    assert touched == {TARGET_PREFIX + "melara-ai.openai"}
    assert creds.entries == {TARGET_PREFIX + "melara-ai.claude": "claude-key-1234",
                             TARGET_PREFIX + "melara-ai.gemini": "gemini-key-5678"}
    assert key_store(creds, replace(ON, provider="claude", secret_ref="melara-ai")).get() == "claude-key-1234"


def test_with_no_provider_there_is_no_key_store():
    with pytest.raises(ValueError):
        key_store(Credentials(), replace(ON, provider=None, secret_ref="melara-ai"))


# --- Prices for all three -------------------------------------------------------------------------------------------------

def test_the_seeded_price_table_has_every_provider():
    prices = InMemoryPrices.seeded()
    assert {provider for provider, _ in SEED_PRICES} == set(API_CODES)          # a local agent uses its API's rows
    for (provider, model), price in SEED_PRICES.items():
        assert prices.get(provider, model).input_cents_per_million == price.input_cents_per_million


@pytest.mark.parametrize("provider", API_CODES)
def test_the_usage_row_and_the_cap_use_the_chosen_providers_price(setup, provider):
    _, context, ports = setup
    own = Price(100 * (1 + PROVIDER_CODES.index(provider)), 1_000)
    prices = InMemoryPrices({(p, ON.model): Price(1, 1) for p in PROVIDER_CODES} | {(provider, ON.model): own})
    ports = replace(ports, settings=InMemorySettings({context.company_id: replace(ON, provider=provider)}),
                    prices=prices)
    result = RF.read_file(context, ports, FakeProvider([good_reply()]), ports.key, PDF, "application/pdf",
                          "vendor_bill")
    (row,) = result.rows
    assert row.provider == provider and row.cost_millicents == cost_millicents(own, 1000, 200)


def test_display_names_for_all_three():
    assert DISPLAY_NAMES == {"claude": "Anthropic Claude", "gemini": "Google Gemini", "openai": "OpenAI",
                             "claude_code_local": "Claude Code on this computer",
                             "codex_local": "Codex on this computer"}
