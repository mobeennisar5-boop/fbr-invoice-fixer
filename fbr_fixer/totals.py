"""Our own check of the total. FBR's document has no error code for a wrong total, so the simulated FBR checker does not look at it.

It only asks. The person can also keep the total, because FBR's document does not say how the total is made.
"""

from decimal import Decimal

from .checker import is_amount
from .rulebook import OWN_CHECK

TOTAL = OWN_CHECK.code
PARTS = {"valueSalesExcludingST": "sales value", "salesTaxApplicable": "sales tax", "extraTax": "extra tax", "furtherTax": "further tax", "fedPayable": "FED"}
ROUNDING = 1  # rupee


def total_parts(item: dict) -> dict[str, Decimal]:
    """The amounts that make the total, by name. Zero and empty ones are left out."""
    return {name: Decimal(str(item[field])) for field, name in PARTS.items() if is_amount(item.get(field)) and item[field]}


def is_wrong(item: dict) -> bool:
    total = item["totalValues"]
    if total == 0:  # FBR's own sample invoice has 0 here, although the item is not free
        return False
    right = sum(total_parts(item).values())
    discount = Decimal(str(item["discount"])) if is_amount(item.get("discount")) else 0
    # Some people take the discount off the total and some off the sales value. Both are fine.
    return all(abs(Decimal(str(total)) - answer) > ROUNDING for answer in (right, right - discount))


def wrong_total(invoice: dict, history: list[dict]) -> int | None:
    """Number of the first item with a wrong total. A total that the person has already decided is not asked again.

    Only for an invoice that passes the checker, so all amounts are proper numbers."""
    decided = {(h["item"], h["new"]) for h in history if h["code"] == TOTAL}
    return next((number for number, item in enumerate(invoice["items"], start=1)
                 if is_wrong(item) and (number, item["totalValues"]) not in decided), None)
