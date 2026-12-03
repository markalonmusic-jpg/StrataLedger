"""The Claude reader adapter (build prompt 4). It reaches the network only through modules/ai/https.py.

Same contract as GeminiReader: one Messages API call per document, the file inline (a PDF as a `document` block, an
image as an `image` block, base64), the reader's fixed instruction text as the system prompt, only the type hint and
the file in the user's turn, the reply by JSON schema (`output_config.format`). No tools, no web search or fetch, no
Files API storage, no prompt caching. The one exception is `search_merchant` (build prompt 8, Part D): a cleaned
merchant name only, with the web search tool, one search at most, when the merchant was not known. 60-second limit. Files over 25 MB are refused before any call (the Messages API
takes 128 MB; a 25 MB file is about 33.4 MB once base64-encoded). The model id is passed in, never written here.

Anthropic's pages read 2026-12-01 (Strata_Teams/ai_design/ai_build_plan_step2.md section 7):
    POST https://api.anthropic.com/v1/messages
    headers  Authorization: Bearer <key>, anthropic-version: 2026-10-21, content-type: application/json
    {"model": ..., "max_tokens": ..., "system": [<instructions>, <guide>],
     "messages": [{"role": "user", "content": [<document or image block>, {"type": "text", "text": <type hint>}]}],
     "output_config": {"format": {"type": "json_schema", "schema": {...}}}}
    reply: content[] text blocks hold the JSON; stop_reason end_turn / max_tokens / refusal / ...;
           usage.input_tokens, cache_creation_input_tokens, cache_read_input_tokens, output_tokens (thinking included)

The schema, adapted here only (fields.py and the validator are unchanged). Claude compiles it into a grammar and refuses one
that is too large (live test 2026-12-01), so a small one is sent: with a type hint only that type (no anyOf, no `other`);
every value is a string; no choice lists and no maxItems / minimum; each field keeps value, as_printed, page and found, all
required, and `alternatives` is not sent. A missing value is "", a missing page 0, the ready-mix group always present. What
the schema no longer says (the type code, the choices, true / false) is a second, fixed system block built from it.

The reply is mapped back before the validator sees it: found false clears the value, "" and page 0 become null, a group
with nothing found becomes null, "true" / "false" become a yes or no, and type `other` with nothing found gets the
empty fields the contract wants. A choice that differs only in capital letters is the shared validator's (build
prompt 8, A3), the same for every provider. Anything else is
passed on as it came, a repeated key included, and the validator, which checks every reply in full, refuses it.

A 400 saying the grammar is too large or the schema too complex is sent once more
without `output_config`, the schema as text in the system
prompt; that plain reply is taken when it holds exactly one JSON object (reply_text.one_object, build prompt 14). That happens at most once per call, and the reader then goes straight to the text form for the same
model and document type.

A reply cut at `max_tokens` is "This file is too long to read in one go." (no retry); a `refusal` has its own
sentence. Failures are ProviderError with a fixed sentence: no URL, header, key, file or reply text rides along.
"""
import base64
import json

from modules.ai.banklines import (CATEGORIES, LOOKUP_MAX_TOKENS, category_from_reply, category_or_unknown,
                                  lookup_schema, merchant_name)
from modules.ai.fields import DOCUMENT_TYPES, OTHER, YES_NO, Field, GroupField, ListField
from modules.ai.https import (DECLINED, KEY_REFUSED, NO_KEY, NO_REPLY, TIMEOUT_SECONDS, TOO_LONG, WRAPPER_KEY,
                              WRONG_KIND, count, grammar_too_large, load_json, model_id, require_file, require_https,
                              safe_token, status_error, https_transport, wrap)
from modules.ai.instructions import (CLAUDE_INSTRUCTIONS, CLAUDE_REPLY_TEXT, CLAUDE_SCHEMA_TEXT, LOOKUP_INSTRUCTIONS,
                                     LOOKUP_SEARCH_TEXT,
                                     PROBE_INSTRUCTIONS, PROBE_MAX_TOKENS, PROBE_TEXT, STATEMENT_TEXT_NOTE,
                                     TYPE_HINT_TEXT, statement_text)
from modules.ai.schema_forms import _once as _once_or_refuse, accepted_form, form_reply_schema, to_contract
from modules.ai.provider import CHAT_MAX_TOKENS, CutOffError, ProviderError, ProviderReply, ReaderProvider
from modules.ai.reply_text import one_object
from modules.ai.statement_fields import LINES_CODE, STATEMENT

