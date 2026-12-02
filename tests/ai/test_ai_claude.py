"""The Claude adapter against recorded request and reply fixtures (build prompt 4). No live call: every test injects a
transport. The fixtures follow the shapes on Anthropic's pages read 2026-12-01 (Strata_Teams/ai_design/
ai_build_plan_step2.md section 7): content[] blocks of type text (and thinking), stop_reason end_turn / max_tokens /
refusal with stop_details, usage.input_tokens / cache_*_input_tokens / output_tokens, the models list's data[] with
capabilities, has_more and last_id."""
import base64
import io
import json
import urllib.error
from pathlib import Path

import pytest

from modules.ai import claude as C
from modules.ai import fields as F
from modules.ai import https as H
from modules.ai import schema_forms as SCHEMA_FORMS
from modules.ai import statement_fields as SF
from modules.ai.ai_key import FakeKeyStore
from modules.ai.instructions import CLAUDE_INSTRUCTIONS, CLAUDE_SCHEMA_TEXT, READER_INSTRUCTIONS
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

def test_a_pdf_is_one_messages_call_with_a_document_block_the_system_prompt_and_a_json_schema(monkeypatch):
    monkeypatch.setattr(SCHEMA_FORMS, "ACCEPTED_FORMS", {})     # the contract form; the probe's forms: build prompt 8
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
    assert body["system"] == [{"type": "text", "text": CLAUDE_INSTRUCTIONS},
                              {"type": "text", "text": C.reply_guide(F.reply_schema("vendor_bill"))}]
    (message,) = body["messages"]
    assert message["role"] == "user"
    document, hint = message["content"]
    assert document["type"] == "document"
    assert document["source"] == {"type": "base64", "media_type": "application/pdf",
                                  "data": base64.b64encode(PDF).decode("ascii")}
    assert hint["type"] == "text" and "vendor bill" in hint["text"]
    assert CLAUDE_INSTRUCTIONS not in json.dumps(body["messages"])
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
    assert len(unions) == (1 if hint is None else 0)               # with a hint: one type, no anyOf, no `other`
    objects = [n for n in nodes if n.get("type") == "object"]
    assert all(n.get("additionalProperties") is False for n in objects)
    assert sum(len(set(n["properties"]) - set(n["required"])) for n in objects) == 0 <= 24
    assert not any(k in n for n in nodes for k in ("enum", "maxItems", "minimum", "maximum", "oneOf", "not"))
    assert not any(n.get("type") == "null" for n in nodes)


# Compact JSON characters sent, wrapper included, measured 2026-12-01. Before: 7128, 7309, 6531, 20314, 3345, 658.
SIZES = {"vendor_bill": 5334, "delivery_ticket": 5521, "vendor_intake": 4750, None: 15627, "statement_header": 2608,
         "statement_lines": 606}


def contract_schema(name):
    if name in ("statement_header", "statement_lines"):
        return SF.header_schema() if name == "statement_header" else SF.lines_schema()
    return F.reply_schema(name)


@pytest.mark.parametrize("name", list(SIZES))
def test_the_schema_sent_is_no_larger_than_measured(name):
    sent = json.dumps(C.claude_reply_schema(contract_schema(name)), separators=(",", ":"))
    assert len(sent) <= SIZES[name]


@pytest.mark.parametrize("name", list(SIZES))
def test_every_field_keeps_value_as_printed_page_and_found_and_every_value_is_text(name):
    schema = C.claude_reply_schema(contract_schema(name))
    values = [n["properties"] for n in _walk(schema)
              if n.get("type") == "object" and "as_printed" in n.get("properties", {})]
    assert values or name == "statement_lines"
    assert all(v == {"value": {"type": "string"}, "as_printed": {"type": "string"}, "page": {"type": "integer"},
                     "found": {"type": "boolean"}} for v in values)
    assert "alternatives" not in json.dumps(schema)


@pytest.mark.parametrize("name", list(SIZES))
def test_the_guide_names_every_type_code_and_choice_the_schema_left_out(name):
    contract = contract_schema(name)
    guide = C.reply_guide(contract)
    for node in _walk(contract):
        for word in node.get("enum", ()) if isinstance(node.get("enum"), list) else ():
            assert word in guide, word
    assert "signed is true or false" in guide or name not in (None, "vendor_intake")


