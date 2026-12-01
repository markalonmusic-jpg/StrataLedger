"""The provider port, the fake provider and one read with its single retry."""
import json

import pytest

from modules.ai import fields as F
from modules.ai import validator as V
from modules.ai.provider import FakeProvider, ProviderError, ProviderReply, ReaderProvider
from modules.ai.reader import MAX_ATTEMPTS, read_document


def good_reply():
    fields = {e.name: {"value": None, "as_printed": None, "page": None, "found": False}
              for e in F.VENDOR_BILL.fields}
    fields["lines"] = []
    return json.dumps({"type": "vendor_bill", "fields": fields})


def test_the_port_is_abstract():
    with pytest.raises(TypeError):
        ReaderProvider()


def test_one_good_reply_is_one_call():
    fake = FakeProvider([ProviderReply(good_reply(), 1200, 300)])
    outcome = read_document(fake, b"file", "application/pdf", today="2026-12-01", type_hint="vendor_bill")
    assert outcome.ok and outcome.attempts == 1 and (outcome.input_tokens, outcome.output_tokens) == (1200, 300)
    (call,) = fake.calls
    assert call.schema == F.reply_schema("vendor_bill") and call.mime_type == "application/pdf"
    assert call.type_hint == "vendor_bill" and call.file_size == 4


def test_the_fake_records_the_file_size_not_the_file():
    fake = FakeProvider([good_reply()])
    read_document(fake, b"secret bytes", "image/jpeg", today="2026-12-01")
    assert "secret" not in repr(fake.calls)


def test_a_bad_reply_is_retried_once_and_the_tokens_add_up():
    fake = FakeProvider([ProviderReply("not json", 10, 1), ProviderReply(good_reply(), 20, 2)])
    outcome = read_document(fake, b"x", "application/pdf", today="2026-12-01")
    assert outcome.ok and outcome.attempts == 2 and len(fake.calls) == 2
    assert (outcome.input_tokens, outcome.output_tokens) == (30, 3)


def test_two_bad_replies_end_in_the_fixed_sentence_and_no_third_call():
    fake = FakeProvider(["nope", "still nope", good_reply()])
    outcome = read_document(fake, b"x", "application/pdf", today="2026-12-01")
    assert not outcome.ok and outcome.attempts == MAX_ATTEMPTS == 2 and len(fake.calls) == 2
    assert outcome.result.message == "This file could not be read. Type it in; the file is attached."


def test_a_provider_error_is_a_failure_without_a_retry():
    fake = FakeProvider([ProviderError("offline"), good_reply()])
    outcome = read_document(fake, b"x", "application/pdf", today="2026-12-01")
    assert not outcome.ok and outcome.result.kind == V.PROVIDER and len(fake.calls) == 1


def test_an_unexpected_extra_call_to_the_fake_is_an_error():
    fake = FakeProvider([])
    outcome = read_document(fake, b"x", "application/pdf", today="2026-12-01")
    assert outcome.result.kind == V.PROVIDER


def test_a_schema_failure_is_retried_and_the_retry_can_succeed():
    fake = FakeProvider([json.dumps({"type": "vendor_bill", "fields": None}), good_reply()])
    outcome = read_document(fake, b"x", "application/pdf", today="2026-12-01")
    assert outcome.ok and outcome.attempts == 2


def test_an_internal_failure_is_not_retried(monkeypatch):
    def broken(*args):
        raise RuntimeError("a bug in the validator")
    monkeypatch.setattr(V, "_validate", broken)
    fake = FakeProvider([good_reply(), good_reply()])
    outcome = read_document(fake, b"x", "application/pdf", today="2026-12-01")
    assert outcome.result.kind == V.INTERNAL and not outcome.result.retry_allowed and len(fake.calls) == 1
    assert "a bug" not in repr(outcome.result)


def test_provider_reply_repr_hides_the_text():
    assert "4605" not in repr(ProviderReply('{"total": "4605.00"}', 1, 1))
