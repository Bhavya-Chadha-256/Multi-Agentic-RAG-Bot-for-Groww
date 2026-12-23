"""Behind the scenes > Errors and health: failed jobs, source checks, storage sync and the Google connection
in one quiet log, so nothing fails silently. Each row opens its detail inline, with a link to its fix."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from html import escape

import streamlit

from app import ui
from app.cost_page import scheduled_jobs, usage_now, when
from app.data import app_conn, file_age_minutes, has_table, no_model_call, pipeline_conn
from app.runtime import Runtime, heartbeat_count, write_heartbeat

FAILED_JOB_DAYS = 7
CHANGED_DAYS = 7
LATE_HOURS = {"Daily": 30, "Weekly": 8 * 24}  # a job is late when its last result is older than this


@dataclass(frozen=True)
class Row:
    kind: str  # the tag word: Failed job, Source check, Source changed, Storage sync, Google, Jobs, AI budget
    title: str
    when: str
    issue: bool
    detail: Callable[[], None]


def ago(minutes: float | None) -> str:
    if minutes is None:
        return "never"
    if minutes < 1:
        return "just now"
    if minutes < 120:
        return f"{int(minutes)} min ago"
    return f"{int(minutes // 60)} h ago"


def failed_jobs(pipe: sqlite3.Connection | None) -> list[Row]:
    if pipe is None or not has_table(pipe, "runs"):
        return []
    since = (datetime.now(UTC) - timedelta(days=FAILED_JOB_DAYS)).isoformat()
    found = pipe.execute(
        "SELECT run_id, iso_week, created_at, summary FROM runs WHERE status = 'FAILED' AND created_at >= ? "
        "ORDER BY created_at DESC",
        (since,),
    ).fetchall()
    rows = []
    for run_id, week, created_at, summary in found:
        early = no_model_call(summary)
        title = "Job stopped before its first AI call" if early else "Job failed after AI calls began"
        text = f"Run {run_id}, for week {week}. " + (
            "It stopped before any model answered, so it used none of the day's AI requests: the switch "
            "or the daily limit held it back."
            if early
            else "It failed part-way. Its results so far are kept, and the next run resumes from them."
        )
        rows.append(
            Row(
                "Failed job",
                title,
                when(created_at),
                True,
                detail_with_link(text, "Open Runs and cost", ("behind", "runs", {}), f"job-{run_id}"),
            )
        )
    return rows


def detail_with_link(  # craftsman-ignore: WARN-PY001
    text: str, label: str, target: tuple[str, str, dict], key: str
) -> Callable[[], None]:
    page, tab, state = target

    def show() -> None:
        ui.sub(text)
        streamlit.button(
            label, key=f"go-{key}", on_click=ui.go_after, args=(page, tab, state), type="tertiary"
        )

    return show


def source_rows(pipe: sqlite3.Connection | None) -> list[Row]:
    if pipe is None or not has_table(pipe, "sources"):
        return []
    found = pipe.execute(
        "SELECT id, name, status, last_checked, last_attempt, problem, chunk_count, changed_at FROM sources "
        "ORDER BY id"
    ).fetchall()
    return [*failed_sources(found), *changed_sources(found), *missing_sources(found)]


def failed_sources(found: list[tuple]) -> list[Row]:
    rows = []
    for source_id, name, status, checked, attempt, problem, chunks, _changed in found:
        if status != "check_failed":
            continue
        text = (
            f"Last check: {problem or 'no reason recorded'}. The last good copy, checked "
            f"{when(checked) if checked else 'never'}, stays searchable ({chunks} passages). "
            "The next automatic check runs with the daily freshness job."
        )
        target = ("behind", "sources", {ui.SELECTED_SOURCE: source_id})
        rows.append(
            Row(
                "Source check",
                f"{name}: freshness check failed",
                when(attempt),
                True,
                detail_with_link(text, "Open in Sources", target, f"src-{source_id}"),
            )
        )
    return rows


def changed_sources(found: list[tuple]) -> list[Row]:
    since = (datetime.now(UTC) - timedelta(days=CHANGED_DAYS)).isoformat()
    changed = [
        (name, when(changed_at))
        for _id, name, status, _checked, _attempt, _problem, _chunks, changed_at in found
        if status in ("changed", "noisy") or (changed_at and changed_at >= since)
    ]
    if not changed:
        return []
    names = "; ".join(f"{name} ({moment})" for name, moment in changed)
    text = f"Changed in the last {CHANGED_DAYS} days: {names}. Changed documents are re-split and re-indexed."
    return [
        Row(
            "Source changed",
            f"{len(changed)} sources changed",
            changed[0][1],
            True,
            detail_with_link(text, "Open Sources", ("behind", "sources", {}), "changed"),
        )
    ]


def missing_sources(found: list[tuple]) -> list[Row]:
    missing = [row[1] for row in found if row[2] == "missing"]
    if not missing:
        return []
    text = "These block automated downloads and wait to be downloaded by hand: " + "; ".join(missing) + "."
    return [
        Row(
            "Source check",
            f"{len(missing)} sources not downloaded yet",
            "",
            True,
            detail_with_link(text, "Open Sources", ("behind", "sources", {}), "missing"),
        )
    ]


def job_rows(runtime: Runtime) -> list[Row]:
    """Each scheduled job's last result; a job is late when it has not left one in time."""
    jobs = scheduled_jobs(runtime.folder)
    if not jobs:
        return []
    now = datetime.now(UTC)
    late, lines = [], []
    for job in jobs:
        limit = LATE_HOURS["Daily" if job["schedule"].startswith("Daily") else "Weekly"]
        stamp = parse(job["last"])
        lines.append(
            f"{job['job']} ({job['schedule']}): last result {when(job['last'])}, {job['state'].lower()}"
        )
        if stamp is None or now - stamp > timedelta(hours=limit):
            late.append(job["job"])
    text = ". ".join(lines) + ". GitHub can start scheduled jobs late, or skip them under load."
    target = ("behind", "runs", {})
    if late:
        return [
            Row(
                "Jobs",
                f"Late: {', '.join(late)}",
                "",
                True,
                detail_with_link(text, "Open Runs and cost", target, "jobs"),
            )
        ]
    return [
        Row(
            "Jobs",
            "Every scheduled job left a result on time",
            "",
            False,
            detail_with_link(text, "Open Runs and cost", target, "jobs"),
        )
    ]


