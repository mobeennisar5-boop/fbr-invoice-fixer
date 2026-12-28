"""Practice FBR checker.

It copies the published rules for 18 error codes and answers in FBR's reply format.
It never talks to the real FBR system. Like FBR's sample replies, it gives one error
for the whole invoice, or one error per item, so a bad invoice may need a few rounds.
"""

import re
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal

from .rulebook import load_reference, load_rulebook

TAX_ID = re.compile(r"[0-9]{7}|[0-9]{9}|[0-9]{13}")
ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
PERCENT = re.compile(r"([0-9]+(?:\.[0-9]+)?)%")
PAISA = Decimal("0.01")
# One huge file must not slow the app down for everybody, and no real invoice needs this much.
MAX_ITEMS = 200
MAX_TEXT = 500  # characters in one field
MAX_AMOUNT = 10**15  # far above any real invoice; bigger numbers are typing mistakes
REDUCED_RATE = "Goods at Reduced Rate"
THIRD_SCHEDULE = "3rd Schedule Goods"
RETAIL_PRICE = "fixedNotifiedValueOrRetailPrice"
REQUIRED_NUMBERS = ("quantity", "totalValues", "valueSalesExcludingST", "salesTaxApplicable", "salesTaxWithheldAtSource")
OPTIONAL_NUMBERS = (RETAIL_PRICE, "extraTax", "furtherTax", "fedPayable", "discount")


class UnsupportedInvoice(ValueError):
    """The invoice is outside what this practice checker covers."""


def validate(invoice: dict, now: datetime | None = None) -> dict:
    """Check one sale invoice and return a reply shaped like FBR's."""
    _refuse_out_of_scope(invoice)
    reply = {"dated": (now or datetime.now()).strftime("%Y-%m-%d %H:%M:%S")}

    code = _invoice_error(invoice)
    if code:
        reply["validationResponse"] = {
            "statusCode": "01",
            "status": "Invalid",
            "errorCode": code,
            "error": _message(code),
            "invoiceStatuses": None,
        }
        return reply

    statuses = [_item_status(number, item) for number, item in enumerate(invoice["items"], start=1)]
    all_valid = all(s["statusCode"] == "00" for s in statuses)
    reply["validationResponse"] = {
        "statusCode": "00",
        "status": "Valid" if all_valid else "invalid",  # FBR's sample uses a small "i" here
        "error": "",
        "invoiceStatuses": statuses,
    }
    return reply


def _refuse_out_of_scope(invoice) -> None:
    if not isinstance(invoice, dict):
        raise UnsupportedInvoice("This is not an invoice.")
    if invoice.get("invoiceType") != "Sale Invoice":
        raise UnsupportedInvoice("Only sale invoices are supported (invoiceType must be \"Sale Invoice\").")
    items = invoice.get("items")
    if not isinstance(items, list) or not items or not all(isinstance(i, dict) for i in items):
        raise UnsupportedInvoice("The invoice has no proper list of items.")
    if len(items) > MAX_ITEMS:
        raise UnsupportedInvoice(f"This invoice has more than {MAX_ITEMS} items.")
    _refuse_long_text(invoice, "the invoice", skip="items")
    for number, item in enumerate(items, start=1):
        _refuse_long_text(item, f"item {number}")
    for item in items:
        special = match_allowed(item.get("saleType"), load_reference()["unsupported_sale_types"])
        if special:
            raise UnsupportedInvoice(f"The sale type \"{special}\" is not supported yet.")


def _refuse_long_text(holder: dict, where: str, skip: str = "") -> None:
    for field, value in holder.items():
        if field != skip and is_too_long(value):
            raise UnsupportedInvoice(f"The text in \"{field[:40]}\" of {where} is longer than {MAX_TEXT} characters.")


def is_too_long(value) -> bool:
    if isinstance(value, str):
        return len(value) > MAX_TEXT
    if not isinstance(value, (list, dict)):
        return False
    try:
        return len(repr(value)) > MAX_TEXT
    except RecursionError:  # lists inside lists, thousands of times
        return True


