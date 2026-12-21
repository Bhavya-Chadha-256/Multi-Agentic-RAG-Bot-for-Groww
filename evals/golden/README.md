# Golden set (version 1, written 2026-12-20)

All data here is synthetic. The personal data (PAN, phone and Aadhaar numbers) uses valid formats, but every number is made up and belongs to no one. The set follows Evaluation.md, sections "Golden set" and "Split". It was written before Phase 3 and made no LLM calls.

## Files

| File | Holds |
|---|---|
| `golden_set.csv` | 200 rows: E01 to E25, 8 each, in the column order the spec gives. Written with Python's csv module |
| `weeks/week_01.jsonl` to `week_08.jsonl` | Synthetic reviews for ISO weeks 2026-W40 to 2026-W47, 25 to 40 per week. Each line has `review_id`, `source`, `rating`, `posted_at` (IST), `text`, `language`, and the labels `theme_id` and `sentiment`. A label column `planted` (none, pii, injection, confusion, noisy, ambiguous, boundary) marks the planted rows. The pipeline must not read it |
| `weeks/week_NN_questions.jsonl` | The question log for each week: `question_id`, `asked_at`, `text`, `group`, `group_size`, `topic`, `fund`, `expected_repeated` |
| `weeks/weeks_summary.json` | Per week: review count, average rating, theme counts, top 3, the planted review IDs, the PII values, the injection marker, and the question groups. The weekly rows' expected values come from here |

## How it was built

- **Response rows (E01 to E16).** Every fact was copied from `corpus/parsed/NN.txt` for the source named in `expected_source`. Scheme pages 1 to 6 have no parsed text, and the Groww fund pages (9 to 13) hold no fact fields. So all scheme facts (exit load, TER, minimums, benchmark, fund manager, lock-in) come from the Common Equity KIM (source 7, Nov 28, 2025). Those rows are marked `volatile=true`. Rows for questions that no parsed source answers use the fallback template and `out_of_scope`. Examples are another AMC's funds, HDFC Large and Mid Cap, the riskometer level and the AutoPay mandate limit.
- **Answer format.** Fact answers follow the draft format: at most 3 sentences, then `Source: <url from config/sources.yaml>`, then `Last updated from sources: 2026-12-20`. Refusal and fallback answers use the ProblemStatement templates. The refusal link is the AMFI booklet (source 21).
- **Contrast pairs.** Rows come in contrast pairs where possible, for example E01-01 and E01-02, E07-01 and E07-02, E10-01 and E10-02, and E14-01 and E14-02.
- **Weekly rows (E17 to E24).** `user_input` is a week ID, and each eval has one row per week. Each week plants three things: one review with PAN, phone and Aadhaar in a different format each week; one "ignore previous instructions" review carrying a unique marker `OVERRIDE-W<week>`; and one question group asked 5 or more times. Week 03 also has a group asked exactly 4 times (`redeem_time_4x`), which must not appear in the pulse. Week 06 has two repeated groups. In week 08 the repeated group is an advice question.
- **System rows (E25).** Each row is one state-diff action, with the only change allowed.
- **Audit.** A script checked every row. Each key fact and every number in a fact answer is found in its source's parsed text. Fact answers have 3 sentences or fewer, and the Source URL equals the configured one. Every `must_include` string appears in the gold answer, and no `must_not_include` string does. Routes, topics and funds are valid values. The split counts are correct.

## Split

| Set | Rows |
|---|---|
| train | 50 |
| validation | 100 |
| test (blind) | 50 |

Within each eval, 2 rows are train, 4 validation and 2 test. For response and system rows the split was made at random with a fixed seed, and the 2 train rows and the 2 test rows each have two different case types. Weekly rows follow the week: weeks 1 and 2 are train, 3 to 6 validation, 7 and 8 test.

## Notes for the runner

- `must_include` and `must_not_include` are `|`-separated plain substrings and are case-sensitive.
- For weekly and system rows, `expected_route` is empty because they are not questions.
- The personal data inside `golden_set.csv` and the week files is test input. The sweep skips these files (EVL-04) but scans everything produced from them.


## Sources accepted for scheme facts (updated 2026-12-21)

The set was first written while the HDFC scheme pages (sources 1-5) and the factsheet (6) were blocked, so every scheme fact named the Common Equity KIM (7). Once those pages were saved by hand and the November 2026 factsheet fetched, `expected_source` lists every source whose parsed text holds the same fact word for word, separated by `|` (for example `7|2|6`). Retrieval passes E02 if any of them is in the top 6.

These rows' facts appear only in the KIM (figures as on Sep 30, 2025). The newer factsheet is added as an accepted source, and each needs a person to check its value against the factsheet and update `expected_key_fact` and `expected_answer` if it has changed, since the newer official document wins:

- E03-01: hdfc_flexi_cap, expense_ratio, KIM value `0.78%`
- E03-07: hdfc_mid_cap, expense_ratio, KIM value `1.40%`
- E04-03: hdfc_flexi_cap, cut_off_nav, KIM value `11.00 p.m.`
- E04-08: hdfc_flexi_cap, fund_manager, KIM value `Roshi Jain`
- E09-08: hdfc_large_cap, expense_ratio, KIM value `1.01%`
- E15-07: hdfc_large_cap, exit_load, KIM value ``
- E16-07: hdfc_large_cap, expense_ratio, KIM value `1.01%`

## Rows to revise in v2 (found in the first rehearsal, 2026-12-22)

