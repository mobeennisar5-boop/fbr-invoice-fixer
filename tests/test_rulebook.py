from collections import Counter

import pytest

from fbr_fixer.checker import validate
from fbr_fixer.rulebook import for_purchases, load_help, load_reference, load_rulebook, read_code

CODES = set("0001 0002 0005 0009 0013 0019 0046 0052 0053 0058 0073 0074 0090 0091 0099 0102 0104 0300".split())


def test_has_exactly_the_approved_codes():
    rules = load_rulebook()
    assert set(rules) == CODES
    assert all(rule.code == code for code, rule in rules.items())


def test_who_fixes_what():
    assert Counter(r.fixer for r in load_rulebook().values()) == {"code": 10, "ai": 3, "person": 5}


def test_every_rule_points_to_the_fbr_document():
    for rule in load_rulebook().values():
        assert 36 <= rule.page <= 41
        assert rule.title and rule.message and rule.meaning and rule.field
        assert rule.level in ("invoice", "item")


def test_products_only_use_supported_sale_types():
    ref = load_reference()
    for code, product in ref["products"].items():
        assert product["uoms"] and product["source"], code
        assert product["sale_types"], code
        assert set(product["sale_types"]) <= set(ref["sale_types"]), code
        assert all(product["sale_types"].values()), code


def test_each_supported_sale_type_has_a_product():
    ref = load_reference()
    used = {s for p in ref["products"].values() for s in p["sale_types"]}
    assert used == set(ref["sale_types"])


# ---- Help for people who only have the code

# FBR's document, version 1.12: section 7 (sales) and section 8 (purchases), by page
PAGES = {
    36: "0001 0002 0003 0005 0006 0007 0008 0009 0010 0011 0012 0013 0018 0019 0020 0021",
    37: "0022 0023 0024 0026 0027 0028 0029 0030 0031 0032 0034 0035 0036 0037 0039 0041",
    38: "0042 0043 0044 0046 0050 0052 0053 0055 0056 0057 0058 0073 0074",
    39: "0064 0067 0068 0070 0071 0077 0078 0079 0080 0081 0082 0083 0085 0086 0087 0088 0089 0090 0091 0092 0093 0095",
    40: "0096 0097 0098 0099 0100 0101 0102 0103 0104 0105 0106 0107 0108 0109 0111 0113 0300",
    41: "0401 0402",
    42: "0156 0157 0158 0159 0160 0161 0162 0163 0164 0165 0166 0167 0168 0169 0170 0171",
    43: "0172 0173 0174 0175 0176 0177",
}


def test_every_code_in_the_fbr_document_has_help():
    pages = {code: page for page, codes in PAGES.items() for code in codes.split()}
    assert len(pages) == 108
    assert {code: h.page for code, h in load_help().items()} == pages


def test_help_is_complete():
    for code, h in load_help().items():
        assert len(h.steps) == 3 and all(step.endswith((".", "?")) for step in h.steps), code
        assert h.title and h.meaning.endswith(".") and (h.where or h.field), code


def test_names_of_fields_are_from_the_fbr_format(invoice, item):
    known = set(invoice) | set(item) | {"invoiceRefNo", "sroScheduleNo", "sroItemSerialNo"}
    for code, h in load_help().items():
        assert not h.field or not h.field.isidentifier() or h.field in known, code


def test_purchase_codes():
    purchases = [code for code in load_help() if for_purchases(code)]
    assert len(purchases) == 22 and " ".join(purchases) == PAGES[42] + " " + PAGES[43]


@pytest.mark.parametrize("typed, code", [("0052", "0052"), ("52", "0052"), ("Error 0052: something", "0052"), (" 9 ", "0009"), ("0012", "0012"),
                                         ("hello", ""), ("", ""), ("123456789", "")])
def test_code_is_read_from_what_people_type(typed, code):
    assert read_code(typed) == code


ON_INVOICE = ["0001", "0002", "0005", "0009", "0053", "0073", "0074"]
ON_ITEM = ["0013", "0019", "0046", "0099", "0104", "0300"]


@pytest.mark.parametrize("code", ON_INVOICE + ON_ITEM)
def test_examples_agree_with_our_checker(invoice, item, code):
    """The wrong example gives this very error, and the right one does not."""
    rule, h = load_rulebook()[code], load_help()[code]
    field = "quantity" if code == "0300" else rule.field

    def found(value):
        if code == "0104":
            value = float(value)
        if code == "0300" and value.isdigit():
            value = int(value)
        broken = invoice | {field: value} if code in ON_INVOICE else invoice | {"items": [item | {field: value}]}
        reply = validate(broken)["validationResponse"]
        return reply.get("errorCode") or reply["invoiceStatuses"][0]["errorCode"]

    assert found(h.wrong) == code
    assert found(h.right) == ""


@pytest.mark.parametrize("code", ["0012", "0042", "0043", "0108", "0113"])
def test_examples_of_the_other_codes(invoice, code):
    """Our checker has another number for these mistakes, but it must agree on what is wrong and what is right."""
    h = load_help()[code]
    status = [validate(invoice | {h.field: value})["validationResponse"]["status"] for value in (h.wrong, h.right)]
    assert status == ["Invalid", "Valid"]
