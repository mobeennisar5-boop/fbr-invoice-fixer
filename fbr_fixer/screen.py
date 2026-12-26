"""Turns invoices and questions into words and HTML for the Streamlit screen. No Streamlit in here, so it is easy to test.

Everything from an invoice is escaped, because an uploaded file can contain anything.
"""

from dataclasses import dataclass
from html import escape
from typing import Any

from .rulebook import load_rulebook

PAUSE = 1.1  # seconds, so the person can see what was approved before the next question comes
PIECES = "Numbers, pieces, units"
LABELS = {
    "sellerNTNCNIC": "Seller’s number", "sellerProvince": "Seller’s province", "buyerNTNCNIC": "Buyer’s number",
    "buyerProvince": "Buyer’s province", "buyerRegistrationType": "Buyer type", "invoiceDate": "Invoice date",
    "hsCode": "Product code", "saleType": "Sale type", "uoM": "Unit", "rate": "Tax rate", "quantity": "Quantity",
    "valueSalesExcludingST": "Sales value", "fixedNotifiedValueOrRetailPrice": "Retail price",
    "salesTaxApplicable": "Sales tax", "salesTaxWithheldAtSource": "Tax withheld", "totalValues": "Total with tax",
    "extraTax": "Extra tax", "furtherTax": "Further tax", "fedPayable": "FED", "discount": "Discount",
}
FOUND_BY = {"code": "Normal code", "ai": "AI", "person": "You"}
LISTS = {"sellerProvince": "provinces", "buyerProvince": "provinces", "uoM": "units", "saleType": "sale types", "rate": "rates"}
IN_THE_TABLE = ("uoM", "quantity", "valueSalesExcludingST", "salesTaxApplicable")  # fields that have their own place

Place = tuple[int | None, str]  # item number (None for the whole invoice) and field name


@dataclass(frozen=True)
class Change:
    item: int | None
    field: str
    old: Any
    new: Any
    by: str

    @property
    def place(self) -> Place:
        return self.item, self.field


def changes_from(history: list[dict]) -> list[Change]:
    """One change for each field, even when it took two fixes. Rejected fixes are left out."""
    found: dict[Place, Change] = {}
    for h in history:
        if h["decision"] != "reject":
            place = (h["item"], h["field"])
            first = found[place].old if place in found else h["old"]
            found[place] = Change(*place, first, h["new"], h["by"])
    return list(found.values())


def show(value: Any) -> str:
    """A value in the form a person expects to read."""
    if is_blank(value):
        return "Empty"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        value = f"{value:,.2f}".removesuffix(".00")
        value = value.rstrip("0") if "." in value else value
    text = str(value)
    return text if len(text) <= 60 else text[:57] + "..."


def is_blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def heading(ask: dict) -> tuple[str, str]:
    """The big line and the small line for one question."""
    label = LABELS[ask["field"]]
    if ask["field"] == "hsCode" and not is_blank(ask["old"]):
        title = "This product code is not in our list"
    elif is_blank(ask["old"]):
        title = f"The {label[0].lower() + label[1:]} is missing"
    else:
        title = load_rulebook()[ask["code"]].title
    meaning = ask["meaning"].replace("'", "’")
    return title, f"{meaning} This is FBR error {ask['code']}."


def chosen_by(ask: dict, choices: list[str]) -> str:
    if ask["by"] != "ai":
        return "Normal code. No AI was needed."
    return f"AI, from our list of {len(choices)} {LISTS[ask['field']]}" if len(choices) > 1 else "AI. It compared the meaning."


def no_suggestion(ask: dict, ai_note: str) -> str:
    """Why there is no suggestion. It must be true, so the AI is only named when it was really asked."""
    fixer = load_rulebook()[ask["code"]].fixer
    if ask["field"] == "hsCode" and not is_blank(ask["old"]):
        return "Our sample list does not have this product code."
    if fixer == "person":
        return "Only a person can know this. The app never makes up a value."
    if fixer == "ai":
        return {"off": "The AI is switched off here, because there is no key.",
                "empty": "This was left empty and more than one answer is possible, so only you can know.",
                "down": "The AI could not answer just now.",
                "off list": "The AI gave an answer that is not in our list, so the app did not use it."}.get(ai_note, "The AI was not sure, so it did not guess.")
    return "There is no single sure answer, so the app did not guess."


def headline(title: str, small: str, big: bool = False) -> str:
    return f'<h1 class="title{" big" if big else ""}">{escape(title)}</h1><p class="small">{escape(small)}</p>'


def suggestion(ask: dict, choices: list[str]) -> str:
    rows = [("Now", f'<b class="was">{escape(show(ask["old"]))}</b>'),
            ("Change to", f'<b class="now">{escape(show(ask["new"]) if ask["new"] != "" else "Leave it blank")}</b>'),
            ("Why", escape(ask["reason"])), ("Chosen by", escape(chosen_by(ask, choices)))]
    return '<dl class="card facts">' + "".join(f"<div><dt>{k}</dt><dd>{v}</dd></div>" for k, v in rows) + "</dl>"


def so_far(changes: list[Change], fresh: Change | None = None) -> str:
    """The short list of fixes under the question."""
    if not changes:
        return ""
    rows = "".join(f"<div><span>{escape(_label(c))}</span><span>{_fixed(c, c == fresh)}</span></div>" for c in changes)
    return f'<section class="sofar"><h2>Fixed so far</h2>{rows}</section>'


