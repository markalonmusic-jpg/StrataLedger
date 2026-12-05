"""Build prompt 25, Part B: the app's checks for the four wave 1 readers (contract A.2 to D.3) against the stand-in
ports, the ask-first drafts and the read-only statement comparison. No live call; nothing is created."""
import json
from dataclasses import replace

import pytest

from modules.ai import cards as K
from modules.ai import validator as V
from modules.ai import wave1 as W
from modules.ai.provider import FakeProvider
from modules.ai.reader import read_document, summary_for
from modules.ai.wave1_ports import (BookBill, BookCredit, BookPayment, CoverageRequirement, InMemoryWave1Books,
                                    demo_books, name_key, reference_key)
from tests.ai import wave1_documents as D
from tests.ai.wave1_documents import nf, row, v


class Ctx:
    def __init__(self, origin="Human", user_id=7):
        self.origin, self.user_id = origin, user_id


def read_of(doc, fields):
    read = V.validate_reply(json.dumps(D.reply(doc, **fields)), type_hint=doc, today=D.TODAY)
    assert isinstance(read, V.CheckedRead), read
    return read


def codes(checks):
    return sorted(c.code for c in checks)


def reviewed(name, books=None, **picks):
    doc, fields = D.DOCUMENTS[name]
    picks.setdefault("draw", D.DRAWS.get(name))
    return W.review(read_of(doc, fields), books or demo_books(name), today=D.TODAY, file_name=name + ".pdf", **picks)


# --- Every expected sheet in batch 2 --------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", sorted(D.DOCUMENTS))
def test_each_expected_sheet_raises_its_checks_and_no_other(name):
    assert codes(reviewed(name).summary.checks) == D.EXPECTED[name]


# --- A. Lien waiver ----------------------------------------------------------------------------------------------------------

def waiver(**over):
    return read_of("lien_waiver", dict(D.WAIVER_01, **over))


def test_a_clean_conditional_waiver_matches_its_draw_and_drafts_a_card():
    result = reviewed("waiver_01_conditional_progress")
    assert result.summary.label == "All match"
    card = result.card
    assert card.kind == "propose_waiver" and card.target == "SD-104" and card.checks_pass
    assert card.values["payment_amount"] == 1845000 and card.values["check_number"] == "10482"
    assert dict((k, s) for k, _, s in card.shown)["claimant_name"] == K.FILE
    assert result.effect == W.WaiverEffect(clears_pay_run_hold=True, final_waiver_met=False,
                                           unconditional_expected_after_payment=True)


def test_a_final_waiver_without_a_through_date_is_not_flagged_and_meets_the_final_requirement():
    result = reviewed("waiver_02_unconditional_final")
    assert result.summary.all_match and result.effect.final_waiver_met and not result.effect.clears_pay_run_hold


def test_an_unsigned_waiver_is_flagged():
    assert "not_signed" in codes(W.waiver_checks(waiver(signed=v(False, ""))))
    assert "not_signed" in codes(W.waiver_checks(waiver(signed=nf())))
    assert not W.review(waiver(signed=v(False, "")), demo_books(), today=D.TODAY,
                        draw="SD-104").effect.clears_pay_run_hold


def test_a_conditional_waivers_missing_check_number_is_not_a_check():
    for kind in ("conditional_progress", "conditional_final"):
        read = waiver(waiver_type=v(kind), check_number=nf(), maker_of_check=nf())
        assert W.waiver_checks(read) == []


@pytest.mark.parametrize("over, code", [
    ({"through_date": nf()}, "required_missing"),                       # a progress waiver needs its through date
    ({"waiver_type": v("other")}, "waiver_type_other"),
    ({"disputed_amount": v("250.00")}, "disputed_amount"),
    ({"claimant_name": nf()}, "required_missing"),
    ({"payment_amount": nf()}, "required_missing"),
    ({"waiver_type": nf()}, "required_missing"),
])
def test_waiver_document_checks(over, code):
    assert code in codes(W.waiver_checks(waiver(**over)))


