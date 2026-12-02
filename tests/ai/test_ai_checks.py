"""The check count ("All match" / "N to check") and the checks that need only the read."""
import json

from modules.ai import checks as C
from modules.ai import fields as F
from modules.ai import validator as V
from modules.ai.reader import checks_for, summary_for


def v(value, printed=None, **extra):
    return {"value": value, "as_printed": printed, "page": 1, "found": True, **extra}


def nf():
    return {"value": None, "as_printed": None, "page": None, "found": False}


def line(qty, price, amount):
    """A compact line (build prompt 7)."""
    return {"description": "x", "item_code": "", "quantity": qty, "unit": "", "unit_price": price, "amount": amount,
            "page": 1}


def bill(**over):
    fields = {e.name: nf() for e in F.VENDOR_BILL.fields}
    fields.update(document_kind=v("invoice"), vendor_name=v("Sunbelt"), bill_number=v("1"),
                  bill_date=v("2026-11-12"), total=v("100.00"), lines=[line("2", "50", "100.00")])
    fields.update(over)
    return V.validate_reply(json.dumps({"type": "vendor_bill", "fields": fields}))


def codes(read):
    return sorted(c.code for c in checks_for(read))


def test_no_checks_is_all_match():
    summary = C.summarize([])
    assert summary.label == "All match" and summary.count == 0 and summary.all_match and summary.reasons == ()


def test_the_label_is_a_count_with_the_reasons_in_order():
    a, b = C.Check("a", "x", "First reason."), C.Check("b", "y", "Second reason.")
    summary = C.summarize([a, b, a])
    assert summary.label == "2 to check" and summary.reasons == ("First reason.", "Second reason.")
    assert C.summarize([a]).label == "1 to check"


def test_the_summary_has_no_place_for_model_confidence():
    assert set(C.CheckSummary.__dataclass_fields__) == {"label", "count", "reasons", "checks"}
    assert set(C.Check.__dataclass_fields__) == {"code", "field", "reason"}


def test_a_clean_bill_is_all_match():
    assert summary_for(bill()).label == "All match"


def test_lines_tax_and_freight_must_add_up_to_the_total():
    assert codes(bill(total=v("101.00"))) == ["total_math"]
    good = bill(tax_amount=v("8.25"), freight_amount=v("1.75"), total=v("110.00"))
    assert codes(good) == []


def test_quantity_times_unit_price_must_equal_the_line_amount():
    assert codes(bill(lines=[line("3", "50", "100.00")])) == ["line_math"]
    assert codes(bill(lines=[line("3", "33.3333", "100.00")])) == []     # 99.9999 rounds half up to 100.00


def test_a_total_with_an_unreadable_line_cannot_be_checked():
    assert codes(bill(lines=[line("2", "50", "abc")])) == ["total_unchecked", "unreadable"]


def test_with_no_lines_the_subtotal_is_used():
    assert codes(bill(lines=[], subtotal=v("90.00"), tax_amount=v("10.00"))) == []
    assert codes(bill(lines=[], subtotal=nf())) == ["total_unchecked"]


def test_a_statement_or_quote_is_not_a_bill():
    for kind in ("statement", "quote", "order_confirmation", "other"):
        assert codes(bill(document_kind=v(kind))) == ["not_a_bill"]
    assert codes(bill(document_kind=v("credit"), total=v("(100.00)"), lines=[line("-2", "50", "(100.00)")])) == []


def test_a_required_value_not_found_is_checked():
    assert codes(bill(bill_number=nf(), total=nf())) == ["required_missing", "required_missing"]


def test_issues_on_values_become_checks():
    found = checks_for(bill(vendor_name=v("x" * 900), bill_date=v("2026-03-04", "03/04/2026",
                                                                   alternatives=["2026-04-03"])))
    assert sorted((c.code, c.field) for c in found) == [("ambiguous_date", "bill_date"), ("cut", "vendor_name")]


def test_ticket_notes_become_questions_for_the_pm():
    fields = {e.name: nf() for e in F.DELIVERY_TICKET.fields}
    fields.update(document_kind=v("delivery_ticket"), vendor_name=v("S"), ticket_number=v("1"),
                  delivery_date=v("2026-11-06"), ready_mix=None, notes_on_ticket=v("2 bent"),
                  lines=[{"description": "rail", "item_code": "", "quantity_delivered": "38", "unit": "",
                          "quantity_ordered": "40", "quantity_backordered": "", "condition_note": "bent", "page": 1}])
    read = V.validate_reply(json.dumps({"type": "delivery_ticket", "fields": fields}))
    assert codes(read) == ["condition_note", "ticket_note"]


def test_other_type_is_one_check():
    read = V.validate_reply(json.dumps({"type": "other", "fields": {}}))
    assert codes(read) == ["other_type"]


def test_check_reasons_never_carry_document_values():
    read = bill(vendor_name=v("ACME-SECRET " * 100), total=v("999.99"))
    for check in checks_for(read):
        assert "ACME" not in check.reason and "999" not in check.reason
