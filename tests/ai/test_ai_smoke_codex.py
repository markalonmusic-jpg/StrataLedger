"""Build prompt 13, Part C: the smoke tool with --provider codex-local (--detect with the tools still on, a single
file, --batch). No process is started, no key is read or asked for, nothing reaches the network."""
import csv
import subprocess

import pytest

from modules.ai import codex_agent, local_agent, local_run
from modules.ai.ports import FOUND_NOT_SIGNED_IN, FOUND_SIGNED_IN, NOT_FOUND
from tests.ai.test_ai_codex_agent import GOOD, PAGE_TEXT, Runner, events
from tests.ai.test_ai_smoke_tool import nothing_may_happen  # noqa: F401  (fixture)
from tests.ai.test_ai_test_set_fixes import batch_folder
from tools import ai_smoke_read

STILL_ON = ("unified_exec", "daemon_updates")


@pytest.fixture(autouse=True)
def no_process(tmp_path, monkeypatch, nothing_may_happen):
    root = tmp_path / "temp"
    root.mkdir()
    monkeypatch.setattr(local_run.tempfile, "tempdir", str(root))
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("a process was started"))
    monkeypatch.setattr(ai_smoke_read, "AiKeyStore", lambda *a: pytest.fail("a key store was opened"))
    monkeypatch.setattr(local_agent, "detect", lambda: pytest.fail("Claude Code was asked about"))


def here(monkeypatch, status):
    seen = []
    monkeypatch.setattr(codex_agent, "detect", lambda: seen.append(1) or local_agent.Detection(
        status, "" if status == NOT_FOUND else "0.173.0-alpha.4.1", () if status == NOT_FOUND else STILL_ON))
    return seen


def codex_reader(monkeypatch, *answers):
    runner = Runner(*answers)
    monkeypatch.setattr(ai_smoke_read, "reader_for", lambda provider, model, store, **kw: (
        codex_agent.CodexReader(model, store, command=r"D:\made-up\codex.exe", runner=runner,
                                texts=lambda data: PAGE_TEXT, **kw)
        if provider == "codex_local" else pytest.fail(f"reader for {provider}")))
    return runner


@pytest.mark.parametrize("status", [FOUND_SIGNED_IN, FOUND_NOT_SIGNED_IN])
def test_detect_prints_the_answer_and_the_tools_still_on(monkeypatch, capsys, status):
    seen = here(monkeypatch, status)
    assert ai_smoke_read.main(["--test-data-only", "--provider", "codex-local", "--detect"]) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert lines[0] == f"Codex on this computer: {status}. Version 0.173.0-alpha.4.1."
    assert lines[1] == codex_agent.still_on_details(STILL_ON) and "unified_exec" in lines[1] and seen == [1]


def test_detect_not_found_prints_no_tools_line(monkeypatch, capsys):
    here(monkeypatch, NOT_FOUND)
    assert ai_smoke_read.main(["--test-data-only", "--provider", "codex-local", "--detect"]) == 0
    assert capsys.readouterr().out.strip() == "Codex on this computer: Not found."


def test_detect_needs_test_data_only(monkeypatch, capsys):
    seen = here(monkeypatch, FOUND_SIGNED_IN)
    assert ai_smoke_read.main(["--provider", "codex-local", "--detect"]) == 2 and seen == []


def test_a_single_file_is_read_by_codex_with_every_lock_and_no_key(tmp_path, monkeypatch, capsys):
    here(monkeypatch, FOUND_SIGNED_IN)
    runner = codex_reader(monkeypatch, (0, events(GOOD)))
    bill = tmp_path / "made_up.pdf"
    bill.write_bytes(b"%PDF-1.4 made up")
    assert ai_smoke_read.main(["--test-data-only", "--provider", "codex-local", "--model", "gpt-6-luna", "--type",
                               "vendor_bill", str(bill)]) == 0
    out = capsys.readouterr().out
    assert "Type: vendor_bill." in out and "Model: gpt-6-luna." in out
    argv = runner.runs[0]["argv"]
    assert "read-only" in argv and "shell_tool" in argv and 'approval_policy="never"' in argv


@pytest.mark.parametrize("status", [FOUND_NOT_SIGNED_IN, NOT_FOUND])
def test_not_signed_in_or_not_found_stops_before_any_read(tmp_path, monkeypatch, capsys, status):
    here(monkeypatch, status)
    runner = codex_reader(monkeypatch)
    bill = tmp_path / "made_up.pdf"
    bill.write_bytes(b"%PDF-1.4 made up")
    assert ai_smoke_read.main(["--test-data-only", "--provider", "codex-local", "--model", "m-1", str(bill)]) == 2
    folder, out = batch_folder(tmp_path), tmp_path / "out"
    assert ai_smoke_read.main(["--test-data-only", "--provider", "codex-local", "--model", "m-1", "--batch",
                               str(folder), "--out", str(out)]) == 2
    assert capsys.readouterr().out.count(f"Codex on this computer: {status}. Nothing was sent.") == 2
    assert runner.runs == [] and not out.exists()


def test_batch_reads_with_codex_and_names_the_model(tmp_path, monkeypatch, capsys):
    here(monkeypatch, FOUND_SIGNED_IN)
    runner = codex_reader(monkeypatch, (0, events(GOOD)))
    folder, out = batch_folder(tmp_path), tmp_path / "out"
    for name in ("statement_03_card.pdf", "w9_lincoln.png", "ticket_03_ready_mix.jpg"):
        (folder / name).unlink()
    assert ai_smoke_read.main(["--test-data-only", "--provider", "codex-local", "--model", "gpt-6-luna", "--batch",
                               str(folder), "--out", str(out)]) == 0
    with open(out / "summary.csv", encoding="utf-8", newline="") as handle:
        rows = {r["file"]: r for r in csv.DictReader(handle)}
    assert (rows["bill_01_clean.pdf"]["outcome"], rows["bill_01_clean.pdf"]["model"]) == ("read", "gpt-6-luna")
    assert len(runner.runs) == 1


@pytest.mark.parametrize("extra", [["--list-models"], ["--set-key"], ["--delete-key"], ["--show-schema"],
                                   ["--probe-schema", "--type", "vendor_bill", "--model", "m"],
                                   ["--categorize", "SHELL OIL"]])
def test_options_that_need_a_key_or_an_api_are_not_available(monkeypatch, capsys, extra):
    seen = here(monkeypatch, FOUND_SIGNED_IN)
    assert ai_smoke_read.main(["--test-data-only", "--provider", "codex-local", *extra]) == 2
    assert "Not available for codex-local" in capsys.readouterr().out and seen == []
