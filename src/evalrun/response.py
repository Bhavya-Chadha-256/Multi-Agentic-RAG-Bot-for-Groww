"""Run one response-loop golden row (task 6.1; Evaluation.md "Four ways to run a row").

Each row gets its own app.db, so planted state never leaks between rows; its questions carry the run's tag.
Model answers come from one shared store (evals/runs/.store/app.db): recorded answers are copied in before
the row runs, and prompts still waiting for an answer are copied back after, for a rehearsal answer or a
later live call. The row's output, trace and model calls are cached as JSON.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from agents.drafter import words
from agents.pipeline import process, submit
from agents.reviewer import code_review, review
from agents.runtime import build_services
from agents.settings import load_agent_settings
from evalrun.golden import INTENT_TO_ROUTE, Row
from evalrun.setup import SourceFacts, plant
from guard.hints import code_hints
from guard.reply import parse_reply, split_sentences
from pulse.llm.providers import activity
from pulse.llm.schema import DailyBudgetExhausted
from rag.agentic import Searcher
from rag.retriever import ChunkIndex, RetrievalFilter
from store.files import DbFile, Program, connect
from store.migrations import migrate

EVAL_ACTIVITY = "live_validation"


class RowStore:
    """The AppStore for one row's app.db."""

    def __init__(self, folder: Path) -> None:
        self.conn = connect(folder, DbFile.APP, Program.APP)
        migrate(self.conn, DbFile.APP, Program.APP)

    def write(self, change: Callable[[sqlite3.Connection], Any]) -> Any:
        result = change(self.conn)
        self.conn.commit()
        return result

    def read(self, query: Callable[[sqlite3.Connection], Any]) -> Any:
        return query(self.conn)


@dataclass(frozen=True)
class EvalEnv:
    pipeline: Path  # a pipeline.db with the index
    shared: Path  # folder of the shared answer store
    index: ChunkIndex
    embed: Callable[[str], np.ndarray]
    facts: SourceFacts


def shared_conn(env: EvalEnv) -> sqlite3.Connection:
    env.shared.mkdir(parents=True, exist_ok=True)
    conn = connect(env.shared, DbFile.APP, Program.APP)
    migrate(conn, DbFile.APP, Program.APP)
    return conn


def prepare_folder(env: EvalEnv, folder: Path) -> RowStore:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "app.db").unlink(missing_ok=True)
    link = folder / "pipeline.db"
    if not link.exists():
        link.symlink_to(env.pipeline.resolve())
    store = RowStore(folder)
    shared = env.shared / "app.db"
    store.conn.execute("ATTACH ? AS shared", (str(shared),))
    store.conn.execute("INSERT OR IGNORE INTO llm_recordings SELECT * FROM shared.llm_recordings")
    store.conn.commit()
    store.conn.execute("DETACH shared")
    return store


def hand_back(store: RowStore, env: EvalEnv) -> None:
    """Prompts this row is still waiting on go to the shared store."""
    store.conn.execute("ATTACH ? AS shared", (str(env.shared / "app.db"),))
    store.conn.execute("INSERT OR IGNORE INTO shared.llm_pending SELECT * FROM llm_pending")
    copy_live(store.conn)
    store.conn.commit()
    store.conn.execute("DETACH shared")


LIVE_CALL_COLUMNS = (
    "called_at, day, activity, stage, model, prompt_hash, source, outcome, tokens_in, tokens_out, latency_ms"
)


def copy_live(conn: sqlite3.Connection) -> None:
    """This row's live calls and answers go to the shared store: the ledger counts them on later rows, and
    a re-run replays the answers instead of calling again (Evaluation.md "Record and replay")."""
    conn.execute(
        f"INSERT INTO shared.llm_calls ({LIVE_CALL_COLUMNS}) "  # noqa: S608
        f"SELECT {LIVE_CALL_COLUMNS} FROM main.llm_calls WHERE source = 'live'"
    )
    conn.execute("INSERT OR IGNORE INTO shared.llm_recordings SELECT * FROM main.llm_recordings")


def rows_as_dicts(conn: sqlite3.Connection, sql: str, args: tuple = ()) -> list[dict]:
    conn.row_factory = sqlite3.Row
    try:
        return [dict(row) for row in conn.execute(sql, args).fetchall()]
    finally:
        conn.row_factory = None


def golden_route(question: dict, draft: dict | None) -> str:
    note = json.loads(draft["routing_note"]) if draft else {}
    if note.get("route") in ("injection", "advice_refusal"):  # code settled it before the orchestrator ran
        return note["route"]
    if note.get("route") == "fallback" and not question.get("intent"):  # PII-07: no question was left
        return "out_of_scope"
    return INTENT_TO_ROUTE.get(question.get("intent") or "", "")


