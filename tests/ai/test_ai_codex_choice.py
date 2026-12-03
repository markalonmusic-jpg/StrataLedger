"""Build prompt 13, Part B: Codex on this computer as a provider choice, its detection, and the warning the Admin must
tick before the choice is saved. No process is started: every runner here is a fake."""
import subprocess
from dataclasses import replace

import pytest

from modules.ai import codex_agent as X
from modules.ai import gate
from modules.ai import local_agent as L
from modules.ai import local_run
from modules.ai import read_file as RF
from modules.ai.ports import (FOUND_NOT_SIGNED_IN, FOUND_SIGNED_IN, LOCAL_PROVIDERS, MODEL_CHOICES, NOT_FOUND,
                              PROVIDER_CODES, SEED_PRICES, AiSettings, CodexRiskNotAccepted, InMemoryLocalAgents,
                              InMemoryPrices, InMemorySettings, api_provider, choose_provider, cost_millicents)
from modules.ai.provider import FakeProvider
from modules.ai.providers import (CODEX_WARNING, DISPLAY_NAMES, PLAN_BILLING_NOTE, PROVIDERS, choice_warnings,
                                  key_ref, reader_for)
from tests.ai.test_ai_gate import ON, good_reply, setup  # noqa: F401  (fixture)
from tests.authz_world import world  # noqa: F401  (fixture)

PDF = b"%PDF-1.4 made up"
CODEX = "codex_local"
NOW = "2026-12-02T21:00:00+00:00"
FEATURES = """apps                                     stable             false
shell_tool                               stable             false
unified_exec                             stable             true
daemon_updates                           stable             true
secret_auth_storage                      stable             true
untrusted_as_tool_output                 stable             true
item_ids                                 removed            true
view_image                               stable             false
"""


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


def detect(*answers, found=r"D:\made-up\codex.exe"):
    runner = Runner(*answers)
    return X.detect(runner=runner, find=lambda: found), runner


SIGNED_IN = (0, b"Logged in using ChatGPT\n")


# --- The choice ---------------------------------------------------------------------------------------------------------

def test_codex_is_a_choice_again_with_no_default_and_no_key():
    assert CODEX in PROVIDER_CODES and set(LOCAL_PROVIDERS) == {"claude_code_local", CODEX}
    assert AiSettings().provider is None and DISPLAY_NAMES[CODEX] == "Codex on this computer"
    assert isinstance(reader_for(CODEX, "gpt-6-luna", None), X.CodexReader) and set(PROVIDERS) == set(PROVIDER_CODES)
    with pytest.raises(ValueError):
        key_ref(CODEX, "company-1")


def test_its_models_and_prices_are_openais():
    assert MODEL_CHOICES[CODEX] == MODEL_CHOICES["openai"] and api_provider(CODEX) == "openai"
    prices = InMemoryPrices.seeded()
    assert prices.get(CODEX, "gpt-6-luna") == prices.get("openai", "gpt-6-luna")
    assert RF.estimate_tokens(CODEX, PDF, "application/pdf") == RF.estimate_tokens("openai", PDF, "application/pdf")


# --- The tick ----------------------------------------------------------------------------------------------------------

def test_no_save_without_the_tick():
    with pytest.raises(CodexRiskNotAccepted):
        choose_provider(AiSettings(), CODEX)
    with pytest.raises(CodexRiskNotAccepted):
        choose_provider(AiSettings(), CODEX, accepted_by=7)                 # who, but not when
    with pytest.raises(CodexRiskNotAccepted):
        choose_provider(AiSettings(), CODEX, accepted_at=NOW)               # when, but not who


def test_the_tick_is_recorded_with_who_and_when():
    chosen = choose_provider(AiSettings(), CODEX, accepted_by=7, accepted_at=NOW)
    assert (chosen.provider, chosen.model, chosen.fallback_model) == (CODEX, "gpt-6-luna", "gpt-6.1-sol")
    assert (chosen.codex_risk_accepted_by, chosen.codex_risk_accepted_at) == (7, NOW)


