"""Build prompt 28: the step 6 re-check fixes. A refused click leaves the card waiting; counts past twenty, with any
words before the noun, and in digits even when typed; a total missing a hidden amount is the total of the amounts
shown; internal keys never leave. No live call."""
import json
import re

import pytest

from modules.ai import chat as C
from modules.ai import figures as FIG
from modules.ai import menu as MENU
from modules.ai import menu_ports as MP
from modules.ai.provider import FakeProvider
from tests.ai.test_ai_cards import BILL_READ, BILL_VALUES, FILE, TICKET_READ, Desk, chat, propose
from tests.ai.test_ai_chat import BILLS, Room, answer, call
from tests.ai.test_ai_menu import BOOKS
from tests.authz_world import world  # noqa: F401  (fixture)

NOUNS = MENU.COUNTED_NOUNS


# --- 1. A refused click leaves the card waiting ------------------------------------------------------------------------

def test_a_click_refused_for_a_missing_permission_leaves_the_card_and_a_click_after_the_fix_clears_it(world):
    desk = Desk(world, held=BOOKS)                                        # no bill.create
    room, provider = chat(desk, propose("propose_bill", **BILL_VALUES), json.dumps({"answer": "Done."}))
    (card,) = room.ask("Draft this bill", read=BILL_READ, file_name=FILE).cards
    refused = room.click(card, "Save draft bill", desk.person, desk.services)
    assert not refused.done and refused.message and room.pending == [card] and desk.services.done == []
    assert room.ask("yes").answer == C.NOT_A_CLICK and len(provider.chats) == 1     # still waiting: never a click
    world.grant_permission("PARENT", "BOOKS", "bill.create")                          # the person fixes the cause
    assert room.click(card, "Save draft bill", desk.person, desk.services).done
    assert room.pending == [] and len(desk.services.done) == 1
    assert room.ask("yes").answer == "Done."                                          # now a normal message


def test_confirm_receipt_before_every_check_passes_leaves_the_card_then_another_button_clears_it(world):
    desk = Desk(world)
    values = {"vendor_name": "Acme Lumber", "ticket_number": "T-77", "job_reference": "J-1001"}
    room, _ = chat(desk, propose("propose_receipt", **values))
    (card,) = room.ask("Receive this ticket", read=TICKET_READ, file_name="t77.pdf", checks_pass=False).cards
    refused = room.click(card, "Confirm receipt", desk.person, desk.services)
    assert refused.message == "Confirm receipt is available only when every check on the ticket passes."
    assert room.pending == [card]
    assert room.click(card, "Send to Capture inbox", desk.person, desk.services).done and room.pending == []


def test_an_assistant_context_click_leaves_the_card(world):
    desk = Desk(world)
    room, _ = chat(desk, propose("propose_bill", **BILL_VALUES))
    (card,) = room.ask("Draft this bill", read=BILL_READ, file_name=FILE).cards
    with pytest.raises(ValueError):
        room.click(card, "Save draft bill", desk.agent, desk.services)
    assert room.pending == [card]


@pytest.mark.parametrize("button", ["Open in New bill", "Discard"])
def test_a_form_opened_or_a_discard_clears_the_card(world, button):
    desk = Desk(world, held=BOOKS)                                        # no permission is needed for these
    room, _ = chat(desk, propose("propose_bill", **BILL_VALUES))
    (card,) = room.ask("Draft this bill", read=BILL_READ, file_name=FILE).cards
    room.click(card, button, desk.person, desk.services)
    assert room.pending == []


# --- 2. Counts ----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text, value", [
    ("twenty-one bills", "21"), ("Thirty bills", "30"), ("forty two open bills", "42"), ("ninety-nine POs", "99"),
    ("fifty-five bank lines", "55"), ("a hundred invoices", "100"), ("twenty bills", "20"), ("a dozen POs", "12"),
])
def test_number_words_past_twenty(text, value):
    assert FIG.number_words_in(text, NOUNS) == [(text, value)]


def test_any_words_between_the_count_and_the_noun_on_one_line():
    assert FIG.number_words_in("three old overdue open bills", NOUNS) == [("three old overdue open bills", "3")]
    assert FIG.unsourced("You have three old overdue open bills.", "", today="2026-12-01", counts={"4"},
                         nouns=NOUNS) == ["three old overdue open bills"]
    assert FIG.number_words_in("three old\noverdue bills", NOUNS) == []                    # not on one line


