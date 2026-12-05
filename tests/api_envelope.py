"""Checks on the contract's reply and error shape (docs/contracts/reports.md sections 1 and 9; owner 12/05 12:25
answer 1), shared by the API tests."""
import re

from modules.api import errors

REF = re.compile(r"^E-[0-9A-F]{4}$")
ERROR_FIELDS = {"kind", "message", "field", "problems", "ref"}


def result_of(envelope):
    """The result of a success reply: exactly {ok, result, warnings}."""
    assert envelope["ok"] is True and set(envelope) == {"ok", "result", "warnings"}, envelope
    assert envelope["warnings"] == [], envelope
    return envelope["result"]


def error_of(envelope):
    """The error of a failure reply, checked against the contract: its fields, a listed kind, a ref."""
    assert envelope["ok"] is False and set(envelope) == {"ok", "error"}, envelope
    error = envelope["error"]
    extra = {"current_version"} if error.get("kind") == errors.CONFLICT else set()
    assert set(error) == ERROR_FIELDS | extra, error
    assert error["kind"] in errors.KINDS, error
    assert isinstance(error["message"], str) and error["message"], error
    assert error["field"] is None or isinstance(error["field"], str), error
    assert isinstance(error["problems"], list), error
    assert REF.match(error["ref"]), error
    return error


def refused_as(envelope, code):
    """True when the reply is the refusal for `code`: its kind, and the API layer's own sentence for its codes."""
    error = error_of(envelope)
    assert error["kind"] == errors.CODE_KINDS[code], (code, error)
    if code in errors.MESSAGES:
        assert error["message"] == errors.MESSAGES[code], (code, error)
    return True
