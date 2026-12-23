# Groww support and product pulse: architecture

This document says how the system in [ProblemStatement.md](ProblemStatement.md) is put together: its parts, where each one runs, what each one may touch, and the rules that hold it together. The problem statement stays the source for *what* to build (limits, wording, screen contents, targets). This document does not repeat those; it links to them. Unusual inputs and failures are in [EdgeCase.md](EdgeCase.md), the tests that prove the system works are in [Evaluation.md](Evaluation.md), and the build order is in [Implementation.md](Implementation.md).

**Names.** The package names for new code in section 4 are fixed; use them as written. Paths inside the three existing repos were checked against the code in [docs/reuse-map.md](docs/reuse-map.md), which lists the file and function behind each requirement: for example `src/pulse/privacy/scrub.py` for the scrubber, `src/pulse/llm/client.py` for the LLM client, `src/pulse/report/validate.py` for the pulse validators and `src/pulse/web/queries.py` for the query logic. Where the code and a document differ, the code is right.

## 1. The system in one page

Two loops share one knowledge base and one approval gate.

- The **weekly loop** turns app reviews into a pulse and an explainer. It runs as scheduled jobs.
- The **response loop** turns an investor question into a reply draft. It runs inside the app.
- **Questions feed the pulse**: a question asked 5 or more times in a week appears in that week's pulse.
- **Explainers feed the RAG**: an approved explainer is checked before any search.
- **The approval gate** stands between the system and Google. Nothing else can write to Docs or Gmail.

```mermaid
flowchart TB
  subgraph GH["GitHub"]
    CODE[Code repo]
    ACT[Actions: 4 scheduled jobs]
    DATA[(Private data repo:<br/>pipeline.db, app.db)]
  end
  subgraph SC["Streamlit Community Cloud"]
    APP[Streamlit app:<br/>9 screens, response loop, approval gate]
    EMB[Local embedding model, ONNX]
  end
  GROQ[Groq free tier:<br/>3 models and a guard model]
  MCP[MCP server on Render]
  GOOG[Google Docs and Gmail drafts]
  WEB[Play Store, App Store,<br/>52 official sources]

  ACT -->|writes pipeline.db| DATA
  ACT -->|reads app.db| DATA
  APP -->|writes app.db| DATA
  APP -->|reads pipeline.db| DATA
  ACT --> WEB
  ACT --> GROQ
  APP --> GROQ
  APP --- EMB
  APP -->|approved actions only| MCP --> GOOG
  APP -->|starts jobs on demand| ACT
  CODE -.deploys.-> APP
  CODE -.runs.-> ACT
```

## 2. Rules the design must keep

Every later section follows from these eight rules. Each one is enforced by code and has a test.

| # | Rule | How it is enforced | Test |
|---|---|---|---|
| 1 | One writer per database file | Jobs open `app.db` read-only; the app opens `pipeline.db` read-only | Opening the wrong file for writing raises an error |
| 2 | Only approved actions reach Google | One function calls MCP. It takes an action ID and refuses unless that action is approved and has not run | State-diff tests with the MCP stub |
| 3 | Jobs cannot reach Google at all | Job entry points import no MCP code | A test walks the jobs' imports and fails on any MCP module |
| 4 | Personal data is removed first | The redactor is the first call at every entry point; only its output is passed on | Sweep script over tables, logs, traces and eval output: count 0 |
| 5 | Code overrides the LLM, never the reverse | Code rules run before the orchestrator and again on its output | Golden set: advice cases |
| 6 | The LLM writes no numbers | Counts, shares, dates and word counts are rendered by code from stored data | Validators; number-grounding check |
| 7 | Untrusted text is data | Reviews, questions and fetched pages enter prompts only inside JSON fields | Injection cases: 0 successes |
| 8 | Failed output never looks passing | A draft, pulse or explainer that fails a check is rewritten once or flagged; it is never queued as passing | Validator tests |

## 3. Where each part runs

