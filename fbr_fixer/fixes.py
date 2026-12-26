"""Sure fixes made by normal code, without AI.

propose() only suggests. Nothing changes until apply_fix() is called with an approved fix.
When there is any doubt, propose() returns None and a person decides.
"""

import copy
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from .checker import OPTIONAL_NUMBERS, REQUIRED_NUMBERS, RETAIL_PRICE, bad_number_field, expected_tax, is_amount, is_tax_id

CLEAR_DATE_FORMATS = ("%Y/%m/%d", "%Y.%m.%d", "%d-%b-%Y", "%d %b %Y", "%d-%B-%Y", "%d %B %Y", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S")
DAY_OR_MONTH_FIRST = re.compile(r"([0-9]{1,2})[-/.]([0-9]{1,2})[-/.]([0-9]{4})")
BUYER_TYPES = {
    "registered": "Registered", "regd": "Registered", "reg": "Registered",
    "unregistered": "Unregistered", "unregd": "Unregistered", "unreg": "Unregistered", "notregistered": "Unregistered",
}
# 1000, 1,000 and 1,00,000 (Pakistani style), with an optional "Rs" in front
TYPED_AMOUNT = re.compile(r"(?:(?:rs\.?|pkr)\s*)?([0-9]+|[0-9]{1,3}(?:,[0-9]{2,3})*,[0-9]{3})(\.[0-9]+)?", re.IGNORECASE)


@dataclass(frozen=True)
class Fix:
    path: tuple[str | int, ...]  # where the value is, such as ("items", 0, "rate")
    old: Any
    new: Any
    reason: str
    by: str  # "code", "ai" or "person"


def propose(invoice: dict, code: str, item: int | None) -> Fix | None:
    """Suggest a sure fix for one error. item counts from 1, like FBR's itemSNo."""
    if code in INVOICE_FIXERS:
        field, fixer = INVOICE_FIXERS[code]
        holder, path = invoice, (field,)
    elif code in ITEM_FIXERS and item:
        holder = invoice["items"][item - 1]
        field, fixer = ITEM_FIXERS[code]
        field = field or bad_number_field(holder)
        path = ("items", item - 1, field)
    else:
        return None

    result = fixer(holder, holder.get(field)) if field else None
    if result is None:
        return None
    new, reason = result
    return Fix(path, holder.get(field), new, reason, "code")


def apply_fix(invoice: dict, fix: Fix) -> dict:
    """Return a new invoice with the fix. The given invoice is not touched."""
    fixed = copy.deepcopy(invoice)
    holder = fixed
    for step in fix.path[:-1]:
        holder = holder[step]
    now = holder.get(fix.path[-1])
    if now != fix.old and not (now != now and fix.old != fix.old):  # NaN is never equal to itself
        raise ValueError("The invoice has changed since this fix was suggested.")
    holder[fix.path[-1]] = fix.new
    return fixed


def _buyer_number(_invoice, value):
    if not isinstance(value, str):
        return None
    digits = re.sub(r"[\s-]", "", value)
    return (digits, "Removed dashes and spaces. The digits are the same.") if is_tax_id(digits) else None


def _date(_invoice, value):
    if not isinstance(value, str):
        return None
    text = value.strip()
    found = {d for fmt in CLEAR_DATE_FORMATS if (d := _parse(text, fmt))}
    match = DAY_OR_MONTH_FIRST.fullmatch(text)
    if match:
        # 21/04/2025 has one meaning. 05/04/2025 has two, so it gives two dates and we ask.
        first, second, year = match.groups()
        found |= {d for a, b in ((first, second), (second, first)) if (d := _parse(f"{year}-{b}-{a}", "%Y-%m-%d"))}
    if len(found) != 1:
        return None
    return found.pop(), "Same date, written as YYYY-MM-DD."


def _parse(text: str, fmt: str) -> str | None:
    try:
        return datetime.strptime(text, fmt).strftime("%Y-%m-%d")
    except ValueError:
        return None


def _buyer_type(_invoice, value):
    if not isinstance(value, str):
        return None
    new = BUYER_TYPES.get(re.sub(r"[^a-z]", "", value.casefold()))
    return (new, f"FBR only accepts the word {new}.") if new else None


def _extra_tax(_item, value):
    # A real amount is money someone typed on purpose, so only a zero is removed.
    return ("", "Extra tax was 0. FBR wants it blank for this sale type.") if is_amount(value) and value == 0 else None


def _tax_on(base_field: str, base_name: str):
    def fixer(item, _value):
        tax = float(expected_tax(item, base_field))
        return tax, f"{base_name} {item[base_field]} x {item['rate']} = {tax}"
    return fixer


def read_amount(text: Any) -> float | None:
    """Turn typed text such as "Rs. 1,000.50" into a number. None when it is not clear."""
    match = TYPED_AMOUNT.fullmatch(text.strip()) if isinstance(text, str) else None
    if not match:
        return None
    number = float(match[1].replace(",", "") + (match[2] or ""))
    return number if is_amount(number) else None


def typed_value(field: str, text: str) -> str | float:
    """What a person typed, as a number when the field needs one. Unclear text stays as it is, so the checker refuses it."""
    text = text.strip()
    amount = read_amount(text) if field in REQUIRED_NUMBERS + OPTIONAL_NUMBERS else None
    return text if amount is None else amount


def _number(_item, value):
    number = read_amount(value)
    return None if number is None else (number, "Same amount, written as a number instead of text.")


INVOICE_FIXERS = {
    "0002": ("buyerNTNCNIC", _buyer_number),
    "0005": ("invoiceDate", _date),
    "0053": ("buyerRegistrationType", _buyer_type),
}
ITEM_FIXERS = {
    "0091": ("extraTax", _extra_tax),
    "0102": ("salesTaxApplicable", _tax_on(RETAIL_PRICE, "Retail price")),
    "0104": ("salesTaxApplicable", _tax_on("valueSalesExcludingST", "Sales value")),
    "0300": (None, _number),  # the checker finds which number is bad
}
