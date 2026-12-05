"""The validator: the boundary between the model's untrusted reply and the app (contract section 1 items 4 to 8).

`validate_reply(raw, ...)` returns a CheckedRead or a ReadFailure. It never raises to the caller.

* Structure: the reply must be one JSON object that matches the schema of `fields.py` exactly: a known type, every
  field key present, no unknown key at any level, no duplicate key, the right JSON type for every part. Anything
  else is a ReadFailure of kind "schema" (or "not_json" / "too_large"), and the one retry applies.
* Values: control and invisible formatting characters are stripped; a newline becomes a space except in multi-line
  fields (addresses, notes, line descriptions); text longer than its field allows is cut and marked "cut"; money
  text ("$4,605.00", "(120.00)") becomes integer cents; quantities and unit prices stay decimal strings (up to 4
  places, owner 12/01); dates must be YYYY-MM-DD, an ambiguous date keeps its `alternatives` and is resolved by the
  company's date order and marked; `found: false` always means no value (the model never fills a gap).
* Digits are the plain ASCII digits 0 to 9 only (review 12/01). A number, date or tax ID written with any other
  digit characters (Arabic-Indic, full-width, ...) is "unreadable", never converted.
* Money, quantities, unit prices and the tax ID must agree with their printed text: when `as_printed` parses and
  differs, the value is marked "printed_mismatch". A tax ID compares the number of digits printed.
* A printed date that can be read two ways (03/04/2026) is worked out here from `as_printed`, whatever the model said
  about it: the company's date order is used and the date is marked. A date value that is none of the readings of the
  date printed is kept and marked "printed_mismatch". A signature that is only placeholder wording is "no" and marked.
* Pages: on a one-page file every found value is on page 1. On a longer file a page it does not have is dropped and
  marked; checks.py reports that once for the document.
* On a vendor intake read, the tax ID is masked in every other field (value, as_printed and alternatives).
* A date more than FAR_DATE_YEARS before or after `today` is marked "far_date". `today` is passed in by the caller
  (from the ServiceContext, which gets it from clock.py); this package never reads the clock.
* A value that cannot be converted becomes no value, marked "unreadable"; it does not fail the whole read.
* Nothing from a reply is put into a failure's message or detail: only fixed sentences and field paths.
* Wave 1 types (build prompt 25): a text value shaped like a bank account, routing or card number refuses the whole
  reply (BANK_SHAPED), with the one retry; a choice in a compact row that is not on its list is no value, marked.
  A policy, licence, application or check number is exempt unless its printed text carries a routing-style label
  (build prompt 26 item 4).
"""
import json
import re
import unicodedata
from dataclasses import dataclass, field as dc_field, replace
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from modules.ai import fields as F
from modules.ai.reply_text import shape_of

MAX_REPLY_CHARS = 500_000
COULD_NOT_READ = "This file could not be read. Type it in; the file is attached."
FAR_DATE_YEARS = 2            # planning figure (build prompt 2, item A4)

# Issue codes on a value (each becomes a "Check this" reason in checks.py).
CUT = "cut"
UNREADABLE = "unreadable"
AMBIGUOUS_DATE = "ambiguous_date"
PRINTED_MISMATCH = "printed_mismatch"
FAR_DATE = "far_date"
PLACEHOLDER = "placeholder_signature"
PAGE_RANGE = "page_range"

SIGNATURE_PLACEHOLDERS = ("signature here", "sign here", "your signature", "handwritten signature")

# Failure kinds.
NOT_JSON = "not_json"
SCHEMA = "schema"
TOO_LARGE = "too_large"
PROVIDER = "provider"
INTERNAL = "internal"
RETRYABLE = frozenset({NOT_JSON, SCHEMA, TOO_LARGE})

DATE_ORDERS = ("MDY", "DMY")
ASCII_DIGITS = "0123456789"


@dataclass(frozen=True)
class CheckedValue:
    value: object                 # str, int cents, decimal str, ISO date str, bool, TaxId, or None
    as_printed: object = None     # cleaned text; for a tax ID only its layout ("999-99-9999")
    page: object = None
    found: bool = False
    alternatives: tuple = ()
    issues: tuple = ()
    # An identifier whose uncut text held a labelled bank number (verify aiv11 (b)): the refusal reads this, because
    # the text kept is masked and cut. Not compared, not shown.
    bank_number_uncut: bool = dc_field(default=False, compare=False, repr=False)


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
    status: object = None         # the provider's HTTP status, for a provider failure that had one
    retry_note: str = ""          # the fixed sentence the retry adds (RETRY_NOTES), "" when no retry


