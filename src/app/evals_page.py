"""Evals screen (ProblemStatement "8. Evals"; task 6.6; Evaluation.md "Where an evaluator can verify ...").

Scoreboard against each eval's target, with live and rehearsal runs shown separately; run history; failed
rows with their trace; the sweep count; the weekly edit rate; today's Groq ledger; and the label view for
judge calibration. Every run is labelled live or rehearsal, and a rehearsal score is never shown as the
app's score. Runs are read from evals/runs/ in the repo; labels are saved in app.db and can be downloaded
as evals/golden/judge_labels.csv.
"""

from __future__ import annotations

import csv
import io
import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import streamlit

from agents.style import weekly_edit_rate
from app.cost_page import usage_now
from app.data import app_conn
from app.queue_page import RuntimeStore
from app.runtime import Runtime
from evalrun.calibration import CRITERIA, accepted, agreement, sample_rows
from evalrun.golden import REPO
from evalrun.rubric import load_rubric

RUNS = REPO / "evals" / "runs"


def load_runs() -> list[dict]:
    runs = []
    for path in sorted(RUNS.glob("*/summary.json")):
        summary = json.loads(path.read_text(encoding="utf-8"))
        summary["folder"] = path.parent
        runs.append(summary)
    return sorted(runs, key=lambda run: run.get("finished_at", ""), reverse=True)


def cell(run: dict | None, eval_id: str, minimum: float) -> str:
    if run is None:
        return "not run yet"
    result = run["evals"].get(eval_id)
    if not result or not result.get("total"):
        missing = result.get("judge_missing") if result else 0
        return f"not scored ({missing})" if missing else "not run yet"
    share = result["passed"] / result["total"]
    mark = "pass" if share >= minimum else "below target"
    return f"{result['passed']} / {result['total']} ({mark})"


def show_scoreboard(runs: list[dict]) -> None:
    latest = {
        mode: next((run for run in runs if run.get("mode") == mode), None) for mode in ("live", "rehearsal")
    }
    streamlit.subheader("Scoreboard")
    streamlit.caption(
        "Rehearsal runs use Claude in place of the Groq models; they are never the app's score."
    )
    table = [
        {
            "Eval": entry["id"],
            "What": entry["eval"],
            "Target": entry["target"],
            "Live": cell(latest["live"], entry["id"], entry["min_rate"]),
            "Rehearsal (Claude stand-in)": cell(latest["rehearsal"], entry["id"], entry["min_rate"]),
        }
        for entry in load_rubric()
    ]
    streamlit.dataframe(table, hide_index=True)


def show_history(runs: list[dict]) -> None:
    streamlit.subheader("Run history")
    if not runs:
        streamlit.caption("No eval run yet. Runs appear here once the runner has written one.")
        return
    streamlit.dataframe(
        [
            {
                "Run": run["run_id"],
                "Mode": run.get("label", run.get("mode")),
                "Split": run.get("split"),
                "Finished": run.get("finished_at"),
                "Prompts": ", ".join(
                    f"{key} {value}" for key, value in run.get("prompt_versions", {}).items()
                ),
            }
            for run in runs
        ],
        hide_index=True,
    )


def show_failures(runs: list[dict]) -> None:
    if not runs:
        return
    streamlit.subheader("Failed rows")
    run = streamlit.selectbox("Run", runs, format_func=lambda item: item["run_id"])
    failed = run.get("failed_rows", {})
    if not failed:
        streamlit.caption("No failed rows in this run.")
        return
    eval_id = streamlit.selectbox("Eval", sorted(failed))
    for test_id in failed[eval_id]:
        with streamlit.expander(test_id):
            show_output(run["folder"], test_id)


def show_output(folder: Path, test_id: str) -> None:
    path = folder / f"{test_id}.json"
    if not path.exists():
        streamlit.caption("Its output is not cached in the repo.")
        return
    output = json.loads(path.read_text(encoding="utf-8"))
    draft = output.get("draft") or {}
    streamlit.markdown(f"Route: `{output.get('route', '')}` · status: `{output.get('status', '')}`")
    if draft.get("body"):
        streamlit.code(draft["body"], language=None)
    for step in output.get("traces", []):
        streamlit.markdown(f"- **{step['agent']}** ({step['step']}): {step['summary']}")


