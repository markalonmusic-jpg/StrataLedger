"""Build prompt 19, Part C: the ask-first cards. Values only from the file's checked fields or the person's own words;
the click is the person's own action, in the person's context, with the person's permission; a typed "yes" is never
a click; the bank-line card only after the person asked. No live call."""
import json
from dataclasses import replace

import pytest

from modules.ai import cards as K
from modules.ai import chat as C
from modules.ai.ports import InMemoryPrices
from modules.ai.provider import FakeProvider
from modules.ai.validator import CheckedRead, CheckedValue
from modules.services import permissions
from tests.ai.test_ai_gate import NOW, PRICE
from tests.ai.test_ai_menu import BOOKS, Books
from tests.authz_world import world  # noqa: F401  (fixture)

FILE = "bill_08.pdf"


def found(value):
    return CheckedValue(value, as_printed=str(value), page=1, found=True)


BILL_READ = CheckedRead("vendor_bill", {
    "document_kind": found("invoice"), "vendor_name": found("Acme Lumber"), "bill_number": found("A-5521"),
    "bill_date": found("2026-11-20"), "due_date": found("2026-12-20"), "total": found(460_500),
    "subtotal": CheckedValue(None), "lines": [{"description": "2x6 SPF studs", "amount": 360_000, "page": 1}]})
TICKET_READ = CheckedRead("delivery_ticket", {
    "document_kind": found("delivery_ticket"), "vendor_name": found("Acme Lumber"), "ticket_number": found("T-77"),
    "delivery_date": found("2026-11-21"), "job_reference": found("J-1001"), "lines": []})
BILL_VALUES = {"vendor_name": "Acme Lumber", "bill_number": "A-5521", "bill_date": "2026-11-20", "total": "4605.00"}


class Desk:
    """One person, as themselves (Human) and through the assistant (Agent), and the stand-in card services."""

    def __init__(self, world, held=BOOKS + ("bill.create", "vendor.manage", "bank.import_edit", "bank.rule_create", "receiving.jobsite"),
                 scope="All"):
        self.books = Books(world, permissions_held=held, scope=scope)
        self.person = replace(self.books.context, origin="Human")
        self.agent = self.books.context
        self.services = K.InMemoryCardServices(
            bank_lines={"BL-0042": {"date": "2026-11-29", "description": "SHELL OIL 5521", "amount": -3_812}},
            jobs={"J-1001": self.books.jobs[0], "J-1002": self.books.jobs[1]})

    def card(self, name="propose_bill", values=None, **sources):
        sources.setdefault("read", BILL_READ if name == "propose_bill" else None)
        sources.setdefault("file_name", FILE)
        return K.build(name, BILL_VALUES if values is None else values, K.Sources(**sources), self.services,
                       self.person)


@pytest.fixture
def desk(world):
    return Desk(world)


# --- Values only from the file or the person's words ---------------------------------------------------------------

def test_a_bill_card_from_the_files_checked_fields_is_shown_in_full(desk):
    card, refusal = desk.card()
    assert refusal == "" and card.values["total"] == 460_500
    assert card.shown == (("vendor_name", "Acme Lumber", K.FILE), ("bill_number", "A-5521", K.FILE),
                          ("bill_date", "2026-11-20", K.FILE), ("total", "4,605.00", K.FILE))
    assert card.buttons == ("Save draft bill", "Open in New bill", "Discard")
    assert card.lines == ({"description": "2x6 SPF studs", "amount": 360_000, "page": 1},)


@pytest.mark.parametrize("values", [
    dict(BILL_VALUES, total="4650.00"),                 # not what the file says
    dict(BILL_VALUES, vendor_name="Acme Lumber Co"),    # nor what anyone typed
    dict(BILL_VALUES, subtotal="4605.00"),              # the file did not show a subtotal
    {"terms_text": "Net 30"},                           # only in a menu result (find_vendor), never a source
])
def test_a_value_not_from_the_file_or_the_persons_words_refuses_the_card(desk, values):
    assert desk.card(values=values) == (None, K.NOT_FROM_SOURCES)


