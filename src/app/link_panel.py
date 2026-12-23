"""The "Asked 5+ times" panel on Weekly pulse > This week (tasks 4.8, 4.9), in the Pulse design.

The chosen week's groups come from pipeline.db, where the weekly job stored them. The week in progress is
computed in memory with the same grouping function (Architecture "Data that crosses between the files").
A repeated question with no draft or active explainer shows a Draft explainer button, unless its questions
asked for advice (EdgeCase GRP-06). A second click shows the existing draft (EXP-10).
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from html import escape

import streamlit

from agents.records import iso_week
from agents.runtime import ACTIVITY, build_llm, embed_query
from app import ui
from app.data import app_conn, pipeline_conn
from app.queue_page import RuntimeStore
from app.runtime import Runtime
from app.sources_page import loaded_index
from link import explainers
from link.explainer import ExplainerInputs, button_spec, write_explainer
from link.groups import Group
from link.question_log import load_link_settings, repeated_for_week
from pulse.llm.providers import activity
from pulse.llm.schema import DailyBudgetExhausted
from rag.settings import load_rag_settings
from rag.sources import load_sources


def stored_groups(runtime: Runtime, week: str) -> list[Group]:
    conn = pipeline_conn(runtime.folder)
    if conn is None:
        return []
    try:
        rows = conn.execute(
            "SELECT topic, fund, label, question_ids FROM question_groups WHERE iso_week = ? "
            "ORDER BY size DESC",
            (week,),
        ).fetchall()
    except sqlite3.OperationalError:
        return []
    finally:
        conn.close()
    return [Group(row[0], row[1], row[2], tuple(json.loads(row[3]))) for row in rows]


def live_groups(runtime: Runtime) -> tuple[str, list[Group]]:
    week = iso_week(datetime.now(UTC))
    conn = app_conn(runtime.folder)
    try:
        return week, repeated_for_week(conn, week, load_link_settings())
    finally:
        conn.close()


def asked_for_advice(conn: sqlite3.Connection, group: Group) -> bool:
    marks = ", ".join("?" for _ in group.question_ids)
    query = (
        f"SELECT COUNT(*) FROM questions WHERE id IN ({marks}) "
        "AND intent IN ('advice', 'comparison', 'performance')"
    )
    return conn.execute(query, group.question_ids).fetchone()[0] > 0


def group_state(runtime: Runtime, group: Group) -> tuple[dict | None, bool]:
    """The draft or active explainer for the group, and whether its questions asked for advice."""
    conn = app_conn(runtime.folder)
    try:
        return explainers.existing_for(conn, group.topic, group.fund), asked_for_advice(conn, group)
    finally:
        conn.close()


def show_group(runtime: Runtime, week: str, group: Group, key: str) -> None:  # craftsman-ignore: WARN-PY001
    """One repeated question: how often it was asked, and its explainer or the button that drafts one."""
    existing, advice = group_state(runtime, group)
    fund = group.fund.replace("hdfc_", "").replace("_", " ")
    ui.html(
        f'<p class="pl-sub"><b>{escape(group.label)}</b> · {group.size} times</p>'
        f'<p class="pl-quiet">{escape(group.topic.replace("_", " "))} · {escape(fund)}</p>'
    )
    if existing:
        word = "live" if existing["status"] == "active" else existing["status"]
        ui.html(f'<p class="pl-sub">Explainer: {escape(existing["title"])} {ui.tag(word)}</p>')
        ui.link("Open in Approvals", "approvals", "explainers", key=f"open-{key}")
    elif advice:
        ui.quiet("Asked for advice: counted for product, with no explainer.")
    elif streamlit.button("Draft explainer", key=key):
        draft_explainer(runtime, week, group)


def explainer_inputs(runtime: Runtime) -> ExplainerInputs:
    conn = pipeline_conn(runtime.folder)
    try:
        hashes = dict(conn.execute("SELECT id, COALESCE(content_hash, '') FROM sources").fetchall())
    finally:
        conn.close()
    return ExplainerInputs(
        loaded_index(runtime.folder), embed_query, load_sources(), hashes, load_rag_settings().gate_low
    )


def draft_explainer(runtime: Runtime, week: str, group: Group) -> None:
    spec = button_spec(week, group.topic, group.fund, group.label)
    with streamlit.spinner("Writing the explainer from official sources"), activity(ACTIVITY):
        try:
            draft = write_explainer(build_llm(runtime.folder), explainer_inputs(runtime), spec)
        except DailyBudgetExhausted:
            streamlit.warning(
                "Live model calls are off or today's allocation is used, so no explainer was written."
            )
            return
    if draft is None:
        streamlit.info(
            "The official sources have no checked facts for this question, so no explainer was drafted."
        )
        return
    RuntimeStore(runtime).write(
        lambda conn: explainers.save_button_draft(conn, draft, embed_query(group.label))
    )
    ui.flash(
        "pulse",
        "Explainer drafted and queued in Approvals > Explainers. Once approved, it is reused whenever "
        "investors ask this question.",
    )
    streamlit.rerun()


def week_explainers(runtime: Runtime, week: str) -> list[dict]:
    """The explainers drafted for this week (shown under Recurring confusion)."""
    conn = app_conn(runtime.folder)
    try:
        return [row for row in explainers.list_explainers(conn, {}) if row["iso_week"] == week]
    except sqlite3.OperationalError:
        return []
    finally:
        conn.close()


def show(runtime: Runtime, week: str) -> None:
    """Asked 5+ times: the chosen week's stored groups, then the week in progress, computed live."""
    with ui.panel("pulse-asked"):
        ui.title(
            "Asked 5+ times", "Bridge to the support desk: a question asked this often gets an explainer."
        )
        groups = stored_groups(runtime, week)
        if not groups:
            ui.quiet(f"No question was asked 5 or more times in {week[-3:]}.")
        for number, group in enumerate(groups):
            show_group(runtime, week, group, f"draft-{week}-{number}")
        current, live = live_groups(runtime)
        if current == week:
            return
        ui.html(f'<p class="pl-sub" style="margin-top:12px"><b>This week so far ({current[-3:]})</b></p>')
        if not live:
            ui.quiet("No question has been asked 5 or more times yet this week.")
        for number, group in enumerate(live):
            show_group(runtime, current, group, f"draft-{current}-{number}")
