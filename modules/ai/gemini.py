"""The Gemini reader adapter: the ONLY module in modules/ai that touches the network (build prompt 2, B2).

One model call per document: the file inline (base64), the fixed instruction text, a JSON schema for the reply.
No tools, no search, no Files API storage, no cached content. 60-second limit. Files over 25 MB are refused before
any call. The model id is passed in by the caller (from the AI settings), never written here.

Request layout (Google's pages read 2026-12-01; Strata_Teams/ai_design/ai_build_plan_step2.md section 5):
    POST {BASE}/models/{model}:generateContent        header x-goog-api-key (never in the URL)
    {"contents": [{"role": "user", "parts": [{"text": ...}, {"inlineData": {"mimeType": ..., "data": <base64>}}]}],
     "generationConfig": {"responseMimeType": "application/json", "responseJsonSchema": {...}}}
Google's pages also show `generationConfig.responseFormat.text {mimeType: APPLICATION_JSON, schema}`; that layout is
`schema_style="responseFormat"`. Root-level anyOf is not stated as accepted, so the schema is sent wrapped as
{"document": <the reply schema>} and the one `document` key is unwrapped here before the validator sees the reply.
Anything unexpected is passed on as it came, and the validator refuses it.

Failures are ProviderError with a fixed sentence, raised `from None`: no URL, header, key, file or reply text rides
along. Nothing here logs.
"""
import base64
import json
import ssl
import urllib.error
import urllib.request

from modules.ai.fields import DOCUMENT_TYPES
from modules.ai.instructions import READER_INSTRUCTIONS, TYPE_HINT_TEXT
from modules.ai.provider import ProviderError, ProviderReply, ReaderProvider

BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
MAX_FILE_BYTES = 25 * 1024 * 1024
TIMEOUT_SECONDS = 60
SCHEMA_STYLES = ("responseJsonSchema", "responseFormat")
WRAPPER_KEY = "document"

REFUSED = "The AI provider refused the request."
KEY_REFUSED = "The AI key was refused. Check it in Settings > Connections."
BUSY = "The AI provider is busy or its own limit was reached. Try again later."
PROVIDER_FAULT = "The AI provider had an error. Try again later."
TIMED_OUT = "The AI provider did not answer in time."
OFFLINE = "Could not reach the AI provider. Check the internet connection."
NO_REPLY = "The AI provider did not return a reply."
TOO_BIG = "This file is over 25 MB."
NO_KEY = "No AI key is saved on this computer."


def urllib_transport(method, url, headers, body, timeout):
    """The real HTTPS call. Returns (status, body bytes); raises only ProviderError."""
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout, context=ssl.create_default_context()) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        status = error.code
        error.close()
        return status, b""
    except TimeoutError:
        raise ProviderError(TIMED_OUT) from None
    except (urllib.error.URLError, OSError, ValueError):
        raise ProviderError(OFFLINE) from None


def _status_error(status):
    if status in (401, 403):
        return ProviderError(KEY_REFUSED)
    if status == 429:
        return ProviderError(BUSY)
    if status >= 500:
        return ProviderError(PROVIDER_FAULT)
    return ProviderError(REFUSED)


