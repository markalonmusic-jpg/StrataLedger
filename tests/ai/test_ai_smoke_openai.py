"""Build prompt 10, Part D: the smoke tool with --provider openai for every option, the model column in --batch's
summary.csv, and --fallback-model. No network, no key prompt, no credential store: every transport is a fake."""
import csv
import getpass
import json

import pytest

from modules.ai import fields as F
from modules.ai import statement_fields as SF
from modules.ai.ai_key import FakeKeyStore
from modules.ai.https import DECLINED, wrap
from modules.ai.provider import FakeProvider, ProviderError
from modules.ai.providers import reader_for
from tests.ai.test_ai_openai import BILL, answer, wrapped
from tests.ai.test_ai_smoke_tool import nothing_may_happen  # noqa: F401  (fixture)
from tests.ai.test_ai_test_set_fixes import STATEMENT_HEADER, NO_LINES, batch_folder, bill_fields, reply, v
from tools import ai_smoke_read

SECRET = "sk-proj-FAKE-test-key-0000-WXYZ"


class Wire:
    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def __call__(self, method, url, headers, body, timeout):
        self.calls.append((method, url))
        return self.replies.pop(0)


def openai_tool(monkeypatch, *replies, stored=SECRET):
    """The tool with the real OpenAI adapter over a fake wire; returns (wire, the key refs opened)."""
    wire, refs = Wire(*replies), []
    monkeypatch.setattr(ai_smoke_read, "AiKeyStore", lambda credentials, ref: refs.append(ref) or FakeKeyStore(stored))
    monkeypatch.setattr(ai_smoke_read, "reader_for",
                        lambda p, m, s, **kw: reader_for(p, m, s, transport=wire, **kw))
    return wire, refs


# --- Every option with --provider openai ---------------------------------------------------------------------------------

@pytest.mark.parametrize("doc_type", [None, "vendor_bill", "delivery_ticket", "vendor_intake", "bank_statement"])
def test_show_schema_for_openai_is_the_schema_in_text_format_and_sends_nothing(nothing_may_happen, capsys, doc_type):
    argv = ["--show-schema", "--provider", "openai"] + (["--type", doc_type] if doc_type else [])
    assert ai_smoke_read.main(argv) == 0
    printed = json.loads(capsys.readouterr().out)
    if doc_type == "bank_statement":
        assert printed == {"header_call": wrap(SF.header_schema()), "lines_call": wrap(SF.lines_schema())}
    else:
        assert printed == wrap(F.reply_schema(doc_type))


def test_list_models_uses_the_openai_key_and_the_models_endpoint(monkeypatch, capsys):
    wire, refs = openai_tool(monkeypatch, (200, json.dumps({"data": [{"id": "gpt-made-up-1"},
                                                                    {"id": "gpt-made-up-2"}]}).encode()))
    assert ai_smoke_read.main(["--test-data-only", "--provider", "openai", "--list-models"]) == 0
    out = capsys.readouterr().out
    assert out.split() == ["gpt-made-up-1", "gpt-made-up-2"] and SECRET not in out
    assert refs == ["smoke-test.openai"] and wire.calls == [("GET", "https://api.openai.com/v1/models")]


def test_a_single_file_is_read_with_openai(tmp_path, monkeypatch, capsys):
    wire, refs = openai_tool(monkeypatch, answer(wrapped(BILL)))
    bill = tmp_path / "made_up.pdf"
    bill.write_bytes(b"%PDF-1.4 made up")
    assert ai_smoke_read.main(["--test-data-only", "--provider", "openai", "--model", "m-1", str(bill)]) == 0
    out = capsys.readouterr().out
    assert "Type: vendor_bill." in out and "Model: m-1." in out and SECRET not in out
    assert refs == ["smoke-test.openai"] and wire.calls == [("POST", "https://api.openai.com/v1/responses")]


