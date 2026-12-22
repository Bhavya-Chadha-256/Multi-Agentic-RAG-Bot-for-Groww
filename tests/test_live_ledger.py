"""Day 1 safety: the ledger counts live calls across eval rows, and a fixture week draws from live validation.

Each eval row runs in a fresh app.db. Without the shared record (LEDGER_SHARED_DB) the ledger would see 0
calls at the start of every row, and an allocation could be passed across rows.
"""

import sqlite3
from dataclasses import replace
from pathlib import Path

import pytest

from evalrun.cli import smoke_rows
from evalrun.response import copy_live
from pulse.llm.providers import AllocationUsed, Budget, Ledger
from store.files import DbFile, Program, connect
from store.migrations import migrate

MODEL = "openai/gpt-oss-120b"


def app_db(folder: Path) -> sqlite3.Connection:
    folder.mkdir(parents=True, exist_ok=True)
    conn = connect(folder, DbFile.APP, Program.APP)
    migrate(conn, DbFile.APP, Program.APP)
    return conn


def live_call(conn: sqlite3.Connection, day: str) -> None:
    conn.execute(
        "INSERT INTO llm_calls (called_at, day, activity, stage, model, prompt_hash, source, outcome, "
        "tokens_in, tokens_out, latency_ms) "
        "VALUES (?, ?, 'live_validation', 'draft', ?, 'h', 'live', 'ok', 1, 1, 1)",
        (day + "T00:00:00", day, MODEL),
    )


def test_calls_from_earlier_rows_count_toward_the_allocation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    shared = app_db(tmp_path / "shared")
    shared.close()
    monkeypatch.setenv("LEDGER_SHARED_DB", str(tmp_path / "shared" / "app.db"))
    budget = replace(Budget.load(), mode="day_one")  # the day 1 allocations, whatever mode is shipped
    allowed = budget.day_one["live_validation"][MODEL]
    for number in range(allowed):  # each earlier row ran in its own app.db, then handed its calls back
        row = app_db(tmp_path / f"row{number}")
        live_call(row, "2026-12-22")
        row.commit()
        row.execute("ATTACH ? AS shared", (str(tmp_path / "shared" / "app.db"),))
        copy_live(row)
        row.commit()
        row.close()
    fresh_row = app_db(tmp_path / "next")
    ledger = Ledger(budget, [fresh_row], today=lambda: "2026-12-22")
    assert ledger.used(MODEL, ["live_validation"]) == allowed
    with pytest.raises(AllocationUsed):
        ledger.check(MODEL, "live_validation")


def test_without_a_shared_record_nothing_extra_is_counted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("LEDGER_SHARED_DB", raising=False)
    ledger = Ledger(Budget.load(), [app_db(tmp_path)], today=lambda: "2026-12-22")
    assert ledger.used(MODEL) == 0


def test_day_one_is_25_rows_one_per_eval_with_one_fixture_week() -> None:
    rows = smoke_rows()
    assert len(rows) == 25 and len({row.eval for row in rows}) == 25
    assert len({row.user_input for row in rows if row.loop == "weekly"}) == 1


def test_the_weekly_job_names_its_activity() -> None:
    import inspect

    from jobs.weekly import run_weekly

    assert inspect.signature(run_weekly).parameters["activity_name"].default == "weekly_run"


def test_a_smoke_test_passes_only_when_each_model_answers_in_schema(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    import numpy as np
    from test_question_pipeline import ReviewOut, StubLLM, chunk_index, good_draft, route

    import evalrun.live_smoke as smoke

    vector = np.array([1, 0, 0, 0], dtype=np.float32)
    monkeypatch.setattr(smoke, "embed_query", lambda text: vector)
    env = SimpleNamespace(index=chunk_index(vector))
    answered = StubLLM(
        {
            "orchestrate": [route("fact")],
            "draft": [good_draft()],
            "review": [ReviewOut(passed=True, issues=[])],
        }
    )
    results = smoke.smoke_one(answered, env, "What is the exit load of HDFC Mid Cap Fund?", "hdfc_mid_cap")
    assert [item.passed for item in results] == [True, True, True]
    silent = StubLLM({"orchestrate": [route("fact")]})  # the drafter never answers: LiveCallsOff
    found = smoke.safely(
        lambda: smoke.smoke_one(silent, env, "What is the exit load of HDFC Mid Cap Fund?", "hdfc_mid_cap"),
        "q",
    )
    assert not all(item.passed for item in found)



def test_a_live_re_run_draws_from_the_reruns_allocation() -> None:
    from argparse import Namespace

    from evalrun.cli import eval_activity

    assert eval_activity(Namespace(mode="live", only="E07-01", only_failed=False)) == "reruns"
    assert eval_activity(Namespace(mode="live", only=None, only_failed=True)) == "reruns"
    assert eval_activity(Namespace(mode="live", only=None, only_failed=False)) == "live_validation"
    assert eval_activity(Namespace(mode="rehearsal", only="E07-01", only_failed=False)) == "live_validation"
