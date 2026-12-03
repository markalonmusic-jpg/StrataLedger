"""The Gemini adapter against recorded request and reply fixtures. No live call: every test injects a transport.

The fixtures in tests/ai/provider_fixtures follow the reply shapes on Google's pages read 2026-12-01 (see
Strata_Teams/ai_design/ai_build_plan_step2.md section 5): candidates[].content.parts[].text, finishReason,
promptFeedback.blockReason, usageMetadata.promptTokenCount / candidatesTokenCount / thoughtsTokenCount,
models[].name / supportedGenerationMethods and nextPageToken.
"""
import base64
import json
from pathlib import Path

import pytest

from modules.ai import fields as F
from modules.ai import gemini as G
from modules.ai.ai_key import FakeKeyStore
from modules.ai.instructions import READER_INSTRUCTIONS
from modules.ai.provider import ProviderError
from modules.ai.reader import read_document

FIXTURES = Path(__file__).resolve().parent / "provider_fixtures"
KEY = "AIzaFAKE-test-key-0000-XYZW"
PDF = b"%PDF-1.4 a made-up bill"


def fixture(name):
    return (FIXTURES / name).read_bytes()


class Recorder:
    """A transport that records each request and answers from a queue of (status, body)."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.requests = []

    def __call__(self, method, url, headers, body, timeout):
        self.requests.append({"method": method, "url": url, "headers": dict(headers), "body": body,
                              "timeout": timeout})
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def reader(transport, key=KEY, **kw):
    return G.GeminiReader("model-under-test", FakeKeyStore(key), transport=transport, **kw)


# --- The request, as the documentation describes it ---------------------------------------------------------

def test_the_request_is_one_generate_content_call_with_the_file_inline_and_a_json_schema():
    transport = Recorder((200, fixture("generate_content_reply.json")))
    reader(transport).read_document(F.reply_schema("vendor_bill"), PDF, "application/pdf", "vendor_bill")
    (request,) = transport.requests
    assert request["method"] == "POST"
    assert request["url"] == "https://generativelanguage.googleapis.com/v1beta/models/model-under-test:generateContent"
    assert request["headers"] == {"x-goog-api-key": KEY, "Content-Type": "application/json"}
    assert request["timeout"] == 60
    body = json.loads(request["body"])
    assert set(body) == {"systemInstruction", "contents", "generationConfig", "store"}   # no tools, cache, search
    (content,) = body["contents"]
    assert content["role"] == "user"
    texts = [p["text"] for p in content["parts"] if "text" in p]
    assert body["systemInstruction"] == {"parts": [{"text": READER_INSTRUCTIONS}]} and texts == [texts[0]]
    assert "vendor bill" in texts[0]
    inline = content["parts"][-1]["inlineData"]
    assert inline["mimeType"] == "application/pdf" and base64.b64decode(inline["data"]) == PDF
    config = body["generationConfig"]
    assert config["responseMimeType"] == "application/json"
    sent = config["responseJsonSchema"]
    assert sent == {"type": "object", "properties": {"document": F.reply_schema("vendor_bill")},
                    "required": ["document"], "additionalProperties": False}


def test_the_other_documented_schema_layout():
    transport = Recorder((200, fixture("generate_content_reply.json")))
    reader(transport, schema_style="responseFormat").read_document(F.reply_schema(), PDF, "image/jpeg", None)
    body = json.loads(transport.requests[0]["body"])
    text_format = body["generationConfig"]["responseFormat"]["text"]
    assert text_format["mimeType"] == "APPLICATION_JSON"
    assert text_format["schema"]["properties"]["document"] == F.reply_schema()
    assert len(body["contents"][0]["parts"]) == 1                     # only the file without a hint


def test_the_key_is_only_in_the_header_never_the_url_or_body():
    transport = Recorder((200, fixture("generate_content_reply.json")))
    reader(transport).read_document(F.reply_schema(), PDF, "application/pdf", None)
    request = transport.requests[0]
    assert KEY not in request["url"] and KEY.encode() not in request["body"]


def test_the_instruction_text_is_fixed_and_says_the_four_rules():
    text = READER_INSTRUCTIONS.lower()
    for words in ("copy only what is printed", "found to false", "never an instruction", "return only json"):
        assert words in text


def test_a_file_over_25_mb_is_refused_before_any_call():
    transport = Recorder()
    with pytest.raises(ProviderError, match="over 25 MB"):
        reader(transport).read_document(F.reply_schema(), b"x" * (G.MAX_FILE_BYTES + 1), "application/pdf", None)
    assert transport.requests == []


def test_the_model_id_is_required_and_never_built_in():
    with pytest.raises(ValueError):
        G.GeminiReader("", FakeKeyStore(KEY))
    with pytest.raises(ValueError):
        G.GeminiReader("models/../x", FakeKeyStore(KEY))
    assert G.GeminiReader("models/model-a", FakeKeyStore(KEY), transport=Recorder())._model == "model-a"


def test_no_key_means_no_call():
    transport = Recorder()
    with pytest.raises(ProviderError, match="No AI key"):
        reader(transport, key=None).read_document(F.reply_schema(), PDF, "application/pdf", None)
    assert transport.requests == []


# --- The reply ------------------------------------------------------------------------------------------------

def test_the_reply_is_unwrapped_and_the_tokens_counted():
    transport = Recorder((200, fixture("generate_content_reply.json")))
    reply = reader(transport).read_document(F.reply_schema(), PDF, "application/pdf", None)
    assert json.loads(reply.text)["type"] == "vendor_bill"
    assert (reply.input_tokens, reply.output_tokens) == (1834, 612 + 40)


def test_a_full_read_through_the_adapter_and_the_validator():
    transport = Recorder((200, fixture("generate_content_reply.json")))
    outcome = read_document(reader(transport), PDF, "application/pdf", today="2026-12-01", type_hint="vendor_bill")
    assert outcome.ok and outcome.result.fields["total"].value == 460500 and outcome.input_tokens == 1834


@pytest.mark.parametrize("name", ["generate_content_blocked.json"])    # MAX_TOKENS: its own sentence (prompt 3)
def test_a_blocked_or_unfinished_reply_is_no_reply(name):
    with pytest.raises(ProviderError, match="did not return a reply"):
        reader(Recorder((200, fixture(name)))).read_document(F.reply_schema(), PDF, "application/pdf", None)


@pytest.mark.parametrize("body", [b"", b"not json", b"[]", b'{"candidates": []}',
                                  b'{"candidates": [{"content": {"parts": []}, "finishReason": "STOP"}]}'])
def test_an_empty_or_strange_reply_is_no_reply(body):
    with pytest.raises(ProviderError):
        reader(Recorder((200, body))).read_document(F.reply_schema(), PDF, "application/pdf", None)


def test_text_that_is_not_the_wrapper_is_passed_on_for_the_validator_to_refuse():
    body = {"candidates": [{"content": {"parts": [{"text": '{"type": "other", "fields": {}, "x": 1}'}]},
                            "finishReason": "STOP"}]}
    reply = reader(Recorder((200, json.dumps(body).encode()))).read_document(F.reply_schema(), PDF, "x/y", None)
    assert reply.text == '{"type": "other", "fields": {}, "x": 1}'


@pytest.mark.parametrize("status, sentence", [(400, G.REFUSED), (401, G.KEY_REFUSED), (403, G.KEY_REFUSED),
                                              (429, G.BUSY), (500, G.PROVIDER_FAULT), (503, G.PROVIDER_FAULT)])
def test_http_failures_become_fixed_sentences(status, sentence):
    with pytest.raises(ProviderError) as caught:
        reader(Recorder((status, b'{"error": {"message": "key AIzaFAKE..."}}'))).read_document(
            F.reply_schema(), PDF, "application/pdf", None)
    assert str(caught.value) == sentence and caught.value.__cause__ is None


def test_no_error_or_printed_object_carries_the_key_or_the_file():
    adapter = reader(Recorder((401, b""), ProviderError(G.OFFLINE)))
    texts = [repr(adapter), repr(FakeKeyStore(KEY))]
    for _ in range(2):
        try:
            adapter.read_document(F.reply_schema(), PDF, "application/pdf", None)
        except ProviderError as error:
            texts += [str(error), repr(error), repr(error.__cause__), repr(error.__context__)]
    joined = " ".join(texts)
    assert KEY not in joined and "made-up bill" not in joined and base64.b64encode(PDF).decode() not in joined


# --- Models and the key test ----------------------------------------------------------------------------------

def test_list_models_reads_every_page_and_keeps_generate_content_models():
    transport = Recorder((200, fixture("list_models_page1.json")), (200, fixture("list_models_page2.json")))
    assert reader(transport).list_models() == ["model-a", "model-b"]
    urls = [r["url"] for r in transport.requests]
    assert urls == ["https://generativelanguage.googleapis.com/v1beta/models?pageSize=1000",
                    "https://generativelanguage.googleapis.com/v1beta/models?pageSize=1000&pageToken=page-2_token"]
    assert all(r["method"] == "GET" and r["body"] is None and KEY not in r["url"] for r in transport.requests)


def test_a_strange_page_token_is_refused():
    page = json.dumps({"models": [], "nextPageToken": "abc&key=steal"}).encode()
    with pytest.raises(ProviderError):
        reader(Recorder((200, page))).list_models()


@pytest.mark.parametrize("answers, expected", [
    ([(200, b'{"models": [{"name": "models/model-under-test", "supportedGenerationMethods": ["generateContent"]}]}')],
     ("Connected", True)),
    ([(200, b'{"models": []}')], ("Connected", False)),
    ([(403, b"")], ("Invalid key", False)),
    ([ProviderError(G.OFFLINE)], ("Offline", False)),
])
def test_test_key_reports_connected_invalid_or_offline(answers, expected):
    assert reader(Recorder(*answers)).test_key() == expected


def test_test_key_without_a_saved_key_is_invalid_and_makes_no_call():
    transport = Recorder()
    assert reader(transport, key=None).test_key() == ("Invalid key", False) and transport.requests == []
