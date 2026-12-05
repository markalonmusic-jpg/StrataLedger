"""AI step 7 follow-up 3 (verify aiv11 check 5; owner 17:12, fix first): separators by Unicode category, dots and
slashes after a tax label, spaced separators in a labelled number, mask before cut on the bank-word path with the bank
refusal on the uncut text, more labels. No live call."""
import json
import sys
import unicodedata

import pytest

from modules.ai import validator as V
from tests.ai import wave1_documents as D
from tests.ai.test_ai_wave1_checks import read_of
from tests.ai.wave1_documents import POLICY, row


def licence(printed):
    return read_of("insurance_certificate", dict(D.COI_01, license_number=D.v(printed))).fields["license_number"]


def waiver_reply(**over):
    return V.validate_reply(json.dumps(D.reply("lien_waiver", **dict(D.WAIVER_01, **over))),
                            type_hint="lien_waiver", today=D.TODAY)


def certificate_with_policy_number(policy_number):
    policies = [row(POLICY, "policies", coverage="auto", insurer="Cascade Mutual", policy_number=policy_number)]
    return V.validate_reply(json.dumps(D.reply("insurance_certificate", **dict(D.COI_01, policies=policies))),
                            type_hint="insurance_certificate", today=D.TODAY)


def refused_for_a_bank_number(result):
    return isinstance(result, V.ReadFailure) and result.retry_note == V.RETRY_NOTES[V.BANK_REASON]


# --- 1. Every Pd and Zs character, plus U+2043 and U+30FC, separates digits ------------------------------------------

NEW_SEPARATORS = {"two-em dash U+2E3A": "⸺", "vertical em dash U+FE31": "︱", "thin space U+2009": " ",
                  "en quad U+2000": " ", "ideographic space U+3000": "　",
                  "hyphen bullet U+2043": "⁃", "katakana long mark U+30FC": "ー"}


def test_the_separators_are_every_dash_and_space_character_plus_those_added_by_hand():
    """U+2043 and U+30FC (owner 17:12) and the minus sign U+2212 (Sm, kept from follow-up 2) are not in Pd."""
    every = {chr(c) for c in range(sys.maxunicode + 1) if unicodedata.category(chr(c)) in ("Pd", "Zs")}
    assert set(V.SEPARATOR_CHARACTERS) == every | {"⁃", "−", "ー"}


@pytest.mark.parametrize("sep", NEW_SEPARATORS.values(), ids=NEW_SEPARATORS.keys())
def test_each_new_separator_is_masked_in_an_identifier(sep):
    assert licence(f"12{sep}3456789").value == f"**{sep}***6789"
    assert licence(f"123{sep}45{sep}6789").value == f"***{sep}**{sep}6789"
    assert licence(f"EIN 12{sep}3456789").value == f"EIN **{sep}***6789"


@pytest.mark.parametrize("sep", NEW_SEPARATORS.values(), ids=NEW_SEPARATORS.keys())
def test_each_new_separator_is_refused_as_a_bank_number_in_signer_title(sep):
    assert refused_for_a_bank_number(waiver_reply(signer_title=D.v(f"Owner 021{sep}000{sep}021")))


@pytest.mark.parametrize("sep", NEW_SEPARATORS.values(), ids=NEW_SEPARATORS.keys())
def test_a_phone_number_with_each_new_separator_is_still_not_a_bank_number(sep):
    assert isinstance(waiver_reply(signer_title=D.v(f"Office 253{sep}555{sep}0142")), V.CheckedRead)


# --- 2. Dots and slashes, after a tax label only ----------------------------------------------------------------------

@pytest.mark.parametrize("printed, masked", [
    ("EIN 12.3456789", "EIN **.***6789"),
    ("SSN 123/45/6789", "SSN ***/**/6789"),
    ("TIN: 123.45.6789", "TIN: ***.**.6789"),
])
def test_dots_and_slashes_after_a_tax_label_are_masked(printed, masked):
    assert licence(printed).value == masked


