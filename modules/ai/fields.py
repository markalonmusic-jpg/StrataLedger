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

DOCUMENT_TYPES = {doc.code: doc for doc in (VENDOR_BILL, DELIVERY_TICKET, VENDOR_INTAKE)}
OTHER = "other"
REPLY_TYPES = tuple(DOCUMENT_TYPES) + (OTHER,)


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
    accepted (contract section 1 item 3)."""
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
