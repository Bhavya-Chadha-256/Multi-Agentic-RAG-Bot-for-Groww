"""Behind the scenes > Runs and cost (tasks 5.2, 5.9; ProblemStatement "9. Runs and cost"), and today's usage
for the header.

The tab shows each model's daily budget, the latest answer's token receipt, the scheduled jobs and the run
history, tokens per stage per day, time per stage, and tokens per draft. The Groq free tier costs nothing, so
tokens are shown, never money. Every number comes from the two files' llm_calls, traces and runs.
"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime
from html import escape
from pathlib import Path
from zoneinfo import ZoneInfo

import altair
import numpy as np
import streamlit

from agents.usage import MAIN_MODEL, Usage, usage_today
from app import ui
from app.data import app_conn, pipeline_conn, run_state
from app.frame import page_title
from app.runtime import Runtime
from pulse.config import load_settings

REPO = Path(__file__).resolve().parents[2]
PULSE_CONFIG = REPO / "config" / "pulse.yaml"
WORKFLOWS = REPO / ".github" / "workflows"
IST = ZoneInfo("Asia/Kolkata")
LEVEL_WORDS = {
    "ok": ("OK", "success"),
    "warning": ("Near the limit", "warning"),
    "full": ("Used up", "danger"),
}
STAGE_NAMES = {  # each logged stage in the words of the Overview's "How it works"
    "prompt_guard": "Safety",
    "injection": "Safety",
    "orchestrate": "Router",
    "classify_question": "Router",
    "sufficiency": "Researcher",
    "retrieve": "Researcher",
    "replan": "Researcher (search again)",
    "draft": "Drafter",
    "review": "Checker",
    "classify": "Review labels (daily job)",
    "compose": "Weekly pulse writer",
    "quotes": "Quote picker",
    "explainer": "Explainer writer",
    "compare": "Trend comparison",
}
AGENT_NAMES = {  # traces' agents, in the same words
    "guard": "Safety",
    "orchestrator": "Router",
    "rag": "Researcher",
    "drafter": "Drafter",
    "reviewer": "Checker",
}
JOBS = (  # (workflow file, job name, how to tell its runs in pipeline.db runs)
    ("daily.yml", "Daily reviews (collect and label)", ("INGESTED", "CLASSIFIED")),
    ("freshness.yml", "Source freshness check", ()),
    ("weekly.yml", "Weekly pulse", ("VALIDATED", "VALIDATION_FAILED", "INSUFFICIENT_DATA")),
)
DAYS = ("Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat")
AXIS = {"labelColor": "#C9C6C0", "titleColor": "#C9C6C0", "gridColor": "#232327", "domainColor": "#2A2A2F"}
CHART_STYLE = {
    "background": "transparent",
    "axis": AXIS,
    "legend": {"labelColor": "#C9C6C0", "titleColor": "#C9C6C0"},
    "view": {"stroke": None},
}


def limits() -> tuple[int, int]:
    configured = load_settings(PULSE_CONFIG).llm.limits
    return configured.rpd, configured.tpd


def connections(folder: Path) -> list[sqlite3.Connection]:
    conns = [app_conn(folder)]
    pipeline = pipeline_conn(folder)
    return conns + ([pipeline] if pipeline else [])


def usage_now(folder: Path) -> list[Usage]:
    conns = connections(folder)
    try:
        return usage_today(conns, limits())
    finally:
        for conn in conns:
            conn.close()


def main_usage(folder: Path) -> Usage:
    return next(item for item in usage_now(folder) if item.model == MAIN_MODEL)


def when(stamp: str | None) -> str:
    """A stored time in IST, the short way: "23 Dec, 07:19"."""
    if not stamp:
        return "never"
    try:
        moment = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return stamp[:16]
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=ZoneInfo("UTC"))
    local = moment.astimezone(IST)
    return f"{local.day} {local:%b, %H:%M}"


def calls(conns: list[sqlite3.Connection]) -> list[tuple]:
    found = []
    for conn in conns:
        try:
            found += conn.execute(
                "SELECT day, stage, model, source, tokens_in, tokens_out, latency_ms FROM llm_calls"
            ).fetchall()
        except sqlite3.OperationalError:
            continue
    return found


def latency_rows(found: list[tuple]) -> list[dict]:
    by_stage: dict[str, list[int]] = {}
    for _day, stage, _model, source, _in, _out, latency in found:
        if source == "live" and latency:
            by_stage.setdefault(stage, []).append(latency)
    return [
        {
            "Stage": STAGE_NAMES.get(stage, stage),
            "Logged as": stage,
            "Median ms": int(np.percentile(values, 50)),
            "p95 ms": int(np.percentile(values, 95)),
            "Calls": len(values),
        }
        for stage, values in sorted(by_stage.items(), key=lambda item: -float(np.median(item[1])))
    ]


def stage_tokens(found: list[tuple]) -> dict[str, dict[str, int]]:
    """day -> stage -> live tokens."""
    table: dict[str, dict[str, int]] = {}
    for day, stage, _model, source, tokens_in, tokens_out, _latency in found:
        if source == "live":
            table.setdefault(day, {}).setdefault(stage, 0)
            table[day][stage] += tokens_in + tokens_out
    return table


def draft_tokens(folder: Path) -> list[dict]:
    """Per day: live tokens spent in app.db, drafts written, and tokens per draft."""
    conn = app_conn(folder)
    try:
        spend = dict(
            conn.execute(
                "SELECT day, SUM(tokens_in + tokens_out) FROM llm_calls WHERE source = 'live' GROUP BY day"
            ).fetchall()
        )
        drafts = dict(
            conn.execute("SELECT substr(created_at, 1, 10), COUNT(*) FROM drafts GROUP BY 1").fetchall()
        )
    except sqlite3.OperationalError:
        return []
    finally:
        conn.close()
    return [
        {
            "Day": day,
            "Drafts": drafts.get(day, 0),
            "Live tokens": tokens,
            "Tokens per draft": round(tokens / max(drafts.get(day, 0), 1)),
            "Cost": "0 (free tier)",
        }
        for day, tokens in sorted(spend.items(), reverse=True)
    ]


def latest_receipt(folder: Path) -> dict | None:
    """The newest answered question's tokens and time per step, from its traces."""
    conn = app_conn(folder)
    try:
        found = conn.execute(
            "SELECT t.question_id, q.text FROM traces t JOIN questions q ON q.id = t.question_id "
            "WHERE t.tokens > 0 AND q.tag IS NULL ORDER BY t.id DESC LIMIT 1"
        ).fetchone()
        if found is None:
            return None
        steps = conn.execute(
            "SELECT agent, tokens, latency_ms, at FROM traces WHERE question_id = ? ORDER BY id", (found[0],)
        ).fetchall()
    except sqlite3.OperationalError:
        return None
    finally:
        conn.close()
    totals: dict[str, list[int]] = {}
    for agent, tokens, latency, _at in steps:
        name = AGENT_NAMES.get(agent, agent)
        totals.setdefault(name, [0, 0])
        totals[name][0] += tokens
        totals[name][1] += latency
    return {"question_id": found[0], "question": found[1], "at": steps[-1][3] if steps else "",
            "steps": [(name, tokens, latency) for name, (tokens, latency) in totals.items()]}  # fmt: skip