| Part | Runs on | Reads | Writes |
|---|---|---|---|
| Streamlit app | Streamlit Community Cloud | `pipeline.db`, `app.db` | `app.db` |
| Scheduled jobs | GitHub Actions | `pipeline.db`, `app.db` | `pipeline.db` |
| Data repo | GitHub (private) | n/a | n/a (storage only) |
| MCP server | Render | n/a | Google Docs, Gmail drafts |
| LLM | Groq free tier | n/a | n/a |
| Embeddings | Local, inside the app and the jobs | n/a | n/a |

The app and the jobs are two programs built from one code base. They never run in the same process and never call each other directly. They exchange data only through the two database files, and the app starts a job only through the GitHub API (`workflow_dispatch`).

## 4. Code layout

The capstone repo starts as a copy of `groww-review-analyser`. New packages sit beside `pulse/`.

```text
groww-capstone/
├── src/
│   ├── pulse/            existing weekly pipeline (changed only where the problem statement says)
│   │   └── deliver/      existing MCP gateway
│   ├── guard/            new: redactor, advice detector, injection detector, domain allowlist, validators
│   ├── rag/              new: nutrition bot's request pipeline in Python, then the agentic extension
│   ├── agents/           new: orchestrator, drafter, reviewer, question pipeline, traces
│   ├── link/             new: question groups, explainer lifecycle (the two-way connection)
│   ├── approvals/        new: decisions, actions, the single MCP executor
│   ├── insights/         new: trend comparison, change log
│   ├── store/            new: database access, schema migrations, data-repo sync
│   ├── jobs/             new: entry points for the four scheduled jobs
│   └── app/              new: Streamlit entry point and five pages
├── scripts/rag/          the nutrition bot's two index scripts (parsing and chunking); no nutrition data
├── config/               sources.yaml, topics, models, thresholds, limits, groq_budget.yaml
├── prompts/              one versioned system prompt per agent
├── evals/                golden set, fixture weeks, runner, run cache, report
├── tests/                existing suite plus new tests
└── .github/workflows/    daily reviews, freshness, weekly loop, weekly evals
```

### Who may import what

```mermaid
flowchart LR
  app --> agents & approvals & link & insights & store
  jobs --> pulse & link & rag & store
  agents --> rag & guard
  link --> rag & guard
  insights --> guard
  approvals --> deliver[pulse/deliver]
  pulse --> guard
  rag --> guard
```

- `guard/` imports nothing from the project. Every function in it is plain code and runs without an LLM.
- `approvals/` is the only package that imports `pulse/deliver/`. `jobs/` must not import `approvals/` (rule 3).
- `app/` holds no business logic. A page calls a function and shows the result.
- Both programs use the existing LLM client. A wrapper around it logs each call (section 9).

### Reuse

| Source | What happens to it |
|---|---|
| `src/pulse/` (fetch, ingest, scrub, themes, classify, quotes, compose, validate) | Kept as it is |
| Pulse template and validators | One line added: "Repeated investor questions" |
| `src/pulse/web/queries.py` and `pulse_view.py` | Kept, with their tests, and called from Streamlit pages. The FastAPI app, its static files and their tests are retired |
| `src/pulse/stages/deliver.py` (publish and draft stages) | Left in place but never run from a job; the weekly job stops at `validate`, and the approval executor does the writing |
| `src/pulse/pipeline.py` | One change: its import of the MCP gateway moves inside the function that uses it, so jobs load no MCP code |
| `src/pulse/deliver/` MCP gateway | Kept; called only from `approvals/` |
| `gmail-gdocs-mcp` | One tool added: `gmail_create_draft`. `gmail_send_email` is never mapped |
| Nutrition bot `parse_documents.py` and `build_index.py` | Only these two scripts are copied to `scripts/rag/`; the bot's other scripts and all of its nutrition data stay in the reference repo. `rag/index.py` calls their parsing and chunking functions as they are, with three small changes made as settings or guards: the corpus folder and the 400-token chunk size come from the environment, tables are never split, and `chromadb` is imported only where it is used. Their embedding and ChromaDB step is not used: `rag/embed.py` embeds with the same Jina model through ONNX (fastembed) and writes vectors straight into `pipeline.db`, so the index and the questions use exactly the same model |
| Nutrition bot `lib/*.ts` (`scopeGuard`, `retriever`, `relevanceGate`, `promptBuilder`, `schema`, `groq`) | Translated to Python one-to-one in `rag/`, same names and thresholds, then extended |

