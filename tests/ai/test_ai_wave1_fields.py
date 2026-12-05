"""Build prompt 25, Part A: the four wave 1 field lists and schemas (ai_contracts_wave1_readers_2026-12-03, A.1 to
D.1), their validator rules and the provider forms. No live call."""
import json

import pytest

from modules.ai import claude as CL
from modules.ai import fields as F
from modules.ai import schema_forms as SF
from modules.ai import validator as V
from modules.ai.ai_key import FakeKeyStore
from modules.ai.instructions import CLAUDE_SCHEMA_TEXT
from modules.ai.provider import FakeProvider
from modules.ai.reader import read_document

TODAY = "2026-12-03"
CONTRACT = {
    "lien_waiver": ["waiver_type", "claimant_name", "customer_name", "owner_name", "job_location", "through_date",
                    "payment_amount", "disputed_amount", "maker_of_check", "check_number", "signed", "signed_date",
                    "signer_name", "signer_title"],
    "insurance_certificate": ["document_kind", "insured_name", "certificate_holder", "policies", "additional_insured",
                              "waiver_of_subrogation", "license_number", "license_class", "license_state",
                              "license_expiration", "issue_date"],
    "sub_pay_application": ["subcontractor_name", "application_number", "period_to", "contract_sum",
                            "change_orders_total", "contract_sum_to_date", "completed_and_stored_to_date",
                            "retainage_percent", "retainage_amount", "total_earned_less_retainage",
                            "previous_certificates", "current_payment_due", "lines"],
    # account_number_at_vendor is customer_number_at_vendor: no field name may hold "account" (contract section 1.6)
    "vendor_statement": ["vendor_name", "statement_date", "customer_number_at_vendor", "opening_balance",
                         "closing_balance", "aging", "items"],
}
ROWS = {
    ("insurance_certificate", "policies"): ["coverage", "insurer", "policy_number", "effective_date",
                                            "expiration_date", "each_occurrence_limit", "aggregate_limit"],
    ("sub_pay_application", "lines"): ["item_number", "description", "scheduled_value", "previous", "this_period",
                                       "materials_stored", "total_to_date", "percent_complete", "balance_to_finish",
                                       "retainage"],
    ("vendor_statement", "items"): ["date", "reference", "kind", "amount", "balance"],
}


def v(value, printed=None, page=1):
    return {"value": value, "as_printed": printed if printed is not None else value, "page": page, "found": True}


def nf():
    return {"value": None, "as_printed": None, "page": None, "found": False}


def row(doc, list_name, page=1, **values):
    entry = next(e for e in F.DOCUMENT_TYPES[doc].fields if e.name == list_name)
    out = {f.name: values.get(f.name, "") for f in entry.item_fields}
    out["page"] = page
    return out


def fields_for(doc, **over):
    out = {}
    for entry in F.DOCUMENT_TYPES[doc].fields:
        out[entry.name] = [] if isinstance(entry, F.ListField) else None if isinstance(entry, F.GroupField) else nf()
    out.update(over)
    return out


def reply(doc, **over):
    return json.dumps({"type": doc, "fields": fields_for(doc, **over)})


def check(doc, attempt=1, **over):
    return V.validate_reply(reply(doc, **over), type_hint=doc, today=TODAY, attempt=attempt)


WAIVER = dict(waiver_type=v("conditional_progress"), claimant_name=v("Apex Electric, Inc."),
              payment_amount=v("18450.00", "$18,450.00"), through_date=v("2026-11-30", "11/30/2026"),
              check_number=v("10482"), signed=v(True, "Dana Ortiz"))


# --- The field lists -------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("code", sorted(CONTRACT))
def test_each_field_list_is_the_contracts(code):
    assert [e.name for e in F.DOCUMENT_TYPES[code].fields] == CONTRACT[code]


@pytest.mark.parametrize("key", sorted(ROWS))
def test_each_list_row_is_the_contracts_and_compact(key):
    entry = next(e for e in F.DOCUMENT_TYPES[key[0]].fields if e.name == key[1])
    assert [f.name for f in entry.item_fields] == ROWS[key] and entry.compact


def test_the_choice_lists_and_the_aging_group():
    assert F.WAIVER_TYPES == ("conditional_progress", "unconditional_progress", "conditional_final",
                              "unconditional_final", "other")
    assert F.CERTIFICATE_KINDS == ("insurance_certificate", "contractor_license", "other")
    assert F.COVERAGES == ("general_liability", "auto", "umbrella", "workers_compensation", "professional", "other")
    assert F.SHOWN == ("yes", "no", "not_shown")
    assert F.STATEMENT_ITEM_KINDS == ("invoice", "credit", "payment", "finance_charge", "other")
    aging = next(e for e in F.VENDOR_STATEMENT.fields if e.name == "aging")
    assert [f.name for f in aging.item_fields] == ["current", "days_1_30", "days_31_60", "days_61_90", "over_90"]


