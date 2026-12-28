import copy
from datetime import datetime

import pytest

from fbr_fixer.checker import MAX_ITEMS, MAX_TEXT, UnsupportedInvoice, validate
from fbr_fixer.rulebook import load_rulebook


def codes(reply):
    """All error codes in a reply: the invoice one, or one per item ('' means the item is fine)."""
    body = reply["validationResponse"]
    if body["invoiceStatuses"] is None:
        return [body["errorCode"]]
    return [s["errorCode"] for s in body["invoiceStatuses"]]


def test_fbr_sample_passes_in_fbr_reply_shape(invoice):
    assert validate(invoice, now=datetime(2025, 5, 13, 12, 1, 41)) == {
        "dated": "2025-05-13 12:01:41",
        "validationResponse": {
            "statusCode": "00",
            "status": "Valid",
            "error": "",
            "invoiceStatuses": [
                {"itemSNo": "1", "statusCode": "00", "status": "Valid", "invoiceNo": None, "errorCode": "", "error": ""}
            ],
        },
    }


def test_reduced_rate_and_third_schedule_pass(invoice, reduced_item, third_item):
    assert codes(validate(invoice | {"items": [reduced_item, third_item]})) == ["", ""]


def test_unregistered_buyer_needs_no_number(invoice):
    assert codes(validate(invoice | {"buyerRegistrationType": "Unregistered", "buyerNTNCNIC": ""})) == [""]


INVOICE_ERRORS = [
    ("sellerNTNCNIC", "", "0001"),
    ("sellerNTNCNIC", "1111111", "0001"),
    ("buyerNTNCNIC", "12345-6789012-3", "0002"),
    ("buyerNTNCNIC", "12345678", "0002"),
    ("buyerNTNCNIC", 1234567, "0002"),
    ("buyerNTNCNIC", "١٢٣٤٥٦٧", "0002"),
    ("invoiceDate", "21-04-2025", "0005"),
    ("invoiceDate", "2025-02-30", "0005"),
    ("invoiceDate", "20250421", "0005"),
    ("invoiceDate", None, "0005"),
    ("buyerNTNCNIC", "  ", "0009"),
    ("buyerRegistrationType", "Regd.", "0053"),
    ("buyerRegistrationType", "", "0053"),
    ("buyerNTNCNIC", "9000001", "0058"),
    ("sellerProvince", "", "0073"),
    ("sellerProvince", "Karachi", "0073"),
    ("buyerProvince", "Lahore", "0074"),
]


@pytest.mark.parametrize("field,value,code", INVOICE_ERRORS)
def test_invoice_errors(invoice, field, value, code):
    reply = validate(invoice | {field: value})["validationResponse"]
    assert (reply["statusCode"], reply["status"], reply["errorCode"]) == ("01", "Invalid", code)
    assert reply["error"] == load_rulebook()[code].message
    assert reply["invoiceStatuses"] is None


ITEM_ERRORS = [
    ("item", {"hsCode": ""}, "0019"),
    ("item", {"saleType": ""}, "0013"),
    ("item", {"saleType": "Normal sale"}, "0013"),
    ("item", {"hsCode": "3401.1100", "uoM": "KG"}, "0052"),
    ("item", {"hsCode": "9999.9999"}, "0052"),
    ("item", {"uoM": "KG"}, "0099"),
    ("item", {"rate": ""}, "0046"),
    ("item", {"rate": "17%"}, "0046"),
    ("item", {"rate": 18}, "0046"),
    ("item", {"salesTaxApplicable": 170.0}, "0104"),
    ("item", {"valueSalesExcludingST": "1,000.00"}, "0300"),
    ("item", {"quantity": -1}, "0300"),
    ("item", {"quantity": None}, "0300"),
    ("item", {"quantity": True}, "0300"),
    ("item", {"discount": "ten"}, "0300"),
    ("item", {"valueSalesExcludingST": float("nan")}, "0300"),
    ("item", {"valueSalesExcludingST": 1e40}, "0300"),
    ("reduced_item", {"extraTax": 0.0}, "0091"),
    ("third_item", {"fixedNotifiedValueOrRetailPrice": 0.0}, "0090"),
    ("third_item", {"fixedNotifiedValueOrRetailPrice": ""}, "0090"),
    ("third_item", {"salesTaxApplicable": 144.0}, "0102"),
]


