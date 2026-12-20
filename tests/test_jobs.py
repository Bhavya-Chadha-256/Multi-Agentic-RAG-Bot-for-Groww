"""The scheduled jobs (Implementation tasks 1.1, 1.3, 1.6, 1.7, 1.8; EdgeCase LLM-11, WKL-02)."""

import gzip
import json
import subprocess
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from factories import make_review
from fakes import FakeLLM
from test_confusion import pick
from test_pipeline_pulse import classify, drafter, pick_quote, seed

from jobs import common, labels, rehearsal, weekly
from jobs.daily import fetch_start
from pulse.config import Settings
from pulse.llm.providers import LiveCallsOff
from pulse.store import Store

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    return tmp_path / "data-repo"


def job_settings(tmp_settings: Settings, folder: Path) -> Settings:
    paths = tmp_settings.paths.model_copy(update={"db": folder / "pipeline.db"})
    return tmp_settings.model_copy(update={"paths": paths})


def snapshot(tmp_path: Path) -> Path:
    db = tmp_path / "snap.db"
    store = Store(db)
    store.upsert_reviews([make_review(review_id="old", posted_at=datetime(2026, 10, 18, tzinfo=UTC))])
    store.conn.close()
    path = tmp_path / "snap.db.gz"
    path.write_bytes(gzip.compress(db.read_bytes()))
    return path


