"""The wave 1 readers' checks and what the app does next (build prompt 25, Part B; ai_contracts_wave1_readers
sections A.2 to D.3, built as written).

Two kinds of check, both fixed codes and fixed sentences, never a value from the document:
* On the document alone (no books): `waiver_checks`, `certificate_checks` (expiry against `today`),
  `pay_application_checks` (each line and the summary) and `statement_checks` (opening plus items is closing, the
  aging adds up). reader.checks_for runs these.
* Against the books (wave1_ports, stand-ins until the services exist): `review(read, books, ...)` adds the book
  comparisons and returns the checked draft for an ask-first card (cards.py: propose_waiver,
  propose_vendor_document, propose_sub_draw) or, for a vendor statement, the read-only comparison with
  "Open in New bill" for each missing bill.

Nothing is created here. A card is saved only by the person's click, in the person's own context (cards.click); the
statement comparison only opens New bill, unsaved. The model's reply has no place for a match or a verdict: every
match below is the app's.
"""
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from modules.ai import cards
from modules.ai import fields as F
from modules.ai import validator as V
from modules.ai.checks import Check, summarize, value_checks
from modules.ai.wave1_ports import name_key, reference_key

EXPIRING_DAYS = 30                     # contract B.3: expired or expiring within 30 days
NEW_BILL = "New bill"
ONLY_MISSING_BILLS = "Only a bill missing from the books can be opened in New bill."


def _value(read, name):
    return read.fields[name].value


# --- A. Lien waiver --------------------------------------------------------------------------------------------------

def waiver_checks(read):
    """Contract A.3 on the document: unsigned, type other, a disputed amount printed, a required field not found. A
    final waiver has no through date, and that is not a "Check this"; a conditional waiver needs no check number."""
    found = list(value_checks(read))
    kind = _value(read, "waiver_type")
    signed = read.fields["signed"]
    if signed.value is not True and V.PLACEHOLDER not in signed.issues:
        found.append(Check("not_signed", "signed", "The waiver is not signed."))
    if kind == "other":
        found.append(Check("waiver_type_other", "waiver_type", "The waiver's type isn't one of the four forms."))
    if _value(read, "disputed_amount"):
        found.append(Check("disputed_amount", "disputed_amount", "The waiver lists a disputed amount."))
    if kind not in F.FINAL_WAIVERS and not read.fields["through_date"].found:
        found.append(Check("required_missing", "through_date", "A required value was not found on the document."))
    return found


@dataclass(frozen=True)
class WaiverEffect:
    """What the waiver would do once saved (contract A.2 items 4 and 5): shown on the card, done only by the click."""
    clears_pay_run_hold: bool = False
    final_waiver_met: bool = False
    unconditional_expected_after_payment: bool = False


def _waiver_review(read, books, draw_number):
    checks = waiver_checks(read)
    kind = _value(read, "waiver_type")
    vendor = books.match_vendor(_value(read, "claimant_name"))
    draw = books.draw(draw_number) if draw_number else None
    if draw is None:
        if vendor is None:
            checks.append(Check("claimant_no_vendor", "claimant_name", "The claimant doesn't match a vendor."))
        checks.append(Check("no_draw", None, "Pick the sub draw this waiver is for."))
        return checks, WaiverEffect(), ""
    if vendor is None or vendor.code != draw.vendor_code:
        checks.append(Check("claimant_not_draw_vendor", "claimant_name", "The claimant isn't the draw's vendor."))
    amount = _value(read, "payment_amount")
    if amount is not None and amount != draw.amount:
        checks.append(Check("amount_differs", "payment_amount", "The waiver's amount differs from the draw's amount."))
    through = _value(read, "through_date")
    if through is not None and through != draw.period_end:
        checks.append(Check("through_date_differs", "through_date",
                            "The through date differs from the draw's period end."))
    subcontract = books.subcontract(draw.subcontract)
    signed = _value(read, "signed") is True
    effect = WaiverEffect(
        clears_pay_run_hold=signed and draw.pay_run_hold and not draw.paid and kind in F.WAIVER_TYPES[:4],
        final_waiver_met=signed and kind in F.FINAL_WAIVERS and subcontract is not None
        and subcontract.final_waiver_required,
        unconditional_expected_after_payment=kind in F.CONDITIONAL_WAIVERS)
    return checks, effect, draw.number


