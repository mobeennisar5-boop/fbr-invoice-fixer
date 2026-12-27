# Practice test

Run on 2026-12-27. Every question was asked 3 times. All invoices are fake, and the FBR checker is simulated.

Gemini is gemini-3.5-flash-lite, Groq is openai/gpt-oss-120b.

| | Gemini | Groq |
|---|---|---|
| Questions with one right answer: right every time | 7 of 7 | 7 of 7 |
| Questions without a sure answer: said "not sure" every time | 4 of 4 | 3 of 4 |
| Wrong suggestions, in all answers (target 0) | 0 of 33 | 3 of 33 |
| Said "not sure" when there was an answer | 0 of 33 | 0 of 33 |
| Answers outside the list, thrown away by the app | 0 of 33 | 0 of 33 |
| Answers that could not be read | 0 of 33 | 0 of 33 |
| Questions with the same answer every time | 11 of 11 | 11 of 11 |

How many errors the person has to solve without a right suggestion:

| Normal code alone | Code and Gemini | Code and Groq |
|---|---|---|
| 17 of 45 | 10 of 45 | 10 of 45 |

## Mistakes

| Model | Invoice | Right answer | What it said | How often |
|---|---|---|---|---|
| Groq | unit-lot-for-boxes | not sure | Numbers, pieces, units | 3 of 3 |
