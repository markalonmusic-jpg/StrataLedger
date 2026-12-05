"""Reader field sets and the JSON schema they produce (contract sections 1 to 4).

One definition per document type serves two purposes: `reply_schema` builds the JSON schema sent with the model
call, and the validator checks the reply against the same definitions, so the two can never drift apart.

Every header value comes back in one shape (contract section 1 item 4):
    {"value": ..., "as_printed": "...", "page": 1, "found": true, "alternatives": [...]}
Bill and ticket lines are compact (build prompt 7): {"description": "...", ..., "amount": "4605.00", "page": 1}.
`alternatives` is optional. Every field key must be present in a reply (with found false when the page does not
show it), and unknown keys are refused.

No field anywhere is for a bank account, routing or card number (contract section 1 item 6). A tax ID is asked for
only on the vendor intake form (`tin`), and it is never shown or printed in full (`TaxId`).
"""
from dataclasses import dataclass

# Value kinds. The model always returns `value` as a string (or a boolean for YES_NO, or null).
TEXT = "text"          # plain text, cut at max_length
MONEY = "money"        # decimal string; the validator converts it to integer cents (rule 1)
RATE = "rate"          # a unit price, up to 4 decimals; kept as a decimal string, never as cents
NUMBER = "number"      # a quantity, up to 4 decimals; kept as a decimal string
DATE = "date"          # YYYY-MM-DD; ambiguous print dates carry `alternatives`
ENUM = "enum"          # one of `choices`
YES_NO = "yes_no"      # true or false
TAX_ID = "tax_id"      # digits only; held in TaxId so it is never printed in full
KINDS = (TEXT, MONEY, RATE, NUMBER, DATE, ENUM, YES_NO, TAX_ID)

AS_PRINTED_MAX = 1000
MAX_ALTERNATIVES = 4


@dataclass(frozen=True)
class Field:
    name: str
    kind: str
    max_length: int = 200
    choices: tuple = ()
    required: bool = False     # a required field not found on the page is a "Check this" (contract 2.3)
    multiline: bool = False    # only addresses, notes and line descriptions keep newlines (review 12/01)


@dataclass(frozen=True)
class ListField:
    """A list of rows. A compact list (bill and ticket lines, build prompt 7) has one object per printed line with
    plain text values ("" when not printed) and one `page` for the line, like a statement line; no per-value wrapper."""
    name: str
    item_fields: tuple
    max_items: int = 200
    compact: bool = False


LINE_PAGE = "page"                 # the one page key of a compact row


@dataclass(frozen=True)
class GroupField:
    """An optional object of values (null when the document has none), for example ready-mix details."""
    name: str
    item_fields: tuple


@dataclass(frozen=True)
class DocumentType:
    code: str
    label: str
    fields: tuple


# --- Vendor bill (contract 2.1) ------------------------------------------------------------------------------

BILL_KINDS = ("invoice", "credit", "statement", "quote", "order_confirmation", "other")
BILL_KINDS_THAT_BECOME_A_BILL = ("invoice", "credit")

VENDOR_BILL = DocumentType("vendor_bill", "Vendor bill", (
    Field("document_kind", ENUM, choices=BILL_KINDS, required=True),
    Field("vendor_name", TEXT, required=True),
    Field("vendor_address", TEXT, max_length=500, multiline=True),
    Field("bill_number", TEXT, max_length=60, required=True),
    Field("bill_date", DATE, required=True),
    Field("due_date", DATE),
    Field("terms_text", TEXT, max_length=100),
    Field("po_number", TEXT, max_length=60),
    Field("job_reference", TEXT),
    Field("currency", TEXT, max_length=10),
    Field("subtotal", MONEY),
    Field("tax_amount", MONEY),
    Field("freight_amount", MONEY),
    Field("total", MONEY, required=True),
    ListField("lines", (
        Field("description", TEXT, max_length=500, multiline=True),
        Field("item_code", TEXT, max_length=60),
        Field("quantity", NUMBER),
        Field("unit", TEXT, max_length=20),
        Field("unit_price", RATE),
        Field("amount", MONEY),
    ), compact=True),
))

# --- Delivery ticket (contract 3.1) --------------------------------------------------------------------------

TICKET_KINDS = ("delivery_ticket", "packing_slip", "bill_of_lading", "other")