@pytest.mark.parametrize("printed", ["Exp 12/04/2026", "Limit 1,234.56", "LIC 12/04/2026 1,234.56", "Class 1.2.3"])
def test_dates_and_amounts_without_a_label_are_untouched(printed):
    assert licence(printed).value == printed


def test_a_date_and_an_amount_in_another_field_are_not_refused():
    assert isinstance(waiver_reply(signer_title=D.v("Signed 12/04/2026 for 1,234.56")), V.CheckedRead)


@pytest.mark.parametrize("printed", ["123.456.789", "Lot 123/456/789/0"])
def test_nine_digits_with_dots_or_slashes_and_no_label_are_kept_and_not_refused(printed):
    """Dots and slashes count only after a tax label (owner 17:12; verify aiv12 break B8)."""
    assert licence(printed).value == printed
    read = waiver_reply(signer_title=D.v(printed))
    assert isinstance(read, V.CheckedRead) and read.fields["signer_title"].value == printed


# --- 3. A labelled number allows the spaced separators of the 9-digit shapes ------------------------------------------

@pytest.mark.parametrize("printed, masked", [
    ("EIN 12 - 34567", "EIN ** - *4567"),
    ("EIN: 123 - 4567 - 89", "EIN: *** - **67 - 89"),
    ("SSN 123 – 45 – 6789", "SSN *** – ** – 6789"),
])
def test_a_labelled_number_with_spaced_separators_shows_only_the_last_four(printed, masked):
    assert licence(printed).value == masked


# --- 4. The bank-word path: refusal on the uncut text, mask before the cut -------------------------------------------

def test_a_long_compact_policy_line_with_a_bank_word_and_an_ein_never_shows_its_first_digits():
    policy_number = "Account " + "x" * 43 + " EIN 12-3456789"
    assert len(policy_number) > 60
    result = certificate_with_policy_number(policy_number)
    assert refused_for_a_bank_number(result)
    assert "12-3" not in repr(result) and "3456789" not in repr(result)


def test_a_long_compact_policy_line_with_an_account_number_past_the_cut_is_refused():
    policy_number = "Account number on file " + "w" * 28 + " 1234567890"
    assert len(policy_number) > 60
    assert refused_for_a_bank_number(certificate_with_policy_number(policy_number))


def test_a_value_with_a_bank_word_is_masked_before_it_is_cut():
    """The value names an account, its printed text does not: no refusal (the printed text has no bank label), and the
    value is masked first, so its cut keeps the last four, never the first digits."""
    read = waiver_reply(check_number=D.v("Account on file EIN 12-3456789 ref", "10452"))
    assert isinstance(read, V.CheckedRead)
    value = read.fields["check_number"].value
    assert value.endswith("**-***6789 ref") and len(value) <= 30 and V.CUT in read.fields["check_number"].issues
    assert "12-3" not in repr(read.fields["check_number"])


def test_a_labelled_bank_number_in_an_identifier_is_still_refused():
    assert refused_for_a_bank_number(waiver_reply(check_number=D.v("Routing 021000021")))
    assert refused_for_a_bank_number(certificate_with_policy_number("Acct 1234567890123"))


def test_printed_text_past_the_printed_limit_is_masked_before_it_is_cut():
    printed = "x" * 990 + " EIN 12-3456789"
    read = waiver_reply(check_number=D.v("10452", printed))
    assert isinstance(read, V.CheckedRead)
    assert "12-3" not in repr(read.fields["check_number"]) and "345" not in repr(read.fields["check_number"])


# --- 5. More labels -------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("label", ["Taxpayer ID", "Employer ID No.", "SS#", "Soc. Sec. No.", "S.S. No.", "Tax I.D.",
                                   "E I N", "Social Security Number"])
def test_each_label_masks_a_seven_digit_number(label):
    assert licence(f"{label} 1234567").value == f"{label} ***4567"


@pytest.mark.parametrize("printed", ["SS 1234567", "Class B 1234567", "TINT 1234567"])
def test_a_word_that_is_not_a_tax_label_does_not_mask(printed):
    assert licence(printed).value == printed