def parse(stamp: str | None) -> datetime | None:
    if not stamp:
        return None
    try:
        moment = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def storage_row(runtime: Runtime) -> Row:
    app_age = file_age_minutes(runtime.folder / "app.db")
    pipe_age = file_age_minutes(runtime.folder / "pipeline.db")
    if runtime.sync is None:
        title, issue = "Data sync is not set up: changes stay on this machine and are lost on restart", True
    elif runtime.unsynced:
        title, issue = "app.db has changes not saved to the data repo yet", True
    else:
        title, issue = "app.db saved to the data repo; pipeline.db up to date", False

    def show() -> None:
        sizes = [
            f"{name}: changed {ago(age)}" for name, age in (("app.db", app_age), ("pipeline.db", pipe_age))
        ]
        ui.sub(" · ".join(sizes) + ". The app writes app.db; the scheduled jobs write pipeline.db.")
        show_storage_check(runtime)

    return Row("Storage sync", title, ago(app_age), issue, show)


def google_rows(runtime: Runtime, app: sqlite3.Connection) -> list[Row]:
    actions = (
        app.execute(
            "SELECT id, kind, title, status, error, ran_at, created_at FROM actions ORDER BY id DESC LIMIT 20"
        ).fetchall()
        if has_table(app, "actions")
        else []
    )
    rows = []
    for action_id, kind, title, _status, error, ran_at, created_at in (
        row for row in actions if row[3] == "failed"
    ):
        reason = error or "no reason recorded"
        text = f"{title}: {reason}. Retry it on the Approvals page; it will not run twice."
        rows.append(
            Row(
                "Google",
                f"{words(kind)} failed",
                when(ran_at or created_at),
                True,
                detail_with_link(text, "Open Approvals", ("approvals", "actions", {}), f"act-{action_id}"),
            )
        )
    last = next((row for row in actions if row[3] == "done"), None)
    if runtime.gateway_factory is None:
        text = "Add MCP_AUTH_TOKEN to the app's secrets. Until then, approved actions cannot run."
        rows.append(
            Row(
                "Google",
                "Google Docs and Gmail are not connected",
                "",
                True,
                detail_with_link(text, "Open Approvals", ("approvals", "actions", {}), "mcp"),
            )
        )
    else:
        note = f"Last write: {words(last[1])} on {when(last[5])}." if last else "No write has run yet."
        text = f"{note} Nothing is written to Google without approving that exact action."
        rows.append(
            Row(
                "Google",
                "Google Docs and Gmail connection set up",
                when(last[5]) if last else "",
                False,
                detail_with_link(text, "Open Approvals", ("approvals", "actions", {}), "mcp"),
            )
        )
    return rows


