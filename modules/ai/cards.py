"""Ask-first cards: the model proposes, the person clicks (build prompt 19, Part C; contract section 6; plan 20).

    build(name, values, sources, services) -> (Card, "") or (None, the sentence why not)
    buttons_for(card, person_context, services) -> the buttons to show this person
    click(card, button, person_context, services) -> ClickResult

The model can only PROPOSE. A card is one of the kinds below, with values that come only from the reader's checked
fields of the file just sent or from the person's own typed words, each checked against the same field contracts
(fields.py) the reader uses; anything else refuses the whole card (a value found only in a menu result, a value the
model made up, an unknown field, another company). The card shows every value in full, with where it came from.

The click is the person's own action. It runs only with the PERSON's context (origin Human; the assistant's Agent
context is refused), through the person's own permission for that document (create bill, receive, create vendor,
create rules, bank-import edit), never the assistant's allowed list, and then through the stand-in service
(CardServices; the real services come later). History says "Drafted by the assistant from <file>". A typed "yes" or
"ok" in the chat is never a click (chat.py). There is never a card to post, approve, reject, pay, void, delete
(except the bank-line change the person asked for), export, change a setting, manage users or keys, or act in
another company: those kinds do not exist here.

propose_bank_line_change (owner, 12/02 6:10 PM): only when the person asked to change that line (the app passes the
line the person asked about, `Sources.bank_line_request`); the card shows the old values (read by the app, never the
model's) and the new ones, or the line to delete; nothing changes until the person clicks.
"""
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

from modules.ai import gate
from modules.ai.fields import (DATE, DELIVERY_TICKET, ENUM, INSURANCE_CERTIFICATE, LIEN_WAIVER, MONEY, NUMBER,
                               SUB_PAY_APPLICATION, TEXT, VENDOR_BILL, VENDOR_INTAKE, Field)

NOT_A_CARD = ("The assistant can only offer a card to draft a bill, a receipt, a vendor, a rule, a Capture inbox "
              "draft, a lien waiver, a vendor document or a sub draw, to open a form, or to change a bank line you "
              "asked about.")
PICK_FIRST = "Pick the {what} first; nothing was saved."
BAD_VALUES = "The assistant's card had values this card does not take, so it was not shown."
NOT_FROM_SOURCES = ("The assistant's card had a value that is not from your file or your own words, so it was not "
                    "shown.")
NO_VALUES = "The assistant's card had nothing to fill in, so it was not shown."
BANK_LINE_NOT_ASKED = "The assistant can change a bank line only when you ask it to change that line."
NO_SUCH_LINE = "That bank line was not found."
CLICK_IS_THE_PERSONS = "A card click is the person's own action; the assistant's context cannot click."
CONFIRM_NEEDS_CHECKS = "Confirm receipt is available only when every check on the ticket passes."
RULES_NOT_ALLOWED = "Your role does not allow you to create rules; ask an Admin to add this to your role."
DISCARDED = "Nothing was saved."
FROM_CHAT = "the chat"

FILE, YOU = "your file", "your words"
_SAFE_NAME = re.compile(r"[^\w .,()&'-]")


def _pick(doc, *names):
    by_name = {f.name: f for f in doc.fields if isinstance(f, Field)}
    return tuple(by_name[n] for n in names)


@dataclass(frozen=True)
class Action:
    permission: str = ""     # the person's code checked on the click; "" for no service (open a form, discard)
    service: str = ""        # the CardServices method; "" for none
    opens: str = ""          # a form opened unsaved


@dataclass(frozen=True)
class CardType:
    name: str
    label: str
    fields: tuple
    actions: dict            # button -> Action, in the order shown
    read_type: str = ""      # the document type whose checked fields it may take
    required: tuple = ()
    rows: str = "lines"      # the read's list the card carries (a certificate's policies; build prompt 25)
    target: str = ""         # what the person or the app must pick before a save: "sub draw", "vendor", "subcontract"


