"""Build prompt 11, Part B: detecting Claude Code on this computer, and `claude_code_local` as a provider choice.
No process is started: the detector's runner is a fake. Codex is not offered (Part A: no way to turn every tool off)."""
import json
import subprocess
from dataclasses import replace

import pytest

from modules.ai import gate
from modules.ai import local_agent as L
from modules.ai import local_run
from modules.ai import read_file as RF
from modules.ai import statement_file
from modules.ai.ports import (FOUND_NOT_SIGNED_IN, FOUND_SIGNED_IN, LOCAL_PROVIDERS, MODEL_CHOICES, NOT_FOUND,
                              PROVIDER_CODES, SEED_PRICES, AiSettings, InMemoryLocalAgents, InMemoryPrices,
                              InMemorySettings, api_provider, choose_provider, cost_millicents)
from modules.ai.provider import FakeProvider
from modules.ai.providers import DISPLAY_NAMES, PROVIDERS, key_ref, key_store, reader_for
from tests.ai.test_ai_gate import ON, good_reply, setup  # noqa: F401  (fixture)
from tests.authz_world import world  # noqa: F401  (fixture)

PDF = b"%PDF-1.4 made up"
LOCAL = "claude_code_local"


@pytest.fixture(autouse=True)
def no_process(tmp_path, monkeypatch):
    monkeypatch.setattr(local_run.tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("a process was started"))


class Runner:
    def __init__(self, *answers):
        self.answers, self.runs = list(answers), []

    def __call__(self, argv, cwd, env, stdin, timeout):
        self.runs.append((list(argv), dict(env), timeout))
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer


SIGNED_IN = json.dumps({"loggedIn": True, "authMethod": "claude.ai", "email": "made-up@example.invalid"}).encode()
SIGNED_OUT = json.dumps({"loggedIn": False}).encode()


def detect(*answers, found=r"C:\made-up\claude.exe"):
    runner = Runner(*answers)
    return L.detect(runner=runner, find=lambda name: found), runner


# --- detect() --------------------------------------------------------------------------------------------------------

def test_found_and_signed_in_uses_only_the_version_and_status_commands():
    detection, runner = detect((0, b"2.1.332 (Claude Code)\n"), (0, SIGNED_IN))
    assert (detection.status, detection.version) == (FOUND_SIGNED_IN, "2.1.332")
    assert [argv[1:] for argv, _, _ in runner.runs] == [["--version"], ["auth", "status", "--json"]]
    assert all(t == L.STATUS_TIME_LIMIT_SECONDS for _, _, t in runner.runs)
    assert "made-up@example.invalid" not in repr(detection)                 # nothing else of the status is kept


