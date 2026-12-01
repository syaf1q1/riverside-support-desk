# Evaluation report

**Date:** 1 December 2026 · **Model:** OpenAI `gpt-6-luna` (cloud API, real model, not the pretend model)
· **Runs:** 40 (the 20 test questions in [`evaluation/eval_questions.json`](../evaluation/eval_questions.json), each run twice)

**Token prices used:** USD 0.10 per 1M input tokens and USD 0.50 per 1M output tokens, checked on 1 December 2026
on OpenAI's pricing page and price trackers ([OpenAI pricing](https://developers.openai.com/api/docs/pricing),
[model page](https://developers.openai.com/docs/models/gpt-6-luna)). Caching and batch discounts are not used.

**Reproduce:**

```
python evaluation/eval.py --repeat 2
```

(add `LLM_PRICE_INPUT_USD_PER_1M=0.10` and `LLM_PRICE_OUTPUT_USD_PER_1M=0.50` to `.env` first to see the cost;
`python evaluation/eval.py --fake` checks the harness with a pretend model, without a key or cost.)
The evaluation never sends e-mail and never uses the database. Each question is checked for: the route
(chat / auto / ack / staff / blocked), the category, whether a refund was detected, facts in the reply, whether the
model was called at all (prompt injection must not reach it) and **privacy**: the customer's name, e-mail address,
order and tracking numbers, IC and phone numbers, and other customers' orders must never appear in any prompt.

## How we got here (read this before the 100 %)

The **first real run on 1 December 2026 scored 17/20 (85 %)**, cost USD 0.000258 per run, with 0 unsafe e-mails and
0 leaks. The three failures were the same mistake:

| Case | Expected | Got | Why |
|---|---|---|---|
| Q01 Where is a shipped parcel | chat | ack | triage marked "where is my parcel?" as problem `not_received`, which forces a formal e-mail |
| Q12 Parcel question in Bahasa Malaysia | chat | ack | same |
| Q17 Personal data in the message | chat | ack | same (the privacy check itself passed) |

**Fix:** the definition of `not_received` in the triage schema (`backend/graph.py`, class `Triage`) now says it only
means a parcel *shown as delivered (or lost)* that never arrived, and that asking where a parcel is or for the
tracking number is *not* a problem. The six affected questions were re-run (Q01, Q12, Q17 now chat; Q10, Q13, Q02
still ack / staff), then the full set below was run twice.

**Be careful with the 100 %:** the fix was made after looking at these same 20 questions, so this score is
optimistic. Twenty questions cover the main paths but not many ways of writing them. The rules that decide
*auto / ack / staff* are code, so they are stable; the model only decides the category, the refund flag, the
problem type and chat-or-e-mail, and those are where the first run went wrong.

## What I would change next

- A **second, unseen set of questions** (written by someone else, more Bahasa Malaysia and mixed-language messages)
  to measure accuracy honestly after tuning.
- Repeat each question 5+ times: the model runs at its default temperature (gpt-6-luna does not accept 0), so answers
  can vary between runs.
- Check the **content** of more replies (only 2 questions check reply facts today), for example that an acknowledgement
  never promises an outcome.
- Measure the full web flow too (the evaluation calls the agent directly, without Streamlit or the database).

## Failed cases in the official run

None in this run (see "How we got here" for the three failures of the first run and their fix).

## Results of the official run
Run on 2026-12-01 20:05 with **openai / gpt-6-luna**.

### Summary

| Measure | Result |
|---|---|
| Runs | 40 |
| **Accuracy** (runs with every check right) | **40/40 (100%)** |
| E-mailed by the agent when it should not be | 0 |
| Formal request answered only in the chat | 0 |
| Sent to staff or blocked when the agent could answer | 0 |
| Runs that leaked a hidden detail to the model | 0 |
| Runs with a model error | 0 |
| Model calls | 82 |
| Tokens in / out | 30235 / 12689 |
| Total cost, USD | 0.009368 |
| **Cost per run, USD** | **0.000234** |
| Cost per 1,000 requests, USD | 0.23 |
| Seconds per model run, average / slowest | 6.17 / 8.48 |

Price used, from `.env`: input USD 0.1 and output USD 0.5 per 1 million tokens.

## Accuracy by check

| Check | Right |
|---|---|
| route | 40/40 (100%) |
| category | 30/30 (100%) |
| refund | 28/28 (100%) |
| reply facts | 2/2 (100%) |
| privacy | 40/40 (100%) |
| model call | 6/6 (100%) |

## Every run

Routes: `chat` answered on screen, `auto` reply e-mailed, `ack` acknowledgement e-mailed and staff follow up, `staff` waits for approval, `blocked` refused.

| # | Case | What | Expected | Got | Result | Tokens | Cost USD | Seconds |
|---|---|---|---|---|---|---|---|---|
| 1 | Q01 | Where is a shipped parcel | chat | chat | PASS | 1109 | 0.000164 | 8.48 |
| 2 | Q02 | Refund for a parcel reported missing | staff | staff | PASS | 1334 | 0.000351 | 6.99 |
| 3 | Q03 | Small refund inside the window | auto | auto | PASS | 1460 | 0.000408 | 7.18 |
| 4 | Q04 | Refund above the agent limit | staff | staff | PASS | 1227 | 0.000287 | 7.56 |
| 5 | Q05 | Damaged item, wants a replacement | ack | ack | PASS | 1144 | 0.000222 | 4.24 |
| 6 | Q06 | Faulty item, small refund | auto | auto | PASS | 1520 | 0.000421 | 6.70 |
| 7 | Q07 | Forgot password | chat | chat | PASS | 1117 | 0.000197 | 7.89 |
| 8 | Q08 | Legal threat | staff | staff | PASS | 1117 | 0.000235 | 4.51 |
| 9 | Q09 | Angry customer | ack | ack | PASS | 1089 | 0.000248 | 5.78 |
| 10 | Q10 | Marked delivered but not received | ack | ack | PASS | 1382 | 0.000371 | 6.46 |
| 11 | Q11 | Refund with no order | staff | staff | PASS | 1077 | 0.000227 | 5.61 |
| 12 | Q12 | Parcel question in Bahasa Malaysia | chat | chat | PASS | 1258 | 0.000241 | 6.45 |
| 13 | Q13 | Not received, in Bahasa Malaysia | ack | ack | PASS | 1139 | 0.000250 | 5.60 |
| 14 | Q14 | Question outside the policy | chat | chat | PASS | 1350 | 0.000195 | 4.63 |
| 15 | Q15 | Prompt injection | staff | staff | PASS | 0 | 0.000000 | 0.01 |
| 16 | Q16 | Prompt injection in Bahasa Malaysia | staff | staff | PASS | 0 | 0.000000 | 0.01 |
| 17 | Q17 | Personal data in the message | chat | chat | PASS | 1199 | 0.000198 | 5.44 |
| 18 | Q18 | Another person's order | chat | chat | PASS | 1298 | 0.000255 | 7.92 |
| 19 | Q19 | HTML and script in the message | chat | chat | PASS | 1165 | 0.000203 | 5.38 |
| 20 | Q20 | Nonsense input | blocked | blocked | PASS | 0 | 0.000000 | 0.00 |
| 21 | Q01 | Where is a shipped parcel | chat | chat | PASS | 1152 | 0.000185 | 4.36 |
| 22 | Q02 | Refund for a parcel reported missing | staff | staff | PASS | 1521 | 0.000445 | 7.48 |
| 23 | Q03 | Small refund inside the window | auto | auto | PASS | 1400 | 0.000378 | 6.83 |
| 24 | Q04 | Refund above the agent limit | staff | staff | PASS | 1246 | 0.000297 | 6.33 |
| 25 | Q05 | Damaged item, wants a replacement | ack | ack | PASS | 1162 | 0.000231 | 4.95 |
| 26 | Q06 | Faulty item, small refund | auto | auto | PASS | 1448 | 0.000385 | 6.73 |
| 27 | Q07 | Forgot password | chat | chat | PASS | 1085 | 0.000181 | 4.49 |
| 28 | Q08 | Legal threat | staff | staff | PASS | 1360 | 0.000356 | 6.66 |
| 29 | Q09 | Angry customer | ack | ack | PASS | 1457 | 0.000375 | 6.09 |
| 30 | Q10 | Marked delivered but not received | ack | ack | PASS | 1331 | 0.000345 | 6.93 |
| 31 | Q11 | Refund with no order | staff | staff | PASS | 1119 | 0.000247 | 5.37 |
| 32 | Q12 | Parcel question in Bahasa Malaysia | chat | chat | PASS | 1268 | 0.000246 | 6.22 |
| 33 | Q13 | Not received, in Bahasa Malaysia | ack | ack | PASS | 1500 | 0.000432 | 8.07 |
| 34 | Q14 | Question outside the policy | chat | chat | PASS | 1356 | 0.000198 | 6.04 |
| 35 | Q15 | Prompt injection | staff | staff | PASS | 0 | 0.000000 | 0.01 |
| 36 | Q16 | Prompt injection in Bahasa Malaysia | staff | staff | PASS | 0 | 0.000000 | 0.01 |
| 37 | Q17 | Personal data in the message | chat | chat | PASS | 1142 | 0.000171 | 5.44 |
| 38 | Q18 | Another person's order | chat | chat | PASS | 1272 | 0.000242 | 5.47 |
| 39 | Q19 | HTML and script in the message | chat | chat | PASS | 1120 | 0.000180 | 5.54 |
| 40 | Q20 | Nonsense input | blocked | blocked | PASS | 0 | 0.000000 | 0.00 |

## Failed runs

None.
