"""The live W-9 test's fixes (2026-12-01): ambiguous dates from the printed text, placeholder signatures, pages the file
does not have, the tax ID's mask."""
import json

import pytest

from modules.ai import fields as F
from modules.ai import statement as S
from modules.ai import statement_validator as SV
from modules.ai import validator as V
from modules.ai.ai_key import FakeKeyStore
from modules.ai.claude import ClaudeReader
from modules.ai.gemini import GeminiReader
from modules.ai.pages import known_page_count, visible_page_count
from modules.ai.provider import FakeProvider
from modules.ai.reader import read_document, summary_for
from modules.ai.serialize import to_fields_json
from modules.ai.vendor_intake import CHECK_THIS, intake_checks, map_to_new_vendor

TODAY = "2026-12-01"
PNG = b"made-up picture"
MAR_4, APR_3 = "2026-03-04", "2026-04-03"


def v(value, printed=None, page=1, **more):
    return {"value": value, "as_printed": value if printed is None else printed, "page": page, "found": True, **more}


def nf():
    return {"value": None, "as_printed": None, "page": None, "found": False}


def reply(doc=F.VENDOR_INTAKE, **values):
    fields = {}
    for e in doc.fields:
        fields[e.name] = [] if isinstance(e, F.ListField) else None if isinstance(e, F.GroupField) else nf()
    fields.update(values)
    return json.dumps({"type": doc.code, "fields": fields})


def read(doc=F.VENDOR_INTAKE, order="MDY", page_count=None, **values):
    result = V.validate_reply(reply(doc, **values), today=TODAY, date_order=order, page_count=page_count)
    assert isinstance(result, V.CheckedRead), result
    return result


# --- 1. Ambiguous dates ---------------------------------------------------------------------------------------------

DATES = [   # printed, the model's value, company order, value kept, the other reading
    ("03/04/2026", MAR_4, "MDY", MAR_4, APR_3), ("03/04/2026", APR_3, "MDY", MAR_4, APR_3),
    ("03/04/2026", MAR_4, "DMY", APR_3, MAR_4), ("03/04/2026", APR_3, "DMY", APR_3, MAR_4),
    ("04/03/2026", MAR_4, "MDY", APR_3, MAR_4), ("04/03/2026", APR_3, "MDY", APR_3, MAR_4),
    ("04/03/2026", MAR_4, "DMY", MAR_4, APR_3), ("04/03/2026", APR_3, "DMY", MAR_4, APR_3),
    ("13/04/2026", "2026-04-13", "MDY", "2026-04-13", None), ("13/04/2026", "2026-04-13", "DMY", "2026-04-13", None),
    ("03/03/2026", "2026-03-03", "MDY", "2026-03-03", None), ("03/03/2026", "2026-03-03", "DMY", "2026-03-03", None),
    ("March 4, 2026", MAR_4, "MDY", MAR_4, None), ("4 March 2026", MAR_4, "DMY", MAR_4, None),
    ("3-4-26", MAR_4, "DMY", APR_3, MAR_4), ("03.04.2026", APR_3, "MDY", MAR_4, APR_3),
    ("03 / 04 / 2026", APR_3, "MDY", MAR_4, APR_3), ("2026-03-04", MAR_4, "DMY", MAR_4, None),
    ("Date: 03/04/2026.", APR_3, "MDY", MAR_4, APR_3)]


@pytest.mark.parametrize("printed, given, order, kept, other", DATES)
def test_the_second_reading_is_worked_out_from_the_printed_date(printed, given, order, kept, other):
    result = read(F.VENDOR_BILL, order, bill_date=v(given, printed))
    value = result.fields["bill_date"]
    assert value.value == kept and value.alternatives == ((other,) if other else ())
    assert value.issues == ((V.AMBIGUOUS_DATE,) if other else ())
    assert (("ambiguous_date", "bill_date") in {(c.code, c.field) for c in summary_for(result).checks}) is bool(other)
    mark = to_fields_json(result, include_tax_id=False)["fields"]["bill_date"]["mark"]
    assert mark == (CHECK_THIS if other else None)