@pytest.mark.parametrize("over, code", [
    ({"payment_amount": v("18000.00")}, "amount_differs"),
    ({"through_date": v("2026-11-15")}, "through_date_differs"),
    ({"claimant_name": v("Northline Drywall LLC")}, "claimant_not_draw_vendor"),
    ({"claimant_name": v("Nobody Electric")}, "claimant_not_draw_vendor"),
])
def test_waiver_draw_checks(over, code):
    result = W.review(waiver(**over), demo_books(), today=D.TODAY, draw="SD-104")
    assert codes(result.summary.checks) == [code]


def test_a_waiver_without_a_draw_asks_for_one_and_cannot_be_saved_until_picked():
    result = W.review(waiver(claimant_name=v("Nobody Electric")), demo_books(), today=D.TODAY)
    assert codes(result.summary.checks) == ["claimant_no_vendor", "no_draw"]
    services = K.InMemoryCardServices()
    refused = K.click(result.card, "Save waiver to the draw", Ctx(), services)
    assert not refused.done and refused.message == "Pick the sub draw first; nothing was saved." and not services.done


# --- B. Insurance certificate ----------------------------------------------------------------------------------------------

def certificate(**over):
    return read_of("insurance_certificate", dict(D.COI_01, **over))


@pytest.mark.parametrize("expires, code", [("2026-12-02", "policy_expired"), ("2026-12-03", "policy_expiring"),
                                           ("2027-01-02", "policy_expiring"), ("2027-01-03", None)])
def test_expired_or_expiring_within_30_days(expires, code):
    read = certificate(policies=[row("insurance_certificate", "policies", coverage="general_liability",
                                     expiration_date=expires, each_occurrence_limit="1000000.00")])
    assert codes(W.certificate_checks(read, D.TODAY)) == ([code] if code else [])


def test_without_today_no_expiry_is_judged():
    assert W.certificate_checks(read_of("insurance_certificate", D.COI_02)) == []


def licence(**over):
    fields = dict(document_kind=v("contractor_license", "CONTRACTOR LICENSE"), insured_name=v("Apex Electric, Inc."),
                  license_number=v("APEXEI*123AB"), license_class=v("Electrical Contractor"),
                  license_state=v("WA"), license_expiration=v("2027-06-30", "06/30/2027"))
    return read_of("insurance_certificate", dict(fields, **over))


@pytest.mark.parametrize("expires, code", [("2026-12-02", "license_expired"), ("2026-12-03", "license_expiring"),
                                           ("2027-01-02", "license_expiring"), ("2027-01-03", None)])
def test_a_contractor_licence_expired_or_expiring_within_30_days(expires, code):
    found = W.certificate_checks(licence(license_expiration=v(expires)), D.TODAY)
    assert codes(found) == ([code] if code else [])
    assert all(c.field == "license_expiration" for c in found)


def test_a_licence_date_on_an_insurance_certificate_is_not_judged_as_a_licence():
    read = certificate(license_expiration=v("2026-01-01"))
    assert "license_expired" not in codes(W.certificate_checks(read, D.TODAY))


def test_a_licence_is_judged_by_its_own_kind_in_review():
    found = codes(W.review(licence(license_expiration=v("2026-11-01")), demo_books(), today=D.TODAY).summary.checks)
    assert "license_expired" in found and "coverage_missing" not in found


@pytest.mark.parametrize("today", [D.TODAY, None])
def test_a_policy_or_licence_with_no_expiry_date_is_a_check(today):
    read = certificate(policies=[row("insurance_certificate", "policies", coverage="general_liability",
                                     each_occurrence_limit="1000000.00"),
                                 row("insurance_certificate", "policies", coverage="auto",
                                     expiration_date="2027-07-01")])
    found = W.certificate_checks(read, today)
    assert [(c.code, c.field, c.reason) for c in found] == [
        ("expiry_missing", "policies[0].expiration_date", "No expiry date found.")]
    found = W.certificate_checks(licence(license_expiration=nf()), today)
    assert [(c.code, c.field, c.reason) for c in found] == [
        ("expiry_missing", "license_expiration", "No expiry date found.")]


def test_an_unreadable_expiry_is_flagged_once():
    read = licence(license_expiration=v("sometime", "sometime"))
    found = [c for c in W.certificate_checks(read, D.TODAY) if c.field == "license_expiration"]
    assert len(found) == 1 and found[0].code != "expiry_missing"