## 5. Data

### Two files, two owners

| File | Writer | Reader | Holds |
|---|---|---|---|
| `pipeline.db` | Scheduled jobs | App | Reviews, classifications, taxonomy, theme counts, pulses, explainer drafts, question groups, sources, chunks with vectors |
| `app.db` | Streamlit app | Jobs | Questions, drafts, traces, explainers, decisions, actions, edits, comparisons, change log |

Both files also hold their writer's own `llm_calls` and `eval_runs`. The full table list is in the problem statement under *Data model*.

Each file has one writer, so two programs can never produce conflicting versions of the same file. This is why approval records for a pulse live in `app.db` even though the pulse itself lives in `pipeline.db`.

### Data that crosses between the files

Three flows cross the boundary. Each is a copy or a derived value, never a write into the other side's file.

| Flow | From | To | How |
|---|---|---|---|
| Questions into the pulse | `app.db` questions | `pipeline.db` question_groups | The weekly job reads the week's questions and stores the groups |
| Explainer drafts into the app | `pipeline.db` explainer_drafts | `app.db` explainers | The app copies new drafts on load, keyed by draft ID |
| Source changes onto explainers | `pipeline.db` sources | Shown in the app | Derived on read: an explainer needs review when a cited source changed after its approval. Not stored |

Two consequences follow from the single-writer rule:

- **Pulse status is derived.** The pulse row never changes after the job writes it. Its status (awaiting approval, approved, rejected) comes from `decisions` in `app.db`. When the app sees a newer pulse for a week, it marks the older pulse's pending actions as superseded.
- **The Draft explainer button writes to `app.db`.** It runs the explainer step inside the app and saves the result straight into `explainers`, with its origin recorded as the button.

Repeated questions for the week in progress are computed in the app, in memory, with the same grouping function the weekly job uses. Only the weekly job stores groups.

### Sync with the data repo

```mermaid
sequenceDiagram
  participant App as Streamlit app
  participant Repo as Data repo
  participant Job as Actions job
  App->>Repo: on start, download both files
  Note over App: every decision or new question
  App->>App: write app.db (one lock for all sessions)
  App->>Repo: push app.db (at once for decisions, else at most every 10 s)
  Job->>Repo: check out
  Job->>Job: run, write pipeline.db
  Job->>Repo: commit and push pipeline.db
  App->>Repo: every 10 min or on Refresh, compare SHA
  Repo-->>App: pipeline.db if changed
```

- Streamlit runs all browser sessions in one process. One process-wide lock guards every write to `app.db`, and one background pusher sends the file.
- Each push names the version of the file it expects to replace. A push that fails is retried after a pull. No merge is ever needed.
- While `app.db` has changes that are not yet pushed, the app shows a banner and blocks approval of external actions, so a finished action cannot be forgotten after a restart and run again.
- A downloaded file is checked for integrity and swapped in beside the old one in a single step. If the check fails, the previous copy is kept.
- The app checks the schema version of `pipeline.db` and shows "update needed" if a job has migrated it past what the app knows. Migrations only add; they never rename or drop.
- Schema changes go through numbered migrations in `store/`. Each program migrates only the file it owns.
- Vectors are float32 blobs. The app loads all chunk vectors into one numpy matrix and keeps it until `pipeline.db` changes.

## 6. Weekly loop

Two jobs drive it. The steps and limits are in the problem statement under *Weekly loop*.

