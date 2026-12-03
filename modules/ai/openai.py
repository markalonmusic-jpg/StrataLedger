"""The OpenAI reader adapter (build prompt 10, Part A). It reaches the network only through modules/ai/https.py.

Same contract as ClaudeReader and GeminiReader: one Responses API call per document, the file inline, the reader's
fixed instruction text as `instructions`, only the type hint and the file in the user's turn, the reply by JSON schema
(`text.format`, strict). No tools, no web search (search stays Claude-only, owner 12/02 1:22 AM), no Files API (nothing
is uploaded to be kept), no file URL, no conversation state. `store: false` on every request. 60-second limit. Files
over 25 MB are refused before any call. The model id is passed in, never written here.

OpenAI's pages read 2026-12-02 (the platform.openai.com addresses redirect to developers.openai.com):
    Responses create   https://developers.openai.com/api/reference/resources/responses/methods/create
    File inputs        https://developers.openai.com/api/docs/guides/pdf-files
    Structured outputs https://developers.openai.com/api/docs/guides/structured-outputs
    Your data          https://developers.openai.com/api/docs/guides/your-data
    Models list        https://developers.openai.com/api/reference/resources/models/methods/list
    Error codes        https://developers.openai.com/api/docs/guides/error-codes

    POST https://api.openai.com/v1/responses        header Authorization: Bearer <key>
    {"model": ..., "instructions": <fixed text>, "store": false, "max_output_tokens": ...,
     "input": [{"role": "user", "content": [<input_file or input_image>, {"type": "input_text", "text": <hint>}]}],
     "text": {"format": {"type": "json_schema", "name": "document", "schema": {...}, "strict": true}}}
    a PDF   {"type": "input_file", "filename": "document.pdf", "file_data": "data:application/pdf;base64,..."}
    an image {"type": "input_image", "image_url": "data:image/png;base64,..."}
    reply: status completed / incomplete / failed ...; incomplete_details.reason max_output_tokens / content_filter;
           output[] items of type message, content[] parts output_text {text} or refusal {refusal}; reasoning items
           are skipped; usage.input_tokens, usage.output_tokens (reasoning tokens included). `output_text` is an SDK
           convenience, not in the raw JSON, so the text is joined from the output_text parts.

Why `store: false`: the create reference says `store` defaults to true, and the "your data" page keeps /v1/responses
application state for 30 days by default or when store is true. Abuse-monitoring logs are kept up to 30 days whatever
`store` says; API data is not used for training unless the organisation opts in (same page).

The schema is the contract's, wrapped under one `document` key (a strict root must be an object, not anyOf). A 400
whose error says the schema is invalid or too complex is sent once more as plain JSON: `text.format` json_object, the
schema as text after the instructions; at most once per call, and the reader then goes straight to plain JSON for the
same model and document type, as Claude does. A model refusal (a refusal part, or a content_filter stop) is a declined
read; a reply cut at `max_output_tokens` is "too long to read in one go", as Claude's cut-off is. Failures are
ProviderError with a fixed sentence: no URL, header, key, file or reply text rides along. Nothing here logs.
"""
import base64
import json

from modules.ai.banklines import LOOKUP_MAX_TOKENS, category_from_reply, lookup_schema, merchant_name
from modules.ai.fields import DOCUMENT_TYPES
from modules.ai.https import (DECLINED, KEY_REFUSED, NO_KEY, NO_REPLY, TIMEOUT_SECONDS, TOO_LONG, WRONG_KIND, count,
                              https_transport, load_json, model_id, require_file, require_https, schema_refused,
                              status_error, unwrap, wrap)
from modules.ai.instructions import (CLAUDE_SCHEMA_TEXT, LOOKUP_INSTRUCTIONS, PROBE_INSTRUCTIONS, PROBE_MAX_TOKENS,
                                     PROBE_TEXT, READER_INSTRUCTIONS, STATEMENT_TEXT_NOTE, TYPE_HINT_TEXT,
                                     statement_text)
from modules.ai.provider import CHAT_MAX_TOKENS, CutOffError, ProviderError, ProviderReply, ReaderProvider
from modules.ai.schema_forms import accepted_form, contract_text, form_reply_schema
from modules.ai.statement_fields import LINES_CODE, STATEMENT

BASE_URL = "https://api.openai.com/v1"
MAX_OUTPUT_TOKENS = 16000          # planning figure, Claude's limit: reasoning tokens count toward it
IMAGE_TYPES = ("image/jpeg", "image/png", "image/gif", "image/webp")
FORMAT_NAME = "document"


