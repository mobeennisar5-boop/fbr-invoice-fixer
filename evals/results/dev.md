# Practice test

Run on 2026-12-26. Every question was asked 3 times. All invoices are fake, and the FBR checker is simulated.

| | Gemini | Groq |
|---|---|---|
| Questions with one right answer: right every time | 7 of 7 | 7 of 7 |
| Questions without a sure answer: said "not sure" every time | 4 of 5 | 3 of 5 |
| Wrong suggestions, in all answers (target 0) | 2 of 36 | 4 of 36 |
| Said "not sure" when there was an answer | 0 of 36 | 0 of 36 |
| Answers outside the list, thrown away by the app | 0 of 36 | 0 of 36 |
| Answers that could not be read | 0 of 36 | 0 of 36 |
| Questions with the same answer every time | 11 of 12 | 11 of 12 |

How many errors the person has to solve without a right suggestion:

| Normal code alone | Code and Gemini | Code and Groq |
|---|---|---|
| 17 of 45 | 10 of 45 | 10 of 45 |

## Mistakes

| Model | Invoice | Right answer | What it said | How often |
|---|---|---|---|---|
| Gemini | tractor-only-says-goods | not sure | Goods at Standard Rate (default) | 2 of 3 |
| Groq | unit-lot-for-boxes | not sure | Numbers, pieces, units | 3 of 3 |
| Groq | tractor-only-says-goods | not sure | Goods at Standard Rate (default) | 1 of 3 |
