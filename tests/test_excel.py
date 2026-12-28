import json
from datetime import date, datetime
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from openpyxl import Workbook, load_workbook

from fbr_fixer.checker import validate
from fbr_fixer.notice import FILE_NOTE
from fbr_fixer.excel import ExcelProblem, read_excel, template, to_excel
from fbr_fixer.rulebook import load_reference
from fbr_fixer.screen import Change

EXAMPLES = Path(__file__).parent.parent / "examples"


def edited(change, data=None):
    """Open a file, change it like a person would in Excel, and save it."""
    book = load_workbook(BytesIO(data or template()))
    change(book)
    out = BytesIO()
    book.save(out)
    return out.getvalue()


def put(book, sheet, heading, value, number_format=None, row=2):
    """Write one value next to (Invoice) or under (Items) its heading."""
    page = book[sheet]
    if sheet == "Invoice":
        cell = next(r[1] for r in page.iter_rows() if r[0].value == heading)
    else:
        cell = page.cell(row, next(c.column for c in page[1] if c.value == heading))
    cell.value = value
    if number_format:
        cell.number_format = number_format


def test_template_is_a_good_invoice():
    assert validate(read_excel(template()))["validationResponse"]["status"] == "Valid"


@pytest.mark.parametrize("path", sorted(p for p in EXAMPLES.glob("*.json") if not p.stem.endswith("_fixed")), ids=lambda p: p.stem)
def test_nothing_is_lost_on_the_way_to_excel_and_back(path):
    invoice = json.loads(path.read_text(encoding="utf-8"))
    assert read_excel(to_excel(invoice)) == invoice


def test_empty_cells_stay_empty():
    def clear(book):
        put(book, "Invoice", "Buyer’s number", None)
        put(book, "Items", "Quantity", None)

    invoice = read_excel(edited(clear))
    assert invoice["buyerNTNCNIC"] == "" and invoice["items"][0]["quantity"] == ""


@pytest.mark.parametrize("typed, number_format, read", [
    (datetime(2025, 10, 17), "dd-mmm-yy", "2025-10-17"), (date(2025, 10, 17), None, "2025-10-17"),
    ("17-Oct-2025", None, "17-Oct-2025"), (45947, None, "45947"),
])
def test_dates(typed, number_format, read):
    assert read_excel(edited(lambda b: put(b, "Invoice", "Invoice date", typed, number_format)))["invoiceDate"] == read


@pytest.mark.parametrize("typed, read", [(3210987654321, "3210987654321"), (3210987654321.0, "3210987654321"), ("32109-8765432-1", "32109-8765432-1")])
def test_long_numbers_keep_every_digit(typed, read):
    assert read_excel(edited(lambda b: put(b, "Invoice", "Buyer’s number", typed)))["buyerNTNCNIC"] == read


@pytest.mark.parametrize("typed, number_format, read", [
    ("18%", "@", "18%"), (0.18, "0%", "18%"), (0.175, "0.0%", "17.5%"), (18, "General", "18"), (0.18, "General", "0.18"),
])
def test_tax_rate(typed, number_format, read):
    assert read_excel(edited(lambda b: put(b, "Items", "Tax rate", typed, number_format)))["items"][0]["rate"] == read


def test_a_number_typed_as_text_is_left_for_the_checker():
    invoice = read_excel(edited(lambda b: put(b, "Items", "Sales value", "12,800")))
    assert invoice["items"][0]["valueSalesExcludingST"] == "12,800"


def test_a_product_code_that_lost_its_zeros_is_not_repaired():
    assert read_excel(edited(lambda b: put(b, "Items", "Product code", 101.21)))["items"][0]["hsCode"] == "101.21"


def test_empty_rows_between_items_are_skipped():
    def add(book):
        put(book, "Items", "Product name", "Late row", row=9)

    items = read_excel(edited(add))["items"]
    assert items[-1]["productDescription"] == "Late row" and items[-1]["hsCode"] == ""
    assert len(items) == len(read_excel(template())["items"]) + 1


