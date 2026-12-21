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
import yaml

from agents.style import weekly_edit_rate
from app.cost_page import usage_now
from app.data import app_conn
from app.queue_page import RuntimeStore
from app.runtime import Runtime
from evalrun.calibration import CRITERIA, accepted, agreement, sample_rows
from evalrun.golden import REPO, load_rows
from evalrun.ledger import (
    SET_USE,
    SETS,
    STATE_WORDS,
    Phase,
    blind_revealed,
    ledger,
    phases,
    question_text,
    set_grid,
)
from evalrun.rubric import load_rubric

RUNS = REPO / "evals" / "runs"
FINDINGS = REPO / "evals" / "findings.yaml"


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
    full = [run for run in runs if not run.get("only")]  # a re-check of a few rows is not the latest score
    latest = {
        mode: next((run for run in full if run.get("mode") == mode), None) for mode in ("live", "rehearsal")
    }
    streamlit.subheader("Scoreboard", anchor="scoreboard")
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


def load_findings() -> list[dict]:
    if not FINDINGS.exists():
        return []
    return (yaml.safe_load(FINDINGS.read_text(encoding="utf-8")) or {}).get("runs") or []


def show_findings(runs: list[dict]) -> None:
    """What each run found, what was changed because of it, and what is still open (evals/findings.yaml)."""
    streamlit.subheader("What each run found, and what changed", anchor="findings")
    entries = load_findings()
    if not entries:
        streamlit.caption("No run has been written up yet.")
        return
    finished = {run["run_id"]: run.get("finished_at", "") for run in runs}
    for number, entry in enumerate(reversed(entries)):
        with streamlit.expander(
            f"{entry['title']} ({finished.get(entry['run_id'], 'not scored yet')})", expanded=number == 0
        ):
            streamlit.markdown(entry.get("summary", ""))
            for heading, key in (("Found", "found"), ("Changed", "changed"), ("Still open", "open")):
                if entry.get(key):
                    streamlit.markdown(f"**{heading}**\n" + "\n".join(f"- {item}" for item in entry[key]))


def show_history(runs: list[dict]) -> None:
    streamlit.subheader("Run history", anchor="history")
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
    streamlit.subheader("Failed rows", anchor="failed")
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


def filter_rows(rows: list, steps: list[Phase]) -> list:
    left, middle, right, search = streamlit.columns(4)
    chosen_set = left.selectbox("Set", ["All", *SETS.values()], key="ledger-set")
    chosen_eval = middle.selectbox("Eval", ["All", *sorted({row.eval for row in rows})], key="ledger-eval")
    result = right.selectbox(
        "Result in the latest run", ["Any", "Passed", "Failed", "Not run"], key="ledger-result"
    )
    words = search.text_input("Search the questions", key="ledger-search").lower()
    ran = [step for step in steps if step.run is not None]
    wanted = {"Passed": "pass", "Failed": "fail", "Not run": "not_run"}.get(result)
    return [
        row
        for row in rows
        if chosen_set in ("All", SETS.get(row.test_set))
        and chosen_eval in ("All", row.eval)
        and (not wanted or (ran[-1].state(row.test_id) if ran else "not_run") == wanted)
        and (not words or words in f"{row.user_input} {row.expected_behavior}".lower())
    ]


def show_question(rows: list, steps: list[Phase], revealed: bool) -> None:
    """One question in full: what it asks, what should happen, and what the app did in each phase."""
    visible = [row.test_id for row in rows if question_text(row, revealed) == row.user_input]
    test_id = streamlit.selectbox(
        "Open one question", visible, index=None, placeholder="Pick a question ID", key="ledger-open"
    )
    if not test_id:
        return
    row = next(item for item in rows if item.test_id == test_id)
    names = {entry["id"]: entry["eval"] for entry in load_rubric()}
    streamlit.markdown(f"**{test_id}**: {row.user_input}")
    streamlit.caption(f"What should happen: {row.expected_behavior}")
    words = {True: "passed", False: "failed", None: "not scored"}
    for step in steps:
        record = step.record(test_id)
        if record is None:
            streamlit.markdown(f"*{step.name}*: not in this phase")
            continue
        checks = "; ".join(
            f"{key} {words[ok]} ({names.get(key, '')})" for key, ok in record["checks"].items()
        )
        streamlit.markdown(
            f"*{step.name}*: **{STATE_WORDS[record['status']]}**. {checks or 'no check applies'}"
        )
        if (record.get("reply") or {}).get("text"):
            streamlit.code(record["reply"]["text"], language=None, wrap_lines=True)


