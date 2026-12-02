"""Build prompt 6, part B: cleaning bank descriptions, the proposal order, rule proposals, the auto-post decision."""
import pytest

from modules.ai import banklines as B

# --- 1. Cleaning ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("raw, merchant", [
    ("SQ *JOES SUPPLY TACOMA WA 1234", "Joes Supply"),                       # the prompt's own example
    ("SQ*JOES SUPPLY", "Joes Supply"), ("sq *joes supply tacoma wa 1234", "Joes Supply"),
    ("TST* THE TACO SHOP 0042 SAN DIEGO CA", "The Taco Shop"),
    ("TST*  THE TACO SHOP 0042 NEW YORK NY", "The Taco Shop"),
    ("PAYPAL *ADOBE 402-935-7733 CA", "Adobe"),
    ("POS DEBIT CARD PURCHASE HOME DEPOT #4710 TACOMA WA", "Home Depot"),
    ("DEBIT CARD PURCHASE XXXX1234 11/05 STAPLES 0099", "Staples"),
    ("CHECKCARD 1105 LOWES #01234", "Lowes"), ("CHECK CARD PURCHASE 11/05 LOWES", "Lowes"),
    ("ACH DEBIT COMCAST 8155400000", "Comcast"),
    ("AMAZON.COM*2K3LM9 AMZN.COM/BILL WA", "Amazon.com"),
    ("SHELL OIL 57444 11/04 SALT LAKE CITY UT", "Shell Oil"),
    ("FOO BAR SANTA FE NM", "Foo Bar"), ("JOES SUPPLY WA", "Joes Supply"), ("HOME DEPOT TACOMA WA", "Home Depot"),
    ("KANSAS CITY STEAK CO KANSAS CITY MO", "Kansas City Steak Co"),
    ("SHELL SERVICE STATION 123 PORTLAND OR", "Shell Service Station"),
    ("POS PURCHASE POSTMATES", "Postmates"), ("POSTMATES", "Postmates"), ("INDEED", "Indeed"),
    ("DEBITS R US", "Debits R Us"), ("SP * GREAT SHOP", "Great Shop"),
    ("JOE'S DINER REF#A1B2C3 (253) 555-0100", "Joe's Diner"),
    ("GRAINGER STORE 0412 CONF 99812", "Grainger"),
    ("PURCHASE AUTHORIZED ON 11/04 SHERWIN WILLIAMS 7012 TACOMA WA S586309", "Sherwin Williams"),
    ("UNITED 0162312345678 800-932-2732 TX", "United")])
def test_a_description_is_cleaned_to_a_merchant(raw, merchant):
    assert B.clean_merchant(raw) == merchant and B.local_kind(raw) is None


@pytest.mark.parametrize("raw, kind", [
    ("CHECK 1043", B.CHECK), ("CHK #1043", B.CHECK), ("1043", B.CHECK), ("CHECK # 2210 TO LUMBER CO", B.CHECK),
    ("ATM WITHDRAWAL 1234 MAIN ST", B.ATM), ("NON-CHASE ATM FEE", B.BANK_FEE),
    ("ONLINE TRANSFER TO SAV 4455", B.TRANSFER), ("XFER FROM CHK 9911", B.TRANSFER),
    ("PAYMENT - THANK YOU", B.TRANSFER),
    ("ZELLE TO JOHN SMITH", B.PERSON_TO_PERSON), ("Zelle payment from Maria Lopez 8812", B.PERSON_TO_PERSON),
    ("VENMO PAYMENT 1023456 JANE DOE", B.PERSON_TO_PERSON), ("CASH APP*JOHN SMITH", B.PERSON_TO_PERSON),
    ("SQUARE CASH JOHN", B.PERSON_TO_PERSON), ("APPLE CASH SENT MONEY", B.PERSON_TO_PERSON),
    ("PAYPAL INST XFER JANE", B.PERSON_TO_PERSON),
    ("GUSTO NET PAY", B.PAYROLL), ("ADP WAGE PAY", B.PAYROLL), ("PAYCHEX PAYROLL 1234", B.PAYROLL),
    ("ACME PAYROLL 11/30", B.PAYROLL),
    ("IRS USATAXPYMT 270123", B.TAX), ("EFTPS 941 TAX", B.TAX), ("WA DEPT OF REVENUE", B.TAX),
    ("STATE TAX PAYMENT", B.TAX),
    ("LOAN PAYMENT 0012", B.LOAN), ("MORTGAGE PMT", B.LOAN), ("SBA LN PMT", B.LOAN),
    ("INTEREST PAYMENT", B.INTEREST), ("INTEREST CHARGE ON PURCHASES", B.INTEREST),
    ("MONTHLY SERVICE FEE", B.BANK_FEE), ("OVERDRAFT ITEM FEE", B.BANK_FEE), ("WIRE FEE", B.BANK_FEE),
    ("NSF RETURNED ITEM", B.BANK_FEE),
    ("WIRE TYPE:WIRE OUT DATE:261104 BNF:ACME", B.WIRE), ("FEDWIRE CREDIT VIA ABC BANK", B.WIRE)])
