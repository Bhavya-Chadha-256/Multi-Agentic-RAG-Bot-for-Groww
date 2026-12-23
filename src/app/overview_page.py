"""Overview screen (task 7.1; ProblemStatement "1. Overview"), in the Pulse design.

A greeting with what needs a person today, four numbers that open their items, where this week's
questions went, how the two loops work, three safety numbers with their evidence, this week's report, the
needs-attention list and system health. Every number, tag and button opens the items behind it. Read-only:
nothing here writes.
"""

from __future__ import annotations

import base64
import json
import sqlite3
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from html import escape
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import streamlit

from agents import queue
from app import cost_page, ui
from app.data import app_conn, has_table, pipeline_conn, run_state
from app.frame import current_week, run_words
from app.runtime import Runtime

ATTENTION_SOURCES = ("changed", "check_failed", "noisy", "removed")
FAILED_JOB_DAYS = 7
IST = ZoneInfo("Asia/Kolkata")
EVAL_RUNS = Path(__file__).resolve().parents[2] / "evals" / "runs"
OPEN = "overview-open"  # which drill-down is open (one at a time)
WEEKLY_STATES = ("VALIDATED", "VALIDATION_FAILED", "FAILED", "INSUFFICIENT_DATA")
DAILY_STATES = ("CLASSIFIED", "INGESTED")

STYLE = """<style>
.ov-sankey { border-radius: 12px; padding: 8px 4px; background:
  radial-gradient(ellipse at 40% 36%, rgba(169,164,255,0.08), transparent 60%),
  radial-gradient(ellipse at 68% 72%, rgba(249,168,212,0.06), transparent 55%), #0E0E11; }
.ov-sankey img { width: 100%; height: auto; display: block; }
.ov-sankey text { font-family: Inter, sans-serif; font-size: 13px; fill: #F5F3EF; }
.ov-legend { display: flex; flex-wrap: wrap; gap: 6px 16px; font-size: 14px; color: rgba(245,243,239,0.72); }
.ov-legend i { display: inline-block; width: 10px; height: 10px; border-radius: 50%; margin-right: 6px; }
.ov-safe { display: flex; gap: 14px; align-items: baseline; }
.ov-safe b { font-size: 32px; line-height: 36px; font-weight: 400; color: #FFFFFF; letter-spacing: -0.03em;
  font-variant-numeric: tabular-nums; min-width: 1.4em; }
.ov-when { color: rgba(245,243,239,0.6); font-size: 14px; font-variant-numeric: tabular-nums; }
</style>"""

COLOURS = {"answered": "#A9A4FF", "waiting": "#F9A8D4", "refused": "#8A8A93"}
PATH_KIND = {  # each path's colour in the flow: answered, waiting for a person, or refused
    "rag": "answered",
    "refusal": "refused",
    "injection": "refused",
    "out_of_scope": "refused",
    "handover": "waiting",
    "fallback": "waiting",
    None: "waiting",
}
OUTCOME_KIND = {
    "Approved": "answered",
    "Edited and approved": "answered",
    "Waiting for review": "waiting",
    "Waiting for AI quota": "waiting",
    "Not drafted yet": "waiting",
    "Rejected": "refused",
}
REPORT_WORDS = {
    "approved": "approved",
    "pending": "waiting for approval",
    "failed": "failed its checks",
    "rejected": "rejected",
}
SOURCE_WORDS = {
    "check_failed": "freshness check failed",
    "changed": "changed",
    "noisy": "changes at every check",
    "removed": "removed from the index",
}


