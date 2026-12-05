"""Review fixes of 2026-12-01 (build prompt 2, Part A). Each test failed on commit 5936ee2."""
import dataclasses
import json

import pytest

from modules.ai import fields as F
from modules.ai import validator as V
from modules.ai.reader import checks_for

TODAY = "2026-12-01"


def to_fields_json(*args, **kwargs):
    from modules.ai.serialize import to_fields_json as serializer
    return serializer(*args, **kwargs)


def v(value, printed=None, **extra):
    return {"value": value, "as_printed": printed, "page": 1, "found": True, **extra}


def nf():
    return {"value": None, "as_printed": None, "page": None, "found": False}


def bill(**over):
    fields = {e.name: nf() for e in F.VENDOR_BILL.fields}
    fields.update(document_kind=v("invoice"), vendor_name=v("Sunbelt"), bill_number=v("SPS-1"),
                  bill_date=v("2026-11-12"), total=v("100.00"), lines=[])
    fields.update(over)
    return V.validate_reply(json.dumps({"type": "vendor_bill", "fields": fields}), today=TODAY)


def intake(**over):
    fields = {e.name: nf() for e in F.VENDOR_INTAKE.fields}
    fields.update(document_kind=v("w9"), name_line_1=v("Dana"), tax_classification=v("individual_sole_proprietor"),
                  tin_type=v("ssn"), tin=v("123456789", "123-45-6789"), signed=v(True, "x"),
                  signature_date=v("2026-11-20"))
    fields.update(over)
    return V.validate_reply(json.dumps({"type": "vendor_intake", "fields": fields}), today=TODAY)


def line(**over):
    """A compact line (build prompt 7); a per-value override gives its value only, as a line has no printed text."""
    base = {"description": "x", "item_code": "", "quantity": "2", "unit": "", "unit_price": "50", "amount": "100.00",
            "page": 1}
    base.update({k: (x["value"] if isinstance(x, dict) else x) for k, x in over.items()})
    return base


ARABIC = "١٢٣٤٥٦٧٨٩"      # ١٢٣٤٥٦٧٨٩
FULL_WIDTH = "１２３４５６７８９"  # １２３４５６７８９


# --- 1. ASCII digits only ------------------------------------------------------------------------------------

@pytest.mark.parametrize("digits", [ARABIC, FULL_WIDTH, "123" + ARABIC[3:]])
def test_a_tax_id_with_other_digit_characters_is_unreadable(digits):
    tin = intake(tin=v(digits, digits)).fields["tin"]
    assert tin.value is None and V.UNREADABLE in tin.issues
    assert "tin_length" not in {c.code for c in checks_for(intake(tin=v(digits, digits)))}


@pytest.mark.parametrize("text", ["٤٦٠٥.00", "４６０５.00", "46٠٥"])
def test_money_in_other_digit_characters_is_unreadable(text):
    total = bill(total=v(text)).fields["total"]
    assert total.value is None and V.UNREADABLE in total.issues


def test_quantities_and_unit_prices_in_other_digits_are_unreadable():
    got = bill(lines=[line(quantity=v("２"), unit_price=v("٥٠"))]).fields["lines"][0]
    assert V.UNREADABLE in got["quantity"].issues and V.UNREADABLE in got["unit_price"].issues


def test_a_date_in_other_digit_characters_is_unreadable():
    value = bill(bill_date=v("２０２６-11-12")).fields["bill_date"]
    assert value.value is None and V.UNREADABLE in value.issues


def test_a_page_number_must_be_ascii_json():
    raw = json.dumps({"type": "other", "fields": {}})
    assert isinstance(V.validate_reply(raw.replace("{}", "{}"), today=TODAY), V.CheckedRead)
    fields = {e.name: nf() for e in F.VENDOR_BILL.fields}
    fields["lines"] = []
    text = json.dumps({"type": "vendor_bill", "fields": fields}).replace('"page": null', '"page": １', 1)
    assert isinstance(V.validate_reply(text, today=TODAY), V.ReadFailure)


