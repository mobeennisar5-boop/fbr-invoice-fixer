import json
from pathlib import Path

import pytest

from fbr_fixer import ai
from fbr_fixer.ai import Choice, ai_propose, allowed_answers

CASES = json.loads((Path(__file__).parent.parent / "evals" / "cases_dev.json").read_text(encoding="utf-8"))
STANDARD, REDUCED = "Goods at Standard Rate (default)", "Goods at Reduced Rate"


class FakeAI:
    """Stands in for a real model. It gives a ready answer, or fails if the answer is an error."""

    def __init__(self, answer):
        self.answer = answer
        self.seen = []

    def invoke(self, messages):
        self.seen.append(messages)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def says(value, reason="Because."):
    return FakeAI(Choice(value=value, reason=reason))


@pytest.fixture
def no_province(invoice):
    return invoice | {"buyerProvince": "", "buyerAddress": "House 5, Main Bazaar, Kotli"}


@pytest.fixture
def tractor(item):
    return item | {"hsCode": "8701.9200", "productDescription": "Farm tractor", "saleType": "", "rate": "10%"}


def test_good_answer_becomes_a_suggestion(no_province):
    model = says("Azad Jammu and Kashmir", " Kotli is in Azad Kashmir. ")
    fix = ai_propose(no_province, "0074", None, [("Fake", model)])
    assert (fix.path, fix.old, fix.new) == (("buyerProvince",), "", "Azad Jammu and Kashmir")
    assert (fix.reason, fix.by) == ("Kotli is in Azad Kashmir.", "ai")


@pytest.mark.parametrize("value", ["Kashmir", "azad jammu and kashmir", "", None])
def test_answer_outside_the_list_or_not_sure_is_thrown_away(no_province, value):
    assert ai_propose(no_province, "0074", None, [("Fake", says(value))]) is None


def test_backup_answers_when_the_main_model_is_down(no_province):
    models = [("Main", FakeAI(TimeoutError("too slow"))), ("Backup", says("Azad Jammu and Kashmir"))]
    assert ai_propose(no_province, "0074", None, models).new == "Azad Jammu and Kashmir"


def test_backup_is_not_asked_when_the_main_model_is_not_sure(no_province):
    backup = says("Punjab")
    assert ai_propose(no_province, "0074", None, [("Main", says(None)), ("Backup", backup)]) is None
    assert backup.seen == []


def test_both_models_down_gives_no_suggestion_and_says_so(no_province, caplog):
    models = [("Main", FakeAI(TimeoutError("too slow"))), ("Backup", FakeAI(None))]
    assert ai_propose(no_province, "0074", None, models) is None
    assert "Main" in caplog.text and "Backup" in caplog.text


@pytest.mark.parametrize("models, why", [
    ([], "off"), ([("Main", FakeAI(TimeoutError()))], "down"), ([("Main", says(None))], "not sure"),
    ([("Main", says("Mars"))], "off list"), ([("Main", says("Punjab"))], None),
])
def test_reports_why_there_is_no_suggestion(no_province, models, why):
    told = []
    ai_propose(no_province, "0074", None, models, told.append)
    assert told == ([why] if why else [])


def test_no_keys_gives_no_suggestion(no_province):
    assert ai_propose(no_province, "0074", None, []) is None


def test_buyer_details_never_reach_the_ai(no_province, item):
    private = {"buyerNTNCNIC": "1112223334445", "buyerBusinessName": "Secret Buyer"}
    model = says(None)
    ai_propose(no_province | private, "0074", None, [("Fake", model)])
    ai_propose(no_province | private | {"items": [item | {"uoM": "pcs"}]}, "0099", 1, [("Fake", model)])
    sent = str(model.seen)
    assert len(model.seen) == 2 and "Kotli" in sent and "pcs" in sent
    for secret in ("1112223334445", "Secret Buyer", "House 5", "Main Bazaar", "9000001", "Company 8"):
        assert secret not in sent


def test_address_without_a_comma_is_not_sent(invoice):
    model = says(None)
    ai_propose(invoice | {"sellerProvince": "", "sellerAddress": "House 5 Kotli"}, "0073", None, [("Fake", model)])
    assert "House 5" not in str(model.seen)