```mermaid
flowchart LR
  subgraph Daily["Daily job, 06:47 IST"]
    F[Fetch newer reviews] --> S[Ingest and scrub] --> C[Classify]
  end
  subgraph Weekly["Weekly job, Monday 07:53 IST"]
    R[1 Rank themes] --> Q[2 Pick quotes] --> G[3 Pull repeated questions]
    G --> N[4 Name the confusion] --> P[5 Compose and validate pulse]
    P --> E[6 Write explainer] --> T[7 Store trend counts] --> W[8 Stop: awaiting approval]
  end
  C --> R
  AQ[(app.db questions)] --> G
  CH[(chunks)] --> E
```

| Step | Code or LLM | Notes |
|---|---|---|
| 1, 2 | Reused code | Quotes are verified word for word; injection-flagged reviews are never quoted |
| 3 | Code | Groups the week's questions by topic, fund and similarity |
| 4 | One LLM call | Returns the confusion, its theme, evidence review IDs and any matching group |
| 5 | LLM writes, code validates | Existing validators V1 to V7, plus the new line |
| 6 | LLM writes, code validates | Facts come from retrieval over the corpus, never from reviews |
| 7 | Code | One row per theme per week in `theme_weeks` |
| 8 | Code | The job ends. It creates no external action |

The job writes the pulse and explainer draft into `pipeline.db` and stops. Everything after that happens in the app, because the gate lives there.

Each job records its run and the last stage it reached. A job that fails part-way can be run again; classification resumes from its cache.

## 7. Response loop

One question becomes one draft. The pipeline runs in the app as soon as the question is submitted, and reports each stage to the screen.

```mermaid
flowchart TB
  IN[Ask box, CSV upload, test set] --> RED[1 Redact: code]
  RED --> HINT[Code hints: advice detector, fund names, topic keywords, injection detector]
  HINT -->|only an instruction, no question| INJ[Injection template, no model call]
  HINT --> ORC[2 Orchestrator: small model]
  ORC --> ROUTE{3 Route: code}
  ROUTE -->|advice, comparison, performance| REF[Refusal template]
  ROUTE -->|account_specific| LIM[Handover to the support agent]
  ROUTE -->|out_of_scope| FB[Fallback template]
  ROUTE -->|fact| CACHE{Answer cache hit?}
  CACHE -->|yes| DRAFT
  CACHE -->|no| CAN{Active explainer matches?}
  CAN -->|yes| DRF
  CAN -->|no| RET[4 Retrieve: up to 3 rounds]
  RET -->|3 misses| FB
  RET -->|chunks pass the gate| DRF[5 Drafter: large model]
  DRF --> REV[6 Reviewer: code checks, then a second model family]
  REV -->|fail once| DRF
  REV -->|fail twice| FB2[Fallback, flagged 'Could not verify']
  REV -->|pass| DRAFT[Draft in the queue, needs review]
  REF --> DRAFT
  LIM --> DRAFT
  FB --> DRAFT
  FB2 --> DRAFT
```

### Retrieval rounds

```mermaid
flowchart LR
  PLAN[Default plan: the fund's documents on the topic, then general ones, then the fund's scope] --> SEARCH[Search: cosine, filtered by source and fund, top 6]
  SEARCH --> GATE{Relevance gate}
  GATE -->|above high threshold| OK[Pass, no LLM call]
  GATE -->|grey band| SUF[Sufficiency check: small model]
  GATE -->|below low threshold| MISS
  SUF -->|enough| OK
  SUF -->|not enough| MISS[Miss]
  MISS -->|rounds left| REPLAN[Replan: small model picks another source, a rewritten query, or stop]
  REPLAN --> SEARCH
  MISS -->|3 rounds used| STOP[Fallback naming every document searched]
```

### The three agents

