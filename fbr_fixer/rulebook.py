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

    steps: list[str]
    wrong: str  # an example; empty means the field is empty
    right: str
    tip: str  # where FBR's document is not clear
    also: list[str]  # other codes with the same fix


def _read(name: str) -> dict:
    return json.loads((DATA / name).read_text(encoding="utf-8"))


@cache
def load_rulebook() -> dict[str, Rule]:
    return {row["code"]: Rule(**row) for row in _read("rulebook.json")["rules"]}


@cache
def load_help() -> dict[str, Help]:
    return {code: Help(**row) for code, row in _read("help.json")["help"].items()}


@cache
def load_source() -> tuple[str, str]:
    """The name and the address of FBR's document."""
    book = _read("rulebook.json")
    return book["source"], book["url"]


def read_code(text: str) -> str:
    """The code in what a person typed: "52", "0052" and "Error 0052: ..." all give "0052". Empty when there is none."""
    found = re.search(r"(?<![0-9])[0-9]{1,4}(?![0-9])", text)
    return found[0].zfill(4) if found else ""


def help_code(code: str) -> str | None:
    """The code whose help fits: itself, or the one with the same fix. None when we do not know the code."""
    return next((known for known, help_ in load_help().items() if code == known or code in help_.also), None)


@cache
def load_reference() -> dict:
    return _read("reference.json")
