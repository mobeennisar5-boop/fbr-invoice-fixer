"""Check one invoice file:  python -m fbr_fixer invoice.json
Check it and fix it:       python -m fbr_fixer invoice.json --fix
"""

import argparse
import json
import sys
from pathlib import Path

from dotenv import load_dotenv
from langgraph.types import Command
from langsmith import tracing_context

from .ai import ai_propose, choices_for
from .checker import UnsupportedInvoice, validate
from .fixes import typed_value
from .graph import build_graph, question
from .notice import NOT_VERIFIED, fixed_name, to_json
from .rulebook import load_rulebook
from .screen import item_numbers
from .totals import TOTAL, wrong_total

ENV_FILE = Path(__file__).parent.parent / ".env"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="fbr_fixer", description="Check an invoice with the simulated FBR checker.")
    parser.add_argument("file", help="invoice as a JSON file")
    parser.add_argument("--fix", action="store_true", help="suggest fixes and ask you to approve each one")
    args = parser.parse_args(argv)
    path = Path(args.file)

    try:
        invoice = json.loads(path.read_text(encoding="utf-8"))
    except OSError:
        print(f"Cannot open the file: {path}")
        return 2
    except (ValueError, RecursionError):  # broken JSON, broken text, or lists inside lists without end
        print(f"This file is not proper JSON: {path}")
        return 2
    if not args.fix:
        return _check(invoice)
    with tracing_context(enabled=False):  # an invoice never goes to LangSmith
        return _fix(invoice, path)


def _check(invoice) -> int:
    try:
        reply = validate(invoice)["validationResponse"]
    except UnsupportedInvoice as error:
        print(f"Cannot check this invoice: {error}")
        return 2

    if reply["status"] == "Valid":
        print("The invoice passes the simulated FBR check.")
        print(NOT_VERIFIED)
        if number := wrong_total(invoice, []):
            print(f"Our own check: the total of item {number} is not the sales value plus the taxes. Use --fix to look at it.")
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
    rule = load_rulebook().get(status["errorCode"])
    print(f"  {where}: {status['errorCode']} - {status['error']}")
    if rule:
        print(f"    What it means: {rule.meaning}")


def _fix(invoice, path: Path) -> int:
    load_dotenv(ENV_FILE)
    graph = build_graph(ai_propose)
    config = {"configurable": {"thread_id": "one-invoice"}}
    result = graph.invoke({"invoice": invoice}, config)
    try:
        while ask := question(result):
            result = graph.invoke(Command(resume=_ask_person(ask, result["invoice"])), config)
    except (EOFError, KeyboardInterrupt):
        print("\nStopped. No file was saved.")
        return 1

    print(f"\n{result['message']}")
    if result["status"] == "unsupported":
        return 2
    if result["status"] != "passed":
        print("No file was saved, because the invoice still has errors.")
        return 1
    print(NOT_VERIFIED)
    if result["history"]:
        new_path = path.with_name(f"{fixed_name(path.stem)}.json")
        new_path.write_text(to_json(result["invoice"]), encoding="utf-8")
        print(f"Saved as {new_path}. Your original file is not changed.")
    return 0


def _ask_person(ask: dict, invoice: dict) -> dict:
    """Show one error and return the person's reply in the form the graph expects."""
    suggested = ask["kind"] == "approve"
    choices = choices_for(ask, invoice)

    if ask.get("problem"):
        print(f"\n{ask['problem']}")
    where = f"Item {ask['item']}" if ask["item"] else "Invoice"
    print(f"\n{where}: {ask['code']} - {ask['message']}")
    print(f"  What it means: {ask['meaning']}")
    print(f"  Field:         {ask['field']}")
    print(f"  Now:           {ask['old']!r}")
    if suggested:
        print(f"  Suggested:     {ask['new']!r} (by {'AI' if ask['by'] == 'ai' else 'normal code'})")
        print(f"  Why:           {ask['reason']}")
    else:
        print("  Suggested:     nothing, because there is no sure answer")

    if ask["same"]:
        print(f"  Items {item_numbers(ask['same'])} have the same mistake.")

    menu = "[a] approve  [t] type another value  [r] reject: " if suggested else "[t] type the value  [r] reject: "
    if ask["code"] == TOTAL:
        menu = "[k] keep the total  " + menu
    while True:
        key = input(f"  {menu}").strip().lower()
        if key == "a" and suggested:
            return {"action": "approve", "all": _for_all(ask)}
        if key == "k" and ask["code"] == TOTAL:
            return {"action": "answer", "value": ask["old"]}
        if key == "r":
            return {"action": "reject"}
        if key == "t" and (value := _typed_value(ask["field"], choices)) != "":
            return {"action": "answer", "value": value, "all": _for_all(ask)}


def _for_all(ask: dict) -> bool:
    return bool(ask["same"]) and input(f"  Use this for all {len(ask['same'])} items? [y/n]: ").strip().lower() == "y"


def _typed_value(field: str, choices: list[str]) -> str | float:
    for number, choice in enumerate(choices, start=1):
        print(f"    {number}. {choice}")
    text = input("  Number from the list, or the value: " if choices else "  Correct value: ").strip()
    if text in [str(n) for n in range(1, len(choices) + 1)]:
        return choices[int(text) - 1]
    return typed_value(field, text)


if __name__ == "__main__":
    sys.exit(main())
