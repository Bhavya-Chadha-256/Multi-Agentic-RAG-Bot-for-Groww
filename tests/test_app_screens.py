"""Weekly pulse and Approvals screens (Implementation tasks 1.12 and 1.13; EdgeCase UI-04, APR-11)."""

import json
import sqlite3
from pathlib import Path

import pytest
import stub_mcp
from streamlit.testing.v1 import AppTest

from pulse.store import Store
from store.files import DbFile, Program
from store.migrations import migrate

PULSE_ID = "2026-W51-20261221T023000"
SCRIPT = """
import os, sys
from pathlib import Path
sys.path.insert(0, "src")
sys.path.insert(0, "tests")
from app.runtime import build_runtime
from app import approvals_page, pulse_page
runtime = build_runtime(Path(os.environ["DATA_DIR"]), None)
if os.environ.get("SCREEN") == "approvals":
    from conftest import stub_factory
    from pulse.deliver.mcp_client import load_mcp_config
    factory = stub_factory(load_mcp_config(Path("tests/fixtures/mcp_capstone_stub.yaml")))
    approvals_page.show(runtime, factory)
else:
    pulse_page.show(runtime, lambda name: os.environ.get(name))
"""


def write_pulse(folder: Path, passed: bool = True) -> None:
    store = Store(folder / DbFile.PIPELINE.value)
    migrate(store.conn, DbFile.PIPELINE, Program.JOBS)
    top = [
        {
            "theme_id": "kyc",
            "name": "KYC Verification",
            "count": 40,
            "share": 0.2,
            "mean_rating": 2.1,
            "trend_pts": 3,
        }
    ]
    quotes = [{"review_id": "r1", "text": "My KYC is still pending", "rating": 1, "month": "Dec 2026"}]
    validation = {"passed": passed, "issues": [] if passed else [{"code": "V5", "message": "too long"}]}
    store.conn.execute(
        "INSERT INTO pulses VALUES (?, '2026-W51', ?, '2026-12-21T02:40:00', 'Groww Review Pulse', ?, 120, "
        "?, ?, ?, ?, NULL, '[]')",
        (
            PULSE_ID,
            PULSE_ID,
            "# Groww Review Pulse\\n\\n## Top themes\\n1. KYC",
            int(passed),
            json.dumps(validation),
            json.dumps(top),
            json.dumps(quotes),
        ),
    )
    store.conn.commit()
    store.conn.close()


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setenv("DATA_DIR", str(data))
    monkeypatch.setenv("DOC_ID", "doc0")
    monkeypatch.setenv("PULSE_RECIPIENT", "me@example.com")
    monkeypatch.delenv("SCREEN", raising=False)
    monkeypatch.chdir(Path(__file__).resolve().parents[1])
    stub_mcp.STATE.reset()
    stub_mcp.STATE.docs["doc0"] = "Groww review pulse"
    return data


def app_rows(folder: Path, sql: str) -> list[tuple]:
    conn = sqlite3.connect(folder / "app.db")
    try:
        return conn.execute(sql).fetchall()
    finally:
        conn.close()


def run(screen: str = "pulse") -> AppTest:
    import os

    os.environ["SCREEN"] = screen
    return AppTest.from_string(SCRIPT, default_timeout=60).run()


def texts(app: AppTest) -> str:
    parts = [*app.title, *app.info, *app.markdown, *app.caption, *app.warning, *app.error, *app.success]
    return " ".join(str(part.value) for part in parts)


def pulse_words(app: AppTest) -> str:
    """The pulse page's text, including what it draws as HTML."""
    return texts(app) + " " + " ".join(str(element.proto.body) for element in app.get("html"))


def test_pulse_screen_shows_the_pulse_its_numbers_and_quotes(folder: Path) -> None:
    write_pulse(folder)
    app = run()
    assert not app.exception
    shown = pulse_words(app)
    assert "120 of 250 words" in shown and "KYC Verification" in shown and "40 reviews" in shown
    assert "My KYC is still pending" in shown and "r1" in shown and "Waiting for approval" in shown