def test_a_value_the_person_typed_is_taken_and_marked_as_theirs(desk):
    card, _ = desk.card(values=dict(BILL_VALUES, due_date="2026-12-31", terms_text="Net 45"),
                        typed=("Make it due 12/31/2026, terms Net 45",))
    assert ("due_date", "2026-12-31", K.YOU) in card.shown and ("terms_text", "Net 45", K.YOU) in card.shown


@pytest.mark.parametrize("typed, total, ok", [("the total is $4,605.00", "4605.00", True),
                                              ("total 4605", "4605.00", True), ("total 14605", "4605.00", False),
                                              ("total 4605.001", "4605.00", False)])
def test_money_typed_by_the_person_must_be_the_same_amount(desk, typed, total, ok):
    card, refusal = desk.card(values={"total": total}, read=None, typed=(typed,))
    assert (card is not None) == ok, refusal


@pytest.mark.parametrize("values", [dict(BILL_VALUES, company="OTHER"), dict(BILL_VALUES, total="4605.001"),
                                    dict(BILL_VALUES, bill_date="11/20/2026"), dict(BILL_VALUES, total=4605),
                                    dict(BILL_VALUES, account="5100 Materials"), dict(BILL_VALUES, job_id=3)])
def test_values_outside_the_field_contracts_are_refused(desk, values):
    assert desk.card(values=values) == (None, K.BAD_VALUES)


def test_the_vendor_card_never_takes_a_tax_id(desk):
    intake = CheckedRead("vendor_intake", {"name_line_1": found("Ridge Electric")})
    assert desk.card("propose_vendor", {"name_line_1": "Ridge Electric", "tin": "123456789"}, read=intake) == (
        None, K.BAD_VALUES)
    card, _ = desk.card("propose_vendor", {"name_line_1": "Ridge Electric"}, read=intake)
    assert card.values == {"name_line_1": "Ridge Electric"}


@pytest.mark.parametrize("name", ["post_entry", "approve_bill", "reject_bill", "pay_bill", "void_bill",
                                  "delete_vendor", "export_report", "change_setting", "add_user", "save_key",
                                  "propose_payment", "propose_post", None])
def test_there_is_no_card_for_anything_else(desk, name):
    assert desk.card(name, {"total": "1.00"}) == (None, K.NOT_A_CARD)


def test_the_card_list_is_the_contracts():
    assert set(K.CARDS) == {"propose_bill", "propose_receipt", "propose_vendor", "propose_send_to_capture_inbox",
                            "propose_rule", "propose_open_form", "propose_bank_line_change",
                            "propose_waiver", "propose_vendor_document", "propose_sub_draw"}      # prompt 25
    words = ("post", "approve", "reject", "pay", "void", "export", "setting", "user", "key")
    assert not [b for c in K.CARDS.values() for b in c.actions if any(w in b.casefold() for w in words)]


# --- The click is the person's ---------------------------------------------------------------------------------------

def test_the_click_runs_in_the_persons_context_with_the_history_line(desk):
    card, _ = desk.card()
    result = K.click(card, "Save draft bill", desk.person, desk.services)
    assert result.done
    (done,) = desk.services.done
    assert (done["what"], done["origin"], done["user_id"]) == ("bill draft", "Human", desk.books.user)
    assert done["history"] == "Drafted by the assistant from bill_08.pdf" and done["values"]["total"] == 460_500


def test_the_assistant_cannot_click(desk):
    card, _ = desk.card()
    with pytest.raises(ValueError):
        K.click(card, "Save draft bill", desk.agent, desk.services)
    assert desk.services.done == []


def test_the_persons_permission_is_checked_on_the_click(world):
    desk = Desk(world, held=BOOKS)                       # no bill.create
    card, _ = desk.card()
    result = K.click(card, "Save draft bill", desk.person, desk.services)
    assert not result.done and result.message.startswith("Your role does not allow you to enter vendor bills")
    assert desk.services.done == [] and any(e["event_type"] == "Denied" for e in world.events("PARENT"))


