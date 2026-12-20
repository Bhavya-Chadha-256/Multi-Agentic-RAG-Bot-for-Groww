# Reuse map

This maps each requirement in [ProblemStatement.md](../ProblemStatement.md) to the existing code that covers it, and marks it **keep** (use as it is), **change** (a small, named change to existing code) or **new** (nothing exists).

It was written from the repos' file lists, function signatures, config files and READMEs. No source file was read in full, and no test was run. Where a row says a function exists, its name and signature were seen; its behaviour was not verified.

The three repos, as cloned beside each other:

| Short name | Folder | What it is |
|---|---|---|
| Analyser | this repo (`src/pulse/`) | The weekly review pipeline, Python 3.12 |
| MCP server | `../gmail-gdocs-mcp` | TypeScript server for Google Docs and Gmail |
| Nutrition bot | `../reference/rag-nutrition` | The earlier RAG bot, TypeScript app plus Python index scripts |

## 1. Weekly loop

| Requirement | Existing code | Verdict | Note |
|---|---|---|---|
| Fetch Play Store and App Store reviews | `src/pulse/acquire/play_store.py` (`PlayStoreClient.fetch(since)`), `app_store_feed.py`, `raw_export.py`; CLI `pulse fetch play-store` | change | `since` is the start of the 12-week window. Make it the newest stored review (`Store.latest_posted_at()` exists) so older reviews are never fetched again |
| Ingest with field allowlists | `src/pulse/ingest/` (`file_import.py`, `mapping.py`, `normalize.py`), `config/mappings/` | keep | |
| Scrub personal data from reviews | `src/pulse/privacy/scrub.py` (`Scrubber.scrub`, `find_pii`) | keep | Has url, email, upi, pan, ifsc, aadhaar, phone, account. See section 5 for what questions need on top |
| Discover 3 to 5 themes, versioned taxonomy | `src/pulse/llm/discover.py`, `Store.save_taxonomy`, `latest_taxonomy` | keep | One taxonomy is stored in the snapshot |
| Classify with sentiment, cached, resumable | `src/pulse/llm/classify.py` (`classify_reviews`), `Store.save_classifications` | change | Runs on the single configured model. Needs a per-stage model so it can use gpt-oss-20b |
| Rank themes in code | `src/pulse/analysis/aggregate.py` (`aggregate`, `rank_top`, `trend_arrow`) | keep | |
| Quotes verified word for word | `src/pulse/llm/quotes.py` (`select_quotes`, `verify_quote`) | change | Add one filter: skip injection-flagged reviews in `candidate_pool` |
| Compose the pulse | `src/pulse/llm/compose.py` (`compose_pulse`), template `src/pulse/report/templates/pulse.md.j2` | change | Add the "Repeated investor questions" section to the template and its context |
| Validate the pulse (V1 to V7, 250 words) | `src/pulse/report/validate.py` (`validate`, `route`), `words.py` | change | Add a check for the new section; the word limit already covers it |
| Stage runner with resume and a per-week lock | `src/pulse/pipeline.py` (`run_pipeline`, `register_stage`, `run_lock`), `src/pulse/stages/` | change | New stages register the same way. See open question 3 about its MCP import |
| ISO weeks in IST | `src/pulse/timeutil.py` (`iso_week_of`, `window_for_week`, `resolve_window`) | keep | Reused for question weeks too |
| Name the recurring confusion (step 4) | None | new | |
| Pull repeated questions (step 3) | None | new | |
| Write the explainer (step 6) | None | new | |
| Store per-theme weekly counts (step 7) | `ThemeStats` in `aggregate.py` holds the numbers | new | A `theme_weeks` table and a writer are new; the numbers come from existing code |
| Scheduled jobs | No `.github/` folder exists | new | All four workflows are new |

## 2. Storage and data