def test_a_4xx_prints_openais_error_type_and_message_with_the_key_taken_out(tmp_path, monkeypatch, capsys):
    body = {"error": {"message": f"Incorrect API key provided: {SECRET}.", "type": "invalid_request_error",
                      "param": None, "code": "invalid_api_key"}}
    openai_tool(monkeypatch, (401, json.dumps(body).encode()))
    bill = tmp_path / "made_up.png"
    bill.write_bytes(b"made-up picture")
    assert ai_smoke_read.main(["--test-data-only", "--provider", "openai", "--model", "m-1", str(bill)]) == 1
    out = capsys.readouterr().out
    assert "Provider error type: invalid_request_error" in out and "HTTP status 401." in out
    assert SECRET not in out and "[key removed]" in out and "--schema-style" not in out


def test_the_probe_works_for_openai(monkeypatch, capsys):
    refused = (400, json.dumps({"error": {"message": "Invalid schema.", "type": "invalid_request_error",
                                          "code": "invalid_json_schema"}}).encode())
    wire, _ = openai_tool(monkeypatch, refused, (200, b"{}"), (200, b"{}"), (200, b"{}"), (200, b"{}"))
    assert ai_smoke_read.main(["--test-data-only", "--provider", "openai", "--probe-schema", "--model", "m-1",
                               "--type", "vendor_bill"]) == 0
    out = capsys.readouterr().out
    assert out.count("Candidate ") == 5 and out.count("  accepted") == 4 and out.count("  refused") == 1
    assert {call[1] for call in wire.calls} == {"https://api.openai.com/v1/responses"}


def test_set_key_and_delete_key_touch_only_the_openai_entry(monkeypatch, capsys):
    stores = {}

    class Store(FakeKeyStore):
        def delete(self):
            self.deleted = True
            return True

    def open_store(credentials, ref):
        stores[ref] = stores.get(ref) or Store(None)
        return stores[ref]
    monkeypatch.setattr(ai_smoke_read, "AiKeyStore", open_store)
    monkeypatch.setattr(getpass, "getpass", lambda prompt: SECRET)
    wire = Wire((200, json.dumps({"data": []}).encode()))
    monkeypatch.setattr(ai_smoke_read, "reader_for", lambda p, m, s, **kw: reader_for(p, m, s, transport=wire, **kw))
    assert ai_smoke_read.main(["--test-data-only", "--provider", "openai", "--set-key", "--list-models"]) == 0
    assert ai_smoke_read.main(["--provider", "openai", "--delete-key"]) == 0
    out = capsys.readouterr().out
    assert list(stores) == ["smoke-test.openai"] and stores["smoke-test.openai"].deleted
    assert "Saved. The key ends in" in out and "Key removed." in out and SECRET not in out


def test_a_statement_is_read_with_openai(tmp_path, monkeypatch, capsys):
    wire, _ = openai_tool(monkeypatch, answer(wrapped(json.loads(STATEMENT_HEADER))),
                          answer(wrapped(json.loads(NO_LINES))))
    pdf = tmp_path / "made_up.pdf"
    pdf.write_bytes(b"%PDF-1.4 made up")
    code = ai_smoke_read.main(["--test-data-only", "--provider", "openai", "--model", "m-1", "--type",
                               "bank_statement", "--account-last4", "9031", str(pdf)])
    out = capsys.readouterr().out
    assert code == 0 and "Ties out: yes." in out and len(wire.calls) == 2


# --- --fallback-model, and the model column ----------------------------------------------------------------------------

