"""Turns invoices and questions into words and HTML for the Streamlit screen. No Streamlit in here, so it is easy to test.

Everything from an invoice is escaped, because an uploaded file can contain anything.
"""

from dataclasses import dataclass
from html import escape
from typing import Any

from .ai import MAX_NEW_QUESTIONS
from .rulebook import OWN_CHECK, find_rule, for_purchases, load_help, load_rulebook, load_source, read_code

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
    """One change for each field, even when it took two fixes. Rejected fixes and values that stayed the same are left out."""
    found: dict[Place, Change] = {}
    for h in history:
        if h["decision"] != "reject":
            place = (h["item"], h["field"])
            first = found[place].old if place in found else h["old"]
            found[place] = Change(*place, first, h["new"], h["by"])
    return [c for c in found.values() if c.old != c.new]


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
        title = find_rule(ask["code"]).title
    meaning = ask["meaning"].replace("'", "’")
    source = "our own check, not an FBR error" if ask["code"] == OWN_CHECK.code else f"FBR error {ask['code']}"
    return title, f"{meaning} This is {source}."


def chosen_by(ask: dict, choices: list[str]) -> str:
    if ask["by"] != "ai":
        return "Normal code. No AI was needed."
    return f"AI, from our list of {len(choices)} {LISTS[ask['field']]}" if len(choices) > 1 else "AI. It compared the meaning."


