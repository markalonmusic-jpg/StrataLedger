"""AI step 7 follow-up (verify aiv9; owner 12/04): a tax ID in an identifier field is masked, never refused; the three
wave 1 tests the verify found missing; the B1 permission codes on the step 7 cards; may_assistant_post against the
owner's answers (01:15, 02:55, the add-on refusal). No live call."""
import json
from dataclasses import replace

import pytest

from modules.ai import assistant_post as AP
from modules.ai import cards as K
from modules.ai import validator as V
from modules.ai import wave1 as W
from modules.ai.wave1_ports import demo_books
from modules.services.permissions import PERMISSIONS
from tests.ai import wave1_documents as D
from tests.ai.test_ai_assistant_post import CLEAR, ON, bill
from tests.ai.test_ai_wave1_checks import Ctx, FakeServices, codes, read_of


@pytest.fixture(autouse=True)
def _every_code_held(monkeypatch):
    monkeypatch.setattr(K.gate, "refusal_for", lambda context, code, project, record_type: "")


# --- 1. A tax ID in a check, licence, policy or application number is masked (aiv9 P2; owner 06:48) -----------------

WAIVER = ("lien_waiver", D.WAIVER_01, "check_number", "Save waiver to the draw", "SD-104")
LICENCE = ("insurance_certificate", D.COI_01, "license_number", "Save to the vendor's documents", "APEX")
SUB_DRAW = ("sub_pay_application", D.PAYAPP_01, "application_number", "Save draft sub draw", "SC-0001-002-01")


def saved_from(card_kind, printed):
    """The read, the card and the saved draft for a document with `printed` in its identifier field."""
    doc, base, name, button, target = card_kind
    read = read_of(doc, dict(base, **{name: D.v(printed)}))
    card = W.review(read, demo_books(), today=D.TODAY, draw=target if doc == "lien_waiver" else None).card
    assert card is not None
    card.target = card.target or target
    services = FakeServices()
    done = K.click(card, button, Ctx(), services)
    assert done.done
    return read.fields[name], card.values[name], done.record["values"][name], (read, card, services.done)


@pytest.mark.parametrize("card_kind, printed, masked, digits", [
    # The verifier's three cases.
    (WAIVER, "EIN 12-3456789", "EIN **-***6789", "3456789"),
    (LICENCE, "FEIN 12-3456789", "FEIN **-***6789", "3456789"),
    (LICENCE, "SSN 123456789", "SSN *****6789", "123456789"),
    # Each rule on its own: a tax label only, an EIN shape only, a bare 9 digits only.
    (WAIVER, "Tax ID: 123 456 789", "Tax ID: *** **6 789", "123 45"),
    (LICENCE, "tin # 4417 2290", "tin # **** 2290", "4417"),
    (WAIVER, "12-3456789", "**-***6789", "3456789"),
    (LICENCE, "123456789", "*****6789", "12345"),
    (SUB_DRAW, "EIN 98-7654321", "EIN **-***4321", "7654"),
])
def test_a_tax_id_in_an_identifier_is_masked_on_the_card_and_in_the_saved_draft(card_kind, printed, masked, digits):
    read_value, card_value, saved_value, everything = saved_from(card_kind, printed)
    assert read_value.value == read_value.as_printed == masked
    assert card_value == saved_value == masked
    assert digits not in repr(everything)


@pytest.mark.parametrize("card_kind, printed", [
    (WAIVER, "10452"),                    # an ordinary check number
    (LICENCE, "C-10 945112"),             # a licence: not 9 digits on their own
    (WAIVER, "Check 0004417"),
])
def test_an_ordinary_identifier_is_kept_as_read(card_kind, printed):
    read_value, card_value, saved_value, _ = saved_from(card_kind, printed)
    assert read_value.value == card_value == saved_value == printed


def test_a_tax_id_in_a_policy_number_is_masked_in_its_row():
    policies = [dict(D.COI_01["policies"][0], policy_number="EIN 12-3456789")] + D.COI_01["policies"][1:]
    read = read_of("insurance_certificate", dict(D.COI_01, policies=policies))
    assert read.fields["policies"][0]["policy_number"].value == "EIN **-***6789"
    assert read.fields["policies"][1]["policy_number"].value == "BA-448214"


