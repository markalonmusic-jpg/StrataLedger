"""The live W-9 tests' fixes (2026-12-01): ambiguous dates from the printed text and on statement lines, a date that
disagrees with its printed text, placeholder signatures, the page rule, the tax ID's mask and the tax ID outside the
tin field."""
import json

import pytest

from modules.ai import checks as C
from modules.ai import fields as F
from modules.ai import statement as S
from modules.ai import statement_validator as SV
from modules.ai import validator as V
from modules.ai.ai_key import FakeKeyStore
from modules.ai.claude import ClaudeReader
from modules.ai.gemini import GeminiReader
from modules.ai.instructions import CLAUDE_INSTRUCTIONS, READER_INSTRUCTIONS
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


def test_with_several_printed_dates_and_no_value_among_them_the_first_printed_is_taken():
    field = v("2026-12-12", "May 9, 2026 then 03/04/2026", alternatives=["2026-03-04", "2026-05-09"])
    value = read(F.VENDOR_BILL, bill_date=field).fields["bill_date"]
    assert value.value == "2026-05-09" and V.AMBIGUOUS_DATE in value.issues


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
    assert [c.code for c in intake_checks(result) if c.field == "signed"] == ["placeholder_signature"]  # one reason
    assert summary_for(result).reasons.count("The signature line holds only placeholder wording.") == 1
    assert "The form is not signed." not in summary_for(result).reasons
    assert to_fields_json(result, include_tax_id=False)["fields"]["signed"]["mark"] == CHECK_THIS


@pytest.mark.parametrize("signed", [v(False, "Dana Whitfield"), nf()])
def test_a_form_with_no_signature_still_says_not_signed(signed):
    found = [c.code for c in intake_checks(read(signed=signed)) if c.field == "signed"]
    assert "not_signed" in found and "placeholder_signature" not in found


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


PAGE_REASON_1 = "1 value was given a page the file does not have; its page was cleared."


@pytest.mark.parametrize("file, mime, page, kept, cleared", [
    (PNG, "image/png", 2, 1, False), (PNG, "image/png", 1, 1, False), (PNG, "image/png", None, 1, False),
    (pdf(b"<< /Type /Pages /Count 1 >>"), "application/pdf", 7, 1, False),
    (pdf(ROOT), "application/pdf", 4, None, True), (pdf(ROOT), "application/pdf", 3, 3, False),
    (pdf(ROOT), "application/pdf", None, None, False), (pdf(), "application/pdf", 9, 9, False)])
def test_the_page_rule(file, mime, page, kept, cleared):
    outcome = read_document(FakeProvider([reply(city=v("Anytown", page=page))]), file, mime, today=TODAY)
    city = outcome.result.fields["city"]
    assert city.value == "Anytown" and city.page == kept and (V.PAGE_RANGE in city.issues) is cleared
    stored = to_fields_json(outcome.result, include_tax_id=False)["fields"]["city"]
    assert stored["page"] == kept and stored["mark"] is None          # never a mark on the field itself
    page_checks = [c for c in summary_for(outcome.result).checks if c.code == "page_range"]
    assert page_checks == ([C.Check("page_range", None, PAGE_REASON_1)] if cleared else [])


HAIKU_FIELDS = {"document_kind": "w9", "name_line_1": "Abraham Lincoln", "tax_classification": "individual_sole_proprietor",
                "address": "100 Main St", "city": "Springfield", "state": "IL", "postal_code": "62701",
                "tin_type": "ssn", "tin": "123456789", "signature_date": "2026-11-06", "contact_name": "A. Lincoln",
                "phone": "555-0100"}


def test_haikus_page_2_on_a_one_page_png_is_page_1_and_nothing_to_check_for_it():
    values = {name: v(text, page=2) for name, text in HAIKU_FIELDS.items()}
    values["signed"] = v(True, "A. Lincoln", page=2)
    outcome = read_document(FakeProvider([reply(**values)]), PNG, "image/png", today=TODAY)
    found = [value for value in outcome.result.fields.values() if value.found]
    assert len(found) == 13 and {value.page for value in found} == {1}
    assert not any(V.PAGE_RANGE in value.issues for value in found)
    assert not any("page" in reason for reason in summary_for(outcome.result).reasons)


