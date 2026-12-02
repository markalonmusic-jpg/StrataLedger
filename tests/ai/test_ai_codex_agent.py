"""Build prompt 13, Part A: the Codex reader on this computer, locked down as far as it goes. No process is started:
every runner here is a fake; local_run's own helpers run with subprocess.run replaced."""
import base64
import json
import subprocess
from pathlib import Path

import pytest

from modules.ai import codex_agent as X
from modules.ai import fields as F
from modules.ai import local_run
from modules.ai import statement_fields as SF
from modules.ai.https import NO_REPLY, TOO_LONG, WRONG_KIND, wrap
from modules.ai.instructions import LOOKUP_INSTRUCTIONS, READER_INSTRUCTIONS, STATEMENT_TEXT_NOTE
from modules.ai.provider import CutOffError, ProviderError
from modules.ai.reader import read_document
from tests.ai.test_ai_openai import BILL
from tests.ai.test_ai_test_set_fixes import TODAY

PDF = b"%PDF-1.4 made up"
PNG = b"\x89PNG made up"
CODEX = r"D:\made-up\codex.exe"
PAGE_TEXT = ["MADE-UP SUPPLY CO\nInvoice 1001 Total 120.00"]
GOOD = json.dumps({"document": BILL})


def events(text=None, *, usage=None, failed=None, error=None):
    lines = [{"type": "thread.started", "thread_id": "made-up"}, {"type": "turn.started"}]
    if text is not None:
        lines.append({"type": "item.completed", "item": {"id": "i1", "type": "agent_message", "text": text}})
    if error is not None:
        lines.append({"type": "error", "message": error})
    if failed is not None:
        lines.append({"type": "turn.failed", "error": {"message": failed}})
    else:
        lines.append({"type": "turn.completed", "usage": usage or {"input_tokens": 2000, "cached_input_tokens": 500,
                                                                   "output_tokens": 300,
                                                                   "reasoning_output_tokens": 100}})
    return ("\n".join(json.dumps(x) for x in lines) + "\n").encode()


class Runner:
    def __init__(self, *answers):
        self.answers, self.runs = list(answers), []

    def __call__(self, argv, cwd, env, stdin, timeout):
        folder = Path(cwd)
        schema_path = Path(argv[argv.index("--output-schema") + 1])
        self.runs.append({"argv": list(argv), "cwd": folder, "env": dict(env), "stdin": stdin.decode(),
                          "timeout": timeout, "files": {p.name: p.read_bytes() for p in folder.iterdir()},
                          "schema_path": schema_path, "schema": json.loads(schema_path.read_bytes())})
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer


@pytest.fixture(autouse=True)
def temp_root(tmp_path, monkeypatch):
    root = tmp_path / "temp"
    root.mkdir()
    monkeypatch.setattr(local_run.tempfile, "tempdir", str(root))
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("a process was started"))
    return root


def reader(*answers, texts=PAGE_TEXT, model="gpt-6-luna"):
    runner = Runner(*answers)
    return X.CodexReader(model, None, command=CODEX, runner=runner, texts=lambda data: texts), runner


def flag_values(argv, name):
    return [argv[i + 1] for i, a in enumerate(argv) if a == name]


# --- The locks ------------------------------------------------------------------------------------------------------

def test_every_lock_is_on_the_command_line():
    r, runner = reader((0, events(GOOD)))
    r.read_document(F.reply_schema("vendor_bill"), PDF, "application/pdf", "vendor_bill")
    run = runner.runs[0]
    argv = run["argv"]
    assert argv[:5] == [CODEX, "exec", "--json", "--color", "never"] and argv[-1] == "-"
    assert flag_values(argv, "--sandbox") == ["read-only"]
    assert {"--ephemeral", "--skip-git-repo-check", "--ignore-user-config", "--ignore-rules"} <= set(argv)
    overrides = set(flag_values(argv, "-c"))
    assert {'approval_policy="never"', 'web_search="disabled"', "tools.web_search=false", "mcp_servers={}",
            "apps._default.enabled=false", "plugins._default.enabled=false", "agents.enabled=false",
            "skills.bundled.enabled=false", "memories.use_memories=false", "project_doc_max_bytes=0",
            'shell_environment_policy.inherit="none"'} <= overrides
    off = set(flag_values(argv, "--disable"))
    assert {"shell_tool", "unified_exec", "unified_exec_tty", "view_image", "apps", "plugins", "browser_use",
            "computer_use", "image_generation", "multi_agent", "hooks", "memories", "guardian_approval",
            "standalone_web_search"} <= off
    assert off == set(X.FEATURES_OFF) and not off & set(X.KEPT_ON)
    assert flag_values(argv, "-C") == [str(run["cwd"])] and flag_values(argv, "-m") == ["gpt-6-luna"]
    assert not any(a.startswith(("--dangerously", "--add-dir", "--full-auto", "--approve-for-me", "--trust",
                                 "--worktree", "--enable", "--oss", "--remote", "--profile", "-p"))
                   for a in argv[1:-1] if a != "-C")
    assert "workspace-write" not in argv and "danger-full-access" not in argv


