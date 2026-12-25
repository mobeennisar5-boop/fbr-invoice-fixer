import json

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
    from pathlib import Path
    files = sorted((Path(__file__).parent.parent / "examples").glob("*.json"))
    assert files
    for path in files:
        expected = path.stem.split("_")[0]
        assert main([str(path)]) == (0 if expected == "valid" else 1), path.name
        assert ("passes" if expected == "valid" else expected) in capsys.readouterr().out
