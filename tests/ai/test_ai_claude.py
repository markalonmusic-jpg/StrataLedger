"""The Claude adapter against recorded request and reply fixtures (build prompt 4). No live call: every test injects a
transport. The fixtures follow the shapes on Anthropic's pages read 2026-12-01 (Strata_Teams/ai_design/
ai_build_plan_step2.md section 7): content[] blocks of type text (and thinking), stop_reason end_turn / max_tokens /
refusal with stop_details, usage.input_tokens / cache_*_input_tokens / output_tokens, the models list's data[] with
capabilities, has_more and last_id."""
import base64
import json
from pathlib import Path

import pytest

from modules.ai import claude as C
from modules.ai import fields as F
from modules.ai import https as H
from modules.ai.ai_key import FakeKeyStore
from modules.ai.instructions import READER_INSTRUCTIONS
from modules.ai.provider import ProviderError
from modules.ai.providers import PROVIDERS, key_ref, reader_for
from modules.ai.reader import read_document, summary_for

FIXTURES = Path(__file__).resolve().parent / "provider_fixtures"
KEY = "sk-ant-FAKE-test-key-0000-WXYZ"
PDF = b"%PDF-1.4 a made-up bill"
PNG = b"\x89PNG\r\n\x1a\n made-up ticket photo"


def fixture(name):
    return (FIXTURES / name).read_bytes()


class Recorder:
    def __init__(self, *answers):
        self.answers, self.requests = list(answers), []

    def __call__(self, method, url, headers, body, timeout):
        self.requests.append({"method": method, "url": url, "headers": dict(headers), "body": body,
                              "timeout": timeout})
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def reader(transport, key=KEY, **kw):
    return C.ClaudeReader("model-under-test", FakeKeyStore(key), transport=transport, **kw)


def _walk(schema):
    if isinstance(schema, dict):
        yield schema
        for value in schema.values():
            yield from _walk(value)
    elif isinstance(schema, list):
        for value in schema:
            yield from _walk(value)


# --- The request ------------------------------------------------------------------------------------------------

def test_a_pdf_is_one_messages_call_with_a_document_block_the_system_prompt_and_a_json_schema():
    transport = Recorder((200, fixture("claude_message_reply.json")))
    reader(transport).read_document(F.reply_schema("vendor_bill"), PDF, "application/pdf", "vendor_bill")
    (request,) = transport.requests
    assert request["method"] == "POST" and request["url"] == "https://api.anthropic.com/v1/messages"
    assert request["headers"] == {"Authorization": f"Bearer {KEY}", "anthropic-version": "2026-10-21",
                                  "content-type": "application/json"}
    assert request["timeout"] == 60
    body = json.loads(request["body"])
    assert set(body) == {"model", "max_tokens", "system", "messages", "output_config"}   # no tools, cache, search
    assert body["model"] == "model-under-test" and body["max_tokens"] == C.MAX_TOKENS
    assert body["system"] == READER_INSTRUCTIONS
    (message,) = body["messages"]
    assert message["role"] == "user"
    document, hint = message["content"]
    assert document["type"] == "document"
    assert document["source"] == {"type": "base64", "media_type": "application/pdf",
                                  "data": base64.b64encode(PDF).decode("ascii")}
    assert hint["type"] == "text" and "vendor bill" in hint["text"]
    assert READER_INSTRUCTIONS not in json.dumps(body["messages"])
    output_format = body["output_config"]["format"]
    assert output_format["type"] == "json_schema"
    assert output_format["schema"] == C.claude_reply_schema(F.reply_schema("vendor_bill"))


@pytest.mark.parametrize("mime", C.IMAGE_TYPES)
def test_an_image_is_an_image_block_and_no_hint_means_only_the_file(mime):
    transport = Recorder((200, fixture("claude_message_reply.json")))
    reader(transport).read_document(F.reply_schema(), PNG, mime, None)
    (block,) = json.loads(transport.requests[0]["body"])["messages"][0]["content"]
    assert block == {"type": "image", "source": {"type": "base64", "media_type": mime,
                                                 "data": base64.b64encode(PNG).decode("ascii")}}


def test_another_kind_of_file_is_refused_before_any_call():
    transport = Recorder()
    with pytest.raises(ProviderError) as caught:
        reader(transport).read_document(F.reply_schema(), b"PK zip", "application/zip", None)
    assert str(caught.value) == H.WRONG_KIND and transport.requests == []


def test_a_file_over_25_mb_is_refused_before_any_call():
    transport = Recorder()
    with pytest.raises(ProviderError, match="over 25 MB"):
        reader(transport).read_document(F.reply_schema(), b"x" * (H.MAX_FILE_BYTES + 1), "application/pdf", None)
    assert transport.requests == []


def test_the_key_travels_only_in_the_authorization_header():
    transport = Recorder((200, fixture("claude_message_reply.json")),
                         (200, fixture("claude_models_page2.json")))
    adapter = reader(transport)
    adapter.read_document(F.reply_schema(), PDF, "application/pdf", None)
    adapter.list_models()
    for request in transport.requests:
        assert KEY not in request["url"] and (request["body"] is None or KEY.encode() not in request["body"])
        assert [k for k, v in request["headers"].items() if KEY in v] == ["Authorization"]


