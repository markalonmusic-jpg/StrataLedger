"""Typed API errors in the contract's one error shape (docs/contracts/reports.md sections 1 and 9; owner 12/05 12:25
answer 1).

A reply is {"ok": true, "result": ..., "warnings": []} or {"ok": false, "error": {kind, message, field, problems,
ref}}, plus `current_version` on a conflict only. `kind` is the category the page uses to pick the shared component
(field error, R27 box, conflict bar, confirm dialog); `message` is one plain sentence; `ref` also appears in the log
line, so support can find the details. No exception or traceback reaches the page: an internal error's traceback
goes to the log with its ref.

Codes stay in Python: each refusal has a code (the API layer's own below, or one per service exception class) that
goes to the log line only; the page gets its kind. No error text is written in JS.
"""
import logging
import secrets

from modules.services.errors import (
    AddonError, AuthenticationError, ConfirmationRequiredError, DuplicateContactError, InstallationError,
    KeyUnavailableError, LoginThrottledError, NotFoundError, PasswordChangeRequiredError, PeriodClosedError,
    PermissionDeniedError, PostingError, RecoveryPausedError, SaveFailedError, ServiceError, SessionEndedError,
    ValidationError,
)

# The contract's kinds (section 9), and no others.
VALIDATION = "validation"
NOT_FOUND = "not_found"
PERMISSION = "permission"
CONFLICT = "conflict"
PERIOD_CLOSED = "period_closed"
CONFIRM_REQUIRED = "confirm_required"
SAVE_FAILED = "save_failed"
UNAVAILABLE = "unavailable"
KINDS = (VALIDATION, NOT_FOUND, PERMISSION, CONFLICT, PERIOD_CLOSED, CONFIRM_REQUIRED, SAVE_FAILED, UNAVAILABLE)

# The API layer's own codes and sentences (refusals made before or around a service call).
BAD_REQUEST = "bad_request"
UNKNOWN_ACTION = "unknown_action"
NOT_BUILT = "not_built"
NOT_SIGNED_IN = "not_signed_in"
NO_COMPANY_OPEN = "no_company_open"
PAYLOAD_TOO_LARGE = "payload_too_large"
REQUEST_REUSED = "request_reused"
IN_PROGRESS = "in_progress"
INTERNAL = "internal"

MESSAGES = {
    BAD_REQUEST: "The screen sent a request the app could not read. Reload the screen and try again.",
    UNKNOWN_ACTION: "The screen asked for something the app does not offer. Reload the screen and try again.",
    NOT_BUILT: "This part of the app is not available yet.",
    NOT_SIGNED_IN: "Sign in to continue.",
    NO_COMPANY_OPEN: "Open a company to continue.",
    PAYLOAD_TOO_LARGE: "That is too much to send at once (the limit is 1 MB). Attach large files with Choose file.",
    REQUEST_REUSED: "The screen reused a request number for a different request. Reload the screen and try again.",
    IN_PROGRESS: "That request is still running. Wait for it to finish.",
    INTERNAL: "Something went wrong. Try again, and restart the app if it keeps happening.",
}

# Most specific class first: the first match names the code and the kind. Section 9 maps ValidationError,
# NotFoundError, PermissionDeniedError, PeriodClosedError, ConfirmationRequiredError, SaveFailedError,
# KeyUnavailableError and InstallationError; the other rows are planning readings (listed in the 3.1-B fix report).
SERVICE_ERROR_CODES = (
    (SessionEndedError, "session_ended", PERMISSION),
    (PasswordChangeRequiredError, "password_change_required", PERMISSION),
    (LoginThrottledError, "login_throttled", UNAVAILABLE),
    (RecoveryPausedError, "recovery_paused", UNAVAILABLE),
    (AuthenticationError, "authentication_failed", VALIDATION),
    (PermissionDeniedError, "permission_denied", PERMISSION),
    (PeriodClosedError, "period_closed", PERIOD_CLOSED),
    (NotFoundError, "not_found", NOT_FOUND),
    (ConfirmationRequiredError, "confirm_required", CONFIRM_REQUIRED),
    (DuplicateContactError, "duplicate_contact", VALIDATION),
    (KeyUnavailableError, "key_unavailable", UNAVAILABLE),
    (InstallationError, "installation", UNAVAILABLE),
    (PostingError, "posting_refused", VALIDATION),
    (AddonError, "addon_failed", SAVE_FAILED),
    (ValidationError, "validation", VALIDATION),
    (SaveFailedError, "save_failed", SAVE_FAILED),
    (ServiceError, "service_error", VALIDATION),
)

CODE_KINDS = {
    BAD_REQUEST: VALIDATION,
    UNKNOWN_ACTION: NOT_FOUND,
    NOT_BUILT: UNAVAILABLE,
    NOT_SIGNED_IN: PERMISSION,
    NO_COMPANY_OPEN: PERMISSION,
    PAYLOAD_TOO_LARGE: VALIDATION,
    REQUEST_REUSED: VALIDATION,
    IN_PROGRESS: UNAVAILABLE,
    INTERNAL: UNAVAILABLE,
    **{code: kind for _cls, code, kind in SERVICE_ERROR_CODES},
}

_logger = logging.getLogger("strataledger.api")


class ApiError(Exception):
    """A refusal by the API layer itself: one of the codes above and, for one input at fault, its field path."""

    def __init__(self, code, message=None, field=None):
        super().__init__(message or MESSAGES[code])
        self.code = code
        self.message = message or MESSAGES[code]
        self.field = field


def new_ref():
    """A short reference for one refusal, e.g. E-7F3A: in the reply and in its log line."""
    return "E-" + secrets.token_hex(2).upper()


def refusal(code, *, action=None, message=None, field=None, problems=None, current_version=None, detail=None,
            exc_info=None):
    """The reply for a refusal, logged first with its ref.

    The log line names the action, the code, the kind, the ref and `detail` (a fixed API-layer phrase) when given;
    never the message (a service message may quote what a person typed, R30) or a parameter. An internal error logs
    its traceback, which stays in Python."""
    kind = CODE_KINDS[code]
    ref = new_ref()
    where = action if isinstance(action, str) else "(no action)"
    note = f" ({detail})" if detail else ""
    if code == INTERNAL:
        _logger.error("api %s failed: code=%s kind=%s ref=%s%s", where, code, kind, ref, note, exc_info=exc_info)
    else:
        _logger.info("api %s refused: code=%s kind=%s ref=%s%s", where, code, kind, ref, note)
    error = {"kind": kind, "message": message or MESSAGES[code], "field": field,
             "problems": list(problems or []), "ref": ref}
    if kind == CONFLICT:
        error["current_version"] = current_version
    return {"ok": False, "error": error}


def success(result):
    return {"ok": True, "result": result, "warnings": []}


def service_code(error):
    """The code of a typed service error: the first matching class in SERVICE_ERROR_CODES."""
    for cls, code, _kind in SERVICE_ERROR_CODES:
        if isinstance(error, cls):
            return code
    return INTERNAL


def from_service_error(error, action=None):
    """The reply for a typed service error: the service's own sentence, and the field the API layer marked."""
    code = service_code(error)
    if code == INTERNAL:
        return refusal(INTERNAL, action=action, exc_info=error)
    return refusal(code, action=action, message=str(error) or MESSAGES[INTERNAL],
                   field=getattr(error, "field", None), problems=getattr(error, "problems", None),
                   current_version=getattr(error, "current_version", None))