def no_suggestion(ask: dict, ai_note: str) -> str:
    """Why there is no suggestion. It must be true, so the AI is only named when it was really asked."""
    fixer = find_rule(ask["code"]).fixer
    if ask["field"] == "hsCode" and not is_blank(ask["old"]):
        return "Our sample list does not have this product code."
    if fixer == "person":
        return "Only a person can know this. The app never makes up a value."
    if ask["code"] == OWN_CHECK.code:
        return "There is a discount, and we do not know if it is already taken off."
    if fixer == "ai":
        return {"off": "The AI is switched off here, because there is no key.",
                "empty": "This was left empty and more than one answer is possible, so only you can know.",
                "no city": "We found no city that we know in the address, so nothing was sent to the AI.",
                "limit": f"You have used the {MAX_NEW_QUESTIONS} AI questions for this visit.",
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


def so_far(changes: list[Change], fresh: list[Change] = ()) -> str:
    """The short list of fixes under the question."""
    if not changes:
        return ""
    rows = "".join(f"<div><span>{escape(label)}</span><span>{_fixed(c, c in fresh)}</span></div>" for label, c in _grouped(changes))
    return f'<section class="sofar"><h2>Fixed so far</h2>{rows}</section>'


def changes_table(changes: list[Change]) -> str:
    if not changes:
        return ""
    rows = "".join(
        f'<tr><th scope="row">{escape(label)}</th><td class="was">{escape(show(c.old))}</td>'
        f'<td class="now">{escape(show(c.new))}</td><td>{FOUND_BY[c.by]}</td></tr>' for label, c in _grouped(changes))
    return ('<section class="card"><h2>What changed</h2><div class="scroll"><table class="lines changes"><thead><tr>'
            '<th scope="col">Field</th><th scope="col">Before</th><th scope="col">After</th><th scope="col">Found by</th>'
            f"</tr></thead><tbody>{rows}</tbody></table></div></section>")


def empty_sheet(text: str, checking: bool = False) -> str:
    return f'<section class="sheet empty">{_scan(checking)}<p>{escape(text)}</p></section>'


def sheet(invoice: dict, wrong: list[Place] = (), changes: list[Change] = (), active: bool = False,
          fresh: list[Change] = (), foot: str = "", checking: bool = False, stamp: bool = False) -> str:
    """Draw the invoice. Wrong fields get a red circle, and fixed fields show the old and the new value.

    active adds the yellow marker. fresh is what was changed just now, so only that is animated.
    """
    fixed = {c.place: c for c in changes}

    def mark(item: int | None, field: str, text: str) -> str:
        place = (item, field)
        if place in wrong:
            return (f'<span class="wrong"><span class="hl{" on" if active else ""}"></span><span class="ring"></span>'
                    f"<b>{escape(text)}</b></span>")
        if place in fixed:
            return _fixed(fixed[place], fixed[place] in fresh, short=True)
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


def code_choices() -> list[str]:
    return [f"{code}: {_curly(h.title)}{' (purchase)' if for_purchases(code) else ''}" for code, h in load_help().items()]


def code_help(text: str) -> str:
    """The page for one error code. text is what the person chose or typed."""
    code = read_code(text)
    source, url = load_source()
    document = f'<a href="{url}" target="_blank" rel="noopener">{escape(source)}</a>'
    help_ = load_help().get(code)
    if help_ is None:
        what = f"We have no help for code {code}" if code else "That is not an error code"
        why = (f"It is not one of the {len(load_help())} codes in {document}. Check the number again. If it is right, the code may be new, and we do not guess. Ask FBR or your tax adviser."
               if code else f"A code has four digits, such as 0052. All codes are in {document}.")
        return f'<section class="sheet help"><h2>{what}</h2><p>{why}</p></section>'

    rule = load_rulebook().get(code)
    label = f"FBR error {code}" + (", for purchase invoices" if for_purchases(code) else "") + (f": “{escape(rule.message)}”" if rule else "")
    place = _nice(help_.where) or LABELS.get(help_.field, "The field that FBR’s message names")
    if help_.field.isidentifier():
        place += f" (<code>{help_.field}</code>)"
    if help_.item:
        place += ", on the item that FBR’s reply names"
    steps = "".join(f"<li>{_nice(step)}</li>" for step in help_.steps)
    how = ("<h3>What you can do</h3><p>The problem is often not in the invoice itself.</p>" if help_.outside else "<h3>How to fix it</h3>") + f"<ol>{steps}</ol>"
    example = (f'<dl class="facts"><div><dt>Wrong</dt><dd class="was">{_nice(help_.wrong) or "Empty"}</dd></div>'
               f'<div><dt>Right</dt><dd class="now">{_nice(help_.right) or "Leave it empty"}</dd></div></dl>' if help_.wrong != help_.right else "")
    tip = f'<div class="note"><b>Good to know:</b> {_nice(help_.tip)}</div>' if help_.tip else ""
    return (
        f'<section class="sheet help"><div><h2>{_nice(help_.title)}</h2><p class="soft">{label}</p></div>'
        f"<div><h3>What it means</h3><p>{_nice(help_.meaning)}</p></div><div><h3>Where to look</h3><p>{place}</p></div>"
        f"<div>{how}</div>{example}{tip}"
        f'<p class="soft source">The meaning is from {document}, page {help_.page}. The steps are our own advice, in easy words. '
        "FBR can change its rules, so check with FBR or your tax adviser.</p></section>")


def _curly(text: str) -> str:
    return text.replace("'", "’")


def _nice(text: str) -> str:
    return escape(_curly(text))


def _grouped(changes: list[Change]) -> list[tuple[str, Change]]:
    """One row for the same fix in many items, with a label such as "Unit, items 1 to 11"."""
    groups: dict[str, list[Change]] = {}
    for c in changes:
        groups.setdefault(repr((c.field, c.old, c.new, c.by)), []).append(c)
    return [(LABELS[g[0].field] + _of_items([c.item for c in g if c.item]), g[0]) for g in groups.values()]


def _of_items(numbers: list[int]) -> str:
    return f", item{'s' if len(numbers) > 1 else ''} {item_numbers(numbers)}" if numbers else ""


def item_numbers(numbers: list[int]) -> str:
    """[1, 3, 4, 5, 9] is "1, 3 to 5 and 9"."""
    runs: list[list[int]] = []
    for n in numbers:
        if runs and n == runs[-1][-1] + 1:
            runs[-1].append(n)
        else:
            runs.append([n])
    parts = [part for run in runs for part in ([f"{run[0]} to {run[-1]}"] if len(run) > 2 else map(str, run))]
    return " and ".join(filter(None, [", ".join(parts[:-1]), parts[-1]]))


def _unit(value: Any, quantity: Any = None) -> str:
    return ("piece" if quantity == 1 else "pieces") if value == PIECES else "unit is empty" if is_blank(value) else show(value)


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and abs(value) < 10**15


def _scan(checking: bool) -> str:
    return '<div class="scan"></div>' if checking else ""