def changes_table(changes: list[Change]) -> str:
    if not changes:
        return ""
    rows = "".join(
        f'<tr><th scope="row">{escape(_label(c))}</th><td class="was">{escape(show(c.old))}</td>'
        f'<td class="now">{escape(show(c.new))}</td><td>{FOUND_BY[c.by]}</td></tr>' for c in changes)
    return ('<section class="card"><h2>What changed</h2><div class="scroll"><table class="lines changes"><thead><tr>'
            '<th scope="col">Field</th><th scope="col">Before</th><th scope="col">After</th><th scope="col">Found by</th>'
            f"</tr></thead><tbody>{rows}</tbody></table></div></section>")


def empty_sheet(text: str, checking: bool = False) -> str:
    return f'<section class="sheet empty">{_scan(checking)}<p>{escape(text)}</p></section>'


def sheet(invoice: dict, wrong: list[Place] = (), changes: list[Change] = (), active: bool = False,
          fresh: Change | None = None, foot: str = "", checking: bool = False, stamp: bool = False) -> str:
    """Draw the invoice. Wrong fields get a red circle, and fixed fields show the old and the new value.

    active adds the yellow marker. fresh is the change that was made just now, so only that one is animated.
    """
    fixed = {c.place: c for c in changes}

    def mark(item: int | None, field: str, text: str) -> str:
        place = (item, field)
        if place in wrong:
            return (f'<span class="wrong"><span class="hl{" on" if active else ""}"></span><span class="ring"></span>'
                    f"<b>{escape(text)}</b></span>")
        if place in fixed:
            return _fixed(fixed[place], fixed[place] == fresh, short=True)
        return f"<span>{escape(text)}</span>"

    def extra(item: int | None, fields: list[str]) -> str:
        """Lines for fields that are only shown when something is or was wrong with them."""
        holder = invoice if item is None else items[item - 1]
        return "".join(f'<span class="extra">{LABELS[f]}: {mark(item, f, show(holder.get(f)))}</span>'
                       for f in fields if (item, f) in wrong or (item, f) in fixed)

    def party(side: str, fields: list[str]) -> str:
        province = invoice.get(f"{side}Province")
        text = "Province is empty" if is_blank(province) else show(province)
        return (f'<div class="party"><span class="soft">{side.title()}</span><b>{escape(show(invoice.get(f"{side}BusinessName")))}</b>'
                f'<span>{escape(show(invoice.get(f"{side}Address")))}</span>{mark(None, f"{side}Province", text)}{extra(None, fields)}</div>')

    items = invoice["items"]
    rows = ""
    for number, item in enumerate(items, start=1):
        retail = item.get("fixedNotifiedValueOrRetailPrice")
        other = [f for f in LABELS if f not in IN_THE_TABLE]
        if _is_number(retail) and retail > 0 and not {(number, "fixedNotifiedValueOrRetailPrice")} & ({*wrong} | {*fixed}):
            retail_line = f'<span class="extra soft">Retail price {show(retail)}</span>'
        else:
            retail_line = ""
        rows += (f'<tr><th scope="row"><span>{escape(show(item.get("productDescription")))}</span>{retail_line}{extra(number, other)}</th>'
                 f'<td>{mark(number, "quantity", show(item.get("quantity")))} {mark(number, "uoM", _unit(item.get("uoM"), item.get("quantity")))}</td>'
                 f'<td class="num">{mark(number, "valueSalesExcludingST", show(item.get("valueSalesExcludingST")))}</td>'
                 f'<td class="num">{mark(number, "salesTaxApplicable", show(item.get("salesTaxApplicable")))}</td></tr>')

    def total(field: str) -> str:
        values = [fixed[n, field].new if (n, field) in fixed else i.get(field) for n, i in enumerate(items, start=1)]
        return show(sum(values)) if all(map(_is_number, values)) else "–"

    rates = {str(i.get("rate")) for i in items}
    tax = f"Tax {show(rates.pop())}" if len(rates) == 1 and not any(f == "rate" for _, f in [*wrong, *fixed]) else "Tax"
    return (
        f'<section class="sheet" aria-label="Your invoice">{_scan(checking)}'
        f'<div class="top"><h2>Sales tax invoice</h2><div><span class="soft">Date</span> {mark(None, "invoiceDate", show(invoice.get("invoiceDate")))}</div></div>'
        f'<div class="parties">{party("seller", ["sellerNTNCNIC"])}{party("buyer", ["buyerNTNCNIC", "buyerRegistrationType"])}</div>'
        f'<div class="scroll"><table class="lines"><thead><tr><th scope="col">Item</th><th scope="col">Quantity</th>'
        f'<th scope="col" class="num">Value</th><th scope="col" class="num">{escape(tax)}</th></tr></thead><tbody>{rows}</tbody>'
        f'<tfoot><tr><td>Total</td><td></td><td class="num">{total("valueSalesExcludingST")}</td><td class="num">{total("salesTaxApplicable")}</td></tr></tfoot></table></div>'
        f'<div class="foot"><p>{escape(foot)}</p>{"<strong>Passed practice check</strong>" if stamp else ""}</div></section>')


def _fixed(change: Change, fresh: bool, short: bool = False) -> str:
    word = _unit if short and change.field == "uoM" else show
    anim = " fresh" if fresh else ""
    old = "" if is_blank(change.old) else f'<s class="old{anim}">{escape(word(change.old))}</s> '
    new = "blank" if is_blank(change.new) else word(change.new)
    return f'<span>{old}<b class="ink{anim}">{escape(new)}</b></span>'


def _label(change: Change) -> str:
    return LABELS[change.field] + (f", item {change.item}" if change.item else "")


def _unit(value: Any, quantity: Any = None) -> str:
    return ("piece" if quantity == 1 else "pieces") if value == PIECES else "unit is empty" if is_blank(value) else show(value)


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and abs(value) < 10**15


def _scan(checking: bool) -> str:
    return '<div class="scan"></div>' if checking else ""