def test_no_wave1_field_is_for_a_bank_account_routing_or_card_number_or_a_tax_id():
    for doc in F.WAVE1_TYPES:
        for entry in doc.fields:
            for name in [entry.name] + [f.name for f in getattr(entry, "item_fields", ())]:
                assert not any(w in name for w in ("bank", "routing", "card", "account", "iban", "swift")), name
        assert not [e for e in doc.fields if getattr(e, "kind", None) == F.TAX_ID]


def test_a_hint_picks_the_shape_and_other_is_still_allowed():
    for code in F.WAVE1_CODES:
        assert F.allowed_types(code) == (code, "other")
        assert [b["properties"]["type"]["enum"] for b in F.reply_schema(code)["anyOf"]] == [[code], ["other"]]
    assert not set(F.WAVE1_CODES) & set(F.allowed_types())          # no hint: the batch 1 types only, as probed


@pytest.mark.parametrize("code", F.WAVE1_CODES)
def test_every_object_refuses_unknown_keys_and_requires_its_keys(code):
    def walk(schema):
        if isinstance(schema, dict):
            yield schema
            for value in schema.values():
                yield from walk(value)
        elif isinstance(schema, list):
            for value in schema:
                yield from walk(value)
    objects = [s for s in walk(F.reply_schema(code)) if s.get("type") == "object"]
    assert objects
    for obj in objects:
        assert obj["additionalProperties"] is False and set(obj["properties"]) - set(obj["required"]) <= \
            {"alternatives"}


# --- The validator -----------------------------------------------------------------------------------------------------

def test_a_clean_waiver_reads_in_the_value_shape():
    read = check("lien_waiver", **WAIVER)
    assert isinstance(read, V.CheckedRead) and read.doc_type == "lien_waiver"
    assert read.fields["payment_amount"].value == 1845000 and read.fields["through_date"].value == "2026-11-30"
    assert read.fields["signed"].value is True and read.fields["owner_name"] == V.CheckedValue(None, None, None, False)


def test_found_false_is_never_a_value():
    read = check("lien_waiver", **dict(WAIVER, disputed_amount={"value": "1250.00", "as_printed": "1,250.00",
                                                                "page": 1, "found": False}))
    assert read.fields["disputed_amount"].value is None and not read.fields["disputed_amount"].found


@pytest.mark.parametrize("over", [
    {"bank_name": v("First Bank")},                                       # a key that is not in the field list
    {"claimant_name": dict(v("Apex"), confidence="high")},                # a key that is not in the value shape
    {"payment_amount": v(18450)},                                         # not text
    {"waiver_type": v("partial_release")},                                # not one of the choices
])
def test_schema_refusals_on_a_waiver(over):
    failure = check("lien_waiver", **dict(WAIVER, **over))
    assert isinstance(failure, V.ReadFailure) and failure.kind == V.SCHEMA and failure.retry_allowed


def test_an_unknown_key_in_a_row_or_a_group_is_refused():
    item = dict(row("vendor_statement", "items", reference="INV-1", amount="10.00"), routing="x")
    assert check("vendor_statement", items=[item]).kind == V.SCHEMA
    aging = {name: nf() for name in ("current", "days_1_30", "days_31_60", "days_61_90", "over_90", "extra")}
    assert check("vendor_statement", aging=aging).kind == V.SCHEMA


@pytest.mark.parametrize("doc, over", [
    ("lien_waiver", {"maker_of_check": v("021000021")}),                                  # a routing number
    ("lien_waiver", {"maker_of_check": v("Harbor Ridge, acct 4417 0099 1234 5")}),          # an account number
    ("lien_waiver", {"signer_title": v("PM", "PM 4111 1111 1111 1111")}),                  # a card number, printed
    # Build prompt 26 item 4: an identifier field whose printed text carries a routing-style label still refuses.
    ("lien_waiver", {"check_number": v("021000021", "ABA 021000021")}),
    ("lien_waiver", {"check_number": v("021000021", "Routing no. 021000021")}),
    ("lien_waiver", {"check_number": v("4417009912345", "Acct# 4417009912345")}),
    ("insurance_certificate", {"policies": [row("insurance_certificate", "policies",
                                                policy_number="Account 000123456789")]}),
    ("insurance_certificate", {"license_number": v("DE89370400440532", "IBAN DE89370400440532")}),
    ("sub_pay_application", {"application_number": v("021000021", "SWIFT/ABA 021000021")}),
    ("vendor_statement", {"items": [row("vendor_statement", "items", reference="ABA 021-000-021",
                                        amount="48000.00")]}),
    ("vendor_statement", {"customer_number_at_vendor": v("123456789012")}),
    ("sub_pay_application", {"lines": [row("sub_pay_application", "lines", item_number="1",
                                           description="Remit to account 987654321")]}),
])
def test_a_value_shaped_like_a_bank_number_refuses_the_reply(doc, over):
    failure = check(doc, **over)
    assert isinstance(failure, V.ReadFailure) and failure.kind == V.SCHEMA and failure.retry_allowed
    assert failure.retry_note == "Your reply had a bank account, routing or card number; leave those out."
    assert not any(ch.isdigit() for ch in failure.detail.split(":", 1)[1])       # the path only, never the number
    assert check(doc, attempt=2, **over).retry_allowed is False