@pytest.mark.parametrize("name", ["vendor_bill", "delivery_ticket", "vendor_intake"])
def test_the_one_type_sent_has_exactly_the_contracts_fields(name):
    document = C.claude_reply_schema(F.reply_schema(name))["properties"]["document"]
    assert set(document["properties"]) == {"type", "fields"}
    assert list(document["properties"]["fields"]["properties"]) == [e.name for e in F.DOCUMENT_TYPES[name].fields]


# --- Replies to the smaller schema, through the validator ---------------------------------------------------------

def said(value):
    return {"value": value, "as_printed": value, "page": 1, "found": True}


NOTHING = {"value": "", "as_printed": "", "page": 0, "found": False}


def intake(**values):
    return {f.name: said(values[f.name]) if f.name in values else dict(NOTHING) for f in F.VENDOR_INTAKE.fields}


def answer(fields, doc_type="vendor_intake", text=None):
    text = json.dumps({"document": {"type": doc_type, "fields": fields}}) if text is None else text
    return 200, json.dumps({"content": [{"type": "text", "text": text}], "stop_reason": "end_turn",
                            "usage": {"input_tokens": 70, "output_tokens": 7}}).encode()


def read_intake(*answers):
    transport = Recorder(*answers)
    return read_document(reader(transport), PNG, "image/png", today="2026-12-01", type_hint="vendor_intake"), transport


@pytest.mark.parametrize("word, expected", [("true", True), ("True", True), ("false", False)])
def test_a_yes_or_no_sent_as_text_becomes_one(word, expected):
    outcome, _ = read_intake(answer(intake(signed=word, tax_classification="LLC", llc_tax_class="c")))
    assert outcome.ok, outcome.result
    fields = outcome.result.fields
    assert fields["signed"].value is expected
    assert fields["tax_classification"].value == "llc" and fields["llc_tax_class"].value == "C"
    assert fields["business_name"].value is None and fields["business_name"].found is False


@pytest.mark.parametrize("changes", [{"signed": "yes"}, {"signed": "1"}, {"tax_classification": "Sole prop"}])
def test_a_value_the_schema_no_longer_stops_is_still_refused_by_the_validator(changes):
    outcome, _ = read_intake(*[answer(intake(**changes))] * 2)
    assert not outcome.ok and outcome.result.kind == "schema" and outcome.attempts == 2


def test_type_other_with_nothing_found_is_other():
    outcome, _ = read_intake(answer(intake(), "other"))
    assert outcome.ok and outcome.result.doc_type == "other" and outcome.result.fields == {}


@pytest.mark.parametrize("fields", [intake(city="Anytown"), {"x": 1}, {"x": {"found": None}}, {"x": [1]}])
def test_type_other_that_still_holds_something_is_refused(fields):
    outcome, _ = read_intake(*[answer(fields, "other")] * 2)
    assert not outcome.ok and outcome.result.kind == "schema"


# --- The grammar-size retry ---------------------------------------------------------------------------------------

GRAMMAR_400 = (400, json.dumps({"type": "error", "error": {"type": "invalid_request_error", "message":
               "The compiled grammar is too large, which would cause performance issues. Simplify your tool schemas or "
               "reduce the number of strict tools."}}).encode())
GOOD = answer(intake(city="Anytown"))


def bodies(transport):
    return [json.loads(r["body"]) for r in transport.requests]


def test_a_grammar_refusal_is_sent_once_more_with_the_schema_as_text():
    outcome, transport = read_intake(GRAMMAR_400, GOOD)
    assert outcome.ok and outcome.result.fields["city"].value == "Anytown" and outcome.attempts == 1
    assert (outcome.input_tokens, outcome.output_tokens) == (70, 7)
    first, second = bodies(transport)
    schema = first.pop("output_config")["format"]["schema"]
    assert "output_config" not in second
    added = second["system"].pop()
    assert second == first                                          # the same model, file, hint and instructions
    assert added["type"] == "text" and added["text"].startswith(CLAUDE_SCHEMA_TEXT)
    assert json.loads(added["text"].removeprefix(CLAUDE_SCHEMA_TEXT)) == schema


def test_the_text_form_refused_too_is_a_failure_and_not_sent_again():
    outcome, transport = read_intake(GRAMMAR_400, GRAMMAR_400, GOOD)
    assert outcome.result.message == H.REFUSED and outcome.result.status == 400 and len(transport.requests) == 2


def test_the_validators_retry_goes_straight_to_the_text_form():
    outcome, transport = read_intake(GRAMMAR_400, answer(None, text="Here is the JSON"), GOOD)
    assert outcome.ok and outcome.attempts == 2
    assert ["output_config" in b for b in bodies(transport)] == [True, False, False]