DISCARD = Action()
RULES = "rules"              # no create-rules code exists yet (service map): the stand-in service decides
BANK_ACTIONS = ("edit", "delete")
ACTION_WORDS = {"edit": ("edit", "change", "fix", "correct", "update"), "delete": ("delete", "remove")}
FORMS = ("New bill", "New vendor", "Receive delivery", "New invoice", "New purchase order", "New journal entry")

CARDS = {card.name: card for card in (
    CardType("propose_bill", "Draft bill",
             _pick(VENDOR_BILL, "vendor_name", "bill_number", "bill_date", "due_date", "terms_text", "po_number",
                   "job_reference", "subtotal", "tax_amount", "freight_amount", "total"),
             {"Save draft bill": Action("bill.create", "save_draft_bill"), "Open in New bill": Action(opens="New bill"),
              "Discard": DISCARD}, read_type="vendor_bill"),
    CardType("propose_receipt", "Receipt",
             _pick(DELIVERY_TICKET, "vendor_name", "ticket_number", "delivery_date", "po_number", "job_reference",
                   "received_by_name"),
             {"Confirm receipt": Action("receiving.jobsite", "confirm_receipt"),
              "Open in Receive delivery": Action(opens="Receive delivery"),
              "Send to Capture inbox": Action("import.run", "send_to_capture_inbox"), "Discard": DISCARD},
             read_type="delivery_ticket"),
    CardType("propose_vendor", "New vendor",
             _pick(VENDOR_INTAKE, "name_line_1", "business_name", "tax_classification", "llc_tax_class", "address",
                   "city", "state", "postal_code", "contact_name", "email", "phone", "remit_to_address",
                   "requested_terms_text"),           # never the tax ID: the New vendor form takes it from the file
             {"Save vendor": Action("vendor.manage", "save_vendor"), "Open in New vendor": Action(opens="New vendor"),
              "Discard": DISCARD}, read_type="vendor_intake"),
    CardType("propose_send_to_capture_inbox", "Send to Capture inbox", (Field("note", TEXT, max_length=200),),
             {"Send": Action("import.run", "send_to_capture_inbox"), "Cancel": DISCARD}),
    CardType("propose_rule", "New rule",
             (Field("match_text", TEXT, max_length=100), Field("account", TEXT, max_length=100),
              Field("job", TEXT, max_length=40), Field("cost_code", TEXT, max_length=60)),
             {"Save rule": Action(RULES, "save_rule"), "Edit": Action(opens="Rules"), "Discard": DISCARD},
             required=("match_text", "account")),
    CardType("propose_open_form", "Open a form", (Field("form", ENUM, choices=FORMS),),
             {"Open": Action(opens="form")}, required=("form",)),
    CardType("propose_bank_line_change", "Change a bank line",
             (Field("line", TEXT, max_length=40), Field("action", ENUM, choices=BANK_ACTIONS),
              Field("date", DATE), Field("description", TEXT, max_length=200), Field("amount", MONEY)),
             {"Apply change": Action("import.run", "change_bank_line"), "Discard": DISCARD},
             required=("line", "action")),
    # Build prompt 25: the wave 1 readers' drafts (wave1.py). The save is the person's, through their own code: a sub
    # draw and its waiver are vendor bills (bill.create), a vendor's documents are the vendor's record (vendor.manage).
    CardType("propose_waiver", "Lien waiver",
             _pick(LIEN_WAIVER, "waiver_type", "claimant_name", "customer_name", "owner_name", "job_location",
                   "through_date", "payment_amount", "disputed_amount", "maker_of_check", "check_number",
                   "signed_date", "signer_name", "signer_title"),
             {"Save waiver to the draw": Action("bill.create", "save_waiver"),
              "Open in Sub draws and waivers": Action(opens="Sub draws and waivers"), "Discard": DISCARD},
             read_type="lien_waiver", target="sub draw"),
    CardType("propose_vendor_document", "Vendor documents",
             _pick(INSURANCE_CERTIFICATE, "document_kind", "insured_name", "certificate_holder", "additional_insured",
                   "waiver_of_subrogation", "license_number", "license_class", "license_state", "license_expiration",
                   "issue_date"),
             {"Save to the vendor's documents": Action("vendor.manage", "save_vendor_document"),
              "Open the vendor's documents": Action(opens="Vendor documents"), "Discard": DISCARD},
             read_type="insurance_certificate", rows="policies", target="vendor"),
    CardType("propose_sub_draw", "Sub draw",
             _pick(SUB_PAY_APPLICATION, "subcontractor_name", "application_number", "period_to", "contract_sum",
                   "change_orders_total", "contract_sum_to_date", "completed_and_stored_to_date", "retainage_percent",
                   "retainage_amount", "total_earned_less_retainage", "previous_certificates",
                   "current_payment_due"),
             {"Save draft sub draw": Action("bill.create", "save_sub_draw"),
              "Open in Sub draws and waivers": Action(opens="Sub draws and waivers"), "Discard": DISCARD},
             read_type="sub_pay_application", target="subcontract"),
)}