def test_changing_away_from_codex_and_back_asks_again():
    chosen = choose_provider(AiSettings(), CODEX, accepted_by=7, accepted_at=NOW)
    away = choose_provider(chosen, "claude")
    assert (away.codex_risk_accepted_by, away.codex_risk_accepted_at) == (None, None)
    with pytest.raises(CodexRiskNotAccepted):
        choose_provider(away, CODEX)
    again = choose_provider(away, CODEX, accepted_by=8, accepted_at="2026-12-03T09:00:00+00:00")
    assert again.codex_risk_accepted_by == 8


def test_another_provider_needs_no_tick_and_ignores_one():
    chosen = choose_provider(AiSettings(), "claude_code_local", accepted_by=7, accepted_at=NOW)
    assert chosen.codex_risk_accepted_by is None


# --- The warnings ----------------------------------------------------------------------------------------------------

def test_the_codex_warning_needs_the_tick_and_lists_the_tools_still_on():
    detection = L.Detection(FOUND_SIGNED_IN, "0.173.0-alpha.4.1", ("unified_exec", "daemon_updates"))
    warning, plan = choice_warnings(CODEX, detection)
    assert warning.text == CODEX_WARNING == (
        "Codex can read files on this computer while it reads a document. A document with hidden instructions could "
        "make it copy text from another file into what it reads back. Claude Code and the API key options can't do "
        "this.")
    assert warning.needs_tick and "unified_exec" in warning.details and "daemon_updates" in warning.details
    assert "apply_patch" in warning.details
    assert plan.text == PLAN_BILLING_NOTE and not plan.needs_tick


def test_claude_code_gets_only_the_plan_note_and_an_api_provider_none():
    (plan,) = choice_warnings("claude_code_local", L.Detection(FOUND_SIGNED_IN, "2.1.332"))
    assert plan.text == PLAN_BILLING_NOTE and not plan.needs_tick
    assert choice_warnings("openai", None) == ()


def test_the_plan_billing_note_is_the_owners_exact_wording_for_both_agents():
    # Build prompt 15, Part A: the owner kept the warning that reads MAY be billed as extra usage (plan 19.3).
    assert PLAN_BILLING_NOTE == (
        "Reads use your own Claude or ChatGPT plan. Depending on the provider's rules, they may count against your "
        "plan's limits or be billed as extra usage. The spending caps here are estimates at the API price.")
    codex_plan = choice_warnings(CODEX, L.Detection(FOUND_SIGNED_IN, "0.173.0", ("unified_exec",)))[1]
    (claude_plan,) = choice_warnings("claude_code_local", L.Detection(FOUND_SIGNED_IN, "2.1.332"))
    assert codex_plan.text == claude_plan.text == PLAN_BILLING_NOTE


# --- The gate ----------------------------------------------------------------------------------------------------------

@pytest.fixture
def codex(setup):
    _, context, ports = setup
    settings = choose_provider(ON, CODEX, accepted_by=context.user_id, accepted_at=NOW)
    ports = replace(ports, settings=InMemorySettings({context.company_id: settings}), prices=InMemoryPrices.seeded(),
                    local_agents=InMemoryLocalAgents({CODEX: FOUND_SIGNED_IN}))
    return context, ports


def test_found_signed_in_and_ticked_reads_at_openais_price(codex):
    context, ports = codex
    result = RF.read_file(context, ports, FakeProvider([good_reply()]), None, PDF, "application/pdf", "vendor_bill")
    assert result.ok and result.rows[0].provider == CODEX
    assert result.rows[0].cost_millicents == cost_millicents(SEED_PRICES[("openai", "gpt-6-luna")], 1000, 200)


