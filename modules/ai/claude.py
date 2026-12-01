"""The Claude reader adapter (build prompt 4). It reaches the network only through modules/ai/https.py.

Same contract as GeminiReader: one Messages API call per document, the file inline (a PDF as a `document` block, an
image as an `image` block, base64), the reader's fixed instruction text as the system prompt, only the type hint and
the file in the user's turn, the reply by JSON schema (`output_config.format`). No tools, no web search or fetch, no
Files API storage, no prompt caching. 60-second limit. Files over 25 MB are refused before any call (the Messages API
takes 128 MB; a 25 MB file is about 33.4 MB once base64-encoded). The model id is passed in, never written here.

Anthropic's pages read 2026-12-01 (Strata_Teams/ai_design/ai_build_plan_step2.md section 7):
    POST https://api.anthropic.com/v1/messages
    headers  Authorization: Bearer <key>, anthropic-version: 2026-10-21, content-type: application/json
    {"model": ..., "max_tokens": ..., "system": <instructions>,
     "messages": [{"role": "user", "content": [<document or image block>, {"type": "text", "text": <type hint>}]}],
     "output_config": {"format": {"type": "json_schema", "schema": {...}}}}
    reply: content[] text blocks hold the JSON; stop_reason end_turn / max_tokens / refusal / ...;
           usage.input_tokens, cache_creation_input_tokens, cache_read_input_tokens, output_tokens (thinking included)

The schema, adapted here only (fields.py and the validator are unchanged): structured outputs allow at most 16
parameters with a union (anyOf or a type array) and 24 optional parameters, need `additionalProperties: false`, and do
not support `maxItems` or `minimum`. Our reply schema makes every value nullable, so it is sent with no unions inside:
a missing value is "" (a choice list also accepts ""), a missing page is 0, `alternatives` is required (an empty
list when there are none), the optional ready-mix group is always present, and `maxItems` / `minimum` are dropped.
Only the `{"document": anyOf[...]}` wrapper keeps one union. The reply is mapped back before the validator sees it:
found false clears the value, "" and page 0 become null, a group with nothing found becomes null, and a choice that
differs only in capitalization takes the schema's spelling (the pages say enum case is not guaranteed). The
validator then checks every reply in full; anything unexpected is passed on as it came, and the validator refuses it.

A reply cut at `max_tokens` is "This file is too long to read in one go." (no retry); a `refusal` has its own
sentence. Failures are ProviderError with a fixed sentence: no URL, header, key, file or reply text rides along.
"""
import base64
import json

from modules.ai.fields import DOCUMENT_TYPES, Field, GroupField, ListField
from modules.ai.https import (DECLINED, KEY_REFUSED, NO_KEY, NO_REPLY, TIMEOUT_SECONDS, TOO_LONG, WRAPPER_KEY,
                              WRONG_KIND, count, load_json, model_id, require_file, require_https, safe_token,
                              status_error, https_transport, wrap)
from modules.ai.instructions import READER_INSTRUCTIONS, TYPE_HINT_TEXT, statement_text
from modules.ai.provider import CutOffError, ProviderError, ProviderReply, ReaderProvider
from modules.ai.statement_fields import DIRECTIONS, LINES_CODE, STATEMENT

BASE_URL = "https://api.anthropic.com/v1"
ANTHROPIC_VERSION = "2026-10-21"
MAX_TOKENS = 16000                # planning figure: thinking tokens count toward it on models that think
IMAGE_TYPES = ("image/jpeg", "image/png", "image/gif", "image/webp")
_DROPPED_KEYWORDS = ("maxItems", "minimum", "maximum")
_VALUE_KEYS = {"value", "as_printed", "page", "found", "alternatives"}


# --- The schema sent to Claude, and the reply mapped back ---------------------------------------------------------

def _without_null(schema):
    """The non-null branch of {"anyOf": [X, {"type": "null"}]}; anything else unchanged."""
    if isinstance(schema, dict) and set(schema) == {"anyOf"}:
        branches = [s for s in schema["anyOf"] if s != {"type": "null"}]
        if len(branches) == 1 and len(schema["anyOf"]) == 2:
            return branches[0]
    return schema


