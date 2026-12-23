"""Overview screen (task 7.1): cards, this week's pulse and the needs-attention list, all read-only."""

import sqlite3
from pathlib import Path

from app.overview_page import cards, latest_pulse, pulse_status, theme_names
from store.files import DbFile, Program, connect
from store.migrations import migrate


def app_db(tmp_path: Path) -> sqlite3.Connection:
    conn = connect(tmp_path, DbFile.APP, Program.APP)
    migrate(conn, DbFile.APP, Program.APP)
    return conn


def test_cards_count_this_weeks_questions_and_waiting_drafts(tmp_path: Path) -> None:
    conn = app_db(tmp_path)
    for question_id, week in ((1, "2026-W52"), (2, "2026-W52"), (3, "2026-W51")):
        conn.execute(
            "INSERT INTO questions (id, received_at, week, text, status, updated_at) "
            "VALUES (?, '2026-12-21', ?, 'q', 'needs_review', '2026-12-21')",
            (question_id, week),
        )
    conn.execute(
        "INSERT INTO drafts (question_id, version, body, route, status, created_at) "
        "VALUES (1, 1, 'b', 'rag', 'needs_review', '2026-12-21')"
    )
    found = cards(conn, None, "2026-W52")
    assert found["Questions this week"] == 2 and found["Drafts waiting for review"] == 1
    assert found["Repeated questions this week"] == 0  # no pipeline.db yet: 0, not an error


def test_no_pulse_yet_and_theme_names_from_any_shape() -> None:
    assert latest_pulse(None) is None
    assert theme_names('[{"name": "Login"}, {"name": "KYC"}, {"name": "SIP"}, {"name": "Other"}]') == [
        "Login",
        "KYC",
        "SIP",
    ]
    assert theme_names("not json") == []


def test_a_pulse_with_no_decision_is_pending_and_a_failed_one_says_so(tmp_path: Path) -> None:
    conn = app_db(tmp_path)
    assert pulse_status(conn, "7", passed=True) == "pending"
    assert pulse_status(conn, "7", passed=False) == "failed"


def test_a_run_stopped_by_the_switch_is_not_shown_as_a_fault() -> None:
    from app.data import run_state

    stopped = '{"served_models": {}, "tokens_total": 0}'
    assert run_state("FAILED", stopped) == "stopped before its first model call"
    assert run_state("FAILED", '{"served_models": {"x": 1}, "tokens_total": 500}') == "FAILED"
    assert run_state("VALIDATED", stopped) == "VALIDATED"