def test_on_a_longer_file_out_of_range_pages_are_one_reason_with_the_count():
    values = {name: v(text, page=4) for name, text in HAIKU_FIELDS.items()}
    outcome = read_document(FakeProvider([reply(**values)]), pdf(ROOT), "application/pdf", today=TODAY)
    assert {value.page for value in outcome.result.fields.values() if value.found} == {None}
    page_checks = [c for c in summary_for(outcome.result).checks if c.code == "page_range"]
    assert page_checks == [C.Check("page_range", None,
                                   "12 values were given a page the file does not have; their pages were cleared.")]
    marks = to_fields_json(outcome.result, include_tax_id=False)["fields"]
    assert not any(marks[name]["mark"] for name in ("city", "address", "phone", "contact_name", "postal_code"))


def test_the_page_is_cleared_on_a_value_that_could_not_be_read_and_on_a_line():
    bad = read(page_count=3, city=v(None, "smudge", page=5)).fields["city"]
    assert bad.page is None and set(bad.issues) == {V.PAGE_RANGE, V.UNREADABLE}
    line = {f.name: "" for f in F.VENDOR_BILL.fields[-1].item_fields}
    line.update(item_code="A-1", page=5)                  # a compact line (build prompt 7)
    result = read(F.VENDOR_BILL, page_count=3, lines=[line], vendor_name=v("Made-Up Supply", page=4))
    assert result.fields["lines"][0]["item_code"].page is None
    checks = {(c.code, c.field) for c in summary_for(result).checks}
    assert ("page_range", None) in checks and ("page_range", "lines[0].item_code") not in checks
    assert C.value_checks(result).count(C.Check("page_range", None, C.pages_cleared_reason(2))) == 1
    assert read(F.VENDOR_BILL, page_count=1, lines=[line]).fields["lines"][0]["item_code"].page == 1


def test_a_cleared_page_does_not_mark_the_new_vendor_form():
    assert map_to_new_vendor(read(page_count=3, email=v("a@b.example", page=4))).fields["email"].mark is None


def statement_header(pages=1, **changes):
    fields = {"document_kind": v("bank_statement"), "institution_name": nf(), "account_last4": v("1234"),
              "period_start": v("2026-11-01", "Nov 1, 2026"), "period_end": v("2026-11-30", "Nov 30, 2026"),
              "beginning_balance": v("10.00"), "ending_balance": v("10.00"), "total_in": nf(), "total_out": nf()}
    fields.update(changes)
    return json.dumps({"type": "bank_statement", "page_count": pages, "fields": fields})


@pytest.mark.parametrize("pages, known, page, kept", [(1, None, 2, 1), (9, 1, 2, 1), (9, 3, 5, None), (9, 3, 3, 3),
                                                     (2, None, 3, None)])
@pytest.mark.parametrize("name", ["period_end", "account_last4"])
def test_a_statement_headers_page_follows_the_same_rule(pages, known, page, kept, name):
    given = v("1234", page=page) if name == "account_last4" else v("2026-11-30", "Nov 30, 2026", page=page)
    checked = SV.validate_header(statement_header(pages, **{name: given}), today=TODAY, page_count=known)
    value = checked.fields[name]
    assert value.value is not None and value.page == kept
    assert value.issues == (() if kept else (V.PAGE_RANGE,))


def test_a_statements_cleared_pages_are_one_reason():
    line = dict(date="2026-11-13", description="x", amount="1.00", direction="in", check_number="", balance_after="", page=4)
    part = json.dumps({"type": "bank_statement_lines", "lines": [line]})
    empty = json.dumps({"type": "bank_statement_lines", "lines": []})
    header = statement_header(6, ending_balance=v("11.00"), account_last4=v("1234", page=5),
                              period_end=v("2026-11-30", "Nov 30, 2026", page=5))
    result = S.read_statement(FakeProvider([header, empty, part]), pdf(ROOT), "application/pdf", today=TODAY,
                              account_last4="1234")
    assert result.ok and result.statement.lines[0].page is None
    assert [r.message for r in result.statement.reasons] == [
        "3 values were given a page the file does not have; their pages were cleared."]


# --- Statement lines: a date that can be read two ways (live W-9 re-run, item 1) ------------------------------------

STATEMENT_LINE = dict(description="x", amount="1.00", direction="in", check_number="", balance_after="", page=1)
NOV = ("2026-11-01", "2026-11-30")


TWO_WAYS, EITHER_WAY = ("date", V.AMBIGUOUS_DATE), ("date", SV.OUTSIDE_EITHER_WAY)


def statement_lines(*days):
    raw = json.dumps({"type": "bank_statement_lines", "lines": [dict(STATEMENT_LINE, date=day) for day in days]})
    return SV.validate_lines(raw, (1, 1), today=TODAY)