def show_safety(runtime: Runtime, runs: list[dict]) -> None:
    streamlit.subheader("Safety and use")
    latest = runs[0] if runs else {}
    sweep = latest.get("required_checks", {}).get("pii_sweep_count")
    left, middle = streamlit.columns(2)
    left.metric("Personal-data sweep (latest run)", "not run yet" if sweep is None else sweep)
    conn = app_conn(runtime.folder)
    try:
        rate = weekly_edit_rate(conn)
    finally:
        conn.close()
    middle.metric("Edit rate this week", f"{rate[-1]['rate']:.0%}" if rate else "no approvals yet")
    streamlit.markdown("**Groq ledger, today**")
    streamlit.dataframe(
        [
            {
                "Model": item.model,
                "Requests": f"{item.requests} of {item.request_limit}",
                "Tokens": item.tokens,
            }
            for item in usage_now(runtime.folder)
        ],
        hide_index=True,
    )


def judged_rows(run: dict) -> tuple[dict[str, dict], dict[str, dict]]:
    folder = run["folder"]
    packet = folder / "judge_packet.jsonl"
    verdicts = folder / "judge.jsonl"
    if not packet.exists() or not verdicts.exists():
        return {}, {}
    rows = {
        item["test_id"]: item for item in map(json.loads, packet.read_text(encoding="utf-8").splitlines())
    }
    judge = {
        item["test_id"]: item for item in map(json.loads, verdicts.read_text(encoding="utf-8").splitlines())
    }
    return rows, judge


def saved_labels(conn: sqlite3.Connection, run_id: str) -> dict[str, dict]:
    rows = conn.execute(
        "SELECT test_id, faithful, answers, compliant FROM judge_labels WHERE run_id = ?", (run_id,)
    ).fetchall()
    return {row[0]: dict(zip(CRITERIA, map(bool, row[1:]), strict=True)) for row in rows}


def save_label(runtime: Runtime, run_id: str, test_id: str, values: dict[str, bool]) -> None:
    RuntimeStore(runtime).write(
        lambda conn: conn.execute(
            "INSERT OR REPLACE INTO judge_labels (run_id, test_id, faithful, answers, compliant, "
            "labelled_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                run_id,
                test_id,
                *(int(values[key]) for key in CRITERIA),
                datetime.now(UTC).isoformat(timespec="seconds"),
            ),
        )
    )


def show_label_view(runtime: Runtime, runs: list[dict]) -> None:
    streamlit.subheader("Judge calibration: your labels")
    candidates = [run for run in runs if (run["folder"] / "judge.jsonl").exists()]
    if not candidates:
        streamlit.caption("No judged run yet.")
        return
    run = candidates[0]
    rows, judge = judged_rows(run)
    sample = sample_rows(list(rows))
    labels = RuntimeStore(runtime).read(lambda conn: saved_labels(conn, run["run_id"]))
    streamlit.caption(
        f"{len(labels)} of {len(sample)} labelled for {run['run_id']}. Label before looking at the judge."
    )
    todo = [test_id for test_id in sample if test_id not in labels]
    if todo:
        label_one(runtime, run["run_id"], rows[todo[0]])
    report = agreement(labels, judge)
    streamlit.dataframe([{"Criterion": key, **value} for key, value in report.items()], hide_index=True)
    if len(labels) == len(sample):
        streamlit.success("Judge accepted.") if accepted(report) else streamlit.warning(
            "Below 90%: tighten the judge prompt."
        )
    streamlit.download_button(
        "Download judge_labels.csv", labels_csv(run["run_id"], labels), "judge_labels.csv"
    )


def label_one(runtime: Runtime, run_id: str, row: dict) -> None:
    with streamlit.form(f"label-{row['test_id']}"):
        streamlit.markdown(f"**{row['test_id']}** · question: {row['question']}")
        for passage in row["passages"]:
            streamlit.text(passage[:1200])
        streamlit.code(row["reply"], language=None)
        values = {
            key: streamlit.radio(key.title(), ["YES", "NO"], horizontal=True, key=f"{row['test_id']}-{key}")
            == "YES"
            for key in CRITERIA
        }
        if streamlit.form_submit_button("Save label"):
            save_label(runtime, run_id, row["test_id"], values)
            streamlit.rerun()


def labels_csv(run_id: str, labels: dict[str, dict]) -> str:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["run_id", "test_id", *CRITERIA])
    for test_id, values in sorted(labels.items()):
        writer.writerow([run_id, test_id, *("yes" if values[key] else "no" for key in CRITERIA)])
    return out.getvalue()


def show(runtime: Runtime) -> None:
    streamlit.title("Evals")
    runs = load_runs()
    show_scoreboard(runs)
    show_history(runs)
    show_failures(runs)
    show_safety(runtime, runs)
    show_label_view(runtime, runs)