def run_batch(tmp_path, monkeypatch, readers, extra=()):
    """`readers` maps a model id to the fake reader the tool gets for it."""
    built = []
    monkeypatch.setattr(ai_smoke_read, "AiKeyStore", lambda credentials, ref: FakeKeyStore("k-1"))
    monkeypatch.setattr(ai_smoke_read, "_reader", lambda args, store, model: built.append(model) or readers[model])
    folder, out = batch_folder(tmp_path), tmp_path / "out"
    for name in ("statement_03_card.pdf", "w9_lincoln.png", "ticket_03_ready_mix.jpg"):
        (folder / name).unlink()
    code = ai_smoke_read.main(["--test-data-only", "--provider", "openai", "--model", "cheap-1", "--batch",
                               str(folder), "--out", str(out), *extra])
    with open(out / "summary.csv", encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    return code, out, rows, built


def test_summary_csv_has_a_model_column(tmp_path, monkeypatch, capsys):
    code, _, rows, _ = run_batch(tmp_path, monkeypatch, {"cheap-1": FakeProvider([reply()])})
    assert code == 0 and list(rows[0]) == ["file", "type", "outcome", "label", "attempts", "calls", "model",
                                           "tokens in", "tokens out", "first reason"]
    by_file = {r["file"]: r for r in rows}
    assert by_file["bill_01_clean.pdf"]["model"] == "cheap-1" and by_file["notes_misc.pdf"]["model"] == ""


def test_a_refused_read_is_tried_once_on_the_fallback_model_and_the_row_names_it(tmp_path, monkeypatch, capsys):
    cheap, strong = FakeProvider(["not json", "not json"]), FakeProvider([reply()])
    code, out, rows, built = run_batch(tmp_path, monkeypatch, {"cheap-1": cheap, "strong-1": strong},
                                       ["--fallback-model", "strong-1"])
    bill = {r["file"]: r for r in rows}["bill_01_clean.pdf"]
    assert (bill["outcome"], bill["model"], bill["calls"]) == ("read", "strong-1", "3")
    assert int(bill["tokens in"]) == 3000 and len(cheap.calls) == 2 and len(strong.calls) == 1
    text = (out / "bill_01_clean.txt").read_text(encoding="utf-8")
    assert "Not read (not_json)" in text and "Trying the fallback model strong-1." in text and "Model: strong-1." in text


@pytest.mark.parametrize("first", [[ProviderError(DECLINED)], ["not json", "not json"]])
def test_without_fallback_model_a_refused_read_is_not_tried_again(tmp_path, monkeypatch, capsys, first):
    cheap = FakeProvider(list(first))
    _, _, rows, built = run_batch(tmp_path, monkeypatch, {"cheap-1": cheap})
    bill = {r["file"]: r for r in rows}["bill_01_clean.pdf"]
    assert bill["outcome"].startswith("failed") and bill["model"] == "cheap-1" and set(built) == {"cheap-1"}


@pytest.mark.parametrize("first, falls_back", [
    ([reply(fields=bill_fields(bill_date=v("2026-12-11", "11/12/2026")))], False),     # "Check this": a good read
    ([ProviderError("Busy.", status=429)], False), ([ProviderError("x", status=503)], False),
    ([ProviderError(DECLINED)], True)])
def test_only_a_refused_read_falls_back(tmp_path, monkeypatch, capsys, first, falls_back):
    cheap, strong = FakeProvider(list(first)), FakeProvider([reply()])
    _, _, rows, _ = run_batch(tmp_path, monkeypatch, {"cheap-1": cheap, "strong-1": strong},
                              ["--fallback-model", "strong-1"])
    bill = {r["file"]: r for r in rows}["bill_01_clean.pdf"]
    assert (len(strong.calls) == 1) is falls_back
    assert bill["model"] == ("strong-1" if falls_back else "cheap-1")


def test_a_single_file_falls_back_too(tmp_path, monkeypatch, capsys):
    readers = {"cheap-1": FakeProvider([ProviderError(DECLINED)]), "strong-1": FakeProvider([reply()])}
    monkeypatch.setattr(ai_smoke_read, "AiKeyStore", lambda credentials, ref: FakeKeyStore("k-1"))
    monkeypatch.setattr(ai_smoke_read, "_reader", lambda args, store, model: readers[model])
    bill = tmp_path / "made_up.pdf"
    bill.write_bytes(b"%PDF-1.4 made up")
    assert ai_smoke_read.main(["--test-data-only", "--provider", "openai", "--model", "cheap-1", "--fallback-model",
                               "strong-1", str(bill)]) == 0
    assert "Model: strong-1." in capsys.readouterr().out
