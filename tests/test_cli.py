import json

from pathlib import Path

import pytest

from fbr_fixer import ai
from fbr_fixer.__main__ import main


def write(tmp_path, text):
    path = tmp_path / "invoice.json"
    path.write_text(text, encoding="utf-8")
    return str(path)


def test_good_invoice(tmp_path, invoice, capsys):
    assert main([write(tmp_path, json.dumps(invoice))]) == 0
    assert "passes" in capsys.readouterr().out


def test_broken_invoice_shows_code_and_meaning(tmp_path, invoice, item, capsys):
    invoice["items"] = [item, item | {"uoM": "KG"}]
    assert main([write(tmp_path, json.dumps(invoice))]) == 1
    out = capsys.readouterr().out
    assert "0099" in out and "Item 2" in out


def test_unreadable_files_give_one_clear_line(tmp_path, invoice, capsys):
    assert main([write(tmp_path, "{not json")]) == 2
    assert main([str(tmp_path / "missing.json")]) == 2
    assert main([write(tmp_path, json.dumps(invoice | {"invoiceType": "Debit Note"}))]) == 2
    assert len(capsys.readouterr().out.strip().splitlines()) == 3


def test_examples_give_the_result_in_their_name(capsys):
    folder = Path(__file__).parent.parent / "examples"
    files = [f for f in sorted(folder.glob("*.json")) if not f.stem.endswith("_fixed")]  # those are made by --fix
    assert files
    for path in files:
        expected = path.stem.split("_")[0]
        assert main([str(path)]) == (0 if expected == "valid" else 1), path.name
        assert ("passes" if expected == "valid" else expected) in capsys.readouterr().out


@pytest.fixture
def typing(monkeypatch):
    """Answer the questions in --fix, one after the other."""
    def ready(*answers):
        left = iter(answers)

        def fake_input(_prompt=""):
            try:
                return next(left)
            except StopIteration:
                raise EOFError from None  # same as closing the window
        monkeypatch.setattr("builtins.input", fake_input)
        return left
    return ready


def saved(path):
    return json.loads(Path(path).with_name("invoice_practice_fixed.json").read_text(encoding="utf-8"))


def nothing_saved(path):
    return not Path(path).with_name("invoice_practice_fixed.json").exists()


def test_fix_saves_a_new_file_and_keeps_the_original(tmp_path, invoice, typing, capsys):
    broken = invoice | {"buyerNTNCNIC": "12345-6789012-3"}
    path = write(tmp_path, json.dumps(broken))
    typing("a")
    assert main([path, "--fix"]) == 0
    assert saved(path) == {"simulation": "SIMULATION: not checked by FBR."} | (invoice)
    assert json.loads(Path(path).read_text(encoding="utf-8")) == broken
    out = capsys.readouterr().out
    assert "12345-6789012-3" in out and "1234567890123" in out and "simulated" in out


def test_fix_shows_who_suggested(tmp_path, invoice, typing, capsys, monkeypatch):
    class Model:
        def invoke(self, _messages):
            return ai.Choice(value="Sindh", reason="Karachi is in Sindh.")

    monkeypatch.setattr(ai, "get_models", lambda: [("Fake", Model())])
    path = write(tmp_path, json.dumps(invoice | {"sellerProvince": "Karachi"}))
    typing("a")
    assert main([path, "--fix"]) == 0
    assert saved(path)["sellerProvince"] == "Sindh"
    out = capsys.readouterr().out
    assert "AI" in out and "Karachi is in Sindh." in out


def test_fix_reject_saves_nothing(tmp_path, invoice, typing, capsys):
    path = write(tmp_path, json.dumps(invoice | {"invoiceDate": "21-Apr-2025"}))
    typing("r")
    assert main([path, "--fix"]) == 1
    assert nothing_saved(path)
    assert "No file was saved" in capsys.readouterr().out


def test_fix_without_ai_lets_the_person_pick_by_number(tmp_path, invoice, typing, capsys):
    path = write(tmp_path, json.dumps(invoice | {"buyerProvince": "Karachi"}))
    typing("t", "2")
    assert main([path, "--fix"]) == 0
    assert saved(path)["buyerProvince"] == "Sindh"
    assert "7. Azad Jammu and Kashmir" in capsys.readouterr().out


def test_fix_person_can_type_over_a_suggestion(tmp_path, invoice, typing):
    path = write(tmp_path, json.dumps(invoice | {"invoiceDate": "21-Apr-2025"}))
    typing("t", " 2025-04-22 ")
    assert main([path, "--fix"]) == 0
    assert saved(path)["invoiceDate"] == "2025-04-22"