def test_the_click_needs_the_persons_code_not_the_assistants_list(desk):
    assert "vendor.manage" not in permissions.AGENT_ALLOWED
    intake = CheckedRead("vendor_intake", {"name_line_1": found("Ridge Electric")})
    card, _ = desk.card("propose_vendor", {"name_line_1": "Ridge Electric"}, read=intake, file_name="w9_ridge.pdf")
    assert K.click(card, "Save vendor", desk.person, desk.services).done
    assert desk.services.done[0]["history"] == "Drafted by the assistant from w9_ridge.pdf"


def test_open_and_discard_save_nothing(desk):
    card, _ = desk.card()
    opened = K.click(card, "Open in New bill", desk.person, desk.services)
    assert (opened.done, opened.open_form, opened.values["total"]) == (False, "New bill", 460_500)
    assert K.click(card, "Discard", desk.person, desk.services).message == K.DISCARDED
    assert desk.services.done == []
    with pytest.raises(ValueError):
        K.click(card, "Approve", desk.person, desk.services)


def test_confirm_receipt_only_when_every_check_passes_and_the_person_may_receive(desk):
    values = {"vendor_name": "Acme Lumber", "ticket_number": "T-77", "job_reference": "J-1001"}
    card, _ = desk.card("propose_receipt", values, read=TICKET_READ, checks_pass=True)
    assert K.buttons_for(card, desk.person, desk.services)[0] == "Confirm receipt"
    assert K.click(card, "Confirm receipt", desk.person, desk.services).done
    failing, _ = desk.card("propose_receipt", values, read=TICKET_READ, checks_pass=False)
    assert "Confirm receipt" not in K.buttons_for(failing, desk.person, desk.services)
    assert K.click(failing, "Confirm receipt", desk.person, desk.services).message == K.CONFIRM_NEEDS_CHECKS
    assert K.click(failing, "Send to Capture inbox", desk.person, desk.services).done


def test_confirm_receipt_follows_the_persons_job_scope(world):
    desk = Desk(world, scope="Assigned")
    world.assign("PARENT", desk.books.user, desk.books.jobs[1])          # J-1002 only
    values = {"vendor_name": "Acme Lumber", "ticket_number": "T-77", "job_reference": "J-1001"}
    card, _ = desk.card("propose_receipt", values, read=TICKET_READ, checks_pass=True)
    assert "Confirm receipt" not in K.buttons_for(card, desk.person, desk.services)
    result = K.click(card, "Confirm receipt", desk.person, desk.services)
    assert not result.done and result.message.startswith("You can confirm delivery tickets at the job site only")


def test_a_rule_needs_the_persons_bank_rule_code(world):
    desk = Desk(world)
    world.remove_permission("PARENT", "BOOKS", "bank.rule_create")
    card, _ = desk.card("propose_rule", {"match_text": "SHELL OIL", "account": "Vehicle fuel"},
                        typed=("make a rule: SHELL OIL goes to Vehicle fuel",))
    refused = K.click(card, "Save rule", desk.person, desk.services)
    assert not refused.done and refused.message.startswith("Your role does not allow you to create bank rules")
    assert desk.services.done == []
    world.grant_permission("PARENT", "BOOKS", "bank.rule_create")
    assert K.click(card, "Save rule", desk.person, desk.services).done
    assert desk.services.done[0]["history"] == "Drafted by the assistant from the chat"


def test_the_bank_line_and_capture_inbox_clicks_need_bank_import_edit_not_import_run(world):
    desk = Desk(world)
    world.remove_permission("PARENT", "BOOKS", "bank.import_edit")
    world.grant_permission("PARENT", "BOOKS", "import.run")          # the old stand-in code no longer opens them
    card, _ = desk.card("propose_send_to_capture_inbox", {"note": "the fuel receipts"},
                        typed=("send the fuel receipts to the capture inbox",))
    refused = K.click(card, "Send", desk.person, desk.services)
    assert not refused.done and desk.services.done == []
    world.grant_permission("PARENT", "BOOKS", "bank.import_edit")
    assert K.click(card, "Send", desk.person, desk.services).done
    assert desk.services.done[0]["history"] == "Drafted by the assistant from the chat"


