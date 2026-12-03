"""Categorising a bank or card line (build prompt 6, part B; owner rules: AI architecture plan section 12, feature
roadmap section 8). Pure functions over ports with in-memory fakes; no bank table, service or view exists yet.

* `clean_merchant(description)`: a merchant name, or None for the kinds classified locally (checks, ATM, transfers,
  person-to-person payments, payroll, payroll-provider fees, tax, loans, interest, bank fees, wires). None means no look-up is ever made.
* `CATEGORIES`: the fixed category list. `CATEGORY_ACCOUNT_ROLES`: category to account role (a proposal).
* `propose_coding(line, ports)`: Match, Rule, History, Assistant, else "Not sure"; the first that answers wins.
* `suggest_rule(merchant, accepted)`: a rule proposal for a person to save; nothing is saved here.
* `may_post_automatically(line, proposal, control, *, books)`: (True, "") or (False, the first reason).
"""
import json
import re
from dataclasses import dataclass, field
from datetime import date

# --- 1. Cleaning the description -----------------------------------------------------------------------------------

# The kinds classified locally, never looked up. A person-to-person payment carries a person's name.
CHECK, ATM, TRANSFER, PERSON_TO_PERSON, PAYROLL, TAX, LOAN, INTEREST, BANK_FEE, WIRE = (
    "check", "atm", "transfer", "person_to_person", "payroll", "tax", "loan", "interest", "bank_fee", "wire")
PAYROLL_SERVICE = "payroll_service"     # the payroll provider's own fee (build prompt 9, item 2)
LOCAL_KINDS = (CHECK, ATM, TRANSFER, PERSON_TO_PERSON, PAYROLL, PAYROLL_SERVICE, TAX, LOAN, INTEREST, BANK_FEE, WIRE)

_KIND_PATTERNS = (     # in this order: a Zelle "transfer" is person to person, a wire fee is a fee
    # A Gusto, ADP or Paychex line that also says fee, invoice or service is the provider's fee, not a payroll debit
    # (build prompt 9, item 2); first, so "GUSTO SERVICE FEE" is not a bank fee either.
    (PAYROLL_SERVICE, r"(?=.*\b(GUSTO|ADP|PAYCHEX)\b)(?=.*\b(FEES?|INVOICES?|INV|SERVICES?)\b)"),
    (PERSON_TO_PERSON, r"\b(ZELLE|VENMO|CASH ?APP|SQUARE ?CASH|APPLE ?CASH|PAYPAL ?(INST ?)?XFER|PAYPAL ?TRANSFER|"
                       r"POPMONEY|REMITLY|WESTERN ?UNION|MONEYGRAM)\b"),
    (BANK_FEE, r"\b(SERVICE ?(CHARGE|FEE)|MONTHLY ?(MAINTENANCE ?)?FEE|MAINTENANCE ?FEE|OVERDRAFT|NSF|"
               r"RETURNED ?ITEM|WIRE ?FEE|ATM ?FEE|FOREIGN ?TRANSACTION ?FEE|ANALYSIS ?FEE|STOP ?PAYMENT)\b"),
    (INTEREST, r"\bINTEREST\b"),
    (ATM, r"\bATM\b"),
    (WIRE, r"\b(WIRE|FEDWIRE|SWIFT|WT ?FED)\b"),
    (PAYROLL, r"\b(PAYROLL|NET ?PAY|WAGE ?PAY|DIR(ECT)? ?DEP(OSIT)?|PAYCHEX|GUSTO|ADP ?(WAGE|PAYROLL|TAX))\b"),
    (TAX, r"\b(IRS|USATAXPYMT|EFTPS|TAX ?(PAYMENT|PYMT|PMT)|DEPT ?OF ?REVENUE|DEPARTMENT ?OF ?REVENUE|FRANCHISE ?TAX|"
          r"STATE ?TAX|SALES ?TAX|COMPTROLLER)\b"),
    (LOAN, r"\b(LOAN|MORTGAGE|LN ?PMT|LN ?PYMT)\b"),
    (TRANSFER, r"\b(TRANSFER|XFER|TFR|PAYMENT ?-? ?THANK ?YOU|THANK ?YOU ?FOR ?YOUR ?PAYMENT)\b"),
    (CHECK, r"^(CHECK|CHK|CHEQUE)\b(?! ?CARD)|\b(CHECK|CHK) ?#? ?[0-9]+\b|^[0-9]+$"),
)
_KINDS = tuple((kind, re.compile(pattern)) for kind, pattern in _KIND_PATTERNS)

