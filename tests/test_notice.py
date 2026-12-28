import json

from fbr_fixer.checker import validate
from fbr_fixer.notice import FILE_NOTE, fixed_name, to_json


def test_json_starts_with_the_note_and_can_be_read_again(invoice):
    text = to_json(invoice)
    assert text.splitlines()[1].strip() == f'"simulation": "{FILE_NOTE}",'
    again = json.loads(text)
    assert validate(again)["validationResponse"]["status"] == "Valid"
    assert to_json(again) == text  # the note is not added twice


def test_note_cannot_be_replaced_by_the_uploaded_file(invoice):
    assert "Checked by FBR" not in to_json(invoice | {"simulation": "Checked by FBR"})


def test_file_name_says_practice():
    assert fixed_name("invoice") == fixed_name(fixed_name("invoice")) == "invoice_practice_fixed"
