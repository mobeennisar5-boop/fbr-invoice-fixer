import json
from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from fbr_fixer import ai
from fbr_fixer.checker import validate
from fbr_fixer.excel import read_excel, template, to_excel

APP = str(Path(__file__).parent.parent / "app.py")
AJK = "Azad Jammu and Kashmir"


class FakeAI:
    """Knows that Kotli is in Azad Kashmir, and is not sure about anything else."""

    def invoke(self, messages):
        sure = "Kotli" in str(messages)
        return ai.Choice(value=AJK if sure else None, reason="Kotli is in Azad Kashmir." if sure else "Not clear.")


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setattr("fbr_fixer.screen.PAUSE", 0)
    st.cache_resource.clear()  # the remembered AI answers
    return AppTest.from_file(APP, default_timeout=30)


@pytest.fixture
def with_ai(monkeypatch):
    monkeypatch.setattr(ai, "get_models", lambda: [("Fake", FakeAI())])


def text(at):
    assert not at.exception
    return " ".join(h.proto.body for h in at.get("html"))


def press(at, key):
    return at.button(key=key).click().run()


def start(at, example="Three mistakes"):
    at.run()
    at.radio(key="example").set_value(example).run()
    return press(at, "check")


def own_file(at, content, name="my.json", fake=True):
    at.run()
    at.radio(key="source").set_value("Use my own file").run()
    at.file_uploader(key="file").set_value((name, content, "application/json")).run()
    return at.toggle(key="fake").set_value(True).run() if fake else at


def test_three_mistakes_from_start_to_download(app, with_ai):
    at = start(app)
    assert "The date is written the wrong way" in text(at) and "2025-10-17" in text(at)
    press(at, "approve")
    assert AJK in text(at) and "Kotli is in Azad Kashmir." in text(at)
    press(at, "approve")
    assert "The AI was not sure" in text(at)
    assert at.button(key="save").disabled  # nothing is chosen for the person
    at.radio(key="pick_3").set_value("Numbers, pieces, units").run()
    press(at, "save")
    assert "This invoice now passes the practice check" in text(at) and "You decided all 3 changes" in text(at)
    download = at.download_button(key="download")
    assert download.proto.label == "Download fixed invoice"
    fixed = at.session_state.result["invoice"]
    assert validate(fixed)["validationResponse"]["status"] == "Valid"
    assert (fixed["invoiceDate"], fixed["buyerProvince"]) == ("2025-10-17", AJK)


def test_nothing_changes_before_approval(app):
    at = start(app)
    assert at.session_state.result["invoice"]["invoiceDate"] == "17-Oct-2025"
    assert at.session_state.result["history"] == []


@pytest.mark.parametrize("example", ["Three mistakes", "Empty province", "Laptops sold by KG", "Tax on the wrong price"])
def test_circles_on_the_start_screen_are_the_real_mistakes(app, with_ai, example):
    app.run().radio(key="example").set_value(example).run()
    shown = text(app).count('class="ring"')
    at = press(app, "check")
    steps = 0
    while at.session_state.phase == "fix":
        steps += 1
        if "approve" in [b.key for b in at.button]:
            press(at, "approve")
        else:
            at.radio(key=f"pick_{at.session_state.step}").set_value("Numbers, pieces, units").run()
            press(at, "save")
    assert at.session_state.phase == "done" and steps == shown


def test_reject_stops_and_gives_no_file(app):
    at = press(start(app), "approve")
    press(at, "reject")
    assert "You stopped before the end" in text(at) and "17-Oct-2025" in text(at)
    assert len(at.get("download_button")) == 0
    press(at, "again")
    assert at.session_state.phase == "fix" and at.session_state.result["history"] == []


def test_person_can_use_a_different_value(app, with_ai):
    at = start(app, "Empty province")
    press(at, "save")
    assert "Choose a value first" in text(at)
    at.selectbox(key="pick_1").set_value("Punjab").run()
    press(at, "save")
    assert at.session_state.result["invoice"]["buyerProvince"] == "Punjab"
    assert "You" in text(at)