@dataclass(frozen=True)
class _Options:
    date_order: str
    today: object                 # a datetime.date or None (no far-date check)
    page_count: object = None     # the file's page count, or None when it is not known


# Why a reply was refused, and the one fixed sentence the retry adds for it (build prompt 7, item 4). Never model
# text, never document text: the sentence is chosen by the reason code alone.
TYPE_REASON, UNKNOWN_KEY, MISSING_KEY, REPEATED_KEY, NOT_JSON_REASON, TOO_LONG_REASON, SHAPE_REASON = (
    "type", "unknown_key", "missing_key", "repeated_key", "not_json", "too_long", "shape")
BANK_REASON = "bank_number"
RETRY_NOTES = {
    TYPE_REASON: "Your reply used a type that is not in the list.",
    UNKNOWN_KEY: "Your reply had a key that is not in the field list.",
    MISSING_KEY: "Your reply left out a key; every key in the schema must be present.",
    REPEATED_KEY: "Your reply repeated a key.",
    NOT_JSON_REASON: "Your reply was not one JSON object.",
    TOO_LONG_REASON: "Your reply was too long.",
    SHAPE_REASON: "Your reply had a value of the wrong kind for the schema.",
    BANK_REASON: "Your reply had a bank account, routing or card number; leave those out.",
}
BANK_SHAPED = "holds a bank account, routing or card number"
_REASONS = {"is not an allowed type": TYPE_REASON, "has a key that is not in the field list": UNKNOWN_KEY,
            "has a key that is not in the value shape": UNKNOWN_KEY, "is missing a field": MISSING_KEY,
            "is missing part of the value shape": MISSING_KEY, "repeats a key": REPEATED_KEY,
            BANK_SHAPED: BANK_REASON}


class _Refused(Exception):
    """Internal: the reply does not match the schema. Carries a path and a fixed phrase only."""

    def __init__(self, path, what, kind=SCHEMA):
        super().__init__(f"{path}: {what}")
        self.kind = kind
        self.reason = {NOT_JSON: NOT_JSON_REASON, TOO_LARGE: TOO_LONG_REASON}.get(kind) or \
            _REASONS.get(what, SHAPE_REASON)

    def failure(self, attempt):
        retry = attempt == 1 and self.kind in RETRYABLE
        return ReadFailure(self.kind, retry_allowed=retry, detail=str(self),
                           retry_note=RETRY_NOTES[self.reason] if retry else "")


# --- Entry point ---------------------------------------------------------------------------------------------

def validate_reply(raw, *, type_hint=None, attempt=1, date_order="MDY", today=None, page_count=None):
    """Check one raw reply. `attempt` is 1 for the first call, 2 for the retry (only the first may retry).
    `today` is the company's date as YYYY-MM-DD from the caller's context; without it no far-date check is made."""
    try:
        return _validate(raw, type_hint, _options(date_order, today, page_count))
    except _Refused as refusal:
        return refusal.failure(attempt)
    except Exception:  # noqa: BLE001  (the boundary: no reply can make the caller fail)
        return ReadFailure(INTERNAL, retry_allowed=False, detail="the reply could not be checked")


def _options(date_order, today, page_count=None):
    if date_order not in DATE_ORDERS:
        raise ValueError("Unknown date order")
    if today is None:
        return _Options(date_order, None, page_count)
    parsed = _iso_date(today)
    if parsed is None:
        raise ValueError("today is not a YYYY-MM-DD date")
    return _Options(date_order, date.fromisoformat(parsed), page_count)


def _validate(raw, type_hint, opts):
    allowed = F.allowed_types(type_hint)
    data = _load_reply(raw)
    _expect_keys(data, "reply", {"type", "fields"})
    doc_type = data["type"]
    notes = []
    if not isinstance(doc_type, str) or doc_type not in allowed:
        doc_type, values = _as_hinted_type(data["fields"], type_hint, opts, notes)
    else:
        entries = F.DOCUMENT_TYPES[doc_type].fields if doc_type != F.OTHER else ()
        values = _check_object(data["fields"], entries, "fields", opts, notes)
    if doc_type == F.VENDOR_INTAKE.code:
        tin = values["tin"].value
        if tin is not None:                                                    # the mask follows tin_type
            tin = F.TaxId(tin.reveal(), values["tin_type"].value)
            values["tin"] = replace(values["tin"], value=tin)
        values = {name: checked if name == "tin" else _without_tax_ids(checked, tin)
                  for name, checked in values.items()}
    else:
        values = _ssn_masked(values)
    if doc_type in F.WAVE1_CODES:
        _no_bank_numbers(values, F.DOCUMENT_TYPES[doc_type].fields, "fields")
        values = _identifiers_masked(values, F.DOCUMENT_TYPES[doc_type].fields)   # after: a bank number still refuses
    return CheckedRead(doc_type, values, tuple(notes))


