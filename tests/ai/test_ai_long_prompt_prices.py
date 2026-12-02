"""Build prompt 12, Part A: prices by prompt length. A call whose input is over the threshold has EVERY token priced at
the long rates; a threshold with no long rates means no price, so the gate refuses ("price not set") and nothing is
sent. The estimate before the call and the usage row after it follow the same rule."""
from dataclasses import replace

import pytest

from modules.ai import gate
from modules.ai import read_file as RF
from modules.ai import statement_file as SFILE
from modules.ai.ports import (SEED_PRICES, InMemoryPrices, InMemorySettings, Price, UnpricedCall, cost_millicents,
                              estimate_millicents, rates_for, usage_millicents)
from modules.ai.provider import FakeProvider
from tests.ai.test_ai_gate import ON, good_reply, setup  # noqa: F401  (fixture)
from tests.authz_world import world  # noqa: F401  (fixture)

PDF = b"%PDF-1.4 made up"
TIERED = Price(100, 500, long_prompt_over_tokens=1_000, long_input_cents_per_million=300,
               long_output_cents_per_million=1_500)
NO_LONG = Price(100, 500, long_prompt_over_tokens=1_000)


def millicents(input_tokens, output_tokens, rate_in, rate_out):
    return -(-(input_tokens * rate_in + output_tokens * rate_out) * 1000 // 1_000_000)


# --- The rule ----------------------------------------------------------------------------------------------------------

def test_one_rate_is_as_before():
    plain = Price(100, 500)
    assert rates_for(plain, 10**9) == (100, 500)
    assert cost_millicents(plain, 2_000_000, 300_000) == millicents(2_000_000, 300_000, 100, 500)


@pytest.mark.parametrize("tokens_in, rates", [(999, (100, 500)), (1_000, (100, 500)), (1_001, (300, 1_500))])
def test_just_under_at_and_just_over_the_threshold(tokens_in, rates):
    assert rates_for(TIERED, tokens_in) == rates
    assert cost_millicents(TIERED, tokens_in, 777) == millicents(tokens_in, 777, *rates)    # output too, over it


def test_over_the_threshold_with_no_long_rates_there_is_no_price():
    assert rates_for(NO_LONG, 1_000) == (100, 500) and rates_for(NO_LONG, 1_001) is None
    assert estimate_millicents(NO_LONG, 1_001, 10) is None and estimate_millicents(None, 1, 1) is None
    assert estimate_millicents(NO_LONG, 1_000, 10) == cost_millicents(NO_LONG, 1_000, 10)
    with pytest.raises(UnpricedCall):
        cost_millicents(NO_LONG, 1_001, 10)
    assert usage_millicents(NO_LONG, 1_001, 10) == millicents(1_001, 10, 100, 500)      # recorded, never at nothing


@pytest.mark.parametrize("fields", [dict(long_input_cents_per_million=1), dict(long_output_cents_per_million=1),
                                    dict(long_prompt_over_tokens=0), dict(long_prompt_over_tokens=True),
                                    dict(long_prompt_over_tokens=1.5)])
def test_a_price_whose_long_tier_makes_no_sense_is_refused(fields):
    with pytest.raises(ValueError):
        Price(1, 1, **fields)


# --- The seed rows -------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("key, over, short, long", [
    (("claude", "claude-haiku-5-5"), 100_000, (10, 50), (50, 250)),
    (("openai", "gpt-6-luna"), 272_000, (10, 50), (20, 75)),
    (("openai", "gpt-6.1-sol"), 272_000, (200, 1_000), (400, 1_500))])
def test_the_seeded_long_rates(key, over, short, long):
    price = InMemoryPrices.seeded().get(*key)
    assert price.long_prompt_over_tokens == over
    assert rates_for(price, over) == short and rates_for(price, over + 1) == long


def test_sonnet_and_flash_lite_have_one_rate():
    for key in (("claude", "claude-sonnet-5-5"), ("gemini", "gemini-3.1-flash-lite")):
        assert SEED_PRICES[key].long_prompt_over_tokens is None


# --- The gate and the usage rows ------------------------------------------------------------------------------------------