| Requirement | Existing code | Verdict | Note |
|---|---|---|---|
| SQLite store for reviews, labels, taxonomy, runs | `src/pulse/store.py` (`Store`), tables `reviews`, `classifications`, `taxonomies`, `runs`, `deliveries`, `llm_usage` | keep | This becomes `pipeline.db` |
| Read-only opening | `Store.open_readonly(path)` | keep | Backs the one-writer rule on the app side |
| Seed data | `deploy/snapshot/pulse.db.gz` | keep | 12,978 reviews from 26 July to 18 October 2026; 800 classified; 1 taxonomy; 6 runs; no deliveries. `data/pulse.db` is git-ignored and is not in the clone |
| Label import with `labeler = claude-build` | `classifications` has columns `review_id, taxonomy_version, prompt_version, data` | new | The labeler tag goes inside the `data` JSON; the export and import commands are new |
| New pipeline tables | None | new | `theme_weeks`, `pulses`, `explainer_drafts`, `question_groups`, `sources`, `chunks` |
| `app.db` and all its tables | None | new | |
| Schema migrations | `store.py` uses `CREATE TABLE IF NOT EXISTS` | new | Numbered migrations are new; existing tables are left as they are |
| Sync with the data repo | None | new | |
| 26-week pruning | `retention.raw_days: 14` covers raw files only | new | |

## 3. LLM layer

| Requirement | Existing code | Verdict | Note |
|---|---|---|---|
| Groq client with strict JSON and one retry | `src/pulse/llm/client.py` (`GroqLLM.structured`, `build_params`, `parse_response`, `InvalidOutput`) | change | Wrap it for per-call logging, providers and the ledger. The class itself stays |
| Rate limiting and daily budget | `src/pulse/llm/ratelimit.py` (`RateLimiter`, `day_used_up`, `wait_after_429`), table `llm_usage` (day, model, tokens, requests) | keep | Already tells per-minute from per-day limits (`_daily_limit_reached`) |
| Configured limits | `config/pulse.yaml`: `llm.limits: {rpm: 30, tpm: 8000, rpd: 1000, tpd: 200000}` | change | The current Groq limits are 10 a minute and 100 a day. The config is wrong by a factor of 10 on requests a day |
| A different model per stage | `llm.model` is one model; `llm.stages` sets only effort and max tokens | change | Add a model per stage in `config/pulse.yaml` and `src/pulse/config.py` |
| Per-call log (`llm_calls`) | `UsageLedger` in `llm/schema.py` totals usage per run | new | The per-call table is new, beside `llm_usage` |
| Rehearsal and stub providers, `LLM_LIVE`, the ledger | `tests/fakes.py` holds test fakes | new | |
| "Review text is data" rule in prompts | Present in all five prompts in `src/pulse/llm/prompts/` | keep | New prompts carry the same sentence |
| Prompt versions | `classify.prompt_version()` | keep | The pattern is reused for new prompts |

## 4. Google delivery and the approval gate

| Requirement | Existing code | Verdict | Note |
|---|---|---|---|
| MCP gateway with a tool allowlist | `src/pulse/deliver/mcp_client.py` (`WorkspaceGateway`, `open_gateway`, `ForbiddenTool`), `config/mcp.yaml` | keep | Allowlist today: `append_doc`, `auth_status`. Timeout is 120 seconds |
| Append to the running Doc | `src/pulse/deliver/docs.py` (`append_pulse`), tool `gdocs_append_text` | keep | |
| Create a Gmail draft, client side | `src/pulse/deliver/gmail.py` (`create_draft`); `tests/fixtures/mcp_stub.yaml` already maps a `create_draft` operation | change | Add the `create_draft` operation to `config/mcp.yaml` once the server has the tool |
| Create a Gmail draft, server side | MCP server has `gmailSendEmail.ts`, `gdocsAppendText.ts`, `googleAuthStatus.ts`; scopes `gmail.send`, `documents` | change | Add a `gmail_create_draft` tool and the `gmail.compose` scope, then re-authorise |
| Never send mail | `gmail_send_email` is not in `config/mcp.yaml` | keep | |
| In-process MCP stub for tests | `tests/stub_mcp.py` (has `gdocs_append_text`, `create_gmail_draft`, `send_gmail_message`), fixtures in `tests/conftest.py` | keep | |
| Delivery inside the pipeline | `src/pulse/stages/deliver.py` (`publish_stage`, `draft_stage`) | change | These stages write to Google without an approval. The weekly job must stop before them; the approval executor replaces them |
| Decisions, actions, the executor, audit log | None | new | |

## 5. Guardrails

