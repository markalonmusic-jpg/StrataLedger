"""The bank or card statement's field set and its two reply schemas (contract section 4A.1).

A statement is not one of `fields.DOCUMENT_TYPES`: it has its own calls (statement.py). The header uses the usual
per-value shape; a line is compact, one object per printed line with no per-value wrapper. No field is for a full account
number: `account_last4` holds 4 digits, and the validator keeps neither its printed text nor anything longer.
"""
from modules.ai import fields as F

STATEMENT_KINDS = ("bank_statement", "card_statement")
DIRECTIONS = ("in", "out")
LINES_CODE = "bank_statement_lines"

STATEMENT = F.DocumentType("bank_statement", "Bank or card statement", (
    F.Field("document_kind", F.ENUM, choices=STATEMENT_KINDS + (F.OTHER,), required=True),
    F.Field("institution_name", F.TEXT),
    F.Field("account_last4", F.TEXT, max_length=40),
    F.Field("period_start", F.DATE, required=True),
    F.Field("period_end", F.DATE, required=True),
    F.Field("beginning_balance", F.MONEY, required=True),
    F.Field("ending_balance", F.MONEY, required=True),
    F.Field("total_in", F.MONEY),
    F.Field("total_out", F.MONEY),
))
LINE_KEYS = ("date", "description", "amount", "direction", "check_number", "balance_after", "page")


def _object(properties):
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


def header_schema():
    return _object({"type": {"type": "string", "enum": [STATEMENT.code]},
                    "page_count": {"type": "integer", "minimum": 1},
                    "fields": _object({f.name: F.value_schema(f) for f in STATEMENT.fields})})


def lines_schema():
    """The lines of one page range. "" in check_number or balance_after means it is not printed (no union needed)."""
    line = {key: {"type": "string"} for key in LINE_KEYS}
    line["direction"] = {"type": "string", "enum": list(DIRECTIONS)}
    line["page"] = {"type": "integer", "minimum": 1}
    return _object({"type": {"type": "string", "enum": [LINES_CODE]},
                    "lines": {"type": "array", "items": _object(line)}})
