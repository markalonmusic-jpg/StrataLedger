"""Stand-in ports for the wave 1 readers' book comparisons (build prompt 25, Part B; contract F: wave 1 waits for
subcontracts, sub draws and waivers, and vendor_document).

The real services do not exist yet, so the comparisons read these in-memory books: vendors, sub draws, subcontracts
(schedule of values, approved change orders, retainage terms, draws recorded), the company's coverage requirements
per vendor type, and each vendor's bills, credits and payments. Every amount is integer cents (rule 1); a percent is
a decimal string. Nothing here writes: the readers only compare, and a click goes through cards.py.

`demo_books()` is the made-up books the batch 2 expected sheets describe (the smoke tool's --fake-books).
"""
import re
from dataclasses import dataclass, field

_SUFFIXES = {"inc", "incorporated", "llc", "l l c", "co", "company", "corp", "corporation", "ltd", "the"}


def name_key(name):
    """A name for matching: letters and digits only, lower case, without Inc, LLC, Co. and the like."""
    words = re.findall(r"[a-z0-9]+", str(name or "").casefold().replace("&", " and "))
    while words and words[-1] in _SUFFIXES:
        words.pop()
    return " ".join(w for w in words if w != "the")


def reference_key(text):
    """A document number for matching: letters and digits only, upper case ("INV-20391" = "inv 20391")."""
    return re.sub(r"[^0-9A-Za-z]", "", str(text or "")).upper()


@dataclass(frozen=True)
class BookVendor:
    code: str
    name: str
    vendor_type: str = ""


@dataclass(frozen=True)
class SovLine:
    item_number: str
    description: str
    scheduled_value: int                  # cents, the original schedule of values
    approved_change_orders: int = 0       # cents of approved change orders on this line


@dataclass(frozen=True)
class Subcontract:
    number: str
    vendor_code: str
    job: str
    lines: tuple                          # SovLine
    retainage_percent: str                # "10"
    open: bool = True
    final_waiver_required: bool = True


@dataclass(frozen=True)
class SubDraw:
    number: str
    subcontract: str
    vendor_code: str
    job: str
    period_end: str                       # YYYY-MM-DD
    amount: int                           # cents
    to_date: dict = field(default_factory=dict)    # item number -> cents billed to date through this draw
    paid: bool = False
    pay_run_hold: bool = True             # held until a waiver clears it (the draw's state)


@dataclass(frozen=True)
class CoverageRequirement:
    coverage: str                         # fields.COVERAGES
    each_occurrence_min: int = 0          # cents; 0 for no minimum
    aggregate_min: int = 0
    additional_insured: bool = False


@dataclass(frozen=True)
class BookBill:
    number: str
    date: str
    amount: int
    open_amount: int


@dataclass(frozen=True)
class BookCredit:
    number: str
    date: str
    amount: int                           # positive cents
    applied: bool


@dataclass(frozen=True)
class BookPayment:
    reference: str                        # the check or payment number
    date: str
    amount: int                           # positive cents


@dataclass
class InMemoryWave1Books:
    company_name: str = ""
    vendors: tuple = ()
    subcontracts: tuple = ()
    draws: tuple = ()
    requirements: dict = field(default_factory=dict)        # vendor type -> tuple of CoverageRequirement
    bills: dict = field(default_factory=dict)               # vendor code -> tuple of BookBill
    credits: dict = field(default_factory=dict)
    payments: dict = field(default_factory=dict)

    def match_vendor(self, name):
        """The one vendor whose name matches, or None (no match, or more than one)."""
        key = name_key(name)
        found = [v for v in self.vendors if key and name_key(v.name) == key]
        return found[0] if len(found) == 1 else None

    def is_company(self, name):
        return bool(name_key(name)) and name_key(name) == name_key(self.company_name)

    def draw(self, number):
        return next((d for d in self.draws if d.number == number), None)

    def subcontract(self, number):
        return next((s for s in self.subcontracts if s.number == number), None)

    def open_subcontracts(self, vendor_code):
        return tuple(s for s in self.subcontracts if s.vendor_code == vendor_code and s.open)

    def open_draws(self, vendor_code):
        return tuple(d for d in self.draws if d.vendor_code == vendor_code and not d.paid)

    def draws_for(self, subcontract_number):
        return tuple(d for d in self.draws if d.subcontract == subcontract_number)

    def requirements_for(self, vendor):
        return tuple(self.requirements.get(vendor.vendor_type, ())) if vendor is not None else ()

    def vendor_bills(self, vendor_code):
        return tuple(self.bills.get(vendor_code, ()))

    def vendor_credits(self, vendor_code):
        return tuple(self.credits.get(vendor_code, ()))

    def vendor_payments(self, vendor_code):
        return tuple(self.payments.get(vendor_code, ()))