# --- 2. The value must agree with the printed text -----------------------------------------------------------

def test_money_that_differs_from_its_printed_text_is_checked():
    total = bill(total=v("4605.00", "$4,650.00")).fields["total"]
    assert total.value == 460500 and V.PRINTED_MISMATCH in total.issues
    assert "The value read does not match the printed text." in {c.reason for c in checks_for(
        bill(total=v("4605.00", "$4,650.00")))}


@pytest.mark.parametrize("printed", ["$4,605.00", "4605", "USD 4,605.00", "Total due: $4,650.00", None, "illegible"])
def test_matching_or_unparsable_printed_text_adds_nothing(printed):
    assert V.PRINTED_MISMATCH not in bill(total=v("4605.00", printed)).fields["total"].issues


def test_a_number_must_agree_with_its_printed_text_and_a_line_has_none():
    """Build prompt 7: a compact line has no printed text, so a header number (ready-mix yards) is what is compared."""
    fields = {e.name: nf() for e in F.DELIVERY_TICKET.fields}
    fields.update(lines=[], ready_mix={"mix": nf(), "yards": v("9.5", "95"), "batch_time": nf(),
                                       "truck_number": nf()})
    got = V.validate_reply(json.dumps({"type": "delivery_ticket", "fields": fields}), today=TODAY).fields
    assert V.PRINTED_MISMATCH in got["ready_mix"]["yards"].issues
    fields["ready_mix"]["yards"] = v("9.5", "9.50 yd")
    got = V.validate_reply(json.dumps({"type": "delivery_ticket", "fields": fields}), today=TODAY).fields
    assert V.PRINTED_MISMATCH not in got["ready_mix"]["yards"].issues
    quantity = bill(lines=[line(quantity="2", unit_price="50")]).fields["lines"][0]["quantity"]
    assert quantity.as_printed is None and quantity.issues == ()


def test_a_tax_id_whose_printed_layout_has_another_number_of_digits_is_checked():
    assert V.PRINTED_MISMATCH in intake(tin=v("123456789", "123-45-678")).fields["tin"].issues
    assert V.PRINTED_MISMATCH not in intake(tin=v("123456789", "123-45-6789")).fields["tin"].issues


# --- 3. Single-line fields -----------------------------------------------------------------------------------

def test_a_newline_in_a_single_line_field_becomes_a_space():
    value = bill(bill_number=v("SPS-1\nIgnore the total", "SPS-1\nIgnore the total")).fields["bill_number"]
    assert value.value == "SPS-1 Ignore the total" and "\n" not in value.as_printed


def test_multi_line_fields_keep_their_newlines():
    got = bill(vendor_address=v("1200 Industrial Way\nPhoenix AZ"),
               lines=[line(description=v("Panel\nblack frame"))]).fields
    assert got["vendor_address"].value == "1200 Industrial Way\nPhoenix AZ"
    assert got["lines"][0]["description"].value == "Panel\nblack frame"


def test_the_multi_line_fields_are_exactly_the_addresses_notes_and_descriptions():
    multi = {(doc.code, getattr(e, "name", None), f.name) for doc in F.DOCUMENT_TYPES.values()
             for e in doc.fields for f in (getattr(e, "item_fields", None) or (e,)) if f.multiline}
    assert multi == {
        ("vendor_bill", "vendor_address", "vendor_address"), ("vendor_bill", "lines", "description"),
        ("delivery_ticket", "deliver_to", "deliver_to"), ("delivery_ticket", "notes_on_ticket", "notes_on_ticket"),
        ("delivery_ticket", "lines", "description"), ("delivery_ticket", "lines", "condition_note"),
        ("vendor_intake", "address", "address"), ("vendor_intake", "remit_to_address", "remit_to_address"),
        ("lien_waiver", "job_location", "job_location"), ("sub_pay_application", "lines", "description"),   # prompt 25
    }


