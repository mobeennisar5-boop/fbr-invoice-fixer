import pytest

from fbr_fixer import ai

REAL_GET_MODELS = ai.get_models
STANDARD = "Goods at Standard Rate (default)"
REDUCED = "Goods at Reduced Rate"
THIRD = "3rd Schedule Goods"


@pytest.fixture(autouse=True)
def no_real_ai(monkeypatch):
    """Tests must never use a real key, even when there is a .env file on this computer."""
    monkeypatch.setattr(ai, "get_models", lambda: [])
    monkeypatch.setattr("fbr_fixer.__main__.load_dotenv", lambda *_: None)
    monkeypatch.setattr("dotenv.load_dotenv", lambda *_: None)  # app.py imports it from here


@pytest.fixture
def real_get_models():
    return REAL_GET_MODELS


@pytest.fixture
def item():
    """The item from the sample invoice in FBR's document, page 8."""
    return {
        "hsCode": "0101.2100",
        "productDescription": "product Description",
        "rate": "18%",
        "uoM": "Numbers, pieces, units",
        "quantity": 1.0,
        "totalValues": 0.0,
        "valueSalesExcludingST": 1000.0,
        "fixedNotifiedValueOrRetailPrice": 0.0,
        "salesTaxApplicable": 180.0,
        "salesTaxWithheldAtSource": 0.0,
        "extraTax": 0.0,
        "furtherTax": 120.0,
        "sroScheduleNo": "",
        "fedPayable": 0.0,
        "discount": 0.0,
        "saleType": "Goods at standard rate (default)",
        "sroItemSerialNo": "",
    }


@pytest.fixture
def reduced_item(item):
    return item | {"hsCode": "3102.1000", "uoM": "KG", "rate": "5%", "saleType": REDUCED,
                   "salesTaxApplicable": 50.0, "extraTax": ""}


@pytest.fixture
def third_item(item):
    return item | {"hsCode": "3401.1100", "uoM": "KG", "saleType": THIRD, "valueSalesExcludingST": 800.0,
                   "fixedNotifiedValueOrRetailPrice": 1000.0, "salesTaxApplicable": 180.0}


@pytest.fixture
def invoice(item):
    return {
        "invoiceType": "Sale Invoice",
        "invoiceDate": "2025-04-21",
        "sellerNTNCNIC": "9000001",
        "sellerBusinessName": "Company 8",
        "sellerProvince": "Sindh",
        "sellerAddress": "Karachi",
        "buyerNTNCNIC": "1234567890123",
        "buyerBusinessName": "Sample Buyer",
        "buyerProvince": "Sindh",
        "buyerAddress": "Karachi",
        "buyerRegistrationType": "Registered",
        "invoiceRefNo": "",
        "scenarioId": "SN001",
        "items": [item],
    }
