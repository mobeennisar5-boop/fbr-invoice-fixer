# FBR Invoice Fixer

[![Tests](https://github.com/mobeennisar5-boop/fbr-invoice-fixer/actions/workflows/tests.yml/badge.svg)](https://github.com/mobeennisar5-boop/fbr-invoice-fixer/actions/workflows/tests.yml)

An AI agent that finds and fixes errors in tax invoices rejected by FBR (Pakistan). A person approves every fix.

**[Open the app](https://fbr-invoice-fixer.streamlit.app)** · **[Watch the demo (78 seconds, no sound)](docs/demo.mp4)**

[![The app suggests a province for an invoice where it is missing, gives the reason, and waits for approval](docs/screen.png)](docs/demo.mp4)

> This project uses a **simulated** FBR checker. It never connects to the real FBR system, and all invoices are fake. Do not use it for real tax work.

The app sleeps when nobody has used it for 12 hours. Then press the button to wake it up, and wait a little.

## The problem

FBR refuses a tax invoice with a short code, such as 0099. The seller has to find out what it means, which field is wrong and what to write there. This app explains the code, suggests a fix, and changes nothing before a person approves it.

## How it works

```mermaid
flowchart LR
    A[Invoice] --> B[Check<br>simulated FBR checker]
    B -->|error code| C[Find the field]
    C --> D{Who can know<br>the answer?}
    D -->|one sure answer| E[Normal code]
    D -->|a word from a list| F[AI chooses,<br>or is not sure]
    D -->|nobody else| G[Ask the person]
    E --> H[Person decides]
    F --> H
    G --> H
    H -->|approve or type| B
    H -->|reject| I[Stop, nothing saved]
    B -->|no errors| J[Fixed file]
```

- **LangGraph** runs these steps and pauses at "Person decides". After every fix the whole invoice is checked again.
- **Normal code** suggests fixes for 10 codes. The **AI** is asked for only 3, and it can only choose from a list. For the other 5, only a person can know the answer.
- The app stops when the same error is still there after 3 tries.

## Does the AI get it right?

The final test had 20 invoices that were kept apart while the prompt was made. The AI got 14 questions, and each was asked 3 times (27 December 2026):

| | Gemini (own computer) | Groq (online app) |
|---|---|---|
| Right, when there was one right answer | 27 of 27 | 27 of 27 |
| "Not sure", when nobody could know | 15 of 15 | 13 of 15 |
| **Wrong suggestions** (target 0) | **0 of 42** | **2 of 42** |

- **The 2 wrong ones** were the same question: boxes sold by the "bundle". Groq changed the unit to pieces, but nobody knows how many pieces are in a bundle. The prompt was not changed after this, because then the test would no longer be hidden.
- **Does the AI help?** The invoices had 23 errors. With normal code alone the person has to solve 16 of them. With the AI it is 7, and those 7 need a person anyway.
- **It is a small test.** Read it as a check, not as proof.

## Demo and real use

This is a demo. A company that wants to use it for real work needs more:

| | This demo | Real use |
|---|---|---|
| Checker | Simulated, with 18 of the 108 codes | FBR's own test system first, with a token from FBR |
| Products, units and rates | 11 sample products | FBR's full lists, updated often |
| AI | Free plan, fake data only | A paid plan with a data agreement, or a model on the company's own computer |
| Access | Public page without login | Company login, and a record of who approved what |
| Tax rules | Standard rate, reduced rate and 3rd schedule | All sale types, checked by a tax adviser |

## Try it

The quickest way is the [online app](https://fbr-invoice-fixer.streamlit.app). To run it on your own computer, you need Python 3.11 or newer. Open a terminal in this folder:

```
pip install -r requirements.txt
streamlit run app.py
```

The screen opens in your browser. Choose "Three mistakes" and press "Check this invoice". A red circle shows what is wrong, and blue shows what is fixed.

If you already have an error code from FBR, press "I have an error code". The app shows what the code means, where to look and how to fix it, for all 108 codes in version 1.12 of FBR's document: 86 for sales and 22 for purchases. It needs no invoice and no AI. The app itself only fixes 18 of them.

To use your own file, press "Use my own file" and download the Excel template. Type a made-up invoice over the example, save it, and upload it. The "Lists" page in the template shows the sellers, products and units that the practice checker knows. The fixed invoice comes back as Excel and as JSON. Both files start with "SIMULATION: not checked by FBR."

You can also work without the screen (JSON files only):

```
python -m fbr_fixer examples/0002_dashes_in_buyer_number.json
```

To fix the invoice too, add `--fix`. You approve, reject or change every suggestion. The result goes into a new file ending in `_practice_fixed.json`, and your original file stays the same:

```
python -m fbr_fixer examples/0002_dashes_in_buyer_number.json --fix
```

Run the tests (they need no key and no internet):

```
pip install pytest
python -m pytest
```

## Turn on the AI

Copy `.env.example`, name the copy `.env`, and put a free Gemini key and a free Groq key in it. Without keys the app still works, but it asks you instead of the AI.

- Normal code makes the list of allowed answers. The AI picks one and gives a reason, or says it is not sure. An answer outside the list is thrown away.
- The AI is asked only about units and provinces. Sale types and tax rates are tax decisions: normal code suggests one when our list leaves a single answer, and a person chooses otherwise.
- If a unit is empty and the product can have more than one, the AI is not asked, because it could only guess.
- If many items have the same wrong unit, sale type or tax rate, one answer can fix them all. The person chooses this with a button that says how many items it changes. Amounts are always decided one by one.
- On the screen, the same question is asked only once: the answer is remembered for all visitors. Each visitor can cause 10 new AI questions. After that the app asks the person. The scoring always asks the AI again.
- If Gemini is down, Groq is the backup. If both are down, the app asks you.
- Buyer and seller names, tax numbers and full addresses are not sent to the AI. For a province it gets the typed value and the city. Only a name from our own list of places can be sent (`fbr_fixer/data/places.json`), so a house number never leaves. If we know no city in the address and no province was typed, the AI is not asked. For an item it gets the product, description, sale type, rate and unit.
- Free Gemini uses what you send to improve Google's products. Use fake invoices only.

## Put it online

The app can run for free on [Streamlit Community Cloud](https://share.streamlit.io), straight from GitHub. The main file is `app.py`. Choose Python 3.14 under "Advanced settings". `requirements.txt` has the exact versions that were tested.

1. Make a **new** Groq key, only for the online app. If something goes wrong, delete that key. The app then asks the visitor instead of the AI.
2. Put the key in the app's "Secrets" on Streamlit, never in GitHub:

```
GROQ_API_KEY = "your new key"
```

Only Groq is used online. Gemini works only when there is a `.env` file, so only on your own computer. A Gemini key in "Secrets" is ignored, because the free plan may not serve visitors in Europe or the UK, and Google may use what is sent.

There is no backup online. If Groq is down or its daily limit is used up, the app asks the visitor.

## Score the AI

```
python -m evals.run dev
python -m evals.run hidden
```

- `dev` is a practice set of 37 invoices. It is used to improve the prompt.
- `hidden` is the final exam: 20 other invoices, with 13 questions for the AI. In 4 of them the only right answer is "I am not sure". It was 14 in the final exam: since then the app itself sees that one address has no city. The prompt and the models must not be changed after looking at these results. If it is, the report says so.
- Gemini and Groq are scored separately, and every question is asked 3 times.
- The most important number is wrong suggestions, and the target is 0. "Not sure" only costs the person some typing, but a wrong suggestion can be approved by mistake.
- The results are saved in `evals/results/`, with every answer the models gave.
- The script asks slowly because of the free limits. If a limit stops it, run the same command again and it continues.
- If `LANGSMITH_API_KEY` is in `.env`, the scoring runs also go to LangSmith. Only these fake invoices are sent. The app itself never sends an invoice there.

### What the practice tests found

Each test had 12 questions, asked 3 times (26 December 2026):

| | Gemini, test 1 | Gemini, test 2 | Groq, test 1 | Groq, test 2 |
|---|---|---|---|---|
| Right, when there was one right answer | 19 of 21 | 21 of 21 | 21 of 21 | 21 of 21 |
| "Not sure", when nobody could know | 15 of 15 | 13 of 15 | 9 of 15 | 11 of 15 |
| Wrong suggestions | 0 of 36 | 2 of 36 | 6 of 36 | 4 of 36 |

Two questions were replaced by harder ones after test 1, so the two tests are not exactly the same.

- **Empty cells.** Groq filled them with what is usual for the product. Now the app asks a person.
- **Made-up tax rules.** Groq said "Tractors are not reduced rate goods" and Gemini said "Farm tractors are standard goods under Pakistan sales tax rules". Nothing we sent says that. Now the AI is never asked about sale types.
- **Cities.** Gemini sometimes did not answer when a city was typed in place of a province. A line in the prompt solved this.
- **Unclear units.** Groq read "1 lot" as pieces. The backup is now a bigger model (`gpt-oss-120b`). We did not add this example to the prompt, because the hidden test has similar questions.

The hidden test had 15 questions for the AI. When sale types moved to normal code, one of them moved too, before any model had seen the hidden test.

## What is inside

- `TERMS.md` has the terms and the privacy text, which the app shows at the bottom of the page.
- `requirements.txt` has the exact version of every package. GitHub runs all tests with them after every push.
- `app.py` is the Streamlit screen. `style.css` and `.streamlit/config.toml` hold its look.
- `fbr_fixer/screen.py` draws the invoice and writes the words on the screen.
- `fbr_fixer/excel.py` makes the Excel template, and reads and writes invoices in it. No AI is used for this.
- `fbr_fixer/notice.py` writes on every result and file that FBR did not check it.
- `fbr_fixer/checker.py` checks an invoice and replies in FBR's format.
- `fbr_fixer/fixes.py` suggests sure fixes for 10 error codes. If there is any doubt, it leaves the choice to a person.
- `fbr_fixer/totals.py` checks that each total is the sales value plus the taxes.
- `fbr_fixer/ai.py` asks the AI to choose from a list, for 3 more error codes.
- `fbr_fixer/graph.py` runs the steps with LangGraph. It pauses and asks a person before every change.
- `fbr_fixer/data/rulebook.json` explains 18 FBR error codes in easy words, with the page number in FBR's document.
- `fbr_fixer/data/help.json` and `more_help.json` have the steps for all 108 codes, for people who only have the code. When FBR adds a code, it must be added there.
- `fbr_fixer/data/reference.json` holds small sample lists of products, units and rates.
- `docs/` has the demo video and the build plan.
- `examples/` has one good invoice and eight broken ones. The file name shows the first error.
- `evals/` has 57 fake broken invoices with known answers, and the code that scores the AI with them.

## Where the rules come from

The codes and messages come from [FBR's technical document, version 1.12](https://download1.fbr.gov.pk/Docs/20257301172130815TechnicalDocumentationforDIAPIV1.12.pdf). FBR prints the messages but not the exact checks behind them. Where we had to choose, the `note` in the rule book says so.

## Limits

- If FBR adds or changes a code, the rule book must be updated by hand. The app hands an unknown code to a person.
- Covers 18 error codes on sale invoices, for standard rate, reduced rate and 3rd schedule goods.
- The screen is tested with Streamlit 1.69. After an upgrade, the look must be checked again.
- Does not check further tax or SRO numbers.
- The total is our own check, because FBR's document has no error code for it and does not say how it is made. The app only asks, and you can keep your total. A total of 0 is not asked about, because FBR's own sample has 0.
- The limit of 10 AI questions starts again when the page is opened again. It protects against accidents, not against somebody who wants to break it.
- `pillow` 13.0.0, which Streamlit installs, has a known problem (CVE-2026-137940) in a function for doing arithmetic with pictures. The app does not use that function and accepts no pictures. Update it when 13.1.0 is out.
- At most 200 items in one invoice, and 500 characters in one field. A bigger invoice is refused, never shortened.
- Excel files must use our template. PDF files and photos cannot be read.
- Product, unit and rate lists are samples, not FBR's full lists.
