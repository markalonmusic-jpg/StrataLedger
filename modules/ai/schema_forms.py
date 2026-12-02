"""Smaller reply schemas for a provider that refuses the full one, and the mapping back (build prompt 7, item 6).

Claude compiles a strict schema into a grammar and refused ours as too large for every vendor document (test-set run,
2026-12-01). The candidates below are the same fields in smaller shapes, largest first. The owner sends them with the
smoke tool's --probe-schema; the largest one a provider accepts for a type is then written into ACCEPTED_FORMS, the
reader sends that form, and `to_contract` turns the reply back into the contract shape before the validator sees it.
The validator itself never changes: it checks the contract shape in full, so a reply in any form gets the same checks.

    per_value_lines  every value, line values included, in the per-value shape (the schema before build prompt 7)
    compact_lines    the contract: per-value header fields, compact lines (one object per printed line, one page)
    no_page          as compact_lines, header values without page
    no_page_found    header values hold only value and as_printed; found is worked out (value given or not)
    flat             header values are two plain keys, name and name_printed

Only a value given counts as found in the last two, so a found=true with an empty value cannot be expressed, which is
what the contract wants anyway. Anything that is not the expected shape is passed on unchanged, so the validator
refuses it (an unknown key stays refused).
"""
import json

from modules.ai import fields as F

PER_VALUE_LINES, COMPACT_LINES, NO_PAGE, NO_PAGE_FOUND, FLAT = (
    "per_value_lines", "compact_lines", "no_page", "no_page_found", "flat")
FORMS = (PER_VALUE_LINES, COMPACT_LINES, NO_PAGE, NO_PAGE_FOUND, FLAT)      # largest first
CONTRACT_FORM = COMPACT_LINES
PRINTED_SUFFIX = "_printed"

# The largest form the provider accepted for a type, as the owner reports the probe: (provider, type code) -> form.
# Claude, the owner's probe of 2026-12-02 1:24 AM PT (claude-haiku-5-5, strict mode): per_value_lines and
# compact_lines refused as "compiled grammar is too large" for every type, no_page refused for vendor_intake too.
# Gemini was not probed, so it sends the contract form. A type not listed sends the contract form.
ACCEPTED_FORMS = {
    ("claude", "vendor_bill"): NO_PAGE,
    ("claude", "delivery_ticket"): NO_PAGE,
    ("claude", "vendor_intake"): NO_PAGE_FOUND,
}

FORM_TYPES = tuple(F.DOCUMENT_TYPES)


def accepted_form(provider, type_hint):
    """The form to send, or None for the contract form."""
    form = ACCEPTED_FORMS.get((provider, type_hint))
    return None if form in (None, CONTRACT_FORM) else form


# --- The schemas -----------------------------------------------------------------------------------------------------

def _object(properties):
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


def _header_entries(field, form):
    """{key: schema} for one header field in a form."""
    full = F.value_schema(field)
    props = dict(full["properties"])
    if form in (PER_VALUE_LINES, COMPACT_LINES):
        return {field.name: full}
    if form == NO_PAGE:
        del props["page"]
        return {field.name: dict(full, properties=props, required=[k for k in full["required"] if k != "page"])}
    if form == NO_PAGE_FOUND:
        return {field.name: _object({"value": props["value"], "as_printed": props["as_printed"]})}
    return {field.name: props["value"], field.name + PRINTED_SUFFIX: props["as_printed"]}


def _entries(entries, form):
    out = {}
    for entry in entries:
        if isinstance(entry, F.ListField):
            if form == PER_VALUE_LINES:
                out[entry.name] = {"type": "array", "items": _object({f.name: F.value_schema(f)
                                                                       for f in entry.item_fields}),
                                   "maxItems": entry.max_items}
            else:
                out[entry.name] = F._entry_schema(entry)
        elif isinstance(entry, F.GroupField):
            out[entry.name] = F._nullable(_object(_entries(entry.item_fields, form)))
        else:
            out.update(_header_entries(entry, form))
    return out


def form_type_schema(code, form):
    if form not in FORMS:
        raise ValueError("Unknown schema form")
    if form == CONTRACT_FORM or code == F.OTHER:
        return F.type_schema(code)
    return _object({"type": {"type": "string", "enum": [code]},
                    "fields": _object(_entries(F.DOCUMENT_TYPES[code].fields, form))})


def form_reply_schema(type_hint, form):
    """The reply schema for one hinted type in a form; the contract's own when the form is the contract's."""
    if form in (None, CONTRACT_FORM):
        return F.reply_schema(type_hint)
    return {"anyOf": [form_type_schema(code, form) for code in F.allowed_types(type_hint)]}


# --- The mapping back ------------------------------------------------------------------------------------------------

def _given(value):
    return value not in (None, "")


def _header_back(fields, field, form):
    if form == FLAT:
        if field.name not in fields or field.name + PRINTED_SUFFIX not in fields:
            return
        value, printed = fields.pop(field.name), fields.pop(field.name + PRINTED_SUFFIX)
        fields[field.name] = {"value": value, "as_printed": printed, "page": None, "found": _given(value)}
        return
    item = fields.get(field.name)
    if not isinstance(item, dict):
        return
    if form == NO_PAGE and "page" not in item:
        fields[field.name] = dict(item, page=None)
    elif form == NO_PAGE_FOUND and set(item) == {"value", "as_printed"}:
        fields[field.name] = dict(item, page=None, found=_given(item["value"]))


def _line_back(row, item_fields):
    """A per-value line row as a compact row: each value, and the first page given."""
    if not (isinstance(row, dict) and all(isinstance(v, dict) and set(v) >= {"value", "found"} for v in row.values())):
        return row
    out, page = {}, None
    for name, item in row.items():
        found = item.get("found") is True and _given(item.get("value"))
        out[name] = item.get("value") if found else ""
        if found and page is None:
            page = item.get("page")
    out["page"] = page
    return out


def _back(fields, entries, form):
    if not isinstance(fields, dict):
        return fields
    fields = dict(fields)
    for entry in entries:
        if isinstance(entry, F.ListField):
            rows = fields.get(entry.name)
            if form == PER_VALUE_LINES and isinstance(rows, list):
                fields[entry.name] = [_line_back(row, entry.item_fields) for row in rows]
        elif isinstance(entry, F.GroupField):
            if isinstance(fields.get(entry.name), dict):
                fields[entry.name] = _back(fields[entry.name], entry.item_fields, form)
        elif form != PER_VALUE_LINES:
            _header_back(fields, entry, form)
    return fields


def to_contract(document, form):
    """One reply document ({"type", "fields"}) in `form`, in the contract shape. Anything else unchanged."""
    if form in (None, CONTRACT_FORM) or not isinstance(document, dict):
        return document
    doc = F.DOCUMENT_TYPES.get(document.get("type"))
    if doc is None or not isinstance(document.get("fields"), dict):
        return document
    return dict(document, fields=_back(document["fields"], doc.fields, form))


def contract_text(text, form):
    """Reply text (one document) in `form` as contract-shape text; text that is not JSON is passed on unchanged."""
    if form in (None, CONTRACT_FORM):
        return text
    try:
        document = json.loads(text, object_pairs_hook=_once)
    except (ValueError, TypeError, RecursionError):
        return text                                # a repeated key included: the validator refuses it as it came
    return json.dumps(to_contract(document, form))


def _once(pairs):
    if len({key for key, _ in pairs}) != len(pairs):
        raise ValueError("a repeated key")
    return dict(pairs)