def schedule_of(workflow: str) -> str:
    """A workflow's cron, in IST words: "Daily 06:47 IST", "Mon 07:53 IST"."""
    path = WORKFLOWS / workflow
    if not path.exists():
        return "not scheduled"
    found = re.search(r'cron:\s*"(\d+) (\d+) \* \* (\S+)"', path.read_text(encoding="utf-8"))
    if found is None:
        return "by hand"
    minute, hour, weekday = int(found[1]), int(found[2]), found[3]
    total = hour * 60 + minute + 330  # UTC to IST
    shift, total = divmod(total, 24 * 60)
    clock = f"{total // 60:02d}:{total % 60:02d} IST"
    if weekday == "*":
        return f"Daily {clock}"
    return f"{DAYS[(int(weekday) + shift) % 7]} {clock}"


def freshness_state(conn: sqlite3.Connection) -> tuple[str | None, str]:
    """When the freshness check last tried the sources, and Done or Partial (a source check failed)."""
    try:
        last, failed = conn.execute(
            "SELECT MAX(last_attempt), SUM(status = 'check_failed') FROM sources"
        ).fetchone()
    except sqlite3.OperationalError:
        return None, "not run"
    if last is None:
        return None, "not run"
    return last, "Partial" if failed else "Done"


def last_run(conn: sqlite3.Connection, statuses: tuple[str, ...]) -> tuple[str | None, str]:
    """A job's newest run among these statuses, as (when, Done or Failed)."""
    if not statuses:
        return freshness_state(conn)
    marks = ", ".join("?" for _ in statuses)
    try:
        row = conn.execute(
            f"SELECT created_at, status FROM runs WHERE status IN ({marks}) ORDER BY created_at DESC LIMIT 1",
            statuses,
        ).fetchone()
    except sqlite3.OperationalError:
        row = None
    if row is None:
        return None, "not run"
    return row[0], "Failed" if row[1] == "VALIDATION_FAILED" else "Done"


