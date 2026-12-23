"""Weekly pulse > This week and Trends in the Pulse design: parts, links and every button (2026-12-23)."""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

import pytest
import stub_mcp
from streamlit.testing.v1 import AppTest
from test_app_screens import PULSE_ID, write_pulse

from app.pulse_page import report_parts, share_sentence, trend_word
from app.trends_page import STATUS_WORDS, trajectory_rows
from insights.compare import Comparison
from store.files import DbFile, Program, connect
from store.migrations import migrate

SCRIPT = """
import os, sys
from pathlib import Path
sys.path.insert(0, "src")
sys.path.insert(0, "tests")
from app import ui
from app.runtime import build_runtime
from app import pulse_page, trends_page
runtime = build_runtime(Path(os.environ["DATA_DIR"]), None)
if os.environ.get("TAB") == "trends":
    trends_page.show(runtime)
else:
    pulse_page.show(runtime, lambda name: os.environ.get(name))
"""
BODY = """# Groww Review Pulse — Week of 14 Dec 2026
120 reviews · 28 Sep – 20 Dec 2026 · Play Store + App Store · avg 4.4★

## Top themes
1. **KYC Verification** — 20% of reviews (↑3 pts this week). KYC stays pending for days.

## Action ideas
1. Show KYC progress in the app *(KYC Verification)*
"""


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setenv("DATA_DIR", str(data))
    monkeypatch.setenv("DOC_ID", "doc0")
    monkeypatch.setenv("PULSE_RECIPIENT", "me@example.com")
    monkeypatch.delenv("TAB", raising=False)
    monkeypatch.delenv("CODE_REPO", raising=False)
    monkeypatch.chdir(Path(__file__).resolve().parents[1])
    stub_mcp.STATE.reset()
    return data


def run(tab: str = "week") -> AppTest:
    os.environ["TAB"] = tab
    return AppTest.from_string(SCRIPT, default_timeout=60).run()


def words(app: AppTest) -> str:
    parts = [*app.markdown, *app.caption, *app.warning, *app.error, *app.success, *app.info]
    return " ".join(str(part.value) for part in parts) + " ".join(
        str(item.proto.body) for item in app.get("html")
    )


def app_rows(folder: Path, sql: str) -> list[tuple]:
    conn = sqlite3.connect(folder / "app.db")
    try:
        return conn.execute(sql).fetchall()
    finally:
        conn.close()


def test_the_body_gives_the_header_theme_summaries_and_action_ideas() -> None:
    parts = report_parts(BODY)
    assert parts.header.startswith("120 reviews · 28 Sep")
    assert parts.summaries == {"KYC Verification": "KYC stays pending for days."}
    assert parts.ideas == [("Show KYC progress in the app", "KYC Verification")]


def test_trend_words_follow_the_pulse_rule() -> None:
    assert trend_word({"trend_pts": 3, "trend_significant": False}) == "steady"
    assert trend_word({"trend_pts": 3, "trend_significant": True}) == "up"
    assert trend_word({"trend_pts": -2, "trend_significant": True}) == "down"
    assert trend_word({}) == ""


def test_the_chart_sentence_is_worked_out_in_code() -> None:
    rows = [{"week": "W50", "theme": "KYC", "share": 0.26}, {"week": "W51", "theme": "KYC", "share": 0.24}]
    assert share_sentence(rows, "KYC", "2026-W51") == (
        "In W51 alone, KYC was 24% of labelled reviews, down 2 points on W50."
    )
    assert share_sentence(rows[:1], "KYC", "2026-W51") == ""


def test_a_pending_pulse_offers_reject_and_approve_and_reject_records_it(folder: Path) -> None:
    write_pulse(folder)
    app = run()
    assert not app.exception
    labels = [button.label for button in app.button]
    assert "Approve pulse" in labels and "Reject" in labels and "Regenerate" not in labels
    assert "Regenerate is off" in words(app)
    app.button(key="pulse-reject").click().run()
    assert app_rows(folder, "SELECT decision FROM decisions") == [("rejected",)]
    assert "Pulse rejected" in words(app)
    assert "Approve pulse" not in [button.label for button in app.button]  # decided: no decision buttons


def test_approving_says_where_the_actions_wait(folder: Path) -> None:
    write_pulse(folder)
    app = run()
    app.button(key="pulse-approve").click().run()
    assert not app.exception and "wait for you in Approvals" in words(app)
    assert app_rows(folder, "SELECT kind, status FROM actions ORDER BY id") == [
        ("append_doc", "pending"),
        ("create_draft", "pending"),
    ]


