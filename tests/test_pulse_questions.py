"""The Questions page in the Pulse design: Needs you cards and the All questions list, map and aside.
All data here is synthetic; live model calls stay off."""

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest
from streamlit.testing.v1 import AppTest

from app import queue_page
from store.files import DbFile, Program, connect
from store.migrations import migrate

SCRIPT = """
import os, sys
from pathlib import Path
sys.path.insert(0, "src")
from app.runtime import build_runtime
from app import queue_page, ui
runtime = build_runtime(Path(os.environ["DATA_DIR"]), None)
if os.environ.get("TAB") == "all":
    queue_page.show_all(runtime)
else:
    queue_page.show_needs_you(runtime)
"""
URL = "https://www.hdfcfund.com/explore/mutual-funds/hdfc-small-cap-fund/direct"
NOW = datetime.now(UTC).isoformat(timespec="seconds")
TOPICS = {"rag": "exit_load", "refusal": "other", "handover": "sip_changes"}  # different topics never group


def vector(seed: int) -> bytes:
    values = np.ones(512, dtype=np.float32)
    values[seed] = 1.5  # nearly the same direction: these questions group together
    return (values / np.linalg.norm(values)).tobytes()


def seed_pipeline(folder: Path) -> None:
    conn = connect(folder, DbFile.PIPELINE, Program.JOBS)
    migrate(conn, DbFile.PIPELINE, Program.JOBS)
    conn.execute(
        "INSERT INTO sources (id, name, publisher, type, fund, topics, url, domain, status, last_checked, "
        "chunk_count) VALUES (3, 'HDFC Small Cap Fund (Direct)', 'HDFC AMC', 'scheme_page', "
        "'hdfc_small_cap', "
        "'[\"exit_load\"]', ?, 'www.hdfcfund.com', 'ok', '2026-12-20', 1)",
        (URL,),
    )
    conn.execute(
        "INSERT INTO chunks (id, source_id, position, section, text, token_count, fund, url, embedding) "
        "VALUES ('03-0011', 3, 0, 'Exit Load', 'An Exit Load of 1.00% is payable within 1 year.', 9, "
        "'hdfc_small_cap', ?, ?)",
        (URL, vector(0)),
    )
    conn.commit()
    conn.close()


def add_question(conn: sqlite3.Connection, case: tuple) -> None:
    question_id, text, intent, route, status = case
    week = queue_page.iso_week(datetime.now(UTC))
    conn.execute(
        "INSERT INTO questions (id, received_at, week, text, pii_types, intent, topic, fund, embedding, "
        "status, "
        "updated_at) VALUES (?, ?, ?, ?, '[]', ?, ?, 'hdfc_small_cap', ?, ?, ?)",
        (question_id, NOW, week, text, intent, TOPICS[route], vector(question_id), status, NOW),
    )
    body = f"The exit load is 1.00% within 1 year.\nSource: {URL}\nLast updated from sources: 2026-12-20"
    note = {
        "route": route,
        "retrieval_rounds": 1,
        "documents_searched": ["HDFC Small Cap Fund (Direct)"],
        "reviewer": "passed",
        "confidence": 0.95,
    }
    conn.execute(
        "INSERT INTO drafts (question_id, version, body, route, citation_url, footer_date, source_id, "
        "routing_note, status, created_at) VALUES (?, 1, ?, ?, ?, '2026-12-20', 3, ?, ?, ?)",
        (question_id, body, route, URL, json.dumps(note), status, NOW),
    )
    for step, agent, summary, tokens, latency in (
        ("classify", "orchestrator", "intent fact", 700, 300),
        ("retrieve", "rag", "round 1", 0, 0),
        ("draft", "drafter", "2 sentences citing 03-0011", 1200, 600),
        ("review", "reviewer", "passed", 360, 180),
    ):
        conn.execute(
            "INSERT INTO traces (question_id, step, agent, summary, tokens, latency_ms, at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (question_id, step, agent, summary, tokens, latency, NOW),
        )


def seed(folder: Path) -> None:
    seed_pipeline(folder)
    conn = connect(folder, DbFile.APP, Program.APP)
    migrate(conn, DbFile.APP, Program.APP)
    for number in range(1, 6):  # five people ask the same thing: it reaches Monday's pulse
        text = f"What is the exit load of HDFC Small Cap Fund? ({number})"
        add_question(conn, (number, text, "fact", "rag", "needs_review"))
    add_question(conn, (6, "Which HDFC fund should I buy?", "advice", "refusal", "approved"))
    add_question(
        conn, (7, "My SIP mandate is stuck, please check my account", "account", "handover", "needs_review")
    )
    conn.commit()
    conn.close()


def app(folder: Path, monkeypatch: pytest.MonkeyPatch, tab: str = "needs") -> AppTest:
    monkeypatch.setenv("DATA_DIR", str(folder))
    monkeypatch.setenv("TAB", tab)
    monkeypatch.delenv("LLM_LIVE", raising=False)
    test = AppTest.from_string(SCRIPT, default_timeout=120)
    test.run()
    assert not test.exception, test.exception
    return test


def draft_status(folder: Path, question_id: int) -> str:
    conn = sqlite3.connect(folder / "app.db")
    try:
        return conn.execute(
            "SELECT status FROM drafts WHERE question_id = ? ORDER BY version DESC LIMIT 1", (question_id,)
        ).fetchone()[0]
    finally:
        conn.close()


