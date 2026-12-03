"""Build prompt 18: Codex's version and install path are checked before every read (owner via planning, 12/02 20:50).
No process is started: every runner here is a fake."""
import subprocess
from dataclasses import replace

import pytest

from modules.ai import codex_agent as X
from modules.ai import gate
from modules.ai import local_agent as L
from modules.ai import local_run
from modules.ai import merchant as M
from modules.ai import read_file as RF
from modules.ai import statement_file as SFILE
from modules.ai.ports import FOUND_SIGNED_IN, AiSettings, CodexInstall, choose_provider
from modules.ai.provider import FakeProvider, ProviderError
from tests.ai.test_ai_codex_agent import GOOD, PAGE_TEXT, events
from tests.ai.test_ai_codex_choice import CODEX, PATH, PDF, SEEN, VERSION, codex  # noqa: F401  (fixture)
from tests.ai.test_ai_gate import good_reply, setup  # noqa: F401  (fixture)
from tests.authz_world import world  # noqa: F401  (fixture)

NEW_VERSION = "0.174.0"
NEW_PATH = r"D:\made-up\newer\codex.exe"


@pytest.fixture(autouse=True)
def no_process(tmp_path, monkeypatch):
    monkeypatch.setattr(local_run.tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("a process was started"))


class Machine:
    """This computer's Codex as the checks see it: what `--version` answers now and the tool list for a path. Counts
    every version check and list read, in order, with the read processes, in `log`."""

    def __init__(self, install=CodexInstall(PATH, VERSION), tools=SEEN):
        self.install, self.tools, self.log = install, tools, []

    def computer(self):
        return L.ThisComputer(detectors={CODEX: lambda: L.Detection(FOUND_SIGNED_IN, VERSION, SEEN, PATH)},
                              installs={CODEX: self.check}, lists={CODEX: self.read_list})

    def check(self):
        self.log.append("version")
        return self.install

    def read_list(self, path):
        self.log.append(("list", path))
        return self.tools

    def list_reads(self):
        return [entry for entry in self.log if isinstance(entry, tuple)]


@pytest.fixture
def machine(codex):
    context, ports = codex
    here = Machine()
    return context, replace(ports, local_agents=here.computer()), here


def read(context, ports, reader=None):
    reader = reader or FakeProvider([good_reply()])
    return RF.read_file(context, ports, reader, None, PDF, "application/pdf", "vendor_bill"), reader


def stored(context, ports):
    s = ports.settings.get(context.company_id)
    return s.codex_risk_version, s.codex_risk_path


# --- The tick stores the version and path -----------------------------------------------------------------------------

def test_the_tick_stores_the_version_and_path_the_admin_approved():
    chosen = choose_provider(AiSettings(), CODEX, accepted_by=7, accepted_at="2026-12-02T21:00:00+00:00", still_on_seen=SEEN,
                             version_seen=VERSION, path_seen=PATH)
    assert (chosen.codex_risk_version, chosen.codex_risk_path) == (VERSION, PATH)
    away = choose_provider(chosen, "claude")
    assert (away.codex_risk_version, away.codex_risk_path) == (None, None)


def test_detection_gives_the_path_it_ran():
    answers = [(0, b"codex-cli 0.173.0\n"), (0, b"Logged in using ChatGPT\n"), (0, b"unified_exec stable true\n")]
    detection = X.detect(runner=lambda *a: answers.pop(0), find=lambda: PATH)
    assert (detection.version, detection.path) == ("0.173.0", PATH)


# --- Before every read ------------------------------------------------------------------------------------------------

def test_same_version_and_path_reads_and_does_not_re_read_the_list(machine):
    context, ports, here = machine
    result, reader = read(context, ports)
    assert result.ok and len(reader.calls) == 1 and len(result.rows) == 1
    assert here.log == ["version"] and stored(context, ports) == (VERSION, PATH)