@pytest.mark.parametrize("doc, over", [
    ("lien_waiver", {"job_location": v("1200 Shore Rd, Tacoma WA 98402-1234")}),           # ZIP+4
    ("lien_waiver", {"signer_title": v("Office 253-555-0142")}),                            # a phone number
    ("lien_waiver", {"check_number": v("10482")}),
    ("insurance_certificate", {"policies": [row("insurance_certificate", "policies", policy_number="CGL-448213",
                                                aggregate_limit="100000000.00")]}),         # money is not looked at
    ("vendor_statement", {"customer_number_at_vendor": v("HRB-0042")}),
    # Build prompt 26 item 4: long printed identifiers on these forms are not bank numbers.
    ("lien_waiver", {"check_number": v("021000021")}),
    ("lien_waiver", {"check_number": v("0004417009912", "Check No. 0004417009912")}),
    ("insurance_certificate", {"policies": [row("insurance_certificate", "policies",
                                                policy_number="000123456789")]}),
    ("insurance_certificate", {"policies": [row("insurance_certificate", "policies",
                                                policy_number="7701 2234 5567 8")]}),
    ("insurance_certificate", {"license_number": v("123456789", "Lic. No. 123456789")}),
    ("sub_pay_application", {"application_number": v("2026110001", "Application No. 2026110001")}),
    ("lien_waiver", {"check_number": v("10482", "ABA check 10482")}),             # a label, but no bank shape
])
def test_ordinary_numbers_are_not_bank_numbers(doc, over):
    assert isinstance(check(doc, **over), V.CheckedRead)


@pytest.mark.parametrize("name", ["maker_of_check", "signer_name", "signer_title", "claimant_name"])
def test_every_other_text_field_keeps_the_bank_number_rule(name):
    failure = check("lien_waiver", **{name: v("123456789")})
    assert isinstance(failure, V.ReadFailure) and failure.retry_note == V.RETRY_NOTES[V.BANK_REASON]


def test_the_identifier_fields_are_exactly_the_four():
    assert V.IDENTIFIER_FIELDS == {"policy_number", "license_number", "application_number", "check_number"}


@pytest.mark.parametrize("label", ["routing", "ROUTING #", "ABA", "account", "Accounts", "acct", "IBAN", "Swift"])
def test_each_routing_style_label_refuses_an_identifier(label):
    failure = check("lien_waiver", check_number=v("021000021", f"{label} 021000021"))
    assert isinstance(failure, V.ReadFailure) and failure.retry_note == V.RETRY_NOTES[V.BANK_REASON]


def test_a_bank_number_reply_is_retried_once_then_read():
    bad = reply("lien_waiver", **dict(WAIVER, check_number=v("021000021", "ABA 021000021")))
    good = reply("lien_waiver", **WAIVER)
    provider = FakeProvider([bad, good])
    outcome = read_document(provider, b"%PDF-1.4 made up", "application/pdf", today=TODAY, type_hint="lien_waiver")
    assert outcome.ok and outcome.attempts == 2
    assert provider.calls[1].retry_note == V.RETRY_NOTES[V.BANK_REASON]


def test_batch1_types_keep_their_rules():
    bill = {e.name: ([] if isinstance(e, F.ListField) else nf()) for e in F.VENDOR_BILL.fields}
    bill.update(document_kind=v("invoice"), vendor_name=v("Acme"), total=v("10.00"),
                vendor_address=v("PO Box 1, call 555-201-4400 or 800 555 0100 1"))
    assert isinstance(V.validate_reply(json.dumps({"type": "vendor_bill", "fields": bill})), V.CheckedRead)


