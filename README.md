# FBR Invoice Fixer

An AI agent that will find and fix errors in tax invoices rejected by FBR (Pakistan). A person approves every fix.

**Status:** the practice checker, the fixes that need no AI, and the LangGraph flow with approval are ready. The AI fixes and the screen come next. See [docs/build-plan.md](docs/build-plan.md).

> This project uses a **simulated** FBR checker. It never connects to the real FBR system, and all invoices are fake. Do not use it for real tax work.

## Try it

You need Python 3.11 or newer. Open a terminal in this folder:

```
python -m fbr_fixer examples/0002_dashes_in_buyer_number.json
```

Run the tests:

```
pip install langgraph pytest
python -m pytest
```

## What is inside

- `fbr_fixer/checker.py` checks an invoice and replies in FBR's format.
- `fbr_fixer/fixes.py` suggests sure fixes for 7 error codes. If there is any doubt, it leaves the choice to a person.
- `fbr_fixer/graph.py` runs the steps with LangGraph. It pauses and asks a person before every change.
- `fbr_fixer/data/rulebook.json` explains 18 FBR error codes in easy words, with the page number in FBR's document.
- `fbr_fixer/data/reference.json` holds small sample lists of products, units and rates.
- `examples/` has one good invoice and five broken ones. The file name shows the expected error.
- `evals/` has 30 fake broken invoices with known answers, used to score the agent.

## Where the rules come from

The codes and messages come from [FBR's technical document, version 1.12](https://download1.fbr.gov.pk/Docs/20257301172130815TechnicalDocumentationforDIAPIV1.12.pdf). FBR prints the messages but not the exact checks behind them. Where we had to choose, the `note` in the rule book says so.

## Limits

- Covers 18 error codes on sale invoices, for standard rate, reduced rate and 3rd schedule goods.
- Does not check further tax, total value, or SRO numbers.
- Product, unit and rate lists are samples, not FBR's full lists.
