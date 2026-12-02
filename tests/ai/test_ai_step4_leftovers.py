"""Build prompt 6, part A: four leftovers from the review of ea99f8d (2026-12-01)."""
import json

import pytest

from modules.ai import fields as F
from modules.ai import statement as S
from modules.ai import statement_validator as SV
from modules.ai import validator as V
from modules.ai.provider import FakeProvider
from modules.ai.serialize import to_fields_json
from tests.ai.test_ai_live_fixes import NOV, TODAY, nf, pdf, read, statement_header, statement_lines, v

LINE = dict(description="x", amount="1.00", direction="in", check_number="", balance_after="", page=1)


# --- A1. No tin read: a bare 9-digit number in any other field is masked -------------------------------------------

@pytest.mark.parametrize("field, text, masked", [
    ("name_line_1", "Abraham Lincoln 123456789", "Abraham Lincoln ***-**-6789"),
    ("address", "100 Main St\n987654321", "100 Main St\n***-**-4321"),
    ("contact_name", "987654321", "***-**-4321"),
    ("address", "1234567890 Main St", "1234567890 Main St"),          # ten digits are not a tax ID
    ("address", "12345678 Main St", "12345678 Main St"),              # eight neither
    ("postal_code", "62701-1234", "62701-1234"), ("phone", "555-123-4567", "555-123-4567")])
def test_with_no_tin_read_a_bare_nine_digit_number_is_masked(field, text, masked):
    result = read(tin=nf(), **{field: v(text)})
    assert (result.fields[field].value, result.fields[field].as_printed) == (masked, masked)


def test_with_a_tin_read_another_bare_nine_digit_number_is_left():
    result = read(tin=v("123456789"), address=v("Unit 987654321"))
    assert result.fields["address"].value == "Unit 987654321"


@pytest.mark.parametrize("tin", [v(None, "smudge"), v("12345")])
def test_a_tin_found_but_not_read_or_too_short_does_not_mask_bare_numbers(tin):
    """The owner's rule is "when the tin was not read"; a short or unreadable tin is a question (step 4 plan)."""
    result = read(tin=tin, address=v("Unit 987654321"))
    expected = "Unit ***-**-4321" if result.fields["tin"].value is None else "Unit 987654321"
    assert result.fields["address"].value == expected


# --- A2. SSN-shaped text is masked on every document type -----------------------------------------------------------

@pytest.mark.parametrize("text, masked", [
    ("Ref 123-45-6789", "Ref ***-**-6789"), ("123 45 6789", "***-**-6789"),
    ("EIN 12-3456789", "EIN 12-3456789"),                              # EIN-shaped text on a bill stays
    ("Invoice 1234-56-789", "Invoice 1234-56-789")])
def test_a_bill_masks_ssn_shaped_text_only(text, masked):
    result = read(F.VENDOR_BILL, vendor_name=v(text, f"Printed: {text}"))
    value = result.fields["vendor_name"]
    assert value.value == masked and value.as_printed == f"Printed: {masked}"
    assert to_fields_json(result, include_tax_id=False)["fields"]["vendor_name"]["value"] == masked


def test_a_bill_lines_and_a_tickets_fields_are_masked_too():
    line = {f.name: "" for f in F.VENDOR_BILL.fields[-1].item_fields}
    line.update(description="Labor for 123-45-6789", page=1)     # a compact line (build prompt 7)
    bill = read(F.VENDOR_BILL, lines=[line])
    assert bill.fields["lines"][0]["description"].value == "Labor for ***-**-6789"
    ticket = read(F.DELIVERY_TICKET, notes_on_ticket=v("Driver 123-45-6789, EIN 12-3456789"))
    assert ticket.fields["notes_on_ticket"].value == "Driver ***-**-6789, EIN 12-3456789"


def test_money_and_dates_are_untouched_by_the_ssn_mask():
    result = read(F.VENDOR_BILL, total=v("4605.00", "$4,605.00"), bill_date=v("2026-11-06", "Nov 6, 2026"))
    assert result.fields["total"].value == 460500 and result.fields["bill_date"].value == "2026-11-06"


def test_a_statement_header_and_line_description_are_masked():
    header = SV.validate_header(statement_header(institution_name=v("Bank 123-45-6789")), today=TODAY)
    assert header.fields["institution_name"].value == "Bank ***-**-6789"
    raw = json.dumps({"type": "bank_statement_lines", "lines": [dict(LINE, date="2026-11-13",
                                                                       description="IRS 123 45 6789 EIN 12-3456789")]})
    assert SV.validate_lines(raw, (1, 1), today=TODAY)[0].description == "IRS ***-**-6789 EIN 12-3456789"


# --- A3. A line date that fits neither reading gets one reason ------------------------------------------------------

def test_a_line_date_outside_the_period_either_way_is_one_reason():
    header = statement_header(1, ending_balance=v("11.00"))
    part = json.dumps({"type": "bank_statement_lines", "lines": [dict(LINE, date="2026-03-04")]})
    result = S.read_statement(FakeProvider([header, part]), pdf(), "application/pdf", today=TODAY, account_last4="1234")
    assert result.ok and [(r.code, r.message) for r in result.statement.reasons] == [
        ("date_outside_period", "The date of line 1 is outside the statement period, read either way.")]


def test_a_line_outside_the_period_that_cannot_be_swapped_keeps_the_usual_reason():
    header = statement_header(1, ending_balance=v("11.00"))
    part = json.dumps({"type": "bank_statement_lines", "lines": [dict(LINE, date="2026-03-14")]})
    result = S.read_statement(FakeProvider([header, part]), pdf(), "application/pdf", today=TODAY, account_last4="1234")
    assert [r.message for r in result.statement.reasons] == [
        "The line of 2026-03-14 for 1.00 is outside the statement period."]


# --- A4. One day above 12 fixes the order for the whole statement ---------------------------------------------------

def test_a_day_above_12_on_any_line_fixes_the_order_for_every_line():
    lines = SV.settle_line_dates(statement_lines("2026-03-11", "2026-11-04", "2026-11-13"), NOV)
    assert [(line.date, line.issues) for line in lines] == [
        ("2026-03-11", ()), ("2026-11-04", ()), ("2026-11-13", ())]


def test_without_a_day_above_12_the_period_rule_applies():
    lines = SV.settle_line_dates(statement_lines("2026-03-11", "2026-11-04", "2026-11-12"), NOV)
    assert [(line.date, line.issues) for line in lines] == [
        ("2026-11-03", ()), ("2026-11-04", ()), ("2026-11-12", ())]


def test_the_day_above_12_can_be_on_another_page_part():
    header = statement_header(4, ending_balance=v("12.00"))            # pages 1 to 3, then page 4
    first = json.dumps({"type": "bank_statement_lines", "lines": [dict(LINE, date="2026-03-11")]})
    second = json.dumps({"type": "bank_statement_lines", "lines": [dict(LINE, date="2026-11-20", page=4)]})
    fake = FakeProvider([header, first, second])
    result = S.read_statement(fake, pdf(), "application/pdf", today=TODAY, account_last4="1234")
    assert [call.pages for call in fake.calls] == [None, (1, 3), (4, 4)]
    assert result.ok and [line.date for line in result.statement.lines] == ["2026-03-11", "2026-11-20"]
    assert [r.code for r in result.statement.reasons] == ["date_outside_period"]


def test_no_lines_settle_to_no_lines():
    assert SV.settle_line_dates([], NOV) == []
