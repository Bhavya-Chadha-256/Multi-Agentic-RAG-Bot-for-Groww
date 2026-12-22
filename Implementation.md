# Groww support and product pulse: implementation plan

This is the build plan for the system described in [ProblemStatement.md](ProblemStatement.md) (what to build) and [Architecture.md](Architecture.md) (how it fits together). [EdgeCase.md](EdgeCase.md) lists the unusual cases each phase must handle, and [Evaluation.md](Evaluation.md) says how the result is scored. It splits the work into eight phases, each small enough for one session, and says what must be true before a phase counts as finished.

It does not repeat limits, wording, screen contents or targets. Where a task needs them, it names the section of the problem statement to read.

## How to use this document

1. Start every session at **Status and handoff** below. Do not re-read the whole document.
2. Work on one phase per session. Do the tasks in order; each has an ID (for example `2.3`) so the handoff can point at it.
3. Finish a phase only when every exit check passes. Then update the status table and write the handoff note.
4. If a task turns out to be wrong or impossible, stop, record it under *Open questions*, and ask before changing the plan.

## Status and handoff

Update this section at the end of every session.

| Phase | Status | Finished on | Notes |
|---|---|---|---|
| Before the build: reuse map | Done | 2026-12-20 | `docs/reuse-map.md`; its seven questions were settled on the recommended answers |
| 0. Setup | In progress | | Tasks 0.1 to 0.5 and 0.7 are built and tested. 0.6, 0.8 and 0.9 need the first deploy |
| 1. Weekly loop live | Code done; exit checks open | | All 14 tasks built and tested with stubs. The exit checks need the deployed app, the data repo, GitHub Actions and the redeployed MCP server |
| 2. Corpus and RAG baseline | Done | 2026-12-21 | 53 sources, all indexed (4,895 chunks, 1,470 of them from the SEBI Master Circular, source 15; 10 saved by hand, the factsheet PDF read from its page, Groww help answers read from the page data). Sources 20, 24, 31 and 49 were removed: no usable text. Golden set: 200 rows, 8 weeks; 7 rows flagged for a value check. E02 retrieval: 54 of 62 (87%). Gate thresholds 0.91 / 0.78, unchanged. The index is in the private data repo, and the deployed Sources screen shows all 53 |
| 3. Agents | Done | 2026-12-21 | All 14 tasks; exit checks shown in rehearsal, and approve, edit and reject checked by the user on the deployed Queue screen. The model-backed checks are confirmed live on day 1 |
| 4. Connection | Code done; exit checks need live models | | All 9 tasks built and tested with stubbed models. Grouping threshold 0.76. The exit checks need processed questions and a weekly run, so they are confirmed on day 1 (rehearsal is not proof) |
| 5. Additions | Code done; exit checks partly live | | All 9 tasks built and tested. Freshness workflow run once from Actions. The model-backed checks (comparison, style example in a live draft) are confirmed on day 1 |
| 6. Evals | In progress | | Runner, all 25 evals' checks, sweep (count 0), state-diff suite, five rehearsals of the validation split, the Evals screen with every question per phase, the Sunday smoke workflow (run once from Actions, 2026-12-21), judge calibration (judge-v3), the report generator (`python -m evalrun.cli report` writes `evals/report.md`) and the live-validation allocation reset from Rehearsal 5 (6.11) done |
| 7. Hardening and going live (day 1) | Day 1 done; demo data and the last Definition-of-done boxes left | | 7.1 Overview screen built. 7.2: Google re-authorised, Render redeployed, the weekly workflow run once from Actions (stops cleanly with `LLM_LIVE` off), the smoke workflow fixed (recordings committed, pytest installed) and run, ledger allocations reset. Day 1 tooling added: `evalrun.cli live-smoke` (step a) and `run --mode live --day-one` (step c). A ledger fault was found and fixed before any live call: each eval row ran in a fresh app.db, so the ledger saw 0 calls per row and the live-validation allocation would not have held across rows; and the fixture week drew from the real weekly run's allocation. Still to do: the real running Doc in Streamlit secrets, then day 1 |
| After submission: full validation and blind test | Not started | | |

**Handoff note** (replace each session):

