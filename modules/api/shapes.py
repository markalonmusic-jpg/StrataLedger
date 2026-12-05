"""Input and output shapes for registry rows: a small, strict schema language.

A shape is a dict {field: spec}. A field name ending in "?" may be left out. A spec is a type name (below), a nested
shape (dict) or a one-element list [spec] for a list of that spec. A type name ending in "?" also allows null.

Inputs: a missing or unknown field, or a wrong JSON type, is a screen bug (bad_request). A value a person typed
that does not parse (an amount, a rate) is a ValidationError with the parser's sentence. Either names its field.
Value types are parsed here, so a handler gets integer cents and Decimals, never JS numbers.
Outputs: the dispatcher checks every result against its shape; a mismatch is a server bug (logged, `internal`).
"""
from modules.api import values
from modules.api.errors import BAD_REQUEST, ApiError
from modules.services.errors import ValidationError

SECRET = "secret"     # a string the API never echoes (request fingerprints are keyed hashes, dispatcher.py)


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


# type name -> (input parser or None when the input is returned unchanged after the check, input check, output check)
_SCALARS = {
    "str": lambda v: isinstance(v, str),
    "text": lambda v: isinstance(v, str) and v.strip() != "",
    SECRET: lambda v: isinstance(v, str),
    "int": _is_int,
    "id": lambda v: _is_int(v) and v > 0,
    "bool": lambda v: isinstance(v, bool),
}
_VALUE_INPUTS = {
    "money": values.parse_money,
    "unit_price": values.parse_unit_price,
    "quantity": values.parse_quantity,
    "percent": values.parse_percent,
    "tax_rate": values.parse_tax_rate,
}
_VALUE_OUTPUTS = {
    "money": values.is_money,
    "unit_price": values.is_decimal_value,
    "quantity": values.is_decimal_value,
    "percent": lambda v: values.is_decimal_value(v, "%"),
    "tax_rate": lambda v: values.is_decimal_value(v, "%"),
}
TYPE_NAMES = frozenset(_SCALARS) | frozenset(_VALUE_INPUTS)


def check_spec(spec, where="shape"):
    """Raise ValueError when a registry shape is not well formed (a test runs this over every row)."""
    if isinstance(spec, str):
        if spec.removesuffix("?") not in TYPE_NAMES:
            raise ValueError(f"{where}: unknown type {spec!r}")
    elif isinstance(spec, list):
        if len(spec) != 1:
            raise ValueError(f"{where}: a list spec has exactly one element")
        check_spec(spec[0], where + "[]")
    elif isinstance(spec, dict):
        for name, inner in spec.items():
            if not isinstance(name, str) or not name.removesuffix("?"):
                raise ValueError(f"{where}: bad field name {name!r}")
            check_spec(inner, f"{where}.{name}")
    else:
        raise ValueError(f"{where}: a spec is a type name, a dict or a one-element list")


def parse_input(shape, params):
    """The parsed inputs for a handler, or raise ApiError(bad_request) / ValidationError, each naming the field at
    fault (`lines[2].amount`) so the page can mark it."""
    if params is None:
        params = {}
    return _parse(shape, params, "")


def _at(path, name):
    return f"{path}.{name}" if path else name


def _bad(path):
    return ApiError(BAD_REQUEST, field=path or None)


def _parse(spec, value, path):
    if isinstance(spec, dict):
        if not isinstance(value, dict):
            raise _bad(path)
        fields = {name.removesuffix("?"): (name.endswith("?"), inner) for name, inner in spec.items()}
        unknown = sorted(str(name) for name in set(value) - set(fields))
        if unknown:
            raise _bad(_at(path, unknown[0]))
        parsed = {}
        for name, (optional, inner) in fields.items():
            if name not in value:
                if optional:
                    continue
                raise _bad(_at(path, name))
            parsed[name] = _parse(inner, value[name], _at(path, name))
        return parsed
    if isinstance(spec, list):
        if not isinstance(value, list):
            raise _bad(path)
        return [_parse(spec[0], item, f"{path}[{index}]") for index, item in enumerate(value)]
    nullable, name = spec.endswith("?"), spec.removesuffix("?")
    if value is None:
        if nullable:
            return None
        raise _bad(path)
    if name in _VALUE_INPUTS:
        try:
            return _VALUE_INPUTS[name](value)
        except ValidationError as error:
            error.field = path or None           # the reply names the input (errors.from_service_error)
            raise
    if not _SCALARS[name](value):
        raise _bad(path)
    return value


def output_matches(spec, value):
    """True when a handler's result has exactly the registered shape."""
    if isinstance(spec, dict):
        if not isinstance(value, dict):
            return False
        fields = {name.removesuffix("?"): (name.endswith("?"), inner) for name, inner in spec.items()}
        if set(value) - set(fields):
            return False
        return all((name in value and output_matches(inner, value[name])) or (optional and name not in value)
                   for name, (optional, inner) in fields.items())
    if isinstance(spec, list):
        return isinstance(value, list) and all(output_matches(spec[0], item) for item in value)
    nullable, name = spec.endswith("?"), spec.removesuffix("?")
    if value is None:
        return nullable
    if name == SECRET:
        return False                     # a secret never goes back to the page
    if name in _VALUE_OUTPUTS:
        return _VALUE_OUTPUTS[name](value)
    return _SCALARS[name](value)
