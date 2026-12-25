"""Builds the fake test invoices: python -m evals.build_cases

Each case starts as a correct invoice. We then break it on purpose, so the right answer is known.
"""

import copy
import json
from pathlib import Path

from fbr_fixer.rulebook import load_reference

STANDARD, REDUCED, THIRD = load_reference()["sale_types"]
PIECES = "Numbers, pieces, units"
OUT = Path(__file__).parent / "cases_dev.json"


def line(hs_code, name, unit, quantity, value, rate=18, sale_type=STANDARD, retail=0.0):
    """One correct invoice line. Tax is on the retail price for 3rd schedule goods, else on the sales value."""
    tax = round((retail or value) * rate / 100, 2)
    return {
        "hsCode": hs_code, "productDescription": name, "rate": f"{rate}%", "uoM": unit, "quantity": quantity,
        "totalValues": round(value + tax, 2), "valueSalesExcludingST": value,
        "fixedNotifiedValueOrRetailPrice": retail, "salesTaxApplicable": tax, "salesTaxWithheldAtSource": 0.0,
        "extraTax": "" if sale_type == REDUCED else 0.0, "furtherTax": 0.0, "sroScheduleNo": "", "fedPayable": 0.0,
        "discount": 0.0, "saleType": sale_type, "sroItemSerialNo": "",
    }


def laptop(n=2): return line("8471.3000", "Laptop computer", PIECES, n, 150000.0 * n)
def desk(n=4): return line("9403.3000", "Wooden office desk", PIECES, n, 18500.0 * n)
def boxes(kg=50): return line("4819.1000", "Printed paper boxes, sold by weight", "KG", kg, 260.0 * kg)
def urea(kg=500): return line("3102.1000", "Urea fertilizer", "KG", kg, 90.0 * kg, 5, REDUCED)
def plough(n=1): return line("8432.1000", "Tractor plough", PIECES, n, 65000.0 * n, 5, REDUCED)
def soap(kg=20): return line("3401.1100", "Toilet soap bars", "KG", kg, 640.0 * kg, 18, THIRD, 800.0 * kg)
def biscuits(kg=30): return line("1905.3100", "Sweet biscuits", "KG", kg, 510.0 * kg, 18, THIRD, 600.0 * kg)
def drinks(litres=96): return line("2202.1000", "Soft drink bottles", "Liter", litres, 105.0 * litres, 18, THIRD, 130.0 * litres)


SELLERS = {
    "lahore": ("9000001", "Fake Traders", "Punjab", "12 Mall Road, Lahore"),
    "karachi": ("9000002", "Sample Supplies", "Sindh", "Plot 7, SITE Area, Karachi"),
    "peshawar": ("9000003", "Demo Distributors", "Khyber Pakhtunkhwa", "Ring Road, Peshawar"),
}
BUYERS = {
    "multan": ("1234567890123", "Test Mart", "Punjab", "Bosan Road, Multan", "Registered"),
    "hyderabad": ("8000001", "Example Stores", "Sindh", "Autobahn Road, Hyderabad", "Registered"),
    "quetta": ("8000002", "Mock Wholesale", "Balochistan", "Jinnah Road, Quetta", "Registered"),
    "kotli": ("3210987654321", "Sample Cash and Carry", "Azad Jammu and Kashmir", "Main Bazaar, Kotli", "Registered"),
    "abbottabad": ("8000003", "Fake Hardware", "Khyber Pakhtunkhwa", "Mansehra Road, Abbottabad", "Registered"),
    "walk_in": ("", "Walk-in customer", "Punjab", "Model Town, Lahore", "Unregistered"),
}


def good(scenario, date, seller, buyer, *items):
    s, b = SELLERS[seller], BUYERS[buyer]
    return {
        "invoiceType": "Sale Invoice", "invoiceDate": date,
        "sellerNTNCNIC": s[0], "sellerBusinessName": s[1], "sellerProvince": s[2], "sellerAddress": s[3],
        "buyerNTNCNIC": b[0], "buyerBusinessName": b[1], "buyerProvince": b[2], "buyerAddress": b[3],
        "buyerRegistrationType": b[4], "invoiceRefNo": "", "scenarioId": scenario, "items": list(items),
    }


def case(case_id, kind, invoice, *errors):
    """errors: (code, item number or None, field, wrong value), in the order the checker finds them."""
    broken = copy.deepcopy(invoice)
    for _code, item, field, wrong in errors:
        (broken if item is None else broken["items"][item - 1])[field] = wrong
    person = kind == "person"
    return {
        "id": case_id, "kind": kind, "needs_person": person, "invoice": broken,
        "errors": [{"code": c, "item": i, "field": f} for c, i, f, _ in errors],
        "expected_invoice": None if person else invoice,
    }


