# FBR Invoice Fixer build plan

**Goal:** an AI agent that fixes sales invoices rejected by a simulated FBR checker, with a person approving every fix.

**Design:** https://claude.ai/artifact/VBL7D93eNkfJTzstewUfHS (approved 2026-12-25)

**How it is built:** fixed LangGraph steps. Normal code makes the sure fixes, AI only picks from allowed lists, and a person supplies missing facts. The checker replies in FBR's own response format.

**Tools:** Python 3.11+, LangGraph, LangChain (Gemini, Groq backup), LangSmith, Streamlit, pytest.

## Rules for every task

- Free tools only. Fake invoices only. The screen and README say "simulated FBR checker".
- Codes and messages come from FBR's document v1.12, never from the private guide.
- The 18 codes: 0001 0002 0005 0009 0013 0019 0046 0052 0053 0058 0073 0074 0090 0091 0099 0102 0104 0300.
- Scenarios: SN001, SN002, SN005, SN008.
- Nothing changes in an invoice without approval. The agent never makes up a number, price or product code.
- API keys live in `.env`, which is never committed.
- Write the test first, see it fail, then write the code.

## Inputs most likely to break it

1. Numbers typed as text, such as `"1,000.00"`: give 0300, do not crash. (Task 2)
2. A date that looks right but is not real, such as `2025-02-30`: give 0005. (Task 2)
3. An invoice with many items where only one is bad: only that item fails. (Task 2)
4. An invoice outside our scope, such as a debit note or steel sale: say "not supported", not a fake error code. (Task 2)
5. A file that is not proper JSON: show one clear line, not a Python error page. (Task 3)

## Week 1: checker, test invoices, normal-code fixes

### Task 1: Rule book and sample lists
Files: `fbr_fixer/data/rulebook.json`, `fbr_fixer/data/reference.json`, `fbr_fixer/rulebook.py`, `tests/test_rulebook.py`

- `load_rulebook() -> dict[str, Rule]`. `Rule` has `code, message, meaning, field, level ("invoice" or "item"), fixer ("code", "ai" or "person"), page, note`.
- `load_reference() -> dict` with `provinces`, `registered_sellers`, `sale_types`, `unsupported_sale_types`, `products`. Each product has `description`, `uoms`, `sale_types` (sale type to allowed rates) and `source`.
- [x] Test: exactly the 18 codes, split 10 code, 3 AI, 5 person, each with a page from 36 to 41.

### Task 2: Practice checker
Files: `fbr_fixer/checker.py`, `tests/test_checker.py`

- `validate(invoice: dict, now: datetime | None = None) -> dict` in FBR's reply shape. `UnsupportedInvoice(ValueError)` for anything outside our scope.
- [x] Test: FBR's own sample item passes, every one of the 18 codes can be triggered, plus inputs 1 to 4 above.

### Task 3: Command line check and examples
Files: `fbr_fixer/__main__.py`, `examples/*.json`, `tests/test_cli.py`, `README.md`

- `python -m fbr_fixer invoice.json` prints the result in easy words. Exit code 0 passes, 1 has errors, 2 cannot be read.
- [x] Test: good file, broken file, not-JSON file.

### Task 4: Normal-code fixes
Files: `fbr_fixer/fixes.py`, `tests/test_fixes.py`

- `propose(invoice: dict, code: str, item: int | None) -> Fix | None`. `Fix` has `path, old, new, reason, by`. `None` means a person is needed. `apply_fix(invoice, fix) -> dict` returns a new invoice.
- [x] Test: one sure fix for each of 0002, 0005, 0053, 0091, 0102, 0104, 0300. `05/04/2025` gives `None`. The input invoice is never changed.

### Task 5: First 30 test invoices
Files: `evals/build_cases.py`, `evals/cases_dev.json`, `tests/test_cases.py`

- Each case has `id, kind ("single", "multi" or "person"), needs_person, invoice, errors, expected_invoice`. `errors` lists `code, item, field` in the order the checker finds them. `expected_invoice` is empty when only a person can answer.
- 21 cases have one error, 6 have two or more, and 3 need a person.
- [x] Test: the checker returns the expected codes for each broken invoice, and every expected fixed invoice passes.

## Week 2: agent, AI fixes, screen

### Task 6: LangGraph flow
Files: `fbr_fixer/graph.py`, `tests/test_graph.py`

- `build_graph(ai_propose=None, checkpointer=None)`. `ai_propose` works like `propose` in `fixes.py` and is only called for the AI codes.
- `question(result)` gives what the graph is asking now. Reply with `Command(resume={"action": "approve"})`, `"reject"`, or `"answer"` with a `value`.
- The limit is 3 tries for the same error, so an invoice with many different errors can still be fixed.
- [x] Test without any AI: approve passes the invoice, reject hands over, the third failed try hands over, and nothing changes before approval.