@dataclass(frozen=True)
class Sources:
    """Where a card's values may come from: the person's own typed messages this session, and the checked read of
    the file just sent (validator.CheckedRead) with its file name and whether every check passed. `bank_line_request`
    is the bank line the person asked the assistant to change (display number), passed by the app, never the model."""
    typed: tuple = ()
    read: object = None
    file_name: str = ""
    checks_pass: bool = False
    bank_line_request: str = ""


@dataclass
class Card:
    kind: str
    label: str
    values: dict              # field -> the checked value (money in cents)
    shown: tuple              # (field, the value as shown, "your file" or "your words"), every value in full
    buttons: tuple
    file_name: str = ""
    lines: tuple = ()         # a bill's or ticket's lines, from the read only
    old: dict = field(default_factory=dict)   # a bank line's values before the change, read by the app
    checks_pass: bool = False
    target: str = ""          # the record the app or the person picked (a draw, a vendor, a subcontract), never the model


@dataclass(frozen=True)
class ClickResult:
    done: bool
    message: str = ""
    record: object = None
    open_form: str = ""
    values: dict = field(default_factory=dict)


# --- Building a card ----------------------------------------------------------------------------------------------

def build(name, values, sources, services=None, context=None):
    card_type = CARDS.get(name) if isinstance(name, str) else None
    if card_type is None:
        return None, NOT_A_CARD
    specs = {f.name: f for f in card_type.fields}
    if not isinstance(values, dict) or set(values) - set(specs):
        return None, BAD_VALUES
    if card_type.name == "propose_bank_line_change":    # only the line the person asked about (owner 12/02 6:10 PM)
        asked = str(sources.bank_line_request or "").strip().casefold()
        line = values.get("line")
        if not asked or not isinstance(line, str) or line.strip().casefold() != asked:
            return None, BANK_LINE_NOT_ASKED
    checked, shown = {}, []
    for key, raw in values.items():
        if raw is None or raw == "":
            continue
        value = _value(raw, specs[key])
        if value is None:
            return None, BAD_VALUES
        source = _source(key, value, specs[key], card_type, sources)
        if source is None:
            return None, NOT_FROM_SOURCES
        checked[key] = value
        shown.append((key, _display(value, specs[key]), source))
    if not checked or any(r not in checked for r in card_type.required):
        return None, NO_VALUES
    card = Card(card_type.name, card_type.label, checked, tuple(shown), tuple(card_type.actions),
                file_name=_file_name(sources.file_name) if _from_read(card_type, sources) else "",
                checks_pass=bool(sources.checks_pass) and _from_read(card_type, sources))
    if _from_read(card_type, sources) and card_type.rows in sources.read.fields:
        card.lines = tuple(dict(line) for line in sources.read.fields[card_type.rows] or ())
    if card_type.name == "propose_bank_line_change":
        old = services.bank_line(context, checked["line"]) if services is not None else None
        if old is None:
            return None, NO_SUCH_LINE
        if checked["action"] == "edit" and not set(checked) - {"line", "action"}:
            return None, NO_VALUES
        card.old = dict(old)
    return card, ""