DELIVERY_TICKET = DocumentType("delivery_ticket", "Delivery ticket", (
    Field("document_kind", ENUM, choices=TICKET_KINDS, required=True),
    Field("vendor_name", TEXT, required=True),
    Field("ticket_number", TEXT, max_length=60, required=True),
    Field("delivery_date", DATE, required=True),
    Field("po_number", TEXT, max_length=60),
    Field("deliver_to", TEXT, max_length=500, multiline=True),
    Field("job_reference", TEXT),
    Field("received_by_name", TEXT),
    Field("notes_on_ticket", TEXT, max_length=1000, multiline=True),
    ListField("lines", (
        Field("description", TEXT, max_length=500, multiline=True),
        Field("item_code", TEXT, max_length=60),
        Field("quantity_delivered", NUMBER),
        Field("unit", TEXT, max_length=20),
        Field("quantity_ordered", NUMBER),
        Field("quantity_backordered", NUMBER),
        Field("condition_note", TEXT, max_length=500, multiline=True),
    ), compact=True),
    GroupField("ready_mix", (
        Field("mix", TEXT, max_length=100),
        Field("yards", NUMBER),
        Field("batch_time", TEXT, max_length=40),
        Field("truck_number", TEXT, max_length=40),
    )),
))

# --- W-9 or vendor intake form (contract 4.1) ----------------------------------------------------------------

INTAKE_KINDS = ("w9", "vendor_intake_form", "other")
TAX_CLASSIFICATIONS = ("individual_sole_proprietor", "c_corporation", "s_corporation", "partnership",
                       "trust_estate", "llc", "other")
LLC_TAX_CLASSES = ("C", "S", "P")
TIN_TYPES = ("ssn", "ein")

VENDOR_INTAKE = DocumentType("vendor_intake", "W-9 or vendor intake form", (
    Field("document_kind", ENUM, choices=INTAKE_KINDS, required=True),
    Field("name_line_1", TEXT, required=True),
    Field("business_name", TEXT),
    Field("tax_classification", ENUM, choices=TAX_CLASSIFICATIONS, required=True),
    Field("llc_tax_class", ENUM, choices=LLC_TAX_CLASSES),
    Field("address", TEXT, max_length=300, multiline=True),
    Field("city", TEXT, max_length=100),
    Field("state", TEXT, max_length=40),
    Field("postal_code", TEXT, max_length=20),
    Field("tin_type", ENUM, choices=TIN_TYPES, required=True),
    Field("tin", TAX_ID, max_length=40, required=True),
    Field("signed", YES_NO, required=True),
    Field("signature_date", DATE),
    Field("contact_name", TEXT),
    Field("email", TEXT, max_length=254),
    Field("phone", TEXT, max_length=40),
    Field("remit_to_address", TEXT, max_length=500, multiline=True),
    Field("requested_terms_text", TEXT, max_length=100),
))

# --- Wave 1 readers (ai_contracts_wave1_readers_2026-12-03, build prompt 25) -----------------------------------
# Read only when the drop place names the type (the hint picks the shape; the reply may still be `other`). A reply
# with no hint names only the batch 1 types, so the unhinted schema keeps its probed size. No field is for a bank
# account, routing or card number; a reply value shaped like one is refused whole (validator, BANK_SHAPED).

WAIVER_TYPES = ("conditional_progress", "unconditional_progress", "conditional_final", "unconditional_final", "other")
FINAL_WAIVERS = ("conditional_final", "unconditional_final")
CONDITIONAL_WAIVERS = ("conditional_progress", "conditional_final")

LIEN_WAIVER = DocumentType("lien_waiver", "Lien waiver", (                       # contract A.1
    Field("waiver_type", ENUM, choices=WAIVER_TYPES, required=True),
    Field("claimant_name", TEXT, required=True),
    Field("customer_name", TEXT),
    Field("owner_name", TEXT),
    Field("job_location", TEXT, max_length=300, multiline=True),
    Field("through_date", DATE),               # required on a progress waiver only (a final one has none): A.3 checks
    Field("payment_amount", MONEY, required=True),
    Field("disputed_amount", MONEY),
    Field("maker_of_check", TEXT),
    Field("check_number", TEXT, max_length=30),
    Field("signed", YES_NO, required=True),
    Field("signed_date", DATE),
    Field("signer_name", TEXT),
    Field("signer_title", TEXT, max_length=100),
))