def test_a_masked_tax_id_is_not_a_refusal_and_a_bank_number_still_is():
    routing = dict(D.WAIVER_01, check_number=D.v("021000021", "ABA 021000021"))
    failure = V.validate_reply(json.dumps(D.reply("lien_waiver", **routing)), type_hint="lien_waiver", today=D.TODAY)
    assert isinstance(failure, V.ReadFailure) and failure.retry_note == V.RETRY_NOTES[V.BANK_REASON]
    assert isinstance(read_of("lien_waiver", dict(D.WAIVER_01, check_number=D.v("EIN 12-3456789"))), V.CheckedRead)


# --- 2. The three missing tests ---------------------------------------------------------------------------------------

def test_an_ssn_in_a_wave1_text_field_is_masked():
    read = read_of("lien_waiver", dict(D.WAIVER_01, signer_title=D.v("Owner 123-45-6789")))
    assert read.fields["signer_title"].value == read.fields["signer_title"].as_printed == "Owner ***-**-6789"


def test_a_pay_application_ending_on_a_recorded_draws_period_end_is_a_duplicate():
    books = demo_books()
    books.draws += (replace(books.draws[0], number="SD-110", period_end="2026-11-30", to_date={}),)
    assert D.PAYAPP_01["period_to"]["value"] == "2026-11-30"
    read = read_of("sub_pay_application", D.PAYAPP_01)
    assert codes(W.review(read, books, today=D.TODAY).summary.checks) == ["period_overlaps"]


def test_retainage_rounds_half_a_cent_up():
    assert W._of(1005, "10") == 101          # 100.5 cents: up, not down and not to the even 100
    assert W._of(1_234_505, "10") == 123_451  # 123,450.5 cents
    assert W._of(1015, "10") == 102


# --- 3. The step 7 cards use B1's codes -------------------------------------------------------------------------------

def test_the_step7_cards_use_the_registered_codes():
    assert K.CARDS["propose_waiver"].actions["Save waiver to the draw"].permission == "waiver.save"
    assert K.CARDS["propose_sub_draw"].actions["Save draft sub draw"].permission == "waiver.save"
    assert K.CARDS["propose_vendor_document"].actions["Save to the vendor's documents"].permission == \
        "vendor_document.save"
    assert {"waiver.save", "vendor_document.save"} <= set(PERMISSIONS)


# --- 4. may_assistant_post against the owner's answers ----------------------------------------------------------------

APPROVALS_OFF = replace(CLEAR, bill_approval_on=False)


def test_the_limit_applies_only_when_bill_approval_is_on():
    assert AP.may_assistant_post(bill("610.00"), ON, books=replace(CLEAR, bill_approval_on=True)) == \
        (False, AP.OVER_LIMIT)
    assert AP.may_assistant_post(bill("610.00"), ON, books=APPROVALS_OFF) == (True, "")
    assert AP.may_assistant_post(bill("(98000.00)", document_kind=D.v("credit")), ON, books=APPROVALS_OFF) == (True, "")
    assert AP.AssistantPostBooks().bill_approval_on is True                 # the default blocks


def test_the_refusal_for_anything_but_a_bill_or_credit_reads_as_the_owner_wrote_it():
    assert AP.NOT_A_DOCUMENT == "Only bills and credits the assistant read can post automatically."
    assert AP.may_assistant_post(bill(document_kind=D.v("quote")), ON, books=CLEAR) == (False, AP.NOT_A_DOCUMENT)


def test_the_assistant_cannot_post_when_the_add_on_is_off():
    off = replace(ON, addon_on=False)
    assert AP.may_assistant_post(bill(), off, books=CLEAR) == (False, AP.ADDON_OFF)
    assert AP.may_assistant_post(bill(), off, books=APPROVALS_OFF) == (False, AP.ADDON_OFF)
    assert AP.AssistantPostControl().addon_on is False                      # off by default
    assert AP.may_assistant_post(bill(), ON, books=CLEAR) == (True, "")