def scheduled_jobs(folder: Path) -> list[dict]:
    """Each scheduled job: its schedule, when it last left a result in pipeline.db, and that result."""
    conn = pipeline_conn(folder)
    if conn is None:
        return []
    try:
        jobs = []
        for workflow, name, statuses in JOBS:
            last, state = last_run(conn, statuses)
            jobs.append({"job": name, "schedule": schedule_of(workflow), "last": last, "state": state})
        return jobs
    finally:
        conn.close()


def jobs_table(folder: Path) -> list[dict]:  # craftsman-ignore: PY002
    """The run history: every pipeline run, newest first."""
    conn = pipeline_conn(folder)
    if conn is None:
        return []
    try:
        rows = conn.execute(
            "SELECT run_id, iso_week, status, created_at, summary FROM runs ORDER BY created_at DESC LIMIT 30"
        ).fetchall()
    except sqlite3.OperationalError:
        return []
    finally:
        conn.close()
    table = []
    for run_id, week, status, created_at, summary in rows:
        detail = json.loads(summary or "{}")
        table.append(
            {
                "Run": run_id,
                "Week": week,
                "Started": when(created_at),
                "Status": run_state(status, summary).replace("_", " ").lower(),
                "Reviews labelled": detail.get("classified"),
                "Tokens": detail.get("tokens_total"),
            }
        )
    return table


def all_calls(folder: Path) -> list[tuple]:
    conns = connections(folder)
    try:
        return calls(conns)
    finally:
        for conn in conns:
            conn.close()


def show_budgets(usage: list[Usage]) -> None:
    with ui.panel("budgets"):
        head, reset = streamlit.columns([3, 1], vertical_alignment="bottom")
        with head:
            ui.title("Daily model budgets")
        with reset:
            ui.quiet("Resets 05:30 IST")
        if not usage:
            ui.quiet("No model is configured.")
        cells = []
        for item in usage:
            word, tone = LEVEL_WORDS.get(item.level, ("OK", "success"))
            tokens = (
                f"{item.tokens:,} of {item.token_limit:,} tokens"
                if item.token_limit
                else f"{item.tokens:,} tokens"
            )
            cells.append(
                f'<div style="flex:1;min-width:15rem">'
                f'<p class="pl-sub">{escape(item.model.split("/")[-1])}</p>'
                f'<p class="pl-title pl-num">{item.requests} of {item.request_limit} requests</p>'
                f'<p class="pl-quiet pl-num">{escape(tokens)}</p>{ui.bar(item.share)}'
                f'<p style="margin-top:8px">{ui.tag(word, tone)}</p></div>'
            )
        ui.html(f'<div style="display:flex;flex-wrap:wrap;gap:28px">{"".join(cells)}</div>')


def show_receipt(folder: Path) -> None:
    receipt = latest_receipt(folder)
    with ui.panel("receipt"):
        ui.title("Latest answer receipt")
        if receipt is None:
            ui.quiet("No answer has been drafted on the real AI yet. Each answer logs its tokens here.")
            return
        total = sum(tokens for _, tokens, _ in receipt["steps"])
        ui.html(
            f'<p class="pl-display">{total:,}</p><p class="pl-quiet">tokens · free tier, no cost</p>'
            f'<p class="pl-sub" style="margin-top:10px">"{escape(receipt["question"][:90])}" · '
            f"{escape(when(receipt['at']))}</p>"
        )
        rows = [[escape(name), f"{tokens:,} tokens", f"{latency / 1000:.2f}s"] for name, tokens, latency
                in receipt["steps"]]  # fmt: skip
        rows.append(["<b>Total</b>", f"<b>{total:,} tokens</b>", ""])
        ui.html(ui.table(["Step", "Tokens", "Time"], rows))
        ui.link("Open this question", "questions", "all", key="receipt-open",
                **{ui.SELECTED_QUESTION: receipt["question_id"]})  # fmt: skip