def test_a_later_grammar_refusal_of_the_text_form_is_not_sent_again():
    outcome, transport = read_intake(GRAMMAR_400, answer(None, text="Here is the JSON"), GRAMMAR_400, GOOD)
    assert outcome.result.status == 400 and len(transport.requests) == 3


def remembers(adapter, transport, hint, schema=None):
    """Whether the next read of `hint` went straight to the text form."""
    transport.answers.append(GOOD)
    adapter.read_document(schema or F.reply_schema(hint), PNG, "image/png", hint)
    return "output_config" not in bodies(transport)[-1]


def test_a_refusal_is_remembered_by_document_type_for_the_life_of_the_reader():
    transport = Recorder(GRAMMAR_400, GOOD)
    adapter = reader(transport)
    adapter.read_document(F.reply_schema("vendor_intake"), PNG, "image/png", "vendor_intake")
    assert remembers(adapter, transport, "vendor_intake") and remembers(adapter, transport, "vendor_intake")
    assert remembers(adapter, transport, "vendor_intake", F.reply_schema("vendor_bill"))   # by type, not schema text
    assert not remembers(adapter, transport, "vendor_bill") and not remembers(adapter, transport, None)
    assert adapter._too_large == {("claude", "model-under-test", "vendor_intake")}
    fresh = Recorder()
    assert not remembers(reader(fresh), fresh, "vendor_intake")


def test_another_model_is_asked_with_its_schema():
    transport = Recorder(GRAMMAR_400, GOOD)
    adapter = reader(transport)
    adapter.read_document(F.reply_schema("vendor_intake"), PNG, "image/png", "vendor_intake")
    adapter._model = "another-model"
    assert not remembers(adapter, transport, "vendor_intake")


@pytest.mark.parametrize("message", ["Schema is too complex for compilation.", "output_config: the schema is TOO COMPLEX"])
def test_a_schema_too_complex_gets_the_same_retry_and_marker(monkeypatch, message):
    raw = json.dumps({"error": {"type": "invalid_request_error", "message": message}}).encode()
    outcome, transport = read_intake((400, raw), GOOD)
    assert outcome.ok and ["output_config" in b for b in bodies(transport)] == [True, False]

    class Opener:
        def open(self, request, timeout):
            raise urllib.error.HTTPError("https://x.invalid", 400, "m", {}, io.BytesIO(raw))
    monkeypatch.setattr(H, "_OPENER", Opener())
    assert H.https_transport("POST", "https://x.invalid", {}, b"", 1) == (400, H.GRAMMAR_MARK)


@pytest.mark.parametrize("message", ["The image is too complex", "bad schema", "complex"])
def test_complex_alone_or_schema_alone_is_not_that_refusal(message):
    assert not H.grammar_too_large(json.dumps({"error": {"type": "invalid_request_error", "message": message}}))


@pytest.mark.parametrize("hint", [None, "vendor_bill", "delivery_ticket", "vendor_intake", "header", "lines"])
def test_nothing_sent_to_claude_mentions_alternatives_or_null_in_either_form(hint):
    transport = Recorder(GRAMMAR_400, GOOD)
    if hint in ("header", "lines"):
        reader(transport).read_statement_part(SF.header_schema() if hint == "header" else SF.lines_schema(), PDF,
                                              "application/pdf", None if hint == "header" else (1, 2))
    else:
        reader(transport).read_document(F.reply_schema(hint), PDF, "application/pdf", hint)
    for request in transport.requests:
        text = request["body"].decode().lower()
        assert "alternatives" not in text and "two ways" not in text and "null" not in text


def test_claudes_rules_are_the_readers_rules_but_for_null_and_alternatives():
    expected = READER_INSTRUCTIONS.replace("value to null", "value to empty text").replace(
        "; if the printed date can be read two ways, give the other reading in alternatives", "")
    assert CLAUDE_INSTRUCTIONS == expected and "alternatives" in READER_INSTRUCTIONS and "{" not in READER_INSTRUCTIONS


def test_another_schema_in_the_same_reader_is_still_tried_with_its_schema():
    transport = Recorder(GRAMMAR_400, GOOD, GOOD)
    adapter = reader(transport)
    for hint in ("vendor_intake", "vendor_bill"):
        adapter.read_document(F.reply_schema(hint), PNG, "image/png", hint)
    assert ["output_config" in b for b in bodies(transport)] == [True, False, True]


