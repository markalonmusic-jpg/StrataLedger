"""Build prompt 29, item 5: the step 7 card kinds go through step 6's click rules (build prompt 28). A refused click
(the record not picked yet, or the person's role lacks the code) leaves the card waiting; the click that saves clears
it. No live call."""
import json

import pytest

from modules.ai import cards as K
from modules.ai import chat as C
from tests.ai import wave1_documents as D
from tests.ai.test_ai_cards import Desk, chat, propose
from tests.ai.test_ai_menu import BOOKS
from tests.ai.test_ai_wave1_checks import read_of
from tests.authz_world import world  # noqa: F401  (fixture)

APEX = "Apex Electric, Inc."


@pytest.mark.parametrize("kind, document, values, button, code, saved_as, target", [
    ("propose_waiver", "waiver_01_conditional_progress", {"claimant_name": APEX}, "Save waiver to the draw",
     "waiver.save", "waiver", "SD-104"),
    ("propose_vendor_document", "coi_01_valid", {"insured_name": APEX}, "Save to the vendor's documents",
     "vendor_document.save", "vendor document", "APEX"),
    ("propose_sub_draw", "payapp_01_clean", {"subcontractor_name": APEX}, "Save draft sub draw",
     "waiver.save", "sub draw draft", "SC-0001-002-01"),
])
def test_each_step7_card_waits_on_a_refused_click_and_clears_on_the_click_that_saves(
        world, kind, document, values, button, code, saved_as, target):
    desk = Desk(world, held=BOOKS)                                        # neither waiver.save nor vendor_document.save
    room, provider = chat(desk, propose(kind, **values), json.dumps({"answer": "Done."}))
    doc, fields = D.DOCUMENTS[document]
    (card,) = room.ask("Read this file", read=read_of(doc, fields), file_name=document + ".pdf").cards
    assert card.kind == kind and room.pending == [card]

    not_picked = room.click(card, button, desk.person, desk.services)     # the record is not picked yet
    assert not not_picked.done and not_picked.message == K.PICK_FIRST.format(what=K.CARDS[kind].target)
    assert room.pending == [card] and desk.services.done == []

    card.target = target                                                  # the person picks the record
    refused = room.click(card, button, desk.person, desk.services)        # the role lacks the code
    assert not refused.done and refused.message.startswith("Your role does not allow you")
    assert room.pending == [card] and desk.services.done == []
    assert room.ask("yes").answer == C.NOT_A_CLICK and len(provider.chats) == 1     # still waiting: never a click

    world.grant_permission("PARENT", "BOOKS", code)                      # the person fixes the cause
    saved = room.click(card, button, desk.person, desk.services)
    assert saved.done and saved.record == 1 and desk.services.done[0]["what"] == saved_as
    assert desk.services.done[0]["values"]["target"] == target and room.pending == []
    assert room.ask("yes").answer == "Done."                              # now a normal message
