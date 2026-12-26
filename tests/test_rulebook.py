from collections import Counter

from fbr_fixer.rulebook import load_reference, load_rulebook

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
