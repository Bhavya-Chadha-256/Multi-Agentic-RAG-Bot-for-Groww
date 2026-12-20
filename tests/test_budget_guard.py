"""The budget guard (task 5.1; EdgeCase LLM-02, LLM-04, LLM-10)."""

import sqlite3
from pathlib import Path

import pytest

from agents.usage import MAIN_MODEL, Usage, estimated_cost, usage_today
from pulse.llm.providers import AllocationUsed, Budget, Ledger
from store.files import DbFile, Program, connect
from store.migrations import migrate

DAY = "2026-12-22"


def log(conn: sqlite3.Connection, count: int, source: str = "live", model: str = MAIN_MODEL) -> None:
    conn.executemany(
        "INSERT INTO llm_calls (called_at, day, activity, stage, model, prompt_hash, source, outcome, "
        "tokens_in, tokens_out, latency_ms) "
        "VALUES (?, ?, 'live_questions', 'draft', ?, 'h', ?, 'ok', 100, 20, 900)",
        [(f"{DAY}T10:00:00", DAY, model, source)] * count,
    )
    conn.commit()


def app_db(tmp_path: Path) -> sqlite3.Connection:
    tmp_path.mkdir(parents=True, exist_ok=True)
    conn = connect(tmp_path, DbFile.APP, Program.APP)
    migrate(conn, DbFile.APP, Program.APP)
    return conn


@pytest.mark.parametrize("case", [(79, "ok"), (80, "warning"), (99, "warning"), (100, "full")])
def test_levels_at_79_80_and_100_percent(case: tuple[int, str]) -> None:
    requests, level = case
    assert Usage(MAIN_MODEL, requests, 100, 0, 200_000).level == level


def test_usage_sums_live_calls_from_both_files_and_ignores_replays(tmp_path: Path) -> None:
    app = app_db(tmp_path / "app")
    pipeline = app_db(tmp_path / "pipe")
    log(app, 50)
    log(pipeline, 30)
    log(app, 40, source="replay_live")
    main = next(
        item for item in usage_today([app, pipeline], (100, 200_000), DAY) if item.model == MAIN_MODEL
    )
    assert (main.requests, main.tokens, main.level) == (80, 80 * 120, "warning")


def test_llm_02_at_100_percent_the_ledger_refuses_the_next_call(tmp_path: Path) -> None:
    app = app_db(tmp_path)
    log(app, 100)
    budget = Budget("daily", 100, 80, frozenset({"eval_run"}), {})
    with pytest.raises(AllocationUsed):
        Ledger(budget, [app], today=lambda: DAY).check(MAIN_MODEL, "live_questions")


def test_the_estimate_uses_the_reference_price_and_unknown_models_cost_nothing() -> None:
    assert estimated_cost(MAIN_MODEL, 1_000_000, 0) == pytest.approx(0.15)
    assert estimated_cost("unknown/model", 1_000_000, 1_000_000) == 0.0