def _claude_schema(schema):
    """The contract schema rewritten without inner unions, optional keys or unsupported keywords."""
    if isinstance(schema, list):
        return [_claude_schema(s) for s in schema]
    if not isinstance(schema, dict):
        return schema
    schema = _without_null(schema)
    out = {k: _claude_schema(v) for k, v in schema.items() if k not in _DROPPED_KEYWORDS}
    props = out.get("properties")
    if out.get("type") == "object" and isinstance(props, dict):
        if set(props) == _VALUE_KEYS:                       # one value: every part required, nothing nullable
            value = props["value"]
            if "enum" in value:
                value = dict(value, enum=list(value["enum"]) + [""])
            props = dict(props, value=value)
        out["properties"] = props
        out["required"] = list(props)
    return out


def claude_reply_schema(schema):
    return wrap(_claude_schema(schema))


def _map_value(item, field):
    if not isinstance(item, dict):
        return item
    item = dict(item)
    if item.get("found") is False:
        item.update(value=None, as_printed=None, page=None, alternatives=[])
        return item
    value = item.get("value")
    if value == "":
        item["value"] = None
    elif field.choices and isinstance(value, str) and value not in field.choices:
        same = [c for c in field.choices if c.lower() == value.lower()]
        if len(same) == 1:
            item["value"] = same[0]
    if item.get("as_printed") == "":
        item["as_printed"] = None
    if item.get("page") == 0:
        item["page"] = None
    return item


def _map_object(obj, entries):
    if not isinstance(obj, dict):
        return obj
    out = dict(obj)
    for entry in entries:
        if entry.name not in out:
            continue
        item = out[entry.name]
        if isinstance(entry, ListField):
            out[entry.name] = [_map_object(row, entry.item_fields) for row in item] if isinstance(item, list) else item
        elif isinstance(entry, GroupField):
            group = _map_object(item, entry.item_fields)
            if isinstance(group, dict) and all(isinstance(v, dict) and v.get("found") is False
                                               for v in group.values()):
                group = None
            out[entry.name] = group
        elif isinstance(entry, Field):
            out[entry.name] = _map_value(item, entry)
    return out


def _map_line(line):
    """A statement line whose direction differs from the schema's only in capitalization takes its spelling."""
    direction = line.get("direction") if isinstance(line, dict) else None
    if isinstance(direction, str) and direction.lower() in DIRECTIONS:
        return dict(line, direction=direction.lower())
    return line


def map_reply(text):
    """Claude's reply mapped back to the contract shape (unwrapped), or the text unchanged if it is not the shape."""
    try:
        data = json.loads(text)
    except (ValueError, TypeError, RecursionError):
        return text
    if not (isinstance(data, dict) and set(data) == {WRAPPER_KEY} and isinstance(data[WRAPPER_KEY], dict)):
        return text
    document = data[WRAPPER_KEY]
    doc_type = document.get("type")
    if not isinstance(doc_type, str):
        return json.dumps(document)
    known = STATEMENT if doc_type == STATEMENT.code else DOCUMENT_TYPES.get(doc_type)
    if known is not None and isinstance(document.get("fields"), dict):
        document = dict(document, fields=_map_object(document["fields"], known.fields))
    if doc_type == LINES_CODE and isinstance(document.get("lines"), list):
        document = dict(document, lines=[_map_line(line) for line in document["lines"]])
    return json.dumps(document)                        # `other`, or a shape the validator will refuse


# --- The adapter ----------------------------------------------------------------------------------------------------

