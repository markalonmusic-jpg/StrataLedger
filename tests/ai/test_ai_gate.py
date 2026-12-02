"""The gate, the usage row and read_file (build prompt 2, B4 to B6). The real authorize runs against a test world."""
import json
import socket
import urllib.request
from dataclasses import replace
from pathlib import Path

import pytest

from modules.ai import gate
from modules.ai import read_file as RF
from modules.ai.ai_key import FakeKeyStore
from modules.ai.providers import reader_for
from modules.ai.ports import AiPorts, AiSettings, InMemoryPrices, InMemorySettings, InMemoryUsage, Price, UsageRow, \
    cost_millicents
from modules.ai.provider import FakeProvider, ProviderError, ProviderReply
from tests.authz_world import world  # noqa: F401  (fixture)

FIXTURES = Path(__file__).resolve().parent / "provider_fixtures"
NOW = "2026-12-01T15:04:05+00:00"
PRICE = Price(input_cents_per_million=30, output_cents_per_million=250)   # made-up test prices
ON = AiSettings(assistant_on=True, paid_plan_confirmed=True, company_cap_cents=2500, model="model-under-test",
                secret_ref="c1")


@pytest.fixture
def setup(world):
    user = world.user("ana")
    world.role("PARENT", "USES_AI", ["ai.use"])
    world.grant(user, "PARENT", "USES_AI")
    context = replace(world.ctx(user, "PARENT", origin="Agent"), now=NOW, today="2026-12-01")
    company = world.company_id("PARENT")
    ports = AiPorts(settings=InMemorySettings({company: ON}), usage=InMemoryUsage(),
                    prices=InMemoryPrices({("Google Gemini", "model-under-test"): PRICE}), key=FakeKeyStore("k-1234"))
    return world, context, ports


def good_reply(tokens_in=1000, tokens_out=200):
    body = json.loads((FIXTURES / "generate_content_reply.json").read_text(encoding="utf-8"))
    inner = json.loads(body["candidates"][0]["content"]["parts"][0]["text"])["document"]
    return ProviderReply(json.dumps(inner), tokens_in, tokens_out)


def settings(ports, context, **changes):
    current = ports.settings.get(context.company_id)
    ports.settings.by_company[context.company_id] = replace(current, **changes)


# --- Refusals --------------------------------------------------------------------------------------------------

def test_everything_in_place_passes(setup):
    _, context, ports = setup
    assert gate.check_before_read(context, ports, 1000) == gate.GateResult(True)


def test_not_allowed_uses_the_real_authorize_with_origin_agent(setup, monkeypatch):
    world, context, ports = setup
    seen = []
    real = gate.authorize

    def spy(ctx, permission, *args, **kw):
        seen.append((ctx.origin, permission))
        return real(ctx, permission, *args, **kw)
    monkeypatch.setattr(gate, "authorize", spy)
    assert gate.check_before_read(context, ports, 1000).ok
    assert seen == [("Agent", "ai.use")]
    outsider = replace(world.ctx(world.user("bob"), "PARENT", origin="Agent"), now=NOW, today="2026-12-01")
    assert gate.check_before_read(outsider, ports, 1000) == gate.GateResult(False, gate.NOT_ALLOWED)


def test_a_role_without_ai_use_is_not_allowed(setup):
    world, _, ports = setup
    viewer = world.user("vera")
    world.role("PARENT", "VIEW", ["ledger.view"])
    world.grant(viewer, "PARENT", "VIEW")
    context = replace(world.ctx(viewer, "PARENT", origin="Agent"), now=NOW, today="2026-12-01")
    assert gate.check_before_read(context, ports, 1000).refusal == gate.NOT_ALLOWED


def test_the_gate_takes_only_the_assistants_agent_context(setup):
    world, context, ports = setup
    human = replace(context, origin="Human")
    with pytest.raises(ValueError):
        gate.check_before_read(human, ports, 1000)
    with pytest.raises(ValueError):
        RF.read_file(human, ports, FakeProvider([]), ports.key, b"%PDF", "application/pdf", None)


