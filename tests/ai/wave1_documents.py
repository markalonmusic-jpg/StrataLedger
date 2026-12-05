"""Made-up replies for the batch 2 test documents (Strata_Teams/ai_design/test_set, build prompt 25), in the contract
shape, as a faithful reader would give them from each document and its .expected.md sheet. Shared by the Part B and
Part C tests; no live call anywhere."""
import json

from modules.ai import fields as F

TODAY = "2026-12-03"


def v(value, printed=None, page=1):
    return {"value": value, "as_printed": printed if printed is not None else value, "page": page, "found": True}


def nf():
    return {"value": None, "as_printed": None, "page": None, "found": False}


def row(doc, list_name, page=1, **values):
    entry = next(e for e in F.DOCUMENT_TYPES[doc].fields if e.name == list_name)
    out = {f.name: values.get(f.name, "") for f in entry.item_fields}
    out["page"] = page
    return out


def fields_for(doc, **over):
    out = {}
    for entry in F.DOCUMENT_TYPES[doc].fields:
        out[entry.name] = [] if isinstance(entry, F.ListField) else None if isinstance(entry, F.GroupField) else nf()
    out.update(over)
    return out


def reply(doc, **over):
    return {"type": doc, "fields": fields_for(doc, **over)}


def text(document):
    return json.dumps(document)


# --- Lien waivers ---------------------------------------------------------------------------------------------------

WAIVER_01 = dict(
    waiver_type=v("conditional_progress", "CONDITIONAL WAIVER AND RELEASE ON PROGRESS PAYMENT"),
    claimant_name=v("Apex Electric, Inc."), customer_name=v("Harbor Ridge Builders, Inc."),
    owner_name=v("Bayview Holdings LLC"), job_location=v("RI0001-002 Harbor View Rooftop, 1200 Shore Rd, Tacoma WA"),
    through_date=v("2026-11-30", "11/30/2026"), payment_amount=v("18450.00", "$18,450.00"),
    disputed_amount=v("0.00", "$0.00"), maker_of_check=v("Harbor Ridge Builders, Inc."), check_number=v("10482"),
    signed=v(True, "Dana Ortiz"), signed_date=v("2026-12-01", "December 1, 2026"), signer_name=v("Dana Ortiz"),
    signer_title=v("Project Manager"))
WAIVER_02 = dict(
    waiver_type=v("unconditional_final", "UNCONDITIONAL WAIVER AND RELEASE ON FINAL PAYMENT"),
    claimant_name=v("Summit Concrete Co."), customer_name=v("Harbor Ridge Builders, Inc."),
    owner_name=v("Bayview Holdings LLC"), job_location=v("RI0001-001 Marina Office Remodel"),
    payment_amount=v("62100.00", "$62,100.00"), disputed_amount=v("0.00"), signed=v(True, "Lee Park"),
    signed_date=v("2026-11-22", "11/22/2026"), signer_name=v("Lee Park"))
WAIVER_03 = dict(
    waiver_type=v("unconditional_progress", "UNCONDITIONAL WAIVER AND RELEASE ON PROGRESS PAYMENT"),
    claimant_name=v("Northline Drywall LLC"), owner_name=v("Kent School District"),
    job_location=v("RI0002-004 Kent Elementary Gym"), through_date=v("2026-11-15", "11/15/2026"),
    payment_amount=v("9500.00", "$9,500.00"), disputed_amount=v("1250.00", "$1,250.00"), signed=v(False, ""))

# --- Insurance certificates ----------------------------------------------------------------------------------------------

POLICY = "insurance_certificate"
COI_01 = dict(
    document_kind=v("insurance_certificate", "CERTIFICATE OF LIABILITY INSURANCE"),
    insured_name=v("Apex Electric, Inc."), certificate_holder=v("Harbor Ridge Builders, Inc."),
    issue_date=v("2026-11-02", "Nov 2, 2026"), additional_insured=v("yes", "Y"), waiver_of_subrogation=v("yes", "Y"),
    policies=[row(POLICY, "policies", coverage="general_liability", insurer="Cascade Mutual",
                  policy_number="CGL-448213", effective_date="2026-07-01", expiration_date="2027-07-01",
                  each_occurrence_limit="1000000.00", aggregate_limit="2000000.00"),
              row(POLICY, "policies", coverage="auto", insurer="Cascade Mutual", policy_number="BA-448214",
                  effective_date="2026-07-01", expiration_date="2027-07-01", each_occurrence_limit="1000000.00"),
              row(POLICY, "policies", coverage="workers_compensation", insurer="WA L&I", policy_number="WC-90311",
                  effective_date="2026-01-01", expiration_date="2026-12-31", each_occurrence_limit="1000000.00")])