class OpenAIReader(ReaderProvider):
    """`key_source()` returns the API key text or None (an AiKeyStore bound to the company's OpenAI key entry)."""

    def __init__(self, model, key_source, *, transport=https_transport, base_url=BASE_URL,
                 max_output_tokens=MAX_OUTPUT_TOKENS):
        if model_id(model) is None:
            raise ValueError("A model id is letters, digits, dot, dash and underscore")
        if isinstance(max_output_tokens, bool) or not isinstance(max_output_tokens, int) or max_output_tokens < 16:
            raise ValueError("The output limit is at least 16 tokens")
        self._base_url = require_https(base_url)
        self._model = model_id(model)
        self._key_source = key_source
        self._transport = transport
        self._max_output_tokens = max_output_tokens
        self._refused = set()                          # (provider, model, document type) whose schema was refused

    def __repr__(self):
        return f"OpenAIReader(model={self._model!r})"

    # --- the reader call -----------------------------------------------------------------------------------------

    def build_request(self, schema, file_bytes, mime_type, type_hint):
        """(url, body dict) for one document. Separate from the call so tests can check it against the docs."""
        text = None if type_hint is None else TYPE_HINT_TEXT.format(label=DOCUMENT_TYPES[type_hint].label.lower())
        return self._request(schema, file_bytes, mime_type, text)

    def _request(self, schema, file_bytes, mime_type, text, page_text=None):
        if page_text is not None:                      # a statement part's text, pulled out on this computer
            content = [{"type": "input_text", "text": STATEMENT_TEXT_NOTE}, {"type": "input_text", "text": page_text}]
        else:
            content = [_file_item(require_file(file_bytes), mime_type)]
        if text is not None:
            content.append({"type": "input_text", "text": text})
        body = {"model": self._model, "instructions": READER_INSTRUCTIONS, "store": False,
                "max_output_tokens": self._max_output_tokens,
                "input": [{"role": "user", "content": content}],
                "text": {"format": {"type": "json_schema", "name": FORMAT_NAME, "schema": wrap(schema),
                                    "strict": True}}}
        return f"{self._base_url}/responses", body

    def read_document(self, schema, file_bytes, mime_type, type_hint, retry_note=None):
        """The schema sent is the form recorded as accepted for this type (schema_forms), else the contract's."""
        form = accepted_form("openai", type_hint)
        url, body = self.build_request(form_reply_schema(type_hint, form) if form else schema, file_bytes, mime_type,
                                       type_hint)
        _add_note(body, retry_note)
        return self._send(url, body, type_hint, form)

    def read_statement_part(self, schema, file_bytes, mime_type, pages, retry_note=None, page_text=None):
        """With `page_text`, the part's text goes in place of the file (build prompt 8, Part B)."""
        url, body = self._request(schema, file_bytes, mime_type, statement_text(pages), page_text)
        _add_note(body, retry_note)
        return self._send(url, body, STATEMENT.code if pages is None else LINES_CODE)

    def probe_schema(self, schema):
        """One tiny text-only call (no document) with `schema` as OpenAI would be sent it: True when accepted, else
        ProviderError with the status. For the smoke tool's --probe-schema only."""
        body = {"model": self._model, "instructions": PROBE_INSTRUCTIONS, "store": False,
                "max_output_tokens": PROBE_MAX_TOKENS,
                "input": [{"role": "user", "content": [{"type": "input_text", "text": PROBE_TEXT}]}],
                "text": {"format": {"type": "json_schema", "name": FORMAT_NAME, "schema": wrap(schema),
                                    "strict": True}}}
        status, _ = self._post(f"{self._base_url}/responses", body)
        if status != 200:
            raise status_error(status)
        return True

    def build_lookup_request(self, name):
        """(url, body) for one merchant look-up (build prompt 6, B3): the fixed text, the category list as the reply's
        choices, and the cleaned name. Model knowledge only: no tools, no web search."""
        body = {"model": self._model, "instructions": LOOKUP_INSTRUCTIONS, "store": False,
                "max_output_tokens": LOOKUP_MAX_TOKENS,
                "input": [{"role": "user", "content": [{"type": "input_text", "text": merchant_name(name)}]}],
                "text": {"format": {"type": "json_schema", "name": "category", "schema": lookup_schema(),
                                    "strict": True}}}
        return f"{self._base_url}/responses", body

    def categorize_merchant(self, name):
        """(category, tokens in, tokens out). A reply outside the list is `unknown`."""
        status, raw = self._post(*self.build_lookup_request(name))
        if status != 200:
            raise status_error(status)
        reply = _parse_reply(raw)
        return category_from_reply(reply.text), reply.input_tokens, reply.output_tokens

    def build_chat_request(self, instructions, turns):
        """(url, body) for one chat round (build prompt 19, Part B): no tools, `store: false`, the JSON-object reply
        mode (one object, no schema), read by chat.parse_reply."""
        body = {"model": self._model, "instructions": instructions, "store": False,
                "max_output_tokens": CHAT_MAX_TOKENS, "text": {"format": {"type": "json_object"}},
                "input": [{"role": role, "content": [{"type": "input_text" if role == "user" else "output_text",
                                                      "text": text}]} for role, text in turns]}
        return f"{self._base_url}/responses", body

    def chat_round(self, instructions, turns):
        status, raw = self._post(*self.build_chat_request(instructions, turns))
        if status != 200:
            raise status_error(status)
        return _parse_reply(raw)

    def _send(self, url, body, doc_type, form=None):
        key = ("openai", self._model, doc_type)        # doc_type is None for a read with no hint
        schema = json.dumps(body["text"]["format"]["schema"], separators=(",", ":"))
        as_text = dict(body, instructions=body["instructions"] + "\n\n" + CLAUDE_SCHEMA_TEXT + schema,
                       text={"format": {"type": "json_object"}})
        known = key in self._refused
        status, raw = self._post(url, as_text if known else body)
        if not known and status == 400 and schema_refused(raw):
            self._refused.add(key)
            status, raw = self._post(url, as_text)     # the only retry of this kind
        if status != 200:
            raise status_error(status)
        return _parse_reply(raw, form)

    def _post(self, url, body):
        return self._transport("POST", url, self._headers(), json.dumps(body).encode("utf-8"), TIMEOUT_SECONDS)

    def _headers(self):
        key = self._key_source()
        if not key:
            raise ProviderError(NO_KEY)
        return {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}

    # --- models and the key test ---------------------------------------------------------------------------------

    def list_models(self):
        """Model ids from the provider's own list (never hard-coded). The list does not say which models read a PDF
        or reply by schema, so every id is offered; the probe and a read tell."""
        status, raw = self._transport("GET", f"{self._base_url}/models", self._headers(), None, TIMEOUT_SECONDS)
        if status != 200:
            raise status_error(status)
        data = load_json(raw)
        if not isinstance(data, dict):
            raise ProviderError(NO_REPLY)
        return [m["id"] for m in data.get("data") or [] if isinstance(m, dict) and model_id(m.get("id"))]

    def test_key(self):
        """'Connected', 'Invalid key' or 'Offline', and whether the chosen model is listed. Sends no company data."""
        try:
            models = self.list_models()
        except ProviderError as error:
            return ("Invalid key" if str(error) in (KEY_REFUSED, NO_KEY) else "Offline"), False
        return "Connected", self._model in models