# --- No bank account, routing or card number on a wave 1 read (build prompt 25, contract section 1 item 6) ----------

# Separators between digits (verify aiv10 P2; verify aiv11, owner 17:12): every character in the Unicode categories
# Pd (dashes, the ASCII hyphen included) and Zs (spaces, the ASCII space and the non-breaking spaces included), plus
# the hyphen bullet U+2043 and the katakana long mark U+30FC, which are not in Pd, and the minus sign U+2212 (Sm).
# Every digit shape below uses these, for masking and for the bank-number refusal alike. Planes 0 and 1 hold every
# Pd and Zs character (a test checks this against the whole range).
def _characters_in(*categories):
    return "".join(chr(c) for c in range(0x20000) if unicodedata.category(chr(c)) in categories)


_DASH_CHARACTERS = _characters_in("Pd") + "\u2043\u2212\u30fc"
_SPACE_CHARACTERS = _characters_in("Zs")
SEPARATOR_CHARACTERS = _DASH_CHARACTERS + _SPACE_CHARACTERS
_DASHES = "".join(re.escape(c) for c in _DASH_CHARACTERS)        # escaped for use inside a character class
_SPACES = "".join(re.escape(c) for c in _SPACE_CHARACTERS)
_DASH = f"[{_DASHES}]"                                 # one dash of any kind
_GAP = f"[{_SPACES}]"                                  # one space of any kind
_SEP = f"(?:{_GAP}*{_DASH}{_GAP}*|{_GAP}+)"           # a dash with or without spaces, or spaces alone
_SEP1 = f"[{_DASHES}{_SPACES}]"                        # exactly one separator character

# A run of 9 to 19 digits, spaces or dashes allowed between them: a routing number (9), an account or a card number.
# A phone number (555-201-4400) or a ZIP+4 code (98402-1234) is not one. Money, quantities and rates are numbers, not
# looked at.
_BANK_SHAPE = re.compile(f"(?<![0-9])(?:[0-9]{_SEP1}?){{8,18}}[0-9](?![0-9])")
_PHONE_SHAPE = re.compile(f"(?<![0-9])(?:\\(?[0-9]{{3}}\\)?(?:{_SEP1}|\\.)?[0-9]{{3}}(?:{_SEP1}|\\.)[0-9]{{4}}"
                          f"|[0-9]{{5}}{_DASH}[0-9]{{4}})(?![0-9])")
_NUMERIC_KINDS = (F.MONEY, F.NUMBER, F.RATE)
# Printed identifiers on these forms (build prompt 26 item 4): a long policy, licence, application or check number is
# not refused for its digits alone, only when its printed text also carries a routing-style label.
IDENTIFIER_FIELDS = frozenset({"policy_number", "license_number", "application_number", "check_number"})
_BANK_LABEL = re.compile(r"\b(?:routing|aba\b|accounts?\b|acct\b|iban\b|swift\b)", re.IGNORECASE)


def looks_like_a_bank_number(text):
    return isinstance(text, str) and bool(_BANK_SHAPE.search(_PHONE_SHAPE.sub(" ", text)))


def _holds_a_bank_number(name, item):
    if name in IDENTIFIER_FIELDS and item.bank_number_uncut:
        return True
    return _a_labelled_bank_number(name, item.value, item.as_printed, item.alternatives)


def _a_labelled_bank_number(name, value, printed, alternatives):
    """True when a text holds a bank-number shape; in an identifier field only when its printed text (a compact row's
    value, which has none) also carries a bank label."""
    if not any(looks_like_a_bank_number(t) for t in (value, printed, *alternatives)):
        return False
    printed = printed if printed is not None else value      # a compact row's value is as printed
    return name not in IDENTIFIER_FIELDS or bool(isinstance(printed, str) and _BANK_LABEL.search(printed))


def _no_bank_numbers(values, entries, path):
    """A wave 1 reply whose text holds a bank-number shape is refused whole, and the one retry applies; the path is
    the only thing the failure carries."""
    for entry in entries:
        item, sub = values.get(entry.name), f"{path}.{entry.name}"
        if isinstance(entry, F.ListField):
            for i, row in enumerate(item or []):
                _no_bank_numbers(row, entry.item_fields, f"{sub}[{i}]")
        elif isinstance(entry, F.GroupField):
            if item is not None:
                _no_bank_numbers(item, entry.item_fields, sub)
        elif entry.kind not in _NUMERIC_KINDS and isinstance(item, CheckedValue):
            if _holds_a_bank_number(entry.name, item):
                raise _Refused(sub, BANK_SHAPED)


