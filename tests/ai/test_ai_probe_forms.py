"""Build prompt 8, Part E: the owner's probe of 2026-12-02 (Claude, claude-haiku-5-5, strict mode) recorded in
schema_forms.ACCEPTED_FORMS. A Claude read of each type sends that form and maps the reply back to the contract shape;
with no page in the reply a value has no page, and a one-page file still gets page 1. Gemini was not probed."""
import json
from pathlib import Path

import pytest

from modules.ai import fields as F
from modules.ai import schema_forms as SF
from modules.ai import validator as V
from modules.ai.ai_key import FakeKeyStore
from modules.ai.claude import ClaudeReader, claude_reply_schema
from modules.ai.gemini import GeminiReader
from modules.ai.reader import read_document
from tests.ai.test_ai_test_set_fixes import (BILL, TICKET, TODAY, Wire, as_form, claude_body, contract_read,
                                             gemini_body, strip_pages)

FIXTURES = Path(__file__).parent / "fixtures"
MANY_PAGES = b"%PDF-1.4 made up"                                # the page count cannot be read: unknown
ONE_PAGE = b"%PDF-1.4 << /Type /Pages /Kids [3 0 R] /Count 1 >> made up"


def intake():
    data = json.loads((FIXTURES / "vendor_intake" / "w9_sole_proprietor_clean.json").read_text(encoding="utf-8"))
    return data["replies"][0]


DOCUMENTS = {"vendor_bill": BILL, "delivery_ticket": TICKET, "vendor_intake": intake()}


def test_the_probe_as_the_owner_reported_it():
    assert SF.ACCEPTED_FORMS == {("claude", "vendor_bill"): "no_page", ("claude", "delivery_ticket"): "no_page",
                                 ("claude", "vendor_intake"): "no_page_found"}
    assert all(SF.accepted_form("gemini", code) is None for code in F.DOCUMENT_TYPES)
    assert SF.accepted_form("claude", None) is None                  # no hint: the contract form, as before
    assert all(SF.accepted_form("claude", code) is None for code in F.WAVE1_CODES)   # not probed: contract form


def claude_read(code, file_bytes):
    form = SF.ACCEPTED_FORMS[("claude", code)]
    wire = Wire(claude_body(json.dumps({"document": as_form(DOCUMENTS[code], form)})))
    outcome = read_document(ClaudeReader("m-1", FakeKeyStore("k-1"), transport=wire), file_bytes, "application/pdf",
                            today=TODAY, type_hint=code)
    return form, wire.sent[0], outcome


def header_pages(read):
    out = []
    for item in read.fields.values():
        if isinstance(item, V.CheckedValue):
            out.append(item.page)
        elif isinstance(item, dict):
            out.extend(x.page for x in item.values())
    return out


PROBED = sorted(code for _, code in SF.ACCEPTED_FORMS)          # the wave 1 types are not probed yet (prompt 25)


@pytest.mark.parametrize("code", PROBED)
def test_a_claude_read_sends_the_probed_form_and_maps_the_reply_back(code):
    form, sent, outcome = claude_read(code, MANY_PAGES)
    assert sent["output_config"]["format"]["schema"] == claude_reply_schema(SF.form_reply_schema(code, form))
    assert sent["output_config"]["format"]["schema"] != claude_reply_schema(F.reply_schema(code))
    assert outcome.ok and outcome.attempts == 1
    assert strip_pages(outcome.result) == strip_pages(contract_read(DOCUMENTS[code], code))
    assert set(header_pages(outcome.result)) == {None}                  # no page in the reply, no page in the read


@pytest.mark.parametrize("code", PROBED)
def test_a_one_page_file_still_gets_page_1(code):
    _, _, outcome = claude_read(code, ONE_PAGE)
    read = outcome.result
    assert outcome.ok
    found = [p for item, p in zip([x for x in read.fields.values() if isinstance(x, V.CheckedValue)],
                                  header_pages(read)) if item.found]
    assert found and set(found) == {1}


def test_the_sent_forms_carry_no_page_and_the_intake_form_no_found():
    def value_keys(code):
        schema = claude_reply_schema(SF.form_reply_schema(code, SF.ACCEPTED_FORMS[("claude", code)]))
        return set(schema["properties"]["document"]["properties"]["fields"]["properties"]["vendor_name" if code !=
                   "vendor_intake" else "name_line_1"]["properties"])
    assert value_keys("vendor_bill") == value_keys("delivery_ticket") == {"value", "as_printed", "found"}
    assert value_keys("vendor_intake") == {"value", "as_printed"}


def test_gemini_still_sends_the_contract_schema():
    wire = Wire(gemini_body(json.dumps({"document": BILL})))
    outcome = read_document(GeminiReader("m-1", FakeKeyStore("k-1"), transport=wire), MANY_PAGES, "application/pdf",
                            today=TODAY, type_hint="vendor_bill")
    assert outcome.ok
    assert wire.sent[0]["generationConfig"]["responseJsonSchema"]["properties"]["document"] == \
        F.reply_schema("vendor_bill")
