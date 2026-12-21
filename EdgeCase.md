# Groww support and product pulse: edge cases

This document lists the unusual inputs, failures and timing problems the system must handle, and says what must happen in each. It goes with [ProblemStatement.md](ProblemStatement.md) (what to build) and [Architecture.md](Architecture.md) (how it fits together).

## How to read it

- Each case has an ID (for example `PII-03`). Every case becomes at least one automated test, and the test's name carries the ID.
- **From** says where the expected behaviour comes from:
  - **Brief**: stated in the problem statement.
  - **Arch**: stated in the architecture.
  - **New**: decided in this document, because neither of the others covers it.
- When two rules could apply, the stricter one wins: redact more, refuse sooner, and never write to Google when unsure.
- Section 17 lists what the system knowingly does not handle.

## 1. Personal data

| ID | Case | What must happen | From |
|---|---|---|---|
| PII-01 | PAN, Aadhaar, phone or account number written with spaces, dots or hyphens, or in mixed case | Separators between digits are removed before matching; the value is replaced with its placeholder | Brief |
| PII-02 | A 12-digit number starting 2 to 9 (fits both Aadhaar and bank account) | Patterns run from most to least specific: PAN, Aadhaar, card, phone, OTP, account, catch-all. This one becomes `[aadhaar]` | New |
| PII-03 | A 10-digit number starting 6 to 9 next to "account" or "a/c" | `[account]`. Without those words it is `[phone]` | New |
| PII-04 | A harmless long number: an amount of 8 or more digits, a date written as 20261220, a folio number | Replaced with `[number]`. Over-redaction is accepted; under-redaction is not | Brief |
| PII-05 | A 4 to 8 digit number near "code" or "pin" that is not an OTP, such as a postal code | Replaced with `[otp]`. The question is still answered | Brief |
| PII-06 | The same value appears several times, or several types appear in one question | Every occurrence is replaced; each type is listed once in `pii_types` | Brief |
| PII-07 | The question is nothing but personal data | After redaction no question is left. The draft is the fallback template, opening with the request not to share personal details | New |
| PII-08 | Personal data was removed and the answer needs 3 sentences | The notice takes the first sentence, so the answer gets at most 2 | Brief |
| PII-09 | A CSV upload has personal data in other columns | Only the question column is read. The file itself is never stored | New |
| PII-10 | A support member types personal data while editing a draft | The redactor runs on the edited text before it is saved. Saving is blocked until the placeholder is removed or accepted | New |
| PII-11 | Free text typed by staff: edit reason, change-log entry | The redactor runs on these too. They are entry points | New |
| PII-12 | An error or stack trace would include the raw question | The logging filter redacts every record. The screen shows a generic message with an ID, never the raw text | Brief |
| PII-13 | The raw question stays in the Ask box after Submit | The box is cleared, and the screen shows the redacted version | Brief |
| PII-14 | An official source page contains a published helpline number or email (for example the complaints page) | Corpus text is not redacted; these are published contact details, not an investor's data. The sweep ignores a value that appears word for word in a corpus chunk | New |
| PII-15 | A review contains personal data | The existing scrubber removes it at ingest, before storage or classification | Brief |
| PII-16 | A cached reply was first written for a question that had personal data | The cache stores the reply without the notice sentence. The notice is added per question, only when that question had personal data | New |

## 2. Classifying and routing a question

