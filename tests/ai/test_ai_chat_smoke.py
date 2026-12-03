"""Build prompt 19, Part D: the chat smoke tool, run offline. Every provider here is a fake: no network, no process, no
database; the owner runs the real thing by hand."""
import json
import subprocess

import pytest

from modules.ai import gate
from modules.ai import local_agent as L
from modules.ai import local_run
from modules.ai import menu as MENU
from modules.ai.ports import FOUND_NOT_SIGNED_IN, FOUND_SIGNED_IN, CodexInstall
from modules.ai.provider import FakeProvider
from tests.ai.test_ai_key import FakeKeyStore
from tools import ai_chat_smoke as T

KEY = "sk-made-up-key-0001"
CODEX_PATH = r"D:\made-up\codex.exe"


@pytest.fixture(autouse=True)
def offline(monkeypatch, tmp_path):
    monkeypatch.setattr(local_run.tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("a process was started"))
    monkeypatch.setattr(T, "_key_store", lambda args: FakeKeyStore(KEY))


def with_replies(monkeypatch, *replies):
    provider = FakeProvider([json.dumps(r) for r in replies])
    built = []
    monkeypatch.setattr(T, "reader_for", lambda *a, **k: built.append((a, k)) or provider)
    return provider, built


def run(capsys, *extra):
    code = T.main(["--test-data-only", "--fake-company", *extra])
    return code, capsys.readouterr().out


@pytest.mark.parametrize("flags", [[], ["--test-data-only"], ["--fake-company"]])
def test_it_refuses_without_both_flags(capsys, monkeypatch, flags):
    _, built = with_replies(monkeypatch)
    assert T.main(flags) == 2 and "Nothing was sent" in capsys.readouterr().out and built == []


def test_a_question_with_a_look_up_and_an_answer(capsys, monkeypatch):
    with_replies(monkeypatch, {"call": "find_vendor", "args": {"text": "Acme"}},
                 {"answer": "You owe Acme Lumber 12,345.67."})
    code, out = run(capsys, "--question", "What do we owe Acme?")
    assert code == 0
    assert "Look-up find_vendor: 1 row(s)." in out and "Answer: You owe Acme Lumber 12,345.67." in out
    assert "Rounds: 2." in out and KEY not in out and "12-3456789" not in out and "000123456789" not in out
    assert (gate.authorize, gate.is_allowed, gate.granting_roles) == REAL_AUTHZ            # put back


REAL_AUTHZ = (gate.authorize, gate.is_allowed, gate.granting_roles)


# --- Build prompt 21: every menu item end to end, no database -----------------------------------------------------------

@pytest.fixture
def no_database(monkeypatch):
    import sqlite3
    monkeypatch.setattr(sqlite3, "connect", lambda *a, **k: pytest.fail("a database file was opened"))


@pytest.mark.parametrize("item", sorted(MENU.MENU))
def test_every_menu_item_runs_end_to_end_with_no_database(capsys, monkeypatch, no_database, item):
    from tests.ai.test_ai_menu import ARGS
    with_replies(monkeypatch, {"call": item, "args": ARGS[item]}, {"answer": "Done."})
    code, out = run(capsys, "--provider", "gemini", f"Please run {item}")
    assert code == 0 and f"Look-up {item}: " in out and "refused" not in out and "Answer: Done." in out
    assert (gate.authorize, gate.is_allowed, gate.granting_roles) == REAL_AUTHZ


def test_the_job_scope_of_the_made_up_person(capsys, monkeypatch, no_database):
    with_replies(monkeypatch, {"calls": [{"call": "list_open_bills", "args": {}},
                                         {"call": "get_document", "args": {"number": "VCH-1049"}},
                                         {"call": "job_cost_summary", "args": {"job": "J-1002"}}]},
                 {"answer": "Done."})
    _, out = run(capsys, "--jobs", "J-1001", "What is open on my jobs?")
    assert "Look-up list_open_bills: 2 row(s)." in out
    assert "Look-up get_document: refused: You can view projects only for projects assigned to you" in out
    assert "Look-up job_cost_summary: refused: You can run job cost reports only for projects assigned" in out


def test_an_unknown_job_for_the_made_up_person_is_refused(capsys, monkeypatch):
    _, built = with_replies(monkeypatch)
    code, out = run(capsys, "--jobs", "J-9999", "Hi")
    assert code == 2 and "--jobs takes job numbers" in out and built == []