def show_jobs(folder: Path) -> None:
    jobs = scheduled_jobs(folder)
    with ui.panel("jobs"):
        head, count = streamlit.columns([3, 1], vertical_alignment="bottom")
        with head:
            ui.title("Scheduled jobs", "Each job's schedule, and when it last left a result in the data.")
        with count:
            ui.quiet(f"{len(jobs)} jobs")
        rows = [[escape(job["job"]), escape(job["schedule"]), escape(when(job["last"])), ui.tag(job["state"])]
                for job in jobs]  # fmt: skip
        empty = '<p class="pl-quiet">No jobs have run yet. Each scheduled job adds a row here.</p>'
        ui.html(ui.table(["Job", "Schedule", "Last run", "Status"], rows) if rows else empty)
        show_history(jobs_table(folder))


def show_history(history: list[dict]) -> None:
    with streamlit.expander(f"Run history ({len(history)} runs)"):
        if history:
            streamlit.dataframe(history, hide_index=True)
        else:
            streamlit.caption("No runs yet.")


def show_stage_tokens(found: list[tuple]) -> None:
    tokens = stage_tokens(found)
    with ui.panel("stage-tokens"):
        days = sorted(tokens)
        ui.title("Tokens per stage per day", f"{days[0]} to {days[-1]}, live calls" if days else None)
        if not tokens:
            ui.quiet("No live calls yet: live model calls start on day 1.")
            return
        rows = [{"Day": day, "Stage": STAGE_NAMES.get(stage, stage), "Tokens": value}
                for day, stages in tokens.items() for stage, value in stages.items()]  # fmt: skip
        chart = (
            altair.Chart(altair.Data(values=rows))
            .mark_bar(cornerRadiusTopLeft=3, cornerRadiusTopRight=3)
            .encode(
                x=altair.X("Day:N", title=None),
                y=altair.Y("sum(Tokens):Q", title="Tokens"),
                color=altair.Color("Stage:N", title=None),
                tooltip=["Day:N", "Stage:N", "Tokens:Q"],
            )
            .properties(height=260)
            .configure(**CHART_STYLE)
        )
        streamlit.altair_chart(chart, theme=None, width="stretch")


def show_latency(found: list[tuple]) -> None:
    rows = latency_rows(found)
    with ui.panel("latency"):
        if not rows:
            ui.title("Time per stage")
            ui.quiet("No live calls yet.")
            return
        slowest = max(row["Median ms"] for row in rows)
        ui.title("Time per stage", "Median time of one live call, slowest first.")
        lines = "".join(
            f'<li><span class="grow">{escape(row["Stage"])}</span>'
            f'<span style="flex:2">{ui.bar(row["Median ms"] / slowest)}</span>'
            f'<span class="pl-num" style="width:5rem;text-align:right">'
            f"{row['Median ms'] / 1000:.2f}s</span></li>"
            for row in rows
        )
        ui.html(f'<ul class="pl-list">{lines}</ul>')
        with streamlit.expander("Latency per stage, with p95 and call counts"):
            streamlit.dataframe(rows, hide_index=True)


def show_draft_tokens(folder: Path) -> None:
    rows = draft_tokens(folder)
    with ui.panel("draft-tokens"):
        ui.title("Tokens per draft")
        if not rows:
            ui.quiet("No live calls yet.")
            return
        spent = sum(row["Live tokens"] for row in rows)
        drafts = sum(row["Drafts"] for row in rows)
        ui.html(
            f'<p class="pl-display">{round(spent / max(drafts, 1)):,}</p>'
            f'<p class="pl-quiet">tokens per draft on average, over {drafts} drafts · free tier, no cost</p>'
        )
        with streamlit.expander("Per day"):
            streamlit.dataframe(rows, hide_index=True)


def show(runtime: Runtime) -> None:
    page_title("Runs and cost")
    show_budgets(usage_now(runtime.folder))
    left, right = streamlit.columns([3, 2])
    with left:
        show_jobs(runtime.folder)
    with right:
        show_receipt(runtime.folder)
    found = all_calls(runtime.folder)
    show_stage_tokens(found)
    left, right = streamlit.columns(2)
    with left:
        show_latency(found)
    with right:
        show_draft_tokens(runtime.folder)