# A tax ID in a printed identifier (verify aiv9 P2; owner 12/04 06:48: mask only, never refuse). In a check, licence,
# policy or application number: a number after a tax label, and a 9-digit number on its own (grouped 9, 2-7, 3-2-4 or
# 3-3-3), keep their last four digits; every other digit becomes "*" and the separators stay (12-3456789 ->
# **-***6789). Labels may be dotted, hyphenated or spaced (E.I.N., S.S.N., Tax-ID, Tax ID No., Federal Tax ID
# Number; verify aiv10), and so may Taxpayer ID, Employer ID No., Tax I.D., E I N, SS# and S.S. No. (with "#", "No."
# or "Number" after them only: a bare "SS" is not a label), Soc. Sec. No. and Social Security Number (verify aiv11).
# The number after a label may use the spaced separators of the 9-digit shapes ("EIN 12 - 34567"), and dots and
# slashes ("EIN 12.3456789", "SSN 123/45/6789"); dots and slashes count only after a label, so a date or an amount
# elsewhere is untouched (owner 17:12). A number joined to letters, directly or by a dash (POL123456789,
# POL-123456789), is an identifier of its own and is kept, unless a tax label comes before it.
_LETTER = f"\\.?{_GAP}?"                               # between the letters of a label: "E.I.N.", "E I N", "E. I. N."
_TAX_LABEL = re.compile(
    f"(?<![A-Za-z])(?:FEDERAL{_GAP}+)?(?:F\\.?{_GAP}?)?"
    f"(?:E{_LETTER}I{_LETTER}N|S{_LETTER}S{_LETTER}N|T{_LETTER}I{_LETTER}N"
    f"|S{_LETTER}S(?=\\.?{_GAP}*(?:#|NO\\b|NUMBER))"
    f"|SOC(?:IAL|\\.)?{_GAP}*SEC(?:URITY|\\.)?"
    f"|(?:TAX(?:PAYER)?|EMPLOYER){_SEP1}?I{_LETTER}D)\\.?(?![A-Za-z])"
    f"(?:{_GAP}*(?:#|NO\\.?|NUMBER))?{_GAP}*(?:[:#.]|{_DASH})?{_GAP}*#?{_GAP}*"
    f"([0-9](?:(?:{_SEP}|[./])?[0-9])*)(?![0-9])", re.IGNORECASE)
_NINE_GROUPINGS = (f"[0-9]{{9}}", f"[0-9]{{2}}{_SEP}[0-9]{{7}}", f"[0-9]{{3}}{_SEP}[0-9]{{2}}{_SEP}[0-9]{{4}}",
                   f"[0-9]{{3}}{_SEP}[0-9]{{3}}{_SEP}[0-9]{{3}}")
_ON_ITS_OWN_BEFORE = f"(?<![0-9A-Za-z])(?<![A-Za-z]{_DASH})"
_ON_ITS_OWN_AFTER = f"(?![0-9A-Za-z])(?!{_DASH}[A-Za-z])"
_NINE_VALUE = re.compile(_ON_ITS_OWN_BEFORE + "(?:" + "|".join(_NINE_GROUPINGS) + ")" + _ON_ITS_OWN_AFTER)


def _keep_last_four(text):
    """Every digit but the last four as "*", separators kept."""
    count = sum(c.isdigit() for c in text)
    out, seen = [], 0
    for c in text:
        if c.isdigit():
            seen += 1
            out.append(c if seen > count - 4 else "*")
        else:
            out.append(c)
    return "".join(out)


def _mask_identifier(text):
    if not isinstance(text, str):
        return text
    text = _TAX_LABEL.sub(lambda m: m.group(0)[:m.start(1) - m.start(0)] + _keep_last_four(m.group(1)), text)
    return _NINE_VALUE.sub(lambda m: _keep_last_four(m.group(0)), text)


def _uncut(text):
    """An identifier's text cleaned but not cut, for the bank check and the mask (verify aiv11)."""
    return _clean_text(text, len(text), []) if isinstance(text, str) else text


def _identifier_text(text, max_length, issues):
    """An identifier's text masked first and cut after (verify aiv10 P3-a; verify aiv11: on every path, the printed
    text and a text with a bank word included), so a cut never leaves middle digits and the last four always show:
    when the masked text is too long, whole words come off the front. The bank refusal reads the uncut text instead
    (CheckedValue.bank_number_uncut)."""
    text = _uncut(text)
    if text is None:
        return None
    masked = _mask_identifier(text)
    if len(masked) <= max_length:
        return masked
    issues.append(CUT)
    if masked == text:
        return masked[:max_length].rstrip()
    words = masked.split(" ")
    while len(words) > 1 and len(" ".join(words)) > max_length:
        words.pop(0)
    return " ".join(words)[-max_length:].strip()