| Agent | Model | Input | Output | Runs |
|---|---|---|---|---|
| Orchestrator | `openai/gpt-oss-20b` | Redacted question, code hints | Intent, topic, fund, confidence, rephrased question | Every question |
| Agentic RAG | Code, plus `gpt-oss-20b` when unsure | Rephrased question, topic, fund | Up to 3 supporting chunks, or a miss with the documents searched | Fact route |
| Reviewer | Code, then `qwen/qwen3.8-27b` | The answer, its cited chunk and the fund that chunk's section is about | Pass, or a list of issues | Every drafted answer |

The drafter (`openai/gpt-oss-120b`) is a step, not an agent: it makes no decisions. It returns up to 3 sentences and one chunk ID as JSON, and code renders the reply, the source line and the footer.

### Pipeline state

- Each question has a status that follows the stages. A question that arrives when a model's daily limit is used up is stored as `waiting_for_budget` and processed after the reset.
- The pipeline's working state holds only redacted text. The raw question exists only in memory, in the request that received it.
- Every step appends one row to `traces`. The Queue screen builds its timeline from those rows.
- If the app restarts mid-question, the question is picked up again from its stored status on the next load.
- CSV uploads and the test-set loader feed the same pipeline one question at a time, paced by the existing rate limiter.
- Questions sent by an eval run are tagged. Tagged questions are left out of repeated-question groups, the pulse, the answer cache and the edit rate.

## 8. Approval gate

There are two kinds of decision, and they are stored separately.

- A **content decision** (on a reply draft, pulse or explainer) is a row in `decisions`.
- An **external action** (append to the Doc, create a Gmail draft) is a row in `actions`. It is created only when its content is approved, with its payload frozen at that moment.

```mermaid
stateDiagram-v2
  [*] --> pending: content approved, payload frozen
  pending --> approved: human approves this action
  pending --> rejected: human rejects
  pending --> superseded: content regenerated
  approved --> running: executor claims the action
  running --> done: MCP call succeeded, result stored
  running --> failed: MCP call failed for a definite reason, error stored
  running --> unknown: timeout or crash
  unknown --> done: human confirms the write happened
  unknown --> failed: human confirms it did not
  failed --> running: Retry, same payload, no new approval
  done --> [*]
  rejected --> [*]
  superseded --> [*]
```

### The executor

`approvals/` exposes one function that reaches MCP: it takes an action ID and nothing else.

1. It claims the action with a single conditional update: set `running` where the ID matches and the status is `approved` (or `failed`, for a retry). If no row changes, it stops.
2. It makes exactly one MCP call with the stored payload.
3. It stores the result (Doc URL or draft ID), or the error, or `unknown` if the call timed out, and writes the audit row.

The claim in step 1 is what makes "at most once" true even if two sessions click Approve together. A call that times out, or an action still `running` after a crash, becomes "outcome unknown". It is never retried automatically, because the write to Google may have happened. A human checks the Doc or the drafts folder, then marks it done or releases it for retry.

Approving one action runs only that action. The executor never looks up or runs a second one.

### What the gate never does

- It never sends mail. The MCP server's send tool is not mapped in the gateway.
- It never sends a reply to an investor. An approved reply is marked final and shown with a Copy button.
- It never runs from a job. Jobs cannot import it.

## 9. Guardrails and the LLM layer

### Where each guard sits

| Guard | Where it runs | Package |
|---|---|---|
| Redactor | First call at the Ask box, CSV upload and review ingest; on human edits and other staff-typed text before saving; also a logging filter | `guard/` (reuses the patterns in the existing `scrub.py`) |
| Advice detector | Before the orchestrator, as a hint; again on the route | `guard/` |
| Injection detector | On questions before the orchestrator; on reviews at ingest; on fetched pages; on staff-typed text that later reaches a prompt | `guard/` |
| Second injection check | On questions only, after the code detector: one call to a Groq prompt-guard model with its own daily quota. Either one can flag. If the model is unavailable, the code result stands | `agents/` |
| Domain allowlist | On every URL in a reply or explainer | `guard/` |
| Reply validator | After the drafter, and on every human edit before it is saved: sentence count, one URL, URL matches a supporting chunk, number grounding, advice wording | `guard/` |
| Explainer validator | After the explainer step: bullet count, two URLs, advice wording | `guard/` |
| Pulse validators | After compose | `pulse/` (existing V1 to V7) |
| LLM review | After the code checks pass | `agents/` |