def test_a_new_version_with_the_same_list_reads_and_stores_the_new_version(machine):
    context, ports, here = machine
    here.install = CodexInstall(PATH, NEW_VERSION)
    first, _ = read(context, ports)
    assert first.ok and here.list_reads() == [("list", PATH)]
    assert stored(context, ports) == (NEW_VERSION, PATH)
    assert ports.settings.get(context.company_id).codex_risk_accepted_by == context.user_id    # the tick is kept
    second, _ = read(context, ports)
    assert second.ok and here.list_reads() == [("list", PATH)]                # not read again
    assert here.log.count("version") == 2                                     # but the version is, every read
    assert len(ports.usage.rows) == 2                                         # one row per read; checks write none


def test_a_new_path_with_the_same_version_re_reads_the_list_at_the_new_path(machine):
    context, ports, here = machine
    here.install = CodexInstall(NEW_PATH, VERSION)
    result, _ = read(context, ports)
    assert result.ok and here.list_reads() == [("list", NEW_PATH)]
    assert stored(context, ports) == (VERSION, NEW_PATH)


@pytest.mark.parametrize("tools", [SEEN + ("apps",), ("unified_exec",), (), ("unknown",)])
def test_a_new_version_with_a_changed_empty_or_unknown_list_clears_the_tick_and_refuses(machine, tools):
    context, ports, here = machine
    here.install, here.tools = CodexInstall(PATH, NEW_VERSION), tools
    result, reader = read(context, ports)
    assert result.refusal == gate.CODEX_CHANGED and reader.calls == [] and ports.usage.rows == []
    cleared = ports.settings.get(context.company_id)
    assert (cleared.codex_risk_accepted_by, cleared.codex_risk_version, cleared.codex_risk_path) == (None, None, None)
    assert read(context, ports)[0].refusal == gate.CODEX_NOT_ACCEPTED       # stays refused until an Admin ticks


def test_a_tick_without_a_stored_version_re_reads_the_list_once(machine):
    context, ports, here = machine
    ports.settings.by_company[context.company_id] = replace(ports.settings.get(context.company_id),
                                                            codex_risk_version=None, codex_risk_path=None)
    assert read(context, ports)[0].ok and read(context, ports)[0].ok
    assert here.list_reads() == [("list", PATH)] and stored(context, ports) == (VERSION, PATH)


class Runner:
    def __init__(self, *answers):
        self.answers, self.runs = list(answers), []

    def __call__(self, argv, cwd, env, stdin, timeout):
        self.runs.append((list(argv), {k.upper() for k in env}, timeout))
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer


@pytest.mark.parametrize("answer", [(1, b""), (0, b"codex"), (0, b""), local_run.LocalTimeout(), OSError("gone")])
def test_a_version_command_that_fails_or_times_out_is_refused_as_not_found(machine, answer):
    context, ports, here = machine
    runner = Runner(answer)
    ports = replace(ports, local_agents=L.ThisComputer(
        detectors={CODEX: lambda: L.Detection(FOUND_SIGNED_IN, VERSION, SEEN, PATH)},
        installs={CODEX: lambda: X.check_install(runner=runner, find=lambda: PATH)}, lists={CODEX: here.read_list}))
    result, reader = read(context, ports)
    assert result.refusal == X.CODEX_NOT_FOUND and reader.calls == [] and ports.usage.rows == []
    assert [argv for argv, _, _ in runner.runs] == [[PATH, "--version"]] and here.list_reads() == []
    assert ports.local_agents.checked_path(CODEX) is None


def test_no_codex_at_read_time_is_refused_as_not_found_and_nothing_runs(machine):
    context, ports, here = machine
    runner = Runner()
    assert X.check_install(runner=runner, find=lambda: None) is None and runner.runs == []
    here.install = None
    assert read(context, ports)[0].refusal == X.CODEX_NOT_FOUND


def test_the_version_check_is_a_status_command():
    runner = Runner((0, b"codex-cli 0.174.0\n"))
    assert X.check_install(runner=runner, find=lambda: NEW_PATH) == CodexInstall(NEW_PATH, NEW_VERSION)
    ((argv, env, timeout),) = runner.runs
    assert argv == [NEW_PATH, "--version"] and timeout == X.STATUS_TIME_LIMIT_SECONDS == 20
    assert "CODEX_API_KEY" not in env and "OPENAI_API_KEY" not in env