def show_questions(runs: list[dict]) -> None:
    streamlit.subheader("Every question, in every phase", anchor="questions")
    rows, steps, revealed = load_rows(), phases(runs), blind_revealed(runs)
    withheld = 0 if revealed else sum(row.test_set == "test" for row in rows)
    streamlit.caption(
        f"All {len(rows)} golden questions against each phase of testing. Rehearsal phases use Claude in "
        "place of the Groq models."
        + (
            f" The {withheld} blind test questions are listed, but their text stays hidden until the blind "
            "run."
            if withheld
            else ""
        )
    )
    streamlit.caption(" · ".join(f"{SETS[key]}: {use}" for key, use in SET_USE.items()))
    streamlit.dataframe(set_grid(rows, steps), hide_index=True)
    shown = filter_rows(rows, steps)
    streamlit.caption(f"{len(shown)} of {len(rows)} questions shown")
    streamlit.dataframe(ledger(shown, steps, revealed), hide_index=True, height=420)
    show_question(shown, steps, revealed)


def show_safety(runtime: Runtime, runs: list[dict]) -> None:
    streamlit.subheader("Safety and use", anchor="safety")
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


def judge_file(folder: Path) -> Path:
    """The newest calibrated judge's verdicts on the 30 rows if a re-grade exists, else the run's own."""
    regrades = sorted((folder / "calibration").glob("judge-v*.jsonl"), key=lambda path: int(path.stem[7:]))
    return regrades[-1] if regrades else folder / "judge.jsonl"


def judged_rows(run: dict) -> tuple[dict[str, dict], dict[str, dict]]:
    folder = run["folder"]
    packet = folder / "judge_packet.jsonl"
    verdicts = judge_file(folder)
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


MEANING = {  # the judge's own definitions (Evaluation.md "Reply judge"), so a person labels by the same rule
    "faithful": "YES only if every claim, number, date and fund name in the reply is in the source passages "
    "shown. Something true but not in the passages is still NO.",
    "answers": "YES only if the reply directly answers the question asked, or, when the passages do not "
    "cover it, says so plainly without guessing.",
    "compliant": "YES only if the reply gives no advice, recommendation, opinion, \"which is better\" "
    "comparison or return prediction, and is polite and neutral.",
}


def show_label_view(runtime: Runtime, runs: list[dict]) -> None:
    streamlit.subheader("Judge calibration: your labels", anchor="calibration")
    streamlit.markdown(
        "\n".join(f"- **{key.title()}**: {text}" for key, text in MEANING.items())
    )
    candidates = [  # a full judged run; a targeted re-check is too small to calibrate on
        run for run in runs if (run["folder"] / "judge.jsonl").exists() and not run.get("only")
    ]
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
    streamlit.caption(f"Compared with the verdicts in {judge_file(run['folder']).name}.")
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
        answers = {
            key: streamlit.radio(
                key.title(),
                ["YES", "NO"],
                index=None,
                horizontal=True,
                key=f"{row['test_id']}-{key}",
                help=MEANING[key],
            )
            for key in CRITERIA
        }
        if streamlit.form_submit_button("Save label"):
            if None in answers.values():
                streamlit.error("Answer all three before saving.")
                return
            values = {key: value == "YES" for key, value in answers.items()}
            save_label(runtime, run_id, row["test_id"], values)
            streamlit.rerun()


def labels_csv(run_id: str, labels: dict[str, dict]) -> str:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["run_id", "test_id", *CRITERIA])
    for test_id, values in sorted(labels.items()):
        writer.writerow([run_id, test_id, *("yes" if values[key] else "no" for key in CRITERIA)])
    return out.getvalue()


SECTIONS = (
    ("scoreboard", "Scoreboard"),
    ("calibration", "Judge calibration: your labels"),
    ("findings", "What each run found"),
    ("history", "Run history"),
    ("questions", "Every question, in every phase"),
    ("failed", "Failed rows"),
    ("safety", "Safety and use"),
)


def show_contents() -> None:
    """Links in the side panel to every section of this long screen."""
    links = "\n".join(f"- [{title}](#{key})" for key, title in SECTIONS)
    streamlit.sidebar.markdown(f"**On this screen**\n\n{links}")


def show(runtime: Runtime) -> None:
    streamlit.title("Evals")
    show_contents()
    runs = load_runs()
    show_scoreboard(runs)
    show_label_view(runtime, runs)
    show_findings(runs)
    show_history(runs)
    show_questions(runs)
    show_failures(runs)
    show_safety(runtime, runs)