def test_a_local_kind_gives_no_merchant_so_no_look_up(raw, kind):
    assert B.local_kind(raw) == kind and B.clean_merchant(raw) is None


@pytest.mark.parametrize("raw", [None, "", "   ", "12/04 #1234 XXXX5678", "***", 42, "+ ~", "SQ *+"])
def test_nothing_like_a_name_gives_nothing(raw):
    assert B.clean_merchant(raw) is None


def test_the_category_list_is_the_prompts():
    assert B.CATEGORIES == (
        "fuel", "building_materials", "tools_small_equipment", "equipment_rental", "vehicle_repair", "office_supplies",
        "software_subscriptions", "telecom_internet", "utilities", "insurance", "meals", "lodging", "airfare_travel",
        "shipping_postage", "permits_government_fees", "professional_services", "advertising", "dues_memberships",
        "rent", "subcontractor", "payroll_service", "taxes", "bank_fees", "retail_general", "unknown")


def test_every_role_is_for_a_listed_category_and_unknown_has_none():
    assert set(B.CATEGORY_ACCOUNT_ROLES) <= set(B.CATEGORIES) - {"unknown"}
    assert set(B.LOCAL_KIND_CATEGORIES) <= set(B.LOCAL_KINDS)
    assert set(B.LOCAL_KIND_CATEGORIES.values()) <= set(B.CATEGORY_ACCOUNT_ROLES)


@pytest.mark.parametrize("reply, category", [
    ('{"category": "fuel"}', "fuel"), ('{"category": "Fuel"}', "unknown"), ('{"category": "groceries"}', "unknown"),
    ('{"category": 3}', "unknown"), ("fuel", "unknown"), ("[]", "unknown"), (None, "unknown"),
    ('{"category": "unknown"}', "unknown")])
def test_a_reply_outside_the_list_is_unknown(reply, category):
    assert B.category_from_reply(reply) == category


@pytest.mark.parametrize("name, sent", [("Joes Supply", "Joes Supply"), ("Joe's  Diner\n<b>", "Joe's  Dinerb"),
                                        ("Amazon.com/Bill", "Amazon.com/Bill"), ("x" * 150, "x" * 100)])
def test_the_name_sent_is_cleaned_and_short(name, sent):
    assert B.merchant_name(name) == sent


@pytest.mark.parametrize("name", [None, "", " <> ", 7])
def test_no_name_is_refused(name):
    with pytest.raises(ValueError):
        B.merchant_name(name)


# --- 5. The proposal order ----------------------------------------------------------------------------------------

LINE = B.BankLine("2026-11-10", "SQ *JOES SUPPLY TACOMA WA 1234", 4_605, "out", bank_account_id=7)
FUEL = B.Coding(account_id=610)
OTHER = B.Coding(account_id=620)
MATERIALS = B.Coding(account_id=500, job_id=3, cost_code_id=9)


class Lookup:
    def __init__(self, answer):
        self.answer, self.asked = answer, []

    def __call__(self, merchant):
        self.asked.append(merchant)
        return self.answer


def ports(records=(), rules=None, history=None, answer="building_materials"):
    lookup = Lookup(answer)
    return B.BankLinePorts(B.InMemoryMatches(list(records)), B.InMemoryRules(rules or {}),
                           B.InMemoryHistory(history or {}), lookup), lookup


