"""The Gemini reader adapter (build prompt 2, B2). It reaches the network only through modules/ai/https.py.

One model call per document: the file inline (base64), the fixed instruction text, a JSON schema for the reply.
No tools, no search, no Files API storage, no cached content. 60-second limit. Files over 25 MB are refused before
any call. The model id is passed in by the caller (from the AI settings), never written here.

Hardening (build prompt 3, now in https.py for both adapters): HTTPS only; redirects are never followed, a 3xx is a
refused request; model ids are letters, digits, dot, dash and underscore; a timeout wrapped in a URLError still reads
"did not answer in time". Here: the output limit `maxOutputTokens` is always set and a reply cut at it (finishReason
MAX_TOKENS) is "too long to read in one go", never retried; `thinkingConfig.thinkingLevel` is an option, off by default.

Build prompt 4, section 0 (generateContent request body, re-read 2026-12-01): the reader's fixed instruction text goes
in the top-level `systemInstruction` ("Developer set system instruction(s). Currently, text only."), so the user's
turn holds only the type hint and the file; and every request sends `store: false` ("Configures the logging
behavior for a given request. If set, it takes precedence over the project-level logging config."), so a logging
setting on the customer's Google project cannot keep the file. The page states no default for `store` and does not
describe its two values; the owner's smoke run confirms the live API accepts it.

Request layout (Google's pages read 2026-12-01; Strata_Teams/ai_design/ai_build_plan_step2.md section 5):
    POST {BASE}/models/{model}:generateContent        header x-goog-api-key (never in the URL)
    {"systemInstruction": {"parts": [{"text": ...}]},
     "contents": [{"role": "user", "parts": [{"text": <type hint>}, {"inlineData": {"mimeType": ..., "data": ...}}]}],
     "generationConfig": {"responseMimeType": "application/json", "responseJsonSchema": {...}, "maxOutputTokens": ...},
     "store": false}
Google's pages also show `generationConfig.responseFormat.text {mimeType: APPLICATION_JSON, schema}`; that layout is
`schema_style="responseFormat"`. Root-level anyOf is not stated as accepted, so the schema is sent wrapped as
{"document": <the reply schema>} and the one `document` key is unwrapped before the validator sees the reply.
Anything unexpected is passed on as it came, and the validator refuses it.

Failures are ProviderError with a fixed sentence: no URL, header, key, file or reply text rides along. Nothing here logs.
"""
import base64
import json

from modules.ai.banklines import LOOKUP_MAX_TOKENS, category_from_reply, lookup_schema, merchant_name
from modules.ai.fields import DOCUMENT_TYPES
from modules.ai.https import (BUSY, KEY_REFUSED, MAX_FILE_BYTES, NO_KEY, NO_REPLY, OFFLINE, PROVIDER_FAULT,  # noqa: F401
                              REFUSED, TIMED_OUT, TIMEOUT_SECONDS, TOO_BIG, TOO_LONG, WRAPPER_KEY, count, https_transport,
                              load_json, model_id, require_file, require_https, safe_token, status_error, unwrap,
                              wrap)
from modules.ai.instructions import (LOOKUP_INSTRUCTIONS, PROBE_INSTRUCTIONS, PROBE_MAX_TOKENS, PROBE_TEXT,
                                     READER_INSTRUCTIONS, STATEMENT_TEXT_NOTE, TYPE_HINT_TEXT, statement_text)
from modules.ai.schema_forms import accepted_form, contract_text, form_reply_schema
from modules.ai.provider import CHAT_MAX_TOKENS, CutOffError, ProviderError, ProviderReply, ReaderProvider

BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
MAX_OUTPUT_TOKENS = 8192          # planning figure: a bill or form reply in the fixtures is far below it
THINKING_LEVELS = ("MINIMAL", "LOW", "MEDIUM", "HIGH", "XHIGH")
SCHEMA_STYLES = ("responseJsonSchema", "responseFormat")
_status_error = status_error      # older names, kept for the step 2 and 3 tests


def _model_id(name):
    return model_id(name, "models/")


def _tokens(data):
    usage = data.get("usageMetadata") if isinstance(data.get("usageMetadata"), dict) else {}
    return (count(usage.get("promptTokenCount")),
            count(usage.get("candidatesTokenCount")) + count(usage.get("thoughtsTokenCount")))


