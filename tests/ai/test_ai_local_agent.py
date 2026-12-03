"""Build prompt 11, Part A: the Claude Code reader on this computer, with every tool off. No process is started:
every runner here is a fake, and local_run's own helpers are tested with subprocess.run replaced."""
import base64
import json
import subprocess
from pathlib import Path

import pytest

from modules.ai import fields as F
from modules.ai import local_run
from modules.ai import local_agent as L
from modules.ai import statement_fields as SF
from modules.ai.https import DECLINED, NO_REPLY, TOO_LONG, WRONG_KIND
from modules.ai.instructions import CLAUDE_INSTRUCTIONS, CLAUDE_SCHEMA_TEXT, LOOKUP_INSTRUCTIONS, STATEMENT_TEXT_NOTE
from modules.ai.provider import CutOffError, ProviderError
from modules.ai.reader import read_document
from tests.ai.test_ai_openai import BILL
from tests.ai.test_ai_test_set_fixes import TODAY

PDF = b"%PDF-1.4 made up"
PNG = b"\x89PNG made up"
CLAUDE = r"C:\made-up\claude.exe"


def stdout(text=None, *, stop="end_turn", result_stop=None, subtype="success", is_error=False, usage=None,
           result=True):
    lines = [{"type": "system", "subtype": "init", "tools": []},
             {"type": "assistant", "message": {"role": "assistant", "stop_reason": stop,
                                               "content": [{"type": "text", "text": text or ""}]}}]
    if result:
        line = {"type": "result", "subtype": subtype, "is_error": is_error, "result": text,
                "usage": usage or {"input_tokens": 1200, "cache_read_input_tokens": 300, "output_tokens": 250}}
        if result_stop:
            line["stop_reason"] = result_stop
        lines.append(line)
    return ("\n".join(json.dumps(x) for x in lines) + "\n").encode()


GOOD = json.dumps({"document": BILL})


class Runner:
    """Answers each run in turn; records what it was given and what the working folder held during the run."""

    def __init__(self, *answers):
        self.answers, self.runs = list(answers), []

    def __call__(self, argv, cwd, env, stdin, timeout):
        folder = Path(cwd)
        self.runs.append({"argv": list(argv), "cwd": folder, "env": dict(env), "stdin": stdin, "timeout": timeout,
                          "files": {p.name: p.read_bytes() for p in folder.iterdir()}})
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer


@pytest.fixture(autouse=True)
def temp_root(tmp_path, monkeypatch):
    """local_run.empty_folder makes its folders here, so a test can see they are gone afterwards."""
    root = tmp_path / "temp"
    root.mkdir()
    monkeypatch.setattr(local_run.tempfile, "tempdir", str(root))
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("a process was started"))
    return root


def reader(*answers, model="claude-haiku-5-5"):
    runner = Runner(*answers)
    return L.ClaudeCodeReader(model, None, command=CLAUDE, runner=runner), runner


def flag(argv, name):
    return argv[argv.index(name) + 1]


# --- The command line: every tool off -------------------------------------------------------------------------------

def test_the_command_line_turns_every_tool_off():
    r, runner = reader((0, stdout(GOOD)))
    r.read_document(F.reply_schema("vendor_bill"), PDF, "application/pdf", "vendor_bill")
    argv = runner.runs[0]["argv"]
    assert argv[:2] == [CLAUDE, "-p"]
    assert flag(argv, "--tools") == "" and flag(argv, "--disallowedTools") == "*"
    assert "--strict-mcp-config" in argv and json.loads(flag(argv, "--mcp-config")) == {"mcpServers": {}}
    assert {"--restricted", "--safe-mode", "--disable-slash-commands", "--no-session-persistence",
            "--no-chrome"} <= set(argv)
    assert flag(argv, "--permission-mode") == "dontAsk" and flag(argv, "--permission-prompts") == "none"
    assert flag(argv, "--max-turns") == "1" and flag(argv, "--model") == "claude-haiku-5-5"
    assert flag(argv, "--input-format") == "stream-json" and flag(argv, "--output-format") == "stream-json"
    assert not any(a.startswith(("--bare", "--dangerously", "--allow-dangerously", "--add-dir", "--allowedTools",
                                 "--settings", "--plugin", "--agents", "--fallback-model", "--chrome", "--resume",
                                 "--continue", "--json-schema")) for a in argv)