def test_approving_the_pulse_creates_actions_and_no_mcp_call(folder: Path) -> None:
    write_pulse(folder)
    app = run()
    next(button for button in app.button if button.label == "Approve pulse").click().run()
    assert not app.exception
    kinds = app_rows(folder, "SELECT kind, status FROM actions ORDER BY id")
    assert kinds == [("append_doc", "pending"), ("create_draft", "pending")] and stub_mcp.STATE.calls == []


def test_a_failed_pulse_cannot_be_approved(folder: Path) -> None:
    write_pulse(folder, passed=False)
    app = run()
    assert next(button for button in app.button if button.label == "Approve pulse").disabled
    assert "failed validation" in pulse_words(app) and "V5: too long" in pulse_words(app)


def test_approve_needs_a_doc_id(folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DOC_ID")
    write_pulse(folder)
    app = run()
    assert next(button for button in app.button if button.label == "Approve pulse").disabled
    assert "Set DOC_ID" in texts(app)


def test_approvals_screen_runs_one_action_after_confirmation(folder: Path) -> None:
    write_pulse(folder)
    pulse = run()
    next(button for button in pulse.button if button.label == "Approve pulse").click().run()
    app = run("approvals")
    switch = next(group for group in app.get("button_group") if group.key == "tabs-approvals-view")
    assert "Pending 2" in switch.options
    sealed = " ".join(item.proto.body for item in app.get("html"))
    assert "gdocs_append_text" in sealed and "doc0" in sealed and "Sealed payload" in sealed
    app.button(key="approve-1").click().run()
    assert "cannot be taken back" in texts(app) and stub_mcp.STATE.calls == []
    app.button(key="confirm-1").click().run()
    assert not app.exception
    assert [tool for tool, _ in stub_mcp.STATE.calls] == ["gdocs_append_text"]
    assert app_rows(folder, "SELECT id, status FROM actions ORDER BY id") == [(1, "done"), (2, "pending")]


def test_approvals_screen_is_empty_before_any_pulse_is_approved(folder: Path) -> None:
    app = run("approvals")
    assert "No actions are waiting" in " ".join(item.proto.body for item in app.get("html"))


SOURCES_SCRIPT = """
import os, sys
from pathlib import Path
sys.path.insert(0, "src")
from app.runtime import build_runtime
from app import sources_page
sources_page.show(build_runtime(Path(os.environ["DATA_DIR"]), None))
"""


def test_sources_screen_lists_sources_and_flags_missing_ones(folder: Path) -> None:  # task 2.9
    import numpy as np

    store = Store(folder / DbFile.PIPELINE.value)
    migrate(store.conn, DbFile.PIPELINE, Program.JOBS)
    rows = [(33, "Unit allocation", "ok", 1), (1, "HDFC Large Cap Fund (Direct)", "missing", 0)]
    for source_id, name, status, count in rows:
        store.conn.execute(
            "INSERT INTO sources (id, name, publisher, type, fund, topics, url, domain, status, "
            "last_checked, chunk_count) VALUES (?, ?, 'Groww Help', 'help', 'none', '[\"orders\"]', ?, "
            "'groww.in', ?, '2026-12-20T10:00:00', ?)",
            (source_id, name, f"https://groww.in/{source_id}", status, count),
        )
    vector = np.ones(512, dtype=np.float32) / np.sqrt(512)
    store.conn.execute(
        "INSERT INTO chunks (id, source_id, position, section, text, token_count, fund, url, embedding) "
        "VALUES ('33-0000', 33, 0, 'Allotment', 'Units are allotted at the applicable NAV.', 9, 'none', "
        "'https://groww.in/33', ?)",
        (vector.tobytes(),),
    )
    store.conn.commit()
    store.conn.close()
    app = AppTest.from_string(SOURCES_SCRIPT, default_timeout=60).run()
    assert not app.exception
    shown = texts(app) + " ".join(str(item.proto.body) for item in app.get("html"))
    assert "1 of 2 sources indexed" in shown and "1 passages searchable" in shown and "#1" in shown
    assert "Allotment" in " ".join(str(expander.label) for expander in app.expander)


def test_sources_screen_before_the_index_is_built(folder: Path) -> None:
    app = AppTest.from_string(SOURCES_SCRIPT, default_timeout=60).run()
    assert "has not been built yet" in texts(app)