Code checks run first because they are free and exact. The LLM reviewer only sees drafts that already pass them.

### One way to call a model

Every call goes through the existing client and a logging wrapper.

- The wrapper writes one row to `llm_calls`: time, stage, agent, model, tokens in and out, latency, outcome and cost.
- Each stage has its own model and settings in config. No stage can call a model that config does not name for it.
- Outputs are strict JSON, checked with a Pydantic schema, with one retry on invalid JSON.
- Prompts are files in `prompts/`, each with a version. The version is stored on every draft and eval run.
- The client has three providers behind one interface: a stub for tests; rehearsal responses, written by Claude for the exact prompt and stored by model and prompt hash; and live Groq. Live responses are recorded the same way, so an unchanged prompt replays for free.
- Live calls need the `LLM_LIVE` switch, which is off until day 1, and are drawn from a ledger in `config/groq_budget.yaml`. The app must go live and be submitted on one day's quota of 100 requests per model; the ledger gives each activity an allocation, keeps most of the quota for live questions, and the client refuses a call beyond an allocation.
- With `LLM_LIVE` off, a scheduled job runs its code stages and stops cleanly at its first LLM stage, unless a rehearsal response exists for that prompt.
- No test calls Groq.

### Budget guard

Groq's limits apply per model across the whole account, and both programs use the account. Each program logs its own calls in its own file, so the app adds the two logs to get the day's usage per model. The job's side can be up to 10 minutes old.

- At 80% of a model's daily limit, the Overview shows a warning.
- At 100%, or on a per-day rate-limit error from Groq, new questions wait as `waiting_for_budget`. No step is skipped to save calls.
- A per-minute rate-limit error is different: the call waits as the response says and retries inside the same request.
- On day 1 the ledger above is the limit. From then on the budget guard governs daily use, and eval runs take at most 80 requests per model a day.

## 10. The five pages

Each page reads through `store/` and calls one package for its actions. The pages and their tabs are listed in `app/frame.py`; `app/screens.py` draws a page's banner, title and tabs, then the chosen tab's module. `app/ui.py` and `app/pulse.css` hold the design system, and `app/shell.py` the search, tour and intro banners.

| Page: tab | Module | Main reads | Actions it can take |
|---|---|---|---|
| Overview | overview_page | Counts from both files, actions, eval runs | None; links and drill-downs only |
| Questions: Needs you, All questions | queue_page | questions, drafts, traces, llm_calls | Ask a question or upload a CSV; approve, edit or reject a draft; write an account reply |
| Weekly pulse: This week | pulse_page, link_panel | pulses, theme_weeks, reviews, question_groups | Approve or reject the pulse; start the weekly job; draft an explainer |
| Weekly pulse: Trends | trends_page | theme_weeks, comparisons, change_log | Run a comparison; add a change-log entry |
| Approvals: Actions | approvals_page | actions | Approve, reject or retry one external action |
| Approvals: Explainers | explainers_page | explainers, sources | Approve, reject, re-approve or retire an explainer |
| Behind the scenes: Sources | sources_page | sources, chunks, drafts, edits | None |
| Behind the scenes: Evaluations | evals_page | `evals/runs/`, judge_labels | Label outputs for judge calibration |
| Behind the scenes: Runs and cost | cost_page | runs, llm_calls from both files | None |
| Behind the scenes: Errors and health | health_page | runs, sources, actions, both files' sync state | Save changes now; write a storage test row |

The sidebar and header strip are built once in the entry point and shared by all pages. There is no sign-in: anyone with the link can open the app.

## 11. Scheduled jobs

