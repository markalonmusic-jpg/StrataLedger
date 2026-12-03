"""W-9 / vendor intake: the checks of contract 4.3, the mapping of 4.2 and the owner's 1099 rule (2026-12-01)."""
import json

import pytest

from modules.ai import fields as F
from modules.ai import validator as V
from modules.ai.vendor_intake import CHECK_THIS, LEFT_FOR_THE_PERSON, intake_checks, map_to_new_vendor, \
    suggest_1099


def v(value, printed=None):
    return {"value": value, "as_printed": printed if printed is not None else value, "page": 1, "found": True}


def nf():
    return {"value": None, "as_printed": None, "page": None, "found": False}


def intake(**over):
    fields = {e.name: nf() for e in F.VENDOR_INTAKE.fields}
    fields.update(document_kind=v("w9"), name_line_1=v("Dana Whitfield"),
                  tax_classification=v("individual_sole_proprietor"), tin_type=v("ssn"),
                  tin=v("123456789", "123-45-6789"), signed=v(True, "signed"), signature_date=v("2026-11-20"))
    fields.update(over)
    result = V.validate_reply(json.dumps({"type": "vendor_intake", "fields": fields}))
    assert isinstance(result, V.CheckedRead), result
    return result


def codes(read, **kw):
    return sorted(c.code for c in intake_checks(read, **kw))


@pytest.mark.parametrize("classification, llc_class, expected", [
    ("individual_sole_proprietor", None, True),
    ("partnership", None, True),
    ("llc", "P", True),
    ("c_corporation", None, False),
    ("s_corporation", None, False),
    ("llc", "C", False),
    ("llc", "S", False),
    ("llc", None, None),
    ("trust_estate", None, None),
    ("other", None, None),
    (None, None, None),
])
def test_the_owners_1099_rule(classification, llc_class, expected):
    assert suggest_1099(classification, llc_class) is expected


@pytest.mark.parametrize("classification, llc_class", [("individual_sole_proprietor", None), ("c_corporation", None),
                                                       ("llc", "P"), ("trust_estate", None)])
def test_the_1099_tick_is_always_marked_check_this(classification, llc_class):
    read = intake(tax_classification=v(classification), llc_tax_class=v(llc_class) if llc_class else nf())
    result = map_to_new_vendor(read)
    assert result.fields["vendor_1099"].mark == CHECK_THIS
    assert any(c.field == "vendor_1099" for c in result.summary.checks)


def test_a_clean_w9_has_only_the_1099_check():
    assert codes(intake()) == ["1099_suggested"]


@pytest.mark.parametrize("printed, expected", [("123-45-678", "tin_length"), ("1234567890", "tin_length"),
                                               ("12-3456789", "tin_type_layout")])
def test_the_tax_id_must_be_9_digits_and_agree_with_its_type(printed, expected):
    assert expected in codes(intake(tin=v(printed, printed)))


def test_an_ein_printed_like_an_ein_is_fine_and_unformatted_digits_cannot_disagree():
    assert "tin_type_layout" not in codes(intake(tin_type=v("ein"), tin=v("12-3456789", "12-3456789")))
    assert "tin_type_layout" not in codes(intake(tin=v("123456789", "123456789")))
    assert "tin_type_layout" in codes(intake(tin_type=v("ein"), tin=v("123-45-6789", "123-45-6789")))


def test_signed_and_dated():
    assert {"not_signed", "no_signature_date"} <= set(codes(intake(signed=v(False, "x"), signature_date=nf())))
    assert "not_signed" in codes(intake(signed=nf()))


def test_name_and_business_name_both_present_is_checked_and_business_name_is_the_vendor_name():
    read = intake(name_line_1=v("Joe Marsh"), business_name=v("Joes Supply LLC"))
    assert "two_names" in codes(read)
    fields = map_to_new_vendor(read).fields
    assert fields["vendor_name"] == fields["vendor_name"].__class__("Joes Supply LLC", CHECK_THIS)
    assert fields["legal_name"].value == "Joe Marsh"


def test_possible_duplicate_and_other_kind():
    assert "possible_duplicate" in codes(intake(), possible_duplicate=True)
    assert "not_a_w9" in codes(intake(document_kind=v("other")))


def test_the_mapping_fills_the_new_vendor_form_and_leaves_the_rest_for_the_person():
    read = intake(address=v("88 Cedar Lane"), city=v("Tacoma"), state=v("WA"), postal_code=v("98402"),
                  email=v("dana@example.com"))
    result = map_to_new_vendor(read)
    assert result.fields["vendor_name"].value == "Dana Whitfield" and result.fields["vendor_name"].mark is None
    assert result.fields["address"].value == "88 Cedar Lane Tacoma, WA 98402"
    assert result.fields["tax_id"].value.reveal() == "123456789"
    assert result.fields["vendor_1099"].value is True
    assert result.left_for_the_person == LEFT_FOR_THE_PERSON == ("kind", "terms", "default_account", "pays_by")
    assert result.summary.label == "1 to check"


def test_a_flagged_tax_id_is_marked_on_the_form():
    assert map_to_new_vendor(intake(tin=v("12345", "12345"))).fields["tax_id"].mark == CHECK_THIS


def test_only_a_vendor_intake_read_can_be_mapped():
    other = V.validate_reply(json.dumps({"type": "other", "fields": {}}))
    with pytest.raises(ValueError):
        map_to_new_vendor(other)