@pytest.mark.parametrize("text, value", [("There are 3 open bills", "3"), ("3 bills", "3"),
                                         ("We have 12 old unpaid invoices", "12"), ("1,200 bank lines", "1200")])
def test_digit_counts(text, value):
    assert [v for _, v in FIG.digit_counts_in(text, NOUNS)] == [value]


@pytest.mark.parametrize("text", [
    "three of the bills are late", "3 of the bills are late", "one of them is late", "This one is the largest bill.",
    "1. VCH-1048 bill\n2. VCH-1049 bill", "1) bills\n2) bills", "three people asked", "3 people asked", "4605.00 on the bill",
    "$980 bill", "J-1001 bills", "Bills due 12/20 bills", "68% of bills",
])
def test_what_is_not_a_count(text):
    assert FIG.number_words_in(text, NOUNS) == [] and FIG.digit_counts_in(text, NOUNS) == []


def test_a_typed_digit_count_is_still_checked_against_the_count(world):
    """The person typed "3"; there are 4 open bills; "There are 3 open bills" goes back once."""
    r = Room(world, BILLS, answer("There are 3 open bills."), answer("There are 4 open bills."))
    result = r.chat.ask("Do we have 3 open bills?")
    assert result.calls[0][1]["result"]["count"]["all"] == 4
    assert result.answer == "There are 4 open bills." and r.provider.chats[2][-1] == ("user", C.FIGURE_NOTE)


def test_a_typed_figure_still_sources_an_amount(world):
    r = Room(world, BILLS, answer("None of them is over 777.00."))
    assert r.chat.ask("Any bill over $777?").answer == "None of them is over 777.00."


def test_a_word_count_past_twenty_is_checked_through_the_chat(world):
    r = Room(world, call("list_open_bills", vendor="Acme Lumber"), answer("There are sixty-one open bills."),
             answer("There are sixty-two open bills."), extra_bills=61)
    assert r.chat.ask("How many open Acme bills?").answer == "There are sixty-two open bills."


# --- 3. The total of the amounts shown ------------------------------------------------------------------------------------

def hidden_part_room(world, *replies):
    r = Room(world, *replies, scope="Assigned")
    r.books.world.assign("PARENT", r.books.user, r.books.jobs[0])
    row = next(x for x in r.books.menu.open_bills.rows if x["voucher_number"] == "VCH-1050")
    row["_jobs"] = [{k: v for k, v in part.items() if k != "open_amount"} for part in row["_jobs"]]
    return r


def test_the_envelope_labels_the_total_of_the_amounts_shown(world):
    r = hidden_part_room(world)
    result = r.books.run("list_open_bills", {})["result"]
    assert result["totals"] == {"amount": "5005.00", "open_amount": "4605.00"}
    assert result["total_labels"] == {"open_amount": "Total of the amounts shown"} == {
        "open_amount": MENU.TOTAL_SHOWN}
    assert result["amounts_note"] == MENU.AMOUNTS_NOTE


def test_no_label_when_nothing_is_hidden(world):
    r = Room(world, scope="Assigned")
    r.books.world.assign("PARENT", r.books.user, r.books.jobs[0])
    assert "total_labels" not in r.books.run("list_open_bills", {})["result"]


NOTE = "Your jobs only: J-1001."


def test_calling_it_the_total_is_sent_back_once_and_the_label_passes(world):
    r = hidden_part_room(world, BILLS, answer(f"{NOTE} The total open is 4,605.00."),
                         answer(f"{NOTE} The total of the amounts shown is 4,605.00 open."))
    result = r.chat.ask("What is open on my jobs?")
    assert result.answer == f"{NOTE} The total of the amounts shown is 4,605.00 open."
    assert r.provider.chats[2][-1] == ("user", C.TOTAL_SHOWN_NOTE)
    assert C.TOTAL_SHOWN_NOTE == "Call that figure the total of the amounts shown, not the total."


