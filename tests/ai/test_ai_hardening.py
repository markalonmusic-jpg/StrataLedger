"""Build prompt 3: adapter hardening and truthful failures. Each test failed on commit 1a814ec."""
import http.server
import json
import threading
import urllib.error
from dataclasses import replace
from pathlib import Path

import pytest

from modules.ai import fields as F
from modules.ai import gemini as G
from modules.ai import https as H
from modules.ai import read_file as RF
from modules.ai import validator as V
from modules.ai.ai_key import FakeKeyStore
from modules.ai.provider import FakeProvider, ProviderError
from modules.ai.reader import read_document
from tests.ai.test_ai_gate import setup  # noqa: F401  (fixture)
from tests.authz_world import world  # noqa: F401  (fixture)

FIXTURES = Path(__file__).resolve().parent / "provider_fixtures"
KEY = "AIzaFAKE-test-key-0000-XYZW"
PDF = b"%PDF-1.4 made up"


class Recorder:
    def __init__(self, *answers):
        self.answers, self.requests = list(answers), []

    def __call__(self, method, url, headers, body, timeout):
        self.requests.append({"url": url, "headers": headers, "body": body})
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def adapter(transport=None, **kw):
    return G.GeminiReader("model-under-test", FakeKeyStore(KEY), transport=transport or Recorder(), **kw)


# --- 1. No redirects -----------------------------------------------------------------------------------------

class _Server(http.server.BaseHTTPRequestHandler):
    seen = []

    def do_POST(self):
        _Server.seen.append((self.path, self.headers.get("x-goog-api-key")))
        self.rfile.read(int(self.headers.get("Content-Length") or 0))    # unread, Windows may abort the connection
        if self.path == "/start":
            self.send_response(302)
            self.send_header("Location", "/elsewhere")
            self.end_headers()
        else:
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"{}")

    do_GET = do_POST

    def log_message(self, *args):
        pass


@pytest.fixture
def local_server():
    _Server.seen = []
    server = http.server.HTTPServer(("127.0.0.1", 0), _Server)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def test_the_transport_never_follows_a_redirect_so_the_key_goes_nowhere_else(local_server):
    status, _ = H.https_transport("POST", local_server + "/start", {"x-goog-api-key": KEY}, b"{}", 5)
    assert status == 302
    assert _Server.seen == [("/start", KEY)]                      # /elsewhere was never asked, the key never sent


def test_a_redirect_answer_is_the_refused_sentence():
    with pytest.raises(ProviderError) as caught:
        adapter(Recorder((302, b""))).read_document(F.reply_schema(), PDF, "application/pdf", None)
    assert str(caught.value) == G.REFUSED and caught.value.status == 302


# --- 2. HTTPS only -------------------------------------------------------------------------------------------

@pytest.mark.parametrize("base", ["http://generativelanguage.googleapis.com/v1beta", "ftp://x", "file:///c:/x",
                                  "generativelanguage.googleapis.com/v1beta", "", "HTTP://x"])
def test_the_base_url_must_be_https(base):
    with pytest.raises(ValueError):
        G.GeminiReader("model-under-test", FakeKeyStore(KEY), base_url=base)


# --- 3. Model id characters ----------------------------------------------------------------------------------

@pytest.mark.parametrize("model", ["model a", "model?key=x", "model#x", "model%2F..", "models/", "mödel", "..",
                                   "model:generateContent", "-model"])
def test_a_model_id_is_letters_digits_dot_dash_underscore(model):
    with pytest.raises(ValueError):
        G.GeminiReader(model, FakeKeyStore(KEY))


def test_good_model_ids_pass():
    for model in ("model-a", "models/model_b.1", "Model-2.5-Flash"):
        G.GeminiReader(model, FakeKeyStore(KEY), transport=Recorder())


def test_list_models_drops_names_with_other_characters():
    page = {"models": [{"name": "models/good-1.0", "supportedGenerationMethods": ["generateContent"]},
                       {"name": "models/bad name", "supportedGenerationMethods": ["generateContent"]},
                       {"name": "models/bad?x=1", "supportedGenerationMethods": ["generateContent"]}]}
    assert adapter(Recorder((200, json.dumps(page).encode()))).list_models() == ["good-1.0"]


# --- 4. Timeouts ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("raised", [urllib.error.URLError(TimeoutError("timed out")),
                                    urllib.error.URLError(OSError("timed out")), TimeoutError()])