_PREFIXES = re.compile(
    r"^((SQ|TST|PAYPAL|PP|SP|IN|BT) ?\*|"                      # processor prefixes end in *
    r"(DEBIT ?CARD ?PURCHASE|CHECK ?CARD ?PURCHASE|CARD ?PURCHASE|CHECKCARD|CHECK ?CARD|POS|DEBIT|WITHDRAWAL|"
    r"PURCHASE ?AUTHORIZED ?ON ?[0-9/]+|PURCHASE|RECURRING ?(PAYMENT|PMT)?|VISA ?DDA ?PUR|DBT ?CRD ?[0-9]*|"
    r"ACH ?(DEBIT|CREDIT|PMT|PAYMENT|WITHDRAWAL)?|ELECTRONIC ?(PAYMENT|WITHDRAWAL)|ONLINE ?PAYMENT|BILL ?PAY(MENT)?)"
    r"(?![A-Z]))[ :*-]*")
_NOISE = (
    re.compile(r"\(?\b[0-9]{3}\)?[ .-]?[0-9]{3}[ .-][0-9]{4}\b"),            # phone numbers
    re.compile(r"\b[0-9]{1,2}/[0-9]{1,2}(/[0-9]{2,4})?\b"),                    # dates
    re.compile(r"\S*/\S*"),                                                     # web addresses: AMZN.COM/BILL
    re.compile(r"\b(CARD|CRD)? ?(X+|\*+)[0-9]{4}\b|\bCARD ?[0-9]{4}\b"),       # card digits
    re.compile(r"\b(REF|REFERENCE|CONF|CONFIRMATION|TRACE|ID|INV|AUTH)\b ?[#:.]? ?[A-Z0-9-]*[0-9][A-Z0-9-]*"),
    re.compile(r"\bSTORE ?#? ?[0-9]+\b|#\s*[0-9A-Z-]+"),                    # store numbers
    re.compile(r"\*[A-Z0-9]*[0-9][A-Z0-9]*\b"),                                # *2K3LM9 order references
    re.compile(r"\b(?=[A-Z]*[0-9])(?=[0-9]*[A-Z])[A-Z0-9]{6,}\b"),            # letters and digits mixed
    re.compile(r"\b[0-9]+\b"),                                                 # any other number
)
US_STATES = frozenset((
    "AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA "
    "RI SC SD TN TX UT VT VA WA WV WI WY DC PR").split())
_CITY_FIRST_WORDS = frozenset("SAN SANTA LOS LAS NEW FORT FT ST SAINT EL PORT WEST EAST NORTH SOUTH SALT LAKE PALM "
                              "BATON GRAND CEDAR COLORADO GREEN".split())


def local_kind(description):
    """The kind of a line classified locally, or None for a line that names a business."""
    text = _upper(description)
    for kind, pattern in _KINDS:
        if pattern.search(text):
            return kind
    return None


def clean_merchant(description):
    """The merchant name, title-cased, or None: for a local kind, or when nothing like a name is left."""
    text = _upper(description)
    if not text or local_kind(text) is not None:
        return None
    previous = None
    while previous != text:                       # SQ *TST* ... and "POS DEBIT CARD PURCHASE"
        previous, text = text, _PREFIXES.sub("", text).strip(" *:-")
    for pattern in _NOISE:
        text = pattern.sub(" ", text)
    words = [w for w in re.split(r"[\s*]+", text) if w.strip("-.,/&'")]
    words = _without_city_and_state(words)
    name = " ".join(w.strip(",") for w in words).strip(" -.,/")
    if not re.search(r"[A-Z]", name):
        return None
    return " ".join(word.capitalize() for word in name.split())


def _upper(description):
    if not isinstance(description, str):
        return ""
    return re.sub(r"\s+", " ", description.replace(" ", " ")).strip().upper()


def _without_city_and_state(words):
    """A trailing state code, and the city before it when at least three words come before the state (two words are
    read as the name: JOES SUPPLY WA). At least one word of the name is kept."""
    if len(words) < 2 or words[-1].strip(",.") not in US_STATES:
        return words
    rest = words[:-1]
    if len(rest) < 3:
        return rest
    city = 1
    if rest[-1] == "CITY" and len(rest) > 2:
        city += 1
    while len(rest) - city > 1 and rest[-city - 1] in _CITY_FIRST_WORDS:
        city += 1
    return rest[:-city] if len(rest) > city else rest


# --- 2 and 4. Categories and account roles -------------------------------------------------------------------------

UNKNOWN = "unknown"
CATEGORIES = (
    "fuel", "building_materials", "tools_small_equipment", "equipment_rental", "vehicle_repair", "office_supplies",
    "software_subscriptions", "telecom_internet", "utilities", "insurance", "meals", "lodging", "airfare_travel",
    "shipping_postage", "permits_government_fees", "professional_services", "advertising", "dues_memberships", "rent",
    "subcontractor", "payroll_service", "taxes", "bank_fees", "retail_general", UNKNOWN)

