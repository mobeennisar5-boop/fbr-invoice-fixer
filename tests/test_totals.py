import json
from pathlib import Path

import pytest
from langgraph.types import Command

from fbr_fixer.graph import build_graph, question
from fbr_fixer.rulebook import load_rulebook
from fbr_fixer.totals import TOTAL, wrong_total

CONFIG = {"configurable": {"thread_id": "test"}}
FILES = [p for p in sorted((Path(__file__).parent.parent / "examples").glob("*.json")) if not p.stem.endswith("_fixed")]


@pytest.fixture
def with_total(invoice, item):
    """An invoice of 1,000 + 180 tax + 120 further tax, so the right total is 1,300."""
    return lambda total, **more: invoice | {"items": [item | {"totalValues": total} | more]}


def start(invoice):
    graph = build_graph()
    return graph, graph.invoke({"invoice": invoice}, CONFIG)


def reply(graph, **answer):
    return graph.invoke(Command(resume=answer), CONFIG)


@pytest.mark.parametrize("total, more, wrong", [
    (1300.0, {}, False), (1300.9, {}, False), (1299, {}, False),  # rounding
    (1180.0, {}, True), (1302.0, {}, True), (13000.0, {}, True),
    (0.0, {}, False),  # FBR's own sample has 0
    (1180.0, {"furtherTax": 0.0}, False), (1180.0, {"furtherTax": ""}, False), (1180.0, {"furtherTax": None}, False),
    (1350.0, {"extraTax": 30.0, "fedPayable": 20.0}, False),
    (1200.0, {"discount": 100.0}, False), (1300.0, {"discount": 100.0}, False), (1250.0, {"discount": 100.0}, True),
])
def test_what_is_a_wrong_total(with_total, total, more, wrong):
    assert wrong_total(with_total(total, **more), []) == (1 if wrong else None)


def test_total_is_not_an_fbr_code():
    assert TOTAL not in load_rulebook()


def test_a_wrong_total_is_asked_and_not_changed_alone(with_total):
    broken = with_total(1500.0)
    graph, result = start(broken)
    ask = question(result)
    assert (ask["kind"], ask["code"], ask["item"], ask["field"], ask["old"], ask["new"], ask["by"]) == ("approve", TOTAL, 1, "totalValues", 1500.0, 1300.0, "code")
    assert ask["reason"].startswith("Sales value 1,000.00 + sales tax 180.00 + further tax 120.00 = 1,300.00.")
    assert result["invoice"] == broken

    result = reply(graph, action="approve")
    assert result["status"] == "passed" and result["invoice"]["items"][0]["totalValues"] == 1300.0


@pytest.mark.parametrize("value", [1500.0, 1400.0])
def test_the_person_can_keep_or_type_another_total(with_total, value):
    graph, _ = start(with_total(1500.0))
    result = reply(graph, action="answer", value=value)
    assert result["status"] == "passed" and result["invoice"]["items"][0]["totalValues"] == value


def test_with_a_discount_the_app_does_not_choose(with_total):
    _, result = start(with_total(1500.0, discount=100.0))
    assert question(result)["kind"] == "answer"


def test_a_typed_total_that_is_no_number_is_asked_as_an_fbr_error(with_total):
    graph, _ = start(with_total(1500.0))
    assert question(reply(graph, action="answer", value="about 1500"))["code"] == "0300"


def test_every_item_is_asked(invoice, item):
    graph, result = start(invoice | {"items": [item | {"totalValues": t} for t in (5.0, 1300.0, 5.0)]})
    assert question(result)["item"] == 1
    assert question(reply(graph, action="answer", value=5.0))["item"] == 3
    assert reply(graph, action="approve")["status"] == "passed"


def test_fbr_errors_come_first_and_then_the_old_total(with_total):
    graph, result = start(with_total(1270.0, salesTaxApplicable=150.0))
    assert question(result)["code"] == "0104"
    ask = question(reply(graph, action="approve"))
    assert (ask["code"], ask["new"]) == (TOTAL, 1300.0)


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.stem)
def test_totals_in_the_examples(path):
    """Only the example with the wrong tax has an old total."""
    assert (wrong_total(json.loads(path.read_text(encoding="utf-8")), []) is None) or path.stem.startswith("0102")
