"""The validator: the boundary between the model's untrusted reply and the app (contract section 1 items 4 to 8).

`validate_reply(raw, ...)` returns a CheckedRead or a ReadFailure. It never raises to the caller.

* Structure: the reply must be one JSON object that matches the schema of `fields.py` exactly: a known type, every
  field key present, no unknown key at any level, no duplicate key, the right JSON type for every part. Anything
  else is a ReadFailure of kind "schema" (or "not_json" / "too_large"), and the one retry applies.
* Values: control and invisible formatting characters are stripped; text longer than its field allows is cut and
  marked "cut"; money text ("$4,605.00", "(120.00)") becomes integer cents; quantities and unit prices stay
  decimal strings; dates must be YYYY-MM-DD, and an ambiguous date keeps its `alternatives` and is resolved by the
  company's date order and marked; `found: false` always means no value (the model never fills a gap).
  A value that cannot be converted becomes no value, marked "unreadable"; it does not fail the whole read.
* Nothing from a reply is put into a failure's message or detail: only fixed sentences and field paths.
"""
import json
import re
import unicodedata
from dataclasses import dataclass, field as dc_field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from modules.ai import fields as F

MAX_REPLY_CHARS = 500_000
COULD_NOT_READ = "This file could not be read. Type it in; the file is attached."

# Issue codes on a value (each becomes a "Check this" reason in checks.py).
CUT = "cut"
UNREADABLE = "unreadable"
AMBIGUOUS_DATE = "ambiguous_date"

# Failure kinds.
NOT_JSON = "not_json"
SCHEMA = "schema"
TOO_LARGE = "too_large"
PROVIDER = "provider"
INTERNAL = "internal"
RETRYABLE = frozenset({NOT_JSON, SCHEMA, TOO_LARGE})

DATE_ORDERS = ("MDY", "DMY")

# Characters removed from every text: control characters (newline kept in long text) and invisible formatting
# characters that can hide or reorder text on screen (bidi overrides, zero-width characters, the BOM).
_KEEP = {"\n"}


@dataclass(frozen=True)
class CheckedValue:
    value: object                 # str, int cents, decimal str, ISO date str, bool, TaxId, or None
    as_printed: object = None     # cleaned text; for a tax ID only its layout ("999-99-9999")
    page: object = None
    found: bool = False
    alternatives: tuple = ()
    issues: tuple = ()


@dataclass(frozen=True)
class CheckedRead:
    doc_type: str                 # vendor_bill, delivery_ticket, vendor_intake or other
    fields: dict                  # name -> CheckedValue | list of dicts | dict | None
    notes: tuple = ()             # (path, issue) for list-level notes, e.g. lines cut

    def __repr__(self):
        return f"CheckedRead(type={self.doc_type!r}, fields={sorted(self.fields)})"


@dataclass(frozen=True)
class ReadFailure:
    kind: str
    retry_allowed: bool
    detail: str = ""              # a field path and a fixed phrase, never reply content
    message: str = dc_field(default=COULD_NOT_READ)


class _Refused(Exception):
    """Internal: the reply does not match the schema. Carries a path and a fixed phrase only."""

    def __init__(self, path, what, kind=SCHEMA):
        super().__init__(f"{path}: {what}")
        self.kind = kind


# --- Entry point ---------------------------------------------------------------------------------------------

def validate_reply(raw, *, type_hint=None, attempt=1, date_order="MDY"):
    """Check one raw reply. `attempt` is 1 for the first call, 2 for the retry (only the first may retry)."""
    try:
        return _validate(raw, type_hint, date_order)
    except _Refused as refusal:
        return ReadFailure(refusal.kind, retry_allowed=attempt == 1 and refusal.kind in RETRYABLE,
                           detail=str(refusal))
    except Exception:  # noqa: BLE001  (the boundary: no reply can make the caller fail)
        return ReadFailure(INTERNAL, retry_allowed=False, detail="the reply could not be checked")


def _validate(raw, type_hint, date_order):
    if date_order not in DATE_ORDERS:
        raise ValueError("Unknown date order")
    allowed = F.allowed_types(type_hint)
    if isinstance(raw, bytes):
        try:
            raw = raw.decode("utf-8")
        except UnicodeDecodeError:
            raise _Refused("reply", "is not UTF-8 text", NOT_JSON) from None
    if not isinstance(raw, str):
        raise _Refused("reply", "is not text", NOT_JSON)
    if len(raw) > MAX_REPLY_CHARS:
        raise _Refused("reply", "is too large", TOO_LARGE)
    try:
        data = json.loads(raw, object_pairs_hook=_no_duplicate_keys, parse_constant=_no_constants)
    except _Refused:
        raise
    except (ValueError, RecursionError):
        raise _Refused("reply", "is not JSON", NOT_JSON) from None

    _expect_keys(data, "reply", {"type", "fields"})
    doc_type = data["type"]
    if not isinstance(doc_type, str) or doc_type not in allowed:
        raise _Refused("reply.type", "is not an allowed type")
    entries = F.DOCUMENT_TYPES[doc_type].fields if doc_type != F.OTHER else ()
    notes = []
    values = _check_object(data["fields"], entries, "fields", date_order, notes)
    return CheckedRead(doc_type, values, tuple(notes))


