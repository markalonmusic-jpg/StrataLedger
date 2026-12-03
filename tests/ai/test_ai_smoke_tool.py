"""The hand-run smoke tool refuses to send without --test-data-only. Only the refusal path runs here: no key prompt,
no credential store, no network."""
import getpass
import io
import json
import socket
import urllib.error

import pytest

from modules import platform_support
from modules.ai import fields as F
from modules.ai import https
from modules.ai import statement_fields as SF
from modules.ai.claude import claude_reply_schema
from modules.ai.https import wrap
from modules.ai.provider import ProviderError
from tools import ai_smoke_read


@pytest.fixture
def nothing_may_happen(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("the smoke tool reached for a key, the credential store or the network")
    monkeypatch.setattr(getpass, "getpass", forbidden)
    monkeypatch.setattr(platform_support, "credential_read", forbidden)
    monkeypatch.setattr(platform_support, "credential_write", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(socket.socket, "connect", forbidden)


@pytest.mark.parametrize("argv", [["bill.pdf", "--model", "m"], ["--list-models"], []])
def test_without_test_data_only_nothing_is_sent(nothing_may_happen, capsys, argv):
    assert ai_smoke_read.main(argv) == 2
    assert "Nothing was sent" in capsys.readouterr().out


def test_the_tool_builds_in_no_model_and_prints_no_key():
    source = (ai_smoke_read.ROOT / "tools" / "ai_smoke_read.py").read_text(encoding="utf-8")
    assert "gemini-" not in source.lower()
    assert "print(key" not in source and "{key}" not in source


def test_each_provider_uses_its_own_stored_key_and_reader(tmp_path, monkeypatch, capsys):
    """--provider claude reads the "<secret-ref>.claude" key and builds a ClaudeReader; nothing reaches the network."""
    from modules.ai import claude as C
    from modules.ai.ai_key import FakeKeyStore
    refs, built = [], []
    monkeypatch.setattr(ai_smoke_read, "AiKeyStore", lambda credentials, ref: refs.append(ref) or FakeKeyStore("k-1"))

    def fake_reader_for(provider, model, store, **options):
        built.append((provider, model, sorted(options)))
        return C.ClaudeReader(model, store, transport=lambda *a: (401, b""))
    monkeypatch.setattr(ai_smoke_read, "reader_for", fake_reader_for)
    bill = tmp_path / "made_up.pdf"
    bill.write_bytes(b"%PDF made up")
    assert ai_smoke_read.main(["--test-data-only", "--provider", "claude", "--model", "m-1", str(bill)]) == 1
    assert refs == ["smoke-test.claude"] and built == [("claude", "m-1", [])]
    assert "HTTP status 401" in capsys.readouterr().out
    ai_smoke_read.main(["--test-data-only", "--model", "m-1", str(bill)])
    assert refs[-1] == "smoke-test.gemini" and built[-1] == ("gemini", "m-1", ["schema_style"])


# --- The provider's own error text, and --show-schema ---------------------------------------------------------------

SECRET = "sk-ant-FAKE-test-key-0000-WXYZ"
ANTHROPIC_400 = {"type": "error", "error": {"type": "invalid_request_error",
                                            "message": "output_config.format.schema: made-up reason"}}
GOOGLE_400 = [{"error": {"code": 400, "status": "INVALID_ARGUMENT", "message": "made-up reason", "details": ["DETAIL"]}}]


def run_tool(tmp_path, monkeypatch, capsys, body, *, status=400, provider="claude", extra=()):
    """The tool with a real adapter whose transport answers `status` and `body`; returns what was printed."""
    from modules.ai.ai_key import FakeKeyStore
    from modules.ai.providers import reader_for
    raw = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
    monkeypatch.setattr(ai_smoke_read, "AiKeyStore", lambda credentials, ref: FakeKeyStore(SECRET))
    monkeypatch.setattr(ai_smoke_read, "reader_for",
                        lambda p, m, s, **kw: reader_for(p, m, s, transport=lambda *a: (status, raw), **kw))
    path = tmp_path / "made_up.png"
    path.write_bytes(b"FILE-BYTES")
    code = ai_smoke_read.main(["--test-data-only", "--provider", provider, *(extra or ("--model", "m-1", str(path)))])
    assert code == 1
    return capsys.readouterr().out


@pytest.mark.parametrize("provider, body, kind", [("claude", ANTHROPIC_400, "invalid_request_error"),
                                                  ("gemini", GOOGLE_400, "INVALID_ARGUMENT"),
                                                  ("gemini", GOOGLE_400[0], "INVALID_ARGUMENT")])
@pytest.mark.parametrize("extra", [(), ("--type", "bank_statement", "--model", "m-1", "PDF")])
def test_a_4xx_prints_the_providers_error_type_and_message(tmp_path, monkeypatch, capsys, provider, body, kind, extra):
    pdf = tmp_path / "s.pdf"
    pdf.write_bytes(b"FILE-BYTES")
    out = run_tool(tmp_path, monkeypatch, capsys, body, provider=provider,
                   extra=tuple(str(pdf) if a == "PDF" else a for a in extra))
    assert f"Provider error type: {kind}" in out and "made-up reason" in out and "HTTP status 400." in out
    for leak in (SECRET, "Bearer", "DETAIL", "FILE-BYTES", "RklMRS1CWVRFUw", "x-goog-api-key", "https://"):
        assert leak not in out


def test_the_stored_key_is_removed_wherever_it_stands(tmp_path, monkeypatch, capsys):
    split = SECRET[:9] + "\u200b" + SECRET[9:]
    out = run_tool(tmp_path, monkeypatch, capsys, {"error": {"type": f"x {SECRET}", "message":
                   f"{SECRET} then {split} and {'y' * 3000} {SECRET}"}}, status=401)
    assert SECRET not in out and split not in out and out.count("[key removed]") == 3
    assert len(out) < 3000


def test_a_key_across_the_length_limit_does_not_show_its_start(tmp_path, monkeypatch, capsys):
    out = run_tool(tmp_path, monkeypatch, capsys, {"error": {"message": "y" * (ai_smoke_read.MAX_ERROR_TEXT - 12) + SECRET}})
    assert SECRET[:8] not in out


def test_terminal_control_characters_are_not_printed(tmp_path, monkeypatch, capsys):
    out = run_tool(tmp_path, monkeypatch, capsys, {"error": {"message": "a\x1b[31m red\nnext \u202e"}})
    assert "\x1b" not in out and "\u202e" not in out and "a[31m red next" in out


@pytest.mark.parametrize("body", [b"", b"not json SECRET-PAGE", b"[]", b'{"error": "SECRET-PAGE"}', b'{"error": {}}',
                                  b'{"error": {"message": 5}}', b"\xff\xfe"])
def test_a_reply_with_no_error_message_says_so(tmp_path, monkeypatch, capsys, body):
    out = run_tool(tmp_path, monkeypatch, capsys, body)
    assert "gave no error message" in out and "SECRET-PAGE" not in out and "HTTP status 400." in out


def test_a_5xx_prints_no_reply_text(tmp_path, monkeypatch, capsys):
    out = run_tool(tmp_path, monkeypatch, capsys, ANTHROPIC_400, status=500)
    assert "made-up reason" not in out and "HTTP status 500." in out


@pytest.mark.parametrize("status", [401, 503])
@pytest.mark.parametrize("provider", ["claude", "gemini"])
def test_a_failed_list_models_prints_the_status(tmp_path, monkeypatch, capsys, provider, status):
    out = run_tool(tmp_path, monkeypatch, capsys, ANTHROPIC_400, status=status, provider=provider,
                   extra=("--list-models",))
    assert "Could not list models" in out and f"HTTP status {status}." in out and SECRET not in out
    assert ("made-up reason" in out) is (status == 401)


class FakeOpener:
    def __init__(self, error):
        self.error = error

    def open(self, request, timeout):
        raise self.error


@pytest.mark.parametrize("status, expected", [(400, b"why"), (302, b""), (500, b"")])
def test_the_tools_transport_keeps_only_a_4xx_body(monkeypatch, status, expected):
    error = urllib.error.HTTPError("https://x.invalid", status, "m", {}, io.BytesIO(b"why"))
    monkeypatch.setattr(https, "_OPENER", FakeOpener(error))
    assert ai_smoke_read._body_keeping_transport("GET", "https://x.invalid", {}, None, 1) == (status, expected)


@pytest.mark.parametrize("error, sentence", [(TimeoutError(), https.TIMED_OUT), (OSError(), https.OFFLINE),
                                             (urllib.error.URLError(TimeoutError()), https.TIMED_OUT),
                                             (urllib.error.URLError("no route"), https.OFFLINE)])
def test_the_tools_transport_fails_with_the_fixed_sentences(monkeypatch, error, sentence):
    monkeypatch.setattr(https, "_OPENER", FakeOpener(error))
    with pytest.raises(ProviderError) as caught:
        ai_smoke_read._body_keeping_transport("GET", "https://x.invalid", {}, None, 1)
    assert str(caught.value) == sentence and caught.value.status is None


def test_the_real_adapters_get_the_body_keeping_transport_and_the_app_does_not(monkeypatch):
    from modules.ai.ai_key import FakeKeyStore
    error = urllib.error.HTTPError("https://x.invalid", 400, "m", {}, io.BytesIO(b"why"))
    monkeypatch.setattr(https, "_OPENER", FakeOpener(error))
    reader = ai_smoke_read._reader(ai_smoke_read._arguments(["--provider", "claude"]), FakeKeyStore(SECRET), "m-1")
    assert reader._transport("GET", "https://x.invalid", {}, None, 1) == (400, b"why")
    assert https.https_transport("GET", "https://x.invalid", {}, None, 1) == (400, b"")


@pytest.mark.parametrize("provider", ["claude", "gemini"])
@pytest.mark.parametrize("doc_type", [None, "vendor_bill", "delivery_ticket", "vendor_intake", "bank_statement"])
def test_show_schema_prints_the_schema_that_would_be_sent_and_sends_nothing(nothing_may_happen, capsys, provider,
                                                                            doc_type):
    argv = ["--show-schema", "--provider", provider] + (["--type", doc_type] if doc_type else [])
    assert ai_smoke_read.main(argv) == 0
    printed = json.loads(capsys.readouterr().out)
    build = claude_reply_schema if provider == "claude" else wrap
    if doc_type == "bank_statement":
        expected = {"header_call": build(SF.header_schema()), "lines_call": build(SF.lines_schema())}
    else:
        expected = build(F.reply_schema(doc_type))
    assert printed == expected


@pytest.mark.parametrize("style", ["responseJsonSchema", "responseFormat"])
def test_show_schema_is_the_same_in_both_gemini_layouts(nothing_may_happen, capsys, style):
    assert ai_smoke_read.main(["--show-schema", "--type", "vendor_bill", "--schema-style", style]) == 0
    assert json.loads(capsys.readouterr().out) == wrap(F.reply_schema("vendor_bill"))


@pytest.mark.parametrize("provider, shown", [("claude", False), ("gemini", True)])
def test_the_schema_style_hint_is_only_for_gemini(tmp_path, monkeypatch, capsys, provider, shown):
    out = run_tool(tmp_path, monkeypatch, capsys, ANTHROPIC_400, provider=provider)
    assert ("--schema-style" in out) is shown and "HTTP status 400." in out


@pytest.mark.parametrize("statement", [False, True])
@pytest.mark.parametrize("status", [400, 401, 429, 500])
def test_a_refusal_does_not_say_the_provider_did_not_answer(tmp_path, monkeypatch, capsys, status, statement):
    pdf = tmp_path / "s.pdf"
    pdf.write_bytes(b"FILE-BYTES")
    extra = ("--type", "bank_statement", "--model", "m-1", str(pdf)) if statement else ()
    out = run_tool(tmp_path, monkeypatch, capsys, ANTHROPIC_400, status=status, extra=extra)
    assert "did not answer" not in out and "Not read" in out


@pytest.mark.parametrize("detail, sentence, shown", [
    ("the provider did not answer", https.TIMED_OUT, True), ("the provider did not answer", https.OFFLINE, True),
    ("the provider did not answer", https.DECLINED, False), ("the provider did not answer", https.REFUSED, False),
    ("reply.type: is not an allowed type", "x", True), ("", https.TIMED_OUT, False)])
def test_which_detail_is_printed(detail, sentence, shown):
    assert ai_smoke_read._worth_printing(detail, sentence) is shown


def test_a_grammar_refusal_is_printed_and_then_retried_once(tmp_path, monkeypatch, capsys):
    out = run_tool(tmp_path, monkeypatch, capsys, {"error": {"type": "invalid_request_error", "message":
                   "The compiled grammar is too large"}}, extra=())
    assert out.count("Provider error message: The compiled grammar is too large") == 2
