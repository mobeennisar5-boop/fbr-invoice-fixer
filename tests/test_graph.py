import copy
import json
from pathlib import Path

import pytest
from langgraph.types import Command

from fbr_fixer.fixes import Fix
from fbr_fixer.graph import MAX_TRIES, build_graph, question

CASES = json.loads((Path(__file__).parent.parent / "evals" / "cases_dev.json").read_text(encoding="utf-8"))
CONFIG = {"configurable": {"thread_id": "test"}}


def start(graph, invoice):
    return graph.invoke({"invoice": invoice}, CONFIG)


def reply(graph, **answer):
    return graph.invoke(Command(resume=answer), CONFIG)


def test_good_invoice_passes_without_asking(invoice):
    result = start(build_graph(), invoice)
    assert result["status"] == "passed"
    assert question(result) is None
    assert result["history"] == []


def test_waits_for_approval_and_then_passes(invoice):
    graph = build_graph()
    broken = invoice | {"buyerNTNCNIC": "12345-6789012-3"}
    result = start(graph, broken)
    asked = question(result)
    assert (asked["kind"], asked["code"], asked["field"]) == ("approve", "0002", "buyerNTNCNIC")
    assert (asked["old"], asked["new"], asked["by"]) == ("12345-6789012-3", "1234567890123", "code")
    assert asked["meaning"] and asked["reason"]
    assert result["invoice"] == broken  # nothing has changed yet

    result = reply(graph, action="approve")
    assert result["status"] == "passed"
    assert result["invoice"]["buyerNTNCNIC"] == "1234567890123"
    assert [(h["code"], h["decision"]) for h in result["history"]] == [("0002", "approve")]


def test_reject_hands_over_and_changes_nothing(invoice):
    graph = build_graph()
    broken = invoice | {"invoiceDate": "21-Apr-2025"}
    start(graph, broken)
    result = reply(graph, action="reject")
    assert result["status"] == "handed_over"
    assert result["invoice"] == broken
    assert result["history"][-1]["decision"] == "reject"


def test_missing_value_is_asked_for_not_made_up(invoice):
    graph = build_graph()
    result = start(graph, invoice | {"buyerNTNCNIC": ""})
    asked = question(result)
    assert (asked["kind"], asked["code"]) == ("answer", "0009")
    assert "new" not in asked
    result = reply(graph, action="answer", value="8000001")
    assert result["status"] == "passed"
    assert result["history"][-1]["by"] == "person"


def test_person_can_type_a_different_value(invoice):
    graph = build_graph()
    start(graph, invoice | {"invoiceDate": "21-Apr-2025"})
    result = reply(graph, action="answer", value="2025-04-22")
    assert result["status"] == "passed"
    assert result["invoice"]["invoiceDate"] == "2025-04-22"


@pytest.mark.parametrize("bad", [
    {"action": "approve"}, {"action": "maybe"}, {}, {"action": "answer"}, {"action": "answer", "value": "  "},
])
def test_unclear_reply_is_asked_again(invoice, bad):
    graph = build_graph()
    start(graph, invoice | {"buyerNTNCNIC": ""})
    result = graph.invoke(Command(resume=bad or "?"), CONFIG)
    assert question(result)["problem"]
    assert result["history"] == []
    assert reply(graph, action="answer", value="8000001")["status"] == "passed"


def test_hands_over_after_three_failed_tries_on_one_error(invoice):
    graph = build_graph()
    result = start(graph, invoice | {"buyerNTNCNIC": ""})
    for n in range(MAX_TRIES):
        assert question(result), n
        result = reply(graph, action="answer", value=f"bad-{n}")
    # The first answer turns 0009 into 0002, so count tries on 0002 from here.
    while question(result):
        result = reply(graph, action="answer", value="still bad")
    assert result["status"] == "handed_over"
    assert sum(h["code"] == "0002" for h in result["history"]) == MAX_TRIES == 3


def test_many_different_errors_are_all_fixed(invoice, item, reduced_item, third_item):
    items = [item | {"salesTaxApplicable": float(n)} for n in range(8)]
    items += [reduced_item | {"extraTax": 0.0}, third_item | {"salesTaxApplicable": 1.0}]
    broken = invoice | {"invoiceDate": "21-Apr-2025", "buyerNTNCNIC": "12345-6789012-3", "items": items}
    graph = build_graph()
    result = start(graph, broken)
    while question(result):
        result = reply(graph, action="approve")
    assert result["status"] == "passed"
    assert len(result["history"]) == 12


def test_ai_is_only_used_for_ai_codes(invoice, item):
    calls = []

    def fake_ai(inv, code, item_number):
        calls.append(code)
        return Fix(("items", item_number - 1, "uoM"), "pcs", "Numbers, pieces, units", "pcs means pieces", "ai")

    graph = build_graph(fake_ai)
    broken = invoice | {"invoiceDate": "21-Apr-2025", "items": [item | {"uoM": "pcs"}]}
    start(graph, broken)
    result = reply(graph, action="approve")
    assert (question(result)["by"], question(result)["new"]) == ("ai", "Numbers, pieces, units")
    assert reply(graph, action="approve")["status"] == "passed"
    assert calls == ["0099"]


def test_ai_with_no_answer_asks_the_person(invoice, item):
    graph = build_graph(lambda *_: None)
    result = start(graph, invoice | {"items": [item | {"uoM": "pcs"}]})
    assert question(result)["kind"] == "answer"