def _no_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise _Refused("reply", "repeats a key")
        result[key] = value
    return result


def _no_constants(name):
    raise _Refused("reply", "holds NaN or Infinity")


def _expect_keys(obj, path, keys):
    if not isinstance(obj, dict):
        raise _Refused(path, "is not an object")
    if set(obj) - keys:
        raise _Refused(path, "has a key that is not in the field list")
    if keys - set(obj):
        raise _Refused(path, "is missing a field")


def _check_object(obj, entries, path, date_order, notes):
    _expect_keys(obj, path, {e.name for e in entries})
    out = {}
    for entry in entries:
        sub = f"{path}.{entry.name}"
        item = obj[entry.name]
        if isinstance(entry, F.ListField):
            if not isinstance(item, list):
                raise _Refused(sub, "is not a list")
            if len(item) > entry.max_items:
                item = item[:entry.max_items]
                notes.append((sub, CUT))
            out[entry.name] = [_check_object(row, entry.item_fields, f"{sub}[{i}]", date_order, notes)
                               for i, row in enumerate(item)]
        elif isinstance(entry, F.GroupField):
            out[entry.name] = None if item is None else _check_object(item, entry.item_fields, sub, date_order, notes)
        else:
            out[entry.name] = _check_value(item, entry, sub, date_order)
    return out


# --- One value -----------------------------------------------------------------------------------------------

def _check_value(obj, field, path, date_order):
    if not isinstance(obj, dict):
        raise _Refused(path, "is not an object")
    if set(obj) - {"value", "as_printed", "page", "found", "alternatives"}:
        raise _Refused(path, "has a key that is not in the value shape")
    if {"value", "as_printed", "page", "found"} - set(obj):
        raise _Refused(path, "is missing part of the value shape")
    found, value, printed, page = obj["found"], obj["value"], obj["as_printed"], obj["page"]
    alternatives = obj.get("alternatives", [])
    if not isinstance(found, bool):
        raise _Refused(f"{path}.found", "is not true or false")
    if page is not None and (isinstance(page, bool) or not isinstance(page, int) or page < 1):
        raise _Refused(f"{path}.page", "is not a page number")
    if printed is not None and not isinstance(printed, str):
        raise _Refused(f"{path}.as_printed", "is not text")
    if not isinstance(alternatives, list) or len(alternatives) > F.MAX_ALTERNATIVES or \
            not all(isinstance(a, str) for a in alternatives):
        raise _Refused(f"{path}.alternatives", "is not a short list of text")
    _check_json_type(value, field, f"{path}.value")

    if not found:                                   # never a guess: no value, whatever the reply put there
        return CheckedValue(None, None, None, False)

    issues = []
    printed = _clean_text(printed, F.AS_PRINTED_MAX, issues)
    if value is None:
        return CheckedValue(None, _printed_for(field, printed), page, True, (), (UNREADABLE,))
    converted, alts = _convert(value, field, printed, alternatives, date_order, issues)
    return CheckedValue(converted, _printed_for(field, printed), page, True, alts, tuple(dict.fromkeys(issues)))


def _check_json_type(value, field, path):
    if value is None:
        return
    if field.kind == F.YES_NO:
        if not isinstance(value, bool):
            raise _Refused(path, "is not true or false")
    elif not isinstance(value, str):
        raise _Refused(path, "is not text")
    elif field.kind == F.ENUM and value not in field.choices:
        raise _Refused(path, "is not one of the allowed choices")


def _printed_for(field, printed):
    """A tax ID's printed text is replaced by its layout, so the full number is held only in the TaxId."""
    if field.kind == F.TAX_ID and printed is not None:
        return re.sub(r"\d", "9", printed)
    return printed


