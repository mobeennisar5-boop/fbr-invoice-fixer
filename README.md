# FBR Invoice Fixer

An AI agent that finds and fixes errors in tax invoices rejected by FBR (Pakistan). A person approves every fix.

**Status:** the practice checker, the LangGraph flow with approval, the fixes by normal code and AI, the screen and the scoring are ready. The online version comes next. See [docs/build-plan.md](docs/build-plan.md).

> This project uses a **simulated** FBR checker. It never connects to the real FBR system, and all invoices are fake. Do not use it for real tax work.

## Try it

You need Python 3.11 or newer. Open a terminal in this folder:

```
pip install langgraph langchain-google-genai langchain-groq python-dotenv openpyxl pytest "streamlit>=1.69,<1.70"
streamlit run app.py
```

The screen opens in your browser. Choose "Three mistakes" and press "Check this invoice". A red circle shows what is wrong, and blue shows what is fixed.

To use your own file, press "Use my own file" and download the Excel template. Type a made-up invoice over the example, save it, and upload it. The "Lists" page in the template shows the sellers, products and units that the practice checker knows. The fixed invoice comes back as Excel and as JSON.

You can also work without the screen (JSON files only):

```
python -m fbr_fixer examples/0002_dashes_in_buyer_number.json
```

To fix the invoice too, add `--fix`. You approve, reject or change every suggestion. The result goes into a new file ending in `_fixed.json`, and your original file stays the same:

```
python -m fbr_fixer examples/0002_dashes_in_buyer_number.json --fix
```

Run the tests (they need no key and no internet):

```
python -m pytest
```

## Turn on the AI

Copy `.env.example`, name the copy `.env`, and put a free Gemini key and a free Groq key in it. Without keys the app still works, but it asks you instead of the AI.

- Normal code makes the list of allowed answers. The AI picks one and gives a reason, or says it is not sure. An answer outside the list is thrown away.
- If the list has only one sale type or tax rate, no AI is used, because there is nothing to choose.
- If a unit is empty and the product can have more than one, the AI is not asked, because it could only guess. The same is true for a sale type when the tax rate is empty too.
- If Gemini is down, Groq is the backup. If both are down, the app asks you.
- Buyer and seller names, tax numbers and full addresses are not sent to the AI. For a province it gets the typed value and the city. For an item it gets the product, description, sale type, rate and unit.
- Free Gemini uses what you send to improve Google's products. Use fake invoices only.

## Score the AI

```
python -m evals.run dev
python -m evals.run hidden
```

- `dev` is a practice set of 37 invoices. It is used to improve the prompt.
- `hidden` is the final exam: 20 other invoices, with 15 questions for the AI. In 5 of them the only right answer is "I am not sure". The prompt must not be changed after looking at these results. If it is, the report says so.
- Gemini and Groq are scored separately, and every question is asked 3 times.
- The most important number is wrong suggestions, and the target is 0. "Not sure" only costs the person some typing, but a wrong suggestion can be approved by mistake.
- The results are saved in `evals/results/`, with every answer the models gave.
- The script asks slowly because of the free limits. If a limit stops it, run the same command again and it continues.
- If `LANGSMITH_API_KEY` is in `.env`, the scoring runs also go to LangSmith. Only these fake invoices are sent. The app itself never sends an invoice there.

### What the first practice test found

12 questions, each asked 3 times (26 December 2026):

| | Gemini | Groq (backup) |
|---|---|---|
| Right, when there was one right answer | 19 of 21 | 21 of 21 |
| "Not sure", when nobody could know | 15 of 15 | 9 of 15 |
| Wrong suggestions | 0 of 36 | 6 of 36 |

- Groq filled empty cells with what is usual for the product. It also made up a reason: "Tractors are not reduced rate goods". Now normal code stops this, and the AI is not asked about such cells.
- Gemini sometimes did not answer when a city was typed in place of a province. Now the prompt explains this.
- Two of the practice questions are new after this change, so later practice scores are not the same test as this one.

## What is inside

- `app.py` is the Streamlit screen. `style.css` and `.streamlit/config.toml` hold its look.
- `fbr_fixer/screen.py` draws the invoice and writes the words on the screen.
- `fbr_fixer/excel.py` makes the Excel template, and reads and writes invoices in it. No AI is used for this.
- `fbr_fixer/checker.py` checks an invoice and replies in FBR's format.
- `fbr_fixer/fixes.py` suggests sure fixes for 7 error codes. If there is any doubt, it leaves the choice to a person.
- `fbr_fixer/ai.py` asks the AI to choose from a list, for up to 6 more error codes.
- `fbr_fixer/graph.py` runs the steps with LangGraph. It pauses and asks a person before every change.
- `fbr_fixer/data/rulebook.json` explains 18 FBR error codes in easy words, with the page number in FBR's document.
- `fbr_fixer/data/reference.json` holds small sample lists of products, units and rates.
- `examples/` has one good invoice and eight broken ones. The file name shows the first error.
- `evals/` has 57 fake broken invoices with known answers, and the code that scores the AI with them.

## Where the rules come from

The codes and messages come from [FBR's technical document, version 1.12](https://download1.fbr.gov.pk/Docs/20257301172130815TechnicalDocumentationforDIAPIV1.12.pdf). FBR prints the messages but not the exact checks behind them. Where we had to choose, the `note` in the rule book says so.

## Limits

- If FBR adds or changes a code, the rule book must be updated by hand. The app hands an unknown code to a person.
- Covers 18 error codes on sale invoices, for standard rate, reduced rate and 3rd schedule goods.
- The screen is tested with Streamlit 1.69. After an upgrade, the look must be checked again.
- Does not check further tax, total value, or SRO numbers.
- Excel files must use our template. PDF files and photos cannot be read.
- The hidden test is small (15 questions for the AI), so its scores are a check, not proof.
- Product, unit and rate lists are samples, not FBR's full lists.
