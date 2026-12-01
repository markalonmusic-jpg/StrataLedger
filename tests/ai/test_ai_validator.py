"""The validator: untrusted reply in, checked fields or a typed failure out, never an exception."""
import json

import pytest

from modules.ai import fields as F
from modules.ai import validator as V


def v(value, printed=None, page=1, found=True, **extra):
    return {"value": value, "as_printed": printed, "page": page, "found": found, **extra}


def nf():
    return v(None, None, None, False)


def bill_fields(**over):
    fields = {e.name: nf() for e in F.VENDOR_BILL.fields}
    fields["lines"] = []
    fields.update(document_kind=v("invoice"), vendor_name=v("Sunbelt"), bill_number=v("SPS-1"),
                  bill_date=v("2026-11-12"), total=v("100.00"))
    fields.update(over)
    return fields


def reply(fields=None, doc_type="vendor_bill"):
    return json.dumps({"type": doc_type, "fields": bill_fields() if fields is None else fields})


def read(fields=None, **kw):
    result = V.validate_reply(reply(fields), **kw)
    assert isinstance(result, V.CheckedRead), result
    return result


# --- Money ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text, cents", [
    ("4605.00", 460500), ("$4,605.00", 460500), ("4605", 460500), ("4605.5", 460550), ("(120.00)", -12000),
    ("-120.00", -12000), ("120.00-", -12000), ("USD 1,234,567.89", 123456789), ("$ 0.07", 7), (".50", 50),
    ("1,000", 100000),
])
def test_money_text_becomes_integer_cents(text, cents):
    value = read(bill_fields(total=v(text))).fields["total"]
    assert value.value == cents and isinstance(value.value, int) and value.issues == ()


@pytest.mark.parametrize("text", ["1.234,56", "4,60.00", "12.345", "abc", "1e5", "$", "--5", "4605.00 total",
                                  "9" * 30, "1,2345.00"])
def test_money_text_that_is_not_an_amount_is_unreadable_not_guessed(text):
    value = read(bill_fields(total=v(text))).fields["total"]
    assert value.value is None and V.UNREADABLE in value.issues


def test_quantities_and_unit_prices_stay_decimal_text():
    line = {"description": v("Panel"), "item_code": nf(), "quantity": v("6"), "unit": nf(),
            "unit_price": v("$767.5000"), "amount": v("4605.00")}
    got = read(bill_fields(lines=[line])).fields["lines"][0]
    assert got["quantity"].value == "6" and got["unit_price"].value == "767.5" and got["amount"].value == 460500
    too_fine = dict(line, unit_price=v("0.123456"))
    assert V.UNREADABLE in read(bill_fields(lines=[too_fine])).fields["lines"][0]["unit_price"].issues


def test_cents_of_rounds_half_up():
    assert V.cents_of("0.125") == 13 and V.cents_of("-0.125") == -13 and V.cents_of("4605") == 460500


# --- Dates ---------------------------------------------------------------------------------------------------

def test_an_iso_date_is_kept():
    assert read(bill_fields(bill_date=v("2026-11-12", "Nov 12, 2026"))).fields["bill_date"].value == "2026-11-12"


@pytest.mark.parametrize("text", ["11/12/2026", "2026-13-01", "2026-02-30", "yesterday", "2026-1-5"])
def test_a_date_value_that_is_not_iso_is_unreadable(text):
    value = read(bill_fields(bill_date=v(text))).fields["bill_date"]
    assert value.value is None and V.UNREADABLE in value.issues


@pytest.mark.parametrize("order, chosen, other", [("MDY", "2026-03-04", "2026-04-03"),
                                                  ("DMY", "2026-04-03", "2026-03-04")])
def test_an_ambiguous_date_is_read_by_the_company_date_order_and_keeps_its_alternative(order, chosen, other):
    field = v("2026-03-04", "03/04/2026", alternatives=["2026-04-03"])
    value = read(bill_fields(bill_date=field), date_order=order).fields["bill_date"]
    assert value.value == chosen and value.alternatives == (other,) and V.AMBIGUOUS_DATE in value.issues


def test_an_unknown_date_order_is_refused():
    assert isinstance(V.validate_reply(reply(), date_order="YMD"), V.ReadFailure)


# --- Text ----------------------------------------------------------------------------------------------------

def test_control_and_invisible_characters_are_stripped():
    value = read(bill_fields(vendor_name=v("A‮B​C\u0000D\u0007﻿E\tF⁦G"))).fields["vendor_name"]
    assert value.value == "ABCDEFG"


def test_long_text_keeps_newlines():
    fields = {e.name: nf() for e in F.DELIVERY_TICKET.fields}
    fields.update(lines=[], ready_mix=None, document_kind=v("delivery_ticket"),
                  notes_on_ticket=v("short 2\n2 bent"))
    result = V.validate_reply(json.dumps({"type": "delivery_ticket", "fields": fields}))
    assert result.fields["notes_on_ticket"].value == "short 2\n2 bent"


def test_over_long_text_is_cut_and_marked():
    value = read(bill_fields(vendor_name=v("x" * 5000, "x" * 5000))).fields["vendor_name"]
    assert len(value.value) == 200 and len(value.as_printed) == F.AS_PRINTED_MAX and value.issues == (V.CUT,)


