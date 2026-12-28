import copy
from collections import Counter

import pytest

from evals.build_cases import SETS, load_cases
from fbr_fixer.ai import ai_propose
from fbr_fixer.checker import validate
from fbr_fixer.fixes import apply_fix, propose
from fbr_fixer.rulebook import load_rulebook

DEV, HIDDEN = load_cases("dev"), load_cases("hidden")
CASES = DEV + HIDDEN
RULES = load_rulebook()
all_cases = pytest.mark.parametrize("case", CASES, ids=lambda c: c["id"])


def first_error(invoice):
    body = validate(invoice)["validationResponse"]
    if body["invoiceStatuses"] is None:
        return body["errorCode"], None
    return next(((s["errorCode"], int(s["itemSNo"])) for s in body["invoiceStatuses"] if s["errorCode"]), None)


def holder(invoice, item):
    return invoice if item is None else invoice["items"][item - 1]


def test_mix_of_cases():
    assert len(CASES) == len({c["id"] for c in CASES})
    assert Counter(c["kind"] for c in DEV) == {"single": 21, "multi": 6, "person": 6, "unsure": 4}
    assert Counter(c["kind"] for c in HIDDEN) == {"single": 10, "unsure": 5, "multi": 3, "person": 2}
    assert {c["invoice"]["scenarioId"] for c in DEV} == {"SN001", "SN002", "SN005", "SN008"}


def test_hidden_mistakes_are_not_copies_of_the_practice_ones():
    def mistakes(cases):
        return {(e["code"], str(holder(c["invoice"], e["item"])[e["field"]]).casefold(), c["invoice"]["buyerAddress"])
                for c in cases for e in c["errors"]}

    assert not mistakes(DEV) & mistakes(HIDDEN)


def test_hidden_set_asks_the_ai_thirteen_questions():
    """It was 14 in the final exam. Since update 10.8 the app itself sees that an address has no city."""
    asked = []
    for case in HIDDEN:
        error = case["errors"][0]
        if RULES[error["code"]].fixer == "ai":
            told = []
            ai_propose(case["invoice"], error["code"], error["item"], [], told.append)
            asked += told
    assert sorted(asked) == ["no city"] + ["off"] * 13


def test_every_fixable_code_is_covered():
    fixable = {code for code, rule in RULES.items() if rule.fixer != "person"}
    assert {c["errors"][0]["code"] for c in DEV if c["kind"] == "single"} == fixable


@pytest.mark.parametrize("name", SETS)
def test_files_are_up_to_date(name):
    assert SETS[name]() == load_cases(name)


@all_cases
def test_checker_finds_the_errors_in_order(case):
    """Fix one error at a time with the known answer. Each round must show the next expected error."""
    invoice = copy.deepcopy(case["invoice"])
    for error in case["errors"]:
        assert first_error(invoice) == (error["code"], error["item"])
        if case["needs_person"]:
            return
        answer = holder(case["expected_invoice"], error["item"])[error["field"]]
        holder(invoice, error["item"])[error["field"]] = answer
    assert first_error(invoice) is None
    assert invoice == case["expected_invoice"]


@all_cases
def test_person_cases_have_no_answer_and_no_code_fix(case):
    error = case["errors"][0]
    assert case["needs_person"] == (case["expected_invoice"] is None)
    if case["needs_person"]:
        assert propose(case["invoice"], error["code"], error["item"]) is None


@all_cases
def test_normal_code_gives_the_known_answer_or_stays_silent(case):
    """Code must fix every error marked "code" correctly, and must not touch the others."""
    if case["needs_person"]:
        return
    invoice = copy.deepcopy(case["invoice"])
    for error in case["errors"]:
        fix = propose(invoice, error["code"], error["item"])
        answer = holder(case["expected_invoice"], error["item"])[error["field"]]
        if RULES[error["code"]].fixer == "code":
            assert fix.new == answer
            invoice = apply_fix(invoice, fix)
        else:
            assert fix is None
            holder(invoice, error["item"])[error["field"]] = answer
    assert invoice == case["expected_invoice"]
