"""Hand-run smoke test for the assistant chat (build prompt 19, Part D). NOT part of the test suite. The owner runs it;
with an API provider or an agent on this computer it makes real chat rounds against a MADE-UP company only:

    python -m tools.ai_chat_smoke --test-data-only --fake-company --provider claude --model claude-haiku-5-5
    python -m tools.ai_chat_smoke --test-data-only --fake-company --provider gemini --question "Which bills are due?"
    python -m tools.ai_chat_smoke --test-data-only --fake-company --provider claude-code-local --records-off
    python -m tools.ai_chat_smoke --test-data-only --fake-company --provider claude_code_local "What bills are due?"
    python -m tools.ai_chat_smoke --test-data-only --fake-company --provider gemini --jobs J-1001 "Open bills?"

* --fake-company is required: the chat reads only the small made-up company in the stand-ins
  (modules/ai/menu_ports.demo_ports: Acme Lumber, Ridge Electric, jobs J-1001 and J-1002, a few bills, invoices, a
  PO and bank lines; two rows carry a made-up tax ID and bank number to show they never leave). No database is
  opened or written, and no real company data exists here to send.
* --test-data-only is required, as for the reader smoke tool.
* --provider as the reader smoke tool: gemini (default), claude, openai, claude-code-local, codex-local (either
  spelling: claude_code_local and codex_local work too). An API
  provider uses its key stored in Windows Credential Manager under --secret-ref (typed at a hidden prompt the first
  time, or with --set-key; never printed). An agent on this computer uses the person's own sign-in and no key; it is
  detected first and nothing is sent when it is not found or not signed in. Codex prints its warning first.
* --model: the read model (default: the provider's read model). --price-in / --price-out: cents per million tokens
  (default: the seed price row).
* --question: one question (repeat for several, asked in one chat, so follow-ups see earlier answers), or the
  question as the plain last argument (asked after any --question). Without either, three sample questions.
* --records-off: "Let the assistant read company records" off, to see 5.3 items refused.
* --jobs J-1001: the made-up person is limited to these jobs (job scope 'Assigned'), to see job scope at work.

The made-up person holds the books' read codes (ap.view, ar.view, po.view, ledger.view, period.view, project.view,
report.financial, report.job_cost, ai.use). With no database, every permission read the chat makes through the gate
(authorize, is_allowed and granting_roles, which job scope uses) is replaced, for this tool only and only while it
runs, by a stand-in for that person (MadeUpPerson) that still applies the assistant's allowed list (AGENT_ALLOWED)
and the job scope of --jobs, with the real refusal sentences; the real authz is what the app and tests/ai use. The gate's other checks run as in the app: assistant on, provider, paid plan, price
and the company cap. It prints each look-up (item and whether it was refused), any card with its values and
buttons (nothing is clicked), the answer or the refusal, the rounds and tokens, and the estimated cost.
"""
import argparse
import getpass
import sys
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules import platform_support  # noqa: E402
from modules.ai import cards, gate  # noqa: E402
from modules.ai.ai_key import AiKeyStore  # noqa: E402
from modules.ai.chat import Chat  # noqa: E402
from modules.ai.codex_agent import still_on_details  # noqa: E402
from modules.ai.local_agent import ThisComputer  # noqa: E402
from modules.ai.menu_ports import demo_ports  # noqa: E402
from modules.ai.ports import (FOUND_SIGNED_IN, LOCAL_PROVIDERS, MODEL_CHOICES, AiPorts, AiSettings,  # noqa: E402
                              InMemoryPrices, InMemorySettings, InMemoryUsage, Price, choose_provider)
from modules.ai.providers import CODEX_WARNING, DISPLAY_NAMES, PROVIDERS, key_ref, reader_for  # noqa: E402
from modules.services.authz import AGENT, NO_PROJECT, PROJECT, ROLE, denial_message  # noqa: E402
from modules.services.context import ServiceContext  # noqa: E402
from modules.services.errors import PermissionDeniedError  # noqa: E402
from modules.services.permissions import AGENT_ALLOWED, PROJECT_SCOPED  # noqa: E402

HELD = frozenset({"ai.use", "playbook.view", "ap.view", "ar.view", "po.view", "ledger.view", "period.view", "project.view",
                  "report.financial", "report.job_cost"})