class ClaudeReader(ReaderProvider):
    """`key_source()` returns the API key text or None (an AiKeyStore bound to the company's Claude key entry)."""

    def __init__(self, model, key_source, *, transport=https_transport, base_url=BASE_URL, max_tokens=MAX_TOKENS):
        if model_id(model) is None:
            raise ValueError("A model id is letters, digits, dot, dash and underscore")
        if isinstance(max_tokens, bool) or not isinstance(max_tokens, int) or max_tokens < 1:
            raise ValueError("The output limit is a positive number of tokens")
        self._base_url = require_https(base_url)
        self._model = model_id(model)
        self._key_source = key_source
        self._transport = transport
        self._max_tokens = max_tokens

    def __repr__(self):
        return f"ClaudeReader(model={self._model!r})"

    def build_request(self, schema, file_bytes, mime_type, type_hint):
        """(url, body dict) for one document. Separate from the call so tests can check it against the docs."""
        text = None if type_hint is None else TYPE_HINT_TEXT.format(label=DOCUMENT_TYPES[type_hint].label.lower())
        return self._request(schema, file_bytes, mime_type, text)

    def _request(self, schema, file_bytes, mime_type, text):
        file_bytes = require_file(file_bytes)
        data = base64.b64encode(file_bytes).decode("ascii")
        if mime_type == "application/pdf":
            block = {"type": "document", "source": {"type": "base64", "media_type": mime_type, "data": data}}
        elif mime_type in IMAGE_TYPES:
            block = {"type": "image", "source": {"type": "base64", "media_type": mime_type, "data": data}}
        else:
            raise ProviderError(WRONG_KIND)
        content = [block]
        if text is not None:
            content.append({"type": "text", "text": text})
        body = {"model": self._model, "max_tokens": self._max_tokens, "system": READER_INSTRUCTIONS,
                "messages": [{"role": "user", "content": content}],
                "output_config": {"format": {"type": "json_schema", "schema": claude_reply_schema(schema)}}}
        return f"{self._base_url}/messages", body

    def read_document(self, schema, file_bytes, mime_type, type_hint):
        return self._send(*self.build_request(schema, file_bytes, mime_type, type_hint))

    def read_statement_part(self, schema, file_bytes, mime_type, pages):
        return self._send(*self._request(schema, file_bytes, mime_type, statement_text(pages)))

    def _send(self, url, body):
        status, raw = self._transport("POST", url, self._headers(), json.dumps(body).encode("utf-8"),
                                      TIMEOUT_SECONDS)
        if status != 200:
            raise status_error(status)
        return self._parse_reply(raw)

    def _headers(self):
        key = self._key_source()
        if not key:
            raise ProviderError(NO_KEY)
        return {"Authorization": f"Bearer {key}", "anthropic-version": ANTHROPIC_VERSION,
                "content-type": "application/json"}

    @staticmethod
    def _parse_reply(raw):
        data = load_json(raw)
        if not isinstance(data, dict):
            raise ProviderError(NO_REPLY)
        stop = data.get("stop_reason")
        if stop == "max_tokens":
            raise CutOffError(TOO_LONG, *_tokens(data))
        if stop == "refusal":
            raise ProviderError(DECLINED)
        if stop != "end_turn":
            raise ProviderError(NO_REPLY)
        blocks = data.get("content") if isinstance(data.get("content"), list) else []
        text = "".join(b["text"] for b in blocks
                       if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str))
        if not text:
            raise ProviderError(NO_REPLY)
        return ProviderReply(map_reply(text), *_tokens(data))

    # --- models and the key test ---------------------------------------------------------------------------------

    def list_models(self):
        """Model ids from the provider's own list (never hard-coded), leaving out any the list says cannot read a
        PDF, an image or reply by schema."""
        names, after = [], None
        for _ in range(20):                            # at most 20 pages of 1000
            url = f"{self._base_url}/models?limit=1000" + (f"&after_id={safe_token(after)}" if after else "")
            status, raw = self._transport("GET", url, self._headers(), None, TIMEOUT_SECONDS)
            if status != 200:
                raise status_error(status)
            data = load_json(raw)
            if not isinstance(data, dict):
                raise ProviderError(NO_REPLY)
            for model in data.get("data") or []:
                if isinstance(model, dict) and model_id(model.get("id")) and _can_read(model):
                    names.append(model["id"])
            after = data.get("last_id")
            if not data.get("has_more") or not after:
                break
        return names

    def test_key(self):
        """'Connected', 'Invalid key' or 'Offline', and whether the chosen model is listed. Sends no company data."""
        try:
            models = self.list_models()
        except ProviderError as error:
            return ("Invalid key" if str(error) in (KEY_REFUSED, NO_KEY) else "Offline"), False
        return "Connected", self._model in models


def _tokens(data):
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    tokens_in = (count(usage.get("input_tokens")) + count(usage.get("cache_creation_input_tokens"))
                 + count(usage.get("cache_read_input_tokens")))
    return tokens_in, count(usage.get("output_tokens"))


def _can_read(model):
    capabilities = model.get("capabilities")
    if not isinstance(capabilities, dict):
        return True                                    # the list does not say; the model is offered
    for name in ("pdf_input", "image_input", "structured_outputs"):
        support = capabilities.get(name)
        if isinstance(support, dict) and support.get("supported") is False:
            return False
    return True