def test_refused_value_is_asked_again(app):
    at = start(app)
    at.text_input(key="typed_1").set_value("someday").run()
    press(at, "save")
    assert at.session_state.phase == "fix" and "someday” was not accepted" in text(at)


def test_unit_outside_the_list_is_refused_before_it_is_used(app, with_ai):
    at = start(app, "Laptops sold by KG")
    at.radio(key="pick_1").set_value("Another value").run()
    press(at, "save")
    assert "Type a value first" in text(at)
    at.text_input(key="typed_1").set_value("box").run()
    press(at, "save")
    assert "does not accept “box”" in text(at) and at.session_state.result["history"] == []


def test_without_a_key_the_screen_does_not_blame_the_ai(app):
    at = start(app, "Laptops sold by KG")
    assert "The AI is switched off" in text(at) and "not sure" not in text(at)


def test_ai_that_is_down_is_named(app, monkeypatch):
    class Broken:
        def invoke(self, _messages):
            raise TimeoutError

    monkeypatch.setattr(ai, "get_models", lambda: [("Fake", Broken())])
    assert "The AI could not answer" in text(start(app, "Laptops sold by KG"))


def test_own_file_needs_the_fake_switch(app, invoice):
    at = own_file(app, json.dumps(invoice).encode(), fake=False)
    assert at.button(key="check").disabled
    at.toggle(key="fake").set_value(True).run()
    assert not at.button(key="check").disabled


def test_own_file_can_be_fixed(app, invoice, third_item):
    broken = invoice | {"items": [third_item | {"fixedNotifiedValueOrRetailPrice": 0.0}]}
    at = press(own_file(app, json.dumps(broken).encode("utf-8-sig")), "check")
    assert "The retail price is missing" in text(at) and "never makes up" in text(at)
    at.text_input(key="typed_1").set_value("1,000").run()
    press(at, "save")
    assert at.session_state.result["invoice"]["items"][0]["fixedNotifiedValueOrRetailPrice"] == 1000.0
    assert at.session_state.phase == "done"


def test_good_file_passes_and_has_nothing_to_download(app, invoice):
    at = press(own_file(app, json.dumps(invoice).encode()), "check")
    assert "already passes" in text(at) and len(at.get("download_button")) == 0


@pytest.mark.parametrize("content", [b"{not json", b"\xff\xfe\x00", b""])
def test_file_that_is_not_json_gives_one_clear_line(app, content):
    at = press(own_file(app, content), "check")
    assert at.session_state.phase == "start" and "not proper JSON" in text(at)


@pytest.mark.parametrize("content", [b"[]", b"5", b'{"invoiceType": "Debit Note"}', b'{"invoiceType": "Sale Invoice", "items": [1]}'])
def test_unsupported_file_says_why(app, content):
    at = press(own_file(app, content), "check")
    assert "cannot check this invoice" in text(at)


def test_crash_goes_back_to_the_start_with_a_message(app, monkeypatch):
    def boom(_invoice):
        raise RuntimeError("secret detail")

    monkeypatch.setattr("fbr_fixer.graph.validate", boom)
    at = start(app)
    assert at.session_state.phase == "start" and "Something went wrong" in text(at) and "secret detail" not in text(at)


def test_real_extra_tax_is_not_removed(app, invoice, reduced_item):
    at = press(own_file(app, json.dumps(invoice | {"items": [reduced_item | {"extraTax": 50.0}]}).encode()), "check")
    assert "check with the seller" in text(at) and "save" not in [b.key for b in at.button]


def test_page_says_it_is_simulated(app):
    assert "simulated" in text(app.run()).lower()


def test_excel_file_is_fixed_and_comes_back_as_excel(app):
    broken = read_excel(template()) | {"invoiceDate": "17-Oct-2025"}
    at = press(own_file(app, to_excel(broken), name="My Shop.xlsx"), "check")
    assert "The date is written the wrong way" in text(at)
    press(at, "approve")
    assert at.session_state.phase == "done"
    assert at.session_state.result["invoice"] == broken | {"invoiceDate": "2025-10-17"}
    assert [d.key for d in at.get("download_button")] == ["download_excel", "download"]