def _from_read(card_type, sources):
    return bool(card_type.read_type) and sources.read is not None and sources.read.doc_type == card_type.read_type


def _value(raw, spec):
    """The value under the field's contract, or None."""
    if spec.kind == TEXT:
        if not isinstance(raw, str):
            return None
        text = "".join(ch for ch in raw if unicodedata.category(ch)[0] != "C").strip()
        return text if text and len(text) <= spec.max_length else None
    if spec.kind == ENUM:
        return raw if raw in spec.choices else None
    if spec.kind == DATE:
        try:
            return date.fromisoformat(raw).isoformat() if isinstance(raw, str) and len(raw) == 10 else None
        except ValueError:
            return None
    if spec.kind == MONEY:
        number = _decimal(raw)
        return int(number * 100) if number is not None and number.as_tuple().exponent >= -2 else None
    if spec.kind == NUMBER:
        number = _decimal(raw)
        return str(number) if number is not None and number.as_tuple().exponent >= -4 else None
    return None


def _decimal(raw):
    if not isinstance(raw, str) or not re.fullmatch(r"-?[0-9]{1,13}(\.[0-9]{1,4})?", raw.strip()):
        return None
    try:
        return Decimal(raw.strip())
    except InvalidOperation:
        return None


def _source(key, value, spec, card_type, sources):
    """"your file" when the checked read has the same field with the same value, "your words" when the person typed
    it, else None. A bank-line card's line is the one the person asked about (checked first, in build), and its
    action must be in their words (edit: edit, change, fix, correct or update; delete: delete or remove) in the
    question that asked for the change, the last one typed, never an earlier question (build prompt 27, P3-5)."""
    if card_type.name == "propose_bank_line_change" and key in ("line", "action"):
        if key == "line":
            return YOU
        words = ACTION_WORDS[value]
        asking = sources.typed[-1] if sources.typed else ""
        typed = (asking if isinstance(asking, str) else "").casefold()
        return YOU if any(re.search(r"\b" + w + r"\b", typed) for w in words) else None
    if _from_read(card_type, sources):
        read = sources.read.fields.get(key)
        if read is not None and getattr(read, "found", False) and read.value == value:
            return FILE
    typed = " ".join(str(t) for t in sources.typed if isinstance(t, str))
    if _typed(value, spec, typed):
        return YOU
    return None


def _typed(value, spec, typed):
    folded = " ".join(typed.casefold().split())
    if spec.kind == MONEY:
        whole, cents = divmod(abs(value), 100)
        sign = "-" if value < 0 else ""
        forms = {f"{sign}{whole}.{cents:02d}", f"{sign}{whole:,}.{cents:02d}"}
        if cents == 0:
            forms |= {f"{sign}{whole}", f"{sign}{whole:,}"}
        return any(re.search(r"(?<![\d.,])" + re.escape(form) + r"(?![\d]|[.,]\d)", folded) for form in forms)
    if spec.kind == DATE:
        day = date.fromisoformat(value)
        forms = {value, f"{day.month}/{day.day}/{day.year}", f"{day.month:02d}/{day.day:02d}/{day.year}"}
        return any(re.search(r"(?<![\d/-])" + re.escape(form) + r"(?![\d/-])", folded) for form in forms)
    text = " ".join(str(value).casefold().split())
    return bool(text) and re.search(r"(?<!\w)" + re.escape(text) + r"(?!\w)", folded) is not None


def _display(value, spec):
    if spec.kind == MONEY:
        sign = "-" if value < 0 else ""
        return f"{sign}{abs(value) // 100:,}.{abs(value) % 100:02d}"
    return str(value)


def _file_name(name):
    """The file's name for the history line: plain characters only, short."""
    return _SAFE_NAME.sub("", str(name or ""))[:120].strip()


# --- What the person sees and clicks ----------------------------------------------------------------------------------