@pytest.mark.parametrize("text", [
    "```json\n" + json.dumps({"document": {"type": "vendor_intake", "fields": intake()}}) + "\n```",
    "Sure. " + json.dumps({"document": {"type": "vendor_intake", "fields": intake()}}),
])
def test_one_object_in_a_fence_or_after_a_short_line_is_read_on_the_text_form(text):
    """Build prompt 14: the plain-JSON fallback takes exactly one object (it refused these before)."""
    outcome, transport = read_intake(GRAMMAR_400, answer(None, text=text))
    assert outcome.ok and len(transport.requests) == 2


@pytest.mark.parametrize("text", [
    "```json\n" + json.dumps({"document": {"type": "vendor_intake", "fields": intake()}}) + "\n```\n"
    + json.dumps({"document": {"type": "vendor_intake", "fields": intake()}}),
    "Here is what I found on the form, line by line, before the JSON.\nIt has two lines.\n"
    + json.dumps({"document": {"type": "vendor_intake", "fields": intake()}}),
    json.dumps({"document": {"type": "vendor_intake", "fields": intake(), "action": "approve"}}),
    json.dumps({"document": {"type": "vendor_intake", "fields": {}}}),
    json.dumps({"document": {"type": "other", "fields": {}}})[:-2] + ', "type": "other"}}',
    json.dumps({"document": {"type": "vendor_intake", "fields": intake()}})[:-2] + ', "fields": '
    + json.dumps(intake()) + '}}',
])
def test_a_malformed_text_form_reply_is_refused(text):
    outcome, transport = read_intake(GRAMMAR_400, *[answer(None, text=text)] * 2)
    assert not outcome.ok and outcome.result.kind in ("schema", "not_json") and len(transport.requests) == 3


@pytest.mark.parametrize("status, raw", [
    (400, b""), (400, b"not json"), (400, b"[]"), (400, b'{"error": "grammar too large"}'),
    (400, b'{"error": {"type": "invalid_request_error", "message": 5}}'),
    (400, b'{"error": {"type": "invalid_request_error", "message": "the image is too large"}}'),
    (400, b'{"error": {"type": "invalid_request_error", "message": "bad grammar"}}'),
    (400, b'{"error": {"type": "billing_error", "message": "grammar too large"}}'),
    (413, GRAMMAR_400[1]), (500, GRAMMAR_400[1]), (429, GRAMMAR_400[1])])
def test_any_other_failure_is_not_sent_again(status, raw):
    outcome, transport = read_intake((status, raw), GOOD)
    assert not outcome.ok and outcome.result.status == status and len(transport.requests) == 1


def test_the_apps_transport_returns_only_a_fixed_marker_for_a_grammar_refusal(monkeypatch):
    class Opener:
        def open(self, request, timeout):
            raise urllib.error.HTTPError("https://x.invalid", self.status, "m", {}, self.body)
    opener = Opener()
    monkeypatch.setattr(H, "_OPENER", opener)

    class Broken(io.BytesIO):
        def read(self, *a):
            raise OSError("gone")
    for status, body, expected in [(400, io.BytesIO(GRAMMAR_400[1]), H.GRAMMAR_MARK), (400, io.BytesIO(b"other"), b""),
                                   (400, Broken(), b""), (500, io.BytesIO(GRAMMAR_400[1]), b"")]:
        opener.status, opener.body = status, body
        assert H.https_transport("POST", "https://x.invalid", {}, b"", 1) == (status, expected)
    assert H.grammar_too_large(H.GRAMMAR_MARK) and b"compiled" not in H.GRAMMAR_MARK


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
    assert set(PROVIDERS) == {"gemini", "claude", "openai", "claude_code_local", "codex_local"}   # prompts 10, 11, 13
    with pytest.raises(ValueError):
        reader_for("mistral", "m", FakeKeyStore(KEY))


def test_each_provider_has_its_own_key_entry_per_company():
    assert key_ref("gemini", "company-1") == "company-1.gemini"
    assert key_ref("claude", "company-1") == "company-1.claude"
    assert key_ref("openai", "company-1") == "company-1.openai"
    assert key_ref("claude", "company-1") != key_ref("claude", "company-2")
    with pytest.raises(ValueError):
        key_ref("mistral", "company-1")


def test_no_model_id_is_written_into_the_adapter():
    for name in ("claude.py", "providers.py", "gemini.py"):
        source = (Path(C.__file__).parent / name).read_text(encoding="utf-8").lower()
        assert "claude-" not in source and "gemini-" not in source, name