def test_fix_typed_amount_is_saved_as_a_number(tmp_path, invoice, third_item, typing):
    path = write(tmp_path, json.dumps(invoice | {"items": [third_item | {"fixedNotifiedValueOrRetailPrice": 0.0}]}))
    typing("t", "1,000")
    assert main([path, "--fix"]) == 0
    assert saved(path)["items"][0]["fixedNotifiedValueOrRetailPrice"] == 1000.0


def test_fix_asks_again_after_an_unclear_reply(tmp_path, invoice, typing):
    path = write(tmp_path, json.dumps(invoice | {"buyerNTNCNIC": ""}))
    left = typing("", "yes", "a", "t", "", "t", "8000001")  # "a" is not possible, because there is no suggestion
    assert main([path, "--fix"]) == 0
    assert saved(path)["buyerNTNCNIC"] == "8000001"
    assert list(left) == []


def test_fix_can_be_stopped(tmp_path, invoice, typing, capsys):
    path = write(tmp_path, json.dumps(invoice | {"invoiceDate": "21-Apr-2025"}))
    typing()
    assert main([path, "--fix"]) == 1
    assert nothing_saved(path)
    assert "Stopped" in capsys.readouterr().out


def test_fix_with_nothing_to_fix_saves_nothing(tmp_path, invoice, typing, capsys):
    path = write(tmp_path, json.dumps(invoice))
    typing()
    assert main([path, "--fix"]) == 0
    assert nothing_saved(path)
    assert "passes" in capsys.readouterr().out


def test_fix_unsupported_invoice(tmp_path, invoice, typing):
    typing()
    assert main([write(tmp_path, json.dumps(invoice | {"invoiceType": "Debit Note"})), "--fix"]) == 2


def test_code_missing_from_the_rule_book_does_not_crash(tmp_path, invoice, capsys, monkeypatch):
    monkeypatch.setattr("fbr_fixer.checker._item_error", lambda _item: ("9999", ""))
    path = write(tmp_path, json.dumps(invoice))
    assert main([path]) == 1
    assert "9999" in capsys.readouterr().out


def test_very_deep_file_gives_one_clear_line(tmp_path, capsys):
    path = tmp_path / "deep.json"
    path.write_text("[" * 500_000, encoding="utf-8")
    assert main([str(path)]) == 2
    assert "not proper JSON" in capsys.readouterr().out


def test_reason_for_asking_again_is_shown(tmp_path, invoice, typing, capsys):
    path = write(tmp_path, json.dumps(invoice | {"buyerNTNCNIC": ""}))
    typing("t", "1" * 501, "r")
    main([str(path), "--fix"])
    assert "500 characters" in capsys.readouterr().out


@pytest.mark.parametrize("answer, left", [("y", 0), ("n", 1)])
def test_fix_can_use_one_value_for_all_items(tmp_path, invoice, item, typing, capsys, answer, left):
    path = write(tmp_path, json.dumps(invoice | {"items": [item | {"uoM": "box"}] * 2}))
    typing("t", "1", answer)
    main([path, "--fix"])
    out = capsys.readouterr().out
    assert "Items 1 and 2 have the same mistake" in out and out.count("Item 2: 0099") == left


def test_every_pass_says_that_fbr_did_not_check_it(tmp_path, invoice, typing, capsys):
    main([write(tmp_path, json.dumps(invoice))])
    assert "FBR Verification: Not Available — Simulation Environment." in capsys.readouterr().out
    path = write(tmp_path, json.dumps(invoice | {"invoiceDate": "21-Apr-2025"}))
    typing("a")
    main([path, "--fix"])
    assert "FBR Verification: Not Available — Simulation Environment." in capsys.readouterr().out
    assert saved(path)["simulation"] == "SIMULATION: not checked by FBR."


def test_wrong_total_is_shown_and_can_be_kept(tmp_path, invoice, item, capsys, monkeypatch):
    path = write(tmp_path, json.dumps(invoice | {"items": [item | {"totalValues": 1500.0}]}))
    assert main([path]) == 0
    assert "Our own check: the total of item 1" in capsys.readouterr().out
    monkeypatch.setattr("builtins.input", lambda _: "k")
    assert main([path, "--fix"]) == 0
    fixed = json.loads((tmp_path / "invoice_practice_fixed.json").read_text(encoding="utf-8"))
    assert fixed["items"][0]["totalValues"] == 1500.0
