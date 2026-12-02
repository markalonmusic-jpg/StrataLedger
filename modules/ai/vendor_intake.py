"""W-9 or vendor intake form: checks and the mapping to the New vendor form (contract 4.2 and 4.3; owner 12/01).

Pure functions on a checked read. They call no service: the duplicate-vendor check (contract 4.2 item 1) needs the
contacts service and is passed in as `possible_duplicate` until it is wired.

The mapping fills the New vendor form's fields; it does not name database columns. Kind, Terms, Default account and
Pays by are left for the person (contract 4.2 item 3). The tax ID stays a TaxId: masked everywhere, revealed only
by the form for someone allowed to see tax IDs.
"""
import re
from dataclasses import dataclass

from modules.ai import fields as F
from modules.ai import validator as V
from modules.ai.checks import Check, summarize, value_checks

CHECK_THIS = "Check this"
LEFT_FOR_THE_PERSON = ("kind", "terms", "default_account", "pays_by")

_LAYOUTS = {"ssn": re.compile(r"999-99-9999"), "ein": re.compile(r"99-9999999")}


@dataclass(frozen=True)
class MappedValue:
    value: object
    mark: object = None        # "Check this", or None for a value read from the file and not flagged


@dataclass(frozen=True)
class IntakeResult:
    fields: dict               # New vendor form field -> MappedValue
    summary: object            # CheckSummary
    left_for_the_person: tuple = LEFT_FOR_THE_PERSON

    def __repr__(self):
        return f"IntakeResult(fields={sorted(self.fields)}, label={self.summary.label!r})"


# --- The owner's 1099 rule (2026-12-01) ----------------------------------------------------------------------

def suggest_1099(tax_classification, llc_tax_class=None):
    """True (tick it), False (leave it off) or None (no suggestion). Always shown as "Check this" by the caller.

    On: an individual or sole proprietor, a partnership, or an LLC taxed as a partnership.
    Off: a C or S corporation, or an LLC taxed as a C or S corporation.
    No suggestion: trust or estate, other, or an LLC with no tax class (the owner's rule names none of these).
    """
    if tax_classification in ("individual_sole_proprietor", "partnership"):
        return True
    if tax_classification in ("c_corporation", "s_corporation"):
        return False
    if tax_classification == "llc":
        return {"P": True, "C": False, "S": False}.get(llc_tax_class)
    return None


# --- Checks (contract 4.3) -----------------------------------------------------------------------------------

def intake_checks(read, possible_duplicate=False):
    f = read.fields
    found = list(value_checks(read))
    tin, tin_type = f["tin"], f["tin_type"].value
    if tin.value is not None:
        if len(tin.value.reveal()) != 9:
            found.append(Check("tin_length", "tin", "The tax ID is not 9 digits."))
        elif tin_type in _LAYOUTS and tin.as_printed and _layout_disagrees(tin.as_printed, tin_type):
            found.append(Check("tin_type_layout", "tin",
                               "The tax ID is printed like the other kind of number (SSN or EIN)."))
    if f["signed"].value is not True and V.PLACEHOLDER not in f["signed"].issues:   # a placeholder has its own reason
        found.append(Check("not_signed", "signed", "The form is not signed."))
    if not f["signature_date"].found or f["signature_date"].value is None:
        found.append(Check("no_signature_date", "signature_date", "The form has no signature date."))
    if f["name_line_1"].value and f["business_name"].value:
        found.append(Check("two_names", "vendor_name",
                           "The form has a name and a business name; confirm which is the vendor name."))
    if possible_duplicate:
        found.append(Check("possible_duplicate", None, "A vendor with the same name, tax ID or email may exist."))
    if f["document_kind"].value == "other":
        found.append(Check("not_a_w9", "document_kind", "This does not look like a W-9 or vendor intake form."))
    suggestion = suggest_1099(f["tax_classification"].value, f["llc_tax_class"].value)
    if suggestion is None:
        found.append(Check("1099_no_suggestion", "vendor_1099",
                           "The 1099 vendor tick could not be suggested from the tax classification; choose it."))
    else:
        found.append(Check("1099_suggested", "vendor_1099",
                           "The 1099 vendor tick was suggested from the tax classification; confirm it."))
    return found


def _layout_disagrees(layout, tin_type):
    other = "ein" if tin_type == "ssn" else "ssn"
    shown = layout.strip()
    return bool(_LAYOUTS[other].fullmatch(shown)) and not _LAYOUTS[tin_type].fullmatch(shown)


# --- Mapping to the New vendor form (contract 4.2 item 2) ----------------------------------------------------

def map_to_new_vendor(read, possible_duplicate=False):
    """The New vendor form's values with their marks, and the check summary."""
    if read.doc_type != "vendor_intake":
        raise ValueError("Not a vendor intake read")
    checks = intake_checks(read, possible_duplicate)
    flagged = {c.field for c in checks}
    f = read.fields

    def val(name):
        return f[name].value

    address_parts = [val("address"), ", ".join(p for p in (val("city"), val("state")) if p), val("postal_code")]
    values = {
        "vendor_name": val("business_name") or val("name_line_1"),
        "legal_name": val("name_line_1"),
        "tax_id": val("tin"),
        "tax_classification": val("tax_classification"),
        "address": " ".join(p for p in address_parts if p) or None,
        "remit_to_address": val("remit_to_address"),
        "contact_name": val("contact_name"),
        "email": val("email"),
        "phone": val("phone"),
        "requested_terms_text": val("requested_terms_text"),
        "vendor_1099": suggest_1099(val("tax_classification"), val("llc_tax_class")),
    }
    sources = {"vendor_name": ("business_name", "name_line_1", "vendor_name"), "legal_name": ("name_line_1",),
               "tax_id": ("tin", "tin_type"), "address": ("address", "city", "state", "postal_code"),
               "vendor_1099": ("vendor_1099", "tax_classification", "llc_tax_class")}
    mapped = {}
    for name, value in values.items():
        marked = any(s in flagged for s in sources.get(name, (name,)))
        mapped[name] = MappedValue(value, CHECK_THIS if marked else None)
    return IntakeResult(mapped, summarize(checks))