def test_the_instruction_and_schema_are_the_claude_adapters_and_the_file_is_never_on_the_command_line():
    r, runner = reader((0, stdout(GOOD)))
    r.read_document(F.reply_schema("vendor_bill"), PDF, "application/pdf", "vendor_bill")
    system = flag(runner.runs[0]["argv"], "--system-prompt")
    assert system.startswith(CLAUDE_INSTRUCTIONS) and CLAUDE_SCHEMA_TEXT in system
    assert base64.b64encode(PDF).decode() not in " ".join(runner.runs[0]["argv"])


@pytest.mark.parametrize("schema", [F.reply_schema(None), F.reply_schema("vendor_bill"),
                                    F.reply_schema("delivery_ticket"), F.reply_schema("vendor_intake"),
                                    SF.header_schema(), SF.lines_schema()])
def test_the_command_line_fits_windows_limit(schema):
    r, runner = reader((0, stdout(GOOD)))
    r.read_statement_part(schema, PDF, "application/pdf", None, page_text="=== Page 1 ===")
    assert len(subprocess.list2cmdline(runner.runs[0]["argv"])) < 30_000


def test_the_document_goes_in_on_stdin_as_a_content_block_with_the_hint_and_the_retry_note_last():
    r, runner = reader((0, stdout(GOOD)))
    r.read_document(F.reply_schema("vendor_bill"), PDF, "application/pdf", "vendor_bill", retry_note="Fix it.")
    line = runner.runs[0]["stdin"].decode()
    assert line.endswith("\n") and line.count("\n") == 1
    message = json.loads(line)
    assert message["type"] == "user" and message["message"]["role"] == "user"
    content = message["message"]["content"]
    assert content[0] == {"type": "document", "source": {"type": "base64", "media_type": "application/pdf",
                                                          "data": base64.b64encode(PDF).decode()}}
    assert "vendor bill" in content[1]["text"].lower() and content[-1] == {"type": "text", "text": "Fix it."}


def test_an_image_is_an_image_block_and_another_kind_is_refused_before_any_run():
    r, runner = reader((0, stdout(GOOD)))
    r.read_document(F.reply_schema(None), PNG, "image/png", None)
    assert json.loads(runner.runs[0]["stdin"])["message"]["content"][0]["type"] == "image"
    r, runner = reader()
    with pytest.raises(ProviderError) as caught:
        r.read_document(F.reply_schema(None), b"text", "text/plain", None)
    assert str(caught.value) == WRONG_KIND and runner.runs == []


# --- The folder and the environment ----------------------------------------------------------------------------------

def test_each_call_runs_once_in_a_new_empty_folder_holding_only_the_document_which_is_then_removed(temp_root):
    r, runner = reader((0, stdout(GOOD)), (0, stdout(GOOD)))
    r.read_document(F.reply_schema("vendor_bill"), PDF, "application/pdf", "vendor_bill")
    r.read_document(F.reply_schema("vendor_bill"), PDF, "application/pdf", "vendor_bill")
    first, second = runner.runs
    assert first["files"] == {"document.pdf": PDF} and first["cwd"] != second["cwd"]
    assert first["cwd"].parent == temp_root and first["cwd"].name.startswith(local_run.FOLDER_PREFIX)
    assert first["cwd"] not in (Path.cwd(), Path.home()) and not first["cwd"].exists() and not second["cwd"].exists()
    assert list(temp_root.iterdir()) == []


@pytest.mark.parametrize("answer", [local_run.LocalTimeout(), OSError("gone"), (1, b""), (0, b"not json")])
def test_the_folder_is_removed_even_on_failure(temp_root, answer):
    r, runner = reader(answer)
    with pytest.raises(ProviderError):
        r.read_document(F.reply_schema("vendor_bill"), PDF, "application/pdf", "vendor_bill")
    assert len(runner.runs) == 1 and not runner.runs[0]["cwd"].exists() and list(temp_root.iterdir()) == []


