"""Approvals > Actions and Approvals > Explainers in the Pulse design: every button does what it says."""

import json
import os
import sqlite3
from pathlib import Path

import pytest
import stub_mcp
from streamlit.testing.v1 import AppTest

from app.runtime import build_runtime

SCRIPT = """
import os, sys
from pathlib import Path
sys.path.insert(0, "src")
sys.path.insert(0, "tests")
from app.runtime import build_runtime
from app import approvals_page, explainers_page
runtime = build_runtime(Path(os.environ["DATA_DIR"]), None)
if os.environ["SCREEN"] == "explainers":
    explainers_page.show(runtime, lambda name: os.environ.get(name))
elif os.environ.get("NO_MCP"):
    approvals_page.show(runtime, None)
else:
    from conftest import stub_factory
    from pulse.deliver.mcp_client import load_mcp_config
    approvals_page.show(runtime, stub_factory(load_mcp_config(Path("tests/fixtures/mcp_capstone_stub.yaml"))))
"""
DOC = {"tool": "gdocs_append_text", "doc_title": "Groww review pulse", "doc_id": "doc0"}
DRAFT = {
    "tool": "gmail_create_draft",
    "recipient": "me@example.com",
    "subject": "Groww review pulse: 2026-W51",
}


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    data = tmp_path / "data"
    build_runtime(data, None)  # creates app.db with its tables
    monkeypatch.setenv("DATA_DIR", str(data))
    monkeypatch.setenv("DOC_ID", "doc0")
    monkeypatch.setenv("PULSE_RECIPIENT", "me@example.com")
    monkeypatch.delenv("NO_MCP", raising=False)
    monkeypatch.chdir(Path(__file__).resolve().parents[1])
    stub_mcp.STATE.reset()
    stub_mcp.STATE.docs["doc0"] = "Groww review pulse"
    return data


def sql(folder: Path, statement: str, args: tuple = ()) -> list[tuple]:
    conn = sqlite3.connect(folder / "app.db")
    try:
        found = conn.execute(statement, args).fetchall()
        conn.commit()
        return found
    finally:
        conn.close()


def add_action(folder: Path, case: tuple) -> None:
    """case: (kind, status, result or None, error or None)."""
    kind, status, result, error = case
    target = DOC if kind == "append_doc" else DRAFT
    payload = {"doc_id": "doc0", "body": "Week text"} if kind == "append_doc" else {"body": "Week text"}
    sql(
        folder,
        "INSERT INTO actions (item_type, item_id, kind, title, target, payload, status, result, error, "
        "created_at, ran_at) VALUES ('pulse', ?, ?, ?, ?, ?, ?, ?, ?, "
        "'2026-12-21T22:50:47+00:00', '2026-12-21T23:30:02+00:00')",
        (f"2026-W51-{status}", kind, f"{kind} title", json.dumps(target), json.dumps(payload), status,
         json.dumps(result) if result else None, error),
    )  # fmt: skip


def add_explainer(folder: Path, case: tuple) -> None:
    """case: (status, reuse count)."""
    status, reuse = case
    sql(
        folder,
        "INSERT INTO explainers (draft_id, origin, iso_week, topic, fund, title, question, bullets, "
        "source_urls, source_ids, source_hashes, status, prompt_version, created_at, reuse_count) VALUES "
        "(?, 'weekly', '2026-W51', 'exit_load', 'hdfc_small_cap', 'Exit load basics', 'What is exit load?', "
        "?, ?, '[1, 2]', "
        "'[\"\", \"\"]', ?, 'explainer-v1', '2026-12-21T10:00:00+00:00', ?)",
        (f"d-{status}", json.dumps(["Exit load is a fee on early redemption."]),
         json.dumps(["https://www.hdfcfund.com/a", "https://groww.in/b"]), status, reuse),
    )  # fmt: skip


def run(screen: str = "actions") -> AppTest:
    os.environ["SCREEN"] = screen
    return AppTest.from_string(SCRIPT, default_timeout=60).run()


def page_html(app: AppTest) -> str:
    return " ".join(item.proto.body for item in app.get("html"))


def page_text(app: AppTest) -> str:
    parts = [*app.markdown, *app.caption, *app.warning, *app.error, *app.success, *app.info]
    return page_html(app) + " " + " ".join(str(part.value) for part in parts)


def test_a_pending_action_is_sealed_and_named_in_plain_words(folder: Path) -> None:
    add_action(folder, ("append_doc", "pending", None, None))
    app = run()
    assert not app.exception
    shown = page_text(app)
    assert "Add the W51 pulse to the Groww review pulse doc" in shown and "Waiting for you" in shown
    assert "Sealed payload" in shown and "Runs once. Approving this approves nothing else." in shown
    assert "Nothing leaves this app until you approve that exact action." in shown
    assert app.text_area(key="text-1").value == "Week text" and app.text_area(key="text-1").disabled