def _file_item(file_bytes, mime_type):
    data = base64.b64encode(file_bytes).decode("ascii")
    if mime_type == "application/pdf":
        return {"type": "input_file", "filename": "document.pdf", "file_data": f"data:{mime_type};base64,{data}"}
    if mime_type in IMAGE_TYPES:
        return {"type": "input_image", "image_url": f"data:{mime_type};base64,{data}"}
    raise ProviderError(WRONG_KIND)


def _add_note(body, retry_note):
    """The retry's one fixed sentence (validator.RETRY_NOTES) as a last text part of the user's turn."""
    if retry_note:
        body["input"][0]["content"].append({"type": "input_text", "text": retry_note})


def _tokens(data):
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    return count(usage.get("input_tokens")), count(usage.get("output_tokens"))


def _parse_reply(raw, form=None):
    data = load_json(raw)
    if not isinstance(data, dict):
        raise ProviderError(NO_REPLY)
    status = data.get("status")
    reason = (data.get("incomplete_details") or {}).get("reason") if isinstance(data.get("incomplete_details"),
                                                                                  dict) else None
    if status == "incomplete" and reason == "max_output_tokens":
        raise CutOffError(TOO_LONG, *_tokens(data))
    if status == "incomplete" and reason == "content_filter":
        raise ProviderError(DECLINED)
    if status != "completed":
        raise ProviderError(NO_REPLY)
    texts = []
    for item in data.get("output") if isinstance(data.get("output"), list) else []:
        if not isinstance(item, dict) or item.get("type") != "message":
            continue                                    # reasoning items and anything else are skipped
        for part in item.get("content") if isinstance(item.get("content"), list) else []:
            if isinstance(part, dict) and part.get("type") == "refusal":
                raise ProviderError(DECLINED)
            if isinstance(part, dict) and part.get("type") == "output_text" and isinstance(part.get("text"), str):
                texts.append(part["text"])
    text = "".join(texts)
    if not text:
        raise ProviderError(NO_REPLY)
    return ProviderReply(contract_text(unwrap(text), form), *_tokens(data))