def _convert(value, field, printed, alternatives, date_order, issues):
    kind = field.kind
    if kind in (F.YES_NO, F.ENUM):
        return value, ()
    if kind == F.TEXT:
        return _clean_text(value, field.max_length, issues), ()
    if kind == F.MONEY:
        return _or_unreadable(_money_cents(_clean_text(value, 60, issues)), issues), ()
    if kind in (F.RATE, F.NUMBER):
        return _or_unreadable(_decimal_text(_clean_text(value, 60, issues)), issues), ()
    if kind == F.DATE:
        return _date(value, printed, alternatives, date_order, issues)
    if kind == F.TAX_ID:
        digits = re.sub(r"\D", "", _clean_text(value, field.max_length, issues) or "")
        return (F.TaxId(digits) if digits else _or_unreadable(None, issues)), ()
    raise ValueError("Unknown field kind")


def _or_unreadable(converted, issues):
    if converted is None:
        issues.append(UNREADABLE)
    return converted


# --- Text ----------------------------------------------------------------------------------------------------

def _clean_text(text, max_length, issues):
    if text is None:
        return None
    kept = "".join(ch for ch in text if ch in _KEEP or unicodedata.category(ch) not in ("Cc", "Cf", "Cs", "Co"))
    kept = kept.strip()
    if len(kept) > max_length:
        kept = kept[:max_length].rstrip()
        issues.append(CUT)
    return kept or None


# --- Money, quantities, rates --------------------------------------------------------------------------------

_GROUPED = re.compile(r"\d{1,3}(,\d{3})+(\.\d+)?")
_PLAIN = re.compile(r"\d+(\.\d+)?|\.\d+")
_CURRENCY = re.compile(r"(?i)\b(usd|us\$|dollars?)\b|[$€£₱¥]")


def _number_text(text):
    """A signed Decimal from printed number text, or None. Accepts 4,605.00 / 4605 / (120.00) / -120 / 120- /
    $4,605.00 / USD 4,605.00. Refuses anything else (European 1.234,56 included), so a misread never passes."""
    if not text:
        return None
    s = _CURRENCY.sub("", text).replace(" ", "")
    negative = False
    if s.startswith("(") and s.endswith(")"):
        negative, s = True, s[1:-1]
    if s.startswith("-"):
        negative, s = not negative, s[1:]
    elif s.endswith("-"):
        negative, s = not negative, s[:-1]
    s = _CURRENCY.sub("", s)
    if not (_GROUPED.fullmatch(s) or _PLAIN.fullmatch(s)) or len(s) > 24:
        return None
    try:
        number = Decimal(s.replace(",", ""))
    except InvalidOperation:
        return None
    return -number if negative else number


def _money_cents(text):
    """Integer cents (rule 1). More than 2 decimals is refused rather than rounded: a bill total is printed exact."""
    number = _number_text(text)
    if number is None or number.as_tuple().exponent < -2:
        return None
    cents = int((number * 100).to_integral_value())
    return cents if abs(cents) < 10 ** 15 else None


def _decimal_text(text):
    """A quantity or unit price as a decimal string with at most 4 decimals."""
    number = _number_text(text)
    if number is None or number.as_tuple().exponent < -4:
        return None
    return format(number.normalize() if number != number.to_integral_value() else number.quantize(Decimal(1)), "f")


def cents_of(decimal_text):
    """Round a decimal string (for example quantity times unit price) half up to integer cents."""
    return int((Decimal(decimal_text) * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))


# --- Dates ---------------------------------------------------------------------------------------------------

_PRINTED_DATE = re.compile(r"\b(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2}|\d{4})\b")


def _iso_date(text):
    if not isinstance(text, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text.strip()):
        return None
    try:
        return date.fromisoformat(text.strip()).isoformat()
    except ValueError:
        return None


def _date(value, printed, alternatives, date_order, issues):
    first = _iso_date(value)
    candidates = list(dict.fromkeys(d for d in [first] + [_iso_date(a) for a in alternatives] if d))
    if not candidates:
        issues.append(UNREADABLE)
        return None, ()
    if len(candidates) == 1:
        return candidates[0], ()
    issues.append(AMBIGUOUS_DATE)
    chosen = _by_date_order(printed, date_order, candidates) or candidates[0]
    return chosen, tuple(d for d in candidates if d != chosen)


def _by_date_order(printed, date_order, candidates):
    """The reading of the printed date that matches the company's date order, if it is one of the candidates."""
    match = _PRINTED_DATE.search(printed or "")
    if not match:
        return None
    a, b, year = int(match.group(1)), int(match.group(2)), int(match.group(3))
    if year < 100:
        year += 2000
    month, day = (a, b) if date_order == "MDY" else (b, a)
    try:
        reading = date(year, month, day).isoformat()
    except ValueError:
        return None
    return reading if reading in candidates else None
