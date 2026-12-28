"""Says that nothing here was checked by FBR: on the screen, and in every file that leaves the app."""

import json

NOT_VERIFIED = "FBR Verification: Not Available — Simulation Environment."
FILE_NOTE = "SIMULATION: not checked by FBR."
KEY = "simulation"  # an extra line at the start of a JSON file; the checker does not look at it
ENDING = "_practice_fixed"


def to_json(invoice: dict) -> str:
    """The fixed invoice as text for a file, with the note as the first line."""
    return json.dumps({KEY: FILE_NOTE} | {field: value for field, value in invoice.items() if field != KEY}, indent=2, ensure_ascii=False) + "\n"


def fixed_name(name: str) -> str:
    """The name for the fixed file, without its type. A file that is fixed twice does not get the ending twice."""
    return name.removesuffix(ENDING) + ENDING
