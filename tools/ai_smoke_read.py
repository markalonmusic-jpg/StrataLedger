"""Hand-run smoke test for the AI reader (build prompt 2, B7). NOT part of the test suite; makes a real, paid call.

The owner runs it by hand with MADE-UP documents only:

    python -m tools.ai_smoke_read --test-data-only --model <model id> made_up_bill.pdf
    python -m tools.ai_smoke_read --test-data-only --list-models
    python -m tools.ai_smoke_read --test-data-only --provider claude --model <model id> made_up_bill.pdf

    python -m tools.ai_smoke_read --test-data-only --provider openai --model <id> --fallback-model <id> bill.pdf

* --provider gemini (the default), claude or openai (build prompt 10), for every option below. Each provider has its
  own stored key ("<secret-ref>.gemini", "<secret-ref>.claude", "<secret-ref>.openai"), so typing one provider's key
  never replaces another's.
* --fallback-model names the same provider's stronger model: a bill, ticket or vendor form whose read is refused (the
  validator refused it, or the provider or model refused) is read ONCE more with it, as the app does (build prompt 10,
  Part C). It prints "Model: <id>." for the model that made the read; --price-in and --price-out price the --model
  calls, and --fallback-price-in and --fallback-price-out the fallback model's calls (build prompt 12, Part C).
  Without those two, the fallback calls use the seed row for that model; with neither, "fallback calls not priced"
  is printed instead of a cost. --batch ends with the read model's cost and the fallback model's cost on separate
  lines, and their total. Statements do not fall back.
* --provider claude-code-local (build prompt 11) reads through the Claude Code installed on this computer, with the
  person's own sign-in and every tool off (modules/ai/local_agent.py); no key is used, stored or asked for.
      python -m tools.ai_smoke_read --test-data-only --provider claude-code-local --detect
      python -m tools.ai_smoke_read --test-data-only --provider claude-code-local --model <id> made_up_bill.pdf
      python -m tools.ai_smoke_read --test-data-only --provider claude-code-local --model <id> --batch <in> --out <out>
  --detect prints "Found, signed in", "Found, not signed in" or "Not found", and the version, from Claude Code's own
  version and status commands (no model call). A single file or --batch first checks the same and stops before any
  read when Claude Code is not found or not signed in. --list-models, --probe-schema, --show-schema, --categorize,
  --set-key and --delete-key are not available for it. --cc-json-schema (build prompt 14, opt-in) sends the reply
  schema through Claude Code's own --json-schema, with every tool still off; without it the reply is plain JSON.
* A reply that is not JSON prints why by its shape only, never its text (empty, text before the JSON, text after it,
  wrapped in a code fence, cut off, more than one JSON object, no JSON object), on the "Detail:" line and in the
  batch summary's "first reason".
* --provider codex-local (build prompt 13) reads through the Codex installed on this computer (on the PATH or inside
  the ChatGPT VS Code extension), with the person's own sign-in, locked down as far as it goes
  (modules/ai/codex_agent.py). The same three uses as claude-code-local; --detect also prints the tools still on
  after every lock. Codex can still read files on this computer: see the warning in modules/ai/providers.py.

* The key is typed at a hidden prompt (nothing echoed) the first time, or with --set-key, and stored in Windows
  Credential Manager for this Windows user under the --secret-ref name (default "smoke-test"). --delete-key removes it.
* It sends the one file named on the command line, inline, to the model named with --model (no model is built in).
* It prints the checked fields (tax ID masked), the "All match / N to check" label with reasons, the token counts and,
  when --price-in and --price-out are given (cents per million tokens, from Google's current price page), the cost.
* --categorize "RAW BANK DESCRIPTION" prints the cleaned merchant; with --test-data-only, a stored key and --model it
  also asks the model for its category (the name and the category list only). It prints whether the knowledge step
  answered, whether a search ran, and the category. Only with --search, and only on Claude, does a merchant the model
  did not know get one web search for the cleaned name (build prompt 9). It never asks for a key.
* --batch <folder> --out <folder> reads every .pdf, .png and .jpg in the folder, the type taken from the file name's
  first word (bill, ticket, intake or w9, statement), and writes one result file per document and summary.csv (with
  the model that made each read). For
  statements, --account-last4-map "card=9031,default=4417" gives the last 4 digits by a word in the file name. It
  stops before the first file when no key is stored; it never asks for one.
* --probe-schema sends, for --provider and --type, one tiny made-up text (no document) per candidate reply schema,
  largest first, and prints "accepted" or the provider's refusal for each (schema_forms.py).
* Wave 1 readers (build prompt 25): --type lien_waiver, insurance_certificate, sub_pay_application or
  vendor_statement, one file or --batch (file names starting waiver, coi, payapp, vstmt). The document's own checks
  run against today (a certificate's expiry). --fake-books adds the book comparisons against the made-up books the
  batch 2 expected sheets describe (modules/ai/wave1_ports.demo_books, picked by the file's name): it prints the
  "Check this" list, the draft card it would offer (nothing is saved) or, for a vendor statement, the comparison lists.
      python -m tools.ai_smoke_read --test-data-only --provider claude --model <id> --type lien_waiver --fake-books
          waiver_01_conditional_progress.pdf
      python -m tools.ai_smoke_read --test-data-only --provider claude --model <id> --batch <in> --out <out> --fake-books
* It refuses to send anything unless --test-data-only is given: a reminder that real company documents must not be
  used until the assistant is set up in the app with the data-sharing warning and a paid plan.

The app's gate (company switch, paid plan, caps, authorize) is not used here: this tool has no company context.
It writes no file and no database, and prints no key.

When the provider answers 4xx, this tool (never the app) prints the error type and message from the reply, with the stored
key taken out. Headers and the request are never printed. --show-schema prints the JSON schema the chosen provider would
be sent for --type; it needs no file or key and sends nothing.
"""
import argparse
import contextlib
import csv
import getpass
import io
import json
import re
import sys
import unicodedata
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules import platform_support  # noqa: E402
from modules.ai import fields, https, statement_fields  # noqa: E402
from modules.ai.ai_key import AiKeyStore  # noqa: E402
from modules.ai.banklines import UNKNOWN, clean_merchant, local_kind  # noqa: E402
from modules.ai.gemini import SCHEMA_STYLES  # noqa: E402
from modules.ai.https import MAX_FILE_BYTES  # noqa: E402
from modules.ai.providers import DISPLAY_NAMES, PROVIDERS, key_ref, reader_for  # noqa: E402
from modules.ai import codex_agent, local_agent  # noqa: E402
from modules.ai.ports import FOUND_SIGNED_IN, LOCAL_PROVIDERS, NOT_FOUND  # noqa: E402
from modules.ai.ports import (SEARCH_PRICE_DEFAULTS, InMemoryPrices, Price, cost_millicents,  # noqa: E402
                              estimate_millicents)
