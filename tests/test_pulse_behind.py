"""Behind the scenes > Sources, Runs and cost, and Errors and health, rebuilt to the Pulse design."""

import json
import re
from pathlib import Path

import numpy as np
import pytest
from streamlit.testing.v1 import AppTest

from app import cost_page, health_page
from pulse.store import Store
from store.files import DbFile, Program, connect
from store.migrations import migrate

SCRIPT = """
import os, sys
from pathlib import Path
sys.path.insert(0, "src")
from app.runtime import build_runtime
from app import cost_page, health_page, sources_page
runtime = build_runtime(Path(os.environ["DATA_DIR"]), None)
if os.environ.get("UNSYNCED"):
    class Pending:
        unsynced = True
        asked = []
        def request(self, urgent=False):
            Pending.asked.append(urgent)
            os.environ["SAVE_ASKED"] = "yes"
    runtime.pusher = Pending()
{"sources": sources_page.show, "runs": cost_page.show, "health": health_page.show}[os.environ["TAB"]](runtime)
"""


def html_text(app: AppTest) -> str:
    return " ".join(str(item.proto.body) for item in app.get("html"))


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    data = tmp_path / "data"
    data.mkdir()
    write_pipeline(data)
    write_app(data)
    monkeypatch.setenv("DATA_DIR", str(data))
    return data


def write_pipeline(data: Path) -> None:
    store = Store(data / DbFile.PIPELINE.value)  # the weekly pipeline's own tables, runs among them
    pipe = store.conn
    migrate(pipe, DbFile.PIPELINE, Program.JOBS)
    sources = [
        (6, "Factsheet (monthly, all schemes)", "HDFC AMC", "check_failed", 2, "HTTP 403"),
        (33, "Unit allocation", "Groww Help", "ok", 1, None),
        (40, "KYC guide", "AMFI (Mutual Funds Sahi Hai)", "missing", 0, None),
    ]
    for source_id, name, publisher, status, count, problem in sources:
        pipe.execute(
            "INSERT INTO sources (id, name, publisher, type, fund, topics, url, domain, status, "
            "last_checked, last_attempt, chunk_count, problem) "
            "VALUES (?, ?, ?, 'help', 'none', '[\"exit_load\"]', ?, 'groww.in', ?, "
            "'2026-12-20T10:00:00+00:00', '2026-12-23T07:50:00+00:00', ?, ?)",
            (source_id, name, publisher, f"https://groww.in/{source_id}", status, count, problem),
        )
    vector = (np.ones(512, dtype=np.float32) / np.sqrt(512)).tobytes()
    for chunk_id, source_id, section in (("06-0000", 6, "**Exit Load**<sup>#</sup>"), ("06-0001", 6, "NAV"),
                                         ("33-0000", 33, "Allotment")):  # fmt: skip
        pipe.execute(
            "INSERT INTO chunks (id, source_id, position, section, text, token_count, fund, url, embedding) "
            "VALUES (?, ?, 0, ?, 'Units are allotted at the applicable NAV.', 9, 'none', 'https://x', ?)",
            (chunk_id, source_id, section, vector),
        )
    pipe.execute(
        "INSERT INTO runs VALUES ('2026-W52-20261222T020000', '2026-W52', 'FAILED', ?, '{}', ?)",
        ("2026-12-22T02:00:00", json.dumps({"served_models": {}, "tokens_total": 0})),
    )
    pipe.commit()
    pipe.close()


def write_app(data: Path) -> None:
    app = connect(data, DbFile.APP, Program.APP)
    migrate(app, DbFile.APP, Program.APP)
    app.execute(
        "INSERT INTO questions (id, received_at, week, text, status, updated_at) VALUES (9, '2026-12-22', "
        "'2026-W52', 'What exit load applies to HDFC Small Cap?', 'approved', '2026-12-22')"
    )
    app.execute(
        "INSERT INTO drafts (question_id, version, body, route, source_id, status, created_at, decided_at) "
        "VALUES (9, 1, 'One per cent within a year.', 'rag', 6, 'approved', '2026-12-22T23:10:00', "
        "'2026-12-22T23:20:00+00:00')"
    )
    steps = (
        ("classify", "orchestrator", 700, 300),
        ("draft", "drafter", 2400, 900),
        ("review", "reviewer", 600, 200),
    )
    for step, agent, tokens, latency in steps:
        app.execute(
            "INSERT INTO traces (question_id, step, agent, summary, tokens, latency_ms, at) "
            "VALUES (9, ?, ?, 'ok', ?, ?, '2026-12-22T23:10:00+00:00')",
            (step, agent, tokens, latency),
        )
    app.execute(
        "INSERT INTO llm_calls (called_at, day, activity, stage, model, prompt_hash, source, outcome, "
        "tokens_in, tokens_out, latency_ms) VALUES ('2026-12-22T23:10:00', '2026-12-22', 'questions', "
        "'draft', 'openai/gpt-oss-120b', 'h', 'live', 'ok', 2000, 400, 900)"
    )
    app.commit()
    app.close()


