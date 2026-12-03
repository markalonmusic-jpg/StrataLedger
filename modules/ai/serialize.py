"""The one serializer for a checked read: what goes into `capture_draft.fields_json` (review 12/01, item A7).

`to_fields_json(read, *, include_tax_id)` gives, for each field, the value, `as_printed`, page, found, alternatives
and the mark ("Check this" or None). Money is integer cents, quantities and unit prices decimal strings, dates
YYYY-MM-DD. The tax ID is written in full only when `include_tax_id` is true (the caller decides, from the person's
`view.tax_ids` permission and the purpose); otherwise it is masked "***-**-1234" ("**-***1234" for an
EIN). Its `as_printed` is only its
layout ("999-99-9999") either way.

Nothing else serializes a read: a CheckedRead holding a TaxId cannot be copied by `dataclasses.asdict` or pickled,
and `json.dumps` refuses it. A static test keeps `asdict` out of this package.
"""
from modules.ai import fields as F

CHECK_THIS = "Check this"


def to_fields_json(read, *, include_tax_id, checks=None):
    """A JSON-ready dict for one read. `checks` defaults to every check that needs only the read itself."""
    if not isinstance(include_tax_id, bool):
        raise TypeError("include_tax_id must be True or False")
    if checks is None:
        from modules.ai.reader import checks_for
        checks = checks_for(read)
    flagged = {c.field for c in checks if c.field}
    entries = F.DOCUMENT_TYPES[read.doc_type].fields if read.doc_type in F.DOCUMENT_TYPES else ()
    return {"type": read.doc_type, "fields": _object(read.fields, entries, "", flagged, include_tax_id)}


def _object(values, entries, prefix, flagged, include_tax_id):
    out = {}
    for entry in entries:
        item = values[entry.name]
        path = prefix + entry.name
        if isinstance(entry, F.ListField):
            out[entry.name] = [_object(row, entry.item_fields, f"{path}[{i}].", flagged, include_tax_id)
                               for i, row in enumerate(item)]
        elif isinstance(entry, F.GroupField):
            out[entry.name] = None if item is None else _object(item, entry.item_fields, f"{path}.", flagged,
                                                                include_tax_id)
        else:
            out[entry.name] = _value(item, path in flagged, include_tax_id)
    return out


def _value(checked, marked, include_tax_id):
    value = checked.value
    if isinstance(value, F.TaxId):
        value = value.reveal() if include_tax_id else value.masked()
    return {"value": value, "as_printed": checked.as_printed, "page": checked.page, "found": checked.found,
            "alternatives": list(checked.alternatives), "mark": CHECK_THIS if marked else None}
