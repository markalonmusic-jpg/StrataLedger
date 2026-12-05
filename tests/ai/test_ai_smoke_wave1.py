"""Build prompt 25, Part C: the smoke tool reads the four wave 1 types, one file or --batch, with --fake-books for the
made-up books the batch 2 expected sheets describe. The owner runs it; here every reply is a fake and nothing reaches
the network, a key or the credential store."""
import csv
import getpass
import json
import socket

import pytest

from modules import platform_support
from modules.ai.ai_key import FakeKeyStore
from modules.ai.provider import FakeProvider
from tests.ai import wave1_documents as D
from tools import ai_smoke_read as T

TYPES = {"waiver": "lien_waiver", "coi": "insurance_certificate", "payapp": "sub_pay_application",
         "vstmt": "vendor_statement"}


@pytest.fixture
def tool(monkeypatch):
    """The tool with a fake reader that answers each file with its made-up reply; records the hints it was given."""
    def forbidden(*args, **kwargs):
        raise AssertionError("the smoke tool reached for a key prompt, the credential store or the network")
    monkeypatch.setattr(getpass, "getpass", forbidden)
    monkeypatch.setattr(platform_support, "credential_read", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(T, "AiKeyStore", lambda credentials, ref: FakeKeyStore("k-1"))
    replies = []
    provider = FakeProvider(replies)
    monkeypatch.setattr(T, "reader_for", lambda p, m, s, **kw: provider)
    monkeypatch.setattr(T, "_today", lambda: D.TODAY)

    def answer(*names):
        provider._replies.extend(D.text(D.reply(D.DOCUMENTS[name][0], **D.DOCUMENTS[name][1])) for name in names)
        return provider
    return answer


def made_up(tmp_path, name):
    path = tmp_path / f"{name}.pdf"
    path.write_bytes(b"%PDF-1.4 made up")
    return path


@pytest.mark.parametrize("name", sorted(D.DOCUMENTS))
def test_one_file_with_fake_books_shows_the_expected_sheets_checks(tool, tmp_path, capsys, name):
    provider = tool(name)
    doc = D.DOCUMENTS[name][0]
    code = T.main(["--test-data-only", "--provider", "claude", "--model", "m-1", "--type", doc, "--fake-books",
                   str(made_up(tmp_path, name))])
    out = capsys.readouterr().out
    assert code == 0 and provider.calls[0].type_hint == doc
    expected = D.EXPECTED[name]
    assert ("All match" if not expected else f"{len(expected)} to check") in out
    assert "Books: made up (--fake-books)." in out


def test_the_statement_comparison_and_the_card_are_printed(tool, tmp_path, capsys):
    tool("vstmt_01_cascade_november", "waiver_01_conditional_progress")
    T.main(["--test-data-only", "--model", "m", "--type", "vendor_statement", "--fake-books",
            str(made_up(tmp_path, "vstmt_01_cascade_november"))])
    out = capsys.readouterr().out
    assert "On the statement, not in the books: INV-20440 987.60 (Open in New bill)" in out
    assert "Credits not applied: CM-1107 -125.00" in out and "Nothing was created." in out
    T.main(["--test-data-only", "--model", "m", "--type", "lien_waiver", "--fake-books",
            str(made_up(tmp_path, "waiver_01_conditional_progress"))])
    out = capsys.readouterr().out
    assert "Draft card: propose_waiver, for SD-104 (nothing is saved until the person clicks)." in out
    assert "Clears the pay-run hold: yes." in out


def test_without_fake_books_only_the_documents_own_checks_run(tool, tmp_path, capsys):
    tool("payapp_03_wrong_retainage_and_due")
    T.main(["--test-data-only", "--model", "m", "--type", "sub_pay_application",
            str(made_up(tmp_path, "payapp_03_wrong_retainage_and_due"))])
    out = capsys.readouterr().out
    assert "1 to check" in out and "Books:" not in out and "retainage differs" not in out.lower()


def test_fake_books_is_only_for_a_wave1_type(tool, tmp_path, capsys):
    assert T.main(["--test-data-only", "--model", "m", "--type", "vendor_bill", "--fake-books",
                   str(made_up(tmp_path, "bill_01"))]) == 2
    assert "--fake-books is for --type lien_waiver" in capsys.readouterr().out


def test_a_batch_reads_every_wave1_file_by_its_first_word(tool, tmp_path, capsys):
    folder, out_folder = tmp_path / "set", tmp_path / "out"
    folder.mkdir()
    names = sorted(D.DOCUMENTS)
    for name in names:
        made_up(folder, name)
    provider = tool(*names)
    assert T.main(["--test-data-only", "--model", "m", "--batch", str(folder), "--out", str(out_folder),
                   "--fake-books"]) == 0
    assert [c.type_hint for c in provider.calls] == [TYPES[n.split("_")[0]] for n in names]
    with open(out_folder / "summary.csv", encoding="utf-8") as handle:
        rows = {r["file"]: r for r in csv.DictReader(handle)}
    for name in names:
        expected = D.EXPECTED[name]
        assert rows[name + ".pdf"]["label"] == ("All match" if not expected else f"{len(expected)} to check"), name
    assert "Books: made up" in (out_folder / "vstmt_01_cascade_november.txt").read_text(encoding="utf-8")


def test_the_types_and_batch_words_name_the_wave1_readers():
    assert {"lien_waiver", "insurance_certificate", "sub_pay_application", "vendor_statement"} <= set(T.TYPES)
    assert all(T.BATCH_TYPES[word] == code for word, code in TYPES.items())


def test_show_schema_for_a_wave1_type_sends_nothing(capsys, monkeypatch):
    monkeypatch.setattr(socket, "create_connection", lambda *a, **k: (_ for _ in ()).throw(AssertionError()))
    assert T.main(["--provider", "claude", "--type", "lien_waiver", "--show-schema"]) == 0
    schema = json.loads(capsys.readouterr().out)
    assert "waiver_type" in schema["properties"]["document"]["properties"]["fields"]["properties"]
