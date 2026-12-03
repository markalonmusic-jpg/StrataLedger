"""The one HTTPS helper both reader adapters use (build prompt 4, section 2 item 1). The ONLY module in modules/ai that
imports urllib or ssl.

What it holds (build prompt 3): HTTPS only; redirects are never followed (urllib would send the key header again to
the new address), so a 3xx is a refused request; a timeout, also one wrapped in a URLError, reads "did not answer in
time"; an error reply's text is dropped (a 400 about the schema's
grammar size becomes one fixed marker, for the Claude adapter's retry); every failure is ProviderError with a
fixed sentence and, when there was one, the HTTP status number, raised
`from None` so no URL, header, key, file or reply text rides along. It also holds the pieces both adapters share:
the model id rule, the 25 MB limit, the 60-second limit, the `{"document": ...}` schema wrapper and its unwrapping.
Nothing here logs.
"""
import json
import re
import ssl
import urllib.error
import urllib.request

from modules.ai.provider import ProviderError

MAX_FILE_BYTES = 25 * 1024 * 1024
TIMEOUT_SECONDS = 60
WRAPPER_KEY = "document"
_MAX_ERROR_BODY = 64 * 1024
GRAMMAR_MARK = b'{"error": {"type": "invalid_request_error", "message": "grammar too large"}}'     # our own text
_MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")

REFUSED = "The AI provider refused the request."
KEY_REFUSED = "The AI key was refused. Check it in Settings > Connections."
BUSY = "The AI provider is busy or its own limit was reached. Try again later."
PROVIDER_FAULT = "The AI provider had an error. Try again later."
TIMED_OUT = "The AI provider did not answer in time."
OFFLINE = "Could not reach the AI provider. Check the internet connection."
NO_REPLY = "The AI provider did not return a reply."
TOO_BIG = "This file is over 25 MB."
NO_KEY = "No AI key is saved on this computer."
TOO_LONG = "This file is too long to read in one go."
DECLINED = "The AI provider declined to read this file. Type it in; the file is attached."
WRONG_KIND = "This kind of file cannot be read. Use a PDF or a JPEG, PNG, GIF or WebP image."


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse every redirect: urllib would otherwise repeat our headers, the key among them, to the new address."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect(), urllib.request.HTTPSHandler(context=ssl.create_default_context()))


def https_transport(method, url, headers, body, timeout):
    """The real HTTPS call. Returns (status, body bytes); raises only ProviderError."""
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with _OPENER.open(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:         # includes a refused redirect (3xx)
        try:
            return error.code, _known_refusal(error)
        finally:
            error.close()
    except TimeoutError:
        raise ProviderError(TIMED_OUT) from None
    except urllib.error.URLError as error:
        if isinstance(error.reason, TimeoutError) or "timed out" in str(error.reason).lower():
            raise ProviderError(TIMED_OUT) from None
        raise ProviderError(OFFLINE) from None
    except (OSError, ValueError):
        raise ProviderError(OFFLINE) from None


def _known_refusal(error):
    """GRAMMAR_MARK when a 400 says the schema's grammar is too large, else b"". No provider text leaves this function."""
    if error.code != 400:
        return b""
    try:
        return GRAMMAR_MARK if schema_refused(error.read(_MAX_ERROR_BODY)) else b""
    except Exception:  # noqa: BLE001  (a body that cannot be read is no body)
        return b""


def schema_refused(raw):
    """True for a 400 body that refuses the reply schema: Claude's grammar too large or schema too complex, or
    OpenAI's invalid_json_schema code (structured-outputs guide, read 2026-12-02). The marker above counts too."""
    if grammar_too_large(raw):
        return True
    try:
        error = json.loads(raw)["error"]
        return error.get("code") == "invalid_json_schema"
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return False


def grammar_too_large(raw):
    """True for an invalid_request_error whose message says the grammar is too large or the schema too complex."""
    try:
        error = json.loads(raw)["error"]
        kind, text = error["type"], error["message"].lower()
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return False
    return kind == "invalid_request_error" and ("grammar" in text and "too large" in text
                                                or "schema" in text and "too complex" in text)


urllib_transport = https_transport        # the step 2 name


def status_error(status):
    """The fixed sentence for an HTTP status, carrying the status number."""
    if status in (401, 403):
        return ProviderError(KEY_REFUSED, status)
    if status == 413:
        return ProviderError(TOO_BIG, status)
    if status in (429, 529):
        return ProviderError(BUSY, status)
    if status >= 500:
        return ProviderError(PROVIDER_FAULT, status)
    return ProviderError(REFUSED, status)                  # 3xx (a refused redirect) and the other 4xx


def model_id(name, prefix=""):
    """The model id without `prefix`, if it is only letters, digits, dot, dash and underscore and starts with a letter
    or digit; else None."""
    name = name.removeprefix(prefix) if isinstance(name, str) else ""
    return name if _MODEL_ID.fullmatch(name) else None


def require_https(base_url):
    if not isinstance(base_url, str) or not base_url.startswith("https://") or len(base_url) <= len("https://"):
        raise ValueError("The provider address must be https")
    return base_url.rstrip("/")


def require_file(file_bytes):
    """The file to send, or a ProviderError before any call: empty, not bytes, or over 25 MB."""
    if not isinstance(file_bytes, (bytes, bytearray)) or not file_bytes:
        raise ProviderError(REFUSED)
    if len(file_bytes) > MAX_FILE_BYTES:
        raise ProviderError(TOO_BIG)
    return bytes(file_bytes)


def safe_token(token):
    """A paging cursor from a provider's reply, refused if it could change the address it goes into."""
    if not isinstance(token, str) or not token.replace("-", "").replace("_", "").replace(".", "").isalnum() \
            or len(token) > 512:
        raise ProviderError(NO_REPLY)
    return token


def count(value):
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0


def wrap(schema):
    """The reply schema under one `document` key, so no provider has to accept anyOf at the top level."""
    return {"type": "object", "properties": {WRAPPER_KEY: schema}, "required": [WRAPPER_KEY],
            "additionalProperties": False}


def unwrap(text):
    """The reply's one `document` key, re-serialized for the validator; anything else is passed on unchanged."""
    try:
        data = json.loads(text)
    except (ValueError, TypeError, RecursionError):
        return text
    if isinstance(data, dict) and set(data) == {WRAPPER_KEY}:
        return json.dumps(data[WRAPPER_KEY])
    return text


def load_json(raw):
    """A provider's reply body as JSON, or ProviderError(NO_REPLY)."""
    try:
        return json.loads(raw)
    except (ValueError, TypeError, RecursionError):
        raise ProviderError(NO_REPLY) from None
