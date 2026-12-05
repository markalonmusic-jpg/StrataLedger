"""Value types on the wire (plan 3B; owner 12/01: unit prices to 4 decimals).

Money leaves Python as an opaque {"cents": int, "text": "1,234.56"}: a page shows `text` and sends the object (or
what the person typed) back; it never does arithmetic on it. The other types travel as a canonical decimal string
`value` plus a display `text`. Python parses what comes in (typed text or the object it sent out), never JS.

Parsers raise ValidationError with a sentence a person can act on; the dispatcher turns it into {code, message}.
"""
import re
from decimal import Decimal, InvalidOperation

from modules.services import money as money_text
from modules.services.errors import ValidationError

UNIT_PRICE_PLACES = 4
QUANTITY_PLACES = 4
PERCENT_PLACES = 4
MAX_CENTS = 10 ** 15            # 10 trillion: far above any real amount, far below a float's exact range in JS
_TYPED_NUMBER = re.compile(r"^[+-]?(\d{1,3}(,\d{3})+|\d+)?(\.\d+)?$")


def _decimal(text, what):
    """A Decimal from what a person typed: digits, one optional sign, thousands commas, one point; (1.00) is -1."""
    if isinstance(text, bool) or not isinstance(text, (str, int)):
        raise ValidationError(f"Enter {what} as a number, like 1,234.56.")
    raw = str(text).strip().replace(" ", "")
    if raw.startswith("(") and raw.endswith(")"):
        raw = "-" + raw[1:-1]
    if not raw or not _TYPED_NUMBER.match(raw) or raw in ("+", "-", ".", "+.", "-."):
        raise ValidationError(f"Enter {what} as a number, like 1,234.56.")
    try:
        return Decimal(raw.replace(",", ""))
    except InvalidOperation:
        raise ValidationError(f"Enter {what} as a number, like 1,234.56.") from None


def _places(number, places, what):
    if -number.as_tuple().exponent > places:
        raise ValidationError(f"Enter {what} with at most {places} decimal places.")
    return number


def _grouped(number, places):
    sign = "-" if number < 0 else ""
    whole, _, frac = f"{abs(number):.{places}f}".partition(".")
    return f"{sign}{int(whole):,}" + (f".{frac}" if places else "")


def _plain(number):
    """The shortest exact decimal string: 2.50 -> "2.5", 3.0000 -> "3"."""
    text = format(number.normalize(), "f")
    return "0" if text in ("-0", "") else text


# --- money ---------------------------------------------------------------------------------------------------------

def money(cents):
    """Integer cents as the opaque wire object."""
    if isinstance(cents, bool) or not isinstance(cents, int):
        raise TypeError("money takes integer cents")
    return {"cents": cents, "text": money_text.text(cents)}


def parse_money(value, what="the amount"):
    """Integer cents from the object money() made, or from text a person typed ("1,234.56", "-5", "(12.00)")."""
    if isinstance(value, dict):
        cents = value.get("cents")
        if isinstance(cents, bool) or not isinstance(cents, int):
            raise ValidationError(f"Enter {what} as a number, like 1,234.56.")
    else:
        if isinstance(value, int) and not isinstance(value, bool):
            raise ValidationError(f"Enter {what} as text or the amount the app sent; whole numbers are ambiguous.")
        number = _places(_decimal(value, what), 2, what)
        cents = int(number * 100)
    if abs(cents) >= MAX_CENTS:
        raise ValidationError(f"{what[0].upper()}{what[1:]} is too large.")
    return cents


def is_money(value):
    return (isinstance(value, dict) and set(value) == {"cents", "text"} and isinstance(value["cents"], int)
            and not isinstance(value["cents"], bool) and value["text"] == money_text.text(value["cents"]))


# --- decimals: unit prices, quantities, percentages, tax rates ------------------------------------------------------

def _decimal_value(number, places, suffix=""):
    return {"value": _plain(number), "text": _grouped(number, places) + suffix}


def unit_price(number):
    """A unit price (Decimal or int) as {value, text}; text always shows 4 decimals."""
    return _decimal_value(_places(Decimal(number), UNIT_PRICE_PLACES, "the unit price"), UNIT_PRICE_PLACES)


def quantity(number):
    number = _places(Decimal(number), QUANTITY_PLACES, "the quantity")
    return {"value": _plain(number), "text": _plain_grouped(number)}


def percent(number):
    number = _places(Decimal(number), PERCENT_PLACES, "the percentage")
    return {"value": _plain(number), "text": _plain_grouped(number) + "%"}


def tax_rate(number):
    return percent(_check_rate(Decimal(number)))


def _plain_grouped(number):
    plain = _plain(number)
    whole, dot, frac = plain.lstrip("-").partition(".")
    return ("-" if plain.startswith("-") else "") + f"{int(whole):,}" + (dot + frac)


def _parse_decimal(value, places, what):
    if isinstance(value, dict):
        value = value.get("value")
    if isinstance(value, float):
        value = repr(value)
    return _places(_decimal(value, what), places, what)


def parse_unit_price(value):
    return _parse_decimal(value, UNIT_PRICE_PLACES, "the unit price")


def parse_quantity(value):
    return _parse_decimal(value, QUANTITY_PLACES, "the quantity")


def parse_percent(value):
    if isinstance(value, str):
        value = value.strip().removesuffix("%")
    return _parse_decimal(value, PERCENT_PLACES, "the percentage")


def parse_tax_rate(value):
    return _check_rate(parse_percent(value))


def _check_rate(number):
    if not Decimal(0) <= number <= Decimal(100):
        raise ValidationError("Enter a tax rate from 0 to 100 percent.")
    return number


def is_decimal_value(value, suffix=""):
    if not (isinstance(value, dict) and set(value) == {"value", "text"} and isinstance(value["value"], str)
            and isinstance(value["text"], str) and value["text"].endswith(suffix)):
        return False
    try:
        Decimal(value["value"])
    except InvalidOperation:
        return False
    return True
