"""Reads an invoice from our Excel template, and writes one back.

Plain code, no AI. It only changes how a value is stored, never what it says: an empty cell stays empty
and unclear text stays as it is, so the checker finds it and the app asks a person.
"""

import json
import logging
from collections.abc import Iterable
from datetime import date
from io import BytesIO
from pathlib import Path
from typing import Any
from zipfile import BadZipFile, ZipFile

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from .checker import MAX_ITEMS, OPTIONAL_NUMBERS, REQUIRED_NUMBERS
from .notice import FILE_NOTE
from .rulebook import load_reference
from .screen import LABELS, Change

MAX_UNPACKED = 30_000_000  # bytes; an Excel file is a zip, and a tiny one can hide a huge one
NUMBERS = REQUIRED_NUMBERS + OPTIONAL_NUMBERS
SAMPLE = Path(__file__).parent.parent / "examples" / "0005_date_province_and_unit.json"

# field: (heading, help). The checker does not look at the OPTIONAL ones, so their rows and columns may be missing.
INVOICE = {
    "invoiceType": ("Invoice type", "The practice checker only knows: Sale Invoice"),
    "invoiceDate": (LABELS["invoiceDate"], "Year, month, day, such as 2025-10-17"),
    "sellerNTNCNIC": (LABELS["sellerNTNCNIC"], "Use one of the practice sellers on the Lists page"),
    "sellerBusinessName": ("Seller’s name", "Use a made-up name"),
    "sellerProvince": (LABELS["sellerProvince"], "Choose from the list"),
    "sellerAddress": ("Seller’s address", "Street, then a comma, then the city"),
    "buyerNTNCNIC": (LABELS["buyerNTNCNIC"], "Only digits: 13 for a CNIC, or 7 or 9 for an NTN. Use a made-up number"),
    "buyerBusinessName": ("Buyer’s name", "Use a made-up name"),
    "buyerProvince": (LABELS["buyerProvince"], "Choose from the list"),
    "buyerAddress": ("Buyer’s address", "Street, then a comma, then the city. The city helps to find the province"),
    "buyerRegistrationType": (LABELS["buyerRegistrationType"], "Registered or Unregistered"),
    "invoiceRefNo": ("Reference number", "Can be empty"),
    "scenarioId": ("FBR test scenario", "Can be empty"),
}
ITEMS = {
    "hsCode": (LABELS["hsCode"], "Use a product from the Lists page"),
    "productDescription": ("Product name", "What you sold"),
    "quantity": (LABELS["quantity"], "A number"),
    "uoM": (LABELS["uoM"], "Choose from the list"),
    "saleType": (LABELS["saleType"], "Choose from the list"),
    "rate": (LABELS["rate"], "Such as 18%"),
    "valueSalesExcludingST": (LABELS["valueSalesExcludingST"], "Price of all pieces, without sales tax"),
    "fixedNotifiedValueOrRetailPrice": (LABELS["fixedNotifiedValueOrRetailPrice"], "Only for 3rd Schedule goods, such as soap. Otherwise 0"),
    "salesTaxApplicable": (LABELS["salesTaxApplicable"], "Tax in rupees"),
    "totalValues": (LABELS["totalValues"], "Sales value plus all taxes"),
    "salesTaxWithheldAtSource": (LABELS["salesTaxWithheldAtSource"], "0 if there is none"),
    "extraTax": (LABELS["extraTax"], "Leave empty for reduced rate goods"),
    "furtherTax": (LABELS["furtherTax"], "0 if there is none"),
    "fedPayable": (LABELS["fedPayable"], "0 if there is none"),
    "discount": (LABELS["discount"], "0 if there is none"),
    "sroScheduleNo": ("SRO schedule", "Can be empty"),
    "sroItemSerialNo": ("SRO item number", "Can be empty"),
}
OPTIONAL = ("invoiceRefNo", "scenarioId", "sroScheduleNo", "sroItemSerialNo")

log = logging.getLogger(__name__)