def test_a_delivered_pulse_shows_where_it_went_without_the_recipient(folder: Path) -> None:
    write_pulse(folder)
    app = run()
    app.button(key="pulse-approve").click().run()
    conn = sqlite3.connect(folder / "app.db")
    conn.execute(
        "UPDATE actions SET status = 'done', ran_at = '2026-12-21T23:38:46+00:00', result = ? "
        "WHERE kind = 'append_doc'",
        (json.dumps({"url": "https://docs.google.com/document/d/doc0/edit"}),),
    )
    conn.execute("UPDATE actions SET status = 'done' WHERE kind = 'create_draft'")
    conn.commit()
    conn.close()
    shown = words(run())
    assert "Added to Google Doc" in shown and "docs.google.com/document/d/doc0" in shown
    assert "Gmail draft created" in shown and "me@example.com" not in shown


def test_regenerate_starts_the_weekly_job_for_the_week(folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    started = []
    monkeypatch.setenv("CODE_REPO", "owner/repo")
    monkeypatch.setenv("DATA_REPO_TOKEN", "token")
    monkeypatch.setattr("app.pulse_page.start_workflow", lambda *args: started.append(args))
    write_pulse(folder)
    app = run()
    app.button(key="pulse-regenerate").click().run()
    assert started == [("owner/repo", "token", "weekly.yml", {"week": "2026-W51"})]
    assert "The weekly job has started" in words(app)


def test_a_search_result_opens_its_week_and_theme_reviews(folder: Path) -> None:
    write_pulse(folder)
    os.environ["TAB"] = "week"
    app = AppTest.from_string(SCRIPT, default_timeout=60)
    app.session_state["open-week"] = "2026-W51"
    app.session_state["open-theme"] = "kyc"
    app.run()
    assert not app.exception
    assert app.selectbox[0].value == "2026-W51"
    assert app.button(key="view-reviews-kyc").label == "Hide reviews"  # its reviews are open


def test_view_reviews_opens_and_closes_inline(folder: Path) -> None:
    write_pulse(folder)
    app = run()
    app.button(key="view-reviews-kyc").click().run()
    assert app.button(key="view-reviews-kyc").label == "Hide reviews"
    assert "No reviews in KYC Verification" in words(app)  # the fixture has no reviews that week
    app.button(key="view-reviews-kyc").click().run()
    assert app.button(key="view-reviews-kyc").label == "View reviews"


def test_trends_rows_use_the_design_status_words() -> None:
    result = Comparison(
        "2026-12-21T10:00:00+00:00",
        ["2026-W50", "2026-W51"],
        {"2026-W50": {"kyc": {"share": 0.12}}, "2026-W51": {"kyc": {"share": 0.03}}},
        issues=[
            {
                "issue": "KYC stuck",
                "theme_id": "kyc",
                "status": "resolved",
                "reason": "Banner shipped.",
                "cited_reviews": {},
                "evidence": {},
                "low_volume": [],
            }
        ],  # fmt: skip
    )
    row = trajectory_rows(result, {"kyc": "KYC"})[0]
    assert row[1] == "12% → 3%" and row[2] == "-9 pts" and STATUS_WORDS["resolved"] in row[3]
    numbers_only = trajectory_rows(
        Comparison(result.created_at, result.periods, result.numbers), {"kyc": "KYC"}
    )
    assert numbers_only[0][0] == "KYC" and "not checked" in numbers_only[0][3]


def test_trends_shows_a_saved_comparison_and_adds_a_change(folder: Path) -> None:
    pipeline = connect(folder, DbFile.PIPELINE, Program.JOBS)
    migrate(pipeline, DbFile.PIPELINE, Program.JOBS)
    pipeline.close()
    app = run("trends")
    assert not app.exception and "No changes logged yet" in words(app)
    app.button(key="FormSubmitter:add-change-Add").click().run()
    assert "Write what changed" in words(app) and app_rows(folder, "SELECT * FROM change_log") == []
    app.text_input[0].input("Fee card launched. Call 9876543210")
    app.button(key="FormSubmitter:add-change-Add").click().run()
    saved = app_rows(folder, "SELECT title FROM change_log")
    assert len(saved) == 1 and "9876543210" not in saved[0][0]  # PII-11: redacted before saving
    assert "Change added to the log" in words(app)


def test_the_fixture_pulse_id_is_shared() -> None:
    assert PULSE_ID