def build_dev_cases() -> list[dict]:
    value, tax = "valueSalesExcludingST", "salesTaxApplicable"
    return [
        # One error, fixed by normal code
        case("buyer-cnic-dashes", "single", good("SN001", "2025-07-03", "lahore", "multan", laptop()),
             ("0002", None, "buyerNTNCNIC", "12345-6789012-3")),
        case("buyer-ntn-spaces", "single", good("SN001", "2025-07-08", "karachi", "hyderabad", desk(), laptop(1)),
             ("0002", None, "buyerNTNCNIC", "800 0001")),
        case("date-month-name", "single", good("SN001", "2025-07-15", "lahore", "quetta", boxes()),
             ("0005", None, "invoiceDate", "15-Jul-2025")),
        case("date-day-first", "single", good("SN005", "2025-08-23", "karachi", "multan", urea()),
             ("0005", None, "invoiceDate", "23/08/2025")),
        case("buyer-type-short", "single", good("SN001", "2025-08-01", "peshawar", "kotli", desk(2)),
             ("0053", None, "buyerRegistrationType", "Regd.")),
        case("buyer-type-hyphen", "single", good("SN002", "2025-08-04", "lahore", "walk_in", laptop(1)),
             ("0053", None, "buyerRegistrationType", "Un-Registered")),
        case("extra-tax-zero", "single", good("SN005", "2025-08-11", "lahore", "multan", plough(), urea(200)),
             ("0091", 2, "extraTax", 0.0)),
        case("soap-tax-on-sale-value", "single", good("SN008", "2025-08-19", "karachi", "hyderabad", soap()),
             ("0102", 1, tax, 2304.0)),
        case("tax-old-17-percent", "single", good("SN001", "2025-09-02", "lahore", "quetta", desk(10)),
             ("0104", 1, tax, 31450.0)),
        case("tax-missing-zero", "single", good("SN005", "2025-09-05", "peshawar", "abbottabad", urea(1000)),
             ("0104", 1, tax, 450.0)),
        case("value-typed-with-commas", "single", good("SN001", "2025-09-09", "karachi", "multan", laptop(2)),
             ("0300", 1, value, "3,00,000.00")),
        # One error, needs AI to choose from a list
        case("sale-type-shop-words", "single", good("SN001", "2025-09-12", "lahore", "hyderabad", desk(6)),
             ("0013", 1, "saleType", "Normal 18% sale")),
        case("sale-type-empty", "single", good("SN008", "2025-09-16", "karachi", "quetta", biscuits()),
             ("0013", 1, "saleType", "")),
        case("rate-without-percent", "single", good("SN001", "2025-09-20", "peshawar", "kotli", boxes(120)),
             ("0046", 1, "rate", "18")),
        case("rate-wrong-for-urea", "single", good("SN005", "2025-09-24", "lahore", "multan", urea(300)),
             ("0046", 1, "rate", "18%")),
        case("drinks-as-standard-goods", "single", good("SN008", "2025-10-01", "karachi", "hyderabad", biscuits(10), drinks()),
             ("0052", 2, "saleType", STANDARD)),
        case("laptop-as-reduced-rate", "single", good("SN002", "2025-10-06", "lahore", "walk_in", laptop(1)),
             ("0052", 1, "saleType", REDUCED)),
        case("seller-city-not-province", "single", good("SN001", "2025-10-09", "karachi", "multan", desk(1)),
             ("0073", None, "sellerProvince", "Karachi")),
        case("buyer-province-short-name", "single", good("SN005", "2025-10-14", "lahore", "abbottabad", plough(2)),
             ("0074", None, "buyerProvince", "KPK")),
        case("buyer-province-empty-kotli", "single", good("SN001", "2025-10-17", "lahore", "kotli", laptop(3)),
             ("0074", None, "buyerProvince", "")),
        case("unit-short-name", "single", good("SN001", "2025-10-21", "peshawar", "quetta", desk(3), laptop(1)),
             ("0099", 2, "uoM", "pcs")),
        # Two or more errors
        case("dashes-and-date", "multi", good("SN001", "2025-10-28", "lahore", "multan", boxes(80)),
             ("0005", None, "invoiceDate", "28 October 2025"), ("0002", None, "buyerNTNCNIC", "1234567-890123")),
        case("city-and-wrong-tax", "multi", good("SN001", "2025-11-03", "karachi", "hyderabad", laptop(1), desk(5)),
             ("0074", None, "buyerProvince", "Hyderabad"), ("0104", 2, tax, 16500.0)),
        case("two-bad-items", "multi", good("SN008", "2025-11-07", "lahore", "quetta", soap(10), drinks(48)),
             ("0102", 1, tax, 1152.0), ("0099", 2, "uoM", "Ltr")),
        case("same-item-two-errors", "multi", good("SN008", "2025-11-13", "karachi", "multan", biscuits(25)),
             ("0052", 1, "saleType", STANDARD), ("0102", 1, tax, 2295.0)),
        case("reduced-rate-messy", "multi", good("SN005", "2025-11-18", "peshawar", "abbottabad", urea(400)),
             ("0053", None, "buyerRegistrationType", "Reg."), ("0099", 1, "uoM", "Kilogram"),
             ("0091", 1, "extraTax", 0.0)),
        case("typed-in-excel", "multi", good("SN001", "2025-11-22", "lahore", "kotli", desk(8), boxes(40)),
             ("0005", None, "invoiceDate", "2025/11/22"), ("0300", 1, value, "Rs. 148,000"),
             ("0046", 2, "rate", "0.18")),
        # Only a person can answer
        case("buyer-number-missing", "person", good("SN001", "2025-12-02", "lahore", "multan", laptop(1)),
             ("0009", None, "buyerNTNCNIC", "")),
        case("retail-price-missing", "person", good("SN008", "2025-12-05", "karachi", "quetta", soap(15)),
             ("0090", 1, "fixedNotifiedValueOrRetailPrice", 0.0)),
        case("date-two-meanings", "person", good("SN001", "2025-04-05", "lahore", "hyderabad", desk(2)),
             ("0005", None, "invoiceDate", "05/04/2025")),
    ]


if __name__ == "__main__":
    OUT.write_text(json.dumps(build_dev_cases(), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote {len(build_dev_cases())} cases to {OUT.name}")