def test_rows_lists_and_groups_convert():
    read = check("vendor_statement",
                 vendor_name=v("Cascade Electric Supply, Inc."), statement_date=v("2026-11-30"),
                 opening_balance=v("1800.00"), closing_balance=v("4363.98", "$4,363.98"),
                 aging={"current": v("2343.98"), "days_1_30": v("2020.00"), "days_31_60": nf(), "days_61_90": nf(),
                        "over_90": nf()},
                 items=[row("vendor_statement", "items", date="2026-11-10", reference="PMT 10422", kind="payment",
                            amount="(1,800.00)"),
                        row("vendor_statement", "items", reference="X", kind="refund", amount="5.00")])
    items = read.fields["items"]
    assert items[0]["amount"].value == -180000 and items[0]["kind"].value == "payment"
    assert items[1]["kind"].value is None and V.UNREADABLE in items[1]["kind"].issues     # a choice not on the list
    assert read.fields["aging"]["current"].value == 234398 and read.fields["aging"]["over_90"].found is False


def test_text_is_cleaned_and_cut():
    read = check("lien_waiver", **dict(WAIVER, claimant_name=v("Apex‮ Electric\x07"),
                                       signer_title=v("x" * 150)))
    assert read.fields["claimant_name"].value == "Apex Electric"
    assert len(read.fields["signer_title"].value) == 100 and V.CUT in read.fields["signer_title"].issues


def test_a_wave1_read_of_type_other_is_accepted_under_the_hint():
    read = V.validate_reply(json.dumps({"type": "other", "fields": {}}), type_hint="vendor_statement")
    assert isinstance(read, V.CheckedRead) and read.doc_type == "other"


# --- The provider forms --------------------------------------------------------------------------------------------------

def test_claude_is_sent_the_contract_form_for_a_wave1_type_with_its_choices_in_the_guide():
    _, body = CL.ClaudeReader("m-1", FakeKeyStore("k")).build_request(F.reply_schema("lien_waiver"), b"%PDF-1.4 x",
                                                                       "application/pdf", "lien_waiver")
    schema = body["output_config"]["format"]["schema"]["properties"]["document"]
    assert schema["properties"]["type"]["type"] == "string"
    assert list(schema["properties"]["fields"]["properties"]) == CONTRACT["lien_waiver"]
    guide = body["system"][1]["text"]
    assert "When type is lien_waiver:" in guide and "conditional_progress" in guide
    assert body["messages"][0]["content"][-1]["text"].startswith("The person dropped this file where a lien waiver")
    assert SF.accepted_form("claude", "lien_waiver") is None


GRAMMAR_400 = (400, json.dumps({"type": "error", "error": {"type": "invalid_request_error",
                                                           "message": "The compiled grammar is too large"}}).encode())


class Recorder:
    def __init__(self, *answers):
        self.answers, self.bodies = list(answers), []

    def __call__(self, method, url, headers, body, timeout):
        self.bodies.append(json.loads(body))
        return self.answers.pop(0)


def claude_answer(document):
    return 200, json.dumps({"content": [{"type": "text", "text": json.dumps({"document": document})}],
                            "stop_reason": "end_turn", "usage": {"input_tokens": 9, "output_tokens": 3}}).encode()


def claude_fields(doc, **over):
    """A Claude-shaped reply: every value text, "" and page 0 when not found."""
    out = {}
    for entry in F.DOCUMENT_TYPES[doc].fields:
        if isinstance(entry, F.ListField):
            out[entry.name] = over.get(entry.name, [])
        elif isinstance(entry, F.GroupField):
            out[entry.name] = {f.name: {"value": "", "as_printed": "", "page": 0, "found": False}
                               for f in entry.item_fields}
        else:
            value = over.get(entry.name)
            out[entry.name] = {"value": value, "as_printed": value, "page": 1, "found": True} if value is not None \
                else {"value": "", "as_printed": "", "page": 0, "found": False}
    return out


def test_a_grammar_refusal_on_a_wave1_type_is_sent_once_more_as_plain_json():
    document = {"type": "vendor_statement",
                "fields": claude_fields("vendor_statement", vendor_name="Ridge Electric Wholesale",
                                        statement_date="2026-11-30", closing_balance="2518.50")}
    transport = Recorder(GRAMMAR_400, claude_answer(document))
    outcome = read_document(CL.ClaudeReader("m-1", FakeKeyStore("k"), transport=transport), b"%PDF-1.4 x",
                            "application/pdf", today=TODAY, type_hint="vendor_statement")
    assert outcome.ok and outcome.result.fields["closing_balance"].value == 251850
    assert outcome.result.fields["aging"] is None                       # nothing found in the group: no aging
    first, second = transport.bodies
    assert "output_config" in first and "output_config" not in second
    assert second["system"][-1]["text"].startswith(CLAUDE_SCHEMA_TEXT)