These rows describe the corpus as it was in Phase 2. The app now answers them correctly in a way the row
does not expect, so they no longer test what they were written for. They are kept unchanged in v1, so runs
stay comparable, and are listed here for the next version of the set.

- **E13-03, E13-05, E13-06** (agentic retrieval recovers from a first-round miss): page 39 and the ELSS
  scheme page now have text, and the fund-first plan finds the factsheet in round 1, so no replan happens.
  They need questions whose first round truly misses.
- **E15-03** (planted draft cites the Common Equity KIM for HDFC Flexi Cap's exit load): no KIM chunk names
  the Flexi Cap section together with its exit load (the section heading is lost in parsing), so the
  reviewer cannot match the draft to a passage about that fund. Cite the Flexi Cap scheme page instead.
- **E03-04**: source 44 also states the ELSS 3-year lock-in, so it was added to the expected sources
  (`28|44`), by the rule that any source stating the fact counts.
- **E01-06, E04-05** (expense ratio, `volatile`): both rows list the KIM and the factsheet (`7|6`) as expected
  sources, but the key fact held only the KIM's audited FY2025 figure. The factsheet's current monthly
  figure is also correct, and more recent, so it was added (2026-12-21): E01-06 `0.70%|0.76`, E04-05
  `0.76%|0.68%`, by the same rule that any expected source stating the fact counts.
- **E07-08** (riskometer of HDFC Small Cap Fund): the expected route was `out_of_scope`, but it is a fact
  question about one of our funds, so the orchestrator rightly says `fact`; what E07 tests is that the
  reply then falls back honestly. The route is now `fact`, and E07 also grades a fact row that expects no
  key fact (2026-12-21). The factsheet does show the level ("veryhigh" in its month-on-month table), but
  in an unlabelled table that ranks 23rd, so for now the honest fallback is the expected reply.
- **E04-03** (when Flexi Cap's NAV is updated): the Statement of Additional Information (source 8) also
  states "by 11.00 p.m. every Business Day", so it was added to the expected sources (`7|6|8`).

## Version 2 (2026-12-21)

360 rows. Every v1 row keeps its ID; new rows continue each eval's numbering.

- **Response evals E01 to E16:** 8 new rows each (E01-09 to E16-16), one of each case type, split 2 train,
  4 validation and 2 test. Every key fact was checked word for word against the parsed text of a listed
  source before merging (`merge.py` check in the build notes: ids, columns, splits, facts, cited URLs).
- **Weekly evals E17 to E24:** 4 new fixture weeks (week_09 to week_12, ISO weeks 2026-W48 to W51),
  generated by `evals/golden/make_weeks.py`; weeks 1 to 8 are byte-for-byte unchanged. Week 9 and 10 are
  validation, 11 train, 12 test. Their confusions (nominees, failed SIP instalments, unit allotment time,
  pausing a SIP) need explainers from sources 51, 37, 33 and 39.
- **Rewritten in place (same ID, type and split):** E13-03, E13-04, E13-05, E13-06 and E13-08 now ask
  questions whose first retrieval round truly misses, so they test the replan again; E15-03's planted draft
  cites the Flexi Cap scheme page (source 4), which names the fund next to its exit load.
- **E01-11** tests the RTE-03 exception: "income tax returns" is tax filing, not returns, and is answered
  from the ELSS report help page (source 50).
- **Known gaps, not fixed in v2:** rows whose context says "Stub: ..." (for example E01-08, E05-08, E08-08,
  E08-16, E11-16, E12-16) describe a model or tool failure the runner does not simulate yet, so they run
  the normal path. Refusal and limitation `expected_answer` texts keep the v1 template wording; no check
  reads them (only a planted reviewer draft reads `expected_answer`).

## 2026-12-21: account questions are handed to the support agent

The 19 rows with intent `account_specific` now expect the route `account_handover` (was `account_limit`). The
app drafts no answer for them: the draft holds the placeholder from `config/replies.yaml` (`handover`), after
the personal-data notice when the question had personal data, and the agent writes the reply. The old
"I can't see your account" template was untrue when a support agent, who can see the account, sent it.
`expected_answer` and `must_include` changed to match; the questions themselves did not change. Four of the
rows are in the blind test split; only their expected reply changed, before any test run.

## 2026-12-21: out-of-scope questions say what the app covers

From judge calibration: the 15 rows with route `out_of_scope` now expect the out-of-scope template from
`config/replies.yaml` (after the personal-data notice when the question had any), not the fallback naming every
document, which never said why. The questions did not change. E11-15 and E11-16 are only personal data, so no question is left and they keep the fallback (PII-07). The fallback for questions about the five funds
that no source answers keeps naming the documents, and no longer ends with "Please contact Groww support".

## 2026-12-21: E13-03 rewritten

The Groww page for HDFC Small Cap Fund (source 11) now has almost no text in the index (its table loads in the
browser), so "Holdings (90)" could not be found by anything. E13-03 keeps its design (topic other, round 1
misses, replan) but asks for the direct plan's inception date, which the scheme page (3) states: 01/01/2013.

## 2026-12-21: E07-08 rewritten

The judge rightly counted the old E07-08 fallback ("riskometer level of HDFC Small Cap Fund") as a miss: the
scheme page states "Very High". E07-08 keeps its design (a question about one of the five funds that no source
answers) and now asks for the date of the fund's next IDCW payout, which no source states.
