import re
from pathlib import Path

import tomllib

ROOT = Path(__file__).parent.parent
LOCKED = {re.match(r"[a-z0-9-]+", line)[0]: line for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
          if line and not line.startswith("#")}


def test_every_version_is_exact():
    assert len(LOCKED) > 50
    assert all(re.match(r"[a-z0-9-]+==[0-9]", line) for line in LOCKED.values())


def test_nothing_the_app_needs_is_missing():
    needed = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["dependencies"]
    assert {re.match(r"[a-z0-9-]+", name)[0] for name in needed} <= set(LOCKED)


def test_privacy_text_matches_what_goes_to_the_ai(invoice, item):
    """If the AI gets one more fact, the privacy text must say so."""
    from fbr_fixer.ai import _facts

    assert set(_facts(invoice, "0099", 1)) == {"typed value", "product", "description on the invoice", "sale type", "tax rate", "unit"}
    assert set(_facts(invoice, "0074", None)) == {"typed value", "city"}