USER_ID, COMPANY_ID, JOBS, JOB_NUMBERS = 1, 1, (101, 102), ("J-1001", "J-1002")
NOW, TODAY = "2026-12-02T20:00:00+00:00", "2026-12-02"
SAMPLE_QUESTIONS = ("What do we owe Acme Lumber, and when is it due?",
                    "Which customer invoices are overdue?",
                    "How is job J-1001 doing against its budget?")
NOT_SIGNED_IN = "{name}: {status}. Nothing was sent."       # the display name says "on this computer"


class MadeUpPerson:
    """The made-up person's permissions, for this tool only, standing in for EVERY permission read the chat makes
    through the gate (build prompt 21): authorize, is_allowed and granting_roles (job scope, gate.assigned_jobs_only).
    It holds `held`; the assistant's allowed list applies to the Agent origin as in the real authorize; and with
    `assigned` (project ids) its job scope is 'Assigned', so project-scoped codes need one of those jobs. The
    sentences are the real ones (authz.denial_message). It reads no database."""

    def __init__(self, held=HELD, assigned=None):
        self.held, self.assigned = frozenset(held), None if assigned is None else frozenset(assigned)

    def _reason(self, context, permission, project_id):
        if context.origin == "Agent" and permission not in AGENT_ALLOWED:
            return AGENT
        if permission not in self.held:
            return ROLE
        if self.assigned is not None and permission in PROJECT_SCOPED:
            if project_id is None:
                return NO_PROJECT
            if project_id not in self.assigned:
                return PROJECT
        return None

    def authorize(self, context, permission, project_id=None, *, record_type=None, record_id=None):
        reason = self._reason(context, permission, project_id)
        if reason is not None:
            raise PermissionDeniedError(denial_message(context.origin, permission, reason))

    def is_allowed(self, context, permission, project_id=None):
        return self._reason(context, permission, project_id) is None

    def granting_roles(self, context, permission):
        return ("MADE_UP",) if permission in self.held else ()


SEAM = ("authorize", "is_allowed", "granting_roles")     # the gate's names for authz: the only way in from the chat


@contextmanager
def standing_in(person):
    """The made-up person in place of authz at the gate's seam for the length of the block, then put back."""
    real = {name: getattr(gate, name) for name in SEAM}
    for name in SEAM:
        setattr(gate, name, getattr(person, name))
    try:
        yield person
    finally:
        for name, value in real.items():
            setattr(gate, name, value)


def made_up_authorize(context, permission, project_id=None, **_):
    """The made-up person with every job (kept for the tests and readers of prompt 19)."""
    MadeUpPerson().authorize(context, permission, project_id)


def made_up_is_allowed(context, permission, project_id=None):
    return MadeUpPerson().is_allowed(context, permission, project_id)


def _arguments(argv):
    parser = argparse.ArgumentParser(description="Ask the assistant chat about a MADE-UP company (hand-run only).")
    parser.add_argument("--test-data-only", action="store_true", help="required: made-up data only")
    parser.add_argument("--fake-company", action="store_true", help="required: chat with the made-up company")
    parser.add_argument("--provider", choices=sorted(PROVIDERS), default="gemini",
                        type=lambda name: name.replace("-", "_"))
    parser.add_argument("--model", help="the model id (default: the provider's read model)")
    parser.add_argument("--secret-ref", default="smoke-test")
    parser.add_argument("--set-key", action="store_true", help="type a new key at a hidden prompt")
    parser.add_argument("--price-in", type=int, help="cents per million input tokens")
    parser.add_argument("--price-out", type=int, help="cents per million output tokens")
    parser.add_argument("--question", action="append", help="a question (repeat for several)")
    parser.add_argument("question_text", nargs="?", metavar="QUESTION", help="a question, as the last argument")
    parser.add_argument("--records-off", action="store_true", help="the records switch off")
    parser.add_argument("--jobs", help="limit the made-up person to these jobs, e.g. J-1001 (job scope 'Assigned')")
    return parser.parse_args(argv)


def _assigned(args):
    """The project ids of --jobs in the made-up company, or None for every job; an unknown job number is refused."""
    if not args.jobs:
        return None
    numbers = [n.strip().upper() for n in args.jobs.split(",") if n.strip()]
    known = dict(zip(JOB_NUMBERS, JOBS))
    if not numbers or any(n not in known for n in numbers):
        return False
    return {known[n] for n in numbers}


