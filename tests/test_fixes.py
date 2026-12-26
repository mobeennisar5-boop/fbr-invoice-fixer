import copy

import pytest

from fbr_fixer.checker import validate
from fbr_fixer.fixes import Fix, apply_fix, propose
from fbr_fixer.rulebook import load_rulebook


def first_error(invoice):
    """Return (code, item number or None) for the first error, or None when the invoice passes."""
    body = validate(invoice)["validationResponse"]
    if body["invoiceStatuses"] is None:
        return body["errorCode"], None
    return next(((s["errorCode"], int(s["itemSNo"])) for s in body["invoiceStatuses"] if s["errorCode"]), None)


INVOICE_FIXES = [
    ("buyerNTNCNIC", "12345-6789012-3", "0002", "1234567890123"),
    ("buyerNTNCNIC", " 1234567 ", "0002", "1234567"),
    ("invoiceDate", "21-Apr-2025", "0005", "2025-04-21"),
    ("invoiceDate", "21 April 2025", "0005", "2025-04-21"),
    ("invoiceDate", "2025/04/21", "0005", "2025-04-21"),
    ("invoiceDate", "21/04/2025", "0005", "2025-04-21"),
    ("invoiceDate", "04/21/2025", "0005", "2025-04-21"),
    ("invoiceDate", "05-05-2025", "0005", "2025-05-05"),
    ("invoiceDate", "2025-04-21T10:30:00", "0005", "2025-04-21"),
    ("buyerRegistrationType", "Regd.", "0053", "Registered"),
    ("buyerRegistrationType", "un-registered", "0053", "Unregistered"),
]


@pytest.mark.parametrize("field,old,code,new", INVOICE_FIXES)
def test_invoice_fixes(invoice, field, old, code, new):
    broken = invoice | {field: old}
    assert first_error(broken) == (code, None)
    fix = propose(broken, code, None)
    assert (fix.path, fix.old, fix.new, fix.by) == ((field,), old, new, "code")
    assert fix.reason
    assert first_error(apply_fix(broken, fix)) is None


ITEM_FIXES = [
    ("item", {"salesTaxApplicable": 170.0}, "0104", "salesTaxApplicable", 180.0),
    ("third_item", {"salesTaxApplicable": 144.0}, "0102", "salesTaxApplicable", 180.0),
    ("reduced_item", {"extraTax": 0.0}, "0091", "extraTax", ""),
    ("item", {"valueSalesExcludingST": "1,000.00"}, "0300", "valueSalesExcludingST", 1000.0),
    ("item", {"valueSalesExcludingST": "Rs. 1,000"}, "0300", "valueSalesExcludingST", 1000.0),
    ("item", {"quantity": "2"}, "0300", "quantity", 2.0),
    ("item", {"valueSalesExcludingST": "1,00,000", "salesTaxApplicable": 18000.0}, "0300", "valueSalesExcludingST", 100000.0),
]


@pytest.mark.parametrize("base,change,code,field,new", ITEM_FIXES)
def test_item_fixes(invoice, item, request, base, change, code, field, new):
    broken = invoice | {"items": [item, request.getfixturevalue(base) | change]}
    assert first_error(broken) == (code, 2)
    fix = propose(broken, code, 2)
    assert (fix.path, fix.new) == (("items", 1, field), new)
    assert first_error(apply_fix(broken, fix)) is None


NEEDS_PERSON = [
    ("0002", None, {"buyerNTNCNIC": "12345-678901-3"}),  # a digit is missing
    ("0002", None, {"buyerNTNCNIC": "NTN 1234567"}),  # letters: not sure what was meant
    ("0002", None, {"buyerNTNCNIC": 1234567}),  # a number may have lost its first zero
    ("0005", None, {"invoiceDate": "05/04/2025"}),  # 5 April or 4 May
    ("0005", None, {"invoiceDate": "2025-02-30"}),
    ("0005", None, {"invoiceDate": "21/04/25"}),
    ("0005", None, {"invoiceDate": ""}),
    ("0005", None, {"invoiceDate": 45768}),
    ("0053", None, {"buyerRegistrationType": ""}),
    ("0053", None, {"buyerRegistrationType": "Active"}),
]