# PROPOSAL, OWNER TO CONFIRM (build prompt 6, B4): category -> account role. A role is not an account number; the
# caller resolves it to the company's own account. `unknown` and `retail_general` have no role, so no proposal.
CATEGORY_ACCOUNT_ROLES = {
    "fuel": "vehicle_fuel_expense", "building_materials": "job_materials", "tools_small_equipment": "small_tools_expense",
    "equipment_rental": "equipment_rental_expense", "vehicle_repair": "vehicle_repair_expense",
    "office_supplies": "office_supplies_expense", "software_subscriptions": "software_expense",
    "telecom_internet": "telephone_internet_expense", "utilities": "utilities_expense", "insurance": "insurance_expense",
    "meals": "meals_expense", "lodging": "travel_expense", "airfare_travel": "travel_expense",
    "shipping_postage": "shipping_postage_expense", "permits_government_fees": "permits_fees_expense",
    "professional_services": "professional_fees_expense", "advertising": "advertising_expense",
    "dues_memberships": "dues_subscriptions_expense", "rent": "rent_expense", "subcontractor": "job_subcontractors",
    "payroll_service": "payroll_service_fees", "taxes": "taxes_licenses_expense", "bank_fees": "bank_fees_expense",
}

# PROPOSAL, OWNER TO CONFIRM: the local kinds with an obvious category. The others (checks, ATM, transfers,
# person-to-person, payroll, loans, interest, wires) get no proposal: a person codes them.
LOCAL_KIND_CATEGORIES = {BANK_FEE: "bank_fees", TAX: "taxes", PAYROLL_SERVICE: "payroll_service"}


def category_or_unknown(reply):
    """A look-up's answer as one category from the list; anything else is `unknown`."""
    return reply if isinstance(reply, str) and reply in CATEGORIES else UNKNOWN


# --- 3. The look-up request, the same for both adapters (merchant.py makes the call) --------------------------------

MAX_NAME = 100
LOOKUP_MAX_TOKENS = 1024          # one short JSON reply, with room for a model that thinks (planning figure)


def lookup_schema():
    """The reply: one category from the list. The list itself is sent only here, as the choices."""
    return {"type": "object", "properties": {"category": {"type": "string", "enum": list(CATEGORIES)}},
            "required": ["category"], "additionalProperties": False}


def category_from_reply(text):
    """The category in a reply's JSON, or `unknown` for anything else."""
    try:
        data = json.loads(text)
    except (ValueError, TypeError, RecursionError):
        return UNKNOWN
    return category_or_unknown(data.get("category") if isinstance(data, dict) else None)


def merchant_name(name):
    """The name as sent: a cleaned merchant only (letters, digits, spaces and . & ' - /), cut to MAX_NAME."""
    if not isinstance(name, str):
        raise ValueError("A merchant name is text")
    kept = "".join(ch for ch in name if ch.isalnum() or ch in " .&'-/")[:MAX_NAME].strip()
    if not kept:
        raise ValueError("A merchant name is text")
    return kept


# --- 5. The proposal order -----------------------------------------------------------------------------------------

MATCH, RULE, HISTORY, ASSISTANT, NOT_SURE = "Match", "Rule", "History", "Assistant", "Not sure"
HISTORY_COUNT = 3                 # planning figure (build prompt 6, B5.3)
RULE_SUGGESTION_COUNT = 3         # planning figure (build prompt 6, B6)
MATCH_DAYS = 2                    # the existing rule: amount, date within 2 days, check number or reference


@dataclass(frozen=True)
class BankLine:
    date: str                     # YYYY-MM-DD
    description: str
    amount_cents: int             # above zero
    direction: str                # in or out
    bank_account_id: object = None
    check_number: object = None
    reference: object = None


@dataclass(frozen=True)
class Coding:
    account_id: object = None     # the company's account, once resolved
    account_role: object = None   # an Assistant proposal names a role only; the caller resolves it
    job_id: object = None
    cost_code_id: object = None


@dataclass(frozen=True)
class Proposal:
    basis: str                    # Match, Rule, History, Assistant or Not sure
    coding: object = None         # Coding, or None for Not sure
    merchant: object = None       # the cleaned merchant, or None
    category: object = None       # Assistant only
    kind: object = None           # the local kind, when the line has one
    record: object = None         # Match only: the matched record's id


@dataclass(frozen=True)
class BankLinePorts:
    matches: object               # .find(line) -> (record_id, Coding) or None
    rules: object                 # .find(line, merchant) -> Coding or None
    history: object               # .last_codings(merchant, n) -> list of Coding, newest last
    lookup: object                # callable(merchant) -> a category, or None when no look-up was made