class ExcelProblem(ValueError):
    """The file cannot be read. The message is written for the person."""


# ---- Reading

def read_excel(data: bytes) -> dict:
    """Turn our Excel template into an invoice in FBR's JSON form."""
    try:
        with ZipFile(BytesIO(data)) as packed:
            if sum(part.file_size for part in packed.infolist()) > MAX_UNPACKED:
                raise ExcelProblem("This Excel file is too big.")
        book = load_workbook(BytesIO(data), read_only=True, data_only=True)
        pages = {name.strip().casefold(): book[name] for name in book.sheetnames}
        rows = {}
        for name in ("Invoice", "Items"):
            if name.casefold() not in pages:
                raise ExcelProblem(f"The page “{name}” is missing. Please use our Excel template.")
            # A few rows more than allowed, so empty rows between the items do no harm.
            rows[name] = list(pages[name.casefold()].iter_rows(max_row=MAX_ITEMS * 2, max_col=60))
    except ExcelProblem:
        raise
    except Exception as error:  # openpyxl raises many kinds of errors for a broken file
        if not isinstance(error, BadZipFile):
            log.warning("Could not read an Excel file (%s).", type(error).__name__)
        raise ExcelProblem("This is not a proper Excel file. Please use our Excel template.") from None

    found = {_plain(row[0].value): row[1] for row in reversed(rows["Invoice"]) if len(row) > 1 and _plain(row[0].value)}
    invoice = {field: _value(field, found.get(_plain(INVOICE[field][0]))) for field in _check_headings(INVOICE, found, "Invoice")}

    header = rows["Items"][0] if rows["Items"] else ()
    place = {_plain(cell.value): index for index, cell in reversed(list(enumerate(header))) if _plain(cell.value)}
    fields = _check_headings(ITEMS, place, "Items")
    items = []
    for row in rows["Items"][1:]:
        cells = {f: row[place[h]] if (h := _plain(ITEMS[f][0])) in place and place[h] < len(row) else None for f in fields}
        if any(cell is not None and cell.value not in (None, "") for cell in cells.values()):
            items.append({f: _value(f, cell) for f, cell in cells.items()})
    if not items:
        raise ExcelProblem("The “Items” page has no items.")
    if len(items) > MAX_ITEMS:
        raise ExcelProblem(f"This invoice has more than {MAX_ITEMS} items.")
    return invoice | {"items": items}


def _check_headings(wanted: dict, found: Iterable[str], page: str) -> list[str]:
    missing = [heading for field, (heading, _) in wanted.items() if field not in OPTIONAL and _plain(heading) not in found]
    if missing:
        raise ExcelProblem(f"The “{page}” page does not have: {', '.join(missing)}. Please use our Excel template.")
    return list(wanted)


def _plain(heading: Any) -> str:
    return " ".join(str(heading or "").replace("’", "'").casefold().split())


def _value(field: str, cell) -> Any:
    value = None if cell is None else cell.value
    if value is None:
        return ""
    if isinstance(value, date):  # a real Excel date has only one meaning, so this is not a guess
        return value.strftime("%Y-%m-%d")
    if field in NUMBERS:
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if field == "rate" and "%" in (cell.number_format or ""):
            return f"{round(value * 100, 4):g}%"  # Excel keeps 18% as 0.18
        return str(int(value)) if value == int(value) else str(value)
    return str(value)


# ---- Writing

def template() -> bytes:
    """An invoice that passes, so the person can see the form and type over it."""
    invoice = json.loads(SAMPLE.read_text(encoding="utf-8"))
    invoice |= {"invoiceDate": "2025-10-17", "buyerProvince": "Azad Jammu and Kashmir"}
    invoice["items"][0]["uoM"] = "Numbers, pieces, units"
    return to_excel(invoice)


