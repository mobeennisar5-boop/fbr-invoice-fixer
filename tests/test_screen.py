import pytest

from fbr_fixer import screen
from fbr_fixer.screen import Change, changes_from, changes_table, heading, sheet, show


def record(field, old, new, item=None, by="code", decision="approve"):
    return {"code": "x", "item": item, "field": field, "old": old, "new": new, "by": by, "reason": "", "decision": decision}


@pytest.mark.parametrize("value, text", [
    ("", "Empty"), (None, "Empty"), ("  ", "Empty"), (750000.0, "750,000"), (1.5, "1.5"), (2304.1, "2,304.1"),
    (0, "0"), ("KG", "KG"), (True, "True"), (["a"], "['a']"),
])
def test_values_are_shown_in_easy_form(value, text):
    assert show(value) == text


def test_very_long_values_are_cut():
    assert len(show("x" * 5000)) < 100 and len(show(1e300)) < 100


def test_two_fixes_of_one_field_are_one_change():
    history = [record("buyerNTNCNIC", "", "80-1", by="person", decision="answer"), record("buyerNTNCNIC", "80-1", "801"),
               record("uoM", "KG", "Liter", item=2, by="ai"), record("invoiceDate", "x", None, decision="reject")]
    assert changes_from(history) == [Change(None, "buyerNTNCNIC", "", "801", "code"), Change(2, "uoM", "KG", "Liter", "ai")]


def test_sheet_marks_the_wrong_field_and_the_fixed_field(invoice):
    html = sheet(invoice | {"buyerProvince": ""}, wrong=[(None, "buyerProvince")], active=True,
                 changes=[Change(None, "invoiceDate", "21-Apr-2025", "2025-04-21", "code")])
    assert "Province is empty" in html and html.count('class="ring"') == 1 and 'class="hl on"' in html
    assert "21-Apr-2025" in html and "2025-04-21" in html
    assert "fresh" not in html


def test_only_the_new_change_is_animated(invoice):
    changes = [Change(None, "invoiceDate", "a", "b", "code"), Change(1, "uoM", "KG", "Liter", "ai")]
    assert sheet(invoice, changes=changes, fresh=[changes[1]]).count("fresh") == 2  # the old and the new value


@pytest.mark.parametrize("place", [(None, "sellerNTNCNIC"), (None, "buyerNTNCNIC"), (None, "buyerRegistrationType"),
                                   (1, "hsCode"), (1, "saleType"), (1, "rate"), (1, "quantity"), (1, "extraTax"),
                                   (1, "fixedNotifiedValueOrRetailPrice"), (1, "salesTaxApplicable"), (1, "discount")])
def test_every_field_with_an_error_can_be_seen(invoice, place):
    assert sheet(invoice, wrong=[place]).count('class="ring"') == 1


def test_text_from_an_invoice_cannot_become_html(invoice, item):
    bad = "<img src=x onerror=alert(1)>"
    invoice |= {"sellerBusinessName": bad, "invoiceDate": bad, "items": [item | {"productDescription": bad, "uoM": bad}]}
    changes = [Change(1, "uoM", bad, bad, "person")]
    assert "<img" not in sheet(invoice, wrong=[(None, "invoiceDate")], changes=changes) + changes_table(changes)


def test_strange_invoices_are_still_drawn():
    assert "Total" in sheet({"items": [{}, {"quantity": "x", "valueSalesExcludingST": [1]}], "sellerAddress": 5})


def test_total_is_only_shown_for_proper_numbers(invoice, item):
    invoice["items"] = [item, item | {"valueSalesExcludingST": 500.0}]
    assert "1,500" in sheet(invoice)
    invoice["items"][1]["valueSalesExcludingST"] = "500"
    assert "1,500" not in sheet(invoice)


def test_heading_says_missing_when_the_value_is_empty():
    ask = {"code": "0074", "field": "buyerProvince", "old": "", "item": None, "meaning": "m", "message": "x"}
    assert heading(ask)[0] == "The buyer’s province is missing"
    assert heading(ask | {"old": "Karachi"})[0] == "The buyer’s province is not a province name"
    assert "0074" in heading(ask)[1]


@pytest.mark.parametrize("numbers, text", [([4], "4"), ([1, 2], "1 and 2"), ([1, 2, 3], "1 to 3"), ([1, 3, 4, 5, 9], "1, 3 to 5 and 9"),
                                           (list(range(1, 201)), "1 to 200")])
def test_item_numbers_are_short(numbers, text):
    assert screen.item_numbers(numbers) == text


def test_the_same_fix_in_many_items_is_one_row():
    changes = [Change(None, "invoiceDate", "a", "b", "code")] + [Change(n, "uoM", "box", "KG", "person") for n in range(1, 51)]
    for html in (screen.so_far(changes), screen.changes_table(changes)):
        assert "Unit, items 1 to 50" in html and html.count("box") == 1


@pytest.mark.parametrize("typed, words", [("52", "FBR error 0052"), ("0012", "FBR error 0012"), ("0403", "no help for code 0403"), ("0403", "108 codes"),
                                          ("0401", "often not in the invoice itself"), ("0160", "for purchase invoices"),
                                          ("abc", "not an error code"), ("<b>x</b>", "not an error code"), ("0091", "Leave it empty"), ("0009", "Empty")])
def test_help_for_typed_codes(typed, words):
    html = screen.code_help(typed)
    assert words in html and "<b>x" not in html


def test_help_page_of_every_code():
    choices = screen.code_choices()
    assert len(choices) == len(set(choices)) == 108
    for choice in choices:
        html = screen.code_help(choice)
        assert f"FBR error {choice[:4]}" in html and "Where to look" in html, choice
        assert ("field that FBR’s message names" in html) == (choice[:4] == "0300"), choice
        assert "'" not in choice and "&#x27;" not in html, choice


def test_an_example_only_when_there_is_one():
    assert "Wrong" in screen.code_help("0088") and "Wrong" not in screen.code_help("0034")