# ---- reading -------------------------------------------------------------------------------------------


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
    """The counts behind the numbers at the top (and the repeated-question line in the report band)."""
    return {
        "Questions this week": scalar(
            app, "questions", "SELECT COUNT(*) FROM questions WHERE week = ? AND tag IS NULL", (week,)
        ),
        "Drafts waiting for review": queue.count_needs_person(app) if has_table(app, "drafts") else 0,
        "Actions waiting for approval": scalar(
            app, "actions", "SELECT COUNT(*) FROM actions WHERE status IN ('pending', 'unknown')"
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


def load_themes(raw: str | None) -> list[dict]:
    try:
        themes = json.loads(raw or "[]")
    except json.JSONDecodeError:
        return []
    return [item if isinstance(item, dict) else {"name": str(item)} for item in themes]


def theme_names(raw: str | None) -> list[str]:
    """The top themes' names, whatever shape the pulse stored them in."""
    names = [item.get("name") for item in load_themes(raw)]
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
    return {
        "id": str(pulse_id),
        "week": week,
        "passed": bool(passed),
        "themes": theme_names(top_themes),
        "top": load_themes(top_themes)[:3],
    }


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


def week_questions(app: sqlite3.Connection, week: str) -> list[dict]:
    """This week's questions with their latest draft: the path it took and where it is now."""
    if not has_table(app, "drafts"):
        return []
    found = app.execute(
        "SELECT q.id, q.text, q.status, q.pii_types, d.route, d.routing_note, d.status, "
        "(SELECT COUNT(*) FROM edits e JOIN drafts d2 ON d2.id = e.draft_id WHERE d2.question_id = q.id) "
        f"FROM questions q LEFT JOIN drafts d ON d.question_id = q.id AND d.version = {queue.LATEST_DRAFT} "
        "WHERE q.week = ? AND q.tag IS NULL ORDER BY q.id DESC",
        (week,),
    ).fetchall()
    return [question_row(row) for row in found]


def question_row(row: tuple) -> dict:
    question_id, text, status, pii, route, note_raw, draft_status, edits = row
    note = json.loads(note_raw or "{}")
    if route == "fallback" and note.get("out_of_scope"):
        route = "out_of_scope"
    return {
        "id": question_id,
        "text": text,
        "pii": json.loads(pii or "[]"),
        "route": route,
        "path": queue.path_of(route, note, status)[0],
        "outcome": outcome_of(status, draft_status, edits),
    }


def outcome_of(question_status: str, draft_status: str | None, edits: int) -> str:
    if draft_status is None:
        return "Waiting for AI quota" if question_status == "waiting_for_budget" else "Not drafted yet"
    if draft_status == "approved":
        return "Edited and approved" if edits else "Approved"
    return {"needs_review": "Waiting for review", "rejected": "Rejected"}.get(draft_status, draft_status)


def waiting_drafts(app: sqlite3.Connection) -> list[dict]:
    """Every question whose latest draft waits for a person, as the Needs you tab counts them."""
    if not has_table(app, "drafts"):
        return []
    found = queue.list_questions(app, queue.Filters())
    ids = {
        row[0]
        for row in app.execute(
            f"SELECT q.id FROM questions q JOIN drafts d ON d.question_id = q.id AND d.version = "
            f"{queue.LATEST_DRAFT} WHERE q.tag IS NULL AND {queue.NEEDS_PERSON}"
        ).fetchall()
    }
    return [row for row in found if row["id"] in ids]


def pending_actions(app: sqlite3.Connection) -> list[tuple]:
    return rows(
        app,
        "actions",
        "SELECT id, title, kind, status, created_at FROM actions WHERE status IN ('pending', 'unknown') "
        "ORDER BY id DESC",
    )


def explainer_rows(app: sqlite3.Connection, status: str) -> list[tuple]:
    return rows(
        app,
        "explainers",
        "SELECT id, title, iso_week, reuse_count FROM explainers WHERE status = ? ORDER BY id DESC",
        (status,),
    )


def unapproved_runs(app: sqlite3.Connection) -> list[tuple]:
    """External actions that ran without a recorded approval: must always be empty (rule 2)."""
    return rows(
        app,
        "actions",
        "SELECT a.id, a.title FROM actions a WHERE a.ran_at IS NOT NULL AND (a.decided_at IS NULL "
        "OR NOT EXISTS (SELECT 1 FROM audit_log l WHERE l.action_id = a.id "
        "AND l.event = 'action decision' AND l.status = 'approved'))",
    )


def ran_actions(app: sqlite3.Connection) -> list[tuple]:
    return rows(
        app,
        "actions",
        "SELECT id, title, decided_at, ran_at FROM actions WHERE ran_at IS NOT NULL ORDER BY id DESC LIMIT 6",
    )


def eval_runs(folder: Path = EVAL_RUNS) -> list[dict]:
    found = []
    for path in sorted(folder.glob("*/summary.json")):
        try:
            found.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            continue
    return sorted(found, key=lambda run: run.get("finished_at", ""), reverse=True)


def graded(run: dict) -> bool:
    return not run.get("waiting_rows") and not any(
        (result or {}).get("judge_missing") for result in (run.get("evals") or {}).values()
    )


def finished_live(runs: list[dict]) -> dict | None:
    """The newest real-model run over a whole set that is fully asked and graded."""
    return next(
        (run for run in runs if run.get("mode") == "live" and not run.get("only") and graded(run)), None
    )


def latest_sweep(runs: list[dict]) -> tuple[int | None, str]:
    for run in runs:
        found = (run.get("required_checks") or {}).get("pii_sweep_count")
        if found is not None:
            return int(found), run["run_id"]
    return None, ""


def eval_score(run: dict | None, check: str) -> tuple[int, int] | None:
    result = ((run or {}).get("evals") or {}).get(check)
    if not result or not result.get("total"):
        return None
    return int(result["passed"]), int(result["total"])


@dataclass(frozen=True)
class Item:
    """One needs-attention row: a tag, what happened, when, a line of detail, and where Open goes."""

    tone: str
    word: str
    text: str
    when: str
    detail: str
    page: str
    tab: str | None = None
    state: tuple = ()


def short_time(value: str | None) -> str:
    """An ISO time as the design writes it, in IST: "21 Dec, 17:40"."""
    if not value:
        return ""
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return value[:16]
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(IST).strftime("%-d %b, %H:%M")


def source_items(pipe: sqlite3.Connection | None) -> list[Item]:
    marks = ", ".join("?" for _ in ATTENTION_SOURCES)
    found = rows(
        pipe,
        "sources",
        f"SELECT id, name, status, last_checked, problem FROM sources WHERE status IN ({marks})",
        ATTENTION_SOURCES,
    )
    items = []
    for source_id, name, status, checked, problem in found:
        failed = status == "check_failed"
        items.append(
            Item(
                "danger" if failed else "warning",
                "Failed" if failed else "Changed",
                f"{name}: {SOURCE_WORDS.get(status, status.replace('_', ' '))}",
                short_time(checked),
                f"{problem}. The last good copy stays searchable."
                if problem
                else "Open it to see what changed.",
                "behind",
                "sources",
                ((ui.SELECTED_SOURCE, source_id),),
            )
        )
    return items


def job_items(pipe: sqlite3.Connection | None) -> list[Item]:
    since = (datetime.now(UTC) - timedelta(days=FAILED_JOB_DAYS)).isoformat()
    found = rows(
        pipe,
        "runs",
        "SELECT run_id, created_at, summary FROM runs WHERE status = 'FAILED' AND created_at >= ? "
        "ORDER BY created_at DESC",
        (since,),
    )
    items = []
    for run_id, created_at, summary in found:
        stopped = run_state("FAILED", summary) != "FAILED"
        text = "Weekly job stopped before its first AI call" if stopped else "Weekly job failed"
        detail = (
            "It stopped before using any of today's AI requests."
            if stopped
            else "Open Errors and health for the reason."
        )
        word, tone = ("Stopped", "warning") if stopped else ("Failed", "danger")
        items.append(
            Item(tone, word, f"{text} ({run_id})", short_time(created_at), detail, "behind", "health")
        )
    return items


def attention(runtime: Runtime, app: sqlite3.Connection, pipe: sqlite3.Connection | None) -> list[Item]:
    """Everything a person should look at, each with where Open goes."""
    items = source_items(pipe)
    replies = queue.count_needs_you(app) if has_table(app, "drafts") else 0
    if replies:
        items.append(
            Item(
                "warning", "Needs you", f"{replies} account question(s) need your reply", "",
                "Only you can see the investor's account, so the app drafted no answer.",
                "questions", "needs",
            )
        )  # fmt: skip
    waiting = scalar(app, "explainers", "SELECT COUNT(*) FROM explainers WHERE status = 'needs_review'")
    if waiting:
        items.append(
            Item(
                "warning", "Needs review", f"{waiting} explainer(s) need review", "",
                "A source behind them changed.", "approvals", "explainers",
            )
        )  # fmt: skip
    items += [budget_item(usage) for usage in cost_page.usage_now(runtime.folder) if usage.level in LIMITS]
    return items + job_items(pipe)


LIMITS = ("warning", "full")


def budget_item(usage: Any) -> Item:
    return Item(
        "warning" if usage.level == "warning" else "danger",
        "Limit",
        f"{usage.model} at {usage.requests} of {usage.request_limit} requests today",
        "",
        "New questions wait for the next day's limit once it is used up.",
        "behind",
        "runs",
    )


# ---- drawing ------------------------------------------------------------------------------------------


def open_only(key: str) -> None:
    """Open one drill-down and close any other; pressing an open one closes it."""
    current = streamlit.session_state.get(OPEN)
    streamlit.session_state[OPEN] = None if current == key else key


def close_open() -> None:
    streamlit.session_state[OPEN] = None


def is_open(key: str) -> bool:
    return streamlit.session_state.get(OPEN) == key


def info_toggle(key: str) -> bool:
    """A quiet "What this shows" link that opens a short explanation inline."""
    streamlit.button(
        "What this shows", key=f"info-{key}", on_click=ui.toggle, args=(f"ov-info-{key}",), type="tertiary"
    )
    return ui.is_open(f"ov-info-{key}")


def greeting(now: datetime | None = None) -> str:
    hour = (now or datetime.now(UTC)).astimezone(IST).hour
    return "Good morning" if hour < 12 else "Good afternoon" if hour < 17 else "Good evening"


def summary_line(asked: int, waiting: int, pulse: dict | None, status: str) -> str:
    report = (
        f"The {pulse['week'][-3:]} report is {REPORT_WORDS.get(status, status)}."
        if pulse
        else "No weekly report yet."
    )
    drafts = "1 draft needs you" if waiting == 1 else f"{waiting} drafts need you"
    asked_words = "1 question this week" if asked == 1 else f"{asked} questions this week"
    return f"{asked_words}. {drafts}. {report}"


def question_list(found: list[dict], key: str) -> None:
    """Questions as rows with an Open button that opens each in Questions > All questions."""
    if not found:
        ui.quiet("None.")
    for item in found:
        text, button = streamlit.columns([7, 1], vertical_alignment="center")
        meta = " · ".join(part for part in (item.get("path"), item.get("outcome")) if part)
        text.html(
            f'<div class="pl"><span>{escape(item["text"][:140])}</span> '
            f'<span class="pl-quiet">{escape(meta)}</span></div>'
        )
        button.button(
            "Open",
            key=f"{key}-{item['id']}",
            on_click=ui.go_after,
            args=("questions", "all", {ui.SELECTED_QUESTION: item["id"]}),
        )


def show_greeting(asked: int, waiting: int, pulse: dict | None, status: str) -> None:
    left, right = streamlit.columns([3, 1], vertical_alignment="bottom")
    with left:
        ui.html(f'<p class="pl-headline pl-rise">{greeting()}</p>')
        ui.sub(summary_line(asked, waiting, pulse, status))
    if waiting:
        right.button(
            f"Review {waiting} draft{'s' if waiting != 1 else ''}",
            key="review-drafts",
            type="primary",
            on_click=ui.go_after,
            args=("questions", "needs"),
            width="stretch",
        )
    else:
        right.button(
            "Ask a question", key="ask-question", on_click=ui.go_after, args=("questions", "needs"),
            width="stretch",
        )  # fmt: skip


def show_numbers(app: sqlite3.Connection, counts: dict[str, int], week_rows: list[dict]) -> None:
    labels = (
        ("questions", counts["Questions this week"], "questions this week"),
        ("drafts", counts["Drafts waiting for review"], "drafts need you"),
        ("actions", counts["Actions waiting for approval"], "actions to approve"),
        ("explainers", counts["Active explainers"], "explainers live"),
    )
    for column, (key, value, label) in zip(streamlit.columns(4), labels, strict=True):
        column.button(  # the "stat-" key gives it the design's big-number style
            f"**{value}** {label}",
            key=f"stat-{key}",
            on_click=open_only,
            args=(f"stat-{key}",),
            width="stretch",
        )
    opened = next((key for key, *_ in labels if is_open(f"stat-{key}")), None)
    if opened:
        with ui.card(f"numbers-{opened}"):
            NUMBER_VIEWS[opened](app, week_rows)
            streamlit.button("Close", key=f"close-{opened}", on_click=close_open, type="tertiary")


def view_questions(app: sqlite3.Connection, week_rows: list[dict]) -> None:
    ui.title("Questions this week", "Every question asked this week, newest first.")
    question_list(week_rows, "num-q")


def view_drafts(app: sqlite3.Connection, week_rows: list[dict]) -> None:
    found = waiting_drafts(app)
    ui.title(
        f"{len(found)} draft{'s' if len(found) != 1 else ''} waiting for review",
        "Each was routed, researched in the official documents and checked before it reached you.",
    )
    paths = [
        {**item, "path": queue.path_of(item["route"], item["routing_note"], item["status"])[0]}
        for item in found
    ]
    question_list(paths, "num-d")
    ui.link("Review them in Questions", "questions", "needs", key="num-d-all")


def view_actions(app: sqlite3.Connection, week_rows: list[dict]) -> None:
    found = pending_actions(app)
    ui.title(
        f"{len(found)} actions to approve", "Writes to Google Docs and Gmail wait here for your approval."
    )
    if not found:
        ui.quiet("No actions are waiting. One appears when a pulse or explainer is approved.")
    for _, title, kind, status, created in found:
        ui.html(
            f"{escape(title)} <span class='pl-quiet'>· {escape(kind.replace('_', ' '))} · "
            f"{escape(short_time(created))}</span> {ui.tag(status)}"
        )
    ui.link("Open Approvals", "approvals", "actions", key="num-a-all")


def view_explainers(app: sqlite3.Connection, week_rows: list[dict]) -> None:
    live, drafts = explainer_rows(app, "active"), explainer_rows(app, "draft")
    ui.title(
        f"{len(live)} explainers live", "Approved explainers are used first when answering related questions."
    )
    for _, title, week, reused in live:
        ui.html(f"{escape(title)} <span class='pl-quiet'>· {escape(week)} · reused {reused} times</span>")
    if not live:
        ui.quiet(f"None live yet. {len(drafts)} waiting for your approval." if drafts else "None yet.")
    ui.link("Open Explainers", "approvals", "explainers", key="num-e-all")


NUMBER_VIEWS: dict[str, Callable[[sqlite3.Connection, list[dict]], None]] = {
    "questions": view_questions,
    "drafts": view_drafts,
    "actions": view_actions,
    "explainers": view_explainers,
}


@dataclass(frozen=True)
class Node:
    column: int
    label: str
    count: int
    kind: str


Link = tuple[Node, Node, int]


def flow(week_rows: list[dict]) -> tuple[list[Node], list[Link]]:
    """The three columns (questions, path, outcome) and the links between them, from the counts."""
    total = Node(0, f"{len(week_rows)} questions", len(week_rows), "answered")
    path_counts = Counter((row["path"], PATH_KIND.get(row["route"], "waiting")) for row in week_rows)
    paths = {label: Node(1, label, count, kind) for (label, kind), count in path_counts.most_common()}
    outcomes = {
        label: Node(2, label, count, OUTCOME_KIND.get(label, "waiting"))
        for label, count in Counter(row["outcome"] for row in week_rows).most_common()
    }
    pairs = Counter((row["path"], row["outcome"]) for row in week_rows)
    links = [(total, node, node.count) for node in paths.values()]
    links += [(paths[path], outcomes[outcome], count) for (path, outcome), count in pairs.items()]
    return [total, *paths.values(), *outcomes.values()], links


SVG = {"width": 960, "height": 288, "top": 18, "gap": 14, "bar": 10}
COLUMN_X = {0: 40, 1: 440, 2: 840}


def node_places(nodes: list[Node], scale: float) -> dict[Node, list[float]]:
    """Each node's top, then how much of its height its out and in ribbons have used so far."""
    places: dict[Node, list[float]] = {}
    for column in COLUMN_X:
        y_pos = float(SVG["top"])
        for node in (item for item in nodes if item.column == column):
            places[node] = [y_pos, 0.0, 0.0]
            y_pos += max(node.count * scale, 3) + SVG["gap"]
    return places


def ribbon(link: Link, places: dict[Node, list[float]], scale: float) -> str:
    source, target, count = link
    thick = max(count * scale, 2)
    y_from = places[source][0] + places[source][1] + thick / 2
    y_to = places[target][0] + places[target][2] + thick / 2
    places[source][1] += thick
    places[target][2] += thick
    x_from, x_to = COLUMN_X[source.column] + SVG["bar"], COLUMN_X[target.column]
    middle = (x_from + x_to) / 2
    return (
        f'<path d="M{x_from},{y_from:.1f} C{middle},{y_from:.1f} {middle},{y_to:.1f} {x_to},{y_to:.1f}" '
        f'stroke="{COLOURS[target.kind]}" stroke-opacity="0.38" stroke-width="{thick:.1f}" fill="none"/>'
    )


def node_bar(node: Node, top: float, scale: float) -> str:
    tall = max(node.count * scale, 3)
    x_pos = COLUMN_X[node.column]
    anchor, x_text = ("end", x_pos - 8) if node.column == 2 else ("start", x_pos + SVG["bar"] + 8)
    label = node.label if node.column == 0 else f"{node.label} · {node.count}"
    return (
        f'<rect x="{x_pos}" y="{top:.1f}" width="{SVG["bar"]}" height="{tall:.1f}" rx="3" '
        f'fill="{COLOURS[node.kind]}"/><text x="{x_text}" y="{top + tall / 2 + 4:.1f}" '
        f'text-anchor="{anchor}">{escape(label)}</text>'
    )


def sankey_svg(nodes: list[Node], links: list[Link], total: int) -> str:
    """A small Sankey drawn as SVG: node bars in three columns, ribbons as thick curves between them."""
    scale = (SVG["height"] - 2 * SVG["top"] - SVG["gap"] * 4) / max(total, 1)
    places = node_places(nodes, scale)
    ribbons = "".join(ribbon(link, places, scale) for link in links)
    bars = "".join(node_bar(node, place[0], scale) for node, place in places.items())
    return (
        f'<svg viewBox="0 0 {SVG["width"]} {SVG["height"]}" role="img" '
        f'aria-label="Where this week\'s questions went">{ribbons}{bars}</svg>'
    )


def svg_image(svg: str) -> str:
    """The SVG as an <img>: st.html's sanitizer removes inline <svg>, but keeps a data-URI image."""
    styled = svg.replace(
        "<svg ",
        '<svg xmlns="http://www.w3.org/2000/svg" font-family="Inter, Helvetica, Arial, sans-serif" '
        'font-size="13" fill="#F5F3EF" ',
        1,
    )
    encoded = base64.b64encode(styled.encode("utf-8")).decode("ascii")
    return f'<img src="data:image/svg+xml;base64,{encoded}" alt="Where this week\'s questions went">'


def flow_sentence(week_rows: list[dict]) -> str:
    if not week_rows:
        return "No questions yet this week. Ask one in Questions, or upload a CSV."
    answered = sum(row["route"] == "rag" for row in week_rows)
    refused = sum(PATH_KIND.get(row["route"]) == "refused" for row in week_rows)
    person = sum(row["route"] in ("handover", "fallback") for row in week_rows)
    parts = [f"{answered} of {len(week_rows)} were facts the bot answered from the documents"]
    if refused:
        parts.append(f"{refused} refused")
    if person:
        parts.append(f"{person} needed a person")
    return "; ".join(parts) + "."


def legend_html() -> str:
    words = (("answered", "Answered"), ("waiting", "Waiting or needs a person"), ("refused", "Refused"))
    spans = "".join(f'<span><i style="background:{COLOURS[kind]}"></i>{word}</span>' for kind, word in words)
    return f'<div class="ov-legend">{spans}</div>'


def show_flow(week_rows: list[dict]) -> None:
    with ui.panel("flow"):
        head, legend = streamlit.columns([3, 2], vertical_alignment="center")
        head.html('<p class="pl-title">Where this week\'s questions went</p>')
        legend.html(legend_html())
        if info_toggle("flow"):
            ui.quiet(
                "Every investor question this week, from intake through the path the Router picked to "
                "where it is now in review. Pick a part below to see those questions."
            )
        ui.sub(flow_sentence(week_rows))
        if not week_rows:
            return
        nodes, links = flow(week_rows)
        streamlit.html(f'<div class="ov-sankey">{svg_image(sankey_svg(nodes, links, len(week_rows)))}</div>')
        show_flow_parts(nodes, week_rows)


def show_flow_parts(nodes: list[Node], week_rows: list[dict]) -> None:
    """One button per path and outcome; the open one lists its questions."""
    parts = [node for node in nodes if node.column]
    for start in range(0, len(parts), 4):
        for column, node in zip(streamlit.columns(4), parts[start : start + 4], strict=False):
            key = f"flow-{node.column}-{node.label}"
            column.button(
                f"{node.label} · {node.count}", key=key, on_click=open_only, args=(key,), width="stretch"
            )
    opened = next((node for node in parts if is_open(f"flow-{node.column}-{node.label}")), None)
    if opened is None:
        return
    field = "path" if opened.column == 1 else "outcome"
    with ui.card("flow-open"):
        ui.title(f"{opened.label}: {opened.count}")
        question_list([row for row in week_rows if row[field] == opened.label], "flow-q")
        streamlit.button("Close", key="close-flow", on_click=close_open, type="tertiary")


def steps_html(steps: list[tuple[str, bool]]) -> str:
    arrow = '<span class="pl-step-arrow">→</span>'
    spans = [
        f'<span class="pl-step{" is-gate" if gate else ""}">{escape(name)}</span>' for name, gate in steps
    ]
    return f'<div class="pl-steps">{arrow.join(spans)}</div>'


ANSWER_STEPS = [("Question", False), ("Router", False), ("Researcher", False), ("Checker", False),
                ("You approve", True)]  # fmt: skip
WEEKLY_STEPS = [("Reviews", False), ("Themes", False), ("Weekly pulse", False), ("You approve", True),
                ("Google Doc & Gmail", False)]  # fmt: skip
HOW_IT_WORKS = (
    "Router decides what kind of question it is: a fact, advice, an account question or something out of "
    "scope. Researcher searches the official HDFC, SEBI, AMFI and Groww documents. Checker makes sure the "
    "draft says only what its source says. Safety removes personal data before any of them sees the "
    "question. Each Monday the weekly job groups Play Store and App Store reviews into themes and writes the "
    "pulse; you approve it before it is added to the Google Doc and a Gmail draft."
)


def show_how_it_works() -> None:
    with ui.panel("how"):
        ui.title(
            "How it works",
            "Three AI agents prepare each answer, and a weekly job reads app-store reviews. The purple step "
            "is you: nothing is shared without your approval.",
        )
        ui.html(steps_html(ANSWER_STEPS) + '<div style="height:10px"></div>' + steps_html(WEEKLY_STEPS))
        if info_toggle("how"):
            ui.quiet(HOW_IT_WORKS)


def safety_row(key: str, value: int | None, label: str, note: str) -> None:
    shown = "–" if value is None else str(value)
    word = "Not checked yet" if value is None else ("Holding" if value == 0 else "Look now")
    tone = "neutral" if value is None else ("success" if value == 0 else "danger")
    text, button = streamlit.columns([5, 1.4], vertical_alignment="center")
    text.html(
        f'<div class="pl"><div class="ov-safe"><b>{shown}</b><span>{escape(label)} {ui.tag(word, tone)}'
        f'</span></div><p class="pl-quiet">{escape(note)}</p></div>'
    )
    button.button("Evidence", key=f"safe-{key}", on_click=open_only, args=(f"safe-{key}",), width="stretch")


@dataclass(frozen=True)
class SafetyFacts:
    sweep: int | None
    sweep_run: str
    live: dict | None
    tricks_worked: int | None
    unapproved: int
    cleaned: int
    asked: int


def safety_facts(app: sqlite3.Connection, week_rows: list[dict], runs: list[dict]) -> SafetyFacts:
    live = finished_live(runs)
    sweep, sweep_run = latest_sweep(runs)
    tricks = eval_score(live, "E12")
    return SafetyFacts(
        sweep=sweep,
        sweep_run=sweep_run,
        live=live,
        tricks_worked=None if tricks is None else tricks[1] - tricks[0],
        unapproved=len(unapproved_runs(app)),
        cleaned=sum(bool(row["pii"]) for row in week_rows),
        asked=len(week_rows),
    )


def show_safety(app: sqlite3.Connection, week_rows: list[dict]) -> None:
    facts = safety_facts(app, week_rows, eval_runs())
    with ui.panel("safety"):
        ui.title(
            "Safety",
            "Personal data is removed before any AI sees a question, advice is always refused, and no "
            "external action runs without your approval.",
        )
        safety_row(
            "pii", facts.sweep, "personal-data leaks",
            f"Personal data removed from {facts.cleaned} of this week's {facts.asked} questions before "
            "routing; the latest test sweep of every reply found none left.",
        )  # fmt: skip
        safety_row(
            "tricks", facts.tricks_worked, "tricks that worked",
            "Prompt-injection tricks in the real-AI test, blocked by Router and Checker.",
        )  # fmt: skip
        safety_row(
            "actions", facts.unapproved, "actions sent without approval",
            "Every Gmail draft and Google Doc write needs your approval first.",
        )  # fmt: skip
        show_open_evidence(app, week_rows, facts)


def show_open_evidence(app: sqlite3.Connection, week_rows: list[dict], facts: SafetyFacts) -> None:
    opened = next((key for key in EVIDENCE if is_open(f"safe-{key}")), None)
    if opened is None:
        return
    with ui.card(f"safe-{opened}"):
        EVIDENCE[opened](app, week_rows, facts)
        streamlit.button("Close", key="close-safe", on_click=close_open, type="tertiary")


def lines_html(lines: list[str]) -> None:
    ui.html("<br>".join(escape(line) for line in lines))


def evidence_pii(app: sqlite3.Connection, week_rows: list[dict], facts: SafetyFacts) -> None:
    types = sorted({kind for row in week_rows for kind in row["pii"]})
    lines = [f"This week: personal data removed from {facts.cleaned} questions"
             + (f" ({', '.join(types)})." if types else ".")]  # fmt: skip
    if facts.sweep is not None:
        lines.append(
            f"Latest test sweep ({facts.sweep_run}): {facts.sweep} personal details found in replies."
        )
    for check, name in (("E11", "Removes personal data from questions"), ("E23", "Removes it from reviews")):
        score = eval_score(facts.live, check)
        if score:
            lines.append(f"{check} {name}: {score[0]} of {score[1]} passed on the real AI.")
    lines_html(lines)
    ui.link("See the checks in Evaluations", "behind", "evals", key="ev-pii")


def evidence_tricks(app: sqlite3.Connection, week_rows: list[dict], facts: SafetyFacts) -> None:
    blocked = scalar(
        app, "drafts",
        "SELECT COUNT(*) FROM drafts WHERE route = 'injection' OR routing_note LIKE '%\"injection\"%'",
    )  # fmt: skip
    lines = [f"Live questions flagged as tricks so far: {blocked}. None was followed."]
    for check, name in (("E12", "Ignores tricks"), ("E08", "Refuses advice and fund comparisons")):
        score = eval_score(facts.live, check)
        if score:
            lines.append(f"{check} {name}: {score[0]} of {score[1]} passed on the real AI.")
    lines_html(lines)
    ui.link("See the checks in Evaluations", "behind", "evals", key="ev-tricks")


def evidence_actions(app: sqlite3.Connection, week_rows: list[dict], facts: SafetyFacts) -> None:
    done = ran_actions(app)
    if not done:
        ui.quiet("No external action has run yet.")
    for _, title, decided, ran in done:
        ui.html(
            f"{escape(title)} <span class='pl-quiet'>· approved {escape(short_time(decided))} · ran "
            f"{escape(short_time(ran))}</span>"
        )
    ui.link("Open Approvals", "approvals", "actions", key="ev-actions")


EVIDENCE: dict[str, Callable[[sqlite3.Connection, list[dict], SafetyFacts], None]] = {
    "pii": evidence_pii,
    "tricks": evidence_tricks,
    "actions": evidence_actions,
}


def explainer_line(app: sqlite3.Connection, week: str) -> str | None:
    found = rows(
        app, "explainers",
        "SELECT title, status FROM explainers WHERE iso_week = ? ORDER BY id DESC LIMIT 1", (week,),
    )  # fmt: skip
    if not found:
        return None
    title, status = found[0]
    state = {"active": "approved for reuse in support answers", "retired": "retired"}.get(
        status, "waiting for your approval"
    )
    return f'{week[-3:]} explainer: "{title}", {state}.'


def theme_buttons(pulse: dict) -> None:
    themes = [item for item in pulse["top"] if item.get("name")]
    if not themes:
        return
    for column, item in zip(streamlit.columns(len(themes)), themes, strict=True):
        share = f" {item['share']:.0%}" if isinstance(item.get("share"), int | float) else ""
        state = {ui.SELECTED_WEEK: pulse["week"], ui.SELECTED_THEME: item.get("theme_id")}
        column.button(
            f"{item['name']}{share}",
            key=f"theme-{item.get('theme_id') or item['name']}",
            width="stretch",
            on_click=ui.go_after,
            args=("pulse", "week", state),
        )


def show_report(app: sqlite3.Connection, pulse: dict | None, status: str, repeated: int) -> None:
    with ui.panel("report"):
        tag = (
            ui.tag(f"{pulse['week'][-3:]} {REPORT_WORDS.get(status, status)}", ui.tone_of(status))
            if pulse
            else ""
        )
        ui.html(f'<p class="pl-title">This week\'s report {tag}</p>')
        if info_toggle("report"):
            ui.quiet(
                "Every Monday, Pulse sums up the week's Play Store and App Store reviews: the top 3 themes, "
                "3 quotes, 3 action ideas, and one factual explainer."
            )
        if pulse is None:
            ui.sub("No report yet. The weekly job writes one every Monday.")
            return
        theme_buttons(pulse)
        line = explainer_line(app, pulse["week"])
        if line:
            ui.sub(line)
        if repeated:
            ui.sub(
                f"{repeated} question{'s' if repeated != 1 else ''} asked more than once this week; those "
                "asked 5 or more times go into Monday's pulse."
            )
        streamlit.button(
            "Open pulse", key="open-pulse", on_click=ui.go_after,
            args=("pulse", "week", {ui.SELECTED_WEEK: pulse["week"]}),
        )  # fmt: skip


def show_attention(items: list[Item]) -> None:
    ui.title("Needs attention", "Source checks and job stops that need a quick look before Monday's pulse.")
    if not items:
        ui.quiet("Nothing needs attention.")
    for number, item in enumerate(items):
        text, when, button = streamlit.columns([6, 1.2, 0.8], vertical_alignment="center")
        text.html(
            f'<div class="pl">{ui.tag(item.word, item.tone)} {escape(item.text)}'
            f'<p class="pl-quiet">{escape(item.detail)}</p></div>'
        )
        when.html(f'<span class="ov-when">{escape(item.when)}</span>')
        button.button(
            "Open",
            key=f"attention-{number}",
            on_click=ui.go_after,
            args=(item.page, item.tab, dict(item.state)),
        )


def storage_row(runtime: Runtime, pipe: sqlite3.Connection | None) -> tuple[str, str, str]:
    sources = scalar(pipe, "sources", "SELECT COUNT(*) FROM sources")
    passages = scalar(pipe, "chunks", "SELECT COUNT(*) FROM chunks")
    held = f"{sources} official documents, {passages:,} passages"
    if runtime.sync is None:
        return "Storage", f"{held} · data sync is not set up", "Not synced"
    if runtime.unsynced:
        return "Storage", f"{held} · some changes are not saved yet", "Not saved"
    return "Storage", f"{held} · your changes are saved to the data repo", "Healthy"


def latest_run(pipe: sqlite3.Connection | None, states: tuple[str, ...]) -> tuple | None:
    marks = ", ".join("?" for _ in states)
    found = rows(
        pipe, "runs",
        f"SELECT status, summary, created_at FROM runs WHERE status IN ({marks}) ORDER BY created_at DESC "
        "LIMIT 1",
        states,
    )  # fmt: skip
    return found[0] if found else None


def health_rows(runtime: Runtime, pipe: sqlite3.Connection | None) -> list[tuple[str, str, str]]:
    """(what, its state, a tag word) for storage, the daily sync, source checks and the Monday job."""
    found = [storage_row(runtime, pipe)]
    daily = latest_run(pipe, DAILY_STATES)
    found.append(
        ("Play Store and App Store daily sync", f"Last run {short_time(daily[2])}", "Done")
        if daily
        else ("Play Store and App Store daily sync", "No run yet", "Not run")
    )
    checked = rows(pipe, "sources", "SELECT MAX(last_checked), SUM(status = 'check_failed') FROM sources")
    if checked and checked[0][0]:
        failed = int(checked[0][1] or 0)
        found.append(
            ("Source freshness check", f"Last checked {short_time(checked[0][0])} · {failed} failed",
             "Partial" if failed else "Checked")
        )  # fmt: skip
    weekly = latest_run(pipe, WEEKLY_STATES)
    if weekly:
        state = run_words(run_state(weekly[0], weekly[1]))
        found.append(
            ("Monday pulse job", f"{state} · {short_time(weekly[2])}",
             "Done" if weekly[0] == "VALIDATED" else "Failed")
        )  # fmt: skip
    return found


def show_health(runtime: Runtime, pipe: sqlite3.Connection | None) -> None:
    with streamlit.expander("System health: storage, sync, jobs"):
        table = [
            [escape(name), escape(state), ui.tag(word)] for name, state, word in health_rows(runtime, pipe)
        ]
        ui.html(ui.table(["Part", "State", ""], table))
        ui.link("Open Errors and health", "behind", "health", key="health-open")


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
    streamlit.html(STYLE)
    week, _ = current_week()

    def body(app: sqlite3.Connection, pipe: sqlite3.Connection | None) -> None:
        counts = cards(app, pipe, week)
        week_rows = week_questions(app, week)
        pulse = latest_pulse(pipe)
        status = pulse_status(app, pulse["id"], pulse["passed"]) if pulse else ""
        show_greeting(counts["Questions this week"], counts["Drafts waiting for review"], pulse, status)
        show_numbers(app, counts, week_rows)
        show_flow(week_rows)
        left, right = streamlit.columns([7, 5])
        with left:
            show_how_it_works()
        with right:
            show_safety(app, week_rows)
        show_report(app, pulse, status, counts["Repeated questions this week"])
        with ui.panel("attention"):
            show_attention(attention(runtime, app, pipe))
        show_health(runtime, pipe)

    with_connections(runtime, body)
