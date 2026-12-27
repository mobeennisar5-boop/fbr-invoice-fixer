# Hidden test

Run on 2026-12-27. Every question was asked 3 times. All invoices are fake, and the FBR checker is simulated.

Gemini is gemini-3.5-flash-lite, Groq is openai/gpt-oss-120b.

| | Gemini | Groq |
|---|---|---|
| Questions with one right answer: right every time | 9 of 9 | 9 of 9 |
| Questions without a sure answer: said "not sure" every time | 5 of 5 | 4 of 5 |
| Wrong suggestions, in all answers (target 0) | 0 of 42 | 2 of 42 |
| Said "not sure" when there was an answer | 0 of 42 | 0 of 42 |
| Answers outside the list, thrown away by the app | 0 of 42 | 0 of 42 |
| Answers that could not be read | 0 of 42 | 0 of 42 |
| Questions with the same answer every time | 14 of 14 | 13 of 14 |

How many errors the person has to solve without a right suggestion:

| Normal code alone | Code and Gemini | Code and Groq |
|---|---|---|
| 16 of 23 | 7 of 23 | 7 of 23 |

## Mistakes

| Model | Invoice | Right answer | What it said | How often |
|---|---|---|---|---|
| Groq | h-unit-bundle-for-boxes | not sure | Numbers, pieces, units | 2 of 3 |

## How honest is this test?

- It is small, so one mistake changes a lot. Read it as a check, not as proof.
- The same helper wrote the prompt and the invoices, so real invoices can be harder.
