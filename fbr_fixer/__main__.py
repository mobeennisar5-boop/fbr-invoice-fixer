"""Check one invoice file: python -m fbr_fixer invoice.json"""

import argparse
import json
import sys
from pathlib import Path

from .checker import UnsupportedInvoice, validate
from .rulebook import load_rulebook


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="fbr_fixer", description="Check an invoice with the simulated FBR checker.")
    parser.add_argument("file", help="invoice as a JSON file")
    path = Path(parser.parse_args(argv).file)

    try:
        reply = validate(json.loads(path.read_text(encoding="utf-8")))["validationResponse"]
    except UnsupportedInvoice as error:
        print(f"Cannot check this invoice: {error}")
        return 2
    except OSError:
        print(f"Cannot open the file: {path}")
        return 2
    except ValueError:  # broken JSON or broken text
        print(f"This file is not proper JSON: {path}")
        return 2

    if reply["status"] == "Valid":
        print("The invoice passes the simulated FBR check.")
        return 0

    print("The invoice has errors (simulated FBR check):")
    if reply["invoiceStatuses"] is None:
        _show("Invoice", reply)
    else:
        for status in reply["invoiceStatuses"]:
            if status["errorCode"]:
                _show(f"Item {status['itemSNo']}", status)
    return 1


def _show(where: str, status: dict) -> None:
    rule = load_rulebook()[status["errorCode"]]
    print(f"  {where}: {status['errorCode']} - {status['error']}")
    print(f"    What it means: {rule.meaning}")


if __name__ == "__main__":
    sys.exit(main())