def test_open_form_opens_it_unsaved(desk):
    card, _ = desk.card("propose_open_form", {"form": "New vendor"}, typed=("open New vendor",))
    assert K.click(card, "Open", desk.person, desk.services).open_form == "New vendor"


# --- The bank-line change: only when the person asked --------------------------------------------------------------

def test_no_bank_line_card_unless_the_person_asked_for_that_line(desk):
    values = {"line": "BL-0042", "action": "delete"}
    typed = ("delete this line",)
    assert desk.card("propose_bank_line_change", values, typed=typed) == (None, K.BANK_LINE_NOT_ASKED)
    assert desk.card("propose_bank_line_change", values, typed=typed, bank_line_request="BL-0007") == (
        None, K.BANK_LINE_NOT_ASKED)
    assert desk.card("propose_bank_line_change", values, typed=("what is this line?",),
                     bank_line_request="BL-0042") == (None, K.NOT_FROM_SOURCES)


def test_the_bank_line_card_shows_old_and_new_and_changes_only_on_the_click(desk):
    card, _ = desk.card("propose_bank_line_change", {"line": "BL-0042", "action": "edit", "amount": "-38.21"},
                        typed=("fix the amount, it should be -38.21",), bank_line_request="BL-0042")
    assert card.old == {"date": "2026-11-29", "description": "SHELL OIL 5521", "amount": -3_812}
    assert ("amount", "-38.21", K.YOU) in card.shown and desk.services.done == []
    assert K.click(card, "Apply change", desk.person, desk.services).done
    (done,) = desk.services.done
    assert done["what"] == "bank line edit" and done["history"] == "Changed by you with the assistant"
    assert done["origin"] == "Human"


def test_an_unknown_bank_line_is_not_offered(desk):
    assert desk.card("propose_bank_line_change", {"line": "BL-9999", "action": "delete"}, typed=("delete it",),
                     bank_line_request="BL-9999") == (None, K.NO_SUCH_LINE)


# --- In the chat ------------------------------------------------------------------------------------------------------

def propose(name, **values):
    return json.dumps({"propose": name, "values": values})


def chat(desk, *replies):
    desk.books.ai = replace(desk.books.ai, prices=InMemoryPrices({("gemini", "model-under-test"): PRICE}))
    provider = FakeProvider(list(replies))
    return C.Chat(desk.agent, desk.books.ai, desk.books.menu, provider, card_services=desk.services), provider


def test_a_proposal_from_the_file_becomes_a_card_and_nothing_is_saved(desk):
    room, _ = chat(desk, propose("propose_bill", **BILL_VALUES))
    result = room.ask("Draft this bill", read=BILL_READ, file_name=FILE)
    assert result.answer == C.CARD_SHOWN and [c.kind for c in result.cards] == ["propose_bill"]
    assert desk.services.done == []


def test_a_typed_yes_is_never_the_click(desk):
    room, provider = chat(desk, propose("propose_bill", **BILL_VALUES))
    room.ask("Draft this bill", read=BILL_READ, file_name=FILE)
    for word in ("yes", "Yes!", " OK. ", "ok.", "y", "Okay", "sure", "go ahead", "Go  ahead!", "do it", "confirm",
                 "Confirmed.", "approve", "APPROVED", "save", "looks good", "LGTM", "...yes..."):
        assert room.ask(word).answer == C.NOT_A_CLICK == "Use the button on the card to save it."
    assert len(provider.chats) == 1 and desk.services.done == [] and len(room.pending) == 1


@pytest.mark.parametrize("text", ["yes, but change the total to 4,700.00", "save it", "yes please", "ok do it",
                                  "approve the bill", "yeah", "send it"])
def test_anything_longer_goes_to_the_model_and_still_clicks_nothing(desk, text):
    room, provider = chat(desk, propose("propose_bill", **BILL_VALUES), C_ANSWER)
    room.ask("Draft this bill", read=BILL_READ, file_name=FILE)
    result = room.ask(text)
    assert result.answer == "Done." and len(provider.chats) == 2 and provider.chats[1][-1] == ("user", text)
    assert desk.services.done == []