def test_without_the_tick_the_gate_refuses_and_nothing_is_sent(codex):
    context, ports = codex
    unticked = replace(ports.settings.get(context.company_id), codex_risk_accepted_by=None)
    ports = replace(ports, settings=InMemorySettings({context.company_id: unticked}))
    reader = FakeProvider([good_reply()])
    result = RF.read_file(context, ports, reader, None, PDF, "application/pdf", "vendor_bill")
    assert result.refusal == gate.CODEX_NOT_ACCEPTED and reader.calls == [] and ports.usage.rows == []


@pytest.mark.parametrize("status, sentence", [(NOT_FOUND, X.CODEX_NOT_FOUND),
                                              (FOUND_NOT_SIGNED_IN, X.CODEX_NOT_SIGNED_IN)])
def test_not_found_or_not_signed_in_is_refused(codex, status, sentence):
    context, ports = codex
    ports = replace(ports, local_agents=InMemoryLocalAgents({CODEX: status}))
    assert gate.check_before_read(context, ports, 1).refusal == sentence


# --- detect() ---------------------------------------------------------------------------------------------------------

def test_found_signed_in_with_the_tools_still_on():
    detection, runner = detect((0, b"codex-cli 0.173.0-alpha.4.1\n"), SIGNED_IN, (0, FEATURES.encode()))
    assert (detection.status, detection.version) == (FOUND_SIGNED_IN, "0.173.0-alpha.4.1")
    assert detection.still_on == ("unified_exec", "daemon_updates")      # not removed flags, not the kept safeguards
    commands = [argv[1:3] for argv, _, _ in runner.runs]
    assert commands == [["--version"], ["login", "status"], ["features", "list"]]
    for argv, env, _ in runner.runs[1:]:
        assert "shell_tool" in argv and 'approval_policy="never"' in argv  # the status is read with the locks on
    assert all("exec" not in argv for argv, _, _ in runner.runs)          # never a model call


def test_no_key_variable_reaches_the_status_commands(monkeypatch):
    monkeypatch.setenv("CODEX_API_KEY", "made-up")                       # would make the status look signed in
    _, runner = detect((0, b"codex-cli 0.173.0"), SIGNED_IN, (0, FEATURES.encode()))
    assert all("CODEX_API_KEY" not in {k.upper() for k in env} for _, env, _ in runner.runs)


@pytest.mark.parametrize("login", [(1, b"Not logged in\n"), (0, b"Not logged in\n"), (0, b""),
                                   local_run.LocalTimeout(), OSError()])
def test_found_but_not_signed_in(login):
    detection, _ = detect((0, b"codex-cli 0.173.0"), login, (0, FEATURES.encode()))
    assert detection.status == FOUND_NOT_SIGNED_IN and detection.version == "0.173.0"


@pytest.mark.parametrize("version", [(1, b""), (0, b"codex"), local_run.LocalTimeout()])
def test_no_version_is_not_found(version):
    detection, runner = detect(version)
    assert detection.status == NOT_FOUND and len(runner.runs) == 1


def test_no_command_is_not_found():
    detection, runner = detect(found=None)
    assert detection.status == NOT_FOUND and runner.runs == []


def test_a_features_list_that_fails_lists_unknown_rather_than_nothing():
    detection, _ = detect((0, b"codex-cli 0.173.0"), SIGNED_IN, (1, b""))
    assert detection.status == FOUND_SIGNED_IN and detection.still_on == ("unknown",)


def test_this_computer_asks_each_agent_separately():
    asked = []
    computer = L.ThisComputer(detectors={
        "claude_code_local": lambda: asked.append("claude") or L.Detection(FOUND_SIGNED_IN, "2.1.332"),
        CODEX: lambda: asked.append("codex") or L.Detection(FOUND_NOT_SIGNED_IN, "0.173.0")})
    assert computer.status(CODEX) == FOUND_NOT_SIGNED_IN and computer.status("claude_code_local") == FOUND_SIGNED_IN
    assert computer.status("claude_code_local") == FOUND_SIGNED_IN and computer.status(CODEX) == FOUND_NOT_SIGNED_IN
    assert asked == ["codex", "claude", "codex"]                           # only a signed-in answer is kept