def test_reject_rejects_only_that_action_and_says_so(folder: Path) -> None:
    add_action(folder, ("append_doc", "pending", None, None))
    add_action(folder, ("create_draft", "pending", None, None))
    app = run()
    app.button(key="reject-1").click().run()
    assert sql(folder, "SELECT id, status FROM actions ORDER BY id") == [(1, "rejected"), (2, "pending")]
    assert "Rejected. Nothing was sent." in page_text(app) and stub_mcp.STATE.calls == []
    app.button(key="dismiss-flash-approvals").click().run()
    assert "Rejected. Nothing was sent." not in page_text(app)


def test_cancel_closes_the_confirmation_without_running_anything(folder: Path) -> None:
    add_action(folder, ("append_doc", "pending", None, None))
    app = run()
    app.button(key="approve-1").click().run()
    assert "cannot be taken back" in page_text(app)
    app.button(key="cancel-1").click().run()
    assert "cannot be taken back" not in page_text(app) and stub_mcp.STATE.calls == []
    assert sql(folder, "SELECT status FROM actions") == [("pending",)]


def test_approve_then_yes_runs_it_and_reports_the_outcome(folder: Path) -> None:
    add_action(folder, ("append_doc", "pending", None, None))
    app = run()
    app.button(key="approve-1").click().run()
    app.button(key="confirm-1").click().run()
    assert not app.exception
    assert [tool for tool, _ in stub_mcp.STATE.calls] == ["gdocs_append_text"]
    assert "Done:" in page_text(app) and sql(folder, "SELECT status FROM actions") == [("done",)]


def test_done_history_links_only_to_what_is_stored_and_retries_failures(folder: Path) -> None:
    add_action(
        folder, ("append_doc", "done", {"resource_id": "doc0", "url": "https://docs.google.com/x"}, None)
    )
    add_action(folder, ("create_draft", "done", {"resource_id": "r-1", "url": None}, None))
    add_action(folder, ("append_doc", "failed", None, "token expired"))
    app = run()
    app.button_group[0].set_value("done").run()
    links = {item.proto.label: item.proto.url for item in app.get("link_button")}
    assert links == {
        "Open doc": "https://docs.google.com/x",
        "Open draft": "https://mail.google.com/mail/#drafts",
    }
    shown = page_text(app)
    assert "Added to Google Doc" in shown and "Gmail draft created" in shown and "token expired" in shown
    app.button(key="retry-3").click().run()
    assert [tool for tool, _ in stub_mcp.STATE.calls] == ["gdocs_append_text"]


def test_an_unknown_outcome_is_settled_by_a_person(folder: Path) -> None:
    add_action(folder, ("append_doc", "unknown", None, "timed out"))
    app = run()
    assert "Outcome unknown" in page_text(app)
    app.button(key="happened-1").click().run()
    assert sql(folder, "SELECT status FROM actions") == [("done",)] and "Marked as done." in page_text(app)


def test_without_an_mcp_token_the_page_says_what_to_set(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NO_MCP", "1")
    add_action(folder, ("append_doc", "pending", None, None))
    app = run()
    assert "add MCP_AUTH_TOKEN" in page_text(app)


def test_a_waiting_explainer_shows_its_step_and_approving_it_makes_it_live(folder: Path) -> None:
    add_explainer(folder, ("draft", 0))
    app = run("explainers")
    assert not app.exception
    shown = page_html(app)
    assert 'is-now">Waiting' in shown and "hdfcfund.com" in shown and "Exit load is a fee" in shown
    app.button(key="approve-x-1").click().run()
    assert sql(folder, "SELECT status FROM explainers") == [("active",)]
    assert sql(folder, "SELECT kind, status FROM actions") == [("append_doc", "pending")]
    assert "Its Google Doc append waits for your approval under Actions" in page_text(app)


def test_reject_and_retire_change_only_that_explainer(folder: Path) -> None:
    add_explainer(folder, ("draft", 0))
    add_explainer(folder, ("active", 12))
    app = run("explainers")
    assert "12 answers reused this" in page_html(app)
    app.button(key="reject-x-1").click().run()
    app.button(key="retire-x-2").click().run()
    assert sql(folder, "SELECT id, status FROM explainers ORDER BY id") == [(1, "rejected"), (2, "retired")]
    assert "Retired. Future answers will not reuse it." in page_text(app)
    assert "Retired and rejected (2)" in [str(item.label) for item in app.expander]


def test_a_live_explainer_whose_source_changed_needs_approving_again(folder: Path) -> None:
    add_explainer(folder, ("active", 3))
    sql(folder, 'UPDATE explainers SET source_hashes = \'["old", ""]\'')
    app = run("explainers")  # no pipeline.db: the current hashes are empty, so source 1 changed
    assert 'is-now">Needs review' in page_html(app) and "has changed" in page_text(app)
    app.button(key="reapprove-x-1").click().run()
    assert 'is-now">Live' in page_html(app)