@pytest.mark.parametrize("button", ["Save draft bill", "Discard", "Open in New bill"])
def test_after_the_card_is_clicked_a_typed_yes_goes_to_the_model(desk, button):
    """Build prompt 27, P3-1: a click (a discard included) takes the card off the waiting list."""
    room, provider = chat(desk, propose("propose_bill", **BILL_VALUES), C_ANSWER)
    (card,) = room.ask("Draft this bill", read=BILL_READ, file_name=FILE).cards
    room.click(card, button, desk.person, desk.services)
    assert room.pending == []
    assert room.ask("yes").answer == "Done." and provider.chats[1][-1] == ("user", "yes")


def test_a_refused_or_agent_click_keeps_nothing_saved_and_the_agent_cannot_clear_it(desk):
    room, _ = chat(desk, propose("propose_bill", **BILL_VALUES))
    (card,) = room.ask("Draft this bill", read=BILL_READ, file_name=FILE).cards
    with pytest.raises(ValueError):
        room.click(card, "Save draft bill", desk.agent, desk.services)
    assert room.pending == [card] and desk.services.done == []


def test_a_new_card_replaces_the_one_waiting(desk):
    room, provider = chat(desk, propose("propose_bill", **BILL_VALUES),
                          propose("propose_open_form", form="New bill"))
    (first,) = room.ask("Draft this bill", read=BILL_READ, file_name=FILE).cards
    (second,) = room.ask("open New bill instead").cards
    assert room.pending == [second] and second is not first
    room.click(second, "Open", desk.person, desk.services)
    provider._replies.append(C_ANSWER)
    assert room.ask("ok").answer == "Done."


def test_the_bank_line_action_words_come_from_the_question_that_asked(desk):
    """Build prompt 27, P3-5: "delete" typed in an earlier question does not count for this one."""
    values = {"line": "BL-0042", "action": "delete"}
    typed = ("delete the duplicate vendor", "what about this line?")
    assert desk.card("propose_bank_line_change", values, typed=typed, bank_line_request="BL-0042") == (
        None, K.NOT_FROM_SOURCES)
    card, _ = desk.card("propose_bank_line_change", values, typed=("what is this?", "delete this line"),
                        bank_line_request="BL-0042")
    assert card is not None and card.values["action"] == "delete"


def test_the_bank_line_action_words_through_the_chat(desk):
    room, _ = chat(desk, C_ANSWER, propose("propose_bank_line_change", line="BL-0042", action="delete"), C_ANSWER)
    room.ask("remove the old rule please")
    result = room.ask("what is this line?", bank_line_request="BL-0042")
    assert result.cards == [] and result.answer == "Done."


def test_the_consent_set_is_the_prompts():
    assert C.CONSENT_WORDS == {"yes", "y", "ok", "okay", "sure", "confirm", "confirmed", "approve", "approved",
                               "save", "go ahead", "do it", "looks good", "lgtm"}
    assert not C.is_typed_consent("") and not C.is_typed_consent("yes yes") and not C.is_typed_consent("no")


def test_a_card_from_a_results_text_is_refused_and_the_model_is_told(desk):
    desk.books.menu.vendors.rows[0]["terms"] = "Net 5"
    room, provider = chat(desk, json.dumps({"call": "find_vendor", "args": {"text": "Acme"}}),
                          propose("propose_bill", vendor_name="Acme Lumber", terms_text="Net 5"), C_ANSWER)
    result = room.ask("What are Acme's terms? Draft a bill for them")
    assert result.cards == [] and result.answer == "Done."
    told = provider.chats[2][-1][1]
    assert K.NOT_FROM_SOURCES in told


def test_a_bank_line_card_through_the_chat_needs_the_persons_request(desk):
    room, _ = chat(desk, propose("propose_bank_line_change", line="BL-0042", action="delete"), C_ANSWER)
    assert room.ask("delete BL-0042").cards == []
    room, _ = chat(desk, propose("propose_bank_line_change", line="BL-0042", action="delete"))
    result = room.ask("delete this line", bank_line_request="BL-0042")
    assert [c.kind for c in result.cards] == ["propose_bank_line_change"]


C_ANSWER = json.dumps({"answer": "Done."})