def to_excel(invoice: dict, changes: Iterable[Change] = ()) -> bytes:
    """Write an invoice in the form of our template. Changed values are blue."""
    changed = {c.place for c in changes}
    ref = load_reference()
    book = Workbook()
    page, items, lists = book.active, book.create_sheet("Items"), book.create_sheet("Lists")
    page.title = "Invoice"
    ranges = _fill_lists(lists, ref)

    page["A1"] = FILE_NOTE
    page["A1"].font = Font(bold=True, color="B3261E")
    for row, (field, (heading, tip)) in enumerate(INVOICE.items(), start=2):
        page.cell(row, 1, heading).font = Font(bold=True)
        _write(page.cell(row, 2), field, invoice.get(field), (None, field) in changed)
        page.cell(row, 3, tip).font = Font(color="4C5878")
        if field in ranges:
            _dropdown(page, f"B{row}", ranges[field])
    for column, width in zip("ABC", (22, 34, 76)):
        page.column_dimensions[column].width = width

    last = max(100, len(invoice["items"])) + 1
    for column, (field, (heading, tip)) in enumerate(ITEMS.items(), start=1):
        letter = get_column_letter(column)
        items.cell(1, column, heading).font = Font(bold=True)
        items.cell(1, column).fill = PatternFill("solid", fgColor="D3DCEE")
        items.column_dimensions[letter].width = 34 if field in ("saleType", "productDescription", "uoM") else 16
        for row in range(2, last + 1):
            value = invoice["items"][row - 2].get(field) if row - 2 < len(invoice["items"]) else None
            _write(items.cell(row, column), field, value, (row - 1, field) in changed)
        _dropdown(items, f"{letter}2:{letter}{last}", ranges.get(field), tip)
    items.freeze_panes = "A2"

    out = BytesIO()
    book.save(out)
    return out.getvalue()


def _write(cell, field: str, value: Any, changed: bool) -> None:
    if field not in NUMBERS:
        cell.number_format = "@"  # text, so Excel keeps the zeros in 0101.2100 and does not rewrite dates
    if value not in (None, ""):
        cell.value = value
        if isinstance(value, str):
            cell.data_type = "s"  # never a formula, even when it starts with "="
    if changed:
        cell.font = Font(color="1D3FB8", bold=True)


def _dropdown(page, cells: str, source: str | None, tip: str = "") -> None:
    """A list to choose from, and a small help text. Other values are still allowed, because finding mistakes is our job."""
    rule = DataValidation(type="list", formula1=source, showErrorMessage=False) if source else DataValidation()
    if tip:
        rule.showInputMessage, rule.prompt = True, tip
    page.add_data_validation(rule)
    rule.add(cells)


def _fill_lists(page, ref: dict) -> dict[str, str]:
    """The Lists page: what the practice checker knows. Returns where the list for each field is."""
    units = sorted({unit for product in ref["products"].values() for unit in product["uoms"]})
    columns = [("Practice sellers", ref["registered_sellers"], ("sellerNTNCNIC",)),
               ("Provinces", ref["provinces"], ("sellerProvince", "buyerProvince")),
               ("Buyer types", ["Registered", "Unregistered"], ("buyerRegistrationType",)),
               ("Units", units, ("uoM",)), ("Sale types", ref["sale_types"], ("saleType",)),
               ("Product codes", list(ref["products"]), ("hsCode",)),
               ("Product", [p["description"] for p in ref["products"].values()], ()),
               ("Units for it", [" or ".join(p["uoms"]) for p in ref["products"].values()], ()),
               ("Sale type and rate for it", [" or ".join(f"{sale_type}: {', '.join(rates)}" for sale_type, rates in p["sale_types"].items())
                                              for p in ref["products"].values()], ())]
    places = {}
    for column, (heading, values, fields) in enumerate(columns, start=1):
        letter = get_column_letter(column)
        page.cell(1, column, heading).font = Font(bold=True)
        page.column_dimensions[letter].width = min(70, max(map(len, [heading, *values])) + 3)
        for row, value in enumerate(values, start=2):
            page.cell(row, column, value).number_format = "@"
        places |= {field: f"Lists!${letter}$2:${letter}${len(values) + 1}" for field in fields}
    return places