from modules.ai.provider import ProviderError  # noqa: E402
from modules.ai.read_file import is_refused  # noqa: E402
from modules.ai.reader import read_document, summary_for  # noqa: E402
from modules.ai.schema_forms import FORMS, FORM_TYPES, form_reply_schema  # noqa: E402
from modules.ai.serialize import to_fields_json  # noqa: E402
from modules.ai.statement import read_statement  # noqa: E402
from modules.ai.statement_checks import money  # noqa: E402
from modules.ai import wave1  # noqa: E402
from modules.ai.wave1_ports import demo_books  # noqa: E402

MIME_TYPES = {".pdf": "application/pdf", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
              ".webp": "image/webp", ".gif": "image/gif"}
TYPES = ("vendor_bill", "delivery_ticket", "vendor_intake", "bank_statement") + fields.WAVE1_CODES
FAKE_BOOKS_ONLY = "--fake-books is for --type lien_waiver, insurance_certificate, sub_pay_application or " \
                  "vendor_statement. Nothing was sent."


def _today():
    """This computer's date (a tool may read the clock; the package never does)."""
    return date.today().isoformat()
MAX_ERROR_BODY = 64 * 1024
MAX_ERROR_TEXT = 2_000
KEY_REMOVED = "[key removed]"
NOT_FOR_LOCAL = "Not available for {name} (it uses the person's own sign-in and no key). Nothing was sent."
LOCAL_NAMES = {"claude_code_local": "Claude Code", "codex_local": "Codex"}


def _detect(provider):
    """This computer's answer for an agent on it (looked up at call time, so tests can replace it)."""
    return codex_agent.detect() if provider == "codex_local" else local_agent.detect()


def _local_ready(args):
    """An agent on this computer: True when found and signed in; otherwise prints why (nothing is sent)."""
    found = _detect(args.provider)
    if found.status == FOUND_SIGNED_IN:
        return True
    print(f"{LOCAL_NAMES[args.provider]} on this computer: {found.status}. Nothing was sent.")
    return False