def _identifiers_masked(values, entries):
    """A wave 1 read with any tax ID in its identifier fields masked (value, as_printed and alternatives), so the card
    and the saved draft hold only the last four digits. Runs after _no_bank_numbers, which stays as it was."""
    out = dict(values)
    for entry in entries:
        item = out.get(entry.name)
        if isinstance(entry, F.ListField):
            out[entry.name] = [_identifiers_masked(row, entry.item_fields) for row in item] if item else item
        elif isinstance(entry, F.GroupField):
            out[entry.name] = _identifiers_masked(item, entry.item_fields) if item is not None else item
        elif entry.name in IDENTIFIER_FIELDS and isinstance(item, CheckedValue):
            out[entry.name] = replace(item, value=_mask_identifier(item.value),
                                      as_printed=_mask_identifier(item.as_printed),
                                      alternatives=tuple(_mask_identifier(a) for a in item.alternatives))
    return out


def _as_hinted_type(fields, type_hint, opts, notes):
    """A type code outside the list is read as the hinted type when the fields check out against that type's field
    set (build prompt 7, item 3); with no hint, or fields that do not fit, it is refused as before."""
    if type_hint is None:
        raise _Refused("reply.type", "is not an allowed type")
    try:
        return type_hint, _check_object(fields, F.DOCUMENT_TYPES[type_hint].fields, "fields", opts, notes)
    except _Refused:
        raise _Refused("reply.type", "is not an allowed type") from None


# --- A tax ID outside the tin field (live W-9 re-run, 2026-12-01) ---------------------------------------------

_SSN_SHAPE = re.compile(f"(?<![0-9])[0-9]{{3}}{_SEP}[0-9]{{2}}{_SEP}([0-9]{{4}})(?![0-9])")
_EIN_SHAPE = re.compile(f"(?<![0-9])[0-9]{{2}}{_SEP}[0-9]{{3}}([0-9]{{4}})(?![0-9])")
_BARE_NINE = re.compile(r"(?<![0-9])[0-9]{5}([0-9]{4})(?![0-9])")
_TIN_SEPARATORS = f"[\\s./{_DASHES}{_SPACES}]*"
MIN_TIN_DIGITS_TO_MASK = 6


def _mask_ssn(text):
    """Text shaped like a social security number (###-##-####, dashes or spaces) masked, on every document type
    (build prompt 6, A2). EIN-shaped text is masked only on a vendor intake read."""
    return _SSN_SHAPE.sub(lambda m: "***-**-" + m.group(1), text) if isinstance(text, str) else text


def _ssn_masked(item):
    """Every value, as_printed and alternative of a checked read (any type but vendor intake) with SSNs masked."""
    if isinstance(item, CheckedValue):
        return replace(item, value=_mask_ssn(item.value), as_printed=_mask_ssn(item.as_printed),
                       alternatives=tuple(_mask_ssn(a) for a in item.alternatives))
    if isinstance(item, dict):
        return {name: _ssn_masked(value) for name, value in item.items()}
    if isinstance(item, list):
        return [_ssn_masked(value) for value in item]
    return item


def _without_tax_ids(checked, tin):
    """A vendor intake value with the tax ID masked wherever the model copied it: any run of the tin's digits
    (separators and spaces ignored), and any text shaped like an SSN or EIN. Done here, so no caller ever holds it."""
    if not isinstance(checked, CheckedValue):
        return checked
    return replace(checked, value=_mask_tax_ids(checked.value, tin), as_printed=_mask_tax_ids(checked.as_printed, tin),
                   alternatives=tuple(_mask_tax_ids(a, tin) for a in checked.alternatives))


def _mask_tax_ids(text, tin):
    if not isinstance(text, str):
        return text
    digits = tin.reveal() if tin is not None else ""
    if len(digits) >= MIN_TIN_DIGITS_TO_MASK:
        run = re.compile("(?<![0-9])" + _TIN_SEPARATORS.join(digits) + "(?![0-9])")
        text = run.sub(lambda m: tin.masked(), text)
    elif tin is None:                               # no tin read: any bare 9-digit number (build prompt 6, A1)
        text = _BARE_NINE.sub(lambda m: "***-**-" + m.group(1), text)
    text = _mask_ssn(text)
    return _EIN_SHAPE.sub(lambda m: "**-***" + m.group(1), text)