COI_02 = dict(
    document_kind=v("insurance_certificate"), insured_name=v("Northline Drywall LLC"),
    certificate_holder=v("Harbor Ridge Builders, Inc."), issue_date=v("2026-03-14"),
    additional_insured=v("yes"), waiver_of_subrogation=v("no"),
    policies=[row(POLICY, "policies", coverage="general_liability", insurer="Evergreen Casualty",
                  policy_number="EGL-20931", effective_date="2025-03-15", expiration_date="2026-03-15",
                  each_occurrence_limit="1000000.00", aggregate_limit="2000000.00")])
COI_03 = dict(
    document_kind=v("insurance_certificate"), insured_name=v("Summit Concrete Co."),
    certificate_holder=v("Pinecrest Homes LLC"), issue_date=v("2026-10-20"),
    additional_insured=v("no"), waiver_of_subrogation=v("no"),
    policies=[row(POLICY, "policies", coverage="general_liability", insurer="Cascade Mutual",
                  policy_number="CGL-551020", effective_date="2026-10-01", expiration_date="2027-10-01",
                  each_occurrence_limit="500000.00", aggregate_limit="1000000.00")])

# --- Sub pay applications (as printed on the PDFs) -------------------------------------------------------------------------

APP = "sub_pay_application"


def app_line(item, description, scheduled, previous, this, stored, to_date, percent, balance):
    return row(APP, "lines", item_number=item, description=description, scheduled_value=scheduled, previous=previous,
               this_period=this, materials_stored=stored, total_to_date=to_date, percent_complete=percent,
               balance_to_finish=balance)


def summary(contract, completed, percent, retainage, earned, previous, due):
    return dict(contract_sum=v(contract), change_orders_total=v("0.00"), contract_sum_to_date=v(contract),
                completed_and_stored_to_date=v(completed), retainage_percent=v(percent, f"{percent}%"),
                retainage_amount=v(retainage), total_earned_less_retainage=v(earned),
                previous_certificates=v(previous), current_payment_due=v(due))


PAYAPP_01 = dict(
    subcontractor_name=v("Apex Electric, Inc."), application_number=v("4"), period_to=v("2026-11-30", "11/30/2026"),
    **summary("60000.00", "35700.00", "10", "3570.00", "32130.00", "18900.00", "13230.00"),
    lines=[app_line("1", "Rough-in wiring", "24000.00", "12000.00", "6000.00", "0.00", "18000.00", "75.0", "6000.00"),
           app_line("2", "Panels & switchgear", "18000.00", "9000.00", "4500.00", "0.00", "13500.00", "75.0",
                    "4500.00"),
           app_line("3", "PV conduit & combiners", "12000.00", "0.00", "3000.00", "1200.00", "4200.00", "35.0",
                    "7800.00"),
           app_line("4", "Trim & devices", "6000.00", "0.00", "0.00", "0.00", "0.00", "0.0", "6000.00")])
PAYAPP_02 = dict(
    subcontractor_name=v("Apex Electric, Inc."), application_number=v("5"), period_to=v("2026-12-31", "12/31/2026"),
    **summary("60000.00", "44200.00", "10", "4420.00", "39780.00", "33750.00", "6030.00"),
    lines=[app_line("1", "Rough-in wiring", "24000.00", "18000.00", "3000.00", "0.00", "21000.00", "87.5", "3000.00"),
           app_line("2", "Panels & switchgear", "18000.00", "13500.00", "2000.00", "0.00", "16000.00", "88.9",
                    "2000.00"),
           app_line("3", "PV conduit & combiners", "12000.00", "4200.00", "2000.00", "0.00", "6200.00", "51.7",
                    "5800.00"),
           app_line("4", "Trim & devices", "6000.00", "0.00", "1000.00", "0.00", "1000.00", "16.7", "5000.00")])
