"""Typed API errors: every refusal the front end sees is {code, message} (plan 3B; spike notes 2a).

The dispatcher turns each service exception into one of these and never lets an exception (or its traceback) reach
the page. The message is the service's own sentence; the API layer writes sentences only for its own refusals below.
No error text is written in JS: the page shows `message` and may branch on `code`.
"""
from modules.services.errors import (
    AuthenticationError, LoginThrottledError, NotFoundError, PasswordChangeRequiredError, PeriodClosedError,
    PermissionDeniedError, RecoveryPausedError, SaveFailedError, ServiceError, SessionEndedError, ValidationError,
)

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
    INTERNAL: "Something went wrong. The details are in the log file; try again, and restart the app if it "
              "keeps happening.",
}

# Most specific first: the first matching class names the code.
SERVICE_ERROR_CODES = (
    (SessionEndedError, "session_ended"),
    (PasswordChangeRequiredError, "password_change_required"),
    (LoginThrottledError, "login_throttled"),
    (RecoveryPausedError, "recovery_paused"),
    (AuthenticationError, "authentication_failed"),
    (PermissionDeniedError, "permission_denied"),
    (PeriodClosedError, "period_closed"),
    (NotFoundError, "not_found"),
    (ValidationError, "validation"),
    (SaveFailedError, "save_failed"),
    (ServiceError, "service_error"),
)


class ApiError(Exception):
    """A refusal by the API layer itself, with one of the codes above."""

    def __init__(self, code, message=None):
        super().__init__(message or MESSAGES[code])
        self.code = code
        self.message = message or MESSAGES[code]


def error_body(code, message=None):
    return {"code": code, "message": message or MESSAGES[code]}


def from_service_error(error):
    """{code, message} for a typed service error: the service's own sentence, a code from SERVICE_ERROR_CODES."""
    for cls, code in SERVICE_ERROR_CODES:
        if isinstance(error, cls):
            return {"code": code, "message": str(error) or MESSAGES[INTERNAL]}
    return error_body(INTERNAL)
