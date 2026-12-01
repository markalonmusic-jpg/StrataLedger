"""Hand-run smoke test for the AI reader (build prompt 2, B7). NOT part of the test suite; makes a real, paid call.

The owner runs it by hand with MADE-UP documents only:

    python -m tools.ai_smoke_read --test-data-only --model <model id> made_up_bill.pdf
    python -m tools.ai_smoke_read --test-data-only --list-models
    python -m tools.ai_smoke_read --test-data-only --provider claude --model <model id> made_up_bill.pdf

* --provider gemini (the default) or claude. Each provider has its own stored key ("<secret-ref>.gemini",
  "<secret-ref>.claude"), so typing a Claude key never replaces the Gemini one.

* The key is typed at a hidden prompt (nothing echoed) the first time, or with --set-key, and stored in Windows
  Credential Manager for this Windows user under the --secret-ref name (default "smoke-test"). --delete-key removes it.
* It sends the one file named on the command line, inline, to the model named with --model (no model is built in).
* It prints the checked fields (tax ID masked), the "All match / N to check" label with reasons, the token counts and,
  when --price-in and --price-out are given (cents per million tokens, from Google's current price page), the cost.
* It refuses to send anything unless --test-data-only is given: a reminder that real company documents must not be
  used until the assistant is set up in the app with the data-sharing warning and a paid plan.

The app's gate (company switch, paid plan, caps, authorize) is not used here: this tool has no company context.
It writes no file and no database, and prints no key.
"""
import argparse
import getpass
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules import platform_support  # noqa: E402
from modules.ai.ai_key import AiKeyStore  # noqa: E402
from modules.ai.gemini import SCHEMA_STYLES  # noqa: E402
from modules.ai.https import MAX_FILE_BYTES  # noqa: E402
from modules.ai.providers import DISPLAY_NAMES, PROVIDERS, key_ref, reader_for  # noqa: E402
from modules.ai.ports import Price, cost_millicents  # noqa: E402
from modules.ai.provider import ProviderError  # noqa: E402
from modules.ai.reader import read_document, summary_for  # noqa: E402
from modules.ai.serialize import to_fields_json  # noqa: E402
from modules.ai.statement import read_statement  # noqa: E402
from modules.ai.statement_checks import money  # noqa: E402

MIME_TYPES = {".pdf": "application/pdf", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
              ".webp": "image/webp", ".gif": "image/gif"}
TYPES = ("vendor_bill", "delivery_ticket", "vendor_intake", "bank_statement")


def _arguments(argv):
    parser = argparse.ArgumentParser(description="Send ONE made-up document to the AI reader (hand-run only).")
    parser.add_argument("file", nargs="?", help="a made-up PDF or image")
    parser.add_argument("--test-data-only", action="store_true",
                        help="required: confirms the file is made up and holds no real company data")
    parser.add_argument("--provider", choices=sorted(PROVIDERS), default="gemini")
    parser.add_argument("--model", help="the model id to use (see --list-models)")
    parser.add_argument("--type", choices=TYPES, help="the document type, as a drop place would suggest it")
    parser.add_argument("--account-last4", help="the chosen account's last 4 digits (bank_statement only)")
    parser.add_argument("--schema-style", choices=SCHEMA_STYLES, default="responseJsonSchema",
                        help="Gemini only")
    parser.add_argument("--secret-ref", default="smoke-test")
    parser.add_argument("--set-key", action="store_true", help="type a new key at a hidden prompt")
    parser.add_argument("--delete-key", action="store_true", help="remove the stored key and stop")
    parser.add_argument("--list-models", action="store_true", help="list models that can read documents")
    parser.add_argument("--price-in", type=int, help="cents per million input tokens")
    parser.add_argument("--price-out", type=int, help="cents per million output tokens")
    parser.add_argument("--date-order", choices=("MDY", "DMY"), default="MDY")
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
    return reader_for(args.provider, model, store, **options)


def _statement(args, reader, data, mime_type):
    """A statement takes several calls; each prints its tokens, so the cost of sending the whole file again shows."""
    used = []

    def after_call(tokens_in, tokens_out, outcome):
        used.append((tokens_in, tokens_out))
        print(f"Call {len(used)}: {outcome}. Tokens: {tokens_in} in, {tokens_out} out.")
    result = read_statement(reader, data, mime_type, today=date.today().isoformat(), date_order=args.date_order,
                            account_last4=args.account_last4, after_call=after_call)
    if args.price_in is not None and args.price_out is not None:
        cost = sum(cost_millicents(Price(args.price_in, args.price_out), *tokens) for tokens in used)
        print(f"Estimated cost: {cost / 1000:.3f} cents.")
    if not result.ok:
        print(f"Not read: {result.refusal}")
        if result.status is not None:
            print(f"HTTP status {result.status}.")
        if result.detail:
            print(f"Detail: {result.detail}")
        return 1
    statement = result.statement
    for name, value in statement.header.items():
        print(f"{name}: {money(value.value) if isinstance(value.value, int) else value.value}")
    print(f"Lines: {len(statement.lines)}. Ties out: yes.")
    for reason in statement.reasons:
        print(f"  - {reason.message}")
    for line in statement.lines[:5]:
        print(f"{line.date} {line.direction} {money(line.amount_cents)} {line.description}")
    return 0


def main(argv=None):
    args = _arguments(sys.argv[1:] if argv is None else argv)
    if args.delete_key:
        removed = _store(args).delete()
        print("Key removed." if removed else "No key was stored.")
        return 0
    if not args.test_data_only:
        print("Refused: add --test-data-only to confirm the document is made up. Nothing was sent.")
        return 2
    last4 = args.account_last4
    if last4 is not None and not (len(last4) == 4 and last4.isascii() and last4.isdigit()):
        print("--account-last4 is 4 digits. Nothing was sent.")
        return 2
    store = _key_store(args)
    if args.list_models:
        try:
            for name in _reader(args, store, "listing").list_models():
                print(name)
        except ProviderError as error:
            print(f"Could not list models: {error}")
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
        return _statement(args, reader, data, mime_type)
    outcome = read_document(reader, data, mime_type, today=date.today().isoformat(), type_hint=args.type,
                            date_order=args.date_order)
    print(f"Attempts: {outcome.attempts}. Tokens: {outcome.input_tokens} in, {outcome.output_tokens} out.")
    if args.price_in is not None and args.price_out is not None:
        cost = cost_millicents(Price(args.price_in, args.price_out), outcome.input_tokens, outcome.output_tokens)
        print(f"Estimated cost: {cost / 1000:.3f} cents.")
    if not outcome.ok:
        failure = outcome.result
        print(f"Not read ({failure.kind}): {failure.message}")
        if failure.status is not None:
            print(f"HTTP status {failure.status}.")
            if failure.status == 400:
                print("Try --schema-style responseFormat, or check the model id with --list-models.")
        if failure.detail:
            print(f"Detail: {failure.detail}")
        return 1
    read = outcome.result
    summary = summary_for(read)
    print(f"Type: {read.doc_type}. {summary.label}")
    for reason in summary.reasons:
        print(f"  - {reason}")
    print(json.dumps(to_fields_json(read, include_tax_id=False, checks=summary.checks), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