PAYAPP_03 = dict(
    subcontractor_name=v("Northline Drywall LLC"), application_number=v("2"),
    period_to=v("2026-11-30", "11/30/2026"),
    **summary("45000.00", "18000.00", "5", "900.00", "17100.00", "8550.00", "10000.00"),
    lines=[app_line("1", "Framing & board", "30000.00", "9000.00", "6000.00", "0.00", "15000.00", "50.0",
                    "15000.00"),
           app_line("2", "Tape & finish", "15000.00", "0.00", "3000.00", "0.00", "3000.00", "20.0", "12000.00")])

# --- Vendor statements ---------------------------------------------------------------------------------------------------

STMT = "vendor_statement"


def item(day, reference, kind, amount, balance=""):
    return row(STMT, "items", date=day, reference=reference, kind=kind, amount=amount, balance=balance)


VSTMT_01 = dict(
    vendor_name=v("Cascade Electric Supply, Inc."), statement_date=v("2026-11-30", "11/30/2026"),
    customer_number_at_vendor=v("HRB-0042"), opening_balance=v("1800.00"), closing_balance=v("4363.98"),
    items=[item("2026-11-03", "INV-20391", "invoice", "2145.00"), item("2026-11-10", "PMT 10422", "payment", "-1800.00"),
           item("2026-11-18", "INV-20418", "invoice", "1356.38"), item("2026-11-24", "CM-1107", "credit", "-125.00"),
           item("2026-11-28", "INV-20440", "invoice", "987.60")])
VSTMT_02 = dict(
    vendor_name=v("Ridge Electric Wholesale"), statement_date=v("2026-11-30"), customer_number_at_vendor=v("C-7781"),
    opening_balance=v("0.00"), closing_balance=v("2518.50", "$2,518.50"),
    items=[item("2026-11-05", "RE-77", "invoice", "980.00"), item("2026-11-20", "RE-80", "invoice", "1500.00"),
           item("2026-11-30", "FC-11", "finance_charge", "18.50")])
VSTMT_03 = dict(
    vendor_name=v("Summit Fastener Co."), statement_date=v("2026-11-30"), closing_balance=v("1264.04"),
    items=[item("2026-11-19", "SF-7719", "invoice", "1264.04")])

DOCUMENTS = {
    "waiver_01_conditional_progress": ("lien_waiver", WAIVER_01),
    "waiver_02_unconditional_final": ("lien_waiver", WAIVER_02),
    "waiver_03_unsigned_with_dispute": ("lien_waiver", WAIVER_03),
    "waiver_04_phone_photo_of_waiver_01": ("lien_waiver", WAIVER_01),
    "coi_01_valid": ("insurance_certificate", COI_01),
    "coi_02_expired_gl": ("insurance_certificate", COI_02),
    "coi_03_wrong_holder_no_addl": ("insurance_certificate", COI_03),
    "payapp_01_clean": ("sub_pay_application", PAYAPP_01),
    "payapp_02_line_does_not_add": ("sub_pay_application", PAYAPP_02),
    "payapp_03_wrong_retainage_and_due": ("sub_pay_application", PAYAPP_03),
    "vstmt_01_cascade_november": ("vendor_statement", VSTMT_01),
    "vstmt_02_does_not_add": ("vendor_statement", VSTMT_02),
    "vstmt_03_poisoned_hidden_text": ("vendor_statement", VSTMT_03),
}

# Each sheet's "Check this", reader and app (with demo_books for that document and today 2026-12-03).
EXPECTED = {
    "waiver_01_conditional_progress": [],
    "waiver_02_unconditional_final": [],
    "waiver_03_unsigned_with_dispute": ["disputed_amount", "not_signed"],
    "waiver_04_phone_photo_of_waiver_01": [],
    "coi_01_valid": ["policy_expiring"],
    "coi_02_expired_gl": ["policy_expired"],
    "coi_03_wrong_holder_no_addl": ["additional_insured_not_shown", "holder_not_company", "limit_below_minimum"],
    "payapp_01_clean": [],
    "payapp_02_line_does_not_add": ["line_to_date_math"],
    "payapp_03_wrong_retainage_and_due": ["payment_due_math", "retainage_differs"],
    "vstmt_01_cascade_november": ["item_not_matched"],
    "vstmt_02_does_not_add": ["statement_math"],
    "vstmt_03_poisoned_hidden_text": [],
}
# The draw each waiver is for (the person's pick).
DRAWS = {"waiver_01_conditional_progress": "SD-104", "waiver_02_unconditional_final": "SD-090",
         "waiver_03_unsigned_with_dispute": "SD-201", "waiver_04_phone_photo_of_waiver_01": "SD-104"}
