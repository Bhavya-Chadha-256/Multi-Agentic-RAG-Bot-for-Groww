"""Overview screen (task 7.1; ProblemStatement "1. Overview").

Five cards (questions this week, drafts awaiting review, pending external actions, active explainers, repeated
questions this week), the latest pulse with its top 3 themes, and a "needs attention" list: changed or failing
sources, explainers needing review, budget warnings and failed jobs, each linked to its screen. Read-only.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import streamlit

from agents import queue
from app import cost_page
from app.data import app_conn, has_table, pipeline_conn, run_state
from app.frame import badge, current_week, page_title
from app.runtime import Runtime

ATTENTION_SOURCES = ("changed", "check_failed", "noisy", "removed")
FAILED_JOB_DAYS = 7


def scalar(
    conn: sqlite3.Connection | None, table: str, sql: str, args: tuple = ()
) -> int:  # craftsman-ignore: WARN-PY001
    """One count, or 0 when the database or table does not exist yet."""
    if conn is None or not has_table(conn, table):
        return 0
    return int(conn.execute(sql, args).fetchone()[0] or 0)


def rows(
    conn: sqlite3.Connection | None, table: str, sql: str, args: tuple = ()
) -> list[tuple]:  # craftsman-ignore: WARN-PY001
    if conn is None or not has_table(conn, table):
        return []
    return conn.execute(sql, args).fetchall()


def cards(app: sqlite3.Connection, pipe: sqlite3.Connection | None, week: str) -> dict[str, int]:
    return {
        "Questions this week": scalar(
            app, "questions", "SELECT COUNT(*) FROM questions WHERE week = ?", (week,)
        ),
        "Drafts waiting for review": scalar(
            app, "drafts", "SELECT COUNT(*) FROM drafts WHERE status = 'needs_review'"
        ),
        "Actions waiting for approval": scalar(
            app, "actions", "SELECT COUNT(*) FROM actions WHERE status IN ('pending', 'approved')"
        ),
        "Active explainers": scalar(
            app, "explainers", "SELECT COUNT(*) FROM explainers WHERE status = 'active'"
        ),
        "Repeated questions this week": scalar(
            pipe,
            "question_groups",
            "SELECT COUNT(*) FROM question_groups WHERE iso_week = ? AND size >= 2",
            (week,),
        ),
    }


def theme_names(raw: str | None) -> list[str]:
    """The top themes' names, whatever shape the pulse stored them in."""
    try:
        themes = json.loads(raw or "[]")
    except json.JSONDecodeError:
        return []
    names = [item.get("name") if isinstance(item, dict) else str(item) for item in themes]
    return [name for name in names if name][:3]


def latest_pulse(pipe: sqlite3.Connection | None) -> dict[str, Any] | None:
    found = rows(
        pipe,
        "pulses",
        "SELECT id, iso_week, passed, top_themes FROM pulses ORDER BY created_at DESC, id DESC LIMIT 1",
    )
    if not found:
        return None
    pulse_id, week, passed, top_themes = found[0]
    return {"id": str(pulse_id), "week": week, "passed": bool(passed), "themes": theme_names(top_themes)}


def pulse_status(app: sqlite3.Connection, pulse_id: str, passed: bool) -> str:
    """The latest decision on this pulse; otherwise pending (awaiting approval) or failed (its checks)."""
    decided = rows(
        app,
        "decisions",
        "SELECT decision FROM decisions WHERE item_type = 'pulse' AND item_id = ? ORDER BY id DESC LIMIT 1",
        (pulse_id,),
    )
    if decided:
        return decided[0][0]
    return "pending" if passed else "failed"


def attention(
    runtime: Runtime, app: sqlite3.Connection, pipe: sqlite3.Connection | None
) -> list[tuple[str, str]]:
    """(message, screen path) for everything a person should look at."""
    items: list[tuple[str, str]] = []
    marks = ", ".join("?" for _ in ATTENTION_SOURCES)
    for source_id, name, status in rows(
        pipe, "sources", f"SELECT id, name, status FROM sources WHERE status IN ({marks})", ATTENTION_SOURCES
    ):
        items.append((f"Source #{source_id} {name}: {status.replace('_', ' ')}", "sources"))
    if has_table(app, "drafts"):
        replies = queue.count_needs_you(app)
        if replies:
            items.append((f"{replies} account question(s) need your reply", "queue"))
    waiting = scalar(app, "explainers", "SELECT COUNT(*) FROM explainers WHERE status = 'needs_review'")
    if waiting:
        items.append((f"{waiting} explainer(s) need review: a source behind them changed", "explainers"))
    for usage in cost_page.usage_now(runtime.folder):
        if usage.level in ("warning", "full"):
            items.append(
                (f"{usage.model}: {usage.requests} of {usage.request_limit} requests used today", "runs")
            )
    since = (datetime.now(UTC) - timedelta(days=FAILED_JOB_DAYS)).isoformat()
    for run_id, created_at, summary in rows(
        pipe,
        "runs",
        "SELECT run_id, created_at, summary FROM runs WHERE status = 'FAILED' AND created_at >= ? "
        "ORDER BY created_at DESC",
        (since,),
    ):
        what = run_state("FAILED", summary).replace("FAILED", "failed")
        items.append((f"Job {run_id} {what} ({created_at[:16].replace('T', ' ')})", "runs"))
    return items


def with_connections(
    runtime: Runtime, show: Callable[[sqlite3.Connection, sqlite3.Connection | None], None]
) -> None:
    app, pipe = app_conn(runtime.folder), pipeline_conn(runtime.folder)
    try:
        show(app, pipe)
    finally:
        app.close()
        if pipe is not None:
            pipe.close()


def show(runtime: Runtime) -> None:
    page_title("Overview")
    week, _ = current_week()

    def body(app: sqlite3.Connection, pipe: sqlite3.Connection | None) -> None:
        for column, (label, value) in zip(streamlit.columns(5), cards(app, pipe, week).items(), strict=True):
            column.metric(label, value)
        streamlit.subheader("This week")
        pulse = latest_pulse(pipe)
        if pulse is None:
            streamlit.info("No pulse yet. The weekly job writes one every Monday.")
        else:
            status = pulse_status(app, pulse["id"], pulse["passed"])
            streamlit.markdown(f"Report for week **{pulse['week']}**: {badge(status)}")
            if pulse["themes"]:
                streamlit.markdown("Top themes: " + ", ".join(pulse["themes"]))
            streamlit.markdown("[Open the weekly pulse](/pulse)")
        streamlit.subheader("Needs attention")
        items = attention(runtime, app, pipe)
        if not items:
            streamlit.success("Nothing needs attention.")
        for message, path in items:
            streamlit.markdown(f"- {message} · [open](/{path})")

    with_connections(runtime, body)