def test_the_safeguards_stay_on_and_the_reviewer_is_off():
    assert set(X.KEPT_ON) == {"untrusted_as_tool_output", "write_stdin_approval", "secret_auth_storage",
                              "system_proxy_fallback", "enable_request_compression", "unbounded_connection_retries"}
    assert {"guardian_approval", "guardian_include_additional_context", "guardian_reuse_parent_compaction"} <= \
        set(X.FEATURES_OFF)


def test_the_empty_folder_holds_only_the_document_and_the_schema_is_kept_apart(temp_root):
    r, runner = reader((0, events(GOOD)))
    r.read_document(F.reply_schema("vendor_bill"), PDF, "application/pdf", "vendor_bill")
    run = runner.runs[0]
    assert run["files"] == {"document.pdf": PDF} and run["schema_path"].parent != run["cwd"]
    assert run["schema"] == wrap(F.reply_schema("vendor_bill"))
    assert run["cwd"] not in (Path.cwd(), Path.home()) and list(temp_root.iterdir()) == []


def test_no_key_variable_reaches_codex(monkeypatch):
    for name in ("OPENAI_API_KEY", "CODEX_API_KEY", "CODEX_ACCESS_TOKEN", "ANTHROPIC_API_KEY"):
        monkeypatch.setenv(name, "made-up-secret")
    monkeypatch.setenv("CODEX_HOME", r"D:\made-up\codex-home")
    r, runner = reader((0, events(GOOD)))
    r.read_document(F.reply_schema("vendor_bill"), PDF, "application/pdf", "vendor_bill")
    env = runner.runs[0]["env"]
    assert not {"OPENAI_API_KEY", "CODEX_API_KEY", "CODEX_ACCESS_TOKEN", "ANTHROPIC_API_KEY"} & {k.upper() for k in env}
    assert env["CODEX_HOME"] == r"D:\made-up\codex-home"                    # where the sign-in is kept
    assert "made-up-secret" not in " ".join(runner.runs[0]["argv"]) + runner.runs[0]["stdin"]


# --- The document, handed in without a tool ------------------------------------------------------------------------

def test_a_pdfs_text_goes_on_stdin_and_the_file_bytes_never_do():
    r, runner = reader((0, events(GOOD)))
    r.read_document(F.reply_schema("vendor_bill"), PDF, "application/pdf", "vendor_bill", retry_note="Fix it.")
    run = runner.runs[0]
    assert run["stdin"].startswith(READER_INSTRUCTIONS) and X.DOCUMENT_TEXT_NOTE in run["stdin"]
    assert "=== Page 1 ===\nMADE-UP SUPPLY CO" in run["stdin"] and "vendor bill" in run["stdin"].lower()
    assert X.NO_TOOLS_TEXT in run["stdin"] and run["stdin"].endswith("Fix it.")
    assert base64.b64encode(PDF).decode() not in run["stdin"] and "-i" not in run["argv"]


def test_an_image_is_attached_with_codexs_own_image_input():
    r, runner = reader((0, events(GOOD)))
    r.read_document(F.reply_schema(None), PNG, "image/png", None)
    run = runner.runs[0]
    assert flag_values(run["argv"], "-i") == [str(run["cwd"] / "document.png")] and X.IMAGE_NOTE in run["stdin"]


@pytest.mark.parametrize("texts", [None, [""], ["   12  "]])
def test_a_pdf_with_no_usable_text_is_refused_before_any_run(texts):
    r, runner = reader(texts=texts)
    with pytest.raises(ProviderError) as caught:
        r.read_document(F.reply_schema("vendor_bill"), PDF, "application/pdf", "vendor_bill")
    assert str(caught.value) == X.CODEX_NO_TEXT and runner.runs == []


def test_another_kind_of_file_is_refused_before_any_run():
    r, runner = reader()
    with pytest.raises(ProviderError) as caught:
        r.read_document(F.reply_schema(None), b"text", "text/plain", None)
    assert str(caught.value) == WRONG_KIND and runner.runs == []


# --- The reply ------------------------------------------------------------------------------------------------------

def test_a_good_reply_is_validated_and_counted_with_reasoning_output():
    r, runner = reader((0, events(GOOD)))
    outcome = read_document(r, PDF, "application/pdf", today=TODAY, type_hint="vendor_bill")
    assert outcome.ok and (outcome.input_tokens, outcome.output_tokens) == (2000, 400)
    assert runner.runs[0]["timeout"] == X.TIME_LIMIT_SECONDS == 120