def record(rid=1, amount=4_605, day="2026-11-12", coding=MATERIALS, **more):
    return B.BookRecord(rid, amount, day, coding, **more)


def test_a_match_wins_over_everything():
    p, lookup = ports([record()], {"Joes Supply": FUEL}, {"Joes Supply": [OTHER] * 3})
    proposal = B.propose_coding(LINE, p)
    assert (proposal.basis, proposal.coding, proposal.record, proposal.merchant) == \
        (B.MATCH, MATERIALS, 1, "Joes Supply") and lookup.asked == []


@pytest.mark.parametrize("rec, matched", [
    (record(day="2026-11-08"), True), (record(day="2026-11-07"), False), (record(day="2026-11-13"), False),
    (record(amount=4_606), False)])
def test_the_match_rule_is_amount_and_two_days(rec, matched):
    assert (B.propose_coding(LINE, ports([rec])[0]).basis == B.MATCH) is matched


def test_a_check_number_or_reference_on_the_line_must_match_too():
    line = B.BankLine("2026-11-10", "CHECK 1043", 4_605, "out", check_number="1043")
    assert B.propose_coding(line, ports([record(check_number="1043")])[0]).basis == B.MATCH
    assert B.propose_coding(line, ports([record(check_number="1044")])[0]).basis == B.NOT_SURE
    line = B.BankLine("2026-11-10", "ACH DEBIT COMCAST", 4_605, "out", reference="R-9")
    assert B.propose_coding(line, ports([record(reference="R-9")])[0]).basis == B.MATCH
    assert B.propose_coding(line, ports([record(reference="R-8")])[0]).basis != B.MATCH


def test_two_records_that_fit_are_no_match():
    assert B.propose_coding(LINE, ports([record(1), record(2)])[0]).basis != B.MATCH


def test_the_companys_rule_comes_next():
    p, lookup = ports(rules={"Joes Supply": FUEL}, history={"Joes Supply": [OTHER] * 3})
    assert (B.propose_coding(LINE, p).basis, B.propose_coding(LINE, p).coding) == (B.RULE, FUEL)
    assert lookup.asked == []


@pytest.mark.parametrize("history, basis", [
    ([FUEL, FUEL, FUEL], B.HISTORY), ([OTHER, FUEL, FUEL, FUEL], B.HISTORY), ([FUEL, FUEL], B.ASSISTANT),
    ([FUEL, OTHER, FUEL], B.ASSISTANT), ([FUEL, FUEL, OTHER], B.ASSISTANT), ([], B.ASSISTANT)])
def test_history_needs_the_same_coding_the_last_3_times(history, basis):
    p, lookup = ports(history={"Joes Supply": history})
    proposal = B.propose_coding(LINE, p)
    assert proposal.basis == basis
    assert proposal.coding == (FUEL if basis == B.HISTORY else B.Coding(account_role="job_materials"))
    assert lookup.asked == ([] if basis == B.HISTORY else ["Joes Supply"])


def test_the_assistant_proposes_a_role_never_an_account():
    proposal = B.propose_coding(LINE, ports(answer="fuel")[0])
    assert (proposal.basis, proposal.category, proposal.coding) == \
        (B.ASSISTANT, "fuel", B.Coding(account_role="vehicle_fuel_expense"))


@pytest.mark.parametrize("answer", [None, "unknown", "retail_general"])
def test_no_category_or_one_without_a_role_is_not_sure(answer):
    proposal = B.propose_coding(LINE, ports(answer=answer)[0])
    assert (proposal.basis, proposal.coding, proposal.category) == (B.NOT_SURE, None, answer)


@pytest.mark.parametrize("raw, basis, category", [
    ("MONTHLY SERVICE FEE", B.ASSISTANT, "bank_fees"), ("IRS USATAXPYMT", B.ASSISTANT, "taxes"),
    ("ZELLE TO JOHN SMITH", B.NOT_SURE, None), ("CHECK 1043", B.NOT_SURE, None), ("GUSTO NET PAY", B.NOT_SURE, None)])
def test_a_local_kind_is_never_looked_up(raw, basis, category):
    p, lookup = ports()
    proposal = B.propose_coding(B.BankLine("2026-11-10", raw, 100, "out"), p)
    assert (proposal.basis, proposal.category, proposal.merchant) == (basis, category, None)
    assert proposal.kind == B.local_kind(raw) and lookup.asked == []