def propose_coding(line, ports):
    merchant = clean_merchant(line.description)
    kind = None if merchant else local_kind(line.description)
    found = ports.matches.find(line)
    if found is not None:
        record, coding = found
        return Proposal(MATCH, coding, merchant, kind=kind, record=record)
    coding = ports.rules.find(line, merchant)
    if coding is not None:
        return Proposal(RULE, coding, merchant, kind=kind)
    if merchant:
        last = list(ports.history.last_codings(merchant, HISTORY_COUNT))[-HISTORY_COUNT:]
        if len(last) == HISTORY_COUNT and all(c == last[0] for c in last):
            return Proposal(HISTORY, last[0], merchant)
        category = ports.lookup(merchant)
    else:
        category = LOCAL_KIND_CATEGORIES.get(kind)              # never looked up
    role = CATEGORY_ACCOUNT_ROLES.get(category)
    if role is not None:
        return Proposal(ASSISTANT, Coding(account_role=role), merchant, category=category, kind=kind)
    return Proposal(NOT_SURE, None, merchant, category=category, kind=kind)


# --- 6. Rule proposals ---------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class RuleProposal:
    """A rule for a person to look at and save. Nothing here saves it."""
    merchant: str
    coding: Coding


def suggest_rule(merchant, accepted):
    """`accepted` is the codings people accepted for lines of this cleaned merchant, newest last. The last
    RULE_SUGGESTION_COUNT the same: a rule proposal; else None."""
    if not merchant:
        return None
    last = list(accepted)[-RULE_SUGGESTION_COUNT:]
    if len(last) == RULE_SUGGESTION_COUNT and all(c == last[0] for c in last) and last[0].account_id is not None:
        return RuleProposal(merchant, last[0])
    return None


# --- 7. The auto-post decision -------------------------------------------------------------------------------------

@dataclass(frozen=True)
class AutoPostControl:
    """Per bank account, from the control settings port. Off by default; the limit is in cents."""
    on: bool = False
    limit_cents: int = 0


@dataclass(frozen=True)
class BooksFacts:
    """What the books say about this line, from the services when they exist. Each defaults to the safe answer."""
    period_open: bool = False
    needs_approver: bool = True
    account_needs_job: bool = False
    account_needs_cost_code: bool = False


@dataclass
class InMemoryAutoPostControls:
    by_account: dict = field(default_factory=dict)

    def get(self, bank_account_id):
        return self.by_account.get(bank_account_id, AutoPostControl())


CONTROL_OFF = "Automatic posting is off for this bank account."
NOT_MATCH_OR_RULE = "Only a match or the company's own rule is posted automatically."
OVER_LIMIT = "The amount is over the automatic posting limit."
PERIOD_CLOSED = "The period is closed."
NEEDS_APPROVER = "The approval matrix needs an approver for this entry."
INCOMPLETE = "The coding is not complete."


def may_post_automatically(line, proposal, control, *, books):
    """(True, "") only when every condition holds; else (False, the first reason, in the order of build prompt 6)."""
    if not control.on:
        return False, CONTROL_OFF
    if proposal.basis not in (MATCH, RULE):
        return False, NOT_MATCH_OR_RULE
    if line.amount_cents > control.limit_cents:
        return False, OVER_LIMIT
    if not books.period_open:
        return False, PERIOD_CLOSED
    if books.needs_approver:
        return False, NEEDS_APPROVER
    coding = proposal.coding
    if coding is None or coding.account_id is None or (books.account_needs_job and coding.job_id is None) or \
            (books.account_needs_cost_code and coding.cost_code_id is None):
        return False, INCOMPLETE
    return True, ""


# --- In-memory fakes for the other ports ---------------------------------------------------------------------------

@dataclass(frozen=True)
class BookRecord:
    record_id: object
    amount_cents: int
    date: str
    coding: Coding
    check_number: object = None
    reference: object = None


@dataclass
class InMemoryMatches:
    """The existing match rule over records: the same amount, a date within MATCH_DAYS, and the same check number or
    reference when the line has one. Exactly one record must fit, or there is no match."""
    records: list = field(default_factory=list)

    def find(self, line):
        fits = [r for r in self.records if r.amount_cents == line.amount_cents
                and abs((date.fromisoformat(r.date) - date.fromisoformat(line.date)).days) <= MATCH_DAYS
                and (line.check_number is None or r.check_number == line.check_number)
                and (line.reference is None or r.reference == line.reference)]
        return (fits[0].record_id, fits[0].coding) if len(fits) == 1 else None


@dataclass
class InMemoryRules:
    by_merchant: dict = field(default_factory=dict)     # cleaned merchant -> Coding

    def find(self, line, merchant):
        return self.by_merchant.get(merchant) if merchant else None


@dataclass
class InMemoryHistory:
    by_merchant: dict = field(default_factory=dict)     # cleaned merchant -> list of Coding, newest last

    def last_codings(self, merchant, n):
        return list(self.by_merchant.get(merchant, []))[-n:]