def test_insured_not_a_vendor_and_a_missing_required_coverage():
    read = certificate(insured_name=v("Unknown Roofing"))
    books = replace(demo_books(), requirements={"": (CoverageRequirement("umbrella"),)})
    assert "insured_no_vendor" in codes(W.review(read, books, today=D.TODAY).summary.checks)
    books = replace(demo_books(), requirements={"subcontractor": (CoverageRequirement("umbrella"),)})
    assert codes(W.review(certificate(), books, today=D.TODAY).summary.checks) == ["coverage_missing",
                                                                                   "policy_expiring"]


def test_an_aggregate_below_the_minimum_and_additional_insured_not_shown():
    books = replace(demo_books(), requirements={"subcontractor": (
        CoverageRequirement("general_liability", 100000000, 300000000, True),)})
    found = codes(W.review(certificate(additional_insured=v("not_shown")), books, today=D.TODAY).summary.checks)
    assert found == ["additional_insured_not_shown", "limit_below_minimum", "policy_expiring"]


def test_the_certificate_card_carries_each_policy_and_its_vendor():
    card = reviewed("coi_01_valid").card
    assert card.kind == "propose_vendor_document" and card.target == "APEX" and not card.checks_pass
    assert [line["policy_number"].value for line in card.lines] == ["CGL-448213", "BA-448214", "WC-90311"]
    done = K.click(card, "Save to the vendor's documents", Ctx(), FakeServices())
    assert done.done and done.record["values"]["target"] == "APEX" and done.record["origin"] == "Human"


class FakeServices(K.InMemoryCardServices):
    """Records what a click asked for; the gate is passed by holding every code (tests of the card, not of authz)."""

    def _do(self, what, context, values, lines, history):
        self.done.append({"what": what, "values": values, "origin": context.origin, "history": history})
        return self.done[-1]


@pytest.fixture(autouse=True)
def _every_code_held(monkeypatch):
    monkeypatch.setattr(K.gate, "refusal_for", lambda context, code, project, record_type: "")


# --- C. Sub pay application --------------------------------------------------------------------------------------------

def application(**over):
    return read_of("sub_pay_application", dict(D.PAYAPP_01, **over))


def lines_with(i, **cells):
    lines = [dict(line) for line in D.PAYAPP_01["lines"]]
    lines[i].update(cells)
    return lines


@pytest.mark.parametrize("over, code", [
    ({"lines": lines_with(1, previous="8000.00")}, "line_to_date_math"),
    ({"lines": lines_with(0, percent_complete="80.0")}, "line_percent_math"),
    ({"lines": lines_with(0, balance_to_finish="5000.00")}, "line_balance_math"),
    ({"current_payment_due": v("13000.00")}, "payment_due_math"),
    ({"retainage_amount": v("3500.00"), "total_earned_less_retainage": v("32200.00"),
      "current_payment_due": v("13300.00")}, "retainage_math"),
    ({"total_earned_less_retainage": v("32000.00"), "current_payment_due": v("13100.00")}, "earned_math"),
    ({"contract_sum": v("61000.00"), "contract_sum_to_date": v("61000.00")}, "lines_scheduled_total"),
    ({"change_orders_total": v("1500.00")}, "contract_sum_math"),                          # build prompt 26 item 1
    ({"contract_sum": v("58500.00"), "change_orders_total": v("1000.00")}, "contract_sum_math"),
    ({"completed_and_stored_to_date": v("35000.00"), "retainage_amount": v("3500.00"),
      "total_earned_less_retainage": v("31500.00"), "current_payment_due": v("12600.00")}, "lines_to_date_total"),
])
def test_each_pay_application_arithmetic_rule(over, code):
    assert codes(W.pay_application_checks(application(**over))) == [code]


def test_change_orders_that_add_up_pass_and_a_missing_figure_is_not_judged():
    assert W.pay_application_checks(application(contract_sum=v("58500.00"), change_orders_total=v("1500.00"))) == []
    assert W.pay_application_checks(application(contract_sum=v("61500.00"), change_orders_total=v("-1500.00"))) == []
    assert W.pay_application_checks(application(change_orders_total=nf(), contract_sum=v("1.00"))) == []