| Requirement | Existing code | Verdict | Note |
|---|---|---|---|
| Redact questions | `scrub.py` patterns | change | Missing for questions: OTP, card number, the catch-all for 8 or more digits, and separator removal between digits beyond spaces and hyphens. Add these in `guard/`, reusing the existing patterns |
| Placeholders | `scrub.py` writes lower case: `[pan]`, `[phone]` | keep | The brief shows upper case. See open question 2 |
| Advice detector | Nutrition bot `lib/scopeGuard.ts` (`isBlocked`, `checkPreRetrieval`, pattern lists) | new | Translate the structure; every pattern list is nutrition-specific and is replaced |
| Number and privacy checks on the pulse | `validate.py` `_numbers`, `_privacy` | keep | |
| Reply and explainer validators, sentence splitter, number grounding, domain allowlist | None | new | |
| Injection detector | None | new | |
| No Google client libraries | A test enforces it, per the analyser's `CLAUDE.md` | keep | |

## 6. RAG

| Requirement | Existing code | Verdict | Note |
|---|---|---|---|
| Parse PDF and HTML to Markdown | `scripts/rag/parse_documents.py` (uses `pymupdf4llm`, `BeautifulSoup`) | keep | |
| Chunk by heading, tables whole, local embeddings | `scripts/rag/build_index.py` (`MAX_CHUNK_SIZE = 800`, `tiktoken`, `SentenceTransformer("jinaai/jina-embeddings-v2-small-en")`) | change | Lower the chunk size to about 400. It writes to ChromaDB, not SQLite, and embeds with PyTorch |
| Vectors into SQLite | The bot's `migrate.py` (ChromaDB to SQLite) | new | Not copied: `rag/index.py` writes vectors straight into `pipeline.db` |
| Retrieve top 6 by cosine | `lib/retriever.ts` (`retrieveChunks`, k = 6, ONNX model `Xenova/jina-embeddings-v2-small-en`) | new | Translate to Python |
| Relevance gate | `lib/relevanceGate.ts` (`relevanceGate`, `buildCorpusMissResponse`, `getSearchedDocuments`) | new | Translate. Its default threshold is 0.75, not 0.45. See open question 1 |
| Prompt builder, schema, Groq call | `lib/promptBuilder.ts`, `lib/schema.ts`, `lib/groq.ts` (`callModel`) | new | Translate. The Groq call reuses the analyser's client instead of a second one |
| Pipeline glue | `lib/ragPipeline.ts` | new | Translate, then extend to rounds |
| Retrieval hit-rate eval | `eval/run_retrieval_eval.ts`, `eval/question-bank.json` | new | The pattern is reused; the questions are nutrition-specific |
| Agentic rounds, answer cache, explainer-first | None | new | |
| The 57-source corpus and its config | None | new | |

Only `parse_documents.py` and `build_index.py` are kept in `scripts/rag/`. The bot's other scripts (`migrate.py`, `embed_server.py`, `parse_saksham_data.py`, `generate_synthetic_corpus.py`, `seed_documents.py`, `download_corpus.py`, `generate_metadata.py`, `evaluate_chunking.py`, `verify_index.py`) were copied at setup and then removed in Phase 2: they are nutrition-specific and some carry its food data.

## 7. Interface

| Requirement | Existing code | Verdict | Note |
|---|---|---|---|
| Query logic for the pulse screen | `src/pulse/web/queries.py` (`load_dataset`, `summary`, `theme_breakdown`, `weekly_trend`, `review_page`) and `pulse_view.py` | keep | It is plain logic over `Store` with its own tests (`tests/test_web_queries.py`, `test_web_pulse.py`). Call it from Streamlit instead of porting it |
| FastAPI dashboard | `src/pulse/web/app.py`, `actions.py`, `jobs.py`, `state.py`, `snapshot.py`; static files in `web/`; `render.yaml`; `deployment.md` | change | Retire these and their tests (`test_web_api.py`, `test_web_static.py`, `test_web_deploy.py`) |
| Streamlit app, nine screens | None | new | |

## 8. Evaluations