def _arguments(argv):
    parser = argparse.ArgumentParser(description="Send ONE made-up document to the AI reader (hand-run only).")
    parser.add_argument("file", nargs="?", help="a made-up PDF or image")
    parser.add_argument("--test-data-only", action="store_true",
                        help="required: confirms the file is made up and holds no real company data")
    parser.add_argument("--provider", choices=sorted(PROVIDERS), default="gemini",
                        type=lambda name: name.replace("-", "_"),
                        help="claude-code-local or codex-local: the agent on this computer (build prompts 11, 13)")
    parser.add_argument("--detect", action="store_true",
                        help="claude-code-local or codex-local only: is it found and signed in (no model call)")
    parser.add_argument("--model", help="the model id to use (see --list-models)")
    parser.add_argument("--fallback-model",
                        help="the same provider's stronger model, tried once when a document read is refused")
    parser.add_argument("--cc-json-schema", action="store_true",
                        help="claude-code-local only: send the reply schema through Claude Code's --json-schema "
                             "(every tool still off; build prompt 14)")
    parser.add_argument("--type", choices=TYPES, help="the document type, as a drop place would suggest it")
    parser.add_argument("--account-last4", help="the chosen account's last 4 digits (bank_statement only)")
    parser.add_argument("--schema-style", choices=SCHEMA_STYLES, default="responseJsonSchema",
                        help="Gemini only")
    parser.add_argument("--secret-ref", default="smoke-test")
    parser.add_argument("--set-key", action="store_true", help="type a new key at a hidden prompt")
    parser.add_argument("--delete-key", action="store_true", help="remove the stored key and stop")
    parser.add_argument("--list-models", action="store_true", help="list models that can read documents")
    parser.add_argument("--show-schema", action="store_true",
                        help="print the JSON schema for --provider and --type; sends nothing")
    parser.add_argument("--price-in", type=int, help="cents per million input tokens")
    parser.add_argument("--price-out", type=int, help="cents per million output tokens")
    parser.add_argument("--fallback-price-in", type=int,
                        help="cents per million input tokens for the --fallback-model calls (else its seed row)")
    parser.add_argument("--fallback-price-out", type=int,
                        help="cents per million output tokens for the --fallback-model calls (else its seed row)")
    parser.add_argument("--date-order", choices=("MDY", "DMY"), default="MDY")
    parser.add_argument("--batch", metavar="FOLDER", help="read every made-up document in a folder")
    parser.add_argument("--out", metavar="FOLDER", help="where --batch writes its result files and summary.csv")
    parser.add_argument("--account-last4-map", metavar="MAP",
                        help='for --batch statements: "card=9031,default=4417" (a word in the file name = 4 digits)')
    parser.add_argument("--fake-books", action="store_true",
                        help="wave 1 types: compare with the made-up books of the batch 2 expected sheets")
    parser.add_argument("--probe-schema", action="store_true",
                        help="send each candidate reply schema for --type with a tiny made-up text; no document")
    parser.add_argument("--categorize", metavar="DESCRIPTION",
                        help="print the cleaned merchant of one bank description; with a stored key, --model and "
                             "--test-data-only, also its category")
    parser.add_argument("--search", action="store_true",
                        help="with --categorize: allow one web search when the model does not know the merchant "
                             "(Claude only; the app's switch, for this tool only)")
    return parser.parse_args(argv)


def _store(args):
    return AiKeyStore(platform_support.CREDENTIALS, key_ref(args.provider, args.secret_ref))


def _key_store(args):
    store = _store(args)
    if args.set_key or not store.has_key():
        key = getpass.getpass(f"{DISPLAY_NAMES[args.provider]} key (hidden; stored in Windows Credential Manager "
                              "for this user): ")
        print(f"Saved. The key ends in {store.set(key)}.")
    return store


def _reader(args, store, model):
    options = {"schema_style": args.schema_style} if args.provider == "gemini" else {}
    if args.provider == "claude_code_local" and args.cc_json_schema:
        options = {"json_schema": True}
    reader = reader_for(args.provider, model, store, **options)
    transport = getattr(reader, "_transport", None)
    if transport is not None:
        if transport is https.https_transport:          # the app's transport throws an error reply's body away
            transport = _body_keeping_transport
        reader._transport = _explaining(transport, store)
    return reader