class GeminiReader(ReaderProvider):
    """`key_source()` returns the API key text or None (an AiKeyStore bound to the company's secret_ref)."""

    def __init__(self, model, key_source, *, transport=urllib_transport, schema_style="responseJsonSchema",
                 base_url=BASE_URL):
        if not isinstance(model, str) or not model or "/" in model.removeprefix("models/"):
            raise ValueError("A model id is required")
        if schema_style not in SCHEMA_STYLES:
            raise ValueError("Unknown schema style")
        self._model = model.removeprefix("models/")
        self._key_source = key_source
        self._transport = transport
        self._schema_style = schema_style
        self._base_url = base_url

    def __repr__(self):
        return f"GeminiReader(model={self._model!r}, schema_style={self._schema_style!r})"

    # --- the reader call -----------------------------------------------------------------------------------------

    def build_request(self, schema, file_bytes, mime_type, type_hint):
        """(url, body dict) for one document. Separate from the call so tests can check it against the docs."""
        if not isinstance(file_bytes, (bytes, bytearray)) or not file_bytes:
            raise ProviderError(REFUSED)
        if len(file_bytes) > MAX_FILE_BYTES:
            raise ProviderError(TOO_BIG)
        parts = [{"text": READER_INSTRUCTIONS}]
        if type_hint is not None:
            parts.append({"text": TYPE_HINT_TEXT.format(label=DOCUMENT_TYPES[type_hint].label.lower())})
        parts.append({"inlineData": {"mimeType": mime_type, "data": base64.b64encode(file_bytes).decode("ascii")}})
        wrapped = {"type": "object", "properties": {WRAPPER_KEY: schema}, "required": [WRAPPER_KEY],
                   "additionalProperties": False}
        if self._schema_style == "responseJsonSchema":
            config = {"responseMimeType": "application/json", "responseJsonSchema": wrapped}
        else:
            config = {"responseFormat": {"text": {"mimeType": "APPLICATION_JSON", "schema": wrapped}}}
        body = {"contents": [{"role": "user", "parts": parts}], "generationConfig": config}
        return f"{self._base_url}/models/{self._model}:generateContent", body

    def read_document(self, schema, file_bytes, mime_type, type_hint):
        url, body = self.build_request(schema, file_bytes, mime_type, type_hint)
        status, raw = self._transport("POST", url, self._headers(), json.dumps(body).encode("utf-8"),
                                      TIMEOUT_SECONDS)
        if status != 200:
            raise _status_error(status)
        return self._parse_reply(raw)

    def _headers(self):
        key = self._key_source()
        if not key:
            raise ProviderError(NO_KEY)
        return {"x-goog-api-key": key, "Content-Type": "application/json"}

    @staticmethod
    def _parse_reply(raw):
        try:
            data = json.loads(raw)
        except (ValueError, TypeError):
            raise ProviderError(NO_REPLY) from None
        if not isinstance(data, dict) or (data.get("promptFeedback") or {}).get("blockReason"):
            raise ProviderError(NO_REPLY)
        candidates = data.get("candidates")
        if not isinstance(candidates, list) or not candidates or not isinstance(candidates[0], dict):
            raise ProviderError(NO_REPLY)
        first = candidates[0]
        if first.get("finishReason") not in (None, "STOP"):
            raise ProviderError(NO_REPLY)
        parts = (first.get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts if isinstance(p, dict) and isinstance(p.get("text"), str))
        if not text:
            raise ProviderError(NO_REPLY)
        usage = data.get("usageMetadata") if isinstance(data.get("usageMetadata"), dict) else {}
        tokens_in = _count(usage.get("promptTokenCount"))
        tokens_out = _count(usage.get("candidatesTokenCount")) + _count(usage.get("thoughtsTokenCount"))
        return ProviderReply(_unwrap(text), tokens_in, tokens_out)

    # --- models and the key test ---------------------------------------------------------------------------------

    def list_models(self):
        """Model ids that support generateContent, from the provider's own list (never hard-coded)."""
        names, token = [], None
        for _ in range(20):                            # at most 20 pages of 1000
            url = f"{self._base_url}/models?pageSize=1000" + (f"&pageToken={_safe_token(token)}" if token else "")
            status, raw = self._transport("GET", url, self._headers(), None, TIMEOUT_SECONDS)
            if status != 200:
                raise _status_error(status)
            try:
                data = json.loads(raw)
            except (ValueError, TypeError):
                raise ProviderError(NO_REPLY) from None
            for model in data.get("models") or []:
                if isinstance(model, dict) and "generateContent" in (model.get("supportedGenerationMethods") or []):
                    name = model.get("name")
                    if isinstance(name, str) and name.startswith("models/"):
                        names.append(name.removeprefix("models/"))
            token = data.get("nextPageToken")
            if not token:
                break
        return names

    def test_key(self):
        """'Connected', 'Invalid key' or 'Offline', and whether the chosen model is listed. Sends no company data."""
        try:
            models = self.list_models()
        except ProviderError as error:
            return ("Invalid key" if str(error) in (KEY_REFUSED, NO_KEY) else "Offline"), False
        return "Connected", self._model in models


def _count(value):
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0


def _safe_token(token):
    if not isinstance(token, str) or not token.replace("-", "").replace("_", "").isalnum() or len(token) > 512:
        raise ProviderError(NO_REPLY)
    return token


def _unwrap(text):
    """The reply's one `document` key, re-serialized for the validator; anything else is passed on unchanged."""
    try:
        data = json.loads(text)
    except (ValueError, TypeError, RecursionError):
        return text
    if isinstance(data, dict) and set(data) == {WRAPPER_KEY}:
        return json.dumps(data[WRAPPER_KEY])
    return text