| Requirement | Existing code | Verdict | Note |
|---|---|---|---|
| Run record and comparison | `src/pulse/evals/runner.py` (`EvalRun`, `compare`), CLI `pulse eval --compare` | keep | The pattern the new runner follows |
| Deterministic suite | `src/pulse/evals/suites/deterministic.py` | keep | Extended with the new code checks |
| Theme accuracy (E17) | `src/pulse/evals/suites/classification.py`, `gold.py`, `metrics.py` | keep | |
| Live pulse suite | `src/pulse/evals/suites/pulses.py` | keep | Costs about a day's tokens. Not to be run before day 1 |
| Red-team reviews | `evals/redteam/pii_reviews.csv` | keep | |
| Fixture weeks | `tests/fixtures/weeks/` (`burst`, `normal`, `thin`, `generate.py`) | keep | The generator is the pattern for the 8 eval weeks |
| Judge | `evals.judge_model: qwen/qwen3.8-27b` in config | change | The capstone judge is Claude; this setting is no longer used for scoring |
| Golden set, runner modes, public results page | `scripts/publish_eval_results.py` (written this week) | new | |

## 9. Corrections to the documents

Where the code differs from what the documents assumed, the code is right.

| The documents said | The code says | Fixed |
|---|---|---|
| `web/queries.py` | `src/pulse/web/queries.py`. `web/` holds only static files | Yes, in all five documents |
| Port the query logic to Streamlit | It is already plain logic with tests; import it | Yes |
| About 500 tests | Correct: 507 tests, from 424 test functions | Nothing to fix |
| `scripts/migrate.py` among the nutrition bot's scripts | `migrate.py` sits in that repo's root | Not needed; removed |
| The index scripts store vectors in SQLite | They write to ChromaDB; `migrate.py` then copies to SQLite | Noted here; see open question 4 |
| The relevance gate starts at 0.45 | The nutrition bot's architecture document says 0.45; its code, README and deployment use 0.75 | Open question 1 |
| The existing config's limits match Groq | The config allows 1,000 requests a day; Groq allows 100 | Change listed in section 3 |
| A separate package beside `pulse/` needs nothing else | `pyproject.toml` packages only `src/pulse`; each new package must be added there | Noted for Phase 0 |

## 10. Open questions

Each was settled on the recommended answer on 2026-12-20, and the five documents were updated to match. Question 4 was revisited in Phase 2; see its note.

1. **Which relevance threshold do we start from, 0.45 or 0.75?** The two numbers in the nutrition bot disagree. *Recommended:* start at 0.75, the value its working code used, with the low threshold at 0.45, and tune both on the golden set. The grey band between them is where the sufficiency check runs.

2. **Upper-case or lower-case placeholders?** The analyser writes `[pan]`; the brief shows `[PAN]`. *Recommended:* keep lower case everywhere. The 12,978 stored reviews and the existing tests already use it, and two styles in one system would break the sweep.

3. **May I change one import in `src/pulse/pipeline.py`?** It imports the MCP gateway at the top of the file, so any job that uses the pipeline also loads MCP code, and the "jobs import no MCP code" test would fail. *Recommended:* move that one import inside the function that uses it. It is a two-line change to working code, which the rules otherwise forbid.

4. **Does the index build keep ChromaDB as a middle step?** *Settled in Phase 2, changing the first answer:* no. The copied parsing and chunking functions are used as they are; their ChromaDB and PyTorch embedding step is replaced by the same Jina model through ONNX (fastembed), writing straight into `pipeline.db`. This makes the index and the questions use exactly the same model and avoids installing PyTorch and ChromaDB.

5. **How many reviews should I label?** The seed has 12,978 reviews and 800 labels, and it ends on 18 October; about two months of newer reviews must also be fetched. Labelling everything is well over a hundred batches of 100. *Recommended:* label only what the pulse needs: eligible reviews (8 words or more, English or Hinglish) inside the current 12-week window, newest first, and stop at 3,000. The trend comparison then covers the last three months only.

6. **Should the old delivery stages be deleted or left unused?** `publish_stage` and `draft_stage` write to Google with no approval. *Recommended:* leave the code and its tests, never run those stages from a job, and have the weekly job stop at `validate`. Deleting them would mean deleting passing tests.

7. **Which Render service does the MCP server use?** `config/mcp.yaml` points at `milestone-3-mcp-testing.onrender.com`. *Recommended:* keep that service and redeploy it with the new draft tool, unless you want a separate one for the capstone.