def test_too_many_lines_are_cut_and_noted():
    line = {"description": v("x"), "item_code": nf(), "quantity": nf(), "unit": nf(), "unit_price": nf(),
            "amount": nf()}
    result = read(bill_fields(lines=[line] * 250))
    assert len(result.fields["lines"]) == 200 and ("fields.lines", V.CUT) in result.notes


def test_found_false_always_means_no_value():
    value = read(bill_fields(po_number=v("9999", "9999", 1, found=False))).fields["po_number"]
    assert value == V.CheckedValue(None, None, None, False)


def test_found_true_with_no_value_is_unreadable():
    assert read(bill_fields(po_number=v(None, "smudge"))).fields["po_number"].issues == (V.UNREADABLE,)


def test_yes_no_and_choices():
    fields = {e.name: nf() for e in F.VENDOR_INTAKE.fields}
    fields.update(document_kind=v("w9"), signed=v(True), tax_classification=v("llc"), llc_tax_class=v("P"))
    result = V.validate_reply(json.dumps({"type": "vendor_intake", "fields": fields}))
    assert result.fields["signed"].value is True and result.fields["llc_tax_class"].value == "P"


def test_a_tax_id_is_held_masked_and_its_printed_text_becomes_a_layout():
    fields = {e.name: nf() for e in F.VENDOR_INTAKE.fields}
    fields.update(document_kind=v("w9"), tin=v("123-45-6789", "123-45-6789"))
    tin = V.validate_reply(json.dumps({"type": "vendor_intake", "fields": fields})).fields["tin"]
    assert isinstance(tin.value, F.TaxId) and tin.value.reveal() == "123456789"
    assert tin.as_printed == "999-99-9999" and "6789" not in repr(tin).replace("***-**-6789", "")


def test_other_type_has_no_fields():
    result = V.validate_reply(json.dumps({"type": "other", "fields": {}}))
    assert result.doc_type == "other" and result.fields == {}


# --- Structure: refused, with the one retry -----------------------------------------------------------------

REFUSED = [
    ("not json", "Here is the bill", V.NOT_JSON),
    ("a list", "[]", V.SCHEMA),
    ("unknown top key", json.dumps({"type": "vendor_bill", "fields": bill_fields(), "action": "approve"}), V.SCHEMA),
    ("unknown field", json.dumps({"type": "vendor_bill", "fields": bill_fields(bank_account=v("1"))}), V.SCHEMA),
    ("missing field", json.dumps({"type": "vendor_bill",
                                  "fields": {k: x for k, x in bill_fields().items() if k != "total"}}), V.SCHEMA),
    ("unknown type", json.dumps({"type": "approve_bill", "fields": {}}), V.SCHEMA),
    ("confidence", reply(bill_fields(total=v("100.00", confidence=0.9))), V.SCHEMA),
    ("number for text", reply(bill_fields(total=v(100))), V.SCHEMA),
    ("found as text", reply(bill_fields(total=v("1", found="yes"))), V.SCHEMA),
    ("page as bool", reply(bill_fields(total=v("1", page=True))), V.SCHEMA),
    ("page zero", reply(bill_fields(total=v("1", page=0))), V.SCHEMA),
    ("bad choice", reply(bill_fields(document_kind=v("approved"))), V.SCHEMA),
    ("lines not a list", reply(bill_fields(lines={})), V.SCHEMA),
    ("value not an object", reply(bill_fields(total="100.00")), V.SCHEMA),
    ("alternatives too long", reply(bill_fields(bill_date=v("2026-01-01", alternatives=["x"] * 9))), V.SCHEMA),
    ("NaN", reply().replace('"page": 1', '"page": NaN', 1), V.SCHEMA),
    ("duplicate key", reply().replace('{"type": "vendor_bill"', '{"type": "other", "type": "vendor_bill"'), V.SCHEMA),
    ("too large", " " * (V.MAX_REPLY_CHARS + 1), V.TOO_LARGE),
    ("deep nesting", "[" * 100000 + "]" * 100000, V.NOT_JSON),
]


@pytest.mark.parametrize("label, raw, kind", REFUSED, ids=[r[0] for r in REFUSED])
def test_a_reply_that_does_not_match_is_refused_with_one_retry(label, raw, kind):
    first = V.validate_reply(raw)
    assert isinstance(first, V.ReadFailure) and first.kind == kind and first.retry_allowed
    second = V.validate_reply(raw, attempt=2)
    assert not second.retry_allowed and second.message == V.COULD_NOT_READ


def test_a_hint_refuses_another_type():
    assert V.validate_reply(reply(), type_hint="delivery_ticket").kind == V.SCHEMA
    assert V.validate_reply(json.dumps({"type": "other", "fields": {}}), type_hint="vendor_bill").doc_type == "other"


def test_bytes_are_accepted_and_bad_bytes_refused():
    assert isinstance(V.validate_reply(reply().encode("utf-8")), V.CheckedRead)
    assert V.validate_reply(b"\xff\xfe\x00").kind == V.NOT_JSON


@pytest.mark.parametrize("raw", [None, 42, object(), ["x"], {"type": "vendor_bill"}])
def test_the_validator_never_raises(raw):
    assert isinstance(V.validate_reply(raw), V.ReadFailure)


def test_a_failure_carries_no_reply_content():
    secret = "SECRET-VALUE-123"
    raw = reply(bill_fields(total=v(12345), vendor_name=v(secret)))
    failure = V.validate_reply(raw)
    assert secret not in repr(failure) and "12345" not in repr(failure)
    assert failure.detail == "fields.total.value: is not text"