def run(tab: str, monkeypatch: pytest.MonkeyPatch) -> AppTest:
    monkeypatch.setenv("TAB", tab)
    app = AppTest.from_string(SCRIPT, default_timeout=60).run()
    assert not app.exception, app.exception
    return app


def test_a_cron_reads_as_an_ist_schedule() -> None:
    assert cost_page.schedule_of("daily.yml").startswith("Daily ") and "IST" in cost_page.schedule_of(
        "daily.yml"
    )
    assert cost_page.schedule_of("weekly.yml").startswith("Mon ")
    assert cost_page.when("2026-12-23T07:19:02+00:00") == "23 Dec, 12:49"
    assert cost_page.when(None) == "never"


def test_sources_show_headline_tiles_and_the_chosen_source(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = run("sources", monkeypatch)
    text = html_text(app)
    assert "2 of 3 sources indexed" in text and "1 checks failed" in text
    assert "#40" in " ".join(str(item.value) for item in app.warning)  # waiting to be downloaded by hand
    tiles = {
        button.key: button.label for button in app.button if button.key and button.key.startswith("tile-")
    }
    assert "Failed" in tiles["tile-6"] and "Most cited" in tiles["tile-6"]
    assert "Factsheet" in text and "Last check: HTTP 403" in text  # the most cited source opens first
    assert any(label.startswith("Exit Load · ") for label in (str(item.label) for item in app.expander))
    app.button(key="tile-33").click().run()
    assert app.session_state["behind-source"] == 33 and "Unit allocation" in html_text(app)


def test_a_link_opens_its_source(folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TAB", "sources")
    app = AppTest.from_string(SCRIPT, default_timeout=60)
    app.session_state["open-source"] = 33
    app.run()
    assert app.session_state["behind-source"] == 33


def test_runs_and_cost_show_budgets_receipt_and_jobs_without_money(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = run("runs", monkeypatch)
    text = html_text(app)
    assert "Daily model budgets" in text and "Resets 05:30 IST" in text
    assert "3,700" in text and "Router" in text and "Checker" in text  # the latest answer's tokens per step
    assert "Daily reviews" in text and "Weekly pulse" in text and "Source freshness check" in text
    assert "Partial" in text  # a source check failed
    assert "$" not in text and "USD" not in text
    app.button[0].click().run()  # "Open this question" carries the question to Questions
    assert app.session_state["open-question"] == 9


def test_errors_and_health_lists_issues_and_opens_each_row(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = run("health", monkeypatch)
    text = html_text(app)
    assert re.search(r"\d+ issues · \d+ healthy", text)
    assert "Factsheet (monthly, all schemes): freshness check failed" in text
    assert "Job stopped before its first AI call" in text and "Data sync is not set up" in text
    rows = [button.key for button in app.button if button.key and button.key.startswith("row-health")]
    assert len(rows) >= 4
    for key in rows:
        app.button(key=key).click().run()
        assert not app.exception
    app.button(key="go-src-6").click().run()
    assert app.session_state["go-to"] == "behind" and app.session_state["open-source"] == 6
    assert app.session_state["tabs-behind"] == "sources"


def test_save_changes_pushes_now_when_changes_are_unsaved(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("UNSYNCED", "1")
    app = run("health", monkeypatch)
    assert "Some changes aren&#x27;t saved yet" in html_text(app) or "aren't saved yet" in html_text(app)
    app.button(key="health-save-changes").click().run()
    assert not app.exception
    assert "Saving app.db to the data repo now" in " ".join(str(item.value) for item in app.success)


def test_jobs_are_late_when_they_leave_no_result() -> None:
    class Bare:
        folder = Path("/nonexistent")

    assert health_page.job_rows(Bare()) == []  # no pipeline.db: nothing to judge yet
