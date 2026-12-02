"""Build prompt 10, Part A: the OpenAI adapter. No network: every transport here is a fake."""
import base64
import json

import pytest

from modules.ai import banklines as B
from modules.ai import fields as F
from modules.ai.ai_key import FakeKeyStore
from modules.ai.https import (BUSY, DECLINED, GRAMMAR_MARK, KEY_REFUSED, NO_KEY, NO_REPLY, REFUSED, TOO_LONG,
                              WRONG_KIND, schema_refused, wrap)
from modules.ai.instructions import (CLAUDE_SCHEMA_TEXT, LOOKUP_INSTRUCTIONS, READER_INSTRUCTIONS, STATEMENT_TEXT_NOTE,
                                     TYPE_HINT_TEXT)
from modules.ai.openai import BASE_URL, MAX_OUTPUT_TOKENS, OpenAIReader
from modules.ai.provider import CutOffError, ProviderError
from modules.ai.providers import DISPLAY_NAMES, PROVIDERS, reader_for
from modules.ai.reader import read_document, summary_for
from tests.ai.test_ai_test_set_fixes import TODAY, bill_fields

PDF = b"%PDF-1.4 made up"
PNG = b"\x89PNG made up"
BILL = {"type": "vendor_bill", "fields": bill_fields()}


def answer(text=None, status="completed", reason=None, refusal=None, usage=(1200, 300), reasoning=True):
    output = [{"type": "reasoning", "id": "r1", "summary": []}] if reasoning else []
    content = []
    if refusal is not None:
        content.append({"type": "refusal", "refusal": refusal})
    if text is not None:
        content.append({"type": "output_text", "text": text, "annotations": []})
    output.append({"type": "message", "role": "assistant", "id": "m1", "status": "completed", "content": content})
    data = {"id": "resp_1", "object": "response", "status": status, "output": output,
            "incomplete_details": {"reason": reason} if reason else None,
            "usage": {"input_tokens": usage[0], "output_tokens": usage[1],
                      "output_tokens_details": {"reasoning_tokens": 40}}}
    return 200, json.dumps(data).encode()


def wrapped(document):
    return json.dumps({"document": document})


class Wire:
    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def __call__(self, method, url, headers, body, timeout):
        self.calls.append((method, url, headers, None if body is None else json.loads(body)))
        return self.replies.pop(0)


def reader(*replies, key="k-1"):
    wire = Wire(*replies)
    return OpenAIReader("gpt-test-1", FakeKeyStore(key), transport=wire), wire


# --- The request -------------------------------------------------------------------------------------------------------

def test_the_request_is_one_responses_call_with_store_false_and_the_file_inline():
    r, wire = reader(answer(wrapped(BILL)))
    r.read_document(F.reply_schema("vendor_bill"), PDF, "application/pdf", "vendor_bill")
    ((method, url, headers, body),) = wire.calls
    assert (method, url) == ("POST", "https://api.openai.com/v1/responses") and BASE_URL == "https://api.openai.com/v1"
    assert headers == {"Authorization": "Bearer k-1", "Content-Type": "application/json"}
    assert body["store"] is False and body["model"] == "gpt-test-1" and body["max_output_tokens"] == MAX_OUTPUT_TOKENS
    assert body["instructions"] == READER_INSTRUCTIONS
    assert set(body) == {"model", "instructions", "store", "max_output_tokens", "input", "text"}  # no tools, no state
    (turn,) = body["input"]
    assert turn["role"] == "user"
    file_item, hint = turn["content"]
    assert file_item == {"type": "input_file", "filename": "document.pdf",
                         "file_data": "data:application/pdf;base64," + base64.b64encode(PDF).decode()}
    assert "file_id" not in json.dumps(body) and "file_url" not in json.dumps(body)            # nothing uploaded
    assert hint == {"type": "input_text", "text": TYPE_HINT_TEXT.format(label="vendor bill")}
    assert body["text"] == {"format": {"type": "json_schema", "name": "document",
                                       "schema": wrap(F.reply_schema("vendor_bill")), "strict": True}}


def test_an_image_is_an_input_image_data_url_and_other_kinds_are_refused_before_a_call():
    r, wire = reader(answer(wrapped(BILL)))
    r.read_document(F.reply_schema(None), PNG, "image/png", None)
    item = wire.calls[0][3]["input"][0]["content"][0]
    assert item == {"type": "input_image", "image_url": "data:image/png;base64," + base64.b64encode(PNG).decode()}
    r, wire = reader()
    with pytest.raises(ProviderError, match=WRONG_KIND):
        r.read_document(F.reply_schema(None), b"x", "text/plain", None)
    assert wire.calls == []


def test_a_retry_note_is_the_last_text_of_the_turn():
    r, wire = reader(answer(wrapped(BILL)))
    r.read_document(F.reply_schema("vendor_bill"), PDF, "application/pdf", "vendor_bill", retry_note="Fix it.")
    assert wire.calls[0][3]["input"][0]["content"][-1] == {"type": "input_text", "text": "Fix it."}


