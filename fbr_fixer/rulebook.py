"""Loads the rule book (what each FBR error code means) and the sample lists."""

import json
import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path

DATA = Path(__file__).parent / "data"


@dataclass(frozen=True)
class Rule:
    code: str
    title: str  # short heading for the screen
    message: str  # FBR's own words
    meaning: str  # the same thing in easy words
    field: str
    level: str  # "invoice" or "item"
    fixer: str  # "code", "ai" or "person"
    page: int  # page in FBR's document
    note: str  # where the document is unclear and we had to choose


@dataclass(frozen=True)
class Help:
    """What a person can do about one error code, without giving us the invoice."""

    title: str
    meaning: str
    page: int
    steps: list[str]
    field: str = ""  # its name in FBR's format, when there is one
    where: str = ""  # the place in easy words; empty means the label of the field
    item: bool = False
    wrong: str = ""  # an example; empty means the field is empty, and two empty ones mean no example
    right: str = ""
    tip: str = ""  # where FBR's document is not clear
    outside: bool = False  # the problem is often not in the invoice itself


OWN_CHECK = Rule(
    code="TOTAL", title="The total does not match", message="This is our own check. FBR has no error code for it.",
    meaning="The total should be the sales value plus the taxes. If you just corrected a tax, the total can still be the old one.",
    field="totalValues", level="item", fixer="code", page=0, note="FBR's document does not say how the total is made.")


def _read(name: str) -> dict:
    return json.loads((DATA / name).read_text(encoding="utf-8"))


@cache
def load_rulebook() -> dict[str, Rule]:
    return {row["code"]: Rule(**row) for row in _read("rulebook.json")["rules"]}


def find_rule(code: str) -> Rule | None:
    """The rule for an FBR code, or for our own check of the total."""
    return OWN_CHECK if code == OWN_CHECK.code else load_rulebook().get(code)


@cache
def load_help() -> dict[str, Help]:
    """Every code in FBR's document. The rule book has the codes that our checker knows, more_help.json has the rest."""
    steps = _read("help.json")["help"]
    rows = {code: {"title": r.title, "meaning": r.meaning, "page": r.page, "field": r.field, "item": r.level == "item"} | steps[code]
            for code, r in load_rulebook().items()}
    for code, row in _read("more_help.json")["help"].items():
        rows[code] = rows[row["same"]] | {k: v for k, v in row.items() if k != "same"} if "same" in row else row
    return {code: Help(**rows[code]) for code in sorted(rows)}


@cache
def load_source() -> tuple[str, str]:
    """The name and the address of FBR's document."""
    book = _read("rulebook.json")
    return book["source"], book["url"]


def read_code(text: str) -> str:
    """The code in what a person typed: "52", "0052" and "Error 0052: ..." all give "0052". Empty when there is none."""
    found = re.search(r"(?<![0-9])[0-9]{1,4}(?![0-9])", text)
    return found[0].zfill(4) if found else ""


def for_purchases(code: str) -> bool:
    """FBR has its own list of codes for purchase invoices."""
    return "0156" <= code <= "0177"


@cache
def load_reference() -> dict:
    return _read("reference.json")


@cache
def load_places() -> dict[str, dict[str, str]]:
    """The cities and provinces that may be sent to the AI, each found by its name in small letters."""
    return {kind: {name.casefold(): name for name in _read("places.json")[kind]} for kind in ("cities", "provinces")}