def test_headings_can_be_written_a_little_differently():
    def rename(book):
        book["Items"]["A1"].value = "  product CODE "
        next(r[0] for r in book["Invoice"].iter_rows() if r[0].value == "Buyer’s number").value = "Buyer's number"

    assert read_excel(edited(rename)) == read_excel(template())


def test_columns_can_be_moved():
    def move(book):
        for row in book["Items"].iter_rows(max_row=5):
            row[0].value, row[1].value = row[1].value, row[0].value

    assert read_excel(edited(move)) == read_excel(template())


def test_missing_parts_are_named():
    def no_unit(book):
        next(c for c in book["Items"][1] if c.value == "Unit").value = "Colour"

    def no_sheet(book):
        book["Items"].title = "Sheet1"

    def no_items(book):
        book["Items"].delete_rows(2, 200)

    for change, word in ((no_unit, "Unit"), (no_sheet, "Items"), (no_items, "no items")):
        with pytest.raises(ExcelProblem, match=word):
            read_excel(edited(change))


def test_optional_columns_may_be_missing():
    def drop(book):
        next(c for c in book["Items"][1] if c.value == "SRO schedule").value = None

    assert read_excel(edited(drop))["items"][0]["sroScheduleNo"] == ""


@pytest.mark.parametrize("data", [b"", b"hello", b"{}", b"PK\x03\x04broken"])
def test_file_that_is_not_excel(data):
    with pytest.raises(ExcelProblem, match="not a proper Excel file"):
        read_excel(data)


def test_zip_that_is_not_excel_or_too_big():
    def zipped(size):
        out = BytesIO()
        with ZipFile(out, "w", ZIP_DEFLATED) as z:
            z.writestr("a.xml", b"0" * size)
        return out.getvalue()

    with pytest.raises(ExcelProblem, match="not a proper Excel file"):
        read_excel(zipped(10))
    with pytest.raises(ExcelProblem, match="too big"):
        read_excel(zipped(40_000_000))


def test_too_many_items():
    def fill(book):
        for row in range(2, 400):
            put(book, "Items", "Product name", "x", row=row)

    with pytest.raises(ExcelProblem, match="200"):
        read_excel(edited(fill))


def test_text_never_becomes_a_formula():
    invoice = read_excel(template()) | {"buyerBusinessName": "=1+1"}
    book = load_workbook(BytesIO(to_excel(invoice)))
    cell = next(r[1] for r in book["Invoice"].iter_rows() if r[1].value == "=1+1")
    assert cell.data_type == "s"
    assert read_excel(to_excel(invoice))["buyerBusinessName"] == "=1+1"


def test_changed_cells_are_blue():
    invoice = read_excel(template())
    book = load_workbook(BytesIO(to_excel(invoice, [Change(2, "uoM", "a", "b", "ai"), Change(None, "invoiceDate", "a", "b", "code")])))
    blue = [(s.title, c.coordinate) for s in (book["Invoice"], book["Items"]) for r in s.iter_rows(max_row=30) for c in r
            if c.value and c.font.color and c.font.color.rgb == "001D3FB8"]
    assert len(blue) == 2 and {s for s, _ in blue} == {"Invoice", "Items"} and blue[1][1].endswith("3")


def test_lists_page_shows_what_the_practice_checker_knows():
    page = load_workbook(BytesIO(template()))["Lists"]
    text = {str(c.value) for r in page.iter_rows() for c in r if c.value}
    ref = load_reference()
    assert {*ref["provinces"], *ref["registered_sellers"], *ref["products"]} <= text


def test_an_empty_workbook_is_refused():
    out = BytesIO()
    Workbook().save(out)
    with pytest.raises(ExcelProblem):
        read_excel(out.getvalue())


@pytest.mark.parametrize("data", [template(), to_excel(json.loads(next(EXAMPLES.glob("valid*.json")).read_text(encoding="utf-8")))])
def test_first_line_says_it_is_a_simulation(data):
    cell = load_workbook(BytesIO(data))["Invoice"]["A1"]
    assert cell.value == FILE_NOTE and cell.font.bold and cell.font.color.rgb == "00B3261E"


def test_an_older_template_without_the_note_still_works():
    data = edited(lambda book: book["Invoice"].delete_rows(1))
    assert read_excel(data) == read_excel(template())