def _load_reply(raw):
    """The raw reply as JSON data, or _Refused (shared with statement_validator.py)."""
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
        return json.loads(raw, object_pairs_hook=_no_duplicate_keys, parse_constant=_no_constants)
    except _Refused:
        raise
    except (ValueError, RecursionError):              # why, by its shape only, never its text (build prompt 14)
        raise _Refused("reply", f"is not JSON ({shape_of(raw) or 'not one object'})", NOT_JSON) from None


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


def _check_object(obj, entries, path, opts, notes):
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
            check = _check_compact_row if entry.compact else \
                (lambda row, e, path, o: _check_object(row, e.item_fields, path, o, notes))
            out[entry.name] = [check(row, entry, f"{sub}[{i}]", opts) for i, row in enumerate(item)]
        elif isinstance(entry, F.GroupField):
            out[entry.name] = None if item is None else _check_object(item, entry.item_fields, sub, opts, notes)
        else:
            out[entry.name] = _check_value(item, entry, sub, opts)
    return out


# --- One value -----------------------------------------------------------------------------------------------

def _check_value(obj, field, path, opts):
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
    if printed is not None and not isinstance(printed, str):
        raise _Refused(f"{path}.as_printed", "is not text")
    if not isinstance(alternatives, list) or len(alternatives) > F.MAX_ALTERNATIVES or \
            not all(isinstance(a, str) for a in alternatives):
        raise _Refused(f"{path}.alternatives", "is not a short list of text")
    _check_json_type(value, field, f"{path}.value")

    if not found:                                   # never a guess: no value, whatever the reply put there
        return CheckedValue(None, None, None, False)

    issues = []
    page = page_of(page, opts, issues)
    bank = False
    if field.name in IDENTIFIER_FIELDS:                # judged on the uncut text, then masked before any cut
        bank = _a_labelled_bank_number(field.name, _uncut(value), _uncut(printed), [_uncut(a) for a in alternatives])
        printed = _identifier_text(printed, F.AS_PRINTED_MAX, issues)
    else:
        printed = _clean_text(printed, F.AS_PRINTED_MAX, issues, field.multiline)
    if value is None:
        return CheckedValue(None, _printed_for(field, printed), page, True, (),
                            tuple(dict.fromkeys(issues + [UNREADABLE])), bank_number_uncut=bank)
    converted, alts = _convert(value, field, printed, alternatives, opts, issues)
    return CheckedValue(converted, _printed_for(field, printed), page, True, alts, tuple(dict.fromkeys(issues)),
                        bank_number_uncut=bank)


def _check_compact_row(row, entry, path, opts):
    """One compact line (build prompt 7): every key present and no other, each value text ("" or null when not
    printed). The row becomes the same CheckedValues as a per-value row (no printed text), so the checks and the
    serializer are unchanged. The line's one page goes on each value found."""
    _expect_keys(row, path, {f.name for f in entry.item_fields} | {F.LINE_PAGE})
    page_issues = []
    page = page_of(row[F.LINE_PAGE], opts, page_issues)
    out = {}
    for field in entry.item_fields:
        value = row[field.name]
        if value is None or value == "":
            out[field.name] = CheckedValue(None, None, None, False)
            continue
        if not isinstance(value, str):
            raise _Refused(f"{path}.{field.name}", "is not text")
        issues = list(page_issues)
        converted, _ = _convert(value, field, None, [], opts, issues)
        if field.kind == F.ENUM and converted is None:     # a choice not on the list (build prompt 25): no value
            issues.append(UNREADABLE)
        bank = field.name in IDENTIFIER_FIELDS and _a_labelled_bank_number(field.name, _uncut(value), None, ())
        out[field.name] = CheckedValue(converted, None, page, True, (), tuple(dict.fromkeys(issues)),
                                       bank_number_uncut=bank)
    return out


def page_of(page, opts, issues):
    """A found value's page; a page value never refuses a read (build prompt 7, item 2). A one-page file makes it 1,
    whatever was said. Otherwise missing or empty is no page; zero, text or any other non-number, or a page above the
    file's count, is cleared with a mark that checks.py reports once for the whole document, not on the field."""
    if opts.page_count == 1:
        return 1
    if page is None or page == "":
        return None
    if isinstance(page, bool) or not isinstance(page, int) or page < 1:
        issues.append(PAGE_RANGE)
        return None
    return _page_or_none(page, opts, issues)


def _page_or_none(page, opts, issues):
    """A whole-number page, or None and a mark when the file has no such page."""
    if page is not None and opts.page_count is not None and page > opts.page_count:
        issues.append(PAGE_RANGE)
        return None
    return page