def test_no_key_variable_reaches_the_tool(monkeypatch):
    for name, value in {"ANTHROPIC_API_KEY": "sk-ant-made-up", "OPENAI_API_KEY": "sk-made-up",
                        "CODEX_API_KEY": "made-up", "ANTHROPIC_AUTH_TOKEN": "made-up", "MY_OTHER_TOKEN": "made-up",
                        "CLAUDE_CODE_USE_BEDROCK": "1", "PATH": r"C:\Windows", "USERPROFILE": r"D:\made-up\profile",
                        "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "0"}.items():
        monkeypatch.setenv(name, value)
    r, runner = reader((0, stdout(GOOD)))
    r.read_document(F.reply_schema("vendor_bill"), PDF, "application/pdf", "vendor_bill")
    env = runner.runs[0]["env"]
    assert not {"ANTHROPIC_API_KEY", "OPENAI_API_KEY", "CODEX_API_KEY", "ANTHROPIC_AUTH_TOKEN", "MY_OTHER_TOKEN",
                "CLAUDE_CODE_USE_BEDROCK"} & {k.upper() for k in env}
    assert env["PATH"] == r"C:\Windows" and env["USERPROFILE"] == r"D:\made-up\profile"
    assert env["CLAUDE_CODE_DISABLE_CLAUDE_MDS"] == "1" and env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] == "1"
    assert not any(v in " ".join(runner.runs[0]["argv"]) for v in ("sk-ant-made-up", "sk-made-up"))


# --- The reply ------------------------------------------------------------------------------------------------------

def test_a_good_reply_is_mapped_back_validated_and_counted():
    r, runner = reader((0, stdout(GOOD)))
    outcome = read_document(r, PDF, "application/pdf", today=TODAY, type_hint="vendor_bill")
    assert outcome.ok and outcome.attempts == 1 and (outcome.input_tokens, outcome.output_tokens) == (1500, 250)
    assert runner.runs[0]["timeout"] == L.TIME_LIMIT_SECONDS == 120


def test_a_fenced_reply_is_read_as_its_json():
    r, _ = reader((0, stdout("```json\n" + GOOD + "\n```")))
    assert read_document(r, PDF, "application/pdf", today=TODAY, type_hint="vendor_bill").ok


def test_a_reply_that_is_not_json_is_retried_once_by_the_validator_then_refused():
    r, runner = reader((0, stdout("Here is the bill.")), (0, stdout("Still not JSON.")))
    outcome = read_document(r, PDF, "application/pdf", today=TODAY, type_hint="vendor_bill")
    assert not outcome.ok and outcome.result.kind == "not_json" and len(runner.runs) == 2


@pytest.mark.parametrize("out", [stdout(GOOD, result_stop="max_tokens"), stdout(GOOD, stop="max_tokens")])
def test_a_cut_off_reply_is_a_cut_off_with_its_counts(out):
    r, _ = reader((0, out))
    with pytest.raises(CutOffError) as caught:
        r.read_document(F.reply_schema("vendor_bill"), PDF, "application/pdf", "vendor_bill")
    assert str(caught.value) == TOO_LONG and (caught.value.input_tokens, caught.value.output_tokens) == (1500, 250)


def test_a_refusal_is_a_declined_read():
    r, _ = reader((0, stdout("I can't help with that.", stop="refusal")))
    with pytest.raises(ProviderError) as caught:
        r.read_document(F.reply_schema("vendor_bill"), PDF, "application/pdf", "vendor_bill")
    assert str(caught.value) == DECLINED


def test_the_time_limit_kills_the_run_and_refuses_with_a_fixed_sentence():
    r, runner = reader(local_run.LocalTimeout())
    with pytest.raises(ProviderError) as caught:
        r.read_document(F.reply_schema("vendor_bill"), PDF, "application/pdf", "vendor_bill")
    assert str(caught.value) == L.LOCAL_TIMED_OUT and runner.runs[0]["timeout"] == 120


@pytest.mark.parametrize("answer, sentence", [
    ((1, b""), L.LOCAL_FAILED), ((2, stdout(GOOD)), L.LOCAL_FAILED),
    ((0, stdout("Not logged in", subtype="error_during_execution", is_error=True)), L.LOCAL_FAILED),
    ((0, stdout("x", subtype="error_max_turns")), L.LOCAL_FAILED), ((0, stdout(GOOD, result=False)), NO_REPLY),
    (OSError("gone"), L.LOCAL_FAILED)])          # a blank reply is now "not JSON (empty)": test_ai_reply_shapes.py
def test_a_failed_run_is_a_fixed_sentence_with_nothing_of_the_output(answer, sentence):
    r, _ = reader(answer)
    with pytest.raises(ProviderError) as caught:
        r.read_document(F.reply_schema("vendor_bill"), PDF, "application/pdf", "vendor_bill")
    assert str(caught.value) == sentence and caught.value.status is None