def test_a_statement_part_with_text_sends_the_text_not_the_file():
    from modules.ai.statement_fields import lines_schema
    r, wire = reader(answer(json.dumps({"document": {"lines": []}})))
    r.read_statement_part(lines_schema(), PDF, "application/pdf", (1, 2), page_text="=== Page 1 ===\nhello")
    content = wire.calls[0][3]["input"][0]["content"]
    assert content[:2] == [{"type": "input_text", "text": STATEMENT_TEXT_NOTE},
                           {"type": "input_text", "text": "=== Page 1 ===\nhello"}]
    assert "input_file" not in json.dumps(content)


def test_no_key_is_refused_before_a_call():
    r, wire = reader(key=None)
    with pytest.raises(ProviderError, match=NO_KEY):
        r.read_document(F.reply_schema(None), PDF, "application/pdf", None)
    assert wire.calls == []


# --- The reply -----------------------------------------------------------------------------------------------------------

def test_a_reply_is_unwrapped_and_read_with_its_token_counts():
    r, _ = reader(answer(wrapped(BILL), usage=(2100, 450)))
    outcome = read_document(r, PDF, "application/pdf", today=TODAY, type_hint="vendor_bill")
    assert outcome.ok and summary_for(outcome.result).all_match
    assert (outcome.input_tokens, outcome.output_tokens) == (2100, 450)


def test_reasoning_items_are_skipped_and_text_parts_joined():
    text = wrapped(BILL)
    r, _ = reader(answer(text[:10]) if False else answer(text))
    reply = r.read_document(F.reply_schema("vendor_bill"), PDF, "application/pdf", "vendor_bill")
    assert json.loads(reply.text) == BILL


def test_text_outside_a_message_item_is_never_read():
    status, raw = answer(wrapped(BILL))
    data = json.loads(raw)
    data["output"][0]["content"] = [{"type": "output_text", "text": "NOT PART OF THE REPLY"}]   # the reasoning item
    r, _ = reader((status, json.dumps(data).encode()))
    reply = r.read_document(F.reply_schema("vendor_bill"), PDF, "application/pdf", "vendor_bill")
    assert json.loads(reply.text) == BILL


def test_a_model_refusal_is_a_declined_read():
    r, _ = reader(answer(refusal="I can't help with that."))
    with pytest.raises(ProviderError, match=DECLINED) as caught:
        r.read_document(F.reply_schema(None), PDF, "application/pdf", None)
    assert "help" not in str(caught.value)                                   # the model's words never ride along
    r, _ = reader(answer(status="incomplete", reason="content_filter"))
    with pytest.raises(ProviderError, match=DECLINED):
        r.read_document(F.reply_schema(None), PDF, "application/pdf", None)


def test_a_reply_cut_at_the_limit_is_a_cut_off_with_its_counts():
    r, _ = reader(answer('{"document": {', status="incomplete", reason="max_output_tokens", usage=(900, 16000)))
    with pytest.raises(CutOffError, match=TOO_LONG) as caught:
        r.read_document(F.reply_schema(None), PDF, "application/pdf", None)
    assert (caught.value.input_tokens, caught.value.output_tokens) == (900, 16000)


@pytest.mark.parametrize("reply", [answer(None), answer("x", status="failed"), (200, b"not json"), (200, b"[]"),
                                   answer("x", status="in_progress")])
def test_no_usable_reply_is_no_reply(reply):
    r, _ = reader(reply)
    with pytest.raises(ProviderError, match=NO_REPLY):
        r.read_document(F.reply_schema(None), PDF, "application/pdf", None)


@pytest.mark.parametrize("status, sentence", [(401, KEY_REFUSED), (403, KEY_REFUSED), (429, BUSY), (400, REFUSED)])
def test_error_statuses_are_mapped_like_the_other_adapters(status, sentence):
    r, wire = reader((status, b""))
    with pytest.raises(ProviderError, match=sentence) as caught:
        r.read_document(F.reply_schema(None), PDF, "application/pdf", None)
    assert caught.value.status == status and len(wire.calls) == 1


def test_a_server_error_is_mapped_too():
    r, _ = reader((500, b""))
    with pytest.raises(ProviderError) as caught:
        r.read_document(F.reply_schema(None), PDF, "application/pdf", None)
    assert caught.value.status == 500


# --- A refused schema: plain JSON, once -----------------------------------------------------------------------------------

INVALID_SCHEMA = json.dumps({"error": {"message": "Invalid schema for response_format 'document'.",
                                       "type": "invalid_request_error", "param": "text.format.schema",
                                       "code": "invalid_json_schema"}}).encode()


def test_schema_refusals_are_recognised():
    assert schema_refused(INVALID_SCHEMA) and schema_refused(GRAMMAR_MARK)
    assert not schema_refused(json.dumps({"error": {"type": "invalid_request_error", "message": "Bad model",
                                                    "code": "model_not_found"}}).encode())
    assert not schema_refused(b"") and not schema_refused(b"not json")