def test_the_list_re_read_has_every_lock_on_and_runs_the_given_path():
    runner = Runner((0, b"unified_exec stable true\ndaemon_updates stable true\n"))
    assert X.read_still_on(NEW_PATH, runner=runner) == SEEN
    ((argv, _, timeout),) = runner.runs
    assert argv[:3] == [NEW_PATH, "features", "list"] and "shell_tool" in argv and 'approval_policy="never"' in argv
    assert "exec" not in argv and timeout == 20


# --- The read runs the path just checked ------------------------------------------------------------------------------

class ReadRunner:
    """The exec process: records its argv, answers with a good reply."""

    def __init__(self):
        self.runs = []

    def __call__(self, argv, cwd, env, stdin, timeout):
        self.runs.append(list(argv))
        return 0, events(GOOD)


def test_the_read_runs_the_path_that_was_just_checked(machine):
    context, ports, here = machine
    here.install = CodexInstall(NEW_PATH, VERSION)            # moved since approval; same list
    runner = ReadRunner()
    reader = X.CodexReader("gpt-6-luna", None, runner=runner, texts=lambda data: PAGE_TEXT,
                           local_agents=ports.local_agents, find=lambda: pytest.fail("a path found again"))
    result, _ = read(context, ports, reader)
    assert result.ok and [argv[0] for argv in runner.runs] == [NEW_PATH]
    assert here.log == ["version", ("list", NEW_PATH)]


def test_without_a_checked_path_the_reader_runs_nothing():
    agents = L.ThisComputer(detectors={}, installs={CODEX: lambda: None})
    agents.check_install(CODEX)
    runner = ReadRunner()
    reader = X.CodexReader("gpt-6-luna", None, runner=runner, texts=lambda data: PAGE_TEXT, local_agents=agents,
                           command=r"D:\an\older\codex.exe")
    with pytest.raises(ProviderError) as caught:
        reader.categorize_merchant("SHELL OIL")
    assert str(caught.value) == X.CODEX_NOT_FOUND and runner.runs == []


def test_a_failed_check_forgets_the_path_checked_before():
    answers = [CodexInstall(PATH, VERSION), None]
    agents = L.ThisComputer(detectors={}, installs={CODEX: lambda: answers.pop(0)})
    agents.check_install(CODEX)
    assert agents.checked_path(CODEX) == PATH
    agents.check_install(CODEX)
    assert agents.checked_path(CODEX) is None


# --- Statement parts and merchant look-ups ----------------------------------------------------------------------------

def test_the_check_runs_before_each_statement_part(machine, monkeypatch):
    context, ports, here = machine
    parts = []

    def fake_read_statement(provider, file_bytes, mime_type, *, before_call, after_call, **kwargs):
        for _ in range(2):
            refusal = before_call(1)
            if refusal:
                return refusal
            parts.append(len(here.log))
            after_call(1000, 200, "read")
        return "read"
    monkeypatch.setattr(SFILE, "read_statement", fake_read_statement)
    assert SFILE.read_bank_statement(context, ports, None, ports.key, PDF, "application/pdf") == "read"
    assert here.log == ["version", "version"] and parts == [1, 2] and len(ports.usage.rows) == 2
    here.install = None
    assert SFILE.read_bank_statement(context, ports, None, ports.key, PDF, "application/pdf") == X.CODEX_NOT_FOUND
    assert len(parts) == 2 and len(ports.usage.rows) == 2


def test_the_check_runs_before_a_merchant_look_up(machine):
    context, ports, here = machine
    ports.settings.by_company[context.company_id] = replace(ports.settings.get(context.company_id),
                                                            lookup_merchants=True)
    fake = M.FakeMerchantProvider({"Shell Oil": "fuel"})
    assert M.lookup_merchant(context, ports, fake, "Shell Oil", cache=M.InMemoryMerchantCache()) == "fuel"
    assert here.log == ["version"] and len(ports.usage.rows) == 1
    here.install = CodexInstall(PATH, NEW_VERSION)
    here.tools = SEEN + ("apps",)
    assert M.lookup_merchant(context, ports, fake, "Sunoco", cache=M.InMemoryMerchantCache()) is None
    assert fake.asked == ["Shell Oil"] and len(ports.usage.rows) == 1
    assert ports.settings.get(context.company_id).codex_risk_accepted_by is None