def _check_json_type(value, field, path):
    if value is None:
        return
    if field.kind == F.YES_NO:
        if not isinstance(value, bool):
            raise _Refused(path, "is not true or false")
    elif not isinstance(value, str):
        raise _Refused(path, "is not text")
    elif field.kind == F.ENUM and choice_of(value, field.choices) is None:
        raise _Refused(path, "is not one of the allowed choices")


def choice_of(value, choices):
    """The allowed code `value` names: itself, or the one code it differs from only by capital letters (build
    prompt 8, A3: the same on every provider). Anything else is None, and the reply is refused."""
    if not isinstance(value, str):
        return None
    if value in choices:
        return value
    same = [code for code in choices if code.lower() == value.lower()]
    return same[0] if len(same) == 1 else None


def _printed_for(field, printed):
    """A tax ID's printed text is replaced by its layout, so the full number is held only in the TaxId."""
    if field.kind == F.TAX_ID and printed is not None:
        return re.sub(r"[0-9]", "9", printed)
    return printed


def _convert(value, field, printed, alternatives, opts, issues):
    kind = field.kind
    if field.name == "signed" and _is_placeholder(printed):
        issues.append(PLACEHOLDER)
        return False, ()
    if kind == F.ENUM:
        return choice_of(value, field.choices), ()
    if kind == F.YES_NO:
        return value, ()
    if kind == F.TEXT and field.name in IDENTIFIER_FIELDS:
        return _identifier_text(value, field.max_length, issues), ()
    if kind == F.TEXT:
        return _clean_text(value, field.max_length, issues, field.multiline), ()
    if kind == F.MONEY:
        cents = _or_unreadable(_money_cents(_clean_text(value, 60, issues)), issues)
        if cents is not None and _money_cents(printed) not in (None, cents):
            issues.append(PRINTED_MISMATCH)
        return cents, ()
    if kind in (F.RATE, F.NUMBER):
        text = _or_unreadable(_decimal_text(_clean_text(value, 60, issues)), issues)
        printed_text = _decimal_text(printed)
        if text is not None and printed_text is not None and Decimal(printed_text) != Decimal(text):
            issues.append(PRINTED_MISMATCH)
        return text, ()
    if kind == F.DATE:
        return _date(value, printed, alternatives, opts, issues)
    if kind == F.TAX_ID:
        return _tax_id(value, field, printed, issues), ()
    raise ValueError("Unknown field kind")


def _is_placeholder(printed):
    words = " ".join(re.findall(r"[a-z]+", (printed or "").lower()))
    return any(f" {wording} " in f" {words} " for wording in SIGNATURE_PLACEHOLDERS)


def _or_unreadable(converted, issues):
    if converted is None:
        issues.append(UNREADABLE)
    return converted


# --- Digits and text -----------------------------------------------------------------------------------------

def _has_other_digits(text):
    """True when the text holds a digit or numeral character other than ASCII 0 to 9."""
    return any(ch.isnumeric() and ch not in ASCII_DIGITS for ch in text)


def _clean_text(text, max_length, issues, multiline=False):
    if text is None:
        return None
    kept = "".join(ch for ch in text
                   if ch == "\n" or unicodedata.category(ch) not in ("Cc", "Cf", "Cs", "Co"))
    if not multiline:
        kept = kept.replace("\n", " ")
    kept = kept.strip()
    if len(kept) > max_length:
        kept = kept[:max_length].rstrip()
        issues.append(CUT)
    return kept or None


def _tax_id(value, field, printed, issues):
    text = _clean_text(value, field.max_length, issues) or ""
    digits = re.sub(r"[^0-9]", "", text)
    if not digits or _has_other_digits(text):
        return _or_unreadable(None, issues)
    printed_digits = len(re.findall(r"[0-9]", printed or ""))
    if printed_digits and printed_digits != len(digits):
        issues.append(PRINTED_MISMATCH)
    return F.TaxId(digits)


# --- Money, quantities, rates --------------------------------------------------------------------------------

_GROUPED = re.compile(r"[0-9]{1,3}(,[0-9]{3})+(\.[0-9]+)?")
_PLAIN = re.compile(r"[0-9]+(\.[0-9]+)?|\.[0-9]+")
_CURRENCY = re.compile(r"(?i)\b(usd|us\$|dollars?)\b|[$€£₱¥]")


def _number_text(text):
    """A signed Decimal from printed number text, or None. Accepts 4,605.00 / 4605 / (120.00) / -120 / 120- /
    $4,605.00 / USD 4,605.00, in ASCII digits only. Refuses anything else (European 1.234,56 included), so a
    misread never passes."""
    if not text or _has_other_digits(text):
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
    """A quantity or unit price as a decimal string with at most 4 decimals (owner 12/01)."""
    number = _number_text(text)
    if number is None or number.as_tuple().exponent < -4:
        return None
    return format(number.normalize() if number != number.to_integral_value() else number.quantize(Decimal(1)), "f")


