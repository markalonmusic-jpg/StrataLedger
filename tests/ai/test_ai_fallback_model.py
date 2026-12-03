"""Build prompt 10, Part C: a cheap read model, and one more read on a stronger model of the SAME provider when a read
is refused (owner 12/02 8:10 AM: "Haiku, Sonnet on failure"). A read with "Check this" marks is a normal read and does
not fall back. The cap is checked before the fallback call, it gets its own usage row, and the result names the model."""
from dataclasses import replace

import pytest

from modules.ai import gate
from modules.ai import read_file as RF
from modules.ai.https import BUSY, DECLINED, REFUSED, TOO_LONG
from modules.ai.ports import (MODEL_CHOICES, PROVIDER_CODES, SEED_PRICES, AiSettings, InMemoryPrices, InMemorySettings,
                              Price, UsageRow, api_provider, choose_provider, cost_millicents)
from modules.ai.provider import CutOffError, FakeProvider, ProviderError, ProviderReply
from modules.ai.reader import STOPPED
from tests.ai.test_ai_gate import NOW, ON, good_reply, setup  # noqa: F401  (fixture)
from tests.ai.test_ai_test_set_fixes import bill_fields, reply, v
from tests.authz_world import world  # noqa: F401  (fixture)

PDF = b"%PDF-1.4 made up"
READ, STRONG = "model-under-test", "strong-model"
CHEAP_PRICE, STRONG_PRICE = Price(100, 500), Price(2_000, 10_000)


@pytest.fixture
def two(setup):
    _, context, ports = setup
    settings = replace(ON, provider="gemini", model=READ, fallback_model=STRONG)
    ports = replace(ports, settings=InMemorySettings({context.company_id: settings}),
                    prices=InMemoryPrices({("gemini", READ): CHEAP_PRICE, ("gemini", STRONG): STRONG_PRICE}))
    return context, ports


def run(two, first, second=None):
    context, ports = two
    cheap, strong = FakeProvider(first), FakeProvider(second or [])
    result = RF.read_file(context, ports, cheap, ports.key, PDF, "application/pdf", "vendor_bill",
                          fallback_provider=strong)
    return result, cheap, strong


# --- The planning figures --------------------------------------------------------------------------------------------

def test_a_read_and_a_fallback_model_per_provider():
    assert MODEL_CHOICES == {"claude": ("claude-haiku-5-5", "claude-sonnet-5-5"),
                             "gemini": ("gemini-3.1-flash-lite", "gemini-3.8-flash"),
                             "openai": ("gpt-6-luna", "gpt-6.1-sol"),
                             "claude_code_local": ("claude-haiku-5-5", "claude-sonnet-5-5"),   # prompt 11
                             "codex_local": ("gpt-6-luna", "gpt-6.1-sol")}                       # prompt 13
    assert AiSettings().fallback_model is None


@pytest.mark.parametrize("provider", PROVIDER_CODES)
def test_choosing_a_provider_sets_its_two_models(provider):
    tick = {"accepted_by": 1, "accepted_at": "2026-12-02T21:00:00+00:00",
            "still_on_seen": ("unified_exec",)} if provider == "codex_local" else {}
    chosen = choose_provider(AiSettings(), provider, **tick)            # Codex needs the tick (prompt 13)
    assert (chosen.provider, chosen.model, chosen.fallback_model) == (provider, *MODEL_CHOICES[provider])


def test_choosing_an_unknown_provider_is_refused():
    with pytest.raises(ValueError):
        choose_provider(AiSettings(), "mistral")


def test_the_seeded_prices_cover_every_read_and_fallback_model():
    for provider, (read, fallback) in MODEL_CHOICES.items():      # a local agent uses its API's rows
        assert (api_provider(provider), read) in SEED_PRICES and (api_provider(provider), fallback) in SEED_PRICES


def test_geminis_fallback_is_3_8_flash_at_its_standard_price():
    """Build prompt 14: 3.8 Flash at its standard price from January 1, 2027 ($1.50 / $7.50), not the lower
    introductory one, so the estimate errs high."""
    assert MODEL_CHOICES["gemini"] == ("gemini-3.1-flash-lite", "gemini-3.8-flash")
    assert SEED_PRICES[("gemini", "gemini-3.8-flash")] == Price(150, 750)


