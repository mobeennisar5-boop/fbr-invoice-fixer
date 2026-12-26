"""Loads the rule book (what each FBR error code means) and the sample lists."""

import json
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


def _read(name: str) -> dict:
    return json.loads((DATA / name).read_text(encoding="utf-8"))


@cache
def load_rulebook() -> dict[str, Rule]:
    return {row["code"]: Rule(**row) for row in _read("rulebook.json")["rules"]}


@cache
def load_reference() -> dict:
    return _read("reference.json")