def test_a_reply_that_is_not_json_is_retried_once_then_refused():
    r, runner = reader((0, events("Here it is.")), (0, events("Still not.")))
    outcome = read_document(r, PDF, "application/pdf", today=TODAY, type_hint="vendor_bill")
    assert not outcome.ok and outcome.result.kind == "not_json" and len(runner.runs) == 2


@pytest.mark.parametrize("out", [events(failed="Response incomplete: max_output_tokens reached"),
                                 events(GOOD, error="Reply was cut at the maximum output length; incomplete")])
def test_a_cut_off_reply_is_a_cut_off_with_its_counts(out):
    r, _ = reader((0, out))
    with pytest.raises(CutOffError) as caught:
        r.read_document(F.reply_schema("vendor_bill"), PDF, "application/pdf", "vendor_bill")
    assert str(caught.value) == TOO_LONG


@pytest.mark.parametrize("answer, sentence", [
    (local_run.LocalTimeout(), X.CODEX_TIMED_OUT), (OSError("gone"), X.CODEX_FAILED), ((1, b""), X.CODEX_FAILED),
    ((1, events(GOOD)), X.CODEX_FAILED), ((0, events(failed="Not logged in")), X.CODEX_FAILED),
    ((0, events(GOOD, error="stream error")), X.CODEX_FAILED), ((0, events()), NO_REPLY),
    ((0, events("  ")), NO_REPLY), ((0, b"not json at all"), NO_REPLY)])
def test_a_failed_run_is_a_fixed_sentence_and_both_folders_are_removed(temp_root, answer, sentence):
    r, runner = reader(answer)
    with pytest.raises(ProviderError) as caught:
        r.read_document(F.reply_schema("vendor_bill"), PDF, "application/pdf", "vendor_bill")
    assert str(caught.value) == sentence and caught.value.status is None
    assert not runner.runs[0]["cwd"].exists() and not runner.runs[0]["schema_path"].exists()
    assert list(temp_root.iterdir()) == []


def test_no_codex_is_not_found_and_nothing_runs():
    runner = Runner()
    r = X.CodexReader("gpt-6-luna", None, runner=runner, find=lambda: None, texts=lambda data: PAGE_TEXT)
    with pytest.raises(ProviderError) as caught:
        r.read_document(F.reply_schema("vendor_bill"), PDF, "application/pdf", "vendor_bill")
    assert str(caught.value) == X.CODEX_NOT_FOUND and runner.runs == []


def test_a_statement_part_with_text_sends_the_text():
    r, runner = reader((0, events(json.dumps({"document": {"type": "bank_statement_lines", "lines": []}}))))
    r.read_statement_part(SF.lines_schema(), PDF, "application/pdf", (1, 1), page_text="=== Page 1 ===\nmade up")
    run = runner.runs[0]
    assert STATEMENT_TEXT_NOTE in run["stdin"] and "=== Page 1 ===\nmade up" in run["stdin"]
    assert run["files"] == {} and run["schema"] == wrap(SF.lines_schema())


def test_the_merchant_look_up_is_model_knowledge_only():
    r, runner = reader((0, events(json.dumps({"category": "fuel"}))))
    assert r.categorize_merchant("SHELL OIL")[0] == "fuel"
    run = runner.runs[0]
    assert run["stdin"].startswith(LOOKUP_INSTRUCTIONS) and run["files"] == {} and "shell_tool" in run["argv"]
    assert not hasattr(r, "search_merchant")


# --- local_run's Codex helpers --------------------------------------------------------------------------------------

def test_find_codex_takes_the_path_then_the_newest_chatgpt_extension(monkeypatch, tmp_path):
    monkeypatch.setattr(local_run.shutil, "which", lambda name: None)
    monkeypatch.setattr(local_run.Path, "home", lambda: tmp_path)
    assert local_run.find_codex() is None
    for version in ("26.999.1", "26.1123.92249", "26.1117.31558"):
        folder = tmp_path / ".vscode" / "extensions" / f"openai.chatgpt-{version}-win32-x64" / "bin" / "windows-x86_64"
        folder.mkdir(parents=True)
        (folder / "codex.exe").write_bytes(b"")
    (tmp_path / ".vscode" / "extensions" / "openai.chatgpt-notes").mkdir()
    assert "openai.chatgpt-26.1123.92249-win32-x64" in local_run.find_codex()
    monkeypatch.setattr(local_run.shutil, "which", lambda name: r"D:\on\path\codex.exe")
    assert local_run.find_codex() == r"D:\on\path\codex.exe"


def test_the_private_file_is_removed_when_the_block_fails(temp_root):
    with pytest.raises(RuntimeError):
        with local_run.private_file("reply_schema.json", b"{}") as path:
            assert path.read_bytes() == b"{}"
            raise RuntimeError("made up")
    assert list(temp_root.iterdir()) == []