def words(kind: str) -> str:
    return {"append_doc": "Google Doc append", "create_draft": "Gmail draft"}.get(
        kind, kind.replace("_", " ")
    )


def budget_rows(runtime: Runtime) -> list[Row]:
    rows = []
    for item in usage_now(runtime.folder):
        if item.level in ("warning", "full"):
            text = (
                f"{item.requests} of {item.request_limit} requests used today. At the limit new "
                "questions wait; none is answered with fewer steps. The limit resets at 05:30 IST."
            )
            rows.append(
                Row(
                    "AI budget",
                    f"{item.model.split('/')[-1]} at {item.share:.0%} of today's limit",
                    "",
                    True,
                    detail_with_link(
                        text, "Open Runs and cost", ("behind", "runs", {}), f"budget-{item.model}"
                    ),
                )
            )
    return rows


def gather(runtime: Runtime) -> list[Row]:
    app, pipe = app_conn(runtime.folder), pipeline_conn(runtime.folder)
    try:
        rows = [
            *failed_jobs(pipe),
            *source_rows(pipe),
            *budget_rows(runtime),
            *job_rows(runtime),
            storage_row(runtime),
            *google_rows(runtime, app),
        ]
    finally:
        app.close()
        if pipe is not None:
            pipe.close()
    return sorted(rows, key=lambda row: not row.issue)  # issues first, order kept within each


def show_storage_check(runtime: Runtime) -> None:
    """Prove that a write survives a restart: write a row, restart the app, count again."""
    with streamlit.expander("Storage check"):
        streamlit.write(f"Test rows stored in app.db: {heartbeat_count(runtime)}")
        label = "not saved to the data repo yet" if runtime.unsynced else "saved"
        ui.html(ui.tag(label, "warning" if runtime.unsynced else "success"))
        if streamlit.button("Write a test row"):
            write_heartbeat(runtime, "storage check")
            streamlit.rerun()


def save(runtime: Runtime) -> None:
    if runtime.pusher:
        runtime.pusher.request(urgent=True)
        ui.flash(
            "health-save", "Saving app.db to the data repo now. Sending to Google resumes once it is saved."
        )
    else:
        ui.flash("health-save", "Data sync is not set up, so there is nowhere to save to.", "warning")


def show_unsaved(runtime: Runtime) -> None:
    ui.show_flash("health-save")
    if not runtime.unsynced:
        return
    with ui.gate("unsaved"):
        text, button = streamlit.columns([5, 1], vertical_alignment="center")
        with text:
            ui.sub("Some changes aren't saved yet. Sending to Google is paused until they are.")
        button.button(
            "Save changes", key="health-save-changes", on_click=save, args=(runtime,), type="primary"
        )


def show_row(index: int, row: Row) -> None:
    key = f"health-{index}"
    tone = (
        "danger"
        if row.issue and row.kind in ("Failed job", "Source check", "Google")
        else ("warning" if row.issue else "success")
    )
    line, moment, button = streamlit.columns([7, 1.4, 1], vertical_alignment="center")
    title = f'<span style="margin-left:6px">{escape(row.title)}</span>'
    line.html(f'<div class="pl">{ui.tag(row.kind, tone)} {title}</div>')
    moment.html(f'<p class="pl-quiet pl-num">{escape(row.when)}</p>')
    button.button("Close" if ui.is_open(key) else "Open", key=f"row-{key}", on_click=ui.toggle, args=(key,))
    if ui.is_open(key):
        with ui.card(key):
            row.detail()


def show(runtime: Runtime) -> None:
    show_unsaved(runtime)
    rows = gather(runtime)
    issues = sum(row.issue for row in rows)
    with ui.panel("health"):
        head, count = streamlit.columns([3, 1], vertical_alignment="bottom")
        with head:
            ui.title("Jobs, source checks and sync")
        with count:
            ui.quiet(f"{issues} issues · {len(rows) - issues} healthy")
        if not rows:
            ui.quiet("Nothing to report yet. Job results, source checks and sync appear here once they run.")
        for index, row in enumerate(rows):
            show_row(index, row)