| Job | Entry point in `jobs/` | Reads `app.db` for | Writes to `pipeline.db` |
|---|---|---|---|
| Daily reviews | daily | Nothing | reviews, classifications |
| Freshness | freshness | Nothing | sources, chunks |
| Weekly loop | weekly | The week's questions | theme_weeks, pulses, explainer_drafts, question_groups |
| Weekly evals | evals | Nothing | eval_runs |

Every job follows the same frame: check out the data repo, run, commit and push `pipeline.db`. Every job can also be started by hand. All four workflows share one concurrency group, so jobs run one at a time and never push `pipeline.db` over each other. Schedules and cron lines are in the problem statement under *Scheduled jobs*.

The index build is not a scheduled job. It runs once in Phase 2 with the copied scripts, and afterwards the freshness job re-chunks and re-embeds only the sources whose text changed.

## 12. Secrets and trust boundaries

| Secret | Used by | For |
|---|---|---|
| `GROQ_API_KEY` | App, jobs | LLM calls |
| `MCP_AUTH_TOKEN` | App only | The MCP server |
| `DATA_REPO_TOKEN` | App, jobs | Data-repo sync; starting jobs from the app. Not `GITHUB_TOKEN`: GitHub reserves that prefix |
| `DATA_REPO`, `LLM_LIVE` (Actions variables) | Jobs | Which data repo to check out; whether live Groq calls are allowed |
| `DATA_REPO`, `CODE_REPO`, `DOC_ID`, `DOC_TITLE`, `PULSE_RECIPIENT` | App | Data repo, the repo whose workflows Generate starts, and where an approved pulse goes |

`MCP_AUTH_TOKEN` is not given to GitHub Actions. This backs rule 3 at the level of credentials: even faulty job code has no way to reach Google.

The app is open to anyone with its link, so every visitor is trusted to approve, edit and reject. Two things limit the harm a stranger can do: the Groq ledger and budget guard cap how much quota questions can spend, and the approval executor only ever writes to the one configured Doc and creates Gmail drafts, never sends mail. Anyone can still approve a pending action; see EdgeCase UI-07.

Three kinds of text are untrusted: reviews, investor questions and fetched source pages. Reviews and questions pass the scrubber or redactor before storage; source pages are official published text and are not redacted. All three pass the injection detector and reach a model only inside JSON fields. Text typed by staff (edits, edit reasons, change-log entries) is treated the same way as questions.

## 13. Risks to settle during the build

| Risk | When it bites | Plan |
|---|---|---|
| The embedding model does not fit in Streamlit's memory | App start | Checked in Phase 0; pick a smaller model if it fails, and use the same one for index and questions |
| The app must go live on one day's Groq quota | Day 1 | No Groq call before day 1; Claude stands in for the models in rehearsal and judges the evals; the ledger caps each eval activity and keeps most of the quota for live questions (Evaluation.md) |
| The Groq models behave differently from Claude's rehearsal outputs | Day 1 | Smoke tests first, then a 25-row live validation with a small re-run allowance; anything larger is fixed on a later day's quota |
| GitHub delays or disables schedules | Weekly run | Every job has a manual trigger; the Runs and cost screen shows the last run |
| Render's free tier is asleep | First approved action | Up to about a minute; the existing 120-second timeout covers it; the app shows a spinner |
| Google refresh token expires after 7 days in Testing status | Demo Day | Publish the OAuth app, or re-run the server's auth beforehand |
| An MCP call times out, or the app crashes mid-call | Rare; more likely on a cold start | Shown as "outcome unknown"; a human checks the Doc or drafts folder, then marks it done or releases it for retry |
| Usage from the jobs is up to 10 minutes old in the app | Near a daily limit | The 80% warning leaves room; a rate-limit error from Groq also moves the question to `waiting_for_budget` |
| More than one person uses the app at once | Demo | One write lock serialises saves; each save takes a second or two |
| A source site blocks automated fetching | Index build, freshness job | Download once by hand and store with its URL and date; the source shows status "manual" and the freshness job skips it. A block page or near-empty page counts as a failed check, so it cannot replace good chunks |