BASE_URL = "https://api.anthropic.com/v1"
ANTHROPIC_VERSION = "2026-10-21"
MAX_TOKENS = 16000                # planning figure: thinking tokens count toward it on models that think
# The merchant search (build prompt 8, Part D): the basic web search tool (no dynamic filtering), one search at most.
WEB_SEARCH_TOOL = {"type": "web_search_20250305", "name": "web_search", "max_uses": 1}
SEARCH_MAX_TOKENS = 1024
IMAGE_TYPES = ("image/jpeg", "image/png", "image/gif", "image/webp")
_DROPPED_KEYWORDS = ("enum", "maxItems", "minimum", "maximum")
_VALUE_KEYS = {"value", "as_printed", "page", "found", "alternatives"}


# --- The schema sent to Claude, and the reply mapped back ---------------------------------------------------------

def _without_null(schema):
    """The non-null branch of {"anyOf": [X, {"type": "null"}]}; anything else unchanged."""
    if isinstance(schema, dict) and set(schema) == {"anyOf"}:
        branches = [s for s in schema["anyOf"] if s != {"type": "null"}]
        if len(branches) == 1 and len(schema["anyOf"]) == 2:
            return branches[0]
    return schema


def _code(branch):
    return branch["properties"]["type"]["enum"][0]


def _branches(schema):
    """The document types in the schema sent: one when there is a hint (its `other` branch is left out)."""
    branches = schema.get("anyOf", [schema])
    named = [b for b in branches if _code(b) != OTHER]
    return named if len(named) == 1 else branches


def _small(schema):
    """The contract schema without unions, choice lists, unsupported keywords, optional keys or alternatives."""
    if not isinstance(schema, dict):
        return schema
    schema = _without_null(schema)
    out = {k: _small(v) for k, v in schema.items() if k not in _DROPPED_KEYWORDS}
    if isinstance(schema.get("properties"), dict):
        props = {name: _small(part) for name, part in schema["properties"].items()}
        if _is_value_shape(props):
            props.pop("alternatives", None)
            props["value"] = {"type": "string"}
        out["properties"], out["required"] = props, list(props)
    return out


def _is_value_shape(props):
    """The per-value shape, or a smaller form of it (schema_forms: no page, no found)."""
    return "value" in props and "as_printed" in props and set(props) <= _VALUE_KEYS


def claude_reply_schema(schema):
    parts = [_small(b) for b in _branches(schema)]
    return wrap(parts[0] if len(parts) == 1 else {"anyOf": parts})


def _rules(schema, name=""):
    """A line for each choice list and yes/no value in one document type's schema."""
    schema = _without_null(schema)
    props = schema.get("properties", {})
    if _is_value_shape(props):
        return _rules(props["value"], name)
    if "enum" in schema:
        return [f"{name} is exactly one of: {', '.join(schema['enum'])}."]
    if schema.get("type") == "boolean":
        return [f"{name} is true or false, as text."]
    if schema.get("type") == "array":
        return _rules(schema["items"], name)
    return [line for key, part in props.items() for line in _rules(part, key)]


def reply_guide(schema):
    """The second system block: only fixed words and the contract's own names and choices."""
    lines = [CLAUDE_REPLY_TEXT]
    for branch in _branches(schema):
        rules = _rules(dict(branch, properties={k: v for k, v in branch["properties"].items() if k != "type"}))
        lines.append(" ".join([f"When type is {_code(branch)}:"] + rules) if rules else f"type may be {_code(branch)}.")
    return "\n".join(lines)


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
    elif field.kind == YES_NO and isinstance(value, str) and value.lower() in ("true", "false"):
        item["value"] = value.lower() == "true"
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
            out[entry.name] = [_map_row(row, entry) for row in item] if isinstance(item, list) else item
        elif isinstance(entry, GroupField):
            group = _map_object(item, entry.item_fields)
            if isinstance(group, dict) and all(isinstance(v, dict) and v.get("found") is False
                                               for v in group.values()):
                group = None
            out[entry.name] = group
        elif isinstance(entry, Field):
            out[entry.name] = _map_value(item, entry)
    return out


def _map_row(row, entry):
    """A compact line's page 0 means no page given (Claude's schema has no null); a per-value row maps as a value."""
    if not entry.compact:
        return _map_object(row, entry.item_fields)
    if isinstance(row, dict) and row.get("page") == 0:
        return dict(row, page=None)
    return row