def test_json_file_comes_back_as_json_only(app):
    at = press(press(start(app, "Tax on the wrong price"), "approve"), "approve")
    assert [d.key for d in at.get("download_button")] == ["download"]


def test_example_after_an_excel_file_is_json_again(app):
    at = press(own_file(app, template(), name="a.xlsx"), "check")
    press(at, "restart")
    at.radio(key="source").set_value("Try an example").run()
    at.radio(key="example").set_value("Tax on the wrong price").run()
    press(press(press(at, "check"), "approve"), "approve")
    assert [d.key for d in at.get("download_button")] == ["download"]


@pytest.mark.parametrize("name, content", [("a.xlsx", b"{}"), ("a.XLSX", b"hello")])
def test_broken_excel_file_gives_one_clear_line(app, name, content):
    at = press(own_file(app, content, name=name), "check")
    assert at.session_state.phase == "start" and "not a proper Excel file" in text(at)


def test_template_and_sample_can_be_downloaded(app):
    app.run()
    assert len(app.get("download_button")) == 0
    app.radio(key="source").set_value("Use my own file").run()
    assert [d.key for d in app.get("download_button")] == ["template", "sample"]


def test_uploaded_invoices_are_never_traced(app, monkeypatch, invoice):
    from langsmith.utils import tracing_is_enabled

    monkeypatch.setenv("LANGSMITH_TRACING", "true")  # LangSmith's own guide tells people to set this
    traced = []

    class Model:
        def invoke(self, _messages):
            traced.append(tracing_is_enabled())
            return ai.Choice(value="Sindh", reason="r")

    monkeypatch.setattr(ai, "get_models", lambda: [("Fake", Model())])
    at = press(own_file(app, json.dumps(invoice | {"sellerProvince": "Karachi", "invoiceDate": "21-Apr-2025"}).encode()), "check")
    press(press(at, "approve"), "approve")
    assert at.session_state.phase == "done" and traced == [False]


def test_answer_outside_the_list_is_told(app, monkeypatch):
    class Model:
        def invoke(self, _messages):
            return ai.Choice(value="box", reason="r")

    monkeypatch.setattr(ai, "get_models", lambda: [("Fake", Model())])
    assert "not in our list" in text(start(app, "Laptops sold by KG"))


def test_sale_type_that_nobody_can_know_is_asked_without_naming_the_ai(app, invoice, item):
    tractor = item | {"hsCode": "8701.9200", "productDescription": "Farm tractor", "saleType": "Goods", "rate": ""}
    page = text(press(own_file(app, json.dumps(invoice | {"items": [tractor]}).encode()), "check"))
    assert "no single sure answer" in page and "The AI" not in page


def test_empty_unit_is_asked_without_blaming_the_ai(app, monkeypatch, invoice, item):
    class Model:
        def invoke(self, _messages):
            raise AssertionError("The AI must not be asked")

    monkeypatch.setattr(ai, "get_models", lambda: [("Fake", Model())])
    boxes = item | {"hsCode": "4819.1000", "productDescription": "Paper boxes", "uoM": ""}
    page = text(press(own_file(app, json.dumps(invoice | {"items": [boxes]}).encode()), "check"))
    assert "was left empty" in page and "AI was not sure" not in page


def test_file_with_too_many_items_is_refused_quickly(app, invoice):
    """About 330,000 empty items fit in 1 MB. Drawing them all would fill the memory."""
    content = json.dumps(invoice | {"items": [{}] * 330_000}, separators=(",", ":")).encode()
    assert len(content) < 1_000_000
    at = press(own_file(app, content), "check")
    page = text(at)
    assert "more than 200 items" in page and len(page) < 50_000


def test_very_deep_file_gives_one_clear_line(app):
    at = press(own_file(app, b"[" * 500_000), "check")
    assert at.session_state.phase == "start" and "not proper JSON" in text(at)