@pytest.mark.parametrize("code,item_number,change", NEEDS_PERSON)
def test_unsure_values_go_to_a_person(invoice, code, item_number, change):
    broken = invoice | change
    assert first_error(broken) == (code, item_number)
    assert propose(broken, code, item_number) is None


@pytest.mark.parametrize("value", [None, "", "two", -5, "-5", True, float("nan"), "1,00", "1.000,50", "12 34"])
def test_unsure_numbers_go_to_a_person(invoice, item, value):
    broken = invoice | {"items": [item | {"quantity": value}]}
    assert first_error(broken) == ("0300", 1)
    assert propose(broken, "0300", 1) is None


def test_extra_tax_with_a_real_amount_goes_to_a_person(invoice, reduced_item):
    broken = invoice | {"items": [reduced_item | {"extraTax": 25.0}]}
    assert propose(broken, "0091", 1) is None


def test_codes_for_ai_or_person_give_no_code_fix(invoice):
    for rule in load_rulebook().values():
        if rule.fixer != "code":
            assert propose(invoice, rule.code, 1 if rule.level == "item" else None) is None


def test_nothing_changes_in_the_original(invoice):
    broken = invoice | {"items": [invoice["items"][0] | {"salesTaxApplicable": 1.0}]}
    before = copy.deepcopy(broken)
    fixed = apply_fix(broken, propose(broken, "0104", 1))
    assert broken == before
    assert fixed != before


def test_old_fix_is_refused_when_the_invoice_has_changed(invoice):
    fix = Fix(("invoiceDate",), "21-Apr-2025", "2025-04-21", "why", "code")
    with pytest.raises(ValueError):
        apply_fix(invoice | {"invoiceDate": "22-Apr-2025"}, fix)


# ---- Sale type and rate

STANDARD, REDUCED = "Goods at Standard Rate (default)", "Goods at Reduced Rate"


def tractor(invoice, **changes):
    """In our list a tractor can be standard rate (18%) or reduced rate (10%)."""
    return invoice | {"items": [invoice["items"][0] | {"hsCode": "8701.9200", "productDescription": "Farm tractor"} | changes]}


def test_the_only_sale_type_or_rate_in_the_list_is_suggested(invoice):
    item = invoice["items"][0]
    first = propose(invoice | {"items": [item | {"saleType": REDUCED}]}, "0052", 1)
    second = propose(invoice | {"items": [item, item | {"rate": "17%"}]}, "0046", 2)
    assert (first.path, first.new, first.by) == (("items", 0, "saleType"), STANDARD, "code")
    assert (second.path, second.new, second.by) == (("items", 1, "rate"), "18%", "code")


@pytest.mark.parametrize("rate, answer", [("10%", REDUCED), ("18%", STANDARD)])
@pytest.mark.parametrize("typed", ["", None, "Goods", "tractors"])
def test_the_rate_decides_between_two_sale_types(invoice, typed, rate, answer):
    fix = propose(tractor(invoice, saleType=typed, rate=rate), "0013", 1)
    assert (fix.new, fix.by) == (answer, "code") and rate in fix.reason


@pytest.mark.parametrize("rate", ["", None, "17%", 10, ["10%"]])
def test_without_a_known_rate_a_person_chooses_the_sale_type(invoice, rate):
    assert propose(tractor(invoice, saleType="Goods", rate=rate), "0013", 1) is None


@pytest.mark.parametrize("typed, rate", [("Standard goods", "10%"), ("REDUCED rate", "18%")])
def test_a_rate_that_does_not_match_the_typed_words_goes_to_a_person(invoice, typed, rate):
    assert propose(tractor(invoice, saleType=typed, rate=rate), "0013", 1) is None


@pytest.mark.parametrize("hs_code", ["9999.9999", None, ["0101.2100"]])
def test_unknown_product_gives_no_sale_type_or_rate(invoice, hs_code):
    broken = tractor(invoice, hsCode=hs_code, saleType="?")
    assert propose(broken, "0013", 1) is propose(broken, "0052", 1) is propose(broken, "0046", 1) is None
