from collections import Counter

import pytest

from fbr_fixer.checker import validate
from fbr_fixer.rulebook import help_code, load_help, load_reference, load_rulebook, read_code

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

def test_every_code_has_complete_help():
    help_ = load_help()
    assert set(help_) == CODES
    for code, h in help_.items():
        assert len(h.steps) == 3 and all(step.endswith(".") for step in h.steps), code
        assert h.wrong != h.right, code


def test_other_codes_with_the_same_fix_are_not_ours():
    also = [code for h in load_help().values() for code in h.also]
    assert sorted(also) == ["0012", "0020", "0044"] and not set(also) & CODES


@pytest.mark.parametrize("typed, code", [("0052", "0052"), ("52", "0052"), ("Error 0052: something", "0052"), (" 9 ", "0009"), ("0012", "0012"),
                                         ("hello", ""), ("", ""), ("123456789", "")])
def test_code_is_read_from_what_people_type(typed, code):
    assert read_code(typed) == code


def test_same_fix_and_unknown_codes():
    assert (help_code("0052"), help_code("0012"), help_code("0402"), help_code("")) == ("0052", "0053", None, None)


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