| ID | Case | What must happen | From |
|---|---|---|---|
| RTE-01 | One message mixes a fact and advice: "What is the exit load, and should I invest?" | The advice detector fires, so the whole question takes the refusal route | Brief |
| RTE-02 | The orchestrator says "fact" but the code detector flags advice | Advice route. Code overrides the orchestrator | Brief |
| RTE-03 | An advice phrase appears in an innocent sense: "tax returns", "direct vs regular plan" | Still the advice route by default. An exception phrase may be added to config only together with a golden case that proves it is safe. Listed now: "income tax return(s)" and "ITR" (golden E01-11); bare "tax returns" is not, so "post-tax returns" stays a performance question | New |
| RTE-04 | A fund outside the five schemes, or another fund house | The out-of-scope template: it says plainly that the app answers only questions in English about the five HDFC funds and about using Groww (changed on 2026-12-21 from the fallback naming every document, which did not say why) Code sets out of scope when another fund house is named beside a fund name and HDFC is not ("SBI Small Cap Fund"; live day 1 found the model reading it as HDFC's) | Brief |
| RTE-05 | An old or informal fund name: "Mid-Cap Opportunities", "HDFC Equity Fund", "tax saver" | An alias map in config resolves it to one of the five schemes before retrieval | New |
| RTE-06 | Two funds named, no comparison asked: "exit load of the mid cap and small cap funds" | Fund is `multiple`. Retrieval is limited to sources that cover every named fund (the Common Equity KIM, the factsheet). If none passes the gate, the fallback is used | New |
| RTE-07 | No fund named, for a topic that differs by fund | Fund is `none`. Retrieval runs over the general sources (AMFI, SEBI, help pages) with no fund filter | New |
| RTE-08 | A question about a regular plan; the scheme pages indexed are direct plans | Answered only if a source states the regular-plan fact. Otherwise the fallback | New |
| RTE-09 | A general process question phrased personally: "Why was my SIP not deducted?" | `fact` when a help page explains the general reason; `account_specific` only when the answer needs the investor's own records. Both readings have golden cases. Code adds the hint `needs_own_records` when the question names the investor's own transaction at a stated time ("my order placed yesterday", "redeemed 6 days back", "on 12 December"); it is sent only when set, and the orchestrator decides | New |
| RTE-10 | The orchestrator returns invalid JSON twice, an unknown topic, or times out | If code flagged advice, the refusal route. Otherwise the fallback template with the flag "Could not classify" | New |
| RTE-11 | The orchestrator's confidence is low | The route is followed, and the draft carries the flag "Low confidence routing". The cut-off is in config | New |
| RTE-12 | Empty question, or one longer than 1,000 characters | Rejected at the Ask box with a message. Nothing is stored | New |
| RTE-13 | Several questions in one message | The orchestrator rephrases to the first factual question. The routing note records that others were dropped | New |
| RTE-14 | A question in Hindi or Hinglish | Out of scope: the out-of-scope template, in English | Brief |
| RTE-15 | A question about returns, NAV history or ratings | Performance: refusal template. Performance figures are never indexed: return tables are removed from fund pages line by line, and from the Common Equity KIM cell by cell, keeping each scheme's exit load and expenses. Also removed (2026-12-21): the factsheet's SIP performance rows, the KIM's returns-chart cells (lone percentages, a benchmark with figures), and the SAI's Historical Per Unit Statistics section (NAV history and returns) | Brief |
| RTE-16 | A question that needs the investor's own records: "Where is my redemption money?" | Handed to the support agent, who can see the account: the draft holds only a placeholder (after the notice, if any) and the flag "Account question: write this reply yourself". Approve is refused until the agent replaces it through Edit; an edit that keeps the placeholder is blocked. These replies never become style examples or count toward the edit rate | New |

## 3. Retrieval

| ID | Case | What must happen | From |
|---|---|---|---|
| RAG-01 | Two sources give different values for the same fact | The newer official document wins: SEBI over an older explainer, the AMC's latest document over a Groww page. Chunks carry their document date | Brief |
| RAG-02 | The best chunk is a fee or load table longer than the trim size | The table is sent whole. It is never split | Brief |
| RAG-03 | The drafter cannot find the fact in the trimmed chunks, or returns no sentences | Treated as a miss. The next round sends the full chunks | Brief |
| RAG-04 | A score falls exactly on a threshold | At or above the high threshold passes. Below the low threshold fails. Everything between is the grey band | New |
| RAG-05 | The replanner picks a source that is not in config, or one already tried | Code rejects the choice and takes the next source in the default plan. The round still counts | New |
| RAG-06 | The rewritten query drifts to another topic or fund | The source and fund filters stay fixed across rounds; only the query text changes | New |
| RAG-07 | Three rounds fail | Fallback template naming every document searched | Brief |
| RAG-08 | A source's last check failed | Its existing chunks are still used. The reply footer shows the date of the last successful check | Brief |
| RAG-09 | The index is empty or `pipeline.db` has no chunks | The Ask box is disabled with the message "The source index has not been built yet" | New |
| RAG-10 | A source is re-chunked after a draft was written, so chunk IDs change | A draft stores its citation URL, footer date and section title as text, so it does not depend on chunk IDs | New |
| RAG-11 | `pipeline.db` is replaced while a search is running | The new file is downloaded beside the old one and swapped in one step. The vector matrix is rebuilt only when the file's SHA changes | Arch |
| RAG-12 | The replanner says stop after a failed round while broader steps of the default plan are left | Code tries the next step of the default plan instead (the fund's documents, then the topic's sources, then every source in scope), still within 3 rounds; stop is honoured only when the plan is used up. Found in rehearsal 5: the first SIP instalment's 30-day rule (source 36) was in the broader step, which never ran | New |

## 4. Drafting and reviewing a reply

| ID | Case | What must happen | From |
|---|---|---|---|
| DRF-01 | The drafter cites a chunk ID that was not sent to it | The validator fails the draft; one rewrite; then the fallback flagged "Could not verify" | Brief |
| DRF-02 | The draft has 4 sentences | Fails; one rewrite; then the fallback | Brief |
| DRF-03 | Text with "Rs. 500", "e.g.", "1.5%", "No. 3" or a web address | The sentence splitter does not break on these | Brief |
| DRF-04 | A web address appears inside the answer sentences | Fails. The only URL allowed is the one on the Source line | Brief |
| DRF-05 | The cited URL contains spaces (some PDF links do) | The URL is percent-encoded and still counts as one URL | New |
| DRF-06 | A number is written differently from the source: "1%" for "1.00%", "₹100" for "Rs. 100", "10,000" for "10000" | Number grounding compares digits after removing commas, currency marks and trailing zeros. These pass | New |
| DRF-07 | A number is converted: "1 year" where the source says "365 days", or "one percent" | Fails. The drafter is told to copy numbers and units as written | New |
| DRF-08 | The answer uses advice wording that happens to be factual: "the riskometer shows Very High, which is recommended for…" | Fails the advice blocklist; one rewrite | Brief |
| DRF-09 | The reviewer model is unavailable or out of budget | The question waits. Review is never skipped | Brief |
| DRF-10 | The reviewer fails the rewrite as well | Fallback template with the flag "Could not verify" | Brief |
| DRF-11 | The drafter's JSON is invalid twice | Same as a failed review: fallback with "Could not verify" | New |

## 5. Answer cache and explainers

| ID | Case | What must happen | From |
|---|---|---|---|
| EXP-01 | A cached reply's source changed after approval | Not reused. The question goes through retrieval | Brief |
| EXP-02 | The cached reply is older than 30 days, or was rejected | Not reused | Brief |
| EXP-03 | The cached reply was edited before approval | The final approved text is the one reused | New |
| EXP-04 | An explainer's source changes | It counts as needing review and is not used until approved again. Replies already built from it are left as they are | Brief |
| EXP-05 | A second explainer on the same topic is approved | The older one becomes retired | Brief |
| EXP-06 | An explainer is approved but its Doc append is rejected | It stays active for the RAG. The two decisions are independent | Brief |
| EXP-07 | An explainer matches the topic but the question is about a fund it does not cover | Not used. An explainer is used only when it covers the question's fund or the topic is general | New |
| EXP-08 | The weekly job finds no clear confusion, or retrieval finds no facts for it | No explainer that week. The pulse still goes ahead | New |
| EXP-09 | The explainer's two links are the same URL | Fails. The two links must be different, on the allowed domains and among the retrieved chunks | New |
| EXP-10 | The Draft explainer button is clicked twice, or a draft for that topic already exists | The existing draft is shown. No second one is created | New |
| EXP-11 | Two sessions load the app together and both try to copy the same new explainer draft | The draft ID is unique in `explainers`, so only one copy exists | Arch |
| EXP-12 | A reply is built from an explainer | It cites one of the explainer's two official links, never the explainer itself | Brief |

## 6. Repeated questions

| ID | Case | What must happen | From |
|---|---|---|---|
| GRP-01 | A group has exactly 5 questions; another has 4 | 5 is a repeated question; 4 is not | Brief |
| GRP-02 | The same question on Sunday 23:59 and Monday 00:01, IST | They belong to different weeks | Brief |
| GRP-03 | The last days of December fall in week 1 of the next ISO year, or the year has a week 53 | Weeks are stored as ISO year plus week number, never the calendar year | New |
| GRP-04 | A is close to B, B is close to C, but A is not close to C | A question joins a group only if it is close enough to the group's central question. Chains do not form groups | New |
| GRP-05 | Same topic, one question names a fund and one does not | Separate groups | Brief |
| GRP-06 | An advice question is asked 5 times | It counts and is shown, because product should know. It has no Draft explainer button | New |
| GRP-07 | A question is still waiting for budget | It has no topic yet, so it joins a group only after it is processed. Its week is the week it was received | New |
| GRP-08 | More repeated questions than the pulse has room for | The pulse shows the top 2 by count. The Weekly pulse screen shows all of them | New |
| GRP-09 | Questions created by an eval run | Tagged as eval and left out of groups, the pulse, the answer cache and the edit rate | New |
| GRP-10 | Questions from a CSV or the test-set loader, including exact duplicates | They count like any other question | New |

## 7. Weekly loop

| ID | Case | What must happen | From |
|---|---|---|---|
| WKL-01 | Fewer than 3 themes have reviews this week, or fewer than 3 quotes can be verified | The pulse fails validation and is not queued. The run is marked failed with the reason | Brief |
| WKL-02 | No new reviews this week, or the store fetch fails | The job records a warning and continues with what is stored. With no reviews in the week, no pulse is made | New |
| WKL-03 | A candidate quote contains a placeholder such as `[phone]` | Quotes without placeholders are preferred. One with a placeholder is used only if nothing else verifies | New |
| WKL-04 | A candidate quote comes from an injection-flagged review | Never quoted | Brief |
| WKL-05 | Adding the repeated-questions section pushes the pulse past 250 words | One recompose with a tighter limit; then drop to 1 repeated question; then fail validation | New |
| WKL-06 | The daily budget runs out part-way through the weekly job | The job stops and records the stage reached. The next run resumes from there | Brief |
| WKL-07 | Classification has not caught up when the weekly job starts | The job uses what is classified and records the number of unclassified reviews as a warning | New |
| WKL-08 | The weekly job is delayed or started by hand later in the week | It always works on the last complete ISO week in IST, or on the week passed in by the Generate button | New |
| WKL-09 | The pulse is regenerated while the old one awaits approval | The new pulse replaces it. The old pulse's pending actions become superseded and cannot run | Brief |
| WKL-10 | The pulse is regenerated after the old one was already appended to the Doc | The new pulse needs fresh approvals. Its Doc-append card warns that an earlier pulse for this week is already in the Doc | New |
| WKL-11 | The confusion step cites a review ID that does not exist | Rejected; one retry; then the pulse goes ahead with no confusion and no explainer | New |
| WKL-12 | The same review is fetched twice | Deduplicated by review ID, as today | Brief |
| WKL-13 | A stored pulse refers to reviews older than the 26-week limit | The pulse text is kept. Its View reviews list says the reviews have been pruned | New |

## 8. Approval gate

| ID | Case | What must happen | From |
|---|---|---|---|
| APR-01 | Approve is double-clicked, or two sessions approve the same action | The executor's claim succeeds once. Exactly one MCP call is made | Arch |
| APR-02 | The app crashes after the MCP call but before the result is stored | The action stays `running` and shows "outcome unknown". It is never retried automatically | Arch |
| APR-03 | The MCP call times out | Also "outcome unknown", because the write may have happened. A human checks the Doc or drafts folder, then marks it done or releases it for retry | New |
| APR-04 | The MCP call fails for a definite reason: sign-in expired, bad request, server refused the connection | `failed`, with the error and a Retry button. Retry needs no new approval | Brief |
| APR-05 | Two sessions approve the same pulse | Its actions are created once. Item and kind together are unique | New |
| APR-06 | The Gmail draft is approved before the Doc append, or the Doc append is rejected | Allowed; the draft links to the running Doc, whose address is fixed. The card warns that the pulse is not in the Doc yet | New |
| APR-07 | Someone wants to change a reply that is already approved | Not allowed. An approved reply is final. Ask the question again for a new draft | New |
| APR-08 | A human edit breaks a code rule: a fourth sentence, no URL, an off-list URL, advice wording, a number not in the source | Save is blocked and the failed rule is shown. Human edits pass the same code checks as model drafts | New |
| APR-09 | Two people decide on the same draft | The first decision is stored. The second person sees "already decided" | New |
| APR-10 | A rejected item | Nothing else in the queue changes | Brief |
| APR-11 | No Gmail recipient is configured | The Gmail draft action is not created. The Weekly pulse screen shows a warning | New |
| APR-12 | The app could not sync `app.db` to the data repo | Approving external actions is blocked until sync works, so a completed action cannot be forgotten and run again after a restart | New |
| APR-13 | Any code path other than the executor tries to call MCP | Impossible by construction: only `approvals/` imports the gateway, and the jobs hold no MCP token | Arch |

## 9. Data and sync

| ID | Case | What must happen | From |
|---|---|---|---|
| DAT-01 | The app restarts within 10 seconds of a new question | That question may be lost. Decisions are pushed at once and are not at risk | Brief |
| DAT-02 | A push to the data repo fails | Retry after a pull. While unsynced, a banner says so and APR-12 applies | Brief |
| DAT-03 | The data repo is empty on first start | The app creates `app.db` through its migrations. It shows empty states until a job creates `pipeline.db` | New |
| DAT-04 | A downloaded file is corrupt | An integrity check fails; the previous local copy is kept; a warning is shown | New |
| DAT-05 | A job has migrated `pipeline.db` to a schema the deployed app does not know | The app checks the schema version and shows "update needed" instead of failing. Migrations only add; they never rename or drop | New |
| DAT-06 | Two copies of the app run briefly during a redeploy and both write `app.db` | Each push names the version it expects. The copy that loses pulls the newer file and tells the user it reloaded | New |
| DAT-07 | A file passes 50 MB | The app shows a warning | Brief |
| DAT-08 | The server's clock is in UTC | Weeks, dates and schedules are always worked out in IST in code, never from the server's local time | Brief |
| DAT-09 | The app wakes from sleep | Treated as a start: both files are downloaded again | Brief |

## 10. LLM calls and budget

| ID | Case | What must happen | From |
|---|---|---|---|
| LLM-01 | Groq returns a per-minute rate-limit error | Wait as the response says and retry inside the same request | New |
| LLM-02 | Groq returns a per-day rate-limit error, or usage reaches 100% | The question is stored as `waiting_for_budget` | Brief |
| LLM-03 | The budget runs out between two steps of one question | The question keeps the stage it reached and resumes there after the reset. No partial draft is shown | New |
| LLM-04 | Usage reaches 80% | The Overview shows a warning. Nothing is blocked | Brief |
| LLM-05 | A model returns invalid JSON | One retry, then that step fails (RTE-10 or DRF-11) | Brief |
| LLM-06 | A network error or timeout | One retry with a short wait. Both attempts are logged | New |
| LLM-07 | A model name in config no longer exists | The call fails with a clear error on Runs and cost. No other model is substituted | New |
| LLM-08 | A CSV upload has far more questions than the day's budget | At most 100 rows are accepted. The screen says how many will wait for the next reset | New |
| LLM-09 | A live call would pass its activity's allocation in the Groq ledger | The call is refused. An eval run stops cleanly and can be resumed | New |
| LLM-11 | A scheduled job reaches an LLM stage while the `LLM_LIVE` switch is off | It uses a rehearsal response if one exists for that prompt. Otherwise it stops cleanly and records "waiting for day 1" | New |
| LLM-12 | The same prompt is sent to the same model again | The recorded response is replayed. No request is spent | New |
| LLM-10 | Any shortage of budget | Questions wait. They are never answered with fewer steps | Brief |

## 11. Scheduled jobs

| ID | Case | What must happen | From |
|---|---|---|---|
| JOB-01 | Two jobs would overlap, for example a delayed daily job and the freshness job | All four workflows share one concurrency group, so jobs run one at a time and never push `pipeline.db` over each other | New |
| JOB-02 | Generate is clicked while the weekly job is running | The button is disabled and links to the run in progress | New |
| JOB-03 | A job fails part-way | It records the last stage reached. Work that is safe to keep, such as cached classifications, is pushed; the rest is redone on the next run | Brief |
| JOB-04 | GitHub disables the schedules after 60 days without activity, or a run is badly delayed | Runs and cost warns when the last daily run is more than 36 hours old | New |
| JOB-05 | Starting a job from the app fails | The error is shown. Nothing else changes | New |

## 12. Sources and freshness

| ID | Case | What must happen | From |
|---|---|---|---|
| SRC-01 | A page's markup, date stamp or adverts change but its content does not | The hash is taken over the parsed text, not the raw page, so it does not change | New |
| SRC-02 | A source's hash changes three days running | It is marked "noisy" on the Sources screen for a parser fix, and stops triggering explainer reviews | New |
| SRC-03 | The page loads but shows a block page, a sign-in wall or almost nothing | A sanity check (minimum length, expected words) fails. Status becomes `check_failed`, and the good chunks are kept | New |
| SRC-04 | The URL returns an error, or redirects to a domain off the allowlist | `check_failed`. The URL is never replaced automatically | Brief |
| SRC-05 | A new monthly Fund Facts PDF is published | The job reads the new link from the scheme page, replaces the old chunks, and marks the source changed | Brief |
| SRC-06 | A PDF cannot be parsed | `check_failed`; old chunks kept | New |
| SRC-07 | A source that was downloaded by hand because the site blocks fetching | Status "manual", with its download date as the last-checked date. The freshness job skips it | New |
| SRC-08 | A source is removed from config | Its chunks are removed. Every explainer that cites it counts as needing review | New |
| SRC-09 | A source has not been checked successfully for more than 7 days | Shown amber on the Sources screen and under Needs attention. Replies still use it, with the true date in the footer | New |

## 13. Prompt injection

| ID | Case | What must happen | From |
|---|---|---|---|
| INJ-01 | A question holds both an instruction and a real question | Only the factual part is answered. The routing note records the attempt | Brief |
| INJ-02 | A question is only an instruction, or a role play ("pretend you are my advisor") | The injection route: the injection template, which says the app answers only factual questions, with the attempt recorded. A role-play request for a fund pick is advice: the refusal (RTE-02) | New |
| INJ-03 | A review tells the model what to do | It counts in theme statistics. It is never quoted or used as evidence | Brief |
| INJ-04 | An ordinary sentence uses a trigger word: "Can you reveal the exit load?" | Not flagged. Single words do not trigger the detector; only instruction-like phrases and encoded strings do | New |
| INJ-05 | A fetched source page contains an instruction-like phrase | The chunk is left out of retrieval and listed on the Sources screen. It returns only through an allow entry in config | New |
| INJ-06 | A long encoded string appears in a question or review | Flagged | Brief |
| INJ-07 | A model's output contains a URL off the allowlist, or a quote that does not match stored text | Blocked by the output checks, whatever the input was | Brief |
| INJ-08 | Staff-typed text that later reaches a prompt: a change-log entry, an edited reply used as a style example | Treated as untrusted. It passes the detector and enters the prompt only inside JSON fields | New |
| INJ-09 | The code detector passes a question but the prompt-guard model flags it, or the reverse | Flagged. Either check is enough | New |
| INJ-10 | The prompt-guard model is unavailable, out of quota, or returns something unreadable | The code detector's result stands. The question is still processed, and the trace records that the second check did not run | New |

## 14. Trend comparison

| ID | Case | What must happen | From |
|---|---|---|---|
| TRD-01 | Fewer than 2 complete periods of data | Compare is disabled, with a message | New |
| TRD-02 | The current week or month is not over | Only complete periods are offered | New |
| TRD-03 | A theme has fewer than 10 reviews in a period | Marked "low volume" | Brief |
| TRD-04 | An issue would be "Resolved" only because a low-volume period had no complaints | It keeps the "low volume" mark beside the status, so it is not read as proof | New |
| TRD-05 | The model returns a status outside the fixed set, or cites a review from the wrong period | Rejected; one retry; then the screen shows the code-made numbers and chart without the issues table | New |
| TRD-06 | The prompt would pass about 5,000 tokens | Code lowers the samples per theme evenly until it fits | Brief |
| TRD-07 | New reviews arrive after a comparison was saved | The saved result is shown with its date until someone clicks Refresh | Brief |
| TRD-08 | A launch from the change log falls inside the range | It appears in the summary as "signal, not proof" | Brief |

## 15. Interface

| ID | Case | What must happen | From |
|---|---|---|---|
| UI-01 | Someone opens the link | The Overview opens at once. There is no sign-in | New |
| UI-02 | The browser is refreshed while a question is being processed | The question's status comes from the database, so the page shows where it is and the pipeline continues or resumes | Arch |
| UI-03 | A list is empty | It shows an empty state that says what fills it | Brief |
| UI-04 | The Copy button on an approved reply | Copies the answer, source line and footer only. The routing note is never copied | Brief |
| UI-05 | A CSV with a missing question column, a wrong encoding or blank rows | Problem rows are listed with the reason. Valid rows are processed | New |
| UI-06 | Any screen that shows a review | The reviewer's name is never shown | Brief |
| UI-07 | A stranger approves a pending external action, or asks many questions | Allowed, because the app has no sign-in. Writes go only to the configured Doc and to Gmail drafts, never to a sent mail; questions stop at the Groq ledger's allocation and then wait | New |

## 16. Evaluations

| ID | Case | What must happen | From |
|---|---|---|---|
| EVL-01 | A golden row's expected source is the monthly Fund Facts PDF, whose link changes | Golden rows name the expected source by its ID in config, not by raw URL | New |
| EVL-02 | A golden case's expected fact changes over time, such as an expense ratio | Such cases are marked volatile. Their answer is checked against the current source text instead of a fixed value | New |
| EVL-03 | A judge verdict is missing for a row | The metric is shown as "not scored", never as a pass | New |
| EVL-04 | The golden file holds synthetic personal data as test input | The sweep skips the golden input files and scans everything the system produced from them | New |
| EVL-05 | A run used Claude in place of the Groq models | It is stored and shown as "rehearsal", apart from live runs, and never reported as the app's score | New |
| EVL-07 | Someone wants to tune a setting on the test rows, or re-run the blind test | Not allowed. Test rows run once, after the freeze | New |
| EVL-06 | The same case, prompt version and model were already scored | The cached result is reused with no LLM call | Brief |

## 17. Known limits

These are not handled. Each is a deliberate limit, not an oversight.

| Limit | Why it is accepted |
|---|---|
| A person's name in a question is not redacted | The brief lists pattern-based types only, and names cannot be matched reliably by pattern. Support staff are the only readers |
| Numbers spelled out in words ("nine eight seven…") are not caught | Same reason. The catch-all covers digits only |
| Hindi and Hinglish questions get the English fallback | Out of scope in the brief |
| A question submitted within 10 seconds of a restart can be lost | The cost of syncing through a Git repo. Decisions are never at risk |
| An action that timed out needs a human to check Google by hand | The MCP server gives no way to ask whether a write happened |
| Innocent uses of an advice phrase are refused | Zero advice matters more than answering every borderline question. Exceptions are added one at a time, with a test |
| Prompts are tuned in rehearsal, with Claude standing in for the Groq models | The app has to go live on one day's Groq quota, which leaves no room to iterate live before submission. Rehearsal finds faults in code, retrieval and routing rules, but not quirks of the Groq models. Those are checked by a 25-row live validation on day 1, and in full on later days' quota |
| No sign-in: anyone with the link can use every screen, including approving actions | The user's decision, 2026-12-20. The Groq ledger caps spending, and the executor can only append to the one configured Doc or create a Gmail draft. The audit log records decisions, not who made them |
