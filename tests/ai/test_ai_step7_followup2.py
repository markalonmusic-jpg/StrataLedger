"""AI step 7 follow-up 2 (verify aiv10; owner 14:03): every Unicode dash and non-breaking space is a separator between
digits, dotted and spaced tax labels, the 3-3-3 grouping, numbers joined to letters kept, mask before cut, and the
tests the verify found missing (M2, M4). No live call."""
import json
from dataclasses import replace

import pytest

from modules.ai import assistant_post as AP
from modules.ai import cards as K
from modules.ai import fields as F
from modules.ai import validator as V
from tests.ai import wave1_documents as D
from tests.ai.test_ai_assistant_post import CLEAR, ON, bill
from tests.ai.test_ai_step7_followup import LICENCE, WAIVER, saved_from
from tests.ai.test_ai_wave1_checks import read_of


@pytest.fixture(autouse=True)
def _every_code_held(monkeypatch):
    monkeypatch.setattr(K.gate, "refusal_for", lambda context, code, project, record_type: "")


def licence(printed):
    return read_of("insurance_certificate", dict(D.COI_01, license_number=D.v(printed))).fields["license_number"]


def reply_of(**over):
    return V.validate_reply(json.dumps(D.reply("lien_waiver", **dict(D.WAIVER_01, **over))),
                            type_hint="lien_waiver", today=D.TODAY)


# --- 1. Every dash and the non-breaking space separate digits (aiv10 P2) ---------------------------------------------

SEPARATORS = {"en dash": "–", "em dash": "—", "figure dash": "‒", "minus sign": "−",
              "non-breaking hyphen": "‑", "non-breaking space": " ",
              "narrow non-breaking space": " "}


def test_the_verifiers_en_dash_case_is_masked_on_the_card_and_refused_in_signer_title():
    read_value, card_value, saved_value, everything = saved_from(LICENCE, "EIN 12–3456789")
    assert read_value.value == card_value == saved_value == "EIN **–***6789"
    assert "3456789" not in repr(everything)
    failure = reply_of(signer_title=D.v("EIN 12–3456789"))
    assert isinstance(failure, V.ReadFailure) and failure.retry_note == V.RETRY_NOTES[V.BANK_REASON]


@pytest.mark.parametrize("sep", SEPARATORS.values(), ids=SEPARATORS.keys())
def test_each_separator_is_masked_in_an_identifier(sep):
    assert licence(f"12{sep}3456789").value == f"**{sep}***6789"
    assert licence(f"123{sep}45{sep}6789").value == f"***{sep}**{sep}6789"


@pytest.mark.parametrize("sep", SEPARATORS.values(), ids=SEPARATORS.keys())
def test_each_separator_is_refused_as_a_bank_number_in_any_other_field(sep):
    failure = reply_of(signer_title=D.v(f"Owner 021{sep}000{sep}021"))
    assert isinstance(failure, V.ReadFailure) and failure.retry_note == V.RETRY_NOTES[V.BANK_REASON]


def test_a_phone_number_with_en_dashes_is_still_not_a_bank_number():
    assert isinstance(reply_of(signer_title=D.v("Office 253–555–0142")), V.CheckedRead)


# --- 2. Dotted, hyphenated and spaced labels --------------------------------------------------------------------------

@pytest.mark.parametrize("printed, masked", [
    ("E.I.N. 1234567", "E.I.N. ***4567"),
    ("T.I.N. 1234567", "T.I.N. ***4567"),
    ("Tax-ID 12345678", "Tax-ID ****5678"),
    ("S.S.N. 1234567", "S.S.N. ***4567"),
    ("Tax ID No. 1234567", "Tax ID No. ***4567"),
    ("Federal Tax ID Number 1234567", "Federal Tax ID Number ***4567"),
    ("F.E.I.N.: 1234567", "F.E.I.N.: ***4567"),
])
def test_a_dotted_hyphenated_or_spaced_label_masks_its_number(printed, masked):
    assert licence(printed).value == masked


# --- 3. Nine digits grouped 3-3-3 -------------------------------------------------------------------------------------

@pytest.mark.parametrize("printed, masked", [
    ("123 456 789", "*** **6 789"),
    ("123-456-789", "***-**6-789"),
    ("123-45-6789", "***-**-6789"),
    ("12-3456789", "**-***6789"),
])
def test_nine_digits_in_any_grouping_are_masked(printed, masked):
    assert licence(printed).value == masked


# --- 4. A number joined to letters is kept, unless a tax label comes before it (M8) -----------------------------------

@pytest.mark.parametrize("printed", ["POL123456789", "POL-123456789", "POL–123456789", "123456789-A"])
def test_a_number_joined_to_letters_is_kept(printed):
    assert licence(printed).value == printed


@pytest.mark.parametrize("printed, masked", [("TIN-123456789", "TIN-*****6789"), ("EIN: 123456789", "EIN: *****6789")])
def test_a_tax_label_before_the_number_still_masks_it(printed, masked):
    assert licence(printed).value == masked


# --- 5. Mask first, then cut (P3-a) -----------------------------------------------------------------------------------

def test_a_long_labelled_tax_id_in_a_short_field_shows_the_last_four_never_the_middle():
    printed = "Federal Tax ID Number: 12-3456789"
    check_number = next(f for f in F.DOCUMENT_TYPES["lien_waiver"].fields if f.name == "check_number")
    assert len(printed) > check_number.max_length
    read_value, card_value, saved_value, everything = saved_from(WAIVER, printed)
    assert read_value.value.endswith("**-***6789") and len(read_value.value) <= check_number.max_length
    assert V.CUT in read_value.issues
    assert card_value == saved_value == read_value.value
    assert not any(d in repr(everything) for d in ("3456", "12-3", "345"))


# --- 6. The missing tests ---------------------------------------------------------------------------------------------

def test_m2_a_tax_id_in_the_models_other_readings_is_masked_before_the_card():
    entries = F.DOCUMENT_TYPES["lien_waiver"].fields
    item = V.CheckedValue("10452", "10452", 1, True, ("EIN 12-3456789", "123 456 789"))
    masked = V._identifiers_masked({"check_number": item}, entries)["check_number"]
    assert masked.alternatives == ("EIN **-***6789", "*** **6 789")
    read = reply_of(check_number={"value": "10452", "as_printed": "10452", "page": 1, "found": True,
                                  "alternatives": ["EIN 12-3456789"]})
    assert isinstance(read, V.CheckedRead) and "3456789" not in repr(read)


def test_m4_a_credit_is_refused_when_the_add_on_is_off():
    credit = bill("(240.00)", document_kind=D.v("credit"))
    assert AP.may_assistant_post(credit, ON, books=CLEAR) == (True, "")
    assert AP.may_assistant_post(credit, replace(ON, addon_on=False), books=CLEAR) == (False, AP.ADDON_OFF)
    assert AP.may_assistant_post(credit, replace(ON, addon_on=False), books=replace(CLEAR, bill_approval_on=False)) \
        == (False, AP.ADDON_OFF)