@pytest.mark.parametrize("base,change,code", ITEM_ERRORS)
def test_item_errors(invoice, request, base, change, code):
    bad = request.getfixturevalue(base) | change
    reply = validate(invoice | {"items": [bad]})["validationResponse"]
    assert (reply["statusCode"], reply["status"]) == ("00", "invalid")
    status = reply["invoiceStatuses"][0]
    assert (status["statusCode"], status["status"], status["errorCode"]) == ("01", "Invalid", code)
    assert status["error"].startswith(load_rulebook()[code].message)


def test_every_approved_code_is_tested():
    assert {c for *_, c in INVOICE_ERRORS} | {c for *_, c in ITEM_ERRORS} == set(load_rulebook())


def test_bad_number_names_the_field(invoice, item):
    reply = validate(invoice | {"items": [item | {"quantity": "two"}]})
    assert "quantity" in reply["validationResponse"]["invoiceStatuses"][0]["error"]


def test_only_the_bad_item_fails(invoice, item):
    reply = validate(invoice | {"items": [item, item | {"uoM": "KG"}, item]})
    assert codes(reply) == ["", "0099", ""]
    assert [s["itemSNo"] for s in reply["validationResponse"]["invoiceStatuses"]] == ["1", "2", "3"]


def test_tax_is_rounded_to_paisa(invoice, item):
    line = item | {"valueSalesExcludingST": 33.33}
    assert codes(validate(invoice | {"items": [line | {"salesTaxApplicable": 6.0}]})) == [""]
    assert codes(validate(invoice | {"items": [line | {"salesTaxApplicable": 6.02}]})) == ["0104"]


@pytest.mark.parametrize("change", [
    {"invoiceType": "Debit Note"}, {"items": []}, {"items": None}, {"items": ["soap"]},
])
def test_out_of_scope_invoices_are_refused(invoice, change):
    with pytest.raises(UnsupportedInvoice):
        validate(invoice | change)


def test_special_sectors_and_non_invoices_are_refused(invoice, item):
    with pytest.raises(UnsupportedInvoice, match="Steel"):
        validate(invoice | {"items": [item | {"saleType": "Steel Melting and re-rolling"}]})
    with pytest.raises(UnsupportedInvoice):
        validate(["not", "an", "invoice"])


def test_checking_never_changes_the_invoice(invoice):
    before = copy.deepcopy(invoice)
    validate(invoice)
    assert invoice == before


# ---- Size limits, so one file cannot slow the app down for everybody

def test_number_of_items_is_limited(invoice, item):
    assert codes(validate(invoice | {"items": [item] * MAX_ITEMS})) == [""] * MAX_ITEMS
    with pytest.raises(UnsupportedInvoice, match="more than 200 items"):
        validate(invoice | {"items": [item] * (MAX_ITEMS + 1)})


@pytest.mark.parametrize("field, on_item", [("buyerAddress", False), ("productDescription", True), ("unknown", True)])
def test_length_of_each_text_is_limited(invoice, item, field, on_item):
    def with_text(text):
        return invoice | ({"items": [item | {field: text}]} if on_item else {field: text})

    assert validate(with_text("a" * MAX_TEXT))["validationResponse"]["status"] == "Valid"
    with pytest.raises(UnsupportedInvoice, match=f"{field}.*500 characters"):
        validate(with_text("a" * (MAX_TEXT + 1)))


def test_long_text_cannot_hide_in_a_list(invoice, item):
    with pytest.raises(UnsupportedInvoice, match="item 2"):
        validate(invoice | {"items": [item, item | {"productDescription": ["a" * 9000]}]})


def test_very_deep_value_is_refused(invoice):
    deep = []
    for _ in range(200_000):
        deep = [deep]
    with pytest.raises(UnsupportedInvoice):
        validate(invoice | {"buyerAddress": deep})