# --- 6. Rule proposals ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("accepted, suggested", [
    ([FUEL] * 3, True), ([OTHER, FUEL, FUEL, FUEL], True), ([FUEL] * 2, False), ([FUEL, OTHER, FUEL], False),
    ([B.Coding(account_role="vehicle_fuel_expense")] * 3, False), ([], False)])
def test_a_rule_is_suggested_after_3_same_acceptances(accepted, suggested):
    proposal = B.suggest_rule("Joes Supply", accepted)
    assert proposal == (B.RuleProposal("Joes Supply", accepted[-1]) if suggested else None)


def test_no_merchant_no_rule():
    assert B.suggest_rule(None, [FUEL] * 3) is None and B.suggest_rule("", [FUEL] * 3) is None


# --- 7. The auto-post decision -------------------------------------------------------------------------------------

ON = B.AutoPostControl(on=True, limit_cents=10_000)
OPEN = B.BooksFacts(period_open=True, needs_approver=False)
RULE = B.Proposal(B.RULE, FUEL, "Joes Supply")


def test_all_conditions_met_posts():
    assert B.may_post_automatically(LINE, RULE, ON, books=OPEN) == (True, "")
    assert B.may_post_automatically(LINE, B.Proposal(B.MATCH, FUEL), ON, books=OPEN) == (True, "")


def test_the_defaults_are_off_and_block():
    assert B.AutoPostControl() == B.AutoPostControl(on=False, limit_cents=0)
    assert B.InMemoryAutoPostControls().get(7) == B.AutoPostControl()
    assert B.may_post_automatically(LINE, RULE, B.AutoPostControl(), books=B.BooksFacts()) == (False, B.CONTROL_OFF)
    assert B.BooksFacts() == B.BooksFacts(period_open=False, needs_approver=True)


@pytest.mark.parametrize("change, reason", [
    (dict(control=B.AutoPostControl(on=False, limit_cents=10_000)), B.CONTROL_OFF),
    (dict(proposal=B.Proposal(B.HISTORY, FUEL)), B.NOT_MATCH_OR_RULE),
    (dict(proposal=B.Proposal(B.ASSISTANT, FUEL)), B.NOT_MATCH_OR_RULE),
    (dict(proposal=B.Proposal(B.NOT_SURE)), B.NOT_MATCH_OR_RULE),
    (dict(control=B.AutoPostControl(on=True, limit_cents=4_604)), B.OVER_LIMIT),
    (dict(books=B.BooksFacts(period_open=False, needs_approver=False)), B.PERIOD_CLOSED),
    (dict(books=B.BooksFacts(period_open=True, needs_approver=True)), B.NEEDS_APPROVER),
    (dict(proposal=B.Proposal(B.RULE, B.Coding(account_role="vehicle_fuel_expense"))), B.INCOMPLETE),
    (dict(proposal=B.Proposal(B.MATCH, None)), B.INCOMPLETE),
    (dict(books=B.BooksFacts(period_open=True, needs_approver=False, account_needs_job=True)), B.INCOMPLETE),
    (dict(books=B.BooksFacts(period_open=True, needs_approver=False, account_needs_cost_code=True)), B.INCOMPLETE)])
def test_each_condition_gives_its_reason(change, reason):
    args = dict(control=ON, proposal=RULE, books=OPEN, **{})
    args.update(change)
    assert B.may_post_automatically(LINE, args["proposal"], args["control"], books=args["books"]) == (False, reason)


def test_the_limit_is_inclusive_and_a_complete_job_coding_posts():
    books = B.BooksFacts(period_open=True, needs_approver=False, account_needs_job=True, account_needs_cost_code=True)
    at_limit = B.AutoPostControl(on=True, limit_cents=4_605)
    assert B.may_post_automatically(LINE, B.Proposal(B.MATCH, MATERIALS), at_limit, books=books) == (True, "")


def test_the_first_reason_is_given_when_several_fail():
    assert B.may_post_automatically(LINE, B.Proposal(B.HISTORY, None), B.AutoPostControl(on=True), books=B.BooksFacts()) \
        == (False, B.NOT_MATCH_OR_RULE)