def test_a_timeout_wrapped_in_a_url_error_is_did_not_answer_in_time(monkeypatch, raised):
    def opener_open(*args, **kwargs):
        raise raised
    monkeypatch.setattr(H._OPENER, "open", opener_open)
    with pytest.raises(ProviderError) as caught:
        H.https_transport("POST", "https://example.invalid/x", {}, b"{}", 5)
    assert str(caught.value) == G.TIMED_OUT and caught.value.status is None


def test_an_unreachable_host_is_still_could_not_reach(monkeypatch):
    def opener_open(*args, **kwargs):
        raise urllib.error.URLError(OSError("getaddrinfo failed"))
    monkeypatch.setattr(H._OPENER, "open", opener_open)
    with pytest.raises(ProviderError, match="Could not reach"):
        H.https_transport("POST", "https://example.invalid/x", {}, b"{}", 5)


# --- 5. Failures tell the truth ------------------------------------------------------------------------------

@pytest.mark.parametrize("status, sentence", [(400, G.REFUSED), (401, G.KEY_REFUSED), (429, G.BUSY),
                                              (503, G.PROVIDER_FAULT)])
def test_provider_error_carries_the_status_and_nothing_else(status, sentence):
    with pytest.raises(ProviderError) as caught:
        adapter(Recorder((status, b'{"error": "AIzaFAKE..."}'))).read_document(F.reply_schema(), PDF, "x/y", None)
    error = caught.value
    assert error.status == status and str(error) == sentence and error.args == (sentence,)
    assert set(vars(error)) == {"status"}


def test_the_reader_keeps_the_providers_sentence_and_status():
    outcome = read_document(adapter(Recorder((401, b""))), PDF, "application/pdf", today="2026-12-01")
    failure = outcome.result
    assert failure.kind == V.PROVIDER and failure.message == G.KEY_REFUSED and failure.status == 401
    offline = read_document(adapter(Recorder(ProviderError(G.OFFLINE))), PDF, "application/pdf", today="2026-12-01")
    assert offline.result.message == G.OFFLINE and offline.result.status is None


def test_a_refused_key_a_rejected_schema_and_no_internet_read_differently():
    messages = {read_document(adapter(Recorder(answer)), PDF, "x/y", today="2026-12-01").result.message
                for answer in ((401, b""), (400, b""), ProviderError(G.OFFLINE))}
    assert len(messages) == 3


def test_the_usage_row_names_the_status(setup):  # noqa: F811
    _, context, ports = setup
    reader = G.GeminiReader("model-under-test", ports.key, transport=Recorder((403, b"")))
    result = RF.read_file(context, ports, reader, ports.key, PDF, "application/pdf", None)
    assert result.outcome.result.message == G.KEY_REFUSED
    assert ports.usage.rows[-1].outcome == "failed: provider 403"
    RF.read_file(context, ports, FakeProvider([ProviderError(G.OFFLINE)]), ports.key, PDF, "application/pdf", None)
    assert ports.usage.rows[-1].outcome == "failed: provider"


# --- 6. Output limit and thinking (Google's pages; no system-instruction field is built) -----------------------

def test_the_output_limit_is_set_explicitly():
    transport = Recorder((200, (FIXTURES / "generate_content_reply.json").read_bytes()))
    adapter(transport).read_document(F.reply_schema(), PDF, "application/pdf", None)
    config = json.loads(transport.requests[0]["body"])["generationConfig"]
    assert config["maxOutputTokens"] == G.MAX_OUTPUT_TOKENS
    transport = Recorder((200, (FIXTURES / "generate_content_reply.json").read_bytes()))
    adapter(transport, max_output_tokens=2048).read_document(F.reply_schema(), PDF, "application/pdf", None)
    assert json.loads(transport.requests[0]["body"])["generationConfig"]["maxOutputTokens"] == 2048
    with pytest.raises(ValueError):
        adapter(max_output_tokens=0)


def test_a_reply_cut_at_the_limit_is_too_long_with_no_retry():
    transport = Recorder((200, (FIXTURES / "generate_content_max_tokens.json").read_bytes()),
                         (200, (FIXTURES / "generate_content_reply.json").read_bytes()))
    outcome = read_document(adapter(transport), PDF, "application/pdf", today="2026-12-01")
    assert outcome.result.message == "This file is too long to read in one go." == G.TOO_LONG
    assert outcome.attempts == 1 and len(transport.requests) == 1