def _invoice_error(invoice: dict) -> str | None:
    ref = load_reference()
    seller, buyer = invoice.get("sellerNTNCNIC"), invoice.get("buyerNTNCNIC")
    buyer_type = match_allowed(invoice.get("buyerRegistrationType"), ["Registered", "Unregistered"])

    if not is_tax_id(seller) or seller not in ref["registered_sellers"]:
        return "0001"
    if not _is_real_date(invoice.get("invoiceDate")):
        return "0005"
    if not buyer_type:
        return "0053"
    if _blank(buyer):
        if buyer_type == "Registered":
            return "0009"
    elif not is_tax_id(buyer):
        return "0002"
    elif buyer == seller:
        return "0058"
    if not match_allowed(invoice.get("sellerProvince"), ref["provinces"]):
        return "0073"
    if not match_allowed(invoice.get("buyerProvince"), ref["provinces"]):
        return "0074"
    return None


def _item_status(number: int, item: dict) -> dict:
    code, field = _item_error(item)
    error = _message(code) if code else ""
    return {
        "itemSNo": str(number),
        "statusCode": "01" if code else "00",
        "status": "Invalid" if code else "Valid",
        "invoiceNo": None,
        "errorCode": code,
        "error": f"{error}: {field}" if field else error,
    }


def _item_error(item: dict) -> tuple[str, str]:
    """Return (error code, field name). The field name is only given for bad numbers."""
    ref = load_reference()
    if _blank(item.get("hsCode")):
        return "0019", ""
    sale_type = match_allowed(item.get("saleType"), ref["sale_types"])
    if not sale_type:
        return "0013", ""
    product = ref["products"].get(item["hsCode"]) if isinstance(item["hsCode"], str) else None
    if not product or sale_type not in product["sale_types"]:
        return "0052", ""
    if not match_allowed(item.get("uoM"), product["uoms"]):
        return "0099", ""
    if not match_allowed(item.get("rate"), product["sale_types"][sale_type]):
        return "0046", ""

    bad_field = bad_number_field(item)
    if bad_field:
        return "0300", bad_field

    if sale_type == REDUCED_RATE and not _blank(item.get("extraTax")):
        return "0091", ""
    if sale_type == THIRD_SCHEDULE:
        if not item.get(RETAIL_PRICE):
            return "0090", ""
        return ("", "") if _tax_matches(item, RETAIL_PRICE) else ("0102", "")
    return ("", "") if _tax_matches(item, "valueSalesExcludingST") else ("0104", "")


def expected_tax(item: dict, base_field: str) -> Decimal:
    """Rate times the sales value or retail price, rounded to paisa. The item's rate must be valid."""
    percent = Decimal(PERCENT.fullmatch(item["rate"])[1])
    return (Decimal(str(item[base_field])) * percent / 100).quantize(PAISA, ROUND_HALF_UP)


def bad_number_field(item: dict) -> str | None:
    """Name of the first number that is missing or not a proper amount."""
    for field in REQUIRED_NUMBERS:
        if not is_amount(item.get(field)):
            return field
    for field in OPTIONAL_NUMBERS:
        if not _blank(item.get(field)) and not is_amount(item[field]):
            return field
    return None


def _tax_matches(item: dict, base_field: str) -> bool:
    return abs(Decimal(str(item["salesTaxApplicable"])) - expected_tax(item, base_field)) <= PAISA


def _message(code: str) -> str:
    rule = load_rulebook().get(code)
    return rule.message if rule else "This code is not in the rule book."


def match_allowed(value, allowed: list[str]) -> str | None:
    """Find value in the allowed list. Capital letters do not matter, because FBR's own samples mix them."""
    if not isinstance(value, str):
        return None
    return next((a for a in allowed if a.casefold() == value.casefold()), None)


def _blank(value) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def is_tax_id(value) -> bool:
    return isinstance(value, str) and TAX_ID.fullmatch(value) is not None


def _is_real_date(value) -> bool:
    if not isinstance(value, str) or not ISO_DATE.fullmatch(value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def is_amount(value) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return 0 <= value < MAX_AMOUNT  # also False for NaN