@pytest.fixture
def haiku(setup):
    _, context, ports = setup
    settings = replace(ON, provider="claude", model="claude-haiku-5-5")
    return context, replace(ports, settings=InMemorySettings({context.company_id: settings}))


def with_price(ports, price):
    return replace(ports, prices=InMemoryPrices({("claude", "claude-haiku-5-5"): price}))


def test_a_read_over_the_threshold_with_no_long_rates_is_refused_before_any_call(haiku):
    context, ports = haiku
    ports = with_price(ports, NO_LONG)                       # the file's estimate (6,568 tokens) is over 1,000
    reader = FakeProvider([good_reply()])
    result = RF.read_file(context, ports, reader, ports.key, PDF, "application/pdf", "vendor_bill")
    assert result.refusal == gate.NO_PRICE and reader.calls == [] and ports.usage.rows == []


def test_the_gate_estimate_and_the_usage_row_use_the_long_rates(haiku, monkeypatch):
    context, ports = haiku
    ports = with_price(ports, TIERED)
    seen, real = [], gate.check_before_read
    monkeypatch.setattr(gate, "check_before_read", lambda c, p, e: seen.append(e) or real(c, p, e))
    result = RF.read_file(context, ports, FakeProvider([good_reply(5_000, 400)]), ports.key, PDF, "application/pdf",
                          "vendor_bill")
    tokens = RF.estimate_tokens("claude", PDF, "application/pdf")
    assert result.ok and seen == [millicents(*tokens, 300, 1_500)]
    assert result.rows[0].cost_millicents == millicents(5_000, 400, 300, 1_500)


def test_haikus_seeded_long_rates_price_a_long_reply(haiku):
    context, ports = haiku
    ports = replace(ports, prices=InMemoryPrices.seeded())
    result = RF.read_file(context, ports, FakeProvider([good_reply(100_001, 1_000)]), ports.key, PDF,
                          "application/pdf", "vendor_bill")
    assert result.ok and result.rows[0].cost_millicents == millicents(100_001, 1_000, 50, 250)


def run_statement(context, ports, monkeypatch, pages):
    """read_bank_statement with read_statement replaced: one call of `pages` pages, if the gate lets it."""
    seen = []

    def fake_read_statement(provider, file_bytes, mime_type, *, before_call, after_call, **kwargs):
        refusal = before_call(pages)
        if refusal:
            return refusal
        after_call(SFILE.estimate_tokens("claude", pages)[0], 500, "read")
        return "read"
    monkeypatch.setattr(SFILE, "read_statement", fake_read_statement)
    real = gate.check_before_read
    monkeypatch.setattr(gate, "check_before_read", lambda c, p, e: seen.append(e) or real(c, p, e))
    return SFILE.read_bank_statement(context, ports, None, ports.key, PDF, "application/pdf"), seen


def test_a_statement_whose_estimate_crosses_the_threshold(haiku, monkeypatch):
    context, ports = haiku
    ports = replace(ports, prices=InMemoryPrices.seeded())
    short_in = SFILE.estimate_tokens("claude", 21)                       # 98,928 input tokens: under 100,000
    long_in = SFILE.estimate_tokens("claude", 22)                        # 102,496: over
    assert short_in[0] <= 100_000 < long_in[0]
    outcome, seen = run_statement(context, ports, monkeypatch, 21)
    assert outcome == "read" and seen == [millicents(*short_in, 10, 50)]
    outcome, seen = run_statement(context, ports, monkeypatch, 22)
    assert outcome == "read" and seen == [millicents(*long_in, 50, 250)]
    assert ports.usage.rows[-1].cost_millicents == millicents(long_in[0], 500, 50, 250)


def test_a_statement_over_the_threshold_with_no_long_rates_is_refused(haiku, monkeypatch):
    context, ports = haiku
    ports = with_price(ports, Price(10, 50, long_prompt_over_tokens=100_000))
    outcome, seen = run_statement(context, ports, monkeypatch, 22)
    assert outcome == gate.NO_PRICE and seen == [None] and ports.usage.rows == []