def _body_keeping_transport(method, url, headers, body, timeout):
    """https.https_transport, except that a 4xx answer keeps its body. The same opener, so redirects stay refused."""
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with https._OPENER.open(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        with error:
            try:
                return error.code, error.read(MAX_ERROR_BODY) if 400 <= error.code < 500 else b""
            except OSError:
                return error.code, b""
    except TimeoutError:
        raise ProviderError(https.TIMED_OUT) from None
    except urllib.error.URLError as error:
        timed_out = isinstance(error.reason, TimeoutError) or "timed out" in str(error.reason).lower()
        raise ProviderError(https.TIMED_OUT if timed_out else https.OFFLINE) from None
    except (OSError, ValueError):
        raise ProviderError(https.OFFLINE) from None


def _explaining(transport, store):
    def call(method, url, headers, body, timeout):
        status, raw = transport(method, url, headers, body, timeout)
        if 400 <= status < 500:
            for text in _error_lines(raw, store.get()):
                print(text)
        return status, raw
    return call


def _error_lines(raw, key):
    """The error's type and message only, from {"error": {"type" or "status", "message"}}; nothing else of the reply."""
    try:
        data = json.loads(raw)
    except (ValueError, TypeError, RecursionError):
        data = None
    if isinstance(data, list) and data:
        data = data[0]
    error = data.get("error") if isinstance(data, dict) else None
    if not isinstance(error, dict):
        return ["The provider's reply gave no error message."]
    kind = error.get("type") or error.get("status")
    return [f"Provider error {label}: {_printable(text, key)}"
            for label, text in (("type", kind), ("message", error.get("message"))) if isinstance(text, str)] \
        or ["The provider's reply gave no error message."]


def _printable(text, key):
    """The key removed first (again after cleaning, in case hidden characters split it), then cleaned and cut."""
    text = text.replace(key, KEY_REMOVED) if key else text
    text = "".join(ch if unicodedata.category(ch) not in ("Cc", "Cf", "Cs", "Co") else ("" if ch not in "\n\t" else " ")
                   for ch in text)
    text = text.replace(key, KEY_REMOVED) if key else text
    return text[:MAX_ERROR_TEXT].encode("ascii", "backslashreplace").decode("ascii")


def _schema_for(args):
    """The schema as the adapter itself builds it into the request (no key, no call)."""
    reader = reader_for(args.provider, "show-schema", lambda: None,
                        **({"schema_style": args.schema_style} if args.provider == "gemini" else {}))

    def sent(schema):
        _, body = reader.build_request(schema, b"nothing is sent", "application/pdf", None)
        if args.provider == "claude":
            return body["output_config"]["format"]["schema"]
        if args.provider == "openai":
            return body["text"]["format"]["schema"]
        config = body["generationConfig"]
        return config.get("responseJsonSchema") or config["responseFormat"]["text"]["schema"]
    if args.type == "bank_statement":                   # a statement is two requests
        return {"header_call": sent(statement_fields.header_schema()),
                "lines_call": sent(statement_fields.lines_schema())}
    return sent(fields.reply_schema(args.type))


def _worth_printing(detail, sentence):
    """A provider that refused did answer, so that detail is printed only when it truly did not."""
    return bool(detail) and (detail != "the provider did not answer"
                             or sentence in (https.TIMED_OUT, https.OFFLINE, https.NO_REPLY))


SUMMARY_COLUMNS = ("file", "type", "outcome", "label", "attempts", "calls", "model", "tokens in", "tokens out",
                   "first reason")


def _row(type_code, outcome, label="", attempts="", calls="", tokens=(0, 0), reason="", model=""):
    return {"type": type_code, "outcome": outcome, "label": label, "attempts": attempts, "calls": calls,
            "model": model, "tokens in": tokens[0], "tokens out": tokens[1], "first reason": reason}


def _statement(args, reader, data, mime_type, last4=None):
    """A statement takes several calls; each prints its tokens, so the cost of sending the whole file again shows.
    Returns (exit code, summary row)."""
    used = []

    def after_call(tokens_in, tokens_out, outcome):
        used.append((tokens_in, tokens_out))
        print(f"Call {len(used)}: {outcome}. Tokens: {tokens_in} in, {tokens_out} out.")
    result = read_statement(reader, data, mime_type, today=date.today().isoformat(), date_order=args.date_order,
                            account_last4=last4, after_call=after_call)
    tokens = (sum(t[0] for t in used), sum(t[1] for t in used))
    price = _read_price(args)
    for call in used:                                   # a statement is read model calls only (no fallback)
        _costs(args).add("read", estimate_millicents(price, *call))
    if price is not None:
        costs = [estimate_millicents(price, *call) for call in used]
        if None not in costs:
            print(f"Estimated cost: {sum(costs) / 1000:.3f} cents.")
    if not result.ok:
        print(f"Not read: {result.refusal}")
        if result.status is not None:
            print(f"HTTP status {result.status}.")
        if _worth_printing(result.detail, result.refusal):
            print(f"Detail: {result.detail}")
        return 1, _row("bank_statement", "not read", calls=result.calls, tokens=tokens, reason=result.refusal,
                       model=args.model)
    statement = result.statement
    for name, value in statement.header.items():
        print(f"{name}: {money(value.value) if isinstance(value.value, int) else value.value}")
    print(f"Lines: {len(statement.lines)}. Ties out: yes.")
    for reason in statement.reasons:
        print(f"  - {reason.message}")
    for line in statement.lines[:5]:
        print(f"{line.date} {line.direction} {money(line.amount_cents)} {line.description}")
    label = "All match" if not statement.reasons else f"{len(statement.reasons)} to check"
    return 0, _row("bank_statement", "read", label, calls=result.calls, tokens=tokens,
                   reason=statement.reasons[0].message if statement.reasons else "", model=args.model)


# --- Costs (build prompt 12, Part C) -----------------------------------------------------------------------------------

FALLBACK_NOT_PRICED = "fallback calls not priced"
READ_NOT_PRICED = "read calls not priced"


def _read_price(args):
    """The read model's price: --price-in and --price-out, or None (as before)."""
    return Price(args.price_in, args.price_out) if args.price_in is not None and args.price_out is not None else None


def _fallback_price(args):
    """The fallback model's price: --fallback-price-in and --fallback-price-out; without them the seed row for that
    model (the provider's API row for a local agent); None when neither."""
    if args.fallback_price_in is not None and args.fallback_price_out is not None:
        return Price(args.fallback_price_in, args.fallback_price_out)
    if args.fallback_model:
        return InMemoryPrices.seeded().get(args.provider, args.fallback_model)    # a local agent: its API's row
    return None


class Costs:
    """What one run's calls cost, by model: millicents, or None once a call had no price."""

    def __init__(self):
        self.read, self.fallback = 0, 0

    def add(self, which, millicents):
        current = getattr(self, which)
        setattr(self, which, None if current is None or millicents is None else current + millicents)


def _costs(args):
    if getattr(args, "costs", None) is None:
        args.costs = Costs()
    return args.costs


def _cost_lines(args):
    """The batch summary: the read model's cost and the fallback model's on separate lines, and their total."""
    costs = _costs(args)
    read = costs.read if _read_price(args) is not None else None
    fallback = costs.fallback if _fallback_price(args) is not None else None
    lines = [f"Read model {args.model}: " + (f"{read / 1000:.3f} cents." if read is not None else f"{READ_NOT_PRICED}.")]
    if args.fallback_model:
        lines.append(f"Fallback model {args.fallback_model}: "
                     + (f"{fallback / 1000:.3f} cents." if fallback is not None else f"{FALLBACK_NOT_PRICED}."))
    missing = [text for text, value in ((READ_NOT_PRICED, read), (FALLBACK_NOT_PRICED, fallback))
               if value is None and (text == READ_NOT_PRICED or args.fallback_model)]
    total = (read or 0) + (fallback or 0)
    lines.append(f"Total: {total / 1000:.3f} cents." if not missing else f"Total: not known ({', '.join(missing)}).")
    return lines


def _read_once(args, reader, data, mime_type, type_hint, which="read"):
    """One read (with its own validator retry); prints its attempts, tokens, cost when priced, and a failure.
    `which` is "read" (the --model calls) or "fallback" (the --fallback-model calls), each with its own price."""
    outcome = read_document(reader, data, mime_type, today=_today(), type_hint=type_hint,
                            date_order=args.date_order)
    print(f"Attempts: {outcome.attempts}. Tokens: {outcome.input_tokens} in, {outcome.output_tokens} out.")
    price = _read_price(args) if which == "read" else _fallback_price(args)
    cost = estimate_millicents(price, outcome.input_tokens, outcome.output_tokens)
    _costs(args).add(which, cost)
    if cost is not None:
        print(f"Estimated cost: {cost / 1000:.3f} cents.")
    elif which == "fallback":
        print(f"Estimated cost: {FALLBACK_NOT_PRICED}.")
    if not outcome.ok:
        failure = outcome.result
        print(f"Not read ({failure.kind}): {failure.message}")
        if failure.status is not None:
            print(f"HTTP status {failure.status}.")
            if failure.status == 400 and args.provider == "gemini":
                print("Try --schema-style responseFormat, or check the model id with --list-models.")
        if _worth_printing(failure.detail, failure.message):
            print(f"Detail: {failure.detail}")
    return outcome


def _document(args, reader, data, mime_type, type_hint, fallback=None, name=""):
    """One bill, ticket, vendor form or wave 1 document; a refused read is tried once on `fallback` (the
    --fallback-model reader). `name` is the file's name (it picks the made-up books for --fake-books).
    Returns (exit code, summary row)."""
    outcome = _read_once(args, reader, data, mime_type, type_hint)
    model, calls, tokens = args.model, outcome.attempts, (outcome.input_tokens, outcome.output_tokens)
    if fallback is not None and is_refused(outcome):
        print(f"Trying the fallback model {args.fallback_model}.")
        outcome = _read_once(args, fallback, data, mime_type, type_hint, which="fallback")
        model, calls = args.fallback_model, calls + outcome.attempts
        tokens = (tokens[0] + outcome.input_tokens, tokens[1] + outcome.output_tokens)
    print(f"Model: {model}.")
    if not outcome.ok:
        failure = outcome.result
        return 1, _row(type_hint or "", f"failed: {failure.kind}", attempts=outcome.attempts, calls=calls,
                       tokens=tokens, reason=failure.detail or failure.message, model=model)
    read = outcome.result
    review = None
    if read.doc_type in fields.WAVE1_CODES and getattr(args, "fake_books", False):
        print("Books: made up (--fake-books).")
        review = _wave1_review(read, name)
        summary = review.summary
    else:
        summary = summary_for(read, today=_today())
    print(f"Type: {read.doc_type}. {summary.label}")
    for reason in summary.reasons:
        print(f"  - {reason}")
    if review is not None:
        _print_review(review)
    print(json.dumps(to_fields_json(read, include_tax_id=False, checks=summary.checks), indent=1))
    return 0, _row(read.doc_type, "read", summary.label, outcome.attempts, calls, tokens,
                   summary.reasons[0] if summary.reasons else "", model)


# --- Wave 1 with the made-up books (build prompt 25, Part C) ---------------------------------------------------------

def _wave1_review(read, name):
    """The book comparisons against the made-up books for this file. The person's pick is stood in for: a waiver's
    draw is the claimant's one unpaid draw (else its one draw); a pay application takes the vendor's one open
    subcontract, as the app does."""
    books = demo_books(Path(name).stem if name else "")
    draw = None
    if read.doc_type == "lien_waiver":
        vendor = books.match_vendor(read.fields["claimant_name"].value)
        if vendor is not None:
            mine = [d for d in books.draws if d.vendor_code == vendor.code]
            unpaid = [d for d in mine if not d.paid]
            pick = unpaid if unpaid else mine
            draw = pick[0].number if len(pick) == 1 else None
    return wave1.review(read, books, today=_today(), draw=draw, file_name=Path(name).name if name else "")


def _print_review(review):
    if review.card is not None:
        print(f"Draft card: {review.card.kind}" + (f", for {review.card.target}" if review.card.target else
                                                  ", nothing picked yet") + " (nothing is saved until the person clicks).")
    elif review.card_refusal:
        print(f"No draft card: {review.card_refusal}")
    if review.effect is not None:
        print(f"Clears the pay-run hold: {'yes' if review.effect.clears_pay_run_hold else 'no'}. "
              f"Final waiver requirement met: {'yes' if review.effect.final_waiver_met else 'no'}.")
    comparison = review.comparison
    if comparison is None:
        return

    def items(found, extra=""):
        return ", ".join(f"{i.reference or '(no reference)'} {money(i.amount) if i.amount is not None else ''}".strip()
                         for i in found) + extra if found else "none"
    print(f"On the statement, not in the books: {items(comparison.bills_missing, ' (Open in New bill)')}")
    print(f"Credits not applied: {items(comparison.credits_not_applied)}")
    print(f"Other items not in the books: {items(comparison.not_in_books_other)}")
    print("In the books, not on the statement: "
          + (", ".join(f"{b.number} {money(b.amount)}" for b in comparison.not_on_statement) or "none"))
    print("Amounts that differ: "
          + (", ".join(f"{i.reference} {money(abs(i.amount))} (books {money(b.amount)})"
                       for i, b in comparison.amounts_differ) or "none"))
    print("Payments the vendor hasn't recorded: "
          + (", ".join(f"{p.reference} {money(p.amount)}" for p in comparison.payments_not_recorded_by_vendor)
             or "none"))
    print(f"Finance charges (listed apart, never booked): {items(comparison.finance_charges)}")
    print("Nothing was created.")


# --- Batch mode (build prompt 7, item 7) -----------------------------------------------------------------------------

BATCH_TYPES = {"bill": "vendor_bill", "ticket": "delivery_ticket", "intake": "vendor_intake", "w9": "vendor_intake",
               "statement": "bank_statement", "waiver": "lien_waiver", "coi": "insurance_certificate",
               "payapp": "sub_pay_application", "vstmt": "vendor_statement"}
BATCH_SUFFIXES = (".pdf", ".png", ".jpg", ".jpeg")


def _last4_map(text):
    """{"card": "9031", "default": "4417"} from "card=9031,default=4417", or None when it is not that shape."""
    found = {}
    for part in (text or "").split(","):
        word, _, digits = part.strip().partition("=")
        if not re.fullmatch(r"[a-z0-9]+", word.strip().lower()) or not re.fullmatch(r"[0-9]{4}", digits.strip()):
            return None
        found[word.strip().lower()] = digits.strip()
    return found


def _batch_type(path):
    return BATCH_TYPES.get(re.split(r"[_\-\s.]+", path.stem.lower())[0])


def _last4_for(path, mapping):
    words = set(re.split(r"[_\-\s.]+", path.stem.lower()))
    named = [digits for word, digits in mapping.items() if word != "default" and word in words]
    return named[0] if named else mapping.get("default")


def _batch(args):
    folder, out = Path(args.batch), Path(args.out) if args.out else None
    if out is None or not folder.is_dir():
        print("Give --batch an existing folder and --out a folder for the results. Nothing was sent.")
        return 2
    if not args.model:
        print("Name --model. Nothing was sent.")
        return 2
    mapping = _last4_map(args.account_last4_map) if args.account_last4_map else {}
    if mapping is None:
        print('--account-last4-map is like "card=9031,default=4417". Nothing was sent.')
        return 2
    if args.provider in LOCAL_PROVIDERS:
        if not _local_ready(args):
            return 2
        store = None
    else:
        store = _store(args)
        if not store.has_key():
            print("No key is stored. Store one with --set-key first. Nothing was sent.")
            return 2
    files = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in BATCH_SUFFIXES)
    reader = _reader(args, store, args.model)
    fallback = _reader(args, store, args.fallback_model) if args.fallback_model else None
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for path in files:
        type_code = _batch_type(path)
        if type_code is None:
            row = _row("", "skipped", reason="The file name does not start with bill, ticket, intake, w9, statement, "
                                             "waiver, coi, payapp or vstmt.")
        else:
            row = _batch_one(args, reader, path, type_code, mapping, out, fallback)
        row["file"] = path.name
        rows.append(row)
        print(f"{path.name}: {row['outcome']}. {row['label']}".rstrip(". ") + ".")
    with open(out / "summary.csv", "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=SUMMARY_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    print(f"{len(rows)} files. Summary: {out / 'summary.csv'}")
    for line in _cost_lines(args):
        print(line)
    return 0


def _batch_one(args, reader, path, type_code, mapping, out, fallback=None):
    data = path.read_bytes()
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        if len(data) > MAX_FILE_BYTES:
            print("This file is over 25 MB. Nothing was sent.")
            row = _row(type_code, "skipped", reason="The file is over 25 MB.")
        elif type_code == "bank_statement":
            mime_type = MIME_TYPES[path.suffix.lower()]
            row = _statement(args, reader, data, mime_type, _last4_for(path, mapping))[1]
        else:
            row = _document(args, reader, data, MIME_TYPES[path.suffix.lower()], type_code, fallback, path.name)[1]
    (out / f"{path.stem}.txt").write_text(buffer.getvalue(), encoding="utf-8")
    return row


# --- The schema probe (build prompt 7, item 6) -----------------------------------------------------------------------

def _probe(args, store):
    if args.type not in FORM_TYPES or not args.model:
        print(f"Name --model and --type ({', '.join(FORM_TYPES)}). Nothing was sent.")
        return 2
    reader = _reader(args, store, args.model)
    for form in FORMS:
        print(f"Candidate {form}:")
        try:
            reader.probe_schema(form_reply_schema(args.type, form))
        except ProviderError as error:
            print(f"  refused: {error}" + (f" (HTTP status {error.status})" if error.status is not None else ""))
        else:
            print("  accepted")
    return 0


def _categorize(args):
    """The cleaned merchant; the category only with --test-data-only, a stored key and --model. Never asks for a key."""
    merchant = clean_merchant(args.categorize)
    if merchant is None:
        kind = local_kind(args.categorize)
        print(f"Merchant: none ({kind.replace('_', ' ') if kind else 'no name found'}; no look-up is made).")
        return 0
    print(f"Merchant: {merchant}")
    if not args.test_data_only or not args.model:
        return 0
    store = _store(args)
    if not store.has_key():
        return 0
    reader = _reader(args, store, args.model)
    try:
        category, tokens_in, tokens_out = reader.categorize_merchant(merchant)
    except ProviderError as error:
        print(f"Not looked up: {error}")
        if error.status is not None:
            print(f"HTTP status {error.status}.")
        return 1
    known = category != UNKNOWN
    print(f"Knowledge step: {'answered' if known else 'did not know'}. Tokens: {tokens_in} in, {tokens_out} out.")
    price = Price(args.price_in, args.price_out, SEARCH_PRICE_DEFAULTS.get(args.provider)) \
        if args.price_in is not None and args.price_out is not None else None
    cost = cost_millicents(price, tokens_in, tokens_out) if price else 0
    search = getattr(reader, "search_merchant", None)
    code = 0
    if known:
        print("Search: not needed.")
    elif not args.search:
        print("Search: not run (add --search to allow one).")
    elif not callable(search):
        print(f"Search: not run ({DISPLAY_NAMES[args.provider]} makes no search call).")
    else:
        try:
            category, tokens_in, tokens_out, searches = search(merchant)
        except ProviderError as error:
            print(f"Search: failed: {error}" + (f" (HTTP status {error.status})." if error.status is not None else ""))
            code = 1
        else:
            print(f"Search: ran ({searches} searches). Tokens: {tokens_in} in, {tokens_out} out.")
            cost += cost_millicents(price, tokens_in, tokens_out, web_searches=searches) if price else 0
    print(f"Category: {category}.")
    if price:
        print(f"Estimated cost: {cost / 1000:.3f} cents.")
    return code


def main(argv=None):
    args = _arguments(sys.argv[1:] if argv is None else argv)
    local = args.provider in LOCAL_PROVIDERS
    if local and (args.categorize is not None or args.show_schema or args.delete_key or args.set_key
                  or args.list_models or args.probe_schema):
        print(NOT_FOR_LOCAL.format(name=args.provider.replace("_", "-")))
        return 2
    if args.detect and not local:
        print("--detect is for --provider claude-code-local or codex-local. Nothing was sent.")
        return 2
    if args.cc_json_schema and args.provider != "claude_code_local":
        print("--cc-json-schema is for --provider claude-code-local. Nothing was sent.")
        return 2
    if args.categorize is not None:
        return _categorize(args)
    if args.show_schema:
        print(json.dumps(_schema_for(args), indent=1))
        return 0
    if args.delete_key:
        removed = _store(args).delete()
        print("Key removed." if removed else "No key was stored.")
        return 0
    if not args.test_data_only:
        print("Refused: add --test-data-only to confirm the document is made up. Nothing was sent.")
        return 2
    if args.fake_books and not args.batch and args.type not in fields.WAVE1_CODES:
        print(FAKE_BOOKS_ONLY)
        return 2
    last4 = args.account_last4
    if last4 is not None and not (len(last4) == 4 and last4.isascii() and last4.isdigit()):
        print("--account-last4 is 4 digits. Nothing was sent.")
        return 2
    if args.detect:
        found = _detect(args.provider)
        print(f"{LOCAL_NAMES[args.provider]} on this computer: {found.status}."
              + (f" Version {found.version}." if found.version else ""))
        if args.provider == "codex_local" and found.status != NOT_FOUND:
            print(codex_agent.still_on_details(found.still_on or ("unknown",)))
        return 0
    if args.batch:
        return _batch(args)
    if local and not _local_ready(args):
        return 2
    store = None if local else _key_store(args)
    if args.probe_schema:
        return _probe(args, store)
    if args.list_models:
        try:
            for name in _reader(args, store, "listing").list_models():
                print(name)
        except ProviderError as error:
            print(f"Could not list models: {error}")
            if error.status is not None:
                print(f"HTTP status {error.status}.")
            return 1
        return 0
    if not args.file or not args.model:
        print("Name one file and --model. Nothing was sent.")
        return 2
    path = Path(args.file)
    mime_type = MIME_TYPES.get(path.suffix.lower())
    if mime_type is None or not path.is_file():
        print("Give a .pdf, .jpg, .png or .webp file that exists. Nothing was sent.")
        return 2
    data = path.read_bytes()
    if len(data) > MAX_FILE_BYTES:
        print("This file is over 25 MB. Nothing was sent.")
        return 2

    reader = _reader(args, store, args.model)
    if args.type == "bank_statement":
        return _statement(args, reader, data, mime_type, last4)[0]
    fallback = _reader(args, store, args.fallback_model) if args.fallback_model else None
    return _document(args, reader, data, mime_type, args.type, fallback, path.name)[0]


if __name__ == "__main__":
    sys.exit(main())