def demo_books(document=""):
    """The made-up books the batch 2 expected sheets describe (Harbor Ridge Builders, Inc.), for the smoke tool's
    --fake-books. Every name and amount is invented. `document` is the file's name: each sheet is its own moment in
    the books, so pay application 5 (payapp_02) sees application 4 recorded and application 4 (payapp_01) does not.

    * Waivers: SD-104 (Apex, 18,450.00 through 2026-11-30), SD-201 (Northline, 9,500.00 through 2026-11-15) and SD-090
      (Summit, 62,100.00, paid; a final waiver is due). Each sits on a subcontract closed to new pay applications, so
      a pay application still finds the vendor's one open subcontract.
    * Pay applications: Apex's and Northline's open subcontracts on RI0001-002 hold the printed schedules of values and
      10% retainage (payapp_03 prints 5%); applications 3 (Apex) and 1 (Northline) are recorded.
    * Certificates: a subcontractor must carry general liability of 1,000,000.00 each occurrence and name the company
      as additional insured.
    * Statements: Cascade's books hold INV-20391 and INV-20418, not INV-20440, and CM-1107 not applied; Ridge holds
      RE-77 and RE-80; Summit Fastener holds SF-7719."""
    apex, summit, northline = (BookVendor("APEX", "Apex Electric, Inc.", "subcontractor"),
                               BookVendor("SUMMIT", "Summit Concrete Co.", "subcontractor"),
                               BookVendor("NORTHLINE", "Northline Drywall LLC", "subcontractor"))
    cascade, ridge, fastener = (BookVendor("CASCADE", "Cascade Electric Supply, Inc.", "supplier"),
                                BookVendor("RIDGE", "Ridge Electric Wholesale", "supplier"),
                                BookVendor("SUMMITF", "Summit Fastener Co.", "supplier"))
    apex_sov = (SovLine("1", "Rough-in wiring", 2400000), SovLine("2", "Panels & switchgear", 1800000),
                SovLine("3", "PV conduit & combiners", 1200000), SovLine("4", "Trim & devices", 600000))
    northline_sov = (SovLine("1", "Framing & board", 3000000), SovLine("2", "Tape & finish", 1500000))
    apex_draws = [SubDraw("SD-103", "SC-0001-002-01", "APEX", "RI0001-002", "2026-10-31", 1890000,
                          {"1": 1200000, "2": 900000, "3": 0, "4": 0}, paid=True, pay_run_hold=False)]
    if str(document).lower().startswith("payapp_02"):
        apex_draws.append(SubDraw("SD-105", "SC-0001-002-01", "APEX", "RI0001-002", "2026-11-30", 1323000,
                                  {"1": 1800000, "2": 1350000, "3": 420000, "4": 0}, paid=True, pay_run_hold=False))
    return InMemoryWave1Books(
        company_name="Harbor Ridge Builders, Inc.",
        vendors=(apex, summit, northline, cascade, ridge, fastener),
        subcontracts=(Subcontract("SC-0001-002-01", "APEX", "RI0001-002", apex_sov, "10"),
                      Subcontract("SC-0001-002-02", "NORTHLINE", "RI0001-002", northline_sov, "10"),
                      Subcontract("SC-0001-002-03", "APEX", "RI0001-002", (SovLine("1", "Rooftop service", 1845000),),
                                  "10", open=False),
                      Subcontract("SC-0002-004-01", "NORTHLINE", "RI0002-004", (SovLine("1", "Gym drywall", 950000),),
                                  "10", open=False),
                      Subcontract("SC-0001-001-01", "SUMMIT", "RI0001-001", (SovLine("1", "Concrete", 6210000),),
                                  "10", open=False)),
        draws=(*apex_draws,
               SubDraw("SD-151", "SC-0001-002-02", "NORTHLINE", "RI0001-002", "2026-10-31", 855000,
                       {"1": 900000, "2": 0}, paid=True, pay_run_hold=False),
               SubDraw("SD-104", "SC-0001-002-03", "APEX", "RI0001-002", "2026-11-30", 1845000),
               SubDraw("SD-201", "SC-0002-004-01", "NORTHLINE", "RI0002-004", "2026-11-15", 950000),
               SubDraw("SD-090", "SC-0001-001-01", "SUMMIT", "RI0001-001", "2026-11-15", 6210000, paid=True,
                       pay_run_hold=False)),
        requirements={"subcontractor": (CoverageRequirement("general_liability", 100000000, 0, True),)},
        bills={"CASCADE": (BookBill("INV-20391", "2026-11-03", 214500, 214500),
                           BookBill("INV-20418", "2026-11-18", 135638, 135638)),
               "RIDGE": (BookBill("RE-77", "2026-11-05", 98000, 98000), BookBill("RE-80", "2026-11-20", 150000,
                                                                                  150000)),
               "SUMMITF": (BookBill("SF-7719", "2026-11-19", 126404, 126404),)},
        credits={"CASCADE": (BookCredit("CM-1107", "2026-11-24", 12500, applied=False),)},
        payments={"CASCADE": (BookPayment("10422", "2026-11-10", 180000),)},
    )
