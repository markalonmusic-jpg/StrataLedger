"""Build prompt 14, Part B: steadier Claude Code replies. Why a reply is not JSON is named by its shape only, never
its text; exactly one JSON object (alone, in one fence, or with one short line of prose around it) is taken; two
objects or none stay "not JSON"; --cc-json-schema is opt-in and keeps every tools-off flag. Fake runners only."""
import json
import subprocess

import pytest

from modules.ai import fields as F
from modules.ai import local_agent as L
from modules.ai import local_run
from modules.ai import reply_text as R
from modules.ai import validator as V
from modules.ai.claude import claude_reply_schema
from modules.ai.instructions import CLAUDE_SCHEMA_TEXT
from modules.ai.ports import FOUND_SIGNED_IN
from modules.ai.reader import read_document
from tests.ai.test_ai_local_agent import CLAUDE, GOOD, PDF, Runner, flag, stdout
from tests.ai.test_ai_smoke_tool import nothing_may_happen  # noqa: F401  (fixture)
from tests.ai.test_ai_test_set_fixes import TODAY
from tools import ai_smoke_read

SECRET = "MADEUPSECRETWORD"                      # stands for document text: it must never reach a reason
LONG = f"{SECRET} " * 40                          # one line, longer than a short line of prose


@pytest.fixture(autouse=True)
def no_process(tmp_path, monkeypatch):
    monkeypatch.setattr(local_run.tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("a process was started"))


# --- The shapes ----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text, shape", [
    (GOOD, None), ("", R.EMPTY), ("   \n ", R.EMPTY), (f"{LONG}\n{GOOD}", R.TEXT_BEFORE),
    (f"{GOOD}\n{LONG}", R.TEXT_AFTER), (f"```json\n{GOOD}\n```", R.FENCED), (f"```\n{GOOD}\n```", R.FENCED),
    (GOOD[:-1], R.CUT_OFF), (GOOD[:40], R.CUT_OFF), (f"{GOOD}\n{GOOD}", R.MANY_OBJECTS),
    (f"I could not read it. {SECRET}", R.NO_OBJECT), (f"[{GOOD}]", R.NO_OBJECT), ("42", R.NO_OBJECT)])
def test_each_shape_is_named(text, shape):
    assert R.shape_of(text) == shape


@pytest.mark.parametrize("text", [
    GOOD, f"\n\n{GOOD}\n\n", f"```json\n{GOOD}\n```", f"Here is the JSON:\n```json\n{GOOD}\n```\nDone.",
    f"Here is the JSON:\n{GOOD}", f"{GOOD}\nThat is everything on the bill.", f"{{note}} {GOOD}"])
def test_one_object_with_a_fence_or_a_short_line_around_it_is_taken(text):
    assert R.one_object(text) == GOOD


@pytest.mark.parametrize("text", [
    f"{GOOD}\n{GOOD}", f"```json\n{GOOD}\n```\n```json\n{GOOD}\n```", f"{LONG}\n{GOOD}", f"{GOOD}\n{LONG}",
    f"Line one.\nLine two.\n{GOOD}", GOOD[:-1], "", "No JSON here.", f"[{GOOD}]"])
def test_two_objects_none_long_prose_or_a_cut_reply_is_not_taken(text):
    assert R.one_object(text) is None


@pytest.mark.parametrize("text", [f"{GOOD}\n{GOOD}", "no object", f"{GOOD}\n{GOOD[:-1]}"])
def test_the_parts_of_a_reply_need_exactly_one_finished_object(text):
    assert R._parts(text) is None                      # the guard itself, not only the callers' checks


@pytest.mark.parametrize("text, shape", [
    (f"{LONG}\n{GOOD}", R.TEXT_BEFORE), (f"{GOOD}\n{GOOD}", R.MANY_OBJECTS), (GOOD[:-1], R.CUT_OFF), ("", R.EMPTY),
    (f"```json\n{GOOD}\n```", R.FENCED), (f"{SECRET} only", R.NO_OBJECT)])
def test_the_validators_reason_names_the_shape_and_never_the_text(text, shape):
    failure = V.validate_reply(text, type_hint="vendor_bill", today=TODAY)
    assert failure.kind == V.NOT_JSON and failure.detail == f"reply: is not JSON ({shape})"
    assert SECRET not in failure.detail and failure.retry_note == V.RETRY_NOTES[V.NOT_JSON_REASON]


# --- Through the Claude Code reader ---------------------------------------------------------------------------------------

def reader(*answers, **options):
    runner = Runner(*answers)
    return L.ClaudeCodeReader("claude-haiku-5-5", None, command=CLAUDE, runner=runner, **options), runner


@pytest.mark.parametrize("text", [f"```json\n{GOOD}\n```", f"Here is the JSON:\n{GOOD}", f"{GOOD}\nDone."])
def test_a_fenced_or_prefaced_object_from_claude_code_is_read_first_time(text):
    r, runner = reader((0, stdout(text)))
    outcome = read_document(r, PDF, "application/pdf", today=TODAY, type_hint="vendor_bill")
    assert outcome.ok and outcome.attempts == 1 and len(runner.runs) == 1