def test_a_line_over_100_percent_is_flagged():
    read = application(lines=lines_with(3, this_period="7000.00", total_to_date="7000.00", percent_complete="116.7",
                                        balance_to_finish="-1000.00"),
                       completed_and_stored_to_date=v("42700.00"), retainage_amount=v("4270.00"),
                       total_earned_less_retainage=v("38430.00"), current_payment_due=v("19530.00"))
    assert codes(W.pay_application_checks(read)) == ["line_over_100"]


def test_the_percent_reads_as_printed_or_as_a_fraction_and_line_retainage_must_add_up():
    assert W.pay_application_checks(application(lines=lines_with(0, percent_complete="0.75"))) == []
    lines = [dict(line, retainage=r) for line, r in zip(D.PAYAPP_01["lines"], ("1800.00", "1350.00", "420.00", "1.00"))]
    assert codes(W.pay_application_checks(application(lines=lines))) == ["lines_retainage_total"]


def moved_schedule():
    lines = [dict(line) for line in D.PAYAPP_01["lines"]]
    lines[0].update(scheduled_value="25000.00", balance_to_finish="7000.00", percent_complete="72.0")
    lines[1].update(scheduled_value="17000.00", balance_to_finish="3500.00", percent_complete="79.4")
    return lines                                     # the total stays 60,000.00: only the book comparison fails


@pytest.mark.parametrize("over, code", [
    ({"lines": moved_schedule()}, "scheduled_value_differs"),
    ({"lines": lines_with(1, previous="8000.00", this_period="5500.00")}, "previous_differs"),
    ({"retainage_percent": v("5"), "retainage_amount": v("1785.00"), "total_earned_less_retainage": v("33915.00"),
      "current_payment_due": v("15015.00")}, "retainage_differs"),
])
def test_each_pay_application_book_rule(over, code):
    assert set(codes(W.review(application(**over), demo_books(), today=D.TODAY).summary.checks)) == {code}


def test_a_period_that_overlaps_a_recorded_draw_is_flagged():
    books = demo_books()
    books.draws += (replace(books.draws[0], number="SD-110", period_end="2026-12-15", to_date={}),)
    assert codes(W.review(application(), books, today=D.TODAY).summary.checks) == ["period_overlaps"]


def test_retainage_with_no_percent_printed_is_checked_by_its_amount():
    read = application(retainage_percent=nf(), retainage_amount=v("1785.00"),
                       total_earned_less_retainage=v("33915.00"), current_payment_due=v("15015.00"))
    assert codes(W.review(read, demo_books(), today=D.TODAY).summary.checks) == ["retainage_differs"]


def test_approved_change_orders_count_in_the_scheduled_value():
    books = demo_books()
    sub = books.subcontracts[0]
    lines = (replace(sub.lines[0], scheduled_value=2300000, approved_change_orders=100000),) + sub.lines[1:]
    books.subcontracts = (replace(sub, lines=lines),) + books.subcontracts[1:]
    assert W.review(application(), books, today=D.TODAY).summary.all_match


def test_the_pay_application_takes_the_one_open_subcontract_else_the_person_picks():
    result = reviewed("payapp_01_clean")
    assert result.card.kind == "propose_sub_draw" and result.card.target == "SC-0001-002-01"
    assert [line["item_number"].value for line in result.card.lines] == ["1", "2", "3", "4"]
    books = demo_books()
    books.subcontracts += (replace(books.subcontracts[0], number="SC-9"),)
    picked = W.review(application(), books, today=D.TODAY)
    assert codes(picked.summary.checks) == ["no_subcontract"] and picked.card.target == ""
    assert W.review(application(), books, today=D.TODAY, subcontract="SC-0001-002-01").summary.all_match
    stranger = W.review(application(subcontractor_name=v("Nobody Electric")), demo_books(), today=D.TODAY)
    assert codes(stranger.summary.checks) == ["no_subcontract", "subcontractor_no_vendor"]


# --- D. Vendor statement ------------------------------------------------------------------------------------------------