def test_the_thinking_level_is_an_option_off_by_default():
    transport = Recorder((200, (FIXTURES / "generate_content_reply.json").read_bytes()),
                         (200, (FIXTURES / "generate_content_reply.json").read_bytes()))
    adapter(transport).read_document(F.reply_schema(), PDF, "application/pdf", None)
    assert "thinkingConfig" not in json.loads(transport.requests[0]["body"])["generationConfig"]
    reader = G.GeminiReader("model-under-test", FakeKeyStore(KEY), transport=transport, thinking_level="LOW")
    reader.read_document(F.reply_schema(), PDF, "application/pdf", None)
    config = json.loads(transport.requests[1]["body"])["generationConfig"]
    assert config["thinkingConfig"] == {"thinkingLevel": "LOW"}
    with pytest.raises(ValueError):
        adapter(thinking_level="none")


def test_the_instruction_goes_in_the_system_instruction_and_the_user_turn_holds_only_hint_and_file():
    """Build prompt 4, section 0 item 1: generateContent's request body lists a top-level `systemInstruction`
    (Content, "Developer set system instruction(s). Currently, text only.")."""
    transport = Recorder((200, (FIXTURES / "generate_content_reply.json").read_bytes()),
                         (200, (FIXTURES / "generate_content_reply.json").read_bytes()))
    adapter(transport).read_document(F.reply_schema("vendor_bill"), PDF, "application/pdf", "vendor_bill")
    body = json.loads(transport.requests[0]["body"])
    assert body["systemInstruction"] == {"parts": [{"text": G.READER_INSTRUCTIONS}]}
    parts = body["contents"][0]["parts"]
    assert len(parts) == 2 and "vendor bill" in parts[0]["text"] and "inlineData" in parts[1]
    assert G.READER_INSTRUCTIONS not in json.dumps(body["contents"])
    adapter(transport).read_document(F.reply_schema(), PDF, "application/pdf", None)
    assert [list(p) for p in json.loads(transport.requests[1]["body"])["contents"][0]["parts"]] == [["inlineData"]]


def test_every_request_turns_off_provider_logging():
    """Build prompt 4, section 0 item 2: `store` (boolean), "Configures the logging behavior for a given request.
    If set, it takes precedence over the project-level logging config." Sent false on every reader request."""
    for style in G.SCHEMA_STYLES:
        transport = Recorder((200, (FIXTURES / "generate_content_reply.json").read_bytes()))
        adapter(transport, schema_style=style).read_document(F.reply_schema(), PDF, "image/png", None)
        body = json.loads(transport.requests[0]["body"])
        assert body["store"] is False
        assert set(body) == {"systemInstruction", "contents", "generationConfig", "store"}


# --- 7. Smoke tool ---------------------------------------------------------------------------------------------

def test_the_smoke_tool_prints_the_sentence_the_status_and_the_400_hint(tmp_path, monkeypatch, capsys):
    from tools import ai_smoke_read as smoke
    bill = tmp_path / "made_up.pdf"
    bill.write_bytes(PDF)
    monkeypatch.setattr(smoke, "AiKeyStore", lambda credentials, ref: FakeKeyStore(KEY))

    def fake_reader(provider, model, store, **kw):
        return G.GeminiReader(model, store, transport=Recorder((400, b'{"error": "bad schema"}')), **kw)
    monkeypatch.setattr(smoke, "reader_for", fake_reader)
    assert smoke.main(["--test-data-only", "--model", "model-under-test", str(bill)]) == 1
    out = capsys.readouterr().out
    assert G.REFUSED in out and "HTTP status 400" in out
    assert "Try --schema-style responseFormat, or check the model id with --list-models." in out
    for leak in (KEY, "x-goog-api-key", "inlineData", "bad schema"):
        assert leak not in out


def test_the_smoke_tool_gives_no_hint_for_other_statuses(tmp_path, monkeypatch, capsys):
    from tools import ai_smoke_read as smoke
    bill = tmp_path / "made_up.pdf"
    bill.write_bytes(PDF)
    monkeypatch.setattr(smoke, "AiKeyStore", lambda credentials, ref: FakeKeyStore(KEY))
    monkeypatch.setattr(smoke, "reader_for", lambda provider, model, store, **kw: G.GeminiReader(
        model, store, transport=Recorder((401, b"")), **kw))
    smoke.main(["--test-data-only", "--model", "model-under-test", str(bill)])
    out = capsys.readouterr().out
    assert G.KEY_REFUSED in out and "HTTP status 401" in out and "--schema-style" not in out