@pytest.mark.parametrize("text, shape", [
    ("   ", R.EMPTY), (f"{GOOD}\n{GOOD}", R.MANY_OBJECTS), (GOOD[:-1], R.CUT_OFF), (f"{LONG}\n{GOOD}", R.TEXT_BEFORE),
    (f"{GOOD}\n{LONG}", R.TEXT_AFTER), (f"Sorry. {SECRET}", R.NO_OBJECT)])
def test_a_claude_code_reply_that_is_not_one_object_is_refused_with_its_shape(text, shape):
    r, runner = reader((0, stdout(text)), (0, stdout(text)))
    outcome = read_document(r, PDF, "application/pdf", today=TODAY, type_hint="vendor_bill")
    assert not outcome.ok and outcome.result.kind == V.NOT_JSON and len(runner.runs) == 2
    assert outcome.result.detail == f"reply: is not JSON ({shape})" and SECRET not in outcome.result.detail


# --- --json-schema, opt-in -------------------------------------------------------------------------------------------------

def test_by_default_no_json_schema_flag_and_the_schema_goes_as_text():
    r, runner = reader((0, stdout(GOOD)))
    r.read_document(F.reply_schema("vendor_bill"), PDF, "application/pdf", "vendor_bill")
    argv = runner.runs[0]["argv"]
    assert "--json-schema" not in argv and CLAUDE_SCHEMA_TEXT in flag(argv, "--system-prompt")


def test_the_json_schema_option_keeps_every_tools_off_flag():
    r, runner = reader((0, stdout(GOOD)), json_schema=True)
    r.read_document(F.reply_schema("vendor_bill"), PDF, "application/pdf", "vendor_bill")
    argv = runner.runs[0]["argv"]
    assert json.loads(flag(argv, "--json-schema")) == claude_reply_schema(F.reply_schema("vendor_bill"))
    assert argv[-len(L.TOOLS_OFF):] == list(L.TOOLS_OFF) and flag(argv, "--tools") == ""
    assert CLAUDE_SCHEMA_TEXT not in flag(argv, "--system-prompt")


def test_the_structured_output_is_read_when_there_is_one():
    out = stdout("Done.").replace(b'"result": "Done."',
                                  b'"result": "Done.", "structured_output": ' + GOOD.encode())
    r, _ = reader((0, out), json_schema=True)
    assert read_document(r, PDF, "application/pdf", today=TODAY, type_hint="vendor_bill").ok


# --- The smoke tool ----------------------------------------------------------------------------------------------------

def run_tool(tmp_path, monkeypatch, *answers, extra=()):
    runner, built = Runner(*answers), []
    monkeypatch.setattr(ai_smoke_read, "AiKeyStore", lambda *a: pytest.fail("a key store was opened"))
    monkeypatch.setattr(L, "detect", lambda: L.Detection(FOUND_SIGNED_IN, "2.1.332"))
    monkeypatch.setattr(ai_smoke_read, "reader_for", lambda provider, model, store, **kw: built.append(kw) or
                        L.ClaudeCodeReader(model, store, command=CLAUDE, runner=runner, **kw))
    bill = tmp_path / "made_up.pdf"
    bill.write_bytes(PDF)
    code = ai_smoke_read.main(["--test-data-only", "--provider", "claude-code-local", "--model", "claude-haiku-5-5",
                               "--type", "vendor_bill", *extra, str(bill)])
    return code, runner, built


def test_the_smoke_tool_prints_the_shape_and_never_the_text(tmp_path, monkeypatch, capsys, nothing_may_happen):
    two = f"{GOOD}\n{GOOD}"
    code, _, _ = run_tool(tmp_path, monkeypatch, (0, stdout(two)), (0, stdout(two)))
    out = capsys.readouterr().out
    assert code == 1 and "Detail: reply: is not JSON (more than one JSON object)" in out


def test_the_smoke_tool_flag_turns_the_option_on(tmp_path, monkeypatch, capsys, nothing_may_happen):
    code, runner, built = run_tool(tmp_path, monkeypatch, (0, stdout(GOOD)), extra=("--cc-json-schema",))
    assert code == 0 and built == [{"json_schema": True}] and "--json-schema" in runner.runs[0]["argv"]
    code, runner, built = run_tool(tmp_path, monkeypatch, (0, stdout(GOOD)))
    assert built == [{}] and "--json-schema" not in runner.runs[0]["argv"]


def test_the_flag_is_only_for_claude_code(monkeypatch, capsys, nothing_may_happen):
    assert ai_smoke_read.main(["--test-data-only", "--provider", "openai", "--cc-json-schema", "--model", "m",
                               "x.pdf"]) == 2
    assert "--cc-json-schema is for --provider claude-code-local" in capsys.readouterr().out