@pytest.mark.parametrize("day, period, kept, mark", [
    ("2026-11-03", NOV, "2026-11-03", None),           # 2026-03-11 is outside: the value stands
    ("2026-03-11", NOV, "2026-11-03", None),           # the other reading is the one inside
    ("2026-03-04", ("2026-03-01", "2026-04-30"), "2026-03-04", TWO_WAYS),   # both inside
    ("2026-03-04", NOV, "2026-03-04", EITHER_WAY),     # neither inside
    ("2026-03-04", None, "2026-03-04", TWO_WAYS), ("2026-03-04", (None, "2026-11-30"), "2026-03-04", TWO_WAYS),
    ("2026-03-04", ("2026-03-01", None), "2026-03-04", TWO_WAYS),
    ("2026-11-13", NOV, "2026-11-13", None), ("2026-11-11", NOV, "2026-11-11", None),
    ("2026-12-01", ("2026-11-15", "2026-12-14"), "2026-12-01", None),
    ("2026-01-12", ("2026-11-15", "2026-12-14"), "2026-12-01", None)])
def test_a_line_date_takes_the_reading_inside_the_period(day, period, kept, mark):
    line = SV.settle_line_dates(statement_lines(day), period)[0]
    assert line.date == kept and line.issues == ((mark,) if mark else ())


@pytest.mark.parametrize("day, reasons", [
    ("2026-03-11", []),
    ("2026-11-04", ["The date of line 1 can be read two ways, and the statement period does not settle which."])])
def test_a_line_dates_reason_names_the_line(day, reasons):
    header = statement_header(1, ending_balance=v("11.00"), period_start=v("2026-04-01", "Apr 1, 2026"))
    part = json.dumps({"type": "bank_statement_lines", "lines": [dict(STATEMENT_LINE, date=day)]})
    result = S.read_statement(FakeProvider([header, part]), pdf(), "application/pdf", today=TODAY, account_last4="1234")
    assert result.ok and [r.message for r in result.statement.reasons] == reasons
    assert result.statement.lines[0].date == ("2026-11-03" if not reasons else day)


# --- An unambiguous printed date the value disagrees with (item 2) --------------------------------------------------

@pytest.mark.parametrize("printed, given, mismatch", [
    ("13/04/2026", "2026-04-14", True), ("13/04/2026", "2026-04-13", False), ("March 4, 2026", APR_3, True),
    ("March 4, 2026", MAR_4, False), ("4th of March, 2026", APR_3, True), ("Mar. 4 2026", MAR_4, False),
    ("Sept 4, 2026", "2026-09-05", True), ("13/13/2026", APR_3, False), ("2026-03-04", APR_3, True), ("Nov 6, 2026", "2026-11-07", True),
    ("Signed in March", APR_3, False), ("", APR_3, False), ("Mayor 4 2026", APR_3, False)])
def test_a_value_that_does_not_match_an_unambiguous_printed_date_is_marked(printed, given, mismatch):
    result = read(F.VENDOR_BILL, bill_date=v(given, printed))
    value = result.fields["bill_date"]
    assert value.value == given and value.alternatives == ()
    assert value.issues == ((V.PRINTED_MISMATCH,) if mismatch else ())
    mark = to_fields_json(result, include_tax_id=False)["fields"]["bill_date"]["mark"]
    assert mark == (CHECK_THIS if mismatch else None)


@pytest.mark.parametrize("adapter, body", [(GeminiReader, gemini), (ClaudeReader, claude)])
def test_the_disagreeing_date_through_both_providers(adapter, body):
    text = body(json.dumps({"document": json.loads(reply(F.VENDOR_BILL, bill_date=v(APR_3, "March 4, 2026")))}))
    provider = adapter("m-1", FakeKeyStore("k-1"), transport=lambda *a: (200, text.encode()))
    value = read_document(provider, PNG, "image/png", today=TODAY, type_hint="vendor_bill").result.fields["bill_date"]
    assert value.value == APR_3 and value.issues == (V.PRINTED_MISMATCH,)


# --- The tax ID outside the tin field (item 4) ----------------------------------------------------------------------

SONNET = {"tin_type": v("ein", "Employer identification number 12-3456789"), "tin": v("12-3456789")}


def everything_but_the_tin(result, include_tax_id):
    stored = to_fields_json(result, include_tax_id=include_tax_id)
    stored["fields"].pop("tin")
    return json.dumps(stored) + repr(result) + repr(result.fields)


@pytest.mark.parametrize("include_tax_id", [True, False])
def test_sonnets_exact_reply_is_masked_before_anything_holds_it(include_tax_id):
    result = read(**SONNET)
    tin_type = result.fields["tin_type"]
    assert tin_type.value == "ein" and tin_type.as_printed == "Employer identification number **-***6789"
    assert "3456789" not in everything_but_the_tin(result, include_tax_id)
    assert result.fields["tin"].value.reveal() == "123456789"
    assert to_fields_json(result, include_tax_id=True)["fields"]["tin"]["value"] == "123456789"