def test_the_question_as_the_last_argument_after_any_question_flags(capsys, monkeypatch):
    provider, _ = with_replies(monkeypatch, {"answer": "a"}, {"answer": "b"})
    _, out = run(capsys, "--question", "First?", "Second?")
    assert [chat[-1][1] for chat in provider.chats] == ["First?", "Second?"]


@pytest.mark.parametrize("spelling, code", [("claude-code-local", "claude_code_local"),
                                            ("claude_code_local", "claude_code_local"),
                                            ("codex-local", "codex_local"), ("codex_local", "codex_local"),
                                            ("gemini", "gemini")])
def test_both_smoke_tools_take_either_spelling_of_a_provider(spelling, code):
    from tools import ai_smoke_read
    assert T._arguments(["--provider", spelling]).provider == code
    assert ai_smoke_read._arguments(["--provider", spelling]).provider == code


def test_the_records_switch_off_shows_the_refusal(capsys, monkeypatch):
    with_replies(monkeypatch, {"call": "list_open_bills", "args": {}}, {"answer": "I can't see bills."})
    _, out = run(capsys, "--records-off", "--question", "Which bills are due?")
    assert f"Look-up list_open_bills: refused: {MENU.RECORDS_OFF}" in out


def test_a_card_is_shown_and_never_clicked(capsys, monkeypatch):
    with_replies(monkeypatch, {"propose": "propose_rule", "values": {"match_text": "SHELL OIL",
                                                                      "account": "Vehicle fuel"}})
    _, out = run(capsys, "--question", "Make a rule: SHELL OIL goes to Vehicle fuel")
    assert "Card: New rule (nothing is clicked here)." in out and "Buttons: Save rule, Edit, Discard" in out


def test_the_made_up_person_still_meets_the_assistants_list(capsys, monkeypatch):
    with_replies(monkeypatch)
    context = T.ServiceContext(user_id=1, company_id=1, origin="Agent", company_db_path="x", master_db_path="y",
                               now=T.NOW, today=T.TODAY)
    assert T.made_up_is_allowed(context, "ap.view") and not T.made_up_is_allowed(context, "vendor.manage")
    assert not T.made_up_is_allowed(context, "payroll.view")
    person = T.MadeUpPerson(held=T.HELD | {"vendor.manage"})        # held by the person, not on the assistant's list
    assert not person.is_allowed(context, "vendor.manage")
    assert person.is_allowed(T.replace(context, origin="Human"), "vendor.manage")
    with pytest.raises(T.PermissionDeniedError, match="The AI assistant cannot create and edit vendors"):
        person.authorize(context, "vendor.manage")


def test_three_sample_questions_by_default(capsys, monkeypatch):
    provider, _ = with_replies(monkeypatch, {"answer": "a"}, {"answer": "b"}, {"answer": "c"})
    _, out = run(capsys)
    assert out.count("Question: ") == 3 and len(provider.chats) == 3
    assert provider.chats[2][:2] == [("user", T.SAMPLE_QUESTIONS[0]), ("assistant", "a")]   # one chat


def test_an_agent_not_signed_in_sends_nothing(capsys, monkeypatch):
    _, built = with_replies(monkeypatch)
    monkeypatch.setattr(T, "_computer", lambda: L.ThisComputer(
        detectors={"claude_code_local": lambda: L.Detection(FOUND_NOT_SIGNED_IN, "2.1.332")}))
    code, out = run(capsys, "--provider", "claude-code-local")
    assert code == 2 and "Claude Code on this computer on this computer: Found, not signed in" not in out
    assert "Found, not signed in. Nothing was sent." in out and built == []


def test_codex_prints_its_warning_and_reads_through_the_checked_path(capsys, monkeypatch):
    _, built = with_replies(monkeypatch, {"answer": "ok"})
    computer = L.ThisComputer(
        detectors={"codex_local": lambda: L.Detection(FOUND_SIGNED_IN, "0.173.0", ("unified_exec",), CODEX_PATH)},
        installs={"codex_local": lambda: CodexInstall(CODEX_PATH, "0.173.0")},
        lists={"codex_local": lambda path: ("unified_exec",)})
    monkeypatch.setattr(T, "_computer", lambda: computer)
    code, out = run(capsys, "--provider", "codex-local", "--question", "Hi")
    assert code == 0 and T.CODEX_WARNING in out and "Answer: ok" in out
    assert built[0][1] == {"local_agents": computer} and computer.checked_path("codex_local") == CODEX_PATH