def test_typed_value_has_a_limit(app, invoice):
    at = press(own_file(app, json.dumps(invoice | {"buyerNTNCNIC": ""}).encode()), "check")
    assert at.text_input(key="typed_1").max_chars == 500


class CountingAI:
    def __init__(self):
        self.calls = 0

    def invoke(self, _messages):
        self.calls += 1
        return ai.Choice(value=None, reason="Not clear.")


def test_second_visitor_gets_the_remembered_answer(app, monkeypatch):
    model = CountingAI()
    monkeypatch.setattr(ai, "get_models", lambda: [("Fake", model)])
    start(app, "Laptops sold by KG")
    assert "AI was not sure" in text(start(AppTest.from_file(APP, default_timeout=30), "Laptops sold by KG"))
    assert model.calls == 1


def test_after_the_limit_the_person_decides(app, monkeypatch, invoice, item):
    model = CountingAI()
    monkeypatch.setattr(ai, "get_models", lambda: [("Fake", model)])
    many = invoice | {"items": [item | {"uoM": f"box {n}"} for n in range(12)]}
    at = press(own_file(app, json.dumps(many).encode()), "check")
    for _ in range(10):
        assert "AI was not sure" in text(at)
        at.radio(key=f"pick_{at.session_state.step}").set_value("Numbers, pieces, units").run()
        press(at, "save")
    assert model.calls == 10
    assert "You have used the 10 AI questions" in text(at) and not at.exception
    press(press(at, "reject"), "restart")
    assert "You have used the 10 AI questions" in text(press(own_file(at, json.dumps(many | {"items": [item | {"uoM": "sack"}]}).encode()), "check"))


def test_refused_invoice_gives_the_reason_on_both_sides(app, invoice, item):
    page = text(press(own_file(app, json.dumps(invoice | {"items": [item] * 201}).encode()), "check"))
    assert page.count("This invoice has more than 200 items.") == 2 and "cannot be shown" not in page


def same_units(invoice, item, count):
    return json.dumps(invoice | {"items": [item | {"uoM": "box"}] * count}).encode()


def test_same_mistake_in_all_items_is_fixed_with_one_answer(app, monkeypatch, invoice, item):
    model = CountingAI()
    monkeypatch.setattr(ai, "get_models", lambda: [("Fake", model)])
    at = press(own_file(app, same_units(invoice, item, 11)), "check")
    assert "Items 1 to 11 have the same mistake." in text(at)
    assert at.button(key="save_all").disabled  # nothing is chosen for the person
    at.radio(key="pick_1").set_value("Numbers, pieces, units").run()
    assert at.button(key="save_all").label == "Use this for all 11 items"
    press(at, "save_all")
    assert at.session_state.phase == "done" and "Unit, items 1 to 11" in text(at)
    assert model.calls == 1 and at.session_state.visitor.asked == 1


def test_one_item_can_still_be_fixed_alone(app, invoice, item):
    at = press(own_file(app, same_units(invoice, item, 3)), "check")
    at.radio(key="pick_1").set_value("Numbers, pieces, units").run()
    assert at.button(key="save").label == "Only item 1"
    assert "Items 2 and 3 have the same mistake." in text(press(at, "save"))


def test_suggestion_can_be_approved_for_all_items(app, invoice, item):
    content = json.dumps(invoice | {"items": [item | {"rate": "17%"}] * 4}).encode()
    at = press(own_file(app, content), "check")
    assert at.button(key="approve_all").label == "Approve for all 4 items"
    assert text(at).count('class="ring"') == 4  # every item that the button would change
    press(at, "approve_all")
    assert at.session_state.phase == "done" and "Tax rate, items 1 to 4" in text(at)


def test_single_mistake_has_no_button_for_all(app):
    at = start(app, "Laptops sold by KG")
    assert not [b for b in at.button if b.key in ("save_all", "approve_all")] and at.button(key="save").label == "Use this value"


@pytest.mark.parametrize("on", [True, False])
def test_fake_switch_tells_when_data_goes_to_an_ai(app, monkeypatch, on):
    monkeypatch.setattr(ai, "is_on", lambda: on)
    app.run()
    app.radio(key="source").set_value("Use my own file").run()
    label = app.toggle(key="fake").label
    assert ("may go to an outside AI service, so I will not use a real one" in label) == on
    assert "I will not use a real one" in label