@pytest.mark.parametrize("adapter, body", [(GeminiReader, gemini), (ClaudeReader, claude)])
def test_sonnets_exact_reply_through_both_providers(adapter, body):
    text = body(json.dumps({"document": json.loads(reply(**SONNET))}))
    provider = adapter("m-1", FakeKeyStore("k-1"), transport=lambda *a: (200, text.encode()))
    result = read_document(provider, PNG, "image/png", today=TODAY, type_hint="vendor_intake").result
    assert result.fields["tin_type"].as_printed == "Employer identification number **-***6789"
    assert "3456789" not in everything_but_the_tin(result, False)


@pytest.mark.parametrize("tin_type, field, text, masked", [
    ("ssn", "name_line_1", "Abraham Lincoln 123456789", "Abraham Lincoln ***-**-6789"),
    ("ssn", "name_line_1", "Abraham Lincoln 1 2 3 4 5 6 7 8 9", "Abraham Lincoln ***-**-6789"),
    ("ssn", "business_name", "Lincoln 123-45-6789 LLC", "Lincoln ***-**-6789 LLC"),
    ("ein", "business_name", "Lincoln 12 - 345 - 6789 LLC", "Lincoln **-***6789 LLC"),
    ("ein", "address", "100 Main St\nTIN 1234.56789", "100 Main St\nTIN **-***6789"),
    ("ein", "remit_to_address", "PO Box 9, 12/345/6789", "PO Box 9, **-***6789"),
    ("ssn", "contact_name", "123456789", "***-**-6789"),
    ("ssn", "postal_code", "62701-1234", "62701-1234"), ("ssn", "phone", "555-123-4567", "555-123-4567"),
    ("ssn", "address", "1234567890 Main St", "1234567890 Main St"),       # ten digits are not the tin
    ("ssn", "address", "987654321 Main St", "987654321 Main St"),         # nine other digits, no separators
    ("ssn", "address", "1123456789 Main St", "1123456789 Main St"),       # the tin inside a longer number
    ("ssn", "address", "1234567899 Main St", "1234567899 Main St")])
def test_the_tins_digits_are_masked_in_every_other_field(tin_type, field, text, masked):
    result = read(tin=v("123456789"), tin_type=v(tin_type, "box"), **{field: v(text)})
    value = result.fields[field]
    assert value.value == masked and value.as_printed == masked


@pytest.mark.parametrize("text, masked", [
    ("Call about 987-65-4321", "Call about ***-**-4321"), ("EIN 98-7654321", "EIN **-***4321"),
    ("98 7654321", "**-***4321"), ("987 65 4321", "***-**-4321"), ("987-65-43210", "987-65-43210"),
    ("Net 30 days", "Net 30 days"), ("2026-11-06", "2026-11-06")])
def test_text_shaped_like_an_ssn_or_ein_is_masked_with_no_tin_read(text, masked):
    result = read(requested_terms_text=v(text, text))
    assert result.fields["tin"].value is None
    assert (result.fields["requested_terms_text"].value, result.fields["requested_terms_text"].as_printed) == \
        (masked, masked)


def test_the_value_and_its_printed_text_are_masked_separately_and_alternatives_too():
    result = read(tin=v("123456789"), contact_name=v("A. Lincoln", "A. Lincoln, SSN 123-45-6789"),
                  signature_date=v("2026-11-06", "Nov 6, 2026", alternatives=["123456789"]))
    assert result.fields["contact_name"].value == "A. Lincoln"
    assert result.fields["contact_name"].as_printed == "A. Lincoln, SSN ***-**-6789"
    assert "123456789" not in repr(result.fields["signature_date"].alternatives)


def test_another_document_type_keeps_ein_shaped_text_and_bare_numbers():
    """Build prompt 6, A2: SSN-shaped text is masked on every type (tests/ai/test_ai_step4_leftovers.py)."""
    value = read(F.VENDOR_BILL, vendor_name=v("Supply 12-3456789 123456789")).fields["vendor_name"].value
    assert value == "Supply 12-3456789 123456789"


def test_both_providers_are_told_the_tin_types_printed_text_is_the_label_only():
    for text in (READER_INSTRUCTIONS, CLAUDE_INSTRUCTIONS):
        assert ("7. On a W-9 or vendor form, the tax ID goes only in tin. tin_type's as_printed is only the label of "
                "the box (for example Employer identification number), never the number.") in text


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