### Task 7: AI fixes and `--fix`
Files: `fbr_fixer/ai.py`, `fbr_fixer/__main__.py`, `.env.example`, `tests/test_ai.py`, `tests/test_cli.py`

- `ai_propose(invoice, code, item, models=None) -> Fix | None`. `allowed_answers(invoice, code, item)` makes the list. An answer outside the list becomes `None`. Gemini first, Groq if Gemini fails.
- Changed on 2026-12-26: in our 30 test invoices, 11 of the 15 AI errors have only one allowed answer. So one sale type or rate is suggested by normal code. A unit still goes to the AI, because "KG" does not mean "pieces".
- Changed again after the practice tests: the AI made up tax rules, so sale types and rates (0013, 0046, 0052) are now decided in `fixes.py` or by a person. The AI has 3 codes: 0073, 0074, 0099. The backup is now `gpt-oss-120b`.
- `python -m fbr_fixer invoice.json --fix` asks for each fix and saves a new file.
- A code that is not in the rule book goes to a person and does not crash the app.
- [x] Test with a fake model: good answer, answer outside the list, not sure, one model down, both down, and no buyer details sent.
- [x] Tried with the real models on 2026-12-26: Kotli gave Azad Jammu and Kashmir, and KG for laptops gave no suggestion.

### Task 8: Streamlit screen
Files: `app.py`, `fbr_fixer/screen.py`, `style.css`, `.streamlit/config.toml`, `tests/test_app.py`, `tests/test_screen.py`

- Design, approved 2026-12-26: https://claude.ai/artifact/PNfdwRSENvGKGTp8ftKBU6
- Pick an example or upload JSON. See the wrong field in a red circle, the new value and the reason. Then approve, reject, or use a different value.
- `app.py` only asks and shows. The work is done by the same graph as `--fix`.
- An upload needs the "This is a fake invoice" switch. Only an invoice that passes can be downloaded.
- When there is no suggestion, the screen says the true reason: AI switched off, AI down, AI not sure, or only a person can know.
- Text from an uploaded file is always escaped before it is shown.
- [x] Test with Streamlit's own app tester: approve, reject, different value, refused value, upload, broken file, no key, AI down.

### Task 8.1: Excel upload
Files: `fbr_fixer/excel.py`, `app.py`, `tests/test_excel.py`, `tests/test_app.py`

- `template() -> bytes`, `read_excel(bytes) -> dict`, `to_excel(invoice, changes) -> bytes`. A file that cannot be read raises `ExcelProblem` with a message for the person.
- Plain code reads the file, not AI. Empty cells stay empty, so the app asks. A missing column is named.
- PDF and photos are left out, because AI could read a number wrong.
- [x] Test: good file, empty cells, Excel dates, long numbers, 18% kept as 0.18, moved columns, broken file, too big file.

## Week 3: scores and going live

### Task 9: Hidden 20 invoices and scoring
Files: `evals/cases_hidden.json`, `evals/run.py`, `evals/score.py`

- Scores: right suggestions, wrong suggestions (target 0), "not sure" when nobody can know, answers outside the list, and normal code alone against code plus AI. Saved to `evals/results/`, and sent to LangSmith when a key is set.
- The practice set grew from 30 to 37 invoices, with 4 where the AI must say it is not sure. The README says what each practice run found.
- After update 9.2: one practice run, then the hidden test, even if a few practice mistakes are left. More changes would only fit these few questions.
- [x] Test: the scorer gives known scores on a tiny made-up set.
- [x] Run both sets with the real models, and put the hidden scores in the README.

### Task 10: Go live
Before the public link, the five problems from the security audit are fixed one by one:
- [x] 10.1: the same item limit for JSON as for Excel, and a limit on text length
- [x] 10.2: remember AI answers, and limit new AI questions for each visitor. One answer can also fix the same mistake in many items
- [x] 10.3: only Groq online
- [x] 10.4: say "simulation" on the result and in the fixed files
- [x] 10.5: lock the package versions, run the tests on GitHub, and show terms and privacy in the app
- [x] 10.6: "I have an error code": the meaning and the fix for a code, without an invoice
- [x] 10.7: the same help for all 108 codes in FBR's document, not only our 18
- [x] 10.8: tell the person when the total is wrong, and never send a house number to the AI

Then:
- [x] Needs from Been: a GitHub repository and a Streamlit account. Online since 28 December 2026.
- [x] README with the flow picture, scores, limits and a short demo video.
