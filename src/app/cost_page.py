"""Runs and cost screen, and today's usage for the header (tasks 5.2, 5.9; ProblemStatement "9. Runs ...").

The screen shows the jobs table and four charts: today's tokens per model against its limit, tokens per
stage per day, p50 and p95 latency per stage, and cost per draft, actual (0 on the free tier) and estimated
at the paid reference price. Every number comes from the two files' llm_calls and traces.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import numpy as np
import streamlit

from agents.usage import MAIN_MODEL, Usage, estimated_cost, usage_today
from app.data import app_conn, pipeline_conn
from app.frame import page_title
from app.runtime import Runtime
from pulse.config import load_settings

PULSE_CONFIG = Path(__file__).resolve().parents[2] / "config" / "pulse.yaml"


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
            "Stage": stage,
            "p50 ms": int(np.percentile(values, 50)),
            "p95 ms": int(np.percentile(values, 95)),
            "Calls": len(values),
        }
        for stage, values in sorted(by_stage.items())
    ]


def stage_tokens(found: list[tuple]) -> dict[str, dict[str, int]]:
    """day -> stage -> live tokens."""
    table: dict[str, dict[str, int]] = {}
    for day, stage, _model, source, tokens_in, tokens_out, _latency in found:
        if source == "live":
            table.setdefault(day, {}).setdefault(stage, 0)
            table[day][stage] += tokens_in + tokens_out
    return table


def draft_costs(folder: Path) -> list[dict]:
    """Per day: exact live tokens in app.db, priced actual (0) and at the reference price, per draft."""
    conn = app_conn(folder)
    try:
        spend = conn.execute(
            "SELECT day, model, SUM(tokens_in), SUM(tokens_out) FROM llm_calls WHERE source = 'live' "
            "GROUP BY day, model"
        ).fetchall()
        drafts = dict(
            conn.execute("SELECT substr(created_at, 1, 10), COUNT(*) FROM drafts GROUP BY 1").fetchall()
        )
    except sqlite3.OperationalError:
        return []
    finally:
        conn.close()
    per_day: dict[str, float] = {}
    for day, model, tokens_in, tokens_out in spend:
        per_day[day] = per_day.get(day, 0.0) + estimated_cost(model, tokens_in, tokens_out)
    return [
        {
            "Day": day,
            "Drafts": drafts.get(day, 0),
            "Actual USD per draft": 0.0,
            "Estimated USD per draft": round(cost / max(drafts.get(day, 0), 1), 5),
        }
        for day, cost in sorted(per_day.items(), reverse=True)
    ]


def jobs_table(folder: Path) -> list[dict]:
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
                "Started": created_at[:16].replace("T", " "),
                "Status": status,
                "Last stage": detail.get("last_stage", ""),
                "Warnings": ", ".join(detail.get("warnings", [])),
            }
        )
    return table


def show_usage(usage: list[Usage]) -> None:
    streamlit.subheader("Today's Groq usage")
    for item in usage:
        streamlit.progress(
            min(item.share, 1.0),
            text=f"{item.model}: {item.requests} of {item.request_limit} "
            f"requests · {item.tokens:,} of {item.token_limit:,} tokens ({item.level})",
        )


def all_calls(folder: Path) -> list[tuple]:
    conns = connections(folder)
    try:
        return calls(conns)
    finally:
        for conn in conns:
            conn.close()


def show_table(title: str, rows: list[dict], empty: str) -> None:
    streamlit.subheader(title)
    if rows:
        streamlit.dataframe(rows, hide_index=True)
    else:
        streamlit.caption(empty)


def show(runtime: Runtime) -> None:
    page_title("AI use and jobs")
    show_usage(usage_now(runtime.folder))
    show_table(
        "Jobs", jobs_table(runtime.folder), "No jobs have run yet. Each scheduled job adds a row here."
    )
    found = all_calls(runtime.folder)
    streamlit.subheader("Tokens per stage per day (live calls)")
    tokens = stage_tokens(found)
    if tokens:
        streamlit.bar_chart(tokens)
    else:
        streamlit.caption("No live calls yet: live model calls start on day 1.")
    show_table("Latency per stage", latency_rows(found), "No live calls yet.")
    show_table("Cost per draft", draft_costs(runtime.folder), "No live calls yet.")