@pytest.mark.parametrize("broken", [True, False])
def test_result_says_that_fbr_did_not_check_it(app, invoice, broken):
    content = json.dumps(invoice | ({"invoiceDate": "21-Apr-2025"} if broken else {})).encode()
    at = press(own_file(app, content), "check")
    if broken:
        assert "FBR Verification" not in text(at)
        press(at, "approve")
    assert at.session_state.phase == "done"
    assert "FBR Verification: Not Available — Simulation Environment." in text(at)


def test_the_app_checks_the_keys_before_every_step(app, monkeypatch):
    checked = []
    monkeypatch.setattr(ai, "load_keys", checked.append)
    app.run()
    assert [path.name for path in checked] == [".env"]


def test_terms_and_privacy_are_on_every_page(app, invoice):
    app.run()
    for at in (app, start(app)):
        box = next(e for e in at.expander if e.label == "Terms and privacy")
        words = " ".join(m.value for m in box.markdown)
        assert "not connected to FBR" in words and "outside AI service" in words and "Use only made-up invoices" in words


def with_code(app, text_):
    app.run()
    app.radio(key="source").set_value("I have an error code").run()
    return app.selectbox(key="code").set_value(text_).run() if text_ else app


def test_code_help_needs_no_file_and_no_button(app):
    at = with_code(app, None)
    assert "Choose your code" in text(at) and not [b for b in at.button if b.key == "check"]


def test_every_code_in_the_list_shows_its_help(app):
    at = with_code(app, None)
    assert len(at.selectbox(key="code").options) == 108
    for option in at.selectbox(key="code").options[::9]:  # test_screen.py looks at all of them
        page = text(at.selectbox(key="code").set_value(option).run())
        assert "Where to look" in page and f"FBR error {option[:4]}" in page


def test_going_back_from_the_code_help(app):
    at = with_code(app, "0009: The buyer’s number is missing")
    at.radio(key="source").set_value("Try an example").run()
    assert "Laptop computer" in text(at) and at.button(key="check")


def with_total(app, invoice, item, **more):
    return press(own_file(app, json.dumps(invoice | {"items": [item | {"totalValues": 1500.0} | more]}).encode()), "check")


def test_wrong_total_can_be_corrected(app, invoice, item):
    at = with_total(app, invoice, item)
    assert "The total does not match" in text(at) and "our own check, not an FBR error" in text(at) and "1,300" in text(at)
    press(at, "approve")
    assert at.session_state.phase == "done" and at.session_state.result["invoice"]["items"][0]["totalValues"] == 1300.0
    assert "You kept" not in text(at)


def test_total_can_be_kept_and_the_result_says_so(app, invoice, item):
    at = with_total(app, invoice, item)
    assert at.button(key="keep").label == "Keep 1,500"
    press(at, "keep")
    assert at.session_state.phase == "done" and "You kept a total" in text(at) and "item 1" in text(at)
    assert "What changed" not in text(at) and len(at.get("download_button")) == 0


def test_total_with_a_discount_has_no_suggestion(app, invoice, item):
    at = with_total(app, invoice, item, discount=100.0)
    assert "There is a discount" in text(at) and at.button(key="keep") and "approve" not in [b.key for b in at.button]
    at.text_input(key="typed_1").set_value("1,200").run()
    press(at, "save")
    assert at.session_state.result["invoice"]["items"][0]["totalValues"] == 1200.0


def test_stopping_at_the_total_does_not_claim_a_mistake(app, invoice, item):
    at = press(with_total(app, invoice, item), "reject")
    assert "before the last question" in text(at) and "still has a mistake" not in text(at)


def test_no_known_city_is_explained(app, invoice):
    broken = invoice | {"buyerProvince": "", "buyerAddress": "Shop 4, Main Bazaar"}
    at = press(own_file(app, json.dumps(broken).encode()), "check")
    assert "found no city that we know" in text(at)