def button(test: AppTest, label: str, index: int = 0) -> object:
    return [item for item in test.button if item.label == label][index]


def test_needs_you_shows_every_draft_waiting_for_a_person(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed(tmp_path)
    test = app(tmp_path, monkeypatch)
    labels = [item.label for item in test.button]
    assert labels.count("Approve") == 5 and labels.count("Inspect") == 5  # the approved refusal is not here
    assert [item.label for item in test.text_area] == ["Write this one yourself"]  # the account question
    assert "View pulse" in labels  # five of the same question this week
    assert "Get draft" in labels and "Upload CSV" in labels


def test_a_trick_chip_fills_the_box_and_get_draft_stores_it_redacted_and_waiting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed(tmp_path)
    test = app(tmp_path, monkeypatch)
    button(test, "My PAN is ABCDE1234F, check my SIP").click().run()
    assert "ABCDE1234F" in test.text_input[0].value  # filled, not sent
    button(test, "Get draft").click().run()
    assert not test.exception
    assert test.text_input[0].value == ""  # PII-13: the box clears on submit
    conn = sqlite3.connect(tmp_path / "app.db")
    text, status = conn.execute("SELECT text, status FROM questions ORDER BY id DESC LIMIT 1").fetchone()
    assert "ABCDE1234F" not in text and status == "waiting_for_budget"


def test_approve_reject_edit_and_inspect_each_do_what_they_say(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed(tmp_path)
    test = app(tmp_path, monkeypatch)
    button(test, "Approve", 0).click().run()  # newest first: question 5
    assert draft_status(tmp_path, 5) == "approved"
    button(test, "Reject", 1).click().run()  # 0 is the account question's own form; 1 is question 4
    assert draft_status(tmp_path, 4) == "rejected" and draft_status(tmp_path, 7) == "needs_review"
    button(test, "Edit", 0).click().run()
    assert any(item.label == "Reason" for item in test.selectbox)
    button(test, "Inspect", 1).click().run()  # questions 3, 2, 1 are left: the second is 2
    assert test.session_state["q-inspect"] == 2


def test_an_account_reply_written_by_the_person_is_saved_and_approved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed(tmp_path)
    test = app(tmp_path, monkeypatch)
    test.text_area[0].input("Your mandate is active now and the next instalment will go through as planned.")
    button(test, "Approve reply").click().run()
    assert not test.exception
    assert draft_status(tmp_path, 7) == "approved"


def test_upload_csv_opens_the_uploader_inline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seed(tmp_path)
    test = app(tmp_path, monkeypatch)
    button(test, "Upload CSV").click().run()
    assert test.session_state["open-ask-csv"] is True


def test_all_questions_filters_by_category_chip_and_shows_the_map(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed(tmp_path)
    test = app(tmp_path, monkeypatch, "all")
    labels = [item.label for item in test.button]
    assert "**5** Fact" in labels and "**1** Advice refused" in labels and "**1** Account question" in labels
    button(test, "**1** Advice refused").click().run()
    assert test.session_state["q-filter-category"] == "Advice refused"
    assert any("1 of 7 questions shown" in item.value for item in test.get("html") if "shown" in item.value)
    button(test, "**1** Advice refused").click().run()  # pressed again: all categories
    assert test.session_state["q-filter-category"] == "all"
    test.get("button_group")[0].set_value("Asked 5+ times").run()
    assert any("5 of 7 questions shown" in item.value for item in test.get("html") if "shown" in item.value)
    test.get("button_group")[1].set_value("Map").run()
    assert not test.exception


def test_a_link_from_another_page_opens_that_question(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed(tmp_path)
    script = SCRIPT.replace(
        "if os.environ", "ui.go_after('questions', 'all', {ui.SELECTED_QUESTION: 6})\nif os.environ", 1
    )
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("TAB", "all")
    test = AppTest.from_string(script, default_timeout=120)
    test.run()
    assert not test.exception
    assert test.session_state["q-selected"] == 6
    assert any("Which HDFC fund should I buy?" in item.value for item in test.get("html"))


def test_the_category_names_and_steps_come_from_what_the_agents_recorded() -> None:
    assert queue_page.category_of("rag", "fact", {}) == "Fact"
    assert queue_page.category_of("refusal", "performance", {}) == "Returns refused"
    assert queue_page.category_of("fallback", "fact", {"out_of_scope": True}) == "Out of scope"
    assert queue_page.category_of(None, None, None) == "Waiting"
    steps = queue_page.step_rows(
        [
            {"agent": "orchestrator", "latency_ms": 300, "tokens": 700, "summary": "", "model": "m"},
            {"agent": "rag", "latency_ms": 0, "tokens": 0, "summary": "", "model": None},
            {"agent": "rag", "latency_ms": 0, "tokens": 0, "summary": "", "model": None},
            {"agent": "reviewer", "latency_ms": 180, "tokens": 360, "summary": "passed", "model": "m"},
        ]
    )
    assert [step["name"] for step in steps] == ["Router", "Search 1", "Search 2", "Checker"]
    assert queue_page.fund_words("hdfc_small_cap") == "HDFC Small Cap"
    assert queue_page.fund_words("hdfc_elss_tax_saver") == "HDFC ELSS Tax Saver"
