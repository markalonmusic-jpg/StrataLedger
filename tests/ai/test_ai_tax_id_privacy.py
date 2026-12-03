"""A tax ID never appears in a log line, an error message or an object's printed form (contract 4.2 item 5; AG8)."""
import json
import logging
import pickle

import pytest

from modules.ai import fields as F
from modules.ai import validator as V
from modules.ai.provider import FakeProvider
from modules.ai.reader import read_document, summary_for
from modules.ai.vendor_intake import map_to_new_vendor
from tests.ai import harness

TIN = "987650123"
FORMS = (TIN, "987-65-0123", "98-7650123", "987 65 0123")


def _intake_reply(tin_value, printed):
    fields = {e.name: {"value": None, "as_printed": None, "page": None, "found": False}
              for e in F.VENDOR_INTAKE.fields}
    fields["document_kind"] = {"value": "w9", "as_printed": "W-9", "page": 1, "found": True}
    fields["tin"] = {"value": tin_value, "as_printed": printed, "page": 1, "found": True}
    return json.dumps({"type": "vendor_intake", "fields": fields})


def _assert_clean(text):
    for form in FORMS:
        assert form not in text, form


def test_the_tax_id_holder_never_prints_in_full():
    tin = F.TaxId(TIN)
    for text in (repr(tin), str(tin), f"{tin}", f"{tin!r}", f"{tin:>20}", "%s" % tin, "{}".format(tin)):
        _assert_clean(text)
        assert "0123" in text
    assert tin.reveal() == TIN
    with pytest.raises(TypeError):
        pickle.dumps(tin)


def test_a_read_its_values_and_its_mapping_print_no_tax_id():
    outcome = read_document(FakeProvider([_intake_reply("987-65-0123", "987-65-0123")]), b"x", "application/pdf", today="2026-12-01")
    read = outcome.result
    mapped = map_to_new_vendor(read)
    texts = [repr(outcome), repr(read), repr(read.fields), str(read.fields), repr(read.fields["tin"]),
             repr(mapped), repr(mapped.fields), repr(summary_for(read)),
             " ".join(c.reason for c in summary_for(read).checks)]
    for text in texts:
        _assert_clean(text)


@pytest.mark.parametrize("raw", [
    _intake_reply(987650123, "987-65-0123"),                                   # a number where text belongs
    _intake_reply("987-65-0123", "987-65-0123").replace('"tin"', '"tin_x"'),    # an unknown key
    _intake_reply("987-65-0123", "987-65-0123")[:-5],                           # cut-off JSON
    _intake_reply("987-65-0123", "987-65-0123").replace('"page": 1, "found": true}, "signed"',
                                                         '"page": 1, "found": true, "tin": "987650123"}, "signed"'),
])
def test_failures_carry_no_tax_id(raw):
    failure = V.validate_reply(raw)
    assert isinstance(failure, V.ReadFailure)
    _assert_clean(repr(failure) + failure.detail + failure.message)


def test_no_log_line_carries_a_tax_id(caplog):
    caplog.set_level(logging.DEBUG)
    read_document(FakeProvider([_intake_reply("987-65-0123", "987-65-0123")]), b"x", "application/pdf", today="2026-12-01")
    read_document(FakeProvider([_intake_reply(987650123, "x"), "junk"]), b"x", "application/pdf", today="2026-12-01")
    results = harness.run()
    _assert_clean(caplog.text)
    _assert_clean(harness.score_table(results))