def test_no_key_means_no_call():
    transport = Recorder()
    with pytest.raises(ProviderError, match="No AI key"):
        reader(transport, key=None).read_document(F.reply_schema(), PDF, "application/pdf", None)
    assert transport.requests == []


@pytest.mark.parametrize("base", ["http://api.anthropic.com/v1", "ftp://x", ""])
def test_https_only(base):
    with pytest.raises(ValueError):
        C.ClaudeReader("model-under-test", FakeKeyStore(KEY), base_url=base)


@pytest.mark.parametrize("model", ["model a", "model?x=1", "-model", "", "a/b"])
def test_model_id_characters(model):
    with pytest.raises(ValueError):
        C.ClaudeReader(model, FakeKeyStore(KEY))


# --- The schema Claude gets -------------------------------------------------------------------------------------

@pytest.mark.parametrize("hint", [None, "vendor_bill", "delivery_ticket", "vendor_intake"])
def test_the_schema_fits_the_documented_structured_output_limits(hint):
    schema = C.claude_reply_schema(F.reply_schema(hint))
    nodes = list(_walk(schema))
    unions = [n for n in nodes if "anyOf" in n or isinstance(n.get("type"), list)]
    assert len(unions) == 1 <= 16                                  # only the {"document": anyOf[...]} wrapper
    objects = [n for n in nodes if n.get("type") == "object"]
    assert all(n.get("additionalProperties") is False for n in objects)
    assert sum(len(set(n["properties"]) - set(n["required"])) for n in objects) == 0 <= 24
    assert not any(k in n for n in nodes for k in ("maxItems", "minimum", "maximum", "oneOf", "not"))
    assert not any(n.get("type") == "null" for n in nodes)


def test_the_contract_schema_itself_is_unchanged():
    before = json.dumps(F.reply_schema("vendor_bill"), sort_keys=True)
    C.claude_reply_schema(F.reply_schema("vendor_bill"))
    assert json.dumps(F.reply_schema("vendor_bill"), sort_keys=True) == before


# --- The reply --------------------------------------------------------------------------------------------------

def test_the_reply_is_mapped_back_and_the_validator_reads_it():
    transport = Recorder((200, fixture("claude_message_reply.json")))
    outcome = read_document(reader(transport), PDF, "application/pdf", today="2026-12-01", type_hint="vendor_bill")
    assert outcome.ok, outcome.result
    fields = outcome.result.fields
    assert fields["document_kind"].value == "invoice"               # "Invoice" took the schema's spelling
    assert fields["total"].value == 460500 and fields["lines"][0]["amount"].value == 460500
    assert fields["po_number"].found is False and fields["po_number"].value is None
    assert fields["lines"][0]["unit"].value is None
    assert summary_for(outcome.result).label == "All match"
    assert (outcome.input_tokens, outcome.output_tokens) == (2100, 900)   # output includes thinking


def test_an_empty_ready_mix_group_becomes_null():
    transport = Recorder((200, fixture("claude_message_ticket.json")))
    outcome = read_document(reader(transport), PNG, "image/png", today="2026-12-01", type_hint="delivery_ticket")
    assert outcome.ok and outcome.result.fields["ready_mix"] is None


def test_the_token_counts_add_cache_reads_to_input():
    body = json.loads(fixture("claude_message_reply.json"))
    body["usage"] = {"input_tokens": 100, "cache_creation_input_tokens": 20, "cache_read_input_tokens": 3,
                     "output_tokens": 7}
    reply = reader(Recorder((200, json.dumps(body).encode()))).read_document(F.reply_schema(), PDF,
                                                                             "application/pdf", None)
    assert (reply.input_tokens, reply.output_tokens) == (123, 7)


def test_a_reply_cut_at_max_tokens_is_too_long_with_no_retry():
    transport = Recorder((200, fixture("claude_message_max_tokens.json")),
                         (200, fixture("claude_message_reply.json")))
    outcome = read_document(reader(transport), PDF, "application/pdf", today="2026-12-01")
    assert outcome.result.message == H.TOO_LONG == "This file is too long to read in one go."
    assert outcome.attempts == 1 and len(transport.requests) == 1


def test_a_refusal_has_its_own_sentence_and_no_retry():
    transport = Recorder((200, fixture("claude_message_refusal.json")),
                         (200, fixture("claude_message_reply.json")))
    outcome = read_document(reader(transport), PDF, "application/pdf", today="2026-12-01")
    assert outcome.result.message == H.DECLINED and len(transport.requests) == 1


@pytest.mark.parametrize("stop", ["pause_turn", "tool_use", "stop_sequence", None])
def test_other_stop_reasons_are_no_reply(stop):
    body = json.loads(fixture("claude_message_reply.json"))
    body["stop_reason"] = stop
    with pytest.raises(ProviderError) as caught:
        reader(Recorder((200, json.dumps(body).encode()))).read_document(F.reply_schema(), PDF, "application/pdf",
                                                                         None)
    assert str(caught.value) == H.NO_REPLY