def test_an_agent_context_is_refused_a_code_outside_agent_allowed(setup, monkeypatch):
    """The real authorize applies AGENT_ALLOWED to the Agent origin: with ai.use taken off that list, a person who
    holds ai.use is still refused through the assistant."""
    _, context, ports = setup
    from modules.services import permissions
    monkeypatch.setattr(permissions, "AGENT_ALLOWED", permissions.AGENT_ALLOWED - {"ai.use"})
    assert gate.check_before_read(context, ports, 1000).refusal == gate.NOT_ALLOWED


@pytest.mark.parametrize("change, sentence", [
    ({"assistant_on": False}, gate.ASSISTANT_OFF),
    ({"paid_plan_confirmed": False}, gate.NOT_PAID),
    ({"model": None}, gate.NO_MODEL),
])
def test_each_switch_refuses_with_its_sentence(setup, change, sentence):
    _, context, ports = setup
    settings(ports, context, **change)
    assert gate.check_before_read(context, ports, 1000) == gate.GateResult(False, sentence)


def test_no_key_saved(setup):
    _, context, ports = setup
    assert gate.check_before_read(context, replace(ports, key=FakeKeyStore()), 1000).refusal == gate.NO_KEY


def test_no_price_means_the_cap_cannot_be_checked(setup):
    _, context, ports = setup
    assert gate.check_before_read(context, ports, None).refusal == gate.NO_PRICE


def _row(context, cost, user_id=None, used_at=NOW, month="2026-12"):
    return UsageRow(used_at, context.company_id, user_id or context.user_id, "Google Gemini", "m", "read.any", 1, 1,
                    cost, "read", month)


def test_the_company_cap(setup):
    _, context, ports = setup
    ports.usage.append(_row(context, 2_499_000, user_id=999))               # $24.99 used by someone else
    assert gate.check_before_read(context, ports, 1000).ok                  # exactly $25.00 after this call
    assert gate.check_before_read(context, ports, 1001).refusal == gate.COMPANY_CAP
    ports.usage.append(_row(context, 5_000_000, used_at="2026-11-30T23:00:00+00:00", month="2026-11"))   # not counted
    assert gate.check_before_read(context, ports, 1000).ok


def test_the_person_cap_counts_only_that_person(setup):
    _, context, ports = setup
    settings(ports, context, person_cap_cents=100)
    ports.usage.append(_row(context, 900_000, user_id=999))                 # another person's $9.00
    ports.usage.append(_row(context, 99_000))                               # ana's $0.99
    assert gate.check_before_read(context, ports, 1000).ok
    assert gate.check_before_read(context, ports, 1001).refusal == gate.PERSON_CAP


# --- read_file ---------------------------------------------------------------------------------------------------

def test_a_reached_cap_stops_before_any_provider_call(setup):
    _, context, ports = setup
    ports.usage.append(_row(context, 2_500_000))
    fake = FakeProvider([good_reply()])
    result = RF.read_file(context, ports, fake, ports.key, b"%PDF", "application/pdf", "vendor_bill")
    assert result.refusal == gate.COMPANY_CAP and fake.calls == [] and len(ports.usage.rows) == 1


def test_a_refusal_writes_no_usage_row_and_makes_no_call(setup):
    _, context, ports = setup
    settings(ports, context, assistant_on=False)
    fake = FakeProvider([good_reply()])
    result = RF.read_file(context, ports, fake, ports.key, b"%PDF", "application/pdf", None)
    assert result.refusal == gate.ASSISTANT_OFF and fake.calls == [] and ports.usage.rows == []