def test_unknown_product_code_asks_for_the_product_code(invoice, item):
    asked = question(start(build_graph(), invoice | {"items": [item | {"hsCode": "9999.9999"}]}))
    assert (asked["code"], asked["field"], asked["item"]) == ("0052", "hsCode", 1)


@pytest.mark.parametrize("where", ["_item_error", "_invoice_error"])
def test_code_missing_from_the_rule_book_goes_to_a_person(invoice, monkeypatch, where):
    reply_with = ("9999", "") if where == "_item_error" else "9999"
    monkeypatch.setattr(f"fbr_fixer.checker.{where}", lambda _: reply_with)
    asked_ai = []
    result = start(build_graph(lambda *args: asked_ai.append(args)), invoice)
    assert result["status"] == "handed_over"
    assert "9999" in result["message"] and "rule book" in result["message"]
    assert result["invoice"] == invoice and asked_ai == []


def test_unsupported_invoice_stops_with_a_reason(invoice):
    result = start(build_graph(), invoice | {"invoiceType": "Debit Note"})
    assert result["status"] == "unsupported"
    assert "sale invoices" in result["message"]


def test_nan_can_be_replaced(invoice, item):
    graph = build_graph()
    assert question(start(graph, invoice | {"items": [item | {"quantity": float("nan")}]}))["field"] == "quantity"
    assert reply(graph, action="answer", value=3)["status"] == "passed"


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["id"])
def test_known_cases_with_a_careful_person(case):
    """Code suggests what it can. The person approves it, or types the known answer."""
    graph = build_graph()
    original = copy.deepcopy(case["invoice"])
    result = start(graph, case["invoice"])
    seen = []
    while asked := question(result):
        seen.append({k: asked[k] for k in ("code", "item", "field")})
        if case["needs_person"]:
            assert asked["kind"] == "answer"
            return
        answers = case["expected_invoice"]
        answers = answers if asked["item"] is None else answers["items"][asked["item"] - 1]
        if asked["kind"] == "approve":
            assert asked["new"] == answers[asked["field"]]
            result = reply(graph, action="approve")
        else:
            result = reply(graph, action="answer", value=answers[asked["field"]])
    assert result["status"] == "passed"
    assert result["invoice"] == case["expected_invoice"]
    assert seen == case["errors"]
    assert case["invoice"] == original


def test_too_long_answer_is_asked_again(invoice):
    graph = build_graph()
    start(graph, invoice | {"buyerNTNCNIC": ""})
    result = reply(graph, action="answer", value="1" * 501)
    assert "500" in question(result)["problem"] and result["history"] == []


def test_product_code_that_is_a_list_asks_the_person(invoice, item):
    ask = question(start(build_graph(), invoice | {"items": [item | {"hsCode": ["0101.2100"]}]}))
    assert (ask["kind"], ask["field"]) == ("answer", "hsCode")


# ---- The same mistake in many items

PIECES = "Numbers, pieces, units"


def boxes(invoice, item, units):
    return invoice | {"items": [item | {"uoM": unit} for unit in units]}


def test_one_answer_can_fix_all_items_with_the_same_mistake(invoice, item):
    graph = build_graph()
    ask = question(start(graph, boxes(invoice, item, ["box", PIECES, " Box", "BOX", "sack"])))
    assert ask["same"] == [1, 3, 4]
    result = reply(graph, action="answer", value=PIECES, all=True)
    assert [i["uoM"] for i in result["invoice"]["items"]] == [PIECES] * 4 + ["sack"]
    assert [(h["item"], h["old"], h["new"], h["by"]) for h in result["history"]] == \
        [(1, "box", PIECES, "person"), (3, " Box", PIECES, "person"), (4, "BOX", PIECES, "person")]
    assert (question(result)["item"], question(result)["same"]) == (5, [])


def test_one_approval_can_fix_all_items(invoice, item):
    graph = build_graph()
    ask = question(start(graph, invoice | {"items": [item | {"rate": "17%"}] * 3}))
    assert (ask["kind"], ask["new"], ask["same"]) == ("approve", "18%", [1, 2, 3])
    result = reply(graph, action="approve", all=True)
    assert result["status"] == "passed" and len(result["history"]) == 3
    assert {h["decision"] for h in result["history"]} == {"approve"}


def test_without_all_only_one_item_changes(invoice, item):
    graph = build_graph()
    start(graph, boxes(invoice, item, ["box"] * 3))
    result = reply(graph, action="answer", value=PIECES)
    assert [i["uoM"] for i in result["invoice"]["items"]] == [PIECES, "box", "box"]
    assert question(result)["same"] == [2, 3]


@pytest.mark.parametrize("other", [{"hsCode": "4819.1000"}, {"uoM": "sack"}, {"uoM": ""}])
def test_different_items_are_not_the_same_mistake(invoice, item, other):
    items = [item | {"uoM": "box"}, item | {"uoM": "box"} | other]
    assert question(start(build_graph(), invoice | {"items": items}))["same"] == []


def test_amounts_are_always_fixed_one_by_one(invoice, item):
    """Each item has its own tax, so one answer cannot be right for all."""
    ask = question(start(build_graph(), invoice | {"items": [item | {"salesTaxApplicable": 5.0}] * 2}))
    assert ask["code"] == "0104" and ask["same"] == []


def test_all_is_refused_when_there_is_nothing_to_group(invoice, item):
    graph = build_graph()
    start(graph, boxes(invoice, item, ["box"]))
    result = reply(graph, action="answer", value=PIECES, all=True)
    assert question(result)["problem"] and result["history"] == []