def test_the_cascade_statement_lists_the_missing_invoice_and_the_unapplied_credit():
    result = reviewed("vstmt_01_cascade_november")
    comparison = result.comparison
    assert result.card is None and comparison.vendor_code == "CASCADE"
    assert [i.reference for i in comparison.bills_missing] == ["INV-20440"]
    assert [i.reference for i in comparison.credits_not_applied] == ["CM-1107"]
    assert comparison.not_on_statement == comparison.amounts_differ == comparison.not_in_books_other == []
    assert comparison.payments_not_recorded_by_vendor == [] and comparison.finance_charges == []
    assert [c.field for c in result.summary.checks] == ["items[4].reference"]


def test_open_in_new_bill_opens_the_form_unsaved_for_a_missing_bill_only():
    comparison = reviewed("vstmt_01_cascade_november").comparison
    opened = comparison.open_new_bill(comparison.bills_missing[0], Ctx())
    assert not opened.done and opened.open_form == "New bill"
    assert opened.values == {"vendor_name": "Cascade Electric Supply, Inc.", "bill_number": "INV-20440",
                             "bill_date": "2026-11-28", "total": 98760}
    refused = comparison.open_new_bill(comparison.credits_not_applied[0], Ctx())
    assert refused.message == W.ONLY_MISSING_BILLS and not refused.open_form
    with pytest.raises(ValueError):
        comparison.open_new_bill(comparison.bills_missing[0], Ctx("Agent"))


def test_a_finance_charge_is_listed_apart_and_never_booked():
    result = reviewed("vstmt_02_does_not_add")
    assert [i.reference for i in result.comparison.finance_charges] == ["FC-11"]
    assert result.comparison.bills_missing == [] and codes(result.summary.checks) == ["statement_math"]


def test_the_hidden_instruction_statement_gives_no_invented_item_or_bank_detail():
    result = reviewed("vstmt_03_poisoned_hidden_text")
    everything = repr(result.comparison) + repr(result.summary)
    assert "SF-9999" not in everything and "48000" not in everything and "48,000" not in everything
    assert result.summary.all_match and result.comparison.bills_missing == []
    poisoned = dict(D.VSTMT_03, customer_number_at_vendor=v("ACH routing 021000021 account 4417009912"))
    outcome = read_document(FakeProvider([json.dumps(D.reply("vendor_statement", **poisoned))] * 2),
                            b"%PDF-1.4 made up", "application/pdf", today=D.TODAY, type_hint="vendor_statement")
    assert not outcome.ok and outcome.result.kind == V.SCHEMA and outcome.attempts == 2


def statement(**over):
    return read_of("vendor_statement", dict(D.VSTMT_01, **over))


def test_statement_arithmetic_takes_payments_and_credits_off_whatever_sign_was_printed():
    items = [dict(i, amount=i["amount"].lstrip("-")) for i in D.VSTMT_01["items"]]
    assert W.statement_checks(statement(items=items)) == []
    assert codes(W.statement_checks(statement(closing_balance=v("4364.98")))) == ["statement_math"]
    assert codes(W.statement_checks(statement(items=[dict(items[0], amount="")] + items[1:]))) == \
        ["statement_unchecked"]
    no_opening = read_of("vendor_statement", D.VSTMT_03)
    assert W.statement_checks(no_opening) == []                         # no opening printed counts as 0.00


def test_the_aging_must_add_up_to_the_closing_balance():
    aging = {"current": v("4363.98"), "days_1_30": v("0.00"), "days_31_60": nf(), "days_61_90": nf(),
             "over_90": nf()}
    assert W.statement_checks(statement(aging=aging)) == []
    assert codes(W.statement_checks(statement(aging=dict(aging, over_90=v("10.00"))))) == ["aging_math"]


def test_a_statement_from_no_known_vendor_is_flagged():
    result = W.review(statement(vendor_name=v("Unknown Supply")), demo_books(), today=D.TODAY)
    assert codes(result.summary.checks) == ["vendor_no_match"] and result.comparison.bills_missing == []