def test_a_read_writes_exactly_this_usage_row(setup):
    _, context, ports = setup
    fake = FakeProvider([good_reply(1834, 652)])
    result = RF.read_file(context, ports, fake, ports.key, b"%PDF made up", "application/pdf", "vendor_bill")
    assert result.ok and result.refusal == ""
    assert [c.code for c in result.summary.checks] == ["total_unchecked"]     # the recorded bill has no lines
    (row,) = ports.usage.rows
    assert row == UsageRow(used_at=NOW, company_id=context.company_id, user_id=context.user_id,
                           provider="Google Gemini", model="model-under-test", form_code="read.vendor_bill",
                           input_tokens=1834, output_tokens=652,
                           cost_millicents=cost_millicents(PRICE, 1834, 652), outcome="read", month="2026-12")
    assert row.cost_millicents == 219              # (1834*30 + 652*250) / 1e6 cents = 0.21802 cents, rounded up
    assert set(UsageRow.__dataclass_fields__) == {"used_at", "company_id", "user_id", "provider", "model",
                                                  "form_code", "input_tokens", "output_tokens", "cost_millicents",
                                                  "outcome", "month", "web_searches"}


def test_two_attempts_are_two_rows_each_with_what_it_used(setup):
    """Build prompt 8, A2 (prompt 7 item 12): every call records what it really used when it returns."""
    _, context, ports = setup
    fake = FakeProvider([ProviderReply("not json", 100, 10), good_reply(1000, 200)])
    result = RF.read_file(context, ports, fake, ports.key, b"%PDF", "application/pdf", None)
    first, second = ports.usage.rows
    assert result.ok and result.outcome.attempts == 2 and result.rows == (first, second)
    assert (first.input_tokens, first.output_tokens, first.outcome) == (100, 10, "failed: not_json")
    assert (second.input_tokens, second.output_tokens, second.outcome) == (1000, 200, "read")
    assert (result.outcome.input_tokens, result.outcome.output_tokens) == (1100, 210)


@pytest.mark.parametrize("replies, outcome", [(["junk", "junk"], "failed: not_json"),
                                              ([ProviderError("offline")], "failed: provider")])
def test_a_failed_call_still_writes_its_row(setup, replies, outcome):
    _, context, ports = setup
    result = RF.read_file(context, ports, FakeProvider(replies), ports.key, b"%PDF", "application/pdf", None)
    assert not result.ok and result.summary is None and ports.usage.rows[0].outcome == outcome


def test_the_usage_row_never_holds_the_file_the_fields_or_the_key(setup):
    _, context, ports = setup
    RF.read_file(context, ports, FakeProvider([good_reply()]), ports.key, b"%PDF SECRET-FILE", "application/pdf",
                 None)
    text = repr(ports.usage.rows)
    for leak in ("SECRET-FILE", "Sunbelt", "SPS-88231", "4605", "k-1234"):
        assert leak not in text


def test_a_file_over_25_mb_is_refused_before_the_gate(setup):
    _, context, ports = setup
    fake = FakeProvider([good_reply()])
    result = RF.read_file(context, ports, fake, ports.key, b"x" * (25 * 1024 * 1024 + 1), "application/pdf", None)
    assert "over 25 MB" in result.refusal and fake.calls == []


def test_today_comes_from_the_context(setup):
    _, context, ports = setup
    later = replace(context, today="2031-06-01", now="2031-06-01T10:00:00+00:00")
    result = RF.read_file(later, ports, FakeProvider([good_reply()]), ports.key, b"%PDF", "application/pdf", None)
    assert "far_date" in {c.code for c in result.summary.checks}


@pytest.mark.parametrize("provider", ["gemini", "claude"])
def test_with_the_assistant_off_no_network_call_is_attempted(setup, monkeypatch, provider):
    """A real reader for each provider with its real HTTPS transport; every way out to the network is blocked."""
    _, context, ports = setup
    attempts = []

    def blocked(*args, **kwargs):
        attempts.append(args)
        raise AssertionError("a network call was attempted")
    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(urllib.request, "urlopen", blocked)
    settings(ports, context, assistant_on=False)
    adapter = reader_for(provider, "model-under-test", ports.key)
    result = RF.read_file(context, ports, adapter, ports.key, b"%PDF", "application/pdf", "vendor_bill")
    assert result.refusal == gate.ASSISTANT_OFF and attempts == []
