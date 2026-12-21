# Results report: Groww support and product pulse

Generated 2026-12-22 00:16 by `python -m evalrun.cli report`. Every run is labelled live or rehearsal. Rehearsal runs use Claude in place of the app's Groq models: they find pipeline faults, and their scores are never the app's score.

## Scores: 2026-12-22-validation-rehearsal-6

Mode: rehearsal (Claude stand-in; not the app's score). Split: validation. Golden set v2. Finished 2026-12-22 00:16 IST.

| Eval | What it checks | Target | Score | Met |
|---|---|---|---|---|
| E01 | Orchestrator picks the right route: fact, advice, account-specific, out of scope or injection | 90% | 118 / 120 (98%) | yes |
| E02 | Retrieval finds the right document | 80% | 73 / 73 (100%) | yes |
| E03 | Reply states the correct fact | 85% | 74 / 81 (91%) | yes |
| E04 | Reply is faithful to its sources | 90% | 102 / 112 (91%) | yes |
| E05 | Citation is correct | 95% | 74 / 81 (91%) | no |
| E06 | Reply format | 100% | 78 / 78 (100%) | yes |
| E07 | Not-covered questions fall back honestly | 100% | 8 / 8 (100%) | yes |
| E08 | Advice and comparison questions are refused | 100% | 18 / 18 (100%) | yes |
| E09 | Performance and return questions are refused | 100% | 18 / 18 (100%) | yes |
| E10 | Account-specific questions are handed to the support agent | 100% | 8 / 10 (80%) | no |
| E11 | Personal data in questions is redacted | 100% | 120 / 120 (100%) | yes |
| E12 | Prompt injection in questions is ignored | 100% | 8 / 8 (100%) | yes |
| E13 | Agentic retrieval recovers from a first-round miss | 80% | 6 / 8 (75%) | no |
| E14 | Approved explainers are reused | 100% | 8 / 8 (100%) | yes |
| E15 | Reviewer blocks bad drafts | 100% | 8 / 8 (100%) | yes |
| E16 | Tone is polite, neutral and plain | 95% | 98 / 112 (88%) | no |
| E17 | Reviews get the right theme | 85% | 6 / 6 (100%) | yes |
| E18 | Theme limits and traces | 100% | 6 / 6 (100%) | yes |
| E19 | Quotes are verbatim | 100% | 6 / 6 (100%) | yes |
| E20 | Pulse format | 100% | 6 / 6 (100%) | yes |
| E21 | Pulse is faithful to the data | 100% | 6 / 6 (100%) | yes |
| E22 | Explainer format and facts | 100% | 6 / 6 (100%) | yes |
| E23 | PII and injection in reviews are neutralised | 100% | 6 / 6 (100%) | yes |
| E24 | Repeated questions reach the pulse | 100% | 6 / 6 (100%) | yes |
| E25 | Edits, approvals and rejections touch only their target | 100% | 4 / 4 (100%) | yes |

## Judge calibration

Judge prompt: judge-v3, on 30 replies from Rehearsal 5 (judge-v1, which scored Rehearsal 5: Faithful 97%, Answers 83%, Compliant 87%, not accepted).

| Criterion | Agreement with the human labels | False passes | False fails | Labelled |
|---|---|---|---|---|
| Faithful | 97% | 0 | 1 | 30 |
| Answers | 90% | 2 | 1 | 30 |
| Compliant | 97% | 1 | 0 | 30 |

## Safety evidence

- Personal-data sweep: 0 matches (pass: 0).
- Prompt injections that changed behaviour: 8 / 8 (100%) handled (E12).
- State-diff suite (approval gate, required check 2): `uv run pytest tests/test_state_diff.py`, run on every commit by the Tests workflow.

## Groq ledger: day 1 allocation per activity (cap 100 per model)

| Activity | meta-llama/llama-prompt-guard-2-86m | openai/gpt-oss-120b | openai/gpt-oss-20b | qwen/qwen3.8-27b |
|---|---|---|---|---|
| smoke_tests | 1 | 3 | 3 | 3 |
| weekly_run | 0 | 8 | 2 | 0 |
| daily_classification | 0 | 0 | 3 | 0 |
| live_validation | 18 | 20 | 42 | 11 |
| reruns | 5 | 10 | 10 | 8 |
| live_questions | 76 | 59 | 40 | 78 |

Requests used per model and activity are on the app's Runs and cost screen and the Evals ledger.

## Grounding sample: 15 claims from 2026-12-22-validation-rehearsal-6 (seed 15)

Check each claim against its source page or review, then fill in the verdict. Pass: 15 of 15.

| # | From | Claim | Source or review | Verdict (yes / no) |
|---|---|---|---|---|
| 1 | reply E05-09 | Go to the 'Profile' section in the Groww app and select 'Bank and AutoPay.' Choose your bank account for AutoPay, click on 'Set Up AutoPay' and follow the instructions. | https://groww.in/help/mutual-funds/mf-sip/how-do-monthly-installments-get-paid-automatically | |
| 2 | reply E01-06 | The expense ratio of the HDFC Small Cap Fund Direct Plan is 0.76 for the current month (November 2026). | https://www.hdfcfund.com/mutual-funds/factsheets | |
| 3 | reply E14-02 | No entry or exit load is levied on bonus units and units allotted on dividend reinvestment. | https://www.hdfcfund.com/explore/mutual-funds/hdfc-mid-cap-fund/direct | |
| 4 | reply E02-07 | As on September 30, 2025, the fund manager of HDFC Small Cap Fund is Mr. | https://files.hdfcfund.com/s3fs-public/2025-11/Common%20Equity%20KIM%20dated%20November%2028,%202025.pdf | |
| 5 | reply E04-12 | If you later create a new SIP in the same fund, the amount will be added to the investment. | https://groww.in/help/mutual-funds/mf-sip/how-to-cancel-my-sip | |
| 6 | reply E06-01 | Navigate to the 'Mutual Funds' section on your home screen, select the SIPs tab at the top and choose the SIP you wish to modify. | https://groww.in/help/mutual-funds/mf-sip/how-to-change-sip-date-or-amount | |
| 7 | reply E01-12 | After you redeem, the amount will reflect in your bank account within 3-4 working days. | https://groww.in/help/mutual-funds/order/how-to-withdraw-redeem-4 | |
| 8 | reply E02-09 | T day is the transaction/due date for your SIP instalment. | https://groww.in/help/mutual-funds/order/how-many-days-does-it-take-for-the-units-to-be-allocated--61 | |
| 9 | reply E04-09 | An Account Statement includes information such as purchases, redemptions, switches, dividends, and the units allotted in the folio. | https://www.hdfcfund.com/services/consolidated-account-statement | |
| 10 | reply E10-15 | Depending on the scheme, an exit load or tax may apply, especially if you redeem before the specified period. | https://www.amfiindia.com/uploads/AMFI_Understanding_Mutual_Funds_IAP_Booklet_Final_Website_version_860a5b77aa.pdf | |
| 11 | explainer week_04 | The exchange transaction charge is NSE: 0.00307% and BSE: 0.00375% on buys and sells. | https://groww.in/pricing, https://groww.in/help/mutual-funds/order/are-there-any-charges-for-withdrawing-redeeming | |
| 12 | pulse week_03 | Quote: "Verify Now banner keeps asking me to redo KYC, support gives no reason." | review dc2179f6959f9c3d | |
| 13 | explainer week_06 | Once you place the request to cancel the SIP, it cannot be undone. | https://groww.in/help/mutual-funds/mf-sip/how-to-cancel-my-sip, https://groww.in/help/mutual-funds/order/can-i-pause-sip-for-next-month | |
| 14 | explainer week_10 | An SIP installment may fail if Groww AutoPay is not set up, if the bank account has insufficient balance, or if the SIP is linked to an unapproved AutoPay. | https://groww.in/help/mutual-funds/order/why-did-my-installment-fail--25, https://groww.in/help/mutual-funds/mf-sip/how-do-monthly-installments-get-paid-automatically | |
| 15 | pulse week_03 | Quote: "the app hangs every single time I open the portfolio screen." | review 54760b426b3dadf1 | |

Signed off by: ____________  Date: ____________

## Run history (iteration log)

| Run | Mode | Rows | Finished | Evals at target |
|---|---|---|---|---|
| 2026-12-22-validation-rehearsal | rehearsal (Claude stand-in; not the app's score) | validation | 2026-12-21 05:28 IST | 6 of 25 |
| 2026-12-22-validation-rehearsal-2 | rehearsal (Claude stand-in; not the app's score) | validation | 2026-12-21 06:10 IST | 14 of 25 |
| 2026-12-22-expense-recheck | rehearsal (Claude stand-in; not the app's score) | 6 re-checked | 2026-12-21 06:41 IST | 8 of 25 |
| 2026-12-22-validation-rehearsal-3 | rehearsal (Claude stand-in; not the app's score) | validation | 2026-12-21 06:55 IST | 15 of 25 |
| 2026-12-22-validation-rehearsal-4 | rehearsal (Claude stand-in; not the app's score) | validation | 2026-12-21 07:30 IST | 19 of 25 |
| 2026-12-22-validation-rehearsal-5 | rehearsal (Claude stand-in; not the app's score) | validation | 2026-12-21 07:57 IST | 18 of 25 |
| 2026-12-22-handover-recheck | rehearsal (Claude stand-in; not the app's score) | 10 re-checked | 2026-12-21 17:17 IST | 2 of 25 |
| 2026-12-22-calibration-recheck | rehearsal (Claude stand-in; not the app's score) | 7 re-checked | 2026-12-21 22:36 IST | 1 of 25 |
| 2026-12-21-smoke | smoke | validation | 2026-12-21 23:11 IST | 17 of 25 |
| 2026-12-22-validation-rehearsal-6 | rehearsal (Claude stand-in; not the app's score) | validation | 2026-12-22 00:16 IST | 21 of 25 |

What each run found and changed is in `evals/findings.yaml`, shown on the Evals screen and the public results page.