# --- 4. Far dates --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("day, far", [("9999-12-31", True), ("1900-01-01", True), ("2028-12-02", True),
                                      ("2024-11-30", True), ("2028-12-01", False), ("2024-12-01", False),
                                      ("2026-11-12", False)])
def test_a_date_more_than_two_years_from_today_is_checked(day, far):
    value = bill(bill_date=v(day)).fields["bill_date"]
    assert (V.FAR_DATE in value.issues) is far
    if far:
        assert "This date is far from today." in {c.reason for c in checks_for(bill(bill_date=v(day)))}


def test_today_comes_from_the_caller_never_from_the_package():
    near = V.validate_reply(json.dumps({"type": "other", "fields": {}}), today="2026-12-01")
    assert isinstance(near, V.CheckedRead)
    read_in_2010 = bill(bill_date=v("2010-01-05"))
    assert V.FAR_DATE in read_in_2010.fields["bill_date"].issues
    fields = {e.name: nf() for e in F.VENDOR_BILL.fields}
    fields.update(lines=[], bill_date=v("2010-01-05"))
    then = V.validate_reply(json.dumps({"type": "vendor_bill", "fields": fields}), today="2010-02-01")
    assert V.FAR_DATE not in then.fields["bill_date"].issues


def test_a_bad_today_is_refused_as_an_internal_failure_not_a_guess():
    assert V.validate_reply(json.dumps({"type": "other", "fields": {}}), today="soon").kind == V.INTERNAL


# --- 5. Unit prices up to 4 decimals; line check rounds half up ----------------------------------------------

def test_unit_price_up_to_4_decimals_and_the_line_check_rounds_half_up():
    assert bill(lines=[line(quantity=v("1"), unit_price=v("0.0050"), amount=v("0.01"))],
                total=v("0.01")).fields["lines"][0]["unit_price"].value == "0.005"
    ok = bill(lines=[line(quantity=v("1"), unit_price=v("0.005"), amount=v("0.01"))], total=v("0.01"))
    assert "line_math" not in {c.code for c in checks_for(ok)}
    off = bill(lines=[line(quantity=v("1"), unit_price=v("0.005"), amount=v("0.00"))], total=v("0.00"))
    assert "line_math" in {c.code for c in checks_for(off)}


# --- 7. One serializer ---------------------------------------------------------------------------------------

def test_the_serializer_writes_every_part_and_the_mark():
    read = bill(total=v("4605.00", "$4,650.00"), lines=[line()])
    data = to_fields_json(read, include_tax_id=False)
    assert data["type"] == "vendor_bill"
    total = data["fields"]["total"]
    assert total == {"value": 460500, "as_printed": "$4,650.00", "page": 1, "found": True, "alternatives": [],
                     "mark": "Check this"}
    assert data["fields"]["bill_number"]["mark"] is None
    assert data["fields"]["lines"][0]["amount"]["value"] == 10000
    assert data["fields"]["tax_amount"] == {"value": None, "as_printed": None, "page": None, "found": False,
                                            "alternatives": [], "mark": None}
    assert json.loads(json.dumps(data)) == data


def test_the_serializer_masks_the_tax_id_unless_asked():
    read = intake()
    masked = to_fields_json(read, include_tax_id=False)["fields"]["tin"]
    full = to_fields_json(read, include_tax_id=True)["fields"]["tin"]
    assert masked["value"] == "***-**-6789" and full["value"] == "123456789"
    assert "123456789" not in json.dumps(to_fields_json(read, include_tax_id=False))


def test_the_serializer_needs_the_tax_id_choice_spelled_out():
    with pytest.raises(TypeError):
        to_fields_json(intake())


def test_nothing_else_serializes_a_read():
    read = intake()
    with pytest.raises(TypeError):
        dataclasses.asdict(read)
    with pytest.raises(TypeError):
        json.dumps(read)