@pytest.mark.parametrize("raw", [b"", b"not json", b"[]", b'{"stop_reason": "end_turn", "content": []}',
                                 b'{"stop_reason": "end_turn", "content": [{"type": "thinking", "thinking": ""}]}'])
def test_an_empty_or_strange_reply_is_no_reply(raw):
    with pytest.raises(ProviderError) as caught:
        reader(Recorder((200, raw))).read_document(F.reply_schema(), PDF, "application/pdf", None)
    assert str(caught.value) == H.NO_REPLY


def test_a_reply_that_is_not_the_wrapper_reaches_the_validator_unchanged_and_is_refused():
    body = json.loads(fixture("claude_message_reply.json"))
    body["content"] = [{"type": "text", "text": '{"type": "other", "fields": {}, "action": "approve"}'}]
    outcome = read_document(reader(Recorder((200, json.dumps(body).encode()), (200, json.dumps(body).encode()))),
                            PDF, "application/pdf", today="2026-12-01")
    assert not outcome.ok and outcome.result.kind == "schema"


@pytest.mark.parametrize("status, sentence", [(400, H.REFUSED), (401, H.KEY_REFUSED), (403, H.KEY_REFUSED),
                                              (404, H.REFUSED), (413, H.TOO_BIG), (429, H.BUSY), (500, H.PROVIDER_FAULT),
                                              (529, H.BUSY), (302, H.REFUSED)])
def test_every_http_failure_is_a_fixed_sentence_with_its_status(status, sentence):
    with pytest.raises(ProviderError) as caught:
        reader(Recorder((status, b'{"type": "error", "error": {"message": "sk-ant-FAKE..."}}'))).read_document(
            F.reply_schema(), PDF, "application/pdf", None)
    assert str(caught.value) == sentence and caught.value.status == status and caught.value.__cause__ is None


def test_no_error_or_printed_object_carries_the_key_or_the_file():
    adapter = reader(Recorder((401, b""), ProviderError(H.OFFLINE)))
    texts = [repr(adapter)]
    for _ in range(2):
        try:
            adapter.read_document(F.reply_schema(), PDF, "application/pdf", None)
        except ProviderError as error:
            texts += [str(error), repr(error), repr(error.__cause__), repr(error.__context__)]
    joined = " ".join(texts)
    assert KEY not in joined and "made-up bill" not in joined and base64.b64encode(PDF).decode() not in joined


# --- Models, the key test, choosing the provider ----------------------------------------------------------------

def test_list_models_pages_and_leaves_out_models_that_cannot_read():
    transport = Recorder((200, fixture("claude_models_page1.json")), (200, fixture("claude_models_page2.json")))
    assert reader(transport).list_models() == ["model-a", "model-b"]
    urls = [r["url"] for r in transport.requests]
    assert urls == ["https://api.anthropic.com/v1/models?limit=1000",
                    "https://api.anthropic.com/v1/models?limit=1000&after_id=bad-id-cursor"]
    assert all(r["method"] == "GET" and r["body"] is None for r in transport.requests)


def test_a_strange_cursor_is_refused():
    page = json.dumps({"data": [], "has_more": True, "last_id": "x&key=steal"}).encode()
    with pytest.raises(ProviderError):
        reader(Recorder((200, page))).list_models()


@pytest.mark.parametrize("answers, expected", [
    ([(200, b'{"data": [{"id": "model-under-test"}], "has_more": false}')], ("Connected", True)),
    ([(200, b'{"data": [], "has_more": false}')], ("Connected", False)),
    ([(401, b"")], ("Invalid key", False)),
    ([ProviderError(H.OFFLINE)], ("Offline", False)),
])
def test_test_key(answers, expected):
    assert reader(Recorder(*answers)).test_key() == expected


def test_reader_for_chooses_the_provider_and_refuses_an_unknown_name():
    gemini = reader_for("gemini", "model-under-test", FakeKeyStore(KEY))
    claude = reader_for("claude", "model-under-test", FakeKeyStore(KEY), max_tokens=4000)
    assert type(gemini).__name__ == "GeminiReader" and type(claude).__name__ == "ClaudeReader"
    assert set(PROVIDERS) == {"gemini", "claude"}
    with pytest.raises(ValueError):
        reader_for("openai", "m", FakeKeyStore(KEY))


def test_each_provider_has_its_own_key_entry_per_company():
    assert key_ref("gemini", "company-1") == "company-1.gemini"
    assert key_ref("claude", "company-1") == "company-1.claude"
    assert key_ref("claude", "company-1") != key_ref("claude", "company-2")
    with pytest.raises(ValueError):
        key_ref("openai", "company-1")


def test_no_model_id_is_written_into_the_adapter():
    for name in ("claude.py", "providers.py", "gemini.py"):
        source = (Path(C.__file__).parent / name).read_text(encoding="utf-8").lower()
        assert "claude-" not in source and "gemini-" not in source, name