def test_geminis_fallback_read_is_priced_and_no_longer_refused(setup):
    _, context, ports = setup
    settings = choose_provider(ON, "gemini")
    ports = replace(ports, settings=InMemorySettings({context.company_id: settings}), prices=InMemoryPrices.seeded())
    result = RF.read_file(context, ports, FakeProvider(["not json", "not json"]), ports.key, PDF, "application/pdf",
                          "vendor_bill", fallback_provider=FakeProvider([good_reply()]))
    assert result.ok and result.refusal == "" and result.fell_back and result.model == "gemini-3.8-flash"
    assert result.rows[-1].cost_millicents == cost_millicents(Price(150, 750), 1000, 200)


# --- When it falls back ---------------------------------------------------------------------------------------------------

def test_a_read_the_validator_refused_twice_tries_the_stronger_model_once(two):
    result, cheap, strong = run(two, ["not json", "not json"], [good_reply()])
    assert result.ok and result.model == STRONG and result.fell_back
    assert len(cheap.calls) == 2 and len(strong.calls) == 1
    assert [(r.model, r.outcome) for r in result.rows] == \
        [(READ, "failed: not_json"), (READ, "failed: not_json"), (STRONG, "read")]
    assert result.rows[-1].cost_millicents == cost_millicents(STRONG_PRICE, 1000, 200)
    assert result.usage == result.rows[-1]


@pytest.mark.parametrize("error", [ProviderError(DECLINED), ProviderError(REFUSED, status=400)])
def test_a_provider_or_model_refusal_tries_the_stronger_model(two, error):
    result, _, strong = run(two, [error], [good_reply()])
    assert result.ok and result.model == STRONG and len(strong.calls) == 1


def test_a_read_with_check_this_marks_is_a_normal_read_and_does_not_fall_back(two):
    marked = reply(fields=bill_fields(bill_date=v("2026-12-11", "11/12/2026")))
    result, _, strong = run(two, [marked])
    assert result.ok and result.summary.count == 1 and result.model == READ and not result.fell_back
    assert strong.calls == []


def test_a_good_read_does_not_fall_back(two):
    result, _, strong = run(two, [good_reply()])
    assert result.ok and result.model == READ and not result.fell_back and strong.calls == []
    assert [r.model for r in result.rows] == [READ]


@pytest.mark.parametrize("error", [ProviderError(BUSY, status=429), ProviderError("offline"),
                                   CutOffError(TOO_LONG, 10, 10), ProviderError("x", status=503)])
def test_busy_offline_server_errors_and_cut_offs_do_not_fall_back(two, error):
    result, _, strong = run(two, [error])
    assert not result.ok and strong.calls == [] and result.model == READ and not result.fell_back


def test_the_fallback_is_one_read_only_and_its_failure_is_the_result(two):
    result, _, strong = run(two, ["not json", "not json"], ["not json", "not json"])
    assert not result.ok and result.model == STRONG and result.fell_back and len(strong.calls) == 2
    assert result.outcome.result.kind == "not_json"


def test_no_fallback_model_or_provider_means_no_fallback(two):
    context, ports = two
    result, _, _ = run(two, ["not json", "not json"])
    assert result.fell_back                                              # the fixture has both
    bare = replace(ports, settings=InMemorySettings({context.company_id: replace(ON, provider="gemini", model=READ)}))
    cheap = FakeProvider(["not json", "not json"])
    result = RF.read_file(context, bare, cheap, ports.key, PDF, "application/pdf", "vendor_bill",
                          fallback_provider=FakeProvider([good_reply()]))
    assert not result.ok and not result.fell_back and result.model == READ and result.refusal == ""
    result = RF.read_file(context, ports, FakeProvider(["not json", "not json"]), ports.key, PDF, "application/pdf",
                          "vendor_bill")
    assert not result.ok and not result.fell_back