# --- B. Insurance certificate or licence ----------------------------------------------------------------------------

NO_EXPIRY = "No expiry date found."


def certificate_checks(read, today=None):
    """Contract B.3 on the document: a policy, or a contractor licence (build prompt 26 item 2), expired or expiring
    within 30 days of `today` (the company's date, from the caller's context; without it no expiry is judged). A
    policy or licence with no expiration date read is "Check this" whatever the date (prompt 26 item 3)."""
    found = list(value_checks(read))
    kind = _value(read, "document_kind")
    if kind == "other":
        found.append(Check("not_a_certificate", "document_kind",
                           "This doesn't look like an insurance certificate or a licence."))
    dated = [(f"policies[{i}].expiration_date", policy["expiration_date"].value, "policy",
              "A policy has expired.", "A policy expires within 30 days.")
             for i, policy in enumerate(read.fields["policies"])]
    if kind == "contractor_license":
        dated.append(("license_expiration", _value(read, "license_expiration"), "license",
                      "The licence has expired.", "The licence expires within 30 days."))
    flagged = {c.field for c in found}
    day = date.fromisoformat(today) if today is not None else None
    for path, expires, what, expired, expiring in dated:
        if expires is None:
            if path not in flagged:
                found.append(Check("expiry_missing", path, NO_EXPIRY))
        elif day is None:
            continue
        elif date.fromisoformat(expires) < day:
            found.append(Check(f"{what}_expired", path, expired))
        elif date.fromisoformat(expires) <= day + timedelta(days=EXPIRING_DAYS):
            found.append(Check(f"{what}_expiring", path, expiring))
    return found


def _certificate_review(read, books, today):
    checks = certificate_checks(read, today)
    vendor = books.match_vendor(_value(read, "insured_name"))
    if vendor is None:
        checks.append(Check("insured_no_vendor", "insured_name", "The insured doesn't match a vendor."))
    if not books.is_company(_value(read, "certificate_holder")):
        checks.append(Check("holder_not_company", "certificate_holder", "The certificate holder isn't the company."))
    policies = read.fields["policies"]
    additional = False
    for need in books.requirements_for(vendor) if _value(read, "document_kind") != "contractor_license" else ():
        mine = [(i, p) for i, p in enumerate(policies) if p["coverage"].value == need.coverage]
        if not mine:
            checks.append(Check("coverage_missing", "policies", "A coverage the company requires is missing."))
            continue
        for limit, minimum in (("each_occurrence_limit", need.each_occurrence_min),
                               ("aggregate_limit", need.aggregate_min)):
            if minimum and not any((p[limit].value or 0) >= minimum for _, p in mine):
                checks.append(Check("limit_below_minimum", f"policies[{mine[0][0]}].{limit}",
                                    "A limit is below the company's minimum."))
        additional = additional or need.additional_insured
    if additional and _value(read, "additional_insured") != "yes":
        checks.append(Check("additional_insured_not_shown", "additional_insured",
                            "Additional insured isn't shown, and the company requires it."))
    return checks, vendor.code if vendor is not None else ""


# --- C. Sub pay application -----------------------------------------------------------------------------------------

def _percent_agrees(to_date, scheduled, printed):
    """total to date / scheduled value is the printed percent, to the printed decimals (75.0 or 0.75 both read)."""
    worked = Decimal(to_date) * 100 / Decimal(scheduled)
    shown = Decimal(printed)
    half = Decimal(5) * Decimal(10) ** (shown.as_tuple().exponent - 1)
    return abs(worked - shown) <= half or (shown <= 1 and abs(worked / 100 - shown) <= half)