def test_seed_creates_pipeline_db_once_and_migrates_it(
    tmp_path: Path, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:  # 1.1
    monkeypatch.setattr(common, "SNAPSHOT", snapshot(tmp_path))
    store = common.open_pipeline(folder)
    assert store.review_ids() == {"old"}
    tables = {row[0] for row in store.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"llm_calls", "llm_recordings", "llm_pending", "theme_weeks", "pulses", "label_sources"} <= tables
    store.upsert_reviews([make_review(review_id="new")])
    assert common.seed_pipeline(folder, snapshot(tmp_path)) is False
    assert common.open_pipeline(folder).review_ids() == {"old", "new"}


def test_the_committed_snapshot_seeds_a_real_database(folder: Path) -> None:
    store = common.open_pipeline(folder)
    assert len(store.review_ids()) > 10_000 and store.latest_taxonomy() is not None


def test_daily_fetch_starts_after_the_newest_review(tmp_settings: Settings, tmp_store: Store) -> None:
    now = datetime(2026, 12, 21, 1, 0, tzinfo=UTC)
    window_start = fetch_start(tmp_settings, tmp_store, now)
    assert window_start < now - timedelta(weeks=11)
    tmp_store.upsert_reviews([make_review(review_id="n", posted_at=datetime(2026, 12, 19, 9, tzinfo=UTC))])
    assert fetch_start(tmp_settings, tmp_store, now) == datetime(2026, 12, 19, 9, tzinfo=UTC)


def test_weekly_job_reaches_the_approval_gate_with_no_manual_step(
    tmp_settings: Settings, folder: Path
) -> None:
    settings = job_settings(tmp_settings, folder)
    seed(common.open_pipeline(folder))
    model = FakeLLM(
        {
            "classify": classify,
            "quotes": pick_quote,
            "compose": drafter(),
            "confusion": lambda request: pick(
                theme_id=json.loads(request.user)["themes"][0]["theme_id"], evidence=[1, 2]
            ),
        }
    )
    output = weekly.run_weekly(folder, settings=settings, model=model, today=date(2026, 10, 19))
    assert "VALIDATED" in output and "waits for approval" in output
    store = Store(folder / "pipeline.db")
    pulse = store.conn.execute("SELECT iso_week, passed, word_count, body, confusion FROM pulses").fetchone()
    assert pulse[0] == "2026-W42" and pulse[1] == 1 and pulse[2] <= 250
    assert pulse[3].endswith("## Repeated investor questions\nNone this week.\n")
    assert json.loads(pulse[4])["topic"] == "exit_load"
    weeks = store.conn.execute(
        "SELECT theme_id, count, share FROM theme_weeks WHERE iso_week = '2026-W42'"
    ).fetchall()
    assert {row[0] for row in weeks} == {"support", "charges", "bugs"} and sum(row[1] for row in weeks) > 0
    assert not (folder / "app.db").exists()


def test_weekly_job_with_live_off_stops_cleanly_and_saves_prompts(
    tmp_settings: Settings, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("LLM_LIVE", raising=False)
    settings = job_settings(tmp_settings, folder)
    seed(common.open_pipeline(folder))
    output = weekly.run_weekly(folder, settings=settings, today=date(2026, 10, 19))
    assert "Stopped before" in output and "LLM_LIVE is off" in output
    store = Store(folder / "pipeline.db")
    assert store.conn.execute("SELECT COUNT(*) FROM llm_pending").fetchone()[0] >= 1
    assert store.conn.execute("SELECT COUNT(*) FROM pulses").fetchone()[0] == 0
    assert store.conn.execute("SELECT COUNT(*) FROM llm_calls WHERE source = 'live'").fetchone()[0] == 0


def test_label_export_skips_labelled_and_gold_reviews_newest_first(
    tmp_settings: Settings, tmp_store: Store
) -> None:  # 1.3
    seed(tmp_store)
    rows = labels.export_unlabelled(
        tmp_settings, tmp_store, limit=5, now=datetime(2026, 10, 19, tzinfo=UTC), exclude={"r0000"}
    )
    assert len(rows) == 5 and "r0000" not in {row["review_id"] for row in rows}
    assert set(rows[0]) == {"review_id", "rating", "text"}


def test_label_import_rejects_unknown_ids_and_writes_nothing(tmp_store: Store) -> None:  # 1.3
    seed(tmp_store)
    common_migrate(tmp_store)
    bad = [
        json.dumps({"review_id": "nope", "theme_id": "support", "sentiment": "negative"}),
        json.dumps({"review_id": "r0001", "theme_id": "made_up", "sentiment": "negative"}),
    ]
    with pytest.raises(labels.LabelImportError, match="unknown review_id.*unknown theme_id"):
        labels.import_labels(tmp_store, bad)
    assert tmp_store.conn.execute("SELECT COUNT(*) FROM classifications").fetchone()[0] == 0


def test_label_import_tags_each_row_claude_build(tmp_store: Store) -> None:  # 1.3
    seed(tmp_store)
    common_migrate(tmp_store)
    good = [json.dumps({"review_id": "r0001", "theme_id": "support", "sentiment": "mixed"})]
    assert labels.import_labels(tmp_store, good) == 1
    assert tmp_store.conn.execute("SELECT labeler FROM label_sources").fetchall() == [("claude-build",)]


def test_rehearsal_export_and_import_round_trip(tmp_store: Store) -> None:
    common_migrate(tmp_store)
    from pulse.llm.providers import Budget, Ledger, ProviderClient

    client = ProviderClient(tmp_store.conn, Ledger(Budget.load(), [tmp_store.conn]), live=lambda: False)
    with pytest.raises(LiveCallsOff):
        client.create(
            model="openai/gpt-oss-20b", messages=[{"role": "user", "content": "q"}], response_format=None
        )
    [prompt] = rehearsal.pending_prompts(tmp_store.conn)
    assert prompt["request"]["messages"][0]["content"] == "q"
    answer = json.dumps({"prompt_hash": prompt["prompt_hash"], "content": '{"items": []}'})
    assert rehearsal.import_answers(tmp_store.conn, [answer]) == 1
    assert rehearsal.pending_prompts(tmp_store.conn) == []


def common_migrate(store: Store) -> None:
    from store.files import DbFile, Program
    from store.migrations import migrate

    migrate(store.conn, DbFile.PIPELINE, Program.JOBS)


@pytest.mark.parametrize(
    "module", ["jobs.daily", "jobs.weekly", "jobs.seed", "jobs.labels", "jobs.rehearsal"]
)
def test_jobs_load_no_mcp_code(module: str) -> None:  # rule 3
    forbidden = "('mcp.', 'pulse.deliver', 'approvals')"
    code = (
        f"import sys; sys.path.insert(0, 'src'); import {module}; "
        "from pulse.pipeline import run_pipeline; "
        f"bad = sorted(m for m in sys.modules if m == 'mcp' or m.startswith({forbidden})); "
        "print(','.join(bad))"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], cwd=REPO, capture_output=True, text=True, check=True
    )
    assert result.stdout.strip() == ""


def test_weekly_step_3_puts_a_question_asked_5_times_in_the_pulse(
    tmp_settings: Settings, folder: Path
) -> None:
    import numpy as np

    from store.files import DbFile, Program, connect
    from store.migrations import migrate

    settings = job_settings(tmp_settings, folder)
    seed(common.open_pipeline(folder))
    app = connect(folder, DbFile.APP, Program.APP)
    migrate(app, DbFile.APP, Program.APP)
    vector = np.ones(4, dtype=np.float32) / 2
    for number in range(5):
        app.execute(
            "INSERT INTO questions (received_at, week, text, status, intent, topic, fund, embedding, "
            "updated_at) VALUES ('2026-10-14', '2026-W42', ?, 'needs_review', 'fact', 'charges', 'none', ?, "
            "'2026-10-14')",
            (f"Are there charges for withdrawing? ({number})", vector.tobytes()),
        )
    app.execute(  # four of another question: not repeated (GRP-01)
        "INSERT INTO questions (received_at, week, text, status, intent, topic, fund, embedding, "
        "updated_at) VALUES ('2026-10-14', '2026-W42', 'Who is the fund manager?', 'needs_review', 'fact', "
        "'fund_manager', 'none', ?, '2026-10-14')",
        (vector.tobytes(),),
    )
    app.commit()
    app.close()
    model = FakeLLM(
        {
            "classify": classify,
            "quotes": pick_quote,
            "compose": drafter(),
            "confusion": lambda request: pick(
                theme_id=json.loads(request.user)["themes"][0]["theme_id"], evidence=[1, 2]
            ),
        }
    )
    output = weekly.run_weekly(folder, settings=settings, model=model, today=date(2026, 10, 19))
    store = Store(folder / "pipeline.db")
    body, passed, words, group_ids = store.conn.execute(
        "SELECT body, passed, word_count, repeated_group_ids FROM pulses"
    ).fetchone()
    assert passed == 1 and words <= 250, output
    assert (
        "Are there charges for withdrawing? (0)" in body
        and "5" in body.split("Repeated investor questions")[1]
    )
    assert json.loads(group_ids) == ["2026-W42-g01"]
    assert store.conn.execute("SELECT size FROM question_groups").fetchall() == [(5,)]