def _key_store(args):
    store = AiKeyStore(platform_support.CREDENTIALS, key_ref(args.provider, args.secret_ref))
    if args.set_key or not store.has_key():
        key = getpass.getpass(f"{DISPLAY_NAMES[args.provider]} key (hidden; stored in Windows Credential Manager "
                              "for this user): ")
        print(f"Saved. The key ends in {store.set(key)}.")
    return store


def _computer():
    """This computer's agents (looked up at call time, so tests can replace it)."""
    return ThisComputer()


def _settings(args, model, context, computer):
    """The made-up company's AI settings: assistant on, paid plan confirmed, the chosen provider and model."""
    base = AiSettings(assistant_on=True, paid_plan_confirmed=True, read_company_records=not args.records_off)
    if args.provider != "codex_local":
        return replace(choose_provider(base, args.provider), model=model)
    detection = computer.detection(args.provider)
    print(CODEX_WARNING)
    print(still_on_details(detection.still_on or ("unknown",)))
    print("Running this tool counts as ticking \"I understand\" for this made-up company only.")
    ticked = choose_provider(base, args.provider, accepted_by=context.user_id, accepted_at=context.now,
                             still_on_seen=detection.still_on, version_seen=detection.version,
                             path_seen=detection.path)
    return replace(ticked, model=model)


def _prices(args, model):
    if args.price_in is not None and args.price_out is not None:
        return InMemoryPrices({(args.provider, model): Price(args.price_in, args.price_out)})
    return InMemoryPrices.seeded()


def _show(result):
    for name, envelope in result.calls:
        if envelope["ok"]:
            rows = envelope["result"]["rows"]
            print(f"  Look-up {name}: {len(rows)} row(s)" + (f", {envelope['result']['note']}"
                                                              if envelope["result"].get("note") else "") + ".")
        else:
            print(f"  Look-up {name}: refused: {envelope['error']['message']}")
    for card in result.cards:
        print(f"  Card: {card.label} (nothing is clicked here).")
        for name, value, source in card.shown:
            print(f"    {name}: {value} ({source})")
        print(f"    Buttons: {', '.join(card.buttons)}")
    print(f"Answer: {result.answer}" if result.answer else f"Not answered: {result.refusal}")
    tokens_in = sum(r.input_tokens for r in result.rows)
    tokens_out = sum(r.output_tokens for r in result.rows)
    cost = sum(r.cost_millicents for r in result.rows)
    print(f"  Rounds: {len(result.rows)}. Tokens: {tokens_in} in, {tokens_out} out. "
          f"Estimated cost: {cost / 1000:.3f} cents.")


def main(argv=None):
    args = _arguments(sys.argv[1:] if argv is None else argv)
    if not args.test_data_only or not args.fake_company:
        print("Refused: add --test-data-only and --fake-company; the chat reads only the made-up company. "
              "Nothing was sent.")
        return 2
    assigned = _assigned(args)
    if assigned is False:
        print(f"--jobs takes job numbers of the made-up company ({', '.join(JOB_NUMBERS)}). Nothing was sent.")
        return 2
    model = args.model or MODEL_CHOICES[args.provider][0]
    context = ServiceContext(user_id=USER_ID, company_id=COMPANY_ID, origin="Agent",
                             company_db_path="made-up-company.db", master_db_path="made-up-master.db",
                             now=NOW, today=TODAY)
    local = args.provider in LOCAL_PROVIDERS
    computer = _computer() if local else None
    if local and computer.status(args.provider) != FOUND_SIGNED_IN:
        print(NOT_SIGNED_IN.format(name=DISPLAY_NAMES[args.provider], status=computer.status(args.provider)))
        return 2
    store = None if local else _key_store(args)
    settings = _settings(args, model, context, computer)
    ai_ports = AiPorts(settings=InMemorySettings({COMPANY_ID: settings}), usage=InMemoryUsage(),
                       prices=_prices(args, model), key=store, local_agents=computer)
    options = {"local_agents": computer} if args.provider == "codex_local" else {}
    reader = reader_for(args.provider, model, store, **options)
    questions = list(args.question or []) + ([args.question_text] if args.question_text else [])
    with standing_in(MadeUpPerson(assigned=assigned)):
        chat = Chat(context, ai_ports, demo_ports(JOBS), reader, card_services=cards.InMemoryCardServices())
        for question in questions or SAMPLE_QUESTIONS:
            print(f"Question: {question}")
            _show(chat.ask(question))
    return 0


if __name__ == "__main__":
    sys.exit(main())