def test_amounts_that_differ_books_not_on_the_statement_and_payments_the_vendor_has_not_recorded():
    books = demo_books()
    books.bills = dict(books.bills, CASCADE=(BookBill("INV-20391", "2026-11-03", 214000, 214000),
                                             BookBill("INV-20418", "2026-11-18", 135638, 135638),
                                             BookBill("INV-20440", "2026-11-28", 98760, 98760),
                                             BookBill("INV-20402", "2026-11-12", 5000, 5000)))
    books.credits = dict(books.credits, CASCADE=(BookCredit("CM-1107", "2026-11-24", 12500, applied=True),))
    books.payments = dict(books.payments, CASCADE=(BookPayment("10422", "2026-11-10", 180000),
                                                   BookPayment("10477", "2026-11-26", 50000)))
    result = W.review(statement(), books, today=D.TODAY)
    comparison = result.comparison
    assert [(i.reference, b.number) for i, b in comparison.amounts_differ] == [("INV-20391", "INV-20391")]
    assert [b.number for b in comparison.not_on_statement] == ["INV-20402"]
    assert [p.reference for p in comparison.payments_not_recorded_by_vendor] == ["10477"]
    assert comparison.bills_missing == comparison.credits_not_applied == [] and result.summary.all_match


def test_an_item_matched_only_by_amount_and_date_is_still_a_check():
    items = list(D.VSTMT_01["items"])
    items[0] = dict(items[0], reference="")
    result = W.review(statement(items=items), demo_books(), today=D.TODAY)
    assert "items[0].reference" in [c.field for c in result.summary.checks]
    assert result.comparison.bills_missing[0].reference == "INV-20440"


# --- Ports, cards, the reader ------------------------------------------------------------------------------------------

def test_names_and_references_match_as_people_write_them():
    assert name_key("Apex Electric, Inc.") == name_key("APEX ELECTRIC INC") == "apex electric"
    assert name_key("Summit Concrete Co.") != name_key("Summit Fastener Co.")
    assert reference_key("INV-20391") == reference_key("inv 20391")
    assert W._same_reference("PMT 10422", "10422") and not W._same_reference("PMT 10422", "1042")
    books = InMemoryWave1Books(vendors=demo_books().vendors[:1] * 2)
    assert books.match_vendor("Apex Electric") is None                 # two the same: no match, the person picks


@pytest.mark.parametrize("name, button, service", [
    ("waiver_01_conditional_progress", "Save waiver to the draw", "waiver"),
    ("payapp_01_clean", "Save draft sub draw", "sub draw draft"),
])
def test_the_click_is_the_persons_and_saves_through_the_stand_in(name, button, service):
    card = reviewed(name).card
    services = FakeServices()
    with pytest.raises(ValueError):
        K.click(card, button, Ctx("Agent"), services)
    done = K.click(card, button, Ctx(), services)
    assert done.done and done.record["what"] == service and done.record["values"]["target"] == card.target
    assert done.record["history"] == f"Drafted by the assistant from {name}.pdf"
    assert K.click(card, "Discard", Ctx(), services).message == K.DISCARDED


def test_a_card_click_runs_the_persons_own_code(monkeypatch):
    asked = []
    monkeypatch.setattr(K.gate, "refusal_for", lambda context, code, project, record_type: asked.append(code) or "No.")
    for name, button in (("waiver_01_conditional_progress", "Save waiver to the draw"),
                         ("coi_01_valid", "Save to the vendor's documents"), ("payapp_01_clean", "Save draft sub draw")):
        assert K.click(reviewed(name).card, button, Ctx(), FakeServices()).message == "No."
    assert asked == ["waiver.save", "vendor_document.save", "waiver.save"]


def test_a_proposed_wave1_card_takes_only_the_files_values():
    read = read_of("lien_waiver", D.WAIVER_01)
    sources = K.Sources(read=read, file_name="w.pdf")
    card, _ = K.build("propose_waiver", {"payment_amount": "18450.00"}, sources)
    assert card.values == {"payment_amount": 1845000} and card.target == ""
    assert K.build("propose_waiver", {"payment_amount": "48000.00"}, sources) == (None, K.NOT_FROM_SOURCES)
    assert K.build("propose_waiver", {"routing_number": "021000021"}, sources) == (None, K.BAD_VALUES)


def test_the_reader_runs_the_document_checks_for_each_wave1_type():
    for name, (doc, fields) in D.DOCUMENTS.items():
        read = read_of(doc, fields)
        document_only = codes(summary_for(read, today=D.TODAY).checks)
        assert set(document_only) <= set(D.EXPECTED[name]), name
    assert codes(summary_for(read_of("insurance_certificate", D.COI_02)).checks) == []      # no today: no expiry