# --- The cap before the fallback --------------------------------------------------------------------------------------------

def test_the_cap_is_checked_before_the_fallback_with_the_stronger_models_estimate(two, monkeypatch):
    context, ports = two
    seen, real = [], gate.check_before_read
    monkeypatch.setattr(gate, "check_before_read", lambda c, p, e: seen.append(e) or real(c, p, e))
    run(two, ["not json", "not json"], [good_reply()])
    tokens = RF.estimate_tokens("gemini", PDF, "application/pdf")
    assert seen == [cost_millicents(CHEAP_PRICE, *tokens)] * 2 + [cost_millicents(STRONG_PRICE, *tokens)]


def test_a_fallback_that_would_go_over_the_cap_is_never_sent(two):
    context, ports = two
    tokens = RF.estimate_tokens("gemini", PDF, "application/pdf")
    room = 2 * cost_millicents(CHEAP_PRICE, *tokens) + cost_millicents(CHEAP_PRICE, 1000, 200) * 2
    ports.usage.append(UsageRow(NOW, context.company_id, 999, "gemini", "m", "read.any", 1, 1,
                                2_500_000 - room, "read", "2026-12"))
    result, _, strong = run(two, ["not json", "not json"], [good_reply()])
    assert strong.calls == [] and not result.ok and result.refusal == gate.COMPANY_CAP
    assert result.model == READ and not result.fell_back and [r.model for r in result.rows] == [READ, READ]


def used_up_to(two, room):
    context, ports = two
    ports.usage.append(UsageRow(NOW, context.company_id, 999, "gemini", "m", "read.any", 1, 1,
                                2_500_000 - room, "read", "2026-12"))


def test_a_read_the_cap_stopped_is_not_a_refusal_and_does_not_try_the_fallback(two, monkeypatch):
    tokens = RF.estimate_tokens("gemini", PDF, "application/pdf")
    used_up_to(two, cost_millicents(CHEAP_PRICE, 1000, 200) + cost_millicents(CHEAP_PRICE, *tokens) - 1)
    seen, real = [], gate.check_before_read
    monkeypatch.setattr(gate, "check_before_read", lambda c, p, e: seen.append(e) or real(c, p, e))
    result, cheap, strong = run(two, ["not json", "not json"], [good_reply()])
    assert len(cheap.calls) == 1 and strong.calls == [] and result.refusal == gate.COMPANY_CAP
    assert len(seen) == 2 and not result.fell_back                     # no gate check for a fallback


def test_a_fallback_the_cap_stops_before_its_retry_is_still_the_fallbacks_read(two):
    tokens = RF.estimate_tokens("gemini", PDF, "application/pdf")
    used_up_to(two, 2 * cost_millicents(CHEAP_PRICE, 1000, 200) + cost_millicents(STRONG_PRICE, *tokens)
               + cost_millicents(STRONG_PRICE, 1000, 200) - 1)
    result, cheap, strong = run(two, ["not json", "not json"], ["not json", good_reply()])
    assert len(cheap.calls) == 2 and len(strong.calls) == 1 and result.refusal == gate.COMPANY_CAP
    assert result.fell_back and result.model == STRONG and [r.model for r in result.rows] == [READ, READ, STRONG]


def test_a_fallback_model_with_no_price_is_not_sent(two):
    context, ports = two
    ports = replace(ports, prices=InMemoryPrices({("gemini", READ): CHEAP_PRICE}))
    result = RF.read_file(context, ports, FakeProvider(["not json", "not json"]), ports.key, PDF, "application/pdf",
                          "vendor_bill", fallback_provider=FakeProvider([good_reply()]))
    assert not result.ok and result.refusal == gate.NO_PRICE and not result.fell_back


def test_never_another_provider(two):
    """The fallback model is the chosen provider's own: its price row and usage row carry that provider."""
    result, _, _ = run(two, ["not json", "not json"], [good_reply()])
    assert {r.provider for r in result.rows} == {"gemini"}
    claude = choose_provider(AiSettings(), "claude")
    assert claude.fallback_model.startswith("claude-")