- Last task finished: rehearsal 6 (`evals/runs/2026-12-22-validation-rehearsal-6/`, Claude stand-in, judged blind by judge-v3): 166 of 180 validation questions pass (92%), 21 of 25 evals at target; E02 73 of 73. Earlier rehearsals read a stale local index; the runner now reads the data repo's. The live index was cleaned of the SAI's per-unit statistics, the factsheet's SIP performance rows and the KIM's chart cells. What each run found and changed is in `evals/findings.yaml`.
- Done this session: injection and role-play replies (own template, role-play picks refused, misspellings caught); drafter-v4 (false premises), sufficiency-v4 (general answers, Groww app steps, a fund's own figures); Groww-page retrieval; fund-page return/rank rows removed; the chunker's repeated paragraph left out of embeddings (fact in drafter's top 3: 51 / 62; E02 56 / 56; gate unchanged); explainers always get two sources; RTE-03 exceptions "income tax return(s)", "ITR"; refusal names returns and NAVs; golden set v2 (360 rows, 4 new fixture weeks, stale E13/E15-03 rewritten); harness fixes (whole-word banned phrases, explicit reviewer verdicts, code-settled routes, E02 skips E13); schedules moved off :00/:30 (none had fired on schedule; confirm the daily run at 06:47 IST).
- Still open (rehearsal 5): false premises not always stated plainly (E03-13, E04-05); general no-fund questions (E01-04, E03-04, E03-12); short Groww help facts missed (E01-12, E04-15, E06-09, E16-11); factsheet riskometer table (E07-08); context-dependent follow-ups (E10-14, E10-15); "Stub:" rows not simulated.
- Also done: account questions are handed to the support agent (route `handover`, EdgeCase RTE-16): no drafted answer, Approve refused until the agent writes the reply through Edit; re-check `evals/runs/2026-12-22-handover-recheck/` 8 / 10 (E10-14, E10-15 still open). The Evals screen has side-panel links, calibration second, labels start unanswered with the judge's definitions shown. The MCP `gmail-create-draft` branch is merged into its `main`.
- Judge calibrated (task 6.10): your 30 labels in `evals/golden/judge_labels.csv`; judge-v1 not accepted (Answers 83%, Compliant 87%), judge-v3 accepted (97% / 90% / 97%, 0 false passes on Faithful), blind re-grades in `evals/runs/2026-12-22-validation-rehearsal-5/calibration/`. Out-of-scope questions get their own template; the fallback no longer sends investors to Groww support (re-check `2026-12-22-calibration-recheck`, 6 / 7).
- MCP server: the `gmail-create-draft` merge is deployed on Render, and Google was re-authorised on 2026-12-21 with `gmail.compose` (token saved 2026-12-21 17:24 UTC). The OAuth app is still in Testing, so the token expires around 2026-12-28: re-run `npm run auth` and re-upload `token.json` to Render if day 1 is later.
- Needs the user: day 1 go-live (`LLM_LIVE`), approving pulses and explainers, the 15-claim grounding sign-off, saving the HDFC factsheet monthly.
- Tests: all pass; `ruff check .` is clean.
- Groq requests used so far, per model (of 100 each): 0 / 0 / 0

**Open questions** (add as they come up; remove when answered):

- None. The seven questions from the reuse map were settled on 2026-12-20 on the recommended answers in `docs/reuse-map.md` section 10, and the documents now say so.

## Rules for every phase

These come from the problem statement's *Build agent setup* and *LLM, token budget and stack* sections.

| Rule | Detail |
|---|---|
| Reuse, never rebuild | Copy files with `cp` and `git mv`. Change `src/pulse/` only where *What changes* says. Never rewrite a working module or a passing test. |
| Read little | Read READMEs, architecture docs and grep results first. Open a source file only to change it. |
| Test after each change | Run the test suite after every task. Fix only what breaks. |
| One day's Groq quota | The app must be built, deployed, live and submitted on one day's quota: 100 requests per model. No Groq call is made before day 1 in Phase 7. Every call that day is drawn from the ledger in `config/groq_budget.yaml` (Evaluation.md, *Day 1 budget*), and most of the quota is kept for live questions. After submission each day brings a fresh quota. |
| Claude instead of Groq | Tests use stubbed responses. Anything that needs a model before day 1 runs in rehearsal: Claude writes each model's JSON output for the exact prompt the app built. Claude also labels reviews, writes the golden set and judges eval outputs. |
| Rehearsal is not proof | An exit check that needs a model is shown in rehearsal until day 1, and is confirmed live in Phase 7. Rehearsal results are always labelled as such. |
| Estimate tokens first | Every new LLM call gets a token estimate, written next to its prompt, and must follow the low-token rules. |
| Guards are plain code | Every check in `guard/` is a function with its own unit tests and runs without an LLM. |
| Keep the eight rules | The rules in Architecture section 2 hold after every phase. Their tests are added in the phase that first makes them testable, and stay green from then on. |
| Edge cases come with their area | Each phase handles the EdgeCase.md cases for the parts it builds (table below), with at least one test per case, named by the case ID. |
| Docs stay short | New docs describe only new parts and link to `docs/milestone-3/` for reused ones. |

**A phase is done when:** its tasks are finished, its exit checks pass, the whole test suite passes, the deployed app still loads, and the status table is updated.

**Edge cases and evals by phase**

Each phase handles its edge cases and builds the code checks for its evals, against stubbed model outputs. Eval IDs are from Evaluation.md.

| Phase | EdgeCase.md sections | Evals whose code checks are built |
|---|---|---|
| 0 | 9 Data and sync; UI-01, UI-03 | None |
| 1 | 7 Weekly loop; 8 Approval gate (except APR-07 to APR-09); 11 Scheduled jobs; LLM-11 | E17, E18, E19, E20, E21 (counts), E25 (actions) |
| 2 | 3 Retrieval (RAG-08 to RAG-11); SRC-07 | E02 |
| 3 | 1 Personal data; 2 Classifying and routing; 3 Retrieval (the rest); 4 Drafting and reviewing; EXP-01 to EXP-03; APR-07 to APR-09; 15 Interface (the rest) | E01, E03, E05, E06, E07, E08, E09, E10, E11, E13, E15, E25 (drafts) |
| 4 | 5 Answer cache and explainers (the rest); 6 Repeated questions | E14, E22, E24 |
| 5 | 10 LLM calls and budget; 12 Sources and freshness; 13 Prompt injection; 14 Trend comparison | E12, E23 |
| 6 | 16 Evaluations; GRP-09 | E04 and E16 (judge only); the judge parts of E07, E08, E12, E21, E22 |

## Before the build

### By hand, once

Follow *Workspace setup* in the problem statement: clone the three repos, point `groww-capstone` at the new repo, move the Milestone 3 docs to `docs/milestone-3/`, copy the index scripts to `scripts/rag/`, and add the capstone context block to the top of `CLAUDE.md`. Then:

- Copy the five documents into `groww-capstone/`, keeping their names: `ProblemStatement.md`, `Architecture.md`, `Implementation.md`, `EdgeCase.md` and `Evaluation.md`. The older Milestone 3 files with similar names must already be in `docs/milestone-3/`.
- Create the private data repo `groww-capstone-data`.
- Create the fine-grained GitHub token (contents write on the data repo, actions write on the code repo).
- Have the Groq key and the MCP token ready.

### Reuse map (no code)

Run the *First prompt to the agent* from the problem statement. Its output is `docs/reuse-map.md`: one row per requirement, naming the existing file or function that covers it, marked keep, change or new.

The package names for new code are fixed in Architecture section 4; use them as written. Paths inside the three existing repos come from the brief. Where the real code differs, the code is right: correct the path in every document that names it, in the same session.

**Exit checks**

- [x] `docs/reuse-map.md` exists and covers every requirement (done; its seven questions settled)
- [x] Paths to existing code in all the documents match the repos (checked when the reuse map was settled)
- [x] Open questions are answered, and the go-ahead is given (go-ahead given)

## Phase 0: Setup

**Goal:** an empty app, deployed and open to anyone with the link, whose data survives a restart.

**Read first:** problem statement *Deployment and storage*, *Interface: Frame on every screen*; Architecture sections 3 to 5.

| ID | Task | Where |
|---|---|---|
| 0.1 | Create the new packages as empty shells with the import rules from Architecture section 4 | `src/` |
| 0.2 | Database access: open each file read-write or read-only according to which program is running. Opening the other program's file for writing raises an error | `store/` |
| 0.3 | Numbered schema migrations. Each program migrates only its own file. Create the first `app.db` with an empty schema | `store/` |
| 0.4 | Data-repo sync: download both files on start; push `app.db` after writes (at once for decisions, at most every 10 seconds otherwise); re-download `pipeline.db` every 10 minutes or on Refresh, skipping it when the SHA is unchanged; each push names the version it expects, and a failed push is retried after a pull; an integrity check and a one-step swap for downloaded files; a schema-version check on `pipeline.db`; a banner while changes are unsynced | `store/` |
| 0.5 | One process-wide write lock and one background pusher for `app.db` | `store/` |
| 0.6 | Embedding check: load `jinaai/jina-embeddings-v2-small-en` through ONNX on Streamlit Community Cloud and record its memory use. If it does not fit, pick a smaller model and record the choice | `rag/` |
| 0.7 | Streamlit skeleton: no sign-in, sidebar with nine pages in four groups, header strip with placeholder values, shared status badges, an empty state on every list | `app/` |
| 0.8 | Add the secrets to Streamlit and GitHub Actions. `MCP_AUTH_TOKEN` goes to Streamlit only (Architecture section 12) | Settings |
| 0.9 | First deploy | Streamlit Community Cloud |

**Tests:** wrong-file write raises (rule 1); sync against a fake repo covers download, unchanged-SHA skip, push and failed-push retry; migrations apply once and in order.

**Exit checks**

- [x] The app is reachable by URL and opens with no sign-in (checked 2026-12-21: all nine screens load with no error)
- [x] All nine pages open and show their empty state (checked 2026-12-21 on the deployed app)
- [x] A test row written to `app.db` is still there after the app restarts (the 2026-12-20 storage-check row and the judge labels survived the 2026-12-21 reboot)
- [ ] The embedding model loads in the deployed app, and its memory use is recorded

## Phase 1: Weekly loop live

**Goal:** the weekly loop runs on schedule from reviews to the approval gate, and an approved pulse can be appended to the Doc and drafted in Gmail.

**Read first:** problem statement *Weekly loop*, *Approval gate*, *What changes*, the "While building" list under *Low-token rules*; Architecture sections 6 and 8.

This phase builds steps 1, 2, 4, 5, 7 and 8 of the weekly job. Step 3 (repeated questions) and step 6 (explainer) need the question log and the corpus, so they arrive in Phase 4. Until then the pulse's "Repeated investor questions" section reads "none this week".

| ID | Task | Where |
|---|---|---|
| 1.1 | Seed `pipeline.db` from the analyser's existing database, keeping its labels. Add the new tables through migrations | `store/`, `jobs/` |
| 1.2 | Fetch only reviews newer than the newest stored one: `since` becomes `Store.latest_posted_at()` instead of the window start. Correct `llm.limits` in `config/pulse.yaml` to 10 requests a minute and 100 a day, and add a model per stage. Move the MCP import in `src/pulse/pipeline.py` inside its function | `pulse/`, `config/` |
| 1.3 | Backfill labels: an export command for scrubbed, unlabelled, eligible reviews; an import command that rejects unknown review IDs and theme IDs and tags rows `labeler = claude-build`. Label only eligible reviews in the current 12-week window, newest first, up to 3,000, in batches of about 100 following `classify.md` and the saved taxonomy. Never label the human gold set | `pulse/`, `jobs/` |
| 1.4 | LLM client: a logging wrapper that writes every call to `llm_calls`; three providers behind one interface (stub for tests, rehearsal responses written by Claude and stored by model and prompt hash, live Groq); record and replay of live responses; the `LLM_LIVE` switch, off by default; the ledger in `config/groq_budget.yaml`, which refuses a call past its activity's allocation | LLM client, `config/` |
| 1.5 | Pulse template and validators: add the "Repeated investor questions" section, still within 250 words | `pulse/` |
| 1.6 | Weekly step 4: one LLM call names the recurring confusion from the top themes' evidence | `pulse/` or `link/` |
| 1.7 | Weekly step 7: store per-theme counts in `theme_weeks`. Store the pulse in `pulses` | `jobs/` |
| 1.8 | Job entry points and workflows for the daily and weekly jobs, each with a manual trigger. The weekly job stops at `validate`; the old `publish` and `draft` stages are never run. Each checks out the data repo, runs, then commits and pushes `pipeline.db`. All workflows share one concurrency group, so jobs never overlap | `jobs/`, `.github/workflows/` |
| 1.9 | MCP server: add `gmail_create_draft` with the `gmail.compose` scope, redeploy on Render and re-authorise. Map the new tool in the gateway. Do not map `gmail_send_email`. Until day 1, point the config at a test Doc and your own address, so rehearsal content never lands in the real running Doc | `gmail-gdocs-mcp`, `pulse/deliver/` |
| 1.10 | Approvals model: `decisions` and `actions` tables; content approval creates pending actions with frozen payloads; regenerating a pulse supersedes its old pending actions; an item can have only one action of each kind | `approvals/` |
| 1.11 | The executor: the one function that calls MCP, with the claim, single call, stored result and audit row described in Architecture section 8. A timeout becomes "outcome unknown", not a failure. The executor refuses to run while `app.db` has unsynced changes | `approvals/` |
| 1.12 | Weekly pulse screen, calling the existing query logic in `src/pulse/web/queries.py`. Generate starts the weekly job through the GitHub API | `app/` |
| 1.13 | Approvals screen: Pending and Done tabs, full payload preview, confirmation, Retry; for an "outcome unknown" action, the choice to mark it done or release it for retry | `app/` |
| 1.14 | Retire the FastAPI dashboard: its app, actions, jobs, static files, `render.yaml` and their tests. Keep `queries.py` and `pulse_view.py` with their tests | repo |

The logging wrapper (1.4) is built here, earlier than the build order lists the cost log, so that every call from now on is recorded. Its screen and the budget guard still come in Phase 5.

**Tests:** import test for label import (unknown IDs rejected); pulse validators with the new section; state-diff tests with `tests/stub_mcp.py` (approve one action: exactly one MCP call and no other status changes; reject changes one row; superseded actions cannot run; a second run of the same action is refused); a test that walks the jobs' imports and fails on any MCP module (rule 3); a fixture week runs to "awaiting approval" with a stubbed LLM.

**Exit checks**

- [x] The daily and weekly workflows have each run once from GitHub Actions and pushed `pipeline.db`. With `LLM_LIVE` off, the weekly workflow stops cleanly at its first LLM stage (daily 2026-12-20 and 2026-12-21; weekly 2026-12-21)
- [x] The weekly loop runs to "awaiting approval" on a fixture week in rehearsal (every rehearsal week reaches a stored pulse awaiting approval)
- [x] The Weekly pulse screen shows a valid pulse with its themes, quotes and the reviews behind them (2026-12-22, the day 1 pulse)
- [x] Approving the pulse creates two pending actions; approving each runs only that one (2026-12-22, deployed app)
- [x] The pulse appears in the Google Doc, and a draft (not a sent mail) appears in Gmail (2026-12-22, through the approval gate)
- [x] The old dashboard is gone and the existing test suite still passes (render.yaml and the FastAPI app removed; suite passes)

## Phase 2: Corpus and RAG baseline

**Goal:** the 52 sources are indexed, a question retrieves the right source, and the golden set exists to tune against.

**Read first:** problem statement *Knowledge corpus*, *Source list*, *Starting point: existing repos*; Evaluation.md *Golden set* and *Split*.

| ID | Task | Where |
|---|---|---|
| 2.1 | Turn the source list into `config/sources.yaml` with ID, name, publisher, type, fund, topics and URL. Check that each URL loads and shows the expected content; replace any that moved with the same document's new official URL. For sites that block automated fetching, download by hand and store with URL and date | `config/` |
| 2.2 | Topic list and topic-to-source map in config, matching the orchestrator's topic names | `config/` |
| 2.3 | Build the index: `rag/index.py` calls the copied scripts' parsing and chunking functions (about 400 tokens a chunk, tables kept whole), embeds with the Jina model through ONNX (`rag/embed.py`, the same code the app uses for questions), and stores source ID, URL, section title, fund and document date on each chunk. Run with `python -m jobs.index` | `scripts/rag/`, `rag/` |
| 2.4 | For Groww fund pages, keep the fact fields and drop performance figures | `scripts/rag/` |
| 2.5 | Store sources and chunks (with float32 vectors) in `pipeline.db` | `store/` |
| 2.6 | Translate the nutrition bot's request modules to Python one-to-one, same names and thresholds: scope guard, retriever, relevance gate, prompt builder, schema, Groq call | `rag/` |
| 2.7 | Load all chunk vectors into one numpy matrix in the app, rebuilt only when `pipeline.db` changes | `rag/`, `app/` |
| 2.8 | Domain allowlist, including subdomains and `mutualfundssahihai.com` | `guard/` |
| 2.9 | Sources screen: table and chunk detail. The "cited by" and "wrong-fact edits" parts fill in from Phase 3 | `app/` |
| 2.10 | Write the golden set as Evaluation.md *Golden set* specifies, using its Phase 2 prompt: 200 rows (25 evals, 8 case types each) in `evals/golden/golden_set.csv`, the 8 fixture weeks in `evals/golden/weeks/`, and the train, validation and test split. Every fact is copied from the parsed corpus text. Written before any agent exists. No Groq calls | `evals/` |
| 2.11 | Retrieval-only check (E02) on train and validation rows, with each row's expected topic and fund given, so no model is called. Tune the gate thresholds, starting with high 0.75 and low 0.45. Test rows are never used | `evals/`, `config/` |

**Tests:** chunker keeps tables whole and respects the size limit; allowlist accepts subdomains and rejects look-alike domains; scope guard and relevance gate match the original modules' behaviour on ported cases; retrieval is filtered by source and fund.

**Exit checks**

- [x] All 52 sources are indexed or recorded as downloaded by hand; none is silently missing
- [x] The Sources screen lists every source with its last-checked date and chunk count
- [x] The retrieval hit rate on the golden set is measured and recorded (target: 80% or more)
- [x] Thresholds are set in config from that measurement

## Phase 3: Agents

**Goal:** a question typed into the Ask box becomes a cited, reviewed draft or a clear refusal, visible step by step, and a human can approve, edit or reject it.

**Read first:** problem statement *Response loop*, *Guardrails enforced in code*, *Per-question budget*, *Interface: 2. Question queue*; Architecture sections 7 and 9.

| ID | Task | Where |
|---|---|---|
| 3.1 | Redactor for questions: every pattern in the *Personal data* table, reusing `scrub.py` where it already has one; the catch-all for long digit runs; a logging filter that redacts every record | `guard/` |
| 3.2 | Advice detector (the scope guard, adapted) and code hints for fund names and topic keywords, with an alias map in config for old and informal fund names | `guard/` |
| 3.3 | Reply validator: sentence count with a splitter that handles "Rs.", "e.g." and decimals; exactly one URL, on the allowlist and equal to a supporting chunk's URL; number grounding; advice wording | `guard/` |
| 3.4 | Orchestrator: prompt, JSON schema, code hints passed in, and the rule that code can override it but never the reverse. Train rows may supply at most 3 short examples, kept only if a rehearsal run shows they help | `agents/` |
| 3.5 | Router and the three templates: refusal, limitation, fallback (the limitation template became the handover to the support agent on 2026-12-21) | `agents/` |
| 3.6 | Agentic retrieval: default plan from the topic-to-source map, search with topic-term boost, the two-threshold gate with a sufficiency check in the grey band, replanning after a miss, stop after 3 rounds | `rag/` |
| 3.7 | Answer cache: reuse an approved reply from the last 30 days for a near-identical question with the same topic and fund | `rag/` |
| 3.8 | Drafter: at most 3 chunks trimmed to about 250 tokens around their best sentences, never splitting a table; JSON output with schema check and one retry; code renders reply, source line and footer. If the fact is not in the trimmed text, the next round sends full chunks | `agents/` |
| 3.9 | Reviewer: code checks first, then the LLM check on a different model family; one rewrite; a second failure becomes the fallback flagged "Could not verify" | `agents/` |
| 3.10 | Question pipeline: statuses that follow the stages, including `waiting_for_budget`; restart picks up unfinished questions; the routing note; a redaction notice as the first sentence when personal data was removed | `agents/` |
| 3.11 | Traces: one row per step | `agents/` |
| 3.12 | Draft decisions: approve, edit then approve (new version, history kept, reason stored in `edits`), reject. A human edit passes the redactor and the reply validator before it is saved. An approved reply is final | `approvals/` |
| 3.13 | Question queue screen: Ask box with live status, CSV upload, test-set loader, filters, list and detail, flags, routing note, buttons, trace and version history, Copy on approved replies. Questions over 1,000 characters are rejected; a CSV upload is capped at 100 rows | `app/` |
| 3.14 | Fill in "cited by" on the Sources screen | `app/` |

**Tests:** every redaction pattern in at least 4 phrasings; advice phrases force the advice route whatever the orchestrator returns (rule 5); each validator check alone; pipeline end to end with stubbed models for all four routes, a cache hit, a 3-round miss and a double reviewer failure; state-diff tests (editing draft X changes only X's rows; rejecting changes only that draft's status); raw question text never reaches storage, logs or traces (rule 4).

**Live calls:** none. The three prompts are exercised in rehearsal. Their smoke tests against Groq are the first step of day 1.

**Exit checks**

- [x] A fact question produces a draft of at most 3 sentences with one source link and the footer
- [x] An advice question is refused with an educational link; an uncovered question gets the fallback naming the documents searched
- [x] The trace shows orchestrator, retrieval and reviewer as separate steps
- [x] Approve, edit and reject all work, and version history shows the edit
- [x] A question containing a PAN shows only `[pan]` on screen and in the database
- [x] A typical answered question is estimated at about 2,300 tokens, from token counts of the prompts built in rehearsal

## Phase 4: Connection

**Goal:** the two loops feed each other, and the app shows it.

**Read first:** problem statement *Connecting the two loops*, weekly loop steps 3 and 6; Architecture section 5, *Data that crosses between the files*.

| ID | Task | Where |
|---|---|---|
| 4.1 | Grouping function: within a week, questions with the same topic and fund whose similarity clears the threshold form a group; the label is the most central question. Start at 0.80 and tune on the paraphrase cases | `link/` |
| 4.2 | Weekly step 3: the job reads the week's questions from `app.db` (read-only) and stores groups of 5 or more in `question_groups` | `jobs/`, `link/` |
| 4.3 | Fill the pulse's "Repeated investor questions" section from the groups; pass matching groups to step 4 | `pulse/` |
| 4.4 | Weekly step 6: write the explainer from retrieved corpus chunks, never from reviews. Explainer validator: at most 6 bullets, exactly 2 URLs on the allowlist and among the retrieved chunks, advice wording | `link/`, `guard/` |
| 4.5 | Explainer hand-off: the job writes `explainer_drafts`; the app copies new ones into `explainers` on load, keyed by draft ID | `link/`, `app/` |
| 4.6 | Explainer lifecycle: draft, active, needs review (derived on read), rejected, retired. Approving content makes it active and creates one pending Doc append | `link/`, `approvals/` |
| 4.7 | Canonical first: the RAG checks active explainers before any search. A reply built from one cites one of its two official links, records the explainer ID, and raises its reuse count | `rag/` |
| 4.8 | Draft explainer button: runs step 6 in the app for a repeated question with no active explainer, saving to `app.db` | `link/`, `app/` |
| 4.9 | Explainers screen; repeated questions panel and explainer preview on the Weekly pulse screen. The panel for the week in progress is computed in memory with the same grouping function | `app/` |

**Tests:** six paraphrases of one question form one group and unrelated questions do not; the pulse still validates within 250 words with the new section filled; explainer validator checks; an active explainer is used before search and a draft, rejected or retired one is not; a source change after approval makes the explainer count as needs review without any write to `app.db`.

**Exit checks**

- [ ] Asking the same question 5 times in different words makes it appear in that week's pulse
- [ ] The weekly job produces an explainer draft, and it appears on the Explainers screen
- [ ] After the explainer is approved, a matching question is answered from it, with the "Explainer reused" flag and a higher reuse count
- [ ] Appending the explainer to the Doc needs its own approval

## Phase 5: Additions

**Goal:** the seven additions that are not already covered work without changing the required parts.

**Read first:** problem statement *Our additions beyond the brief*, *Daily request budget*.

| ID | Task | Where |
|---|---|---|
| 5.1 | Budget guard (for daily use after submission; the ledger from 1.4 governs everything before it): per-model daily usage summed from both files' `llm_calls`; warning at 80%; at 100% new questions wait as `waiting_for_budget` and are processed after the reset. A per-day rate-limit error from Groq has the same effect; a per-minute one waits and retries inside the request | `agents/`, `app/` |
| 5.2 | Runs and cost screen: jobs table and the four charts, with cost shown as actual and as an estimate at the reference price in config | `app/` |
| 5.3 | Injection detector on questions, on reviews at ingest and on fetched pages. Flagged reviews count in statistics but are never quoted or used as evidence; flagged questions are answered only on their factual part and the routing note records it. Confirm every prompt puts untrusted text inside JSON fields. Add the second check on questions: one call to `meta-llama/llama-prompt-guard-2-86m` (the 22m model when the first is out of quota), through the same client, ledger and `LLM_LIVE` switch; either check can flag; if the model is unavailable the code result stands. Confirm its output format in the day 1 smoke test | `guard/`, `pulse/`, `agents/` |
| 5.4 | Freshness job and workflow: re-fetch every source, compare a hash of its parsed text, then update the last-checked date, or re-chunk and re-embed, or mark `check_failed`. A sanity check (minimum length, expected words) stops a block page from replacing good chunks. Hand-downloaded sources have status "manual" and are skipped; a source that changes three days running is marked "noisy". The Fund Facts link is read from the scheme page each time | `jobs/`, `.github/workflows/` |
| 5.5 | Learning from edits: up to 2 recent edited examples on the same topic in the drafter's prompt, each under 120 tokens, marked style only; edits tagged "wrong fact" are never used and are listed on the Sources screen; weekly edit rate computed | `agents/`, `app/` |
| 5.6 | Trend comparison: evidence pack in code, with at most 5 sample reviews per theme per period, each cut to 40 words; if the prompt estimate passes about 5,000 tokens, code lowers the samples per theme evenly until it fits; one LLM call that finds issues and matches them across periods; code checks on statuses and cited review IDs; low-volume marking; results saved and reused until Refresh | `insights/` |
| 5.7 | Change log form and table | `insights/`, `app/` |
| 5.8 | Trends screen | `app/` |
| 5.9 | Header strip: real values for pending approvals, today's usage bar and last weekly run | `app/` |

Two limits were stated twice with different numbers in the original brief. Both are now settled on the smaller number, and the problem statement is corrected to match: 2 edit examples (not 3), and 5 comparison samples per theme per period (not 15).

**Tests:** budget guard at 79%, 80% and 100%; a comparison prompt that would be too long is trimmed to fit; injection phrases are flagged and a flagged review is never selected as a quote; freshness handles unchanged, changed and failed fetches; "wrong fact" edits never appear in a prompt; comparison rejects a status outside the fixed set and a review ID from the wrong period.

**Exit checks**

- [x] The Runs and cost screen shows today's tokens per model against the limits (deployed: 0 of 100 requests and 0 of 200,000 tokens per model)
- [x] With usage forced to 100%, a new question waits and is not answered with fewer steps (tests/test_budget_guard.py, LLM-02)
- [x] The freshness workflow has run once and updated last-checked dates
- [ ] A comparison over 2 or 3 periods shows a status, a reason and evidence for each issue
- [x] An edited approval appears as a style example in the next draft on that topic (tests/test_style_examples.py, with stubbed models)

## Phase 6: Evals

**Goal:** the runner, the judges and the scoreboard exist, and the validation rows pass in rehearsal, all without a single Groq call.

**Read first:** Evaluation.md (all of it).

| ID | Task | Where |
|---|---|---|
| 6.1 | Eval runner: loads `golden_set.csv`; runs rows in the four modes (code only, retrieval only, rehearsal, live); tags eval questions; saves each row's output and trace to `evals/runs/<run_id>/`; `--resume` and `--only-failed`; stops cleanly when a ledger allocation is reached | `evals/` |
| 6.2 | Wire the code checks for E01 to E25, built in earlier phases, into the runner. Shared weekly runs: each fixture week runs the pipeline once and every weekly eval grades that output | `evals/` |
| 6.3 | Sweep script: scan every table, log file, trace and eval output for the personal-data patterns, with the two deliberate skips; the count must be 0 | `evals/` |
| 6.4 | Gather the state-diff tests from Phases 1 and 3 into one suite of the eight tests in Evaluation.md *Required check 2 in detail* | `tests/` |
| 6.5 | Run record and comparison: mode, prompt versions, models, thresholds and per-eval scores; compared with the previous run of the same mode (the existing `pulse eval --compare` pattern) | `evals/` |
| 6.6 | Evals screen: scoreboard with live and rehearsal runs shown separately, run history, failed rows linked to traces, sweep count, edit rate, the Groq ledger, the label view for judge calibration, and buttons to re-score a cached run or start a live run within the ledger | `app/` |
| 6.7 | Run summary: the runner writes `evals/runs/<run_id>/summary.json` in the shape Evaluation.md *Public results page* gives. After every judged run, `scripts/publish_eval_results.py` publishes it to the public eval repo | `evals/`, `scripts/` |
| 6.7b | Report generator: `evals/report.md` as Evaluation.md *Reporting and submission* lists, including the 15-claim grounding sheet drawn with a fixed seed | `evals/` |
| 6.8 | Workflows: the deterministic suite on every commit; the Sunday smoke job, which replays cached outputs for 25 rows with code checks only | `.github/workflows/` |
| 6.9 | Rehearsal run of the validation split (100 rows), using the Phase 6 prompt in Evaluation.md: Claude writes each model's output for the exact prompt, then judges each row that passed its code checks and writes `judge.jsonl`, never looking at `expected_answer` | `evals/runs/` |
| 6.10 | Judge calibration: you label 30 outputs in the label view; the runner reports agreement. Accepted at 90% or more with at most 1 false pass on Faithful; otherwise tighten the judge prompt and re-grade the same 30 | You, `evals/golden/judge_labels.csv` |
| 6.11 | Count the requests each row made per model in rehearsal, and reset the live-validation allocation in `config/groq_budget.yaml` to that count plus a fifth for retries, keeping at least 40 requests per model for live questions |  `config/` |
| 6.12 | Fix what the rehearsal found. Keep a change only if the next rehearsal shows no regression. Re-run until the validation rows meet their targets in rehearsal | All |

**Live calls:** none.

**Exit checks**

- [x] The deterministic suite runs on every commit and passes (the Tests workflow)
- [x] The runner refuses a live call when `LLM_LIVE` is off or an allocation is used up (tested with the stub) (tests/test_live_ledger.py and the provider tests; the cross-row fault fixed on 2026-12-21)
- [ ] The validation split meets its targets in rehearsal, and the scoreboard labels the run as rehearsal (rehearsal 6: 21 of 25; E05 citation 91% of 95%, E10 8 of 10, E13 6 of 8, E16 tone 88% of 95%; the misses are listed in findings.yaml)
- [x] The judge is calibrated against your 30 labels (judge-v3, 2026-12-21)
- [x] The sweep script reports 0 (every rehearsal run records 0)
- [x] The Sunday smoke job has run once from GitHub Actions with no Groq calls (2026-12-21, after committing `evals/recordings.jsonl` and installing pytest in the job)

## Phase 7: Hardening and going live (day 1)

**Goal:** the app is deployed and live on the real models, answers real questions without trouble, and is submitted, all on one day's Groq quota.

Tasks 7.1 to 7.3 need no Groq calls and come first. Task 7.4 is day 1: it happens in one sitting, and only when everything before it passes in rehearsal.

| ID | Task |
|---|---|
| 7.1 | Overview screen: cards, this week, needs attention |
| 7.2 | Before day 1: publish the Google OAuth app or re-run the server's auth; wake the Render server; confirm the schedules are enabled; confirm the ledger shows 0 used and its allocations were reset from the rehearsal counts; switch the config from the test Doc to the real running Doc; confirm every rehearsal check passes |
| 7.3 | Rehearse the whole demo on the deployed app with rehearsal data, start to finish, and fix what goes wrong |
| 7.4 | Day 1, in the order of Evaluation.md *Day 1, in order*, using its Phase 7 prompt and showing the ledger after each step: (a) turn `LLM_LIVE` on and run 3 smoke tests per model; (b) one real weekly run on real reviews, approved through the gate; (c) live validation of 25 rows, judged by Claude; (d) fixes, each rehearsed first, then live re-runs of only the failed rows; (e) two real questions asked on the deployed app, and a draft approved; (f) generate `evals/report.md` |
| 7.5 | You check the 15 grounding claims by hand, and your sign-off goes into the run summary before it is published. Record the scored run, the ledger, the required checks and the judge calibration in Evaluation.md *Results record* |
| 7.6 | Demo data: the drafts, pulse and explainer that day 1 produced, plus a pending action and an edited draft. Questions asked on Demo Day come from the requests kept for live questions |
| 7.7 | Update measured numbers in config: tokens per question, requests per question, thresholds |
| 7.8 | Walk the *Definition of done* list on the deployed app and tick each box. Submit |

If the smoke tests in (a) fail, stop. Fix the fault in rehearsal and start again; only 3 requests per model are lost. Eval steps never use the requests kept for live questions.

**Exit checks**

- [x] The deployed app answered two real questions end to end on the real models (2026-12-22: a fact answered with its citation, an advice question refused; a draft approved)
- [x] At least 40 requests per model were left when day 1's eval steps finished (gpt-oss-20b 57, gpt-oss-120b 70, qwen 83, prompt guard 83 left)
- [x] No model's ledger passed 100 requests (highest: gpt-oss-20b at 45)
- [x] The 25-row live validation is recorded, labelled as validation (18 of 25, then 20 of 25 after two rehearsed fixes)
- [ ] All 16 course-brief boxes and all 7 addition boxes are ticked
- [x] All three required evaluations pass (see Evaluation.md, Required checks)
- [ ] The demo rehearsal ran end to end without a manual fix

### Definition of done: status after day 1 (2026-12-22)

Task 7.8 ticks these on the deployed app. "Live" means shown on the real models on day 1.

| Box | Status | What is left |
|---|---|---|
| Deployed web app, no sign-in | Done | |
| Weekly loop on schedule to the approval gate | Live: the weekly workflow ran from Actions to "awaiting approval" | Confirm Monday's scheduled run fires on its own |
| Themes, pulse format, quotes, actions | Done live: 3 themes, 218 words, 3 quotes, 3 actions | |
| Explainer format, 2 official links | Done live: 4 bullets, 2 links | |
| Orchestrator, RAG agent and reviewer in the trace | Done live (the real questions' traces) | |
| Draft format, citation, footer, routing note | Done live | |
| Approve, edit, reject | Done (Phase 3), and approve again live | |
| A question asked 5+ times appears in the pulse | Rehearsal only (E24) | 5 real questions on one topic, then a weekly run |
| Approved explainer reused, with flag and count | Rehearsal only (E14) | Approve the day 1 explainer, then ask a matching question |
| Fallback names documents; out of scope says what the app covers; advice refused with a link | Done live | |
| Official sources only, allowlist in code | Done | |
| Every theme traces to real reviews | Done live | |
| No personal data anywhere (sweep 0) | Done: 0 after day 1 | |
| Nothing reaches Google without approval of that action | Done live: the Doc append and the Gmail draft each ran only on its own approval | |
| Screens for queue, pulse, sources, approvals, explainers | Done | |
| All three required evaluations pass | Done (Evaluation.md, Required checks) | |
| Trend comparison | Built | One live comparison on the Trends screen |
| Golden and adversarial sets, scoreboard, run history | Done | |
| Agent trace view | Done live | |
| Injection guard, 0 successful injections | Done live (E12) and in rehearsal | |
| Cost and latency log, budget guard | Done live: day 1's requests per model and activity | |
| Daily source freshness check | Workflow run from Actions | Confirm the 07:13 IST scheduled run |
| Edits feed the drafter; edit rate shown | Built and tested | One live edit, then a question on the same topic |

## After submission: full validation and the blind test

**Goal:** the real models are tested in full, and the final blind scores replace the day 1 validation scores in the report.

Each day has a fresh quota. The runner uses at most 80 requests per model and leaves 20 for people using the app.

| ID | Task |
|---|---|
| 8.1 | Run the full validation split (100 rows) live, with the *After submission* prompt in Evaluation.md. Rows already run on day 1 replay for free if their prompts are unchanged. Resume the next day if the cap is reached |
| 8.2 | Claude judges it. Fix what failed, rehearsing each fix first, and re-run live only the failed rows. Repeat on later days until the targets are met or the cause of each miss is written down |
| 8.3 | Freeze prompts, thresholds and models. Run the test split (50 rows) once. Claude judges it; you check a fresh 15-claim sample by hand |
| 8.4 | Update `evals/report.md` and Evaluation.md *Results record*, keeping the earlier rows. Record any target that was changed, and why |
| 8.5 | Every failure found in real use becomes a new golden row |

**Exit checks**

- [ ] The full live validation and the blind test are both in the results record
- [ ] The blind test ran once, after the freeze

## Where each requirement is built

Each line of the problem statement's *Definition of done*, and the phase that delivers it.

| Requirement | Phase |
|---|---|
| Deployed web app, open to anyone | 0 |
| Weekly loop on schedule to the approval gate | 1 |
| Themes, pulse limits, quotes, action ideas | 1 |
| Explainer: 6 bullets, facts only, 2 official links | 4 |
| Orchestrator, agentic RAG and reviewer, visible in the trace | 3 |
| Draft format and routing note | 3 |
| Approve, edit and reject for each draft | 3 |
| Repeated question appears in the pulse | 4 |
| Approved explainer reused by the RAG | 4 |
| Fallback names documents; advice refused with a link | 3 |
| Official sources only, checked in code | 2 |
| Every theme traces to real reviews | 1 |
| No personal data anywhere (sweep count 0) | 3, proven in 6 |
| Nothing reaches Google without approval of that action | 1 |
| Screens for queue, pulse, sources, approvals, explainers | 1 to 4 |
| All three required evaluations pass | 6, run in 7 |
| Trend comparison | 5 |
| Golden and adversarial sets with scoreboard | 2 (golden set), 6 |
| Agent trace view | 3 |
| Prompt-injection guard | 5, proven in 6 |
| Cost and latency log with budget guard | 1 (logging), 5 |
| Daily source freshness check | 5 |
| Edits as style examples, edit rate shown | 3 (stored), 5 |
