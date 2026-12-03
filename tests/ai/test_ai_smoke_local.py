"""Build prompt 11, Part C: the smoke tool with --provider claude-code-local (--detect, a single file, --batch), and
codex-local refused. No process is started, no key is read or asked for, nothing reaches the network."""
import csv
import subprocess

import pytest

from modules.ai import local_agent, local_run
from modules.ai.ports import FOUND_NOT_SIGNED_IN, FOUND_SIGNED_IN, NOT_FOUND
from tests.ai.test_ai_local_agent import GOOD, Runner, stdout
from tests.ai.test_ai_smoke_tool import nothing_may_happen  # noqa: F401  (fixture)
from tests.ai.test_ai_test_set_fixes import batch_folder
from tools import ai_smoke_read


@pytest.fixture(autouse=True)
def no_process(tmp_path, monkeypatch, nothing_may_happen):
    root = tmp_path / "temp"
    root.mkdir()
    monkeypatch.setattr(local_run.tempfile, "tempdir", str(root))
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("a process was started"))
    monkeypatch.setattr(ai_smoke_read, "AiKeyStore", lambda *a: pytest.fail("a key store was opened"))


def here(monkeypatch, status, version="2.1.332"):
    seen = []
    monkeypatch.setattr(local_agent, "detect",
                        lambda: seen.append(1) or local_agent.Detection(status, version if status != NOT_FOUND else ""))
    return seen


def local_reader(monkeypatch, *answers):
    runner = Runner(*answers)
    monkeypatch.setattr(ai_smoke_read, "reader_for", lambda provider, model, store, **kw: (
        local_agent.ClaudeCodeReader(model, store, command=r"C:\made-up\claude.exe", runner=runner, **kw)
        if provider == "claude_code_local" else pytest.fail(f"reader for {provider}")))
    return runner


@pytest.mark.parametrize("status, line", [
    (FOUND_SIGNED_IN, "Claude Code on this computer: Found, signed in. Version 2.1.332."),
    (FOUND_NOT_SIGNED_IN, "Claude Code on this computer: Found, not signed in. Version 2.1.332."),
    (NOT_FOUND, "Claude Code on this computer: Not found.")])
@pytest.mark.parametrize("name", ["claude-code-local", "claude_code_local"])
def test_detect_prints_the_answer_and_reads_nothing(monkeypatch, capsys, status, line, name):
    seen = here(monkeypatch, status)
    assert ai_smoke_read.main(["--test-data-only", "--provider", name, "--detect"]) == 0
    assert capsys.readouterr().out.strip() == line and seen == [1]


def test_detect_needs_test_data_only_and_the_local_provider(monkeypatch, capsys):
    seen = here(monkeypatch, FOUND_SIGNED_IN)
    assert ai_smoke_read.main(["--provider", "claude-code-local", "--detect"]) == 2
    assert ai_smoke_read.main(["--test-data-only", "--provider", "claude", "--detect"]) == 2
    assert seen == [] and capsys.readouterr().out.count("Nothing was sent") == 2


def test_a_single_file_is_read_by_claude_code_with_no_key(tmp_path, monkeypatch, capsys):
    here(monkeypatch, FOUND_SIGNED_IN)
    runner = local_reader(monkeypatch, (0, stdout(GOOD)))
    bill = tmp_path / "made_up.pdf"
    bill.write_bytes(b"%PDF-1.4 made up")
    assert ai_smoke_read.main(["--test-data-only", "--provider", "claude-code-local", "--model", "claude-haiku-5-5",
                               "--type", "vendor_bill", str(bill)]) == 0
    out = capsys.readouterr().out
    assert "Type: vendor_bill." in out and "Model: claude-haiku-5-5." in out and len(runner.runs) == 1
    assert runner.runs[0]["argv"][runner.runs[0]["argv"].index("--tools") + 1] == ""


@pytest.mark.parametrize("status", [FOUND_NOT_SIGNED_IN, NOT_FOUND])
def test_not_signed_in_or_not_found_stops_before_any_read(tmp_path, monkeypatch, capsys, status):
    here(monkeypatch, status)
    runner = local_reader(monkeypatch)
    bill = tmp_path / "made_up.pdf"
    bill.write_bytes(b"%PDF-1.4 made up")
    assert ai_smoke_read.main(["--test-data-only", "--provider", "claude-code-local", "--model", "m-1",
                               str(bill)]) == 2
    folder, out = batch_folder(tmp_path), tmp_path / "out"
    assert ai_smoke_read.main(["--test-data-only", "--provider", "claude-code-local", "--model", "m-1", "--batch",
                               str(folder), "--out", str(out)]) == 2
    text = capsys.readouterr().out
    assert text.count(f"Claude Code on this computer: {status}. Nothing was sent.") == 2
    assert runner.runs == [] and not out.exists()


def test_batch_reads_with_claude_code_and_names_the_model(tmp_path, monkeypatch, capsys):
    here(monkeypatch, FOUND_SIGNED_IN)
    runner = local_reader(monkeypatch, (0, stdout(GOOD)))
    folder, out = batch_folder(tmp_path), tmp_path / "out"
    for name in ("statement_03_card.pdf", "w9_lincoln.png", "ticket_03_ready_mix.jpg"):
        (folder / name).unlink()
    assert ai_smoke_read.main(["--test-data-only", "--provider", "claude-code-local", "--model", "claude-haiku-5-5",
                               "--batch", str(folder), "--out", str(out)]) == 0
    with open(out / "summary.csv", encoding="utf-8", newline="") as handle:
        rows = {r["file"]: r for r in csv.DictReader(handle)}
    assert (rows["bill_01_clean.pdf"]["outcome"], rows["bill_01_clean.pdf"]["model"]) == ("read", "claude-haiku-5-5")
    assert len(runner.runs) == 1


@pytest.mark.parametrize("extra", [["--list-models"], ["--probe-schema", "--type", "vendor_bill", "--model", "m"],
                                   ["--show-schema"], ["--set-key"], ["--delete-key"], ["--categorize", "SHELL OIL"]])
def test_options_that_need_a_key_or_an_api_are_not_available(monkeypatch, capsys, extra):
    seen = here(monkeypatch, FOUND_SIGNED_IN)
    assert ai_smoke_read.main(["--test-data-only", "--provider", "claude-code-local", *extra]) == 2
    assert "Not available for claude-code-local" in capsys.readouterr().out and seen == []


def test_claude_code_detection_never_asks_codex(monkeypatch, capsys):
    """Prompt 13 brought codex-local back (tests/ai/test_ai_smoke_codex.py); each provider asks only its own agent."""
    seen = here(monkeypatch, FOUND_SIGNED_IN)
    from modules.ai import codex_agent
    monkeypatch.setattr(codex_agent, "detect", lambda: pytest.fail("Codex was asked about"))
    assert ai_smoke_read.main(["--test-data-only", "--provider", "claude-code-local", "--detect"]) == 0
    assert seen == [1]