def cents_of(decimal_text):
    """Round a decimal string (for example quantity times unit price) half up to integer cents."""
    return int((Decimal(decimal_text) * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))


# --- Dates ---------------------------------------------------------------------------------------------------

_PRINTED_DATE = re.compile(r"(?<![0-9])([0-9]{1,2}) *[/.\-] *([0-9]{1,2}) *[/.\-] *([0-9]{4}|[0-9]{2})(?![0-9])")
_MONTH_NAMES = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
                "november", "december")
_MONTHS = {**{name: i for i, name in enumerate(_MONTH_NAMES, 1)},
           **{name[:3]: i for i, name in enumerate(_MONTH_NAMES, 1)}, "sept": 9}
_MONTH = "(" + "|".join(sorted(_MONTHS, key=len, reverse=True)) + ")"
_MONTH_FIRST = re.compile(r"(?i)\b" + _MONTH + r"\.?\s+([0-9]{1,2})(?:st|nd|rd|th)?,?\s+([0-9]{4})(?![0-9])")
_DAY_FIRST = re.compile(r"(?i)(?<![0-9])([0-9]{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?" + _MONTH
                        + r"\.?,?\s+([0-9]{4})(?![0-9])")
_ISO_PRINTED = re.compile(r"(?<![0-9])([0-9]{4})-([0-9]{1,2})-([0-9]{1,2})(?![0-9])")


def _iso_date(text):
    if not isinstance(text, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text.strip()):
        return None
    try:
        return date.fromisoformat(text.strip()).isoformat()
    except ValueError:
        return None


def _shift_years(day, years):
    try:
        return day.replace(year=day.year + years)
    except ValueError:                              # 29 February in a year without one
        return day.replace(year=day.year + years, day=28)


def _date(value, printed, alternatives, opts, issues):
    first = _iso_date(value)
    candidates = list(dict.fromkeys(d for d in [first] + [_iso_date(a) for a in alternatives] if d))
    if not candidates:
        issues.append(UNREADABLE)
        return None, ()
    readings = [r for r in _printed_readings(printed) if r]
    matching = [r for r in readings if set(r) & set(candidates)]
    if readings and not matching:
        issues.append(PRINTED_MISMATCH)             # a date is printed and the value is none of its readings
    candidates += [d for d in dict.fromkeys(d for r in matching for d in r) if d not in candidates]
    if len(candidates) == 1:
        chosen, others = candidates[0], ()
    else:
        issues.append(AMBIGUOUS_DATE)
        chosen = _by_date_order(matching, opts.date_order, first) or candidates[0]
        others = tuple(d for d in candidates if d != chosen)
    if opts.today is not None:
        day = date.fromisoformat(chosen)
        if not _shift_years(opts.today, -FAR_DATE_YEARS) <= day <= _shift_years(opts.today, FAR_DATE_YEARS):
            issues.append(FAR_DATE)
    return chosen, others


def _printed_readings(printed):
    """For each date printed, in order, what it can mean. A numeric one: month first, then day first (once when both
    are the same). A written-out month (March 4, 2026 / 4 March 2026) or YYYY-MM-DD: its one reading."""
    found = []
    for match in _PRINTED_DATE.finditer(printed or ""):
        a, b, year = (int(part) for part in match.groups())
        year += 2000 if year < 100 else 0
        found.append((match.start(), _readings(year, ((a, b), (b, a)))))
    for match in _MONTH_FIRST.finditer(printed or ""):
        month, day, year = match.groups()
        found.append((match.start(), _readings(int(year), ((_MONTHS[month.lower()], int(day)),))))
    for match in _DAY_FIRST.finditer(printed or ""):
        day, month, year = match.groups()
        found.append((match.start(), _readings(int(year), ((_MONTHS[month.lower()], int(day)),))))
    for match in _ISO_PRINTED.finditer(printed or ""):
        year, month, day = (int(part) for part in match.groups())
        found.append((match.start(), _readings(year, ((month, day),))))
    return [readings for _, readings in sorted(found, key=lambda item: item[0])]


def _readings(year, month_days):
    readings = []
    for month, day in month_days:
        try:
            readings.append(date(year, month, day).isoformat())
        except ValueError:
            pass
    return tuple(dict.fromkeys(readings))


def _by_date_order(matching, date_order, first):
    """The reading in the company's date order. With several dates printed, the one the model's value belongs to."""
    own = [r for r in matching if first in r] or matching
    return own[0][0 if date_order == "MDY" else -1] if own else None