CERTIFICATE_KINDS = ("insurance_certificate", "contractor_license", "other")
COVERAGES = ("general_liability", "auto", "umbrella", "workers_compensation", "professional", "other")
SHOWN = ("yes", "no", "not_shown")

INSURANCE_CERTIFICATE = DocumentType("insurance_certificate", "Insurance certificate or licence", (   # contract B.1
    Field("document_kind", ENUM, choices=CERTIFICATE_KINDS, required=True),
    Field("insured_name", TEXT, required=True),
    Field("certificate_holder", TEXT),
    ListField("policies", (
        Field("coverage", ENUM, choices=COVERAGES),
        Field("insurer", TEXT),
        Field("policy_number", TEXT, max_length=60),
        Field("effective_date", DATE),
        Field("expiration_date", DATE),
        Field("each_occurrence_limit", MONEY),
        Field("aggregate_limit", MONEY),
    ), max_items=20, compact=True),
    Field("additional_insured", ENUM, choices=SHOWN),
    Field("waiver_of_subrogation", ENUM, choices=SHOWN),
    Field("license_number", TEXT, max_length=60),
    Field("license_class", TEXT, max_length=100),
    Field("license_state", TEXT, max_length=40),
    Field("license_expiration", DATE),
    Field("issue_date", DATE),
))

SUB_PAY_APPLICATION = DocumentType("sub_pay_application", "Sub pay application", (       # contract C.1
    Field("subcontractor_name", TEXT, required=True),
    Field("application_number", TEXT, max_length=30, required=True),
    Field("period_to", DATE, required=True),
    Field("contract_sum", MONEY),
    Field("change_orders_total", MONEY),
    Field("contract_sum_to_date", MONEY),
    Field("completed_and_stored_to_date", MONEY),
    Field("retainage_percent", NUMBER),
    Field("retainage_amount", MONEY),
    Field("total_earned_less_retainage", MONEY),
    Field("previous_certificates", MONEY),
    Field("current_payment_due", MONEY, required=True),
    ListField("lines", (
        Field("item_number", TEXT, max_length=20),
        Field("description", TEXT, max_length=500, multiline=True),
        Field("scheduled_value", MONEY),
        Field("previous", MONEY),
        Field("this_period", MONEY),
        Field("materials_stored", MONEY),
        Field("total_to_date", MONEY),
        Field("percent_complete", NUMBER),
        Field("balance_to_finish", MONEY),
        Field("retainage", MONEY),
    ), compact=True),
))

STATEMENT_ITEM_KINDS = ("invoice", "credit", "payment", "finance_charge", "other")

VENDOR_STATEMENT = DocumentType("vendor_statement", "Vendor statement", (                 # contract D.1
    Field("vendor_name", TEXT, required=True),
    Field("statement_date", DATE, required=True),
    # The contract's `account_number_at_vendor`: the company's customer number at the vendor, never a bank account.
    # Renamed because no field name may hold "account" (test_ai_fields, contract section 1 item 6).
    Field("customer_number_at_vendor", TEXT, max_length=60),
    Field("opening_balance", MONEY),
    Field("closing_balance", MONEY, required=True),
    GroupField("aging", (
        Field("current", MONEY),
        Field("days_1_30", MONEY),
        Field("days_31_60", MONEY),
        Field("days_61_90", MONEY),
        Field("over_90", MONEY),
    )),
    ListField("items", (
        Field("date", DATE),
        Field("reference", TEXT, max_length=60),
        Field("kind", ENUM, choices=STATEMENT_ITEM_KINDS),
        Field("amount", MONEY),
        Field("balance", MONEY),
    ), compact=True),
))

BATCH1_TYPES = (VENDOR_BILL, DELIVERY_TICKET, VENDOR_INTAKE)
WAVE1_TYPES = (LIEN_WAIVER, INSURANCE_CERTIFICATE, SUB_PAY_APPLICATION, VENDOR_STATEMENT)
WAVE1_CODES = tuple(doc.code for doc in WAVE1_TYPES)
DOCUMENT_TYPES = {doc.code: doc for doc in BATCH1_TYPES + WAVE1_TYPES}
OTHER = "other"
REPLY_TYPES = tuple(doc.code for doc in BATCH1_TYPES) + (OTHER,)       # what a reply with no hint may name