def buttons_for(card, context, services):
    """The card's buttons for this person. Confirm receipt shows only when every check on the ticket passes and the
    person may receive for that job (owner 8.2)."""
    shown = []
    for button in card.buttons:
        if button == "Confirm receipt":
            project = services.project_of(context, card.values.get("job_reference"))
            if not (card.checks_pass and gate.allowed(context, "receiving.jobsite", project)):
                continue
        shown.append(button)
    return tuple(shown)


def click(card, button, context, services):
    """The person's click, in the person's own context. Raises ValueError for the assistant's context or a button
    the card does not have; returns a ClickResult (a refusal carries the sentence the person sees)."""
    if context.origin != "Human":
        raise ValueError(CLICK_IS_THE_PERSONS)
    actions = CARDS[card.kind].actions
    if button not in actions or button not in card.buttons:
        raise ValueError("That button is not on this card")
    action = actions[button]
    if action.opens:
        form = card.values.get("form") if action.opens == "form" else action.opens
        return ClickResult(False, open_form=form, values=dict(card.values))
    if not action.service:
        return ClickResult(False, DISCARDED)
    needs = CARDS[card.kind].target
    if needs and not card.target:                  # a waiver needs its draw, a document its vendor, a draw its subcontract
        return ClickResult(False, PICK_FIRST.format(what=needs))
    project = None
    if button == "Confirm receipt":
        if not card.checks_pass:
            return ClickResult(False, CONFIRM_NEEDS_CHECKS)
        project = services.project_of(context, card.values.get("job_reference"))
    if action.permission == RULES:
        if not services.may_create_rules(context):
            return ClickResult(False, RULES_NOT_ALLOWED)
    else:
        refusal = gate.refusal_for(context, action.permission, project, record_type="ai_card")
        if refusal:
            return ClickResult(False, refusal)
    if card.kind == "propose_bank_line_change":
        history = "Changed by you with the assistant"
    else:
        history = f"Drafted by the assistant from {card.file_name or FROM_CHAT}"
    values = dict(card.values, target=card.target) if needs else dict(card.values)
    record = getattr(services, action.service)(context, values, card.lines, history)
    return ClickResult(True, record=record)


@dataclass
class InMemoryCardServices:
    """The services a click runs, as stand-ins (bill draft, receipt, Capture inbox draft, vendor, rule, bank-import
    edit). Each records who did what, in which context, with which history line. `rule_makers`: users who may create
    rules (no create-rules code exists yet). `bank_lines`: display number -> values. `jobs`: job -> project id."""
    rule_makers: set = field(default_factory=set)
    bank_lines: dict = field(default_factory=dict)
    jobs: dict = field(default_factory=dict)
    done: list = field(default_factory=list)

    def _do(self, what, context, values, lines, history):
        self.done.append({"what": what, "user_id": context.user_id, "origin": context.origin, "values": values,
                          "lines": lines, "history": history})
        return len(self.done)

    def save_draft_bill(self, context, values, lines, history):
        return self._do("bill draft", context, values, lines, history)

    def confirm_receipt(self, context, values, lines, history):
        return self._do("receipt", context, values, lines, history)

    def send_to_capture_inbox(self, context, values, lines, history):
        return self._do("capture inbox draft", context, values, lines, history)

    def save_vendor(self, context, values, lines, history):
        return self._do("vendor", context, values, lines, history)

    def save_rule(self, context, values, lines, history):
        return self._do("rule", context, values, lines, history)

    def change_bank_line(self, context, values, lines, history):
        return self._do("bank line " + values["action"], context, values, lines, history)

    def save_waiver(self, context, values, lines, history):
        return self._do("waiver", context, values, lines, history)

    def save_vendor_document(self, context, values, lines, history):
        return self._do("vendor document", context, values, lines, history)

    def save_sub_draw(self, context, values, lines, history):
        return self._do("sub draw draft", context, values, lines, history)

    def bank_line(self, context, number):
        for key, line in self.bank_lines.items():
            if key.casefold() == str(number).casefold():
                return line
        return None

    def project_of(self, context, job):
        return self.jobs.get(job) if job else None

    def may_create_rules(self, context):
        return context.user_id in self.rule_makers