def test_twice_called_the_total_shows_the_table_with_the_label(world):
    r = hidden_part_room(world, BILLS, answer(f"{NOTE} Total open: 4605.00."), answer(f"{NOTE} Total: 4605.00."))
    lines = r.chat.ask("What is open on my jobs?").answer.splitlines()
    assert lines[0] == C.TABLE_SENTENCE
    at = lines.index("list_open_bills:")
    assert lines[at + 1:at + 4] == ["Your jobs only: J-1001", MENU.AMOUNTS_NOTE,
                                    "Totals: amount 5005.00, open_amount 4605.00 (Total of the amounts shown)"]


def test_a_whole_total_beside_a_labelled_one_may_be_called_the_total(world):
    r = hidden_part_room(world, BILLS, answer(f"{NOTE} The total billed is 5,005.00."))
    assert r.chat.ask("What is billed on my jobs?").answer == f"{NOTE} The total billed is 5,005.00."


def test_the_instructions_name_the_label():
    assert "total_labels" in C.chat_instructions()


# --- 4. Internal keys never leave (test gap O4) ------------------------------------------------------------------------

INTERNAL = re.compile(r"_amount_hidden|_jobs\b|_project_id|_published|_for_assistant|\"_\w+\"|bill_id")


def test_internal_keys_never_reach_the_model_the_answer_the_table_a_card_or_a_usage_row(world):
    r = hidden_part_room(world, json.dumps({"calls": [{"call": "list_open_bills", "args": {}},
                                                      {"call": "get_document", "args": {"number": "VCH-1050"}}]}),
                         answer("Total open: 4605.00."), answer("Total: 4605.00."))
    doc = next(x for x in r.books.menu.documents.rows if x["number"] == "VCH-1050")
    doc["_jobs"] = [{k: v for k, v in part.items() if k != "total"} for part in doc["_jobs"]]
    result = r.chat.ask("What is open on my jobs?")
    assert result.answer.startswith(C.TABLE_SENTENCE)                 # the fallback table
    seen = [result.answer, json.dumps([e for _, e in result.calls]), *(t for chat in r.provider.chats for _, t in chat),
            *(repr(u) for u in r.usage)]
    assert all(envelope["result"].get("amounts_note") for _, envelope in result.calls)
    for text in seen:
        assert not INTERNAL.search(text), INTERNAL.search(text).group(0)


def test_internal_keys_never_reach_a_card(world):
    desk = Desk(world)
    room, _ = chat(desk, propose("propose_bill", **BILL_VALUES))
    (card,) = room.ask("Draft this bill", read=BILL_READ, file_name=FILE).cards
    assert not INTERNAL.search(repr(card))


def test_internal_keys_never_reach_the_smoke_tools_print(capsys, monkeypatch, tmp_path):
    import subprocess

    from modules.ai import local_run
    from tests.ai.test_ai_chat_smoke import KEY, run, with_replies
    from tests.ai.test_ai_key import FakeKeyStore
    from tools import ai_chat_smoke as T
    monkeypatch.setattr(local_run.tempfile, "tempdir", str(tmp_path))               # offline, as the smoke tests
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("a process was started"))
    monkeypatch.setattr(T, "_key_store", lambda args: FakeKeyStore(KEY))

    def hidden(jobs):
        ports = MP.demo_ports(jobs)
        for row in ports.open_bills.rows + ports.documents.rows:
            if row.get("_jobs"):
                row["_jobs"] = [{k: v for k, v in p.items() if k not in ("open_amount", "total")} for p in row["_jobs"]]
        return ports
    monkeypatch.setattr(T, "demo_ports", hidden)
    with_replies(monkeypatch, {"calls": [{"call": "list_open_bills", "args": {}},
                                         {"call": "get_document", "args": {"number": "VCH-1050"}}]},
                 {"answer": "Total open: 4605.00."}, {"answer": "Total: 4605.00."})
    code, out = run(capsys, "--jobs", "J-1001", "What is open on my jobs?")
    assert code == 0 and "Look-up list_open_bills: 2 row(s)" in out and C.TABLE_SENTENCE in out
    assert MENU.AMOUNTS_NOTE in out and not INTERNAL.search(out)


def test_the_marker_is_an_internal_key():
    assert MENU.is_removed(MENU.AMOUNT_HIDDEN) and MENU.AMOUNT_HIDDEN.startswith("_")
    assert FakeProvider                                                # imported for the fakes above