def _add_note(body, retry_note):
    """The retry's one fixed sentence (validator.RETRY_NOTES) as a last text part of the user's turn."""
    if retry_note:
        body["contents"][0]["parts"].append({"text": retry_note})


class GeminiReader(ReaderProvider):
    """`key_source()` returns the API key text or None (an AiKeyStore bound to the company's secret_ref)."""

    def __init__(self, model, key_source, *, transport=https_transport, schema_style="responseJsonSchema",
                 base_url=BASE_URL, max_output_tokens=MAX_OUTPUT_TOKENS, thinking_level=None):
        if _model_id(model) is None:
            raise ValueError("A model id is letters, digits, dot, dash and underscore")
        if schema_style not in SCHEMA_STYLES:
            raise ValueError("Unknown schema style")
        if isinstance(max_output_tokens, bool) or not isinstance(max_output_tokens, int) or max_output_tokens < 1:
            raise ValueError("The output limit is a positive number of tokens")
        if thinking_level is not None and thinking_level not in THINKING_LEVELS:
            raise ValueError("Unknown thinking level")
        self._base_url = require_https(base_url)
        self._model = _model_id(model)
        self._key_source = key_source
        self._transport = transport
        self._schema_style = schema_style
        self._max_output_tokens = max_output_tokens
        self._thinking_level = thinking_level

    def __repr__(self):
        return f"GeminiReader(model={self._model!r}, schema_style={self._schema_style!r})"

    # --- the reader call -----------------------------------------------------------------------------------------

    def build_request(self, schema, file_bytes, mime_type, type_hint):
        """(url, body dict) for one document. Separate from the call so tests can check it against the docs."""
        text = None if type_hint is None else TYPE_HINT_TEXT.format(label=DOCUMENT_TYPES[type_hint].label.lower())
        return self._request(schema, file_bytes, mime_type, text)

    def _request(self, schema, file_bytes, mime_type, text, page_text=None):
        parts = [] if text is None else [{"text": text}]
        if page_text is not None:                      # a statement part's text, pulled out on this computer
            parts += [{"text": STATEMENT_TEXT_NOTE}, {"text": page_text}]
        else:
            file_bytes = require_file(file_bytes)
            parts.append({"inlineData": {"mimeType": mime_type,
                                         "data": base64.b64encode(file_bytes).decode("ascii")}})
        config = self._schema_config(wrap(schema))
        config["maxOutputTokens"] = self._max_output_tokens
        if self._thinking_level is not None:
            config["thinkingConfig"] = {"thinkingLevel": self._thinking_level}
        body = {"systemInstruction": {"parts": [{"text": READER_INSTRUCTIONS}]},
                "contents": [{"role": "user", "parts": parts}], "generationConfig": config, "store": False}
        return f"{self._base_url}/models/{self._model}:generateContent", body

    def _schema_config(self, schema):
        if self._schema_style == "responseJsonSchema":
            return {"responseMimeType": "application/json", "responseJsonSchema": schema}
        return {"responseFormat": {"text": {"mimeType": "APPLICATION_JSON", "schema": schema}}}

    def read_document(self, schema, file_bytes, mime_type, type_hint, retry_note=None):
        """The schema sent is the form recorded as accepted for this type (schema_forms), else the contract's."""
        form = accepted_form("gemini", type_hint)
        url, body = self.build_request(form_reply_schema(type_hint, form) if form else schema, file_bytes, mime_type,
                                       type_hint)
        _add_note(body, retry_note)
        return self._send(url, body, form)

    def read_statement_part(self, schema, file_bytes, mime_type, pages, retry_note=None, page_text=None):
        """With `page_text`, the part's text goes in place of the file (build prompt 8, Part B)."""
        url, body = self._request(schema, file_bytes, mime_type, statement_text(pages), page_text)
        _add_note(body, retry_note)
        return self._send(url, body)
    def build_lookup_request(self, name):
        """(url, body) for one merchant look-up (build prompt 6, B3): the fixed text, the category list as the reply's
        choices, and the cleaned name. No tools (no google_search), `store: false`."""
        if self._schema_style == "responseJsonSchema":
            config = {"responseMimeType": "application/json", "responseJsonSchema": lookup_schema()}
        else:
            config = {"responseFormat": {"text": {"mimeType": "APPLICATION_JSON", "schema": lookup_schema()}}}
        config["maxOutputTokens"] = LOOKUP_MAX_TOKENS
        body = {"systemInstruction": {"parts": [{"text": LOOKUP_INSTRUCTIONS}]},
                "contents": [{"role": "user", "parts": [{"text": merchant_name(name)}]}],
                "generationConfig": config, "store": False}
        return f"{self._base_url}/models/{self._model}:generateContent", body

    def categorize_merchant(self, name):
        """(category, tokens in, tokens out). A reply outside the list is `unknown`."""
        reply = self._send(*self.build_lookup_request(name))
        return category_from_reply(reply.text), reply.input_tokens, reply.output_tokens

    def build_chat_request(self, instructions, turns):
        """(url, body) for one chat round (build prompt 19, Part B): no tools (no google_search), `store: false`,
        a JSON reply with no schema, read by chat.parse_reply. Gemini names the assistant's turns "model"."""
        body = {"systemInstruction": {"parts": [{"text": instructions}]},
                "contents": [{"role": "user" if role == "user" else "model", "parts": [{"text": text}]}
                             for role, text in turns],
                "generationConfig": {"responseMimeType": "application/json", "maxOutputTokens": CHAT_MAX_TOKENS},
                "store": False}
        return f"{self._base_url}/models/{self._model}:generateContent", body

    def chat_round(self, instructions, turns):
        return self._send(*self.build_chat_request(instructions, turns))

    def probe_schema(self, schema):
        """One tiny text-only call (no document) with `schema` as Gemini would be sent it: True when accepted, else
        ProviderError with the status. For the smoke tool's --probe-schema only."""
        config = self._schema_config(wrap(schema))
        config["maxOutputTokens"] = PROBE_MAX_TOKENS
        body = {"systemInstruction": {"parts": [{"text": PROBE_INSTRUCTIONS}]},
                "contents": [{"role": "user", "parts": [{"text": PROBE_TEXT}]}], "generationConfig": config,
                "store": False}
        status, _ = self._transport("POST", f"{self._base_url}/models/{self._model}:generateContent", self._headers(),
                                    json.dumps(body).encode("utf-8"), TIMEOUT_SECONDS)
        if status != 200:
            raise status_error(status)
        return True

    def _send(self, url, body, form=None):
        status, raw = self._transport("POST", url, self._headers(), json.dumps(body).encode("utf-8"),
                                      TIMEOUT_SECONDS)
        if status != 200:
            raise status_error(status)
        return self._parse_reply(raw, form)

    def _headers(self):
        key = self._key_source()
        if not key:
            raise ProviderError(NO_KEY)
        return {"x-goog-api-key": key, "Content-Type": "application/json"}

    @staticmethod
    def _parse_reply(raw, form=None):
        data = load_json(raw)
        if not isinstance(data, dict) or (data.get("promptFeedback") or {}).get("blockReason"):
            raise ProviderError(NO_REPLY)
        candidates = data.get("candidates")
        if not isinstance(candidates, list) or not candidates or not isinstance(candidates[0], dict):
            raise ProviderError(NO_REPLY)
        first = candidates[0]
        if first.get("finishReason") == "MAX_TOKENS":
            raise CutOffError(TOO_LONG, *_tokens(data))
        if first.get("finishReason") not in (None, "STOP"):
            raise ProviderError(NO_REPLY)
        parts = (first.get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts if isinstance(p, dict) and isinstance(p.get("text"), str))
        if not text:
            raise ProviderError(NO_REPLY)
        return ProviderReply(contract_text(unwrap(text), form), *_tokens(data))

    # --- models and the key test ---------------------------------------------------------------------------------

    def list_models(self):
        """Model ids that support generateContent, from the provider's own list (never hard-coded)."""
        names, token = [], None
        for _ in range(20):                            # at most 20 pages of 1000
            url = f"{self._base_url}/models?pageSize=1000" + (f"&pageToken={safe_token(token)}" if token else "")
            status, raw = self._transport("GET", url, self._headers(), None, TIMEOUT_SECONDS)
            if status != 200:
                raise status_error(status)
            data = load_json(raw)
            for model in data.get("models") or []:
                if isinstance(model, dict) and "generateContent" in (model.get("supportedGenerationMethods") or []):
                    name = model.get("name")
                    if isinstance(name, str) and name.startswith("models/") and _model_id(name):
                        names.append(_model_id(name))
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