def test_no_key_variable_reaches_the_status_commands(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-made-up")               # would make any status "signed in"
    _, runner = detect((0, b"2.1.332 (Claude Code)"), (0, SIGNED_IN))
    assert all("ANTHROPIC_API_KEY" not in {k.upper() for k in env} for _, env, _ in runner.runs)


@pytest.mark.parametrize("auth", [(0, SIGNED_OUT), (1, b""), (0, b"not json"), (0, b"[]"),
                                  (0, json.dumps({"loggedIn": "yes"}).encode()), local_run.LocalTimeout(),
                                  OSError("gone")])
def test_found_but_not_signed_in(auth):
    detection, _ = detect((0, b"2.1.332 (Claude Code)"), auth)
    assert (detection.status, detection.version) == (FOUND_NOT_SIGNED_IN, "2.1.332")


@pytest.mark.parametrize("version", [(1, b"2.1.332"), (0, b"no number here"), local_run.LocalTimeout(), OSError()])
def test_a_command_that_does_not_answer_its_version_is_not_found(version):
    detection, runner = detect(version)
    assert detection.status == NOT_FOUND and len(runner.runs) == 1


def test_no_command_is_not_found_and_nothing_runs():
    detection, runner = detect(found=None)
    assert detection == L.Detection(NOT_FOUND) and runner.runs == []


def test_this_computer_keeps_a_signed_in_answer_and_asks_again_otherwise():
    answers = [L.Detection(NOT_FOUND), L.Detection(FOUND_SIGNED_IN, "2.1.332")]
    computer = L.ThisComputer(detector=lambda: answers.pop(0))
    assert computer.status(LOCAL) == NOT_FOUND
    assert computer.status(LOCAL) == FOUND_SIGNED_IN and computer.status(LOCAL) == FOUND_SIGNED_IN
    assert answers == []
    computer.refresh()
    with pytest.raises(IndexError):                                         # refresh asks again
        computer.status(LOCAL)


def test_this_computer_knows_no_other_local_agent():
    computer = L.ThisComputer(detector=lambda: pytest.fail("not asked"))
    assert computer.status("codex_local") == NOT_FOUND and computer.status("claude") == NOT_FOUND


# --- The provider choice ----------------------------------------------------------------------------------------------

def test_claude_code_on_this_computer_is_a_choice_and_codex_is_not():
    assert LOCAL in PROVIDER_CODES and LOCAL_PROVIDERS == (LOCAL,)
    assert "codex_local" not in PROVIDER_CODES and "codex_local" not in PROVIDERS
    assert AiSettings().provider is None                                    # still no default
    assert DISPLAY_NAMES[LOCAL] == "Claude Code on this computer"
    assert isinstance(reader_for(LOCAL, "claude-haiku-5-5", None), L.ClaudeCodeReader)


def test_its_models_are_claudes_read_and_fallback_models_and_its_prices_claudes_api_prices():
    chosen = choose_provider(AiSettings(), LOCAL)
    assert (chosen.model, chosen.fallback_model) == MODEL_CHOICES["claude"] == MODEL_CHOICES[LOCAL]
    prices = InMemoryPrices.seeded()
    assert api_provider(LOCAL) == "claude" and api_provider("gemini") == "gemini"
    assert prices.get(LOCAL, "claude-haiku-5-5") == prices.get("claude", "claude-haiku-5-5")
    assert (LOCAL, "claude-haiku-5-5") not in SEED_PRICES                  # one price row, the API's
    assert RF.estimate_tokens(LOCAL, PDF, "application/pdf") == RF.estimate_tokens("claude", PDF, "application/pdf")
    assert statement_file.estimate_tokens(LOCAL, 3) == statement_file.estimate_tokens("claude", 3) != \
        statement_file.estimate_tokens("gemini", 3)


def test_a_local_provider_has_no_key_entry():
    with pytest.raises(ValueError):
        key_ref(LOCAL, "company-1")
    with pytest.raises(ValueError):
        key_store(object(), replace(AiSettings(), provider=LOCAL, secret_ref="company-1"))


# --- The gate -----------------------------------------------------------------------------------------------------------

@pytest.fixture
def local(setup):
    _, context, ports = setup
    settings = replace(ON, provider=LOCAL, model="claude-haiku-5-5", fallback_model="claude-sonnet-5-5")
    ports = replace(ports, settings=InMemorySettings({context.company_id: settings}), prices=InMemoryPrices.seeded())
    return context, ports


@pytest.mark.parametrize("agents, sentence", [
    (None, L.LOCAL_NOT_FOUND), (InMemoryLocalAgents({}), L.LOCAL_NOT_FOUND),
    (InMemoryLocalAgents({LOCAL: NOT_FOUND}), L.LOCAL_NOT_FOUND),
    (InMemoryLocalAgents({LOCAL: FOUND_NOT_SIGNED_IN}), L.LOCAL_NOT_SIGNED_IN)])
def test_not_found_or_not_signed_in_is_refused_and_no_call_is_made(local, agents, sentence):
    context, ports = local
    ports = replace(ports, local_agents=agents)
    reader = FakeProvider([good_reply()])
    result = RF.read_file(context, ports, reader, ports.key, PDF, "application/pdf", "vendor_bill")
    assert result.refusal == sentence and reader.calls == [] and ports.usage.rows == []


def test_found_and_signed_in_reads_with_no_key_and_records_claudes_api_price(local):
    context, ports = local
    ports = replace(ports, local_agents=InMemoryLocalAgents({LOCAL: FOUND_SIGNED_IN}))

    class NoKey:
        def has_key(self):
            raise AssertionError("a local agent's key is never looked at")
    result = RF.read_file(context, ports, FakeProvider([good_reply()]), NoKey(), PDF, "application/pdf",
                          "vendor_bill")
    row = result.rows[0]
    assert result.ok and (row.provider, row.model) == (LOCAL, "claude-haiku-5-5")
    assert row.cost_millicents == cost_millicents(SEED_PRICES[("claude", "claude-haiku-5-5")], 1000, 200)


def test_the_choice_is_the_companys_but_the_answer_is_this_computers(local):
    """The same company settings on a computer without Claude Code: Not found, and nothing is sent."""
    context, ports = local
    here = replace(ports, local_agents=InMemoryLocalAgents({LOCAL: FOUND_SIGNED_IN}))
    elsewhere = replace(ports, local_agents=InMemoryLocalAgents({}))
    assert gate.check_before_read(context, here, 1).ok
    assert gate.check_before_read(context, elsewhere, 1).refusal == L.LOCAL_NOT_FOUND


def test_a_refused_local_read_falls_back_to_the_stronger_claude_model(local):
    context, ports = local
    ports = replace(ports, local_agents=InMemoryLocalAgents({LOCAL: FOUND_SIGNED_IN}))
    result = RF.read_file(context, ports, FakeProvider(["not json", "not json"]), None, PDF, "application/pdf",
                          "vendor_bill", fallback_provider=FakeProvider([good_reply()]))
    assert result.ok and result.model == "claude-sonnet-5-5" and {r.provider for r in result.rows} == {LOCAL}


def test_an_api_provider_still_needs_its_key(local):
    context, ports = local
    ports = replace(ports, settings=InMemorySettings({context.company_id: replace(ON, provider="claude",
                                                                                   model="claude-haiku-5-5")}),
                    local_agents=InMemoryLocalAgents({LOCAL: FOUND_SIGNED_IN}))

    class Empty:
        def has_key(self):
            return False
    assert gate.check_before_read(context, replace(ports, key=Empty()), 1).refusal == gate.NO_KEY