def _of(cents, percent):
    return int((Decimal(cents) * Decimal(percent) / 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def pay_application_checks(read):
    """Contract C.2 items 2 and 4 on the document: each line (previous + this period + stored = to date; to date /
    scheduled = percent; scheduled - to date = balance; over 100%), the lines against the summary totals, and the
    summary (retainage, earned less retainage, current payment due = earned less retainage - previous certificates).
    A failed sum is flagged, never corrected."""
    found = list(value_checks(read))
    lines = read.fields["lines"]
    for i, line in enumerate(lines):
        get = {name: item.value for name, item in line.items()}
        previous, this, stored, to_date = get["previous"], get["this_period"], get["materials_stored"], \
            get["total_to_date"]
        scheduled, percent, balance = get["scheduled_value"], get["percent_complete"], get["balance_to_finish"]
        if None not in (previous, this, to_date) and previous + this + (stored or 0) != to_date:
            found.append(Check("line_to_date_math", f"lines[{i}].total_to_date",
                               "Previous, this period and stored don't add up to the total to date."))
        if scheduled and to_date is not None and percent is not None and \
                not _percent_agrees(to_date, scheduled, percent):
            found.append(Check("line_percent_math", f"lines[{i}].percent_complete",
                               "The total to date over the scheduled value isn't the percent complete."))
        if None not in (scheduled, to_date, balance) and scheduled - to_date != balance:
            found.append(Check("line_balance_math", f"lines[{i}].balance_to_finish",
                               "The scheduled value less the total to date isn't the balance to finish."))
        if None not in (scheduled, to_date) and to_date > scheduled:
            found.append(Check("line_over_100", f"lines[{i}].total_to_date", "A line is billed over 100%."))
    totals = (("scheduled_value", "contract_sum_to_date", "lines_scheduled_total",
               "The lines' scheduled values don't add up to the contract sum to date."),
              ("total_to_date", "completed_and_stored_to_date", "lines_to_date_total",
               "The lines don't add up to the total completed and stored to date."),
              ("retainage", "retainage_amount", "lines_retainage_total",
               "The lines' retainage doesn't add up to the retainage amount."))
    for column, total_name, code, reason in totals:
        values = [line[column].value for line in lines]
        total = _value(read, total_name)
        if lines and total is not None and None not in values and sum(values) != total:
            found.append(Check(code, total_name, reason))
    contract, orders, to_date = (_value(read, name) for name in
                                 ("contract_sum", "change_orders_total", "contract_sum_to_date"))
    if None not in (contract, orders, to_date) and contract + orders != to_date:      # build prompt 26 item 1
        found.append(Check("contract_sum_math", "contract_sum_to_date",
                           "The contract sum plus change orders isn't the contract sum to date."))
    completed, percent = _value(read, "completed_and_stored_to_date"), _value(read, "retainage_percent")
    retainage, earned = _value(read, "retainage_amount"), _value(read, "total_earned_less_retainage")
    previous, due = _value(read, "previous_certificates"), _value(read, "current_payment_due")
    if None not in (completed, percent, retainage) and _of(completed, percent) != retainage:
        found.append(Check("retainage_math", "retainage_amount",
                           "The retainage amount isn't the retainage percent of the work completed."))
    if None not in (completed, retainage, earned) and completed - retainage != earned:
        found.append(Check("earned_math", "total_earned_less_retainage",
                           "The work completed less retainage isn't the total earned less retainage."))
    if None not in (earned, previous, due) and earned - previous != due:
        found.append(Check("payment_due_math", "current_payment_due",
                           "The current payment due isn't the total earned less retainage minus previous "
                           "certificates."))
    return found


def _sov_line(subcontract, line):
    by_number = {reference_key(s.item_number): s for s in subcontract.lines}
    found = by_number.get(reference_key(line["item_number"].value)) if line["item_number"].value else None
    if found is None and line["description"].value:
        found = next((s for s in subcontract.lines if name_key(s.description) == name_key(line["description"].value)),
                     None)
    return found


def _pay_application_review(read, books, subcontract_number):
    checks = pay_application_checks(read)
    vendor = books.match_vendor(_value(read, "subcontractor_name"))
    if vendor is None:
        checks.append(Check("subcontractor_no_vendor", "subcontractor_name",
                            "The subcontractor doesn't match a vendor."))
    if subcontract_number:
        subcontract = books.subcontract(subcontract_number)
    else:                                          # the one open subcontract for that vendor, else the person picks
        open_ones = books.open_subcontracts(vendor.code) if vendor is not None else ()
        subcontract = open_ones[0] if len(open_ones) == 1 else None
    if subcontract is None:
        checks.append(Check("no_subcontract", None, "Pick the subcontract this pay application is for."))
        return checks, ""
    period_to = _value(read, "period_to")
    recorded = books.draws_for(subcontract.number)
    before = [d for d in recorded if period_to is None or d.period_end < period_to]
    billed = max(before, key=lambda d: d.period_end).to_date if before else {}
    billed = {reference_key(k): v for k, v in billed.items()}
    for i, line in enumerate(read.fields["lines"]):
        sov = _sov_line(subcontract, line)
        scheduled, previous = line["scheduled_value"].value, line["previous"].value
        if scheduled is not None and (sov is None or scheduled != sov.scheduled_value + sov.approved_change_orders):
            checks.append(Check("scheduled_value_differs", f"lines[{i}].scheduled_value",
                                "A scheduled value differs from the subcontract's schedule of values."))
        if previous is not None and previous != (billed.get(reference_key(sov.item_number), 0) if sov else 0):
            checks.append(Check("previous_differs", f"lines[{i}].previous",
                                "A previous amount differs from the draws already recorded."))
    percent, completed = _value(read, "retainage_percent"), _value(read, "completed_and_stored_to_date")
    retainage = _value(read, "retainage_amount")
    if percent is not None:
        if Decimal(percent) != Decimal(subcontract.retainage_percent):
            checks.append(Check("retainage_differs", "retainage_percent",
                                "The retainage differs from the subcontract's retainage terms."))
    elif None not in (completed, retainage) and _of(completed, subcontract.retainage_percent) != retainage:
        checks.append(Check("retainage_differs", "retainage_amount",
                            "The retainage differs from the subcontract's retainage terms."))
    if period_to is not None and any(d.period_end >= period_to for d in recorded):
        checks.append(Check("period_overlaps", "period_to", "The period overlaps a draw already recorded."))
    return checks, subcontract.number


# --- D. Vendor statement ----------------------------------------------------------------------------------------------

def signed_amount(item):
    """An item's effect on the balance: invoices and finance charges add, payments and credits take off, whatever
    sign was printed; `other` as printed. None when no amount was read."""
    amount, kind = item["amount"].value, item["kind"].value
    if amount is None:
        return None
    if kind in ("payment", "credit"):
        return -abs(amount)
    if kind in ("invoice", "finance_charge"):
        return abs(amount)
    return amount


def statement_checks(read):
    """Contract D.2 item 3 on the document: opening plus the items is the closing balance (no opening printed counts
    as 0.00), and a printed aging adds up to the closing balance."""
    found = list(value_checks(read))
    closing = _value(read, "closing_balance")
    if closing is not None:
        amounts = [signed_amount(item) for item in read.fields["items"]]
        if None in amounts:
            found.append(Check("statement_unchecked", "closing_balance",
                               "The items could not be added up to check the closing balance."))
        elif (_value(read, "opening_balance") or 0) + sum(amounts) != closing:
            found.append(Check("statement_math", "closing_balance",
                               "The opening balance and the items don't add up to the closing balance."))
        aging = read.fields["aging"] or {}
        buckets = [bucket.value for bucket in aging.values() if bucket.found]
        if buckets and (None in buckets or sum(buckets) != closing):
            found.append(Check("aging_math", "aging", "The aging doesn't add up to the closing balance."))
    return found


@dataclass(frozen=True)
class StatementItem:
    index: int
    date: object
    reference: object
    kind: object
    amount: object                       # signed cents, as it counts toward the balance


@dataclass
class StatementComparison:
    """The read-only comparison (contract D.2). Nothing is created; a missing bill opens New bill, unsaved."""
    vendor_code: str = ""
    vendor_name: str = ""
    bills_missing: list = field(default_factory=list)              # on the statement, not in the books
    credits_not_applied: list = field(default_factory=list)        # on the statement, not applied in the books
    not_in_books_other: list = field(default_factory=list)         # payments and other items the books don't hold
    not_on_statement: list = field(default_factory=list)           # open bills in the books (BookBill)
    amounts_differ: list = field(default_factory=list)             # (StatementItem, BookBill)
    payments_not_recorded_by_vendor: list = field(default_factory=list)    # BookPayment
    finance_charges: list = field(default_factory=list)            # listed apart, never booked

    def open_new_bill(self, item, context):
        """The person's "Open in New bill" for one missing bill: the form opens with the statement's values, unsaved;
        the form's own save checks the person's permission."""
        if context.origin != "Human":
            raise ValueError(cards.CLICK_IS_THE_PERSONS)
        if item not in self.bills_missing:
            return cards.ClickResult(False, ONLY_MISSING_BILLS)
        values = {"vendor_name": self.vendor_name, "bill_number": item.reference, "bill_date": item.date,
                  "total": item.amount}
        return cards.ClickResult(False, open_form=NEW_BILL, values={k: v for k, v in values.items() if v is not None})


def _same_reference(printed, booked):
    """Letters and digits the same ("INV-20391" = "inv 20391"), or the same digits when the book holds digits only
    ("PMT 10422" = "10422")."""
    a, b = reference_key(printed), reference_key(booked)
    if not a or not b:
        return False
    digits = "".join(ch for ch in a if ch.isdigit())
    return a == b or (b.isdigit() and digits == b)


def _find(item, records, *, amount_of, date_of):
    """(record, by reference) for the first match by reference, else by amount and date; (None, False)."""
    if item.reference:
        for record in records:
            if _same_reference(item.reference, record_reference(record)):
                return record, True
    for record in records:
        if item.amount is not None and abs(item.amount) == amount_of(record) and item.date == date_of(record):
            return record, False
    return None, False


def record_reference(record):
    return getattr(record, "number", None) or getattr(record, "reference", None)


def _statement_review(read, books):
    checks = statement_checks(read)
    vendor = books.match_vendor(_value(read, "vendor_name"))
    items = [StatementItem(i, row["date"].value, row["reference"].value, row["kind"].value, signed_amount(row))
             for i, row in enumerate(read.fields["items"])]
    comparison = StatementComparison(vendor_name=_value(read, "vendor_name") or "",
                                     finance_charges=[it for it in items if it.kind == "finance_charge"])
    if vendor is None:
        checks.append(Check("vendor_no_match", "vendor_name", "The statement's vendor doesn't match a vendor."))
        return checks, comparison
    comparison.vendor_code = vendor.code
    bills, credits = books.vendor_bills(vendor.code), books.vendor_credits(vendor.code)
    payments = books.vendor_payments(vendor.code)
    matched_bills, matched_payments = set(), set()
    for item in items:
        if item.kind == "finance_charge":
            continue
        if item.kind == "credit":
            record, by_reference = _find(item, credits, amount_of=lambda r: r.amount, date_of=lambda r: r.date)
            if record is None or not record.applied:
                comparison.credits_not_applied.append(item)
        elif item.kind == "payment":
            record, by_reference = _find(item, payments, amount_of=lambda r: r.amount, date_of=lambda r: r.date)
            if record is None:
                comparison.not_in_books_other.append(item)
            else:
                matched_payments.add(record)
        else:                                      # an invoice, or another item that may be a bill
            record, by_reference = _find(item, bills, amount_of=lambda r: r.amount, date_of=lambda r: r.date)
            if record is None:
                (comparison.bills_missing if item.kind == "invoice" else comparison.not_in_books_other).append(item)
            else:
                matched_bills.add(record)
                if by_reference and item.amount is not None and abs(item.amount) != record.amount:
                    comparison.amounts_differ.append((item, record))
        if not by_reference:
            checks.append(Check("item_not_matched", f"items[{item.index}].reference",
                                "A statement item can't be matched to the books by its reference."))
    statement_date = _value(read, "statement_date")
    start = min((it.date for it in items if it.date), default=None) or \
        (statement_date[:8] + "01" if statement_date else None)
    comparison.not_on_statement = [b for b in bills if b not in matched_bills and b.open_amount
                                   and (statement_date is None or b.date <= statement_date)]
    comparison.payments_not_recorded_by_vendor = [
        p for p in payments if p not in matched_payments and (statement_date is None or p.date <= statement_date)
        and (start is None or p.date >= start)]
    return checks, comparison


# --- What the person gets ---------------------------------------------------------------------------------------------

CARD_KINDS = {"lien_waiver": "propose_waiver", "insurance_certificate": "propose_vendor_document",
              "sub_pay_application": "propose_sub_draw"}


@dataclass
class Review:
    summary: object                       # checks.CheckSummary: "All match" or "N to check", with the reasons
    card: object = None                   # cards.Card, the ask-first draft (waiver, vendor document, sub draw)
    card_refusal: str = ""                # why no card could be drafted (nothing to fill in)
    comparison: object = None             # StatementComparison (vendor statement)
    effect: object = None                 # WaiverEffect (lien waiver)


def document_checks(read, today=None):
    """The checks that need only the read (reader.checks_for)."""
    if read.doc_type == "lien_waiver":
        return waiver_checks(read)
    if read.doc_type == "insurance_certificate":
        return certificate_checks(read, today)
    if read.doc_type == "sub_pay_application":
        return pay_application_checks(read)
    if read.doc_type == "vendor_statement":
        return statement_checks(read)
    raise ValueError("Not a wave 1 read")


def review(read, books, *, today, draw=None, subcontract=None, file_name=""):
    """The book comparisons for one checked wave 1 read and what the person gets. `draw` and `subcontract` are the
    person's picks (a draw number, a subcontract number); without one a pay application takes the vendor's one open
    subcontract, and a waiver asks for its draw."""
    effect = None
    if read.doc_type == "lien_waiver":
        checks, effect, target = _waiver_review(read, books, draw)
    elif read.doc_type == "insurance_certificate":
        checks, target = _certificate_review(read, books, today)
    elif read.doc_type == "sub_pay_application":
        checks, target = _pay_application_review(read, books, subcontract)
    elif read.doc_type == "vendor_statement":
        checks, comparison = _statement_review(read, books)
        return Review(summarize(checks), comparison=comparison)
    else:
        raise ValueError("Not a wave 1 read")
    summary = summarize(checks)
    card, refusal = draft_card(CARD_KINDS[read.doc_type], read, file_name=file_name, all_match=summary.all_match,
                               target=target)
    return Review(summary, card=card, card_refusal=refusal, effect=effect)


def draft_card(kind, read, *, file_name="", all_match=False, target=""):
    """The ask-first card from the read's own checked values, through cards.build (the same checks as a proposal);
    `target` is the record the app or the person picked (a draw, a vendor, a subcontract)."""
    card_type = cards.CARDS[kind]
    values = {}
    for spec in card_type.fields:
        checked = read.fields.get(spec.name)
        if isinstance(checked, V.CheckedValue) and checked.found and checked.value is not None:
            values[spec.name] = _card_text(checked.value, spec)
    sources = cards.Sources(read=read, file_name=file_name, checks_pass=all_match)
    card, refusal = cards.build(kind, values, sources)
    if card is not None:
        card.target = target
    return card, refusal


def _card_text(value, spec):
    if spec.kind == F.MONEY:
        sign = "-" if value < 0 else ""
        return f"{sign}{abs(value) // 100}.{abs(value) % 100:02d}"
    return str(value)