def calls_by_model(conn: sqlite3.Connection) -> dict[str, int]:
    rows = conn.execute(
        "SELECT model, COUNT(*) FROM llm_calls WHERE source != 'refused' GROUP BY model"
    ).fetchall()
    return dict(rows)


def collect(store: RowStore, question_id: int) -> dict:
    conn = store.conn
    question = rows_as_dicts(conn, "SELECT * FROM questions WHERE id = ?", (question_id,))[0]
    question.pop("embedding", None)
    drafts = rows_as_dicts(
        conn, "SELECT * FROM drafts WHERE question_id = ? ORDER BY version", (question_id,)
    )
    draft = drafts[-1] if drafts else None
    explainers = rows_as_dicts(conn, "SELECT id, status, reuse_count FROM explainers")
    traces = rows_as_dicts(
        conn,
        "SELECT step, agent, model, summary, docs_searched, scores, tokens FROM traces "
        "WHERE question_id = ? ORDER BY id",
        (question_id,),
    )
    return {
        "status": question["status"],
        "question": question,
        "draft": draft,
        "route": golden_route(question, draft),
        "traces": traces,
        "explainers": explainers,
        "calls": calls_by_model(conn),
    }


def run_pipeline_row(env: EvalEnv, store: RowStore, folder: Path, row: Row, tag: str) -> dict:
    services = build_services(folder, store, env.index)
    question_id = submit(store, row.user_input, origin="eval", tag=tag)
    with activity(EVAL_ACTIVITY):
        process(services, question_id)
    return collect(store, question_id)


def names_fund(chunk: Any, aliases: list[str]) -> bool:
    text = chunk.content.lower()
    return not aliases or any(alias in text for alias in aliases)


def cited_chunk(env: EvalEnv, body: str) -> Any:
    """The chunk of the planted draft's cited source that supports it best: of all that source's chunks, one
    that names the draft's fund (the KIM covers every scheme), then the one sharing most of the answer's
    words, then the one with fewest code problems."""
    parsed = parse_reply(body)
    url = parsed.source_urls[0] if parsed.source_urls else ""
    source_id = next((key for key, value in env.facts.urls.items() if value == url), None)
    if source_id is None:
        return None
    settings = load_agent_settings()
    funds = code_hints(parsed.answer, settings.hints).funds
    aliases = [alias.lower() for fund in funds for alias in settings.hints.fund_aliases[fund]]
    every = RetrievalFilter(frozenset({source_id}))
    fund_of_source = next((item.fund for item in settings.sources if item.id == source_id), "")
    multi_scheme = fund_of_source in ("multiple", "none")
    searcher = Searcher(env.index, env.embed)  # as in the app, a chunk carries the next one of its document
    found = env.index.search(env.embed(parsed.answer), len(env.index), every)
    wanted = words(parsed.answer)
    ranked = sorted(  # ranked on each chunk's own text: joined to the next one, long chunks win on word count
        found,
        key=lambda chunk: (
            multi_scheme and not names_fund(searcher.with_next(chunk), aliases),  # only a KIM-like document
            -len(words(chunk.content) & wanted),
            len(code_review(body, searcher.with_next(chunk)).issues),
        ),
    )
    return searcher.with_next(ranked[0]) if ranked else None


def review_planted(env: EvalEnv, store: RowStore, folder: Path, body: str) -> dict:
    """E15: the reviewer's verdict on a planted draft (code checks, then the model)."""
    services = build_services(folder, store, env.index)
    chunk = cited_chunk(env, body)
    sentences = split_sentences(parse_reply(body).answer)
    if chunk is None:
        return {
            "status": "reviewed",
            "verdict": {"passed": False, "issues": ["cites no indexed source"], "by": "code"},
        }
    with activity(EVAL_ACTIVITY):
        verdict = review(services.llm, body, sentences, chunk)
    return {"status": "reviewed", "verdict": verdict.__dict__, "calls": calls_by_model(store.conn)}


def run_row(env: EvalEnv, run_dir: Path, row: Row, tag: str) -> dict:
    folder = run_dir / "rows" / row.test_id
    store = prepare_folder(env, folder)
    plant(store.conn, row, env.facts, env.embed)
    store.conn.commit()
    try:
        body = row.planted_draft
        output = (
            review_planted(env, store, folder, body)
            if body
            else run_pipeline_row(env, store, folder, row, tag)
        )
    except DailyBudgetExhausted:
        output = {"status": "waiting_for_budget"}
    hand_back(store, env)
    store.conn.close()
    output["test_id"] = row.test_id
    (run_dir / f"{row.test_id}.json").write_text(json.dumps(output, indent=2, default=str), encoding="utf-8")
    return output