def test_only_one_sale_type_or_rate_needs_no_ai(invoice, item):
    model = says("anything")
    wrong_type = invoice | {"items": [item | {"saleType": REDUCED}]}
    wrong_rate = invoice | {"items": [item, item | {"rate": "17%"}]}
    first = ai_propose(wrong_type, "0052", 1, [("Fake", model)])
    second = ai_propose(wrong_rate, "0046", 2, [("Fake", model)])
    assert (first.path, first.new, first.by) == (("items", 0, "saleType"), STANDARD, "code")
    assert (second.path, second.new, second.by) == (("items", 1, "rate"), "18%", "code")
    assert model.seen == []


def test_two_possible_sale_types_go_to_the_ai(invoice, tractor):
    model = says(REDUCED)
    fix = ai_propose(invoice | {"items": [tractor]}, "0013", 1, [("Fake", model)])
    assert (fix.new, fix.by) == (REDUCED, "ai")
    assert "10%" in str(model.seen)


def test_a_unit_goes_to_the_ai_even_with_one_answer(invoice, item):
    # "KG" does not mean "pieces", so the only answer in the list is not always right.
    model = says(None)
    assert ai_propose(invoice | {"items": [item | {"uoM": "KG"}]}, "0099", 1, [("Fake", model)]) is None
    assert len(model.seen) == 1


@pytest.mark.parametrize("hs_code", ["9999.9999", None, ["0101.2100"]])
def test_unknown_product_has_no_allowed_answers(invoice, item, hs_code):
    model = says(STANDARD)
    broken = invoice | {"items": [item | {"hsCode": hs_code, "saleType": "?"}]}
    assert ai_propose(broken, "0013", 1, [("Fake", model)]) is None
    assert model.seen == []


def test_every_known_answer_is_in_the_allowed_list():
    checked = 0
    for case in CASES:
        for error in case["errors"]:
            code, item, field = error["code"], error["item"], error["field"]
            if case["needs_person"] or code not in ("0013", "0046", "0052", "0073", "0074", "0099"):
                continue
            right = case["expected_invoice"]
            holder = right if item is None else right["items"][item - 1]
            assert holder[field] in allowed_answers(case["invoice"], code, item), case["id"]
            checked += 1
    assert checked == 15


def test_models_follow_the_keys(monkeypatch, real_get_models):
    pytest.importorskip("langchain_google_genai")
    pytest.importorskip("langchain_groq")
    for name in ("GEMINI_API_KEY", "GROQ_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    assert real_get_models() == []
    monkeypatch.setenv("GROQ_API_KEY", "not-a-real-key")
    assert [name for name, _ in real_get_models()] == ["Groq"]
    monkeypatch.setenv("GEMINI_API_KEY", "not-a-real-key")
    assert [name for name, _ in real_get_models()] == ["Gemini", "Groq"]


def test_tests_can_never_call_a_real_model():
    assert ai.get_models() == []


BOXES = {"hsCode": "4819.1000", "productDescription": "Paper boxes"}


@pytest.mark.parametrize("blank", ["", "  ", None])
def test_empty_unit_with_two_possible_units_is_not_sent_to_the_ai(invoice, item, blank):
    model, told = says("Numbers, pieces, units"), []
    assert ai_propose(invoice | {"items": [item | BOXES | {"uoM": blank}]}, "0099", 1, [("Fake", model)], told.append) is None
    assert model.seen == [] and told == ["empty"]


def test_empty_sale_type_is_sent_only_when_there_is_a_rate(invoice, tractor):
    model, told = says(REDUCED), []
    assert ai_propose(invoice | {"items": [tractor | {"rate": ""}]}, "0013", 1, [("Fake", model)], told.append) is None
    assert model.seen == [] and told == ["empty"]
    assert ai_propose(invoice | {"items": [tractor]}, "0013", 1, [("Fake", model)]).new == REDUCED


def test_unclear_unit_is_still_sent_to_the_ai(invoice, item):
    model = says(None)
    ai_propose(invoice | {"items": [item | BOXES | {"uoM": "1 lot"}]}, "0099", 1, [("Fake", model)])
    assert len(model.seen) == 1


def test_empty_province_is_still_sent_because_the_city_can_tell(no_province):
    model = says("Azad Jammu and Kashmir")
    assert ai_propose(no_province, "0074", None, [("Fake", model)]) and len(model.seen) == 1