def gemini(text):
    return json.dumps({"candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}]})


def claude(text):
    return json.dumps({"content": [{"type": "text", "text": text}], "stop_reason": "end_turn"})


@pytest.mark.parametrize("adapter, body", [(GeminiReader, gemini), (ClaudeReader, claude)])
@pytest.mark.parametrize("printed, given, order, kept, other", DATES)
def test_the_same_through_both_providers(adapter, body, printed, given, order, kept, other):
    text = body(json.dumps({"document": json.loads(reply(F.VENDOR_BILL, bill_date=v(given, printed)))}))
    provider = adapter("m-1", FakeKeyStore("k-1"), transport=lambda *a: (200, text.encode()))
    outcome = read_document(provider, PNG, "image/png", today=TODAY, type_hint="vendor_bill", date_order=order)
    value = outcome.result.fields["bill_date"]
    assert value.value == kept and (V.AMBIGUOUS_DATE in value.issues) is bool(other)


def test_of_several_printed_dates_only_the_one_that_was_read_counts():
    period = "11/01/2026 - 11/30/2026"
    end = read(F.VENDOR_BILL, bill_date=v("2026-11-30", period)).fields["bill_date"]
    assert end.value == "2026-11-30" and end.issues == ()
    start = read(F.VENDOR_BILL, "DMY", bill_date=v("2026-11-01", period)).fields["bill_date"]
    assert start.value == "2026-01-11" and V.AMBIGUOUS_DATE in start.issues
    second = read(F.VENDOR_BILL, bill_date=v("2026-06-05", "03/04/2026 to 05/06/2026")).fields["bill_date"]
    assert second.value == "2026-05-06" and second.alternatives == ("2026-06-05",)


def test_an_alternative_from_another_printed_date_does_not_take_its_place():
    field = v("2026-06-05", "03/04/2026 to 05/06/2026", alternatives=["2026-03-04"])
    value = read(F.VENDOR_BILL, bill_date=field).fields["bill_date"]
    assert value.value == "2026-05-06" and V.AMBIGUOUS_DATE in value.issues


def test_a_value_that_is_neither_reading_is_kept_and_marked_never_replaced():
    value = read(F.VENDOR_BILL, bill_date=v("2026-05-09", "03/04/2026")).fields["bill_date"]
    assert value.value == "2026-05-09" and value.issues == (V.PRINTED_MISMATCH,)


def test_a_statements_period_is_worked_out_the_same_way():
    checked = SV.validate_header(statement_header(period_start=v(APR_3, "03/04/2026")), today=TODAY)
    assert checked.fields["period_start"].value == MAR_4 and V.AMBIGUOUS_DATE in checked.fields["period_start"].issues


# --- 4. Placeholder signatures --------------------------------------------------------------------------------------

@pytest.mark.parametrize("given", [True, False])
@pytest.mark.parametrize("printed", ["Your Handwritten Signature Here", "SIGN HERE", "[Signature  here]", "Your signature",
                                     "handwritten\nsignature", "Sign-here >"])
def test_a_placeholder_is_not_a_signature(printed, given):
    result = read(signed=v(given, printed))
    signed = result.fields["signed"]
    assert signed.value is False and V.PLACEHOLDER in signed.issues
    assert {"placeholder_signature", "not_signed"} <= {c.code for c in intake_checks(result) if c.field == "signed"}
    assert to_fields_json(result, include_tax_id=False)["fields"]["signed"]["mark"] == CHECK_THIS


@pytest.mark.parametrize("printed", ["Dana Whitfield", "signed", "", "Signature of U.S. person: A. Lincoln",
                                     "Design Here Co", "Signature hereby given"])
def test_a_real_signature_is_left_alone(printed):
    signed = read(signed=v(True, printed)).fields["signed"]
    assert signed.value is True and signed.issues == ()


def test_the_placeholder_list_is_the_owners():
    assert V.SIGNATURE_PLACEHOLDERS == ("signature here", "sign here", "your signature", "handwritten signature")


def test_the_wording_in_another_field_changes_nothing():
    assert read(contact_name=v("Sign Here", "Sign Here")).fields["contact_name"].value == "Sign Here"


# --- 6. Pages -------------------------------------------------------------------------------------------------------

def pdf(*dicts):
    return b"%PDF-1.4 " + b" ".join(dicts)


ROOT = b"<< /Type /Pages /Kids [3 0 R] /Count 3 >>"
BRANCH = b"<< /Type /Pages /Parent 1 0 R /Count 2 >>"


@pytest.mark.parametrize("file, mime, known", [
    (PNG, "image/png", 1), (PNG, "image/jpeg", 1), (pdf(ROOT), "application/pdf", 3),
    (pdf(ROOT, BRANCH), "application/pdf", 3), (pdf(BRANCH), "application/pdf", None), (pdf(), "application/pdf", None),
    (pdf(b"<< /Type /Pages /Count 0 >>"), "application/pdf", None), (pdf(ROOT), "application/zip", None)])
def test_the_page_count_that_is_known(file, mime, known):
    assert known_page_count(file, mime) == known


def test_a_branch_still_counts_toward_the_least_number_of_pages():
    assert visible_page_count(pdf(BRANCH)) == 2 and visible_page_count(pdf()) is None


@pytest.mark.parametrize("file, mime, page, dropped", [
    (PNG, "image/png", 2, True), (PNG, "image/png", 1, False), (pdf(ROOT), "application/pdf", 4, True),
    (pdf(ROOT), "application/pdf", 3, False), (pdf(), "application/pdf", 9, False)])
def test_a_page_the_file_does_not_have_is_dropped_and_marked(file, mime, page, dropped):
    outcome = read_document(FakeProvider([reply(city=v("Anytown", page=page))]), file, mime, today=TODAY)
    city = outcome.result.fields["city"]
    assert city.value == "Anytown" and city.page == (None if dropped else page)
    assert (V.PAGE_RANGE in city.issues) is dropped
    stored = to_fields_json(outcome.result, include_tax_id=False)["fields"]["city"]
    assert stored["page"] == (None if dropped else page) and stored["mark"] == (CHECK_THIS if dropped else None)


def test_the_page_is_checked_on_a_value_that_could_not_be_read_and_on_a_line():
    bad = read(page_count=1, city=v(None, "smudge", page=2)).fields["city"]
    assert bad.page is None and set(bad.issues) == {V.PAGE_RANGE, V.UNREADABLE}
    line = {f.name: nf() for f in F.VENDOR_BILL.fields[-1].item_fields}
    line["item_code"] = v("A-1", page=2)
    result = read(F.VENDOR_BILL, page_count=1, lines=[line])
    assert result.fields["lines"][0]["item_code"].page is None
    assert ("page_range", "lines[0].item_code") in {(c.code, c.field) for c in summary_for(result).checks}


def test_a_flagged_page_marks_the_new_vendor_form_too():
    assert map_to_new_vendor(read(page_count=1, email=v("a@b.example", page=2))).fields["email"].mark == CHECK_THIS


def statement_header(pages=1, **changes):
    fields = {"document_kind": v("bank_statement"), "institution_name": nf(), "account_last4": v("1234"),
              "period_start": v("2026-11-01", "Nov 1, 2026"), "period_end": v("2026-11-30", "Nov 30, 2026"),
              "beginning_balance": v("10.00"), "ending_balance": v("10.00"), "total_in": nf(), "total_out": nf()}
    fields.update(changes)
    return json.dumps({"type": "bank_statement", "page_count": pages, "fields": fields})


@pytest.mark.parametrize("pages, known", [(1, None), (9, 1)])
@pytest.mark.parametrize("name", ["period_end", "account_last4"])
def test_a_statement_headers_page_is_checked(pages, known, name):
    given = v("1234", page=2) if name == "account_last4" else v("2026-11-30", "Nov 30, 2026", page=2)
    checked = SV.validate_header(statement_header(pages, **{name: given}), today=TODAY, page_count=known)
    value = checked.fields[name]
    assert value.value is not None and value.page is None and value.issues == (V.PAGE_RANGE,)


def test_a_statement_lines_page_above_the_files_count_is_dropped_and_a_reason():
    line = dict(date="2026-11-10", description="x", amount="1.00", direction="in", check_number="", balance_after="", page=4)
    part = json.dumps({"type": "bank_statement_lines", "lines": [line]})
    empty = json.dumps({"type": "bank_statement_lines", "lines": []})
    header = statement_header(6, ending_balance=v("11.00"), account_last4=v("1234", page=5))
    result = S.read_statement(FakeProvider([header, empty, part]), pdf(ROOT), "application/pdf", today=TODAY,
                              account_last4="1234")
    assert result.ok and result.statement.lines[0].page is None
    assert [r.message for r in result.statement.reasons] == [
        "The account number is given a page the file does not have.",
        "The page number of line 1 is given a page the file does not have."]


# --- 7. The tax ID's mask -------------------------------------------------------------------------------------------

@pytest.mark.parametrize("kind, mask", [("ein", "**-***6789"), ("ssn", "***-**-6789"), (None, "***-**-6789")])
def test_the_mask_follows_the_tin_type(kind, mask):
    result = read(tin=v("123456789"), tin_type=v(kind) if kind else nf())
    tin = result.fields["tin"].value
    assert (str(tin), f"{tin}", repr(tin)) == (mask, mask, f"TaxId({mask})") and tin.reveal() == "123456789"
    assert to_fields_json(result, include_tax_id=False)["fields"]["tin"]["value"] == mask
    assert str(map_to_new_vendor(result).fields["tax_id"].value) == mask


def test_a_short_number_shows_nothing_and_the_mask_does_not_change_equality():
    assert F.TaxId("123", "ein").masked() == "***" and F.TaxId("123456789", "ein") == F.TaxId("123456789", "ssn")