def test_no_claude_command_is_not_found_and_nothing_runs():
    runner = Runner()
    r = L.ClaudeCodeReader("claude-haiku-5-5", None, runner=runner, find=lambda name: None)
    with pytest.raises(ProviderError) as caught:
        r.read_document(F.reply_schema("vendor_bill"), PDF, "application/pdf", "vendor_bill")
    assert str(caught.value) == L.LOCAL_NOT_FOUND and runner.runs == []


# --- Statements and the merchant look-up ----------------------------------------------------------------------------

def test_a_statement_part_with_text_sends_the_text_not_the_file():
    r, runner = reader((0, stdout(GOOD)))
    r.read_statement_part(SF.lines_schema(), PDF, "application/pdf", (1, 1), page_text="=== Page 1 ===\nmade up")
    content = json.loads(runner.runs[0]["stdin"])["message"]["content"]
    assert content[0]["text"] == STATEMENT_TEXT_NOTE and content[1]["text"] == "=== Page 1 ===\nmade up"
    assert all(block["type"] == "text" for block in content)


def test_the_merchant_look_up_is_model_knowledge_only_in_an_empty_folder():
    r, runner = reader((0, stdout(json.dumps({"category": "fuel"}))))
    category, tokens_in, tokens_out = r.categorize_merchant("SHELL OIL")
    run = runner.runs[0]
    assert flag(run["argv"], "--system-prompt").startswith(LOOKUP_INSTRUCTIONS) and run["files"] == {}
    assert flag(run["argv"], "--tools") == "" and (tokens_in, tokens_out) == (1500, 250)
    assert category == "fuel" and not hasattr(r, "search_merchant")


# --- local_run's own helpers (subprocess.run replaced) -----------------------------------------------------------------

def test_run_uses_no_shell_no_window_drops_stderr_and_kills_at_the_limit(monkeypatch, tmp_path):
    seen = {}

    def fake(argv, **kw):
        seen.update(kw, argv=argv)
        return subprocess.CompletedProcess(argv, 3, stdout=b"out")
    monkeypatch.setattr(subprocess, "run", fake)
    assert local_run.run(["x", ""], tmp_path, {"PATH": "p"}, b"in", 7) == (3, b"out")
    assert seen["argv"] == ["x", ""] and seen["shell"] is False and seen["stderr"] == subprocess.DEVNULL
    assert seen["timeout"] == 7 and seen["input"] == b"in" and seen["env"] == {"PATH": "p"}

    def slow(argv, **kw):
        raise subprocess.TimeoutExpired(argv, kw["timeout"])
    monkeypatch.setattr(subprocess, "run", slow)
    with pytest.raises(local_run.LocalTimeout):
        local_run.run(["x"], tmp_path, {}, b"", 1)


def test_a_key_variable_is_dropped_even_when_a_caller_adds_it(monkeypatch):
    monkeypatch.setattr(local_run.os, "environ", {"PATH": r"C:\Windows", "OPENAI_API_KEY": "sk-made-up"})
    env = local_run.child_environment({"ANTHROPIC_API_KEY": "sk-ant-made-up", "OPENAI_API_KEY": "sk-made-up",
                                       "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"})
    assert env == {"PATH": r"C:\Windows", "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"}


def test_the_empty_folder_is_removed_when_the_block_fails(temp_root):
    with pytest.raises(RuntimeError):
        with local_run.empty_folder("image/png", PNG) as (folder, document):
            assert [p.name for p in folder.iterdir()] == ["document.png"] and document.read_bytes() == PNG
            raise RuntimeError("made up")
    assert list(temp_root.iterdir()) == []


def test_find_command_looks_on_the_path_then_in_the_native_install_folder(monkeypatch, tmp_path):
    monkeypatch.setattr(local_run.shutil, "which", lambda name: None)
    monkeypatch.setattr(local_run.Path, "home", lambda: tmp_path)
    assert local_run.find_command("claude") is None
    (tmp_path / ".local" / "bin").mkdir(parents=True)
    (tmp_path / ".local" / "bin" / "claude.exe").write_bytes(b"")
    assert local_run.find_command("claude") == str(tmp_path / ".local" / "bin" / "claude.exe")
    monkeypatch.setattr(local_run.shutil, "which", lambda name: r"C:\on\path\claude.exe")
    assert local_run.find_command("claude") == r"C:\on\path\claude.exe"
