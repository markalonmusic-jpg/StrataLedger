"""Reader field sets and the schema they produce (contract sections 1 to 4)."""
import json

import pytest

from modules.ai import fields as F

CONTRACT_FIELDS = {
    "vendor_bill": {"document_kind", "vendor_name", "vendor_address", "bill_number", "bill_date", "due_date",
                    "terms_text", "po_number", "job_reference", "currency", "subtotal", "tax_amount",
                    "freight_amount", "total", "lines"},
    "delivery_ticket": {"document_kind", "vendor_name", "ticket_number", "delivery_date", "po_number", "deliver_to",
                        "job_reference", "received_by_name", "notes_on_ticket", "lines", "ready_mix"},
    "vendor_intake": {"document_kind", "name_line_1", "business_name", "tax_classification", "llc_tax_class",
                      "address", "city", "state", "postal_code", "tin_type", "tin", "signed", "signature_date",
                      "contact_name", "email", "phone", "remit_to_address", "requested_terms_text"},
}


def _walk(schema):
    yield schema
    if isinstance(schema, dict):
        for value in schema.values():
            yield from _walk(value)
    elif isinstance(schema, list):
        for value in schema:
            yield from _walk(value)


@pytest.mark.parametrize("code", sorted(CONTRACT_FIELDS))
def test_each_field_set_matches_the_contract(code):
    assert {e.name for e in F.DOCUMENT_TYPES[code].fields} == CONTRACT_FIELDS[code]


def test_bill_and_ticket_lines_and_ready_mix_match_the_contract():
    bill_lines = next(e for e in F.VENDOR_BILL.fields if e.name == "lines")
    assert [f.name for f in bill_lines.item_fields] == ["description", "item_code", "quantity", "unit",
                                                        "unit_price", "amount"]
    ticket = {e.name: e for e in F.DELIVERY_TICKET.fields}
    assert [f.name for f in ticket["lines"].item_fields] == [
        "description", "item_code", "quantity_delivered", "unit", "quantity_ordered", "quantity_backordered",
        "condition_note"]
    assert [f.name for f in ticket["ready_mix"].item_fields] == ["mix", "yards", "batch_time", "truck_number"]


def test_no_field_anywhere_for_a_bank_account_routing_or_card_number():
    for name in F.all_field_names():
        assert not any(word in name for word in ("bank", "routing", "card", "account", "iban", "swift")), name


def test_a_tax_id_is_asked_for_only_on_the_vendor_intake_form():
    tax_fields = [(doc.code, e.name) for doc in F.DOCUMENT_TYPES.values() for e in doc.fields
                  if getattr(e, "kind", None) == F.TAX_ID]
    assert tax_fields == [("vendor_intake", "tin")]


def test_every_object_in_the_schema_refuses_unknown_keys_and_requires_its_keys():
    schema = F.reply_schema()
    objects = [s for s in _walk(schema) if isinstance(s, dict) and s.get("type") == "object"]
    assert objects
    for obj in objects:
        assert obj["additionalProperties"] is False
        required = set(obj["required"])
        optional = set(obj["properties"]) - required
        assert optional <= {"alternatives"}, optional


def test_the_schema_has_no_place_for_confidence_accounts_jobs_or_approvals():
    keys = {key for s in _walk(F.reply_schema()) if isinstance(s, dict) and isinstance(s.get("properties"), dict)
            for key in s["properties"]}
    forbidden = {"confidence", "score", "gl_account", "account", "account_id", "cost_code", "job_id", "vendor_code",
                 "vendor_id", "po_match", "duplicate", "is_duplicate", "approve", "approved", "post", "posted",
                 "action", "instructions"}
    assert keys and not keys & forbidden
    assert not [k for k in keys if "confidence" in k or "approv" in k]


def test_the_per_value_shape():
    schema = F.value_schema(F.Field("total", F.MONEY))
    assert set(schema["properties"]) == {"value", "as_printed", "page", "found", "alternatives"}
    assert schema["required"] == ["value", "as_printed", "page", "found"]


def test_a_type_hint_narrows_the_reply_to_that_type_or_other():
    assert F.allowed_types("vendor_bill") == ("vendor_bill", "other")
    hinted = F.reply_schema("vendor_bill")
    assert [s["properties"]["type"]["enum"] for s in hinted["anyOf"]] == [["vendor_bill"], ["other"]]
    assert F.allowed_types() == ("vendor_bill", "delivery_ticket", "vendor_intake", "other")
    with pytest.raises(ValueError):
        F.allowed_types("approve_bill")


def test_the_schema_is_plain_json():
    assert json.loads(json.dumps(F.reply_schema())) == F.reply_schema()


def test_enum_choices_are_in_the_schema():
    schema = F.type_schema("vendor_intake")
    classification = schema["properties"]["fields"]["properties"]["tax_classification"]
    assert classification["properties"]["value"]["anyOf"][0]["enum"] == list(F.TAX_CLASSIFICATIONS)