def _nothing_found(item):
    """True for fields that hold no value at all."""
    if isinstance(item, dict):
        return item["found"] is False if "found" in item else all(_nothing_found(v) for v in item.values())
    return item == []


def _once(pairs):
    if len({key for key, _ in pairs}) != len(pairs):
        raise ValueError("a repeated key")             # passed on as it came; the validator refuses it
    return dict(pairs)


def map_reply(text):
    """Claude's reply mapped back to the contract shape (unwrapped), or the text unchanged if it is not the shape."""
    try:
        data = json.loads(text, object_pairs_hook=_once)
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
    if doc_type == OTHER and isinstance(document.get("fields"), dict) and _nothing_found(document["fields"]):
        document = dict(document, fields={})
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
        self._too_large = set()                        # (provider, model, document type) whose schema was refused

    def __repr__(self):
        return f"ClaudeReader(model={self._model!r})"

    def build_request(self, schema, file_bytes, mime_type, type_hint):
        """(url, body dict) for one document. Separate from the call so tests can check it against the docs."""
        text = None if type_hint is None else TYPE_HINT_TEXT.format(label=DOCUMENT_TYPES[type_hint].label.lower())
        return self._request(schema, file_bytes, mime_type, text)

    def _request(self, schema, file_bytes, mime_type, text, page_text=None):
        if page_text is not None:                      # a statement part's text, pulled out on this computer
            content = [{"type": "text", "text": STATEMENT_TEXT_NOTE}, {"type": "text", "text": page_text}]
        else:
            content = [_file_block(require_file(file_bytes), mime_type)]
        if text is not None:
            content.append({"type": "text", "text": text})
        body = {"model": self._model, "max_tokens": self._max_tokens,
                "system": [{"type": "text", "text": CLAUDE_INSTRUCTIONS}, {"type": "text", "text": reply_guide(schema)}],
                "messages": [{"role": "user", "content": content}],
                "output_config": {"format": {"type": "json_schema", "schema": claude_reply_schema(schema)}}}
        return f"{self._base_url}/messages", body

    def read_document(self, schema, file_bytes, mime_type, type_hint, retry_note=None):
        """The schema sent is the form the owner's probe found Claude accepts for this type (schema_forms), and the
        reply is mapped back to the contract shape; with none recorded, the contract schema itself."""
        form = accepted_form("claude", type_hint)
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
        """One tiny text-only call (no document) with `schema` as Claude would be sent it: True when accepted, else
        ProviderError with the status. For the smoke tool's --probe-schema only."""
        body = {"model": self._model, "max_tokens": PROBE_MAX_TOKENS,
                "system": [{"type": "text", "text": PROBE_INSTRUCTIONS}],
                "messages": [{"role": "user", "content": [{"type": "text", "text": PROBE_TEXT}]}],
                "output_config": {"format": {"type": "json_schema", "schema": claude_reply_schema(schema)}}}
        status, _ = self._post(f"{self._base_url}/messages", body)
        if status != 200:
            raise status_error(status)
        return True

    def build_lookup_request(self, name):
        """(url, body) for one merchant look-up (build prompt 6, B3): the fixed text, the category list as the reply's
        choices, and the cleaned name. No tools: no web search, no fetch."""
        body = {"model": self._model, "max_tokens": LOOKUP_MAX_TOKENS,
                "system": [{"type": "text", "text": LOOKUP_INSTRUCTIONS}],
                "messages": [{"role": "user", "content": [{"type": "text", "text": merchant_name(name)}]}],
                "output_config": {"format": {"type": "json_schema", "schema": lookup_schema()}}}
        return f"{self._base_url}/messages", body

    def categorize_merchant(self, name):
        """(category, tokens in, tokens out). A reply outside the list is `unknown`."""
        status, raw = self._post(*self.build_lookup_request(name))
        if status != 200:
            raise status_error(status)
        reply = self._parse_reply(raw)
        return category_from_reply(reply.text), reply.input_tokens, reply.output_tokens

    def build_chat_request(self, instructions, turns):
        """(url, body) for one chat round (build prompt 19, Part B): the fixed instruction and the turns, no tools
        and no schema; the reply is one plain JSON object, read by chat.parse_reply."""
        body = {"model": self._model, "max_tokens": CHAT_MAX_TOKENS,
                "system": [{"type": "text", "text": instructions}],
                "messages": [{"role": role, "content": [{"type": "text", "text": text}]} for role, text in turns]}
        return f"{self._base_url}/messages", body

    def chat_round(self, instructions, turns):
        status, raw = self._post(*self.build_chat_request(instructions, turns))
        if status != 200:
            raise status_error(status)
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
        return ProviderReply(one_object(text) or text, *_tokens(data))

    def build_search_request(self, name):
        """(url, body) for the one search call (build prompt 8, Part D): the same fixed instruction, the category list
        and the cleaned name, nothing else; the web search tool with max_uses 1. No reply schema: search results come
        with citations, which a JSON-schema reply refuses, so the reply is one word from the list."""
        text = LOOKUP_SEARCH_TEXT.format(categories=", ".join(CATEGORIES))
        body = {"model": self._model, "max_tokens": SEARCH_MAX_TOKENS,
                "system": [{"type": "text", "text": LOOKUP_INSTRUCTIONS}, {"type": "text", "text": text}],
                "messages": [{"role": "user", "content": [{"type": "text", "text": merchant_name(name)}]}],
                "tools": [dict(WEB_SEARCH_TOOL)]}
        return f"{self._base_url}/messages", body

    def search_merchant(self, name):
        """(category, tokens in, tokens out, searches made). Only the reply's last text, as one listed word, counts;
        anything else is `unknown`. A reply that did not finish (pause_turn, a cut) is a ProviderError."""
        status, raw = self._post(*self.build_search_request(name))
        if status != 200:
            raise status_error(status)
        data = load_json(raw)
        if not isinstance(data, dict) or data.get("stop_reason") != "end_turn":
            raise ProviderError(NO_REPLY)
        blocks = [b for b in data.get("content") or [] if isinstance(b, dict) and b.get("type") == "text"
                  and isinstance(b.get("text"), str)]
        word = blocks[-1]["text"].strip().strip(".").lower() if blocks else None
        usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
        server = usage.get("server_tool_use") if isinstance(usage.get("server_tool_use"), dict) else {}
        return (category_or_unknown(word), *_tokens(data), count(server.get("web_search_requests")))

    def _send(self, url, body, doc_type, form=None):
        key = ("claude", self._model, doc_type)        # doc_type is None for a read with no hint
        schema = json.dumps(body["output_config"]["format"]["schema"], separators=(",", ":"))
        as_text = dict(body, system=body["system"] + [{"type": "text", "text": CLAUDE_SCHEMA_TEXT + schema}])
        del as_text["output_config"]
        plain = key in self._too_large
        status, raw = self._post(url, as_text if plain else body)
        if not plain and status == 400 and grammar_too_large(raw):
            self._too_large.add(key)
            plain = True
            status, raw = self._post(url, as_text)     # the only retry of this kind
        if status != 200:
            raise status_error(status)
        return self._parse_reply(raw, form, plain=plain)

    def _post(self, url, body):
        return self._transport("POST", url, self._headers(), json.dumps(body).encode("utf-8"), TIMEOUT_SECONDS)

    def _headers(self):
        key = self._key_source()
        if not key:
            raise ProviderError(NO_KEY)
        return {"Authorization": f"Bearer {key}", "anthropic-version": ANTHROPIC_VERSION,
                "content-type": "application/json"}

    @staticmethod
    def _parse_reply(raw, form=None, plain=False):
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
        if plain:                                      # the plain-JSON fallback: one object taken (build prompt 14)
            text = one_object(text) or text
        return ProviderReply(map_reply(_in_contract_form(text, form)), *_tokens(data))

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


def _file_block(file_bytes, mime_type):
    data = base64.b64encode(file_bytes).decode("ascii")
    if mime_type == "application/pdf":
        return {"type": "document", "source": {"type": "base64", "media_type": mime_type, "data": data}}
    if mime_type in IMAGE_TYPES:
        return {"type": "image", "source": {"type": "base64", "media_type": mime_type, "data": data}}
    raise ProviderError(WRONG_KIND)


def _add_note(body, retry_note):
    """The retry's one fixed sentence (validator.RETRY_NOTES) as a last text block of the user's turn."""
    if retry_note:
        body["messages"][0]["content"].append({"type": "text", "text": retry_note})


def _in_contract_form(text, form):
    """A reply sent in a smaller form, as the contract shape (still wrapped); anything else unchanged."""
    if not form:
        return text
    try:
        data = json.loads(text, object_pairs_hook=_once_or_refuse)
    except (ValueError, TypeError, RecursionError):
        return text
    if isinstance(data, dict) and set(data) == {WRAPPER_KEY}:
        return json.dumps({WRAPPER_KEY: to_contract(data[WRAPPER_KEY], form)})
    return text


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