def test_a_refused_schema_is_sent_once_more_as_plain_json_and_then_straight_away():
    r, wire = reader((400, INVALID_SCHEMA), answer(wrapped(BILL)), answer(wrapped(BILL)))
    schema = F.reply_schema("vendor_bill")
    r.read_document(schema, PDF, "application/pdf", "vendor_bill")
    first, second = wire.calls[0][3], wire.calls[1][3]
    assert first["text"]["format"]["type"] == "json_schema"
    assert second["text"] == {"format": {"type": "json_object"}} and second["store"] is False
    assert second["instructions"] == READER_INSTRUCTIONS + "\n\n" + CLAUDE_SCHEMA_TEXT + \
        json.dumps(wrap(schema), separators=(",", ":"))
    r.read_document(schema, PDF, "application/pdf", "vendor_bill")                 # the same type: plain JSON at once
    assert len(wire.calls) == 3 and wire.calls[2][3]["text"] == {"format": {"type": "json_object"}}


def test_a_second_refusal_is_not_retried_again():
    r, wire = reader((400, INVALID_SCHEMA), (400, INVALID_SCHEMA))
    with pytest.raises(ProviderError) as caught:
        r.read_document(F.reply_schema(None), PDF, "application/pdf", None)
    assert caught.value.status == 400 and len(wire.calls) == 2


def test_another_400_is_not_retried():
    r, wire = reader((400, b""))
    with pytest.raises(ProviderError):
        r.read_document(F.reply_schema(None), PDF, "application/pdf", None)
    assert len(wire.calls) == 1


# --- Merchant look-up, models, probe -------------------------------------------------------------------------------------

def test_the_merchant_look_up_is_model_knowledge_only():
    r, wire = reader(answer(json.dumps({"category": "fuel"}), usage=(300, 7)))
    assert r.categorize_merchant("Joes Supply") == ("fuel", 300, 7)
    body = wire.calls[0][3]
    assert body == {"model": "gpt-test-1", "instructions": LOOKUP_INSTRUCTIONS, "store": False,
                    "max_output_tokens": B.LOOKUP_MAX_TOKENS,
                    "input": [{"role": "user", "content": [{"type": "input_text", "text": "Joes Supply"}]}],
                    "text": {"format": {"type": "json_schema", "name": "category", "schema": B.lookup_schema(),
                                        "strict": True}}}
    assert "tools" not in body and "web_search" not in json.dumps(body)
    assert not hasattr(r, "search_merchant")                                     # no search on OpenAI


def test_a_look_up_reply_outside_the_list_is_unknown():
    r, _ = reader(answer(json.dumps({"category": "groceries"})))
    assert r.categorize_merchant("Joes Supply")[0] == "unknown"


def test_list_models_reads_the_models_endpoint():
    data = {"object": "list", "data": [{"id": "gpt-6-luna", "object": "model"}, {"id": "bad id/../x"},
                                       {"id": "gpt-6.1-sol", "object": "model"}, "junk"]}
    r, wire = reader((200, json.dumps(data).encode()))
    assert r.list_models() == ["gpt-6-luna", "gpt-6.1-sol"]
    assert wire.calls[0][:2] == ("GET", "https://api.openai.com/v1/models") and wire.calls[0][3] is None


def test_the_key_test():
    r, _ = reader((200, json.dumps({"data": [{"id": "gpt-test-1"}]}).encode()))
    assert r.test_key() == ("Connected", True)
    r, _ = reader((401, b""))
    assert r.test_key() == ("Invalid key", False)


def test_the_probe_sends_the_schema_with_a_tiny_text_and_no_file():
    r, wire = reader(answer("{}"), (400, INVALID_SCHEMA))
    schema = F.reply_schema("vendor_bill")
    assert r.probe_schema(schema) is True
    body = wire.calls[0][3]
    assert body["store"] is False and body["text"]["format"]["schema"] == wrap(schema)
    assert "input_file" not in json.dumps(body)
    with pytest.raises(ProviderError) as caught:
        r.probe_schema(schema)
    assert caught.value.status == 400


def test_the_reader_is_one_of_the_three_providers():
    assert set(PROVIDERS) == {"claude", "gemini", "openai", "claude_code_local", "codex_local"} and DISPLAY_NAMES["openai"] == "OpenAI"
    assert isinstance(reader_for("openai", "gpt-6-luna", FakeKeyStore("k")), OpenAIReader)
    assert "k-1" not in repr(reader()[0])


def test_a_model_id_and_the_limit_are_checked():
    with pytest.raises(ValueError):
        OpenAIReader("bad/model", FakeKeyStore("k"))
    with pytest.raises(ValueError):
        OpenAIReader("gpt-6-luna", FakeKeyStore("k"), max_output_tokens=10)
    with pytest.raises(ValueError):
        OpenAIReader("gpt-6-luna", FakeKeyStore("k"), base_url="http://api.openai.com/v1")