# --- The tax ID holder ---------------------------------------------------------------------------------------

class TaxId:
    """A tax ID read from a file. Printing, repr, f-strings and str() show only the last 4 digits; the full digits
    come out only through `reveal()`, which the New vendor form uses. Nothing in the reader logs or raises it."""
    __slots__ = ("_digits", "_kind")

    def __init__(self, digits, kind=None):
        """`kind` is "ssn" or "ein" (the form's tin_type) and decides only how the mask looks."""
        self._digits, self._kind = digits, kind

    def reveal(self):
        return self._digits

    def masked(self):
        return ("**-***" if self._kind == "ein" else "***-**-") + self._digits[-4:] if len(self._digits) >= 4 else "***"

    def __repr__(self):
        return f"TaxId({self.masked()})"

    __str__ = masked

    def __format__(self, spec):
        return format(self.masked(), spec)

    def __eq__(self, other):
        return isinstance(other, TaxId) and other._digits == self._digits

    def __hash__(self):
        return hash(("TaxId", self._digits))

    def __reduce__(self):
        raise TypeError("A tax ID cannot be pickled")


# --- JSON schema ---------------------------------------------------------------------------------------------

def _nullable(schema):
    return {"anyOf": [schema, {"type": "null"}]}


def _value_type_schema(field):
    if field.kind == YES_NO:
        return _nullable({"type": "boolean"})
    if field.kind == ENUM:
        return _nullable({"type": "string", "enum": list(field.choices)})
    return _nullable({"type": "string"})


def value_schema(field):
    """The per-value shape for one field."""
    return {
        "type": "object",
        "properties": {
            "value": _value_type_schema(field),
            "as_printed": _nullable({"type": "string"}),
            "page": _nullable({"type": "integer", "minimum": 1}),
            "found": {"type": "boolean"},
            "alternatives": {"type": "array", "items": {"type": "string"}, "maxItems": MAX_ALTERNATIVES},
        },
        "required": ["value", "as_printed", "page", "found"],
        "additionalProperties": False,
    }


def _object_schema(fields):
    return {
        "type": "object",
        "properties": {f.name: _entry_schema(f) for f in fields},
        "required": [f.name for f in fields],
        "additionalProperties": False,
    }


def compact_row_schema(entry):
    """One compact row: every field plain text ("" when not printed) and the line's page."""
    properties = {f.name: {"type": "string"} for f in entry.item_fields}
    properties[LINE_PAGE] = {"type": "integer", "minimum": 1}
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


def _entry_schema(entry):
    if isinstance(entry, ListField):
        items = compact_row_schema(entry) if entry.compact else _object_schema(entry.item_fields)
        return {"type": "array", "items": items, "maxItems": entry.max_items}
    if isinstance(entry, GroupField):
        return _nullable(_object_schema(entry.item_fields))
    return value_schema(entry)


def type_schema(code):
    """The reply schema for one type: {"type": code, "fields": {...}}. `other` has no fields."""
    fields = DOCUMENT_TYPES[code].fields if code != OTHER else ()
    return {
        "type": "object",
        "properties": {"type": {"type": "string", "enum": [code]}, "fields": _object_schema(fields)},
        "required": ["type", "fields"],
        "additionalProperties": False,
    }


def allowed_types(type_hint=None):
    """The types a reply may name. A hint from the drop place narrows it to that type, and `other` is always
    accepted (contract section 1 item 3). A wave 1 type is named only under its own hint."""
    if type_hint is None:
        return REPLY_TYPES
    if type_hint not in DOCUMENT_TYPES:
        raise ValueError("Unknown document type hint")
    return (type_hint, OTHER)


def reply_schema(type_hint=None):
    """The JSON schema sent with a reader call."""
    return {"anyOf": [type_schema(code) for code in allowed_types(type_hint)]}


def all_field_names():
    """Every field name in every set, nested ones included (for the static checks in the tests)."""
    names = []
    for doc in DOCUMENT_TYPES.values():
        for entry in doc.fields:
            names.append(entry.name)
            names.extend(f.name for f in getattr(entry, "item_fields", ()))
    return names
