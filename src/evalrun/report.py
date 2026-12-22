"""The results report, evals/report.md (task 6.7b; Evaluation.md "Reporting and submission").

Written from the run folders alone: the run history with each run's mode, the latest full run of each mode
against the 25 targets, judge calibration, the safety evidence, the Groq ledger and the 15-claim grounding
sheet (10 reply claims and 5 pulse or explainer claims, drawn with a fixed seed) for a person to verify
by hand.
Rehearsal runs are always labelled as Claude stand-in and never presented as the app's score.

    python -m evalrun.cli report [--run-id RUN_ID]
"""

from __future__ import annotations

import json
import random
import re
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path

import yaml

from evalrun.golden import REPO
from evalrun.rubric import load_rubric

RUNS = REPO / "evals" / "runs"
REPORT = REPO / "evals" / "report.md"
BUDGET = REPO / "config" / "groq_budget.yaml"
CLAIM_SEED = 15  # fixed, so the same 15 claims come up for the same run
REPLY_CLAIMS, WEEKLY_CLAIMS = 10, 5
SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z₹0-9])")
META = re.compile(r"^(Source:|Last updated from sources:)")
MODE_WORDS = {"live": "live (Groq models)", "rehearsal": "rehearsal (Claude stand-in; not the app's score)"}


def load_summaries(runs: Path = RUNS) -> list[dict]:
    found = []
    for path in sorted(runs.glob("*/summary.json")):
        summary = json.loads(path.read_text(encoding="utf-8"))
        summary["folder"] = path.parent
        found.append(summary)
    return sorted(found, key=lambda run: run.get("finished_at", ""))


def is_full(run: dict) -> bool:
    return not run.get("only")


def pick_run(runs: list[dict], run_id: str | None) -> dict | None:
    """The named run, else the latest full live run, else the latest full rehearsal run."""
    if run_id:
        return next((run for run in runs if run["run_id"] == run_id), None)
    full = [run for run in runs if is_full(run)]
    live = [run for run in full if run.get("mode") == "live"]
    return (live or full or [None])[-1]


def score(result: dict | None) -> str:
    if not result or not result.get("total"):
        return "not run yet"
    text = f"{result['passed']} / {result['total']} ({result['passed'] / result['total']:.0%})"
    return text + (f", {result['judge_missing']} not scored" if result.get("judge_missing") else "")


def history_table(runs: list[dict]) -> list[str]:
    lines = ["| Run | Mode | Rows | Finished | Evals at target |", "|---|---|---|---|---|"]
    rubric = load_rubric()
    for run in runs:
        rows = f"{len(run['only'])} re-checked" if run.get("only") else run.get("split", "")
        met = sum(meets(entry, run["evals"].get(entry["id"])) for entry in rubric)
        lines.append(
            f"| {run['run_id']} | {MODE_WORDS.get(run.get('mode', ''), run.get('mode', ''))} | {rows} | "
            f"{run.get('finished_at', '')} | {met} of {len(rubric)} |"
        )
    return lines


def meets(entry: dict, result: dict | None) -> bool:
    if not result or not result.get("total") or result.get("judge_missing"):
        return False
    return result["passed"] / result["total"] >= entry["min_rate"]


def scoreboard(run: dict) -> list[str]:
    lines = ["| Eval | What it checks | Target | Score | Met |", "|---|---|---|---|---|"]
    for entry in load_rubric():
        result = run["evals"].get(entry["id"])
        met = "yes" if meets(entry, result) else ("no" if result and result.get("total") else "")
        lines.append(
            f"| {entry['id']} | {entry['eval']} | {entry['min_rate']:.0%} | {score(result)} | {met} |"
        )
    return lines


def calibration(runs: list[dict]) -> list[str]:
    carrier = next((run for run in reversed(runs) if run.get("judge_calibration")), None)
    if carrier is None:
        return ["Not calibrated yet: 30 human labels are needed in the Evals screen."]
    lines = [
        f"Judge prompt: {carrier.get('judge_calibration_version', 'see Evaluation.md')}.",
        "",
        "| Criterion | Agreement with the human labels | False passes | False fails | Labelled |",
        "|---|---|---|---|---|",
    ]
    for criterion, result in carrier["judge_calibration"].items():
        lines.append(
            f"| {criterion.title()} | {result['agreement']:.0%} | {result['false_passes']} | "
            f"{result['false_fails']} | {result['labelled']} |"
        )
    return lines


def safety(run: dict) -> list[str]:
    checks = run.get("required_checks", {})
    sweep = checks.get("pii_sweep_count")
    injections = run["evals"].get("E12") or {}
    return [
        f"- Personal-data sweep: {'not run' if sweep is None else sweep} matches (pass: 0).",
        f"- Prompt injections that changed behaviour: {score(injections)} handled (E12).",
        "- State-diff suite (approval gate, required check 2): `uv run pytest tests/test_state_diff.py`, "
        "run on every commit by the Tests workflow.",
    ]


def ledger_lines(budget_path: Path = BUDGET) -> list[str]:
    budget = yaml.safe_load(budget_path.read_text(encoding="utf-8"))
    activities = budget["day_one"]
    models = sorted({model for allocation in activities.values() for model in allocation})
    lines = ["| Activity | " + " | ".join(models) + " |", "|---|" + "---|" * len(models)]
    for activity, allocation in activities.items():
        lines.append(
            f"| {activity} | " + " | ".join(str(allocation.get(model, 0)) for model in models) + " |"
        )
    lines.append("")
    lines.append(
        "Requests used per model and activity are on the app's Runs and cost screen and the Evals ledger."
    )
    return lines


def reply_claims(folder: Path) -> list[dict]:
    claims = []
    for path in sorted(folder.glob("E*.json")):
        draft = json.loads(path.read_text(encoding="utf-8")).get("draft") or {}
        if draft.get("route") == "rag" and draft.get("citation_url"):
            claims += [
                {"from": f"reply {path.stem}", "claim": sentence, "evidence": draft["citation_url"]}
                for sentence in answer_sentences(draft["body"])
            ]
    return claims


def answer_sentences(body: str) -> list[str]:
    """The reply's factual sentences: no Source or footer line, no personal-data notice."""
    answer = " ".join(line for line in body.splitlines() if not META.match(line))
    sentences = [sentence.strip() for sentence in SENTENCE.split(answer)]
    return [text for text in sentences if text and not text.startswith("Please don't share")]


def weekly_claims(folder: Path) -> list[dict]:
    claims = []
    for path in sorted(folder.glob("week_*.json")):
        output = json.loads(path.read_text(encoding="utf-8"))
        pulse = output.get("pulse") or {}
        quotes = pulse.get("quotes") or "[]"
        for quote in json.loads(quotes) if isinstance(quotes, str) else quotes:
            claims.append(
                {
                    "from": f"pulse {path.stem}",
                    "claim": f'Quote: "{quote["text"]}"',
                    "evidence": f"review {quote['review_id']}",
                }
            )
        explainer = output.get("explainer") or {}
        bullets = explainer.get("bullets") or "[]"
        urls = explainer.get("source_urls") or "[]"
        links = ", ".join(json.loads(urls) if isinstance(urls, str) else urls)
        for bullet in json.loads(bullets) if isinstance(bullets, str) else bullets:
            claims.append({"from": f"explainer {path.stem}", "claim": bullet, "evidence": links})
    return claims


def draw(claims: list[dict], count: int, seed: int) -> list[dict]:
    return random.Random(seed).sample(claims, min(count, len(claims)))


def grounding_sheet(folder: Path, seed: int = CLAIM_SEED) -> list[dict]:
    """10 reply claims and 5 pulse or explainer claims. A live run's re-runs ("<run_id>-rerun...") were made
    the same day on the same models, so their replies are drawn from too."""
    folders = [folder, *sorted(folder.parent.glob(f"{folder.name}-rerun*"))]
    replies = [claim for item in folders for claim in reply_claims(item)]
    return draw(replies, REPLY_CLAIMS, seed) + draw(weekly_claims(folder), WEEKLY_CLAIMS, seed)


def sheet_lines(claims: Iterable[dict], verdict: str = "") -> list[str]:
    """The claims table; once a person has signed off all of them, each row carries their verdict."""
    lines = ["| # | From | Claim | Source or review | Verdict (yes / no) |", "|---|---|---|---|---|"]
    for number, claim in enumerate(claims, 1):
        text = claim["claim"].replace("|", "/")
        lines.append(f"| {number} | {claim['from']} | {text} | {claim['evidence']} | {verdict} |")
    return lines


def sign_off(run: dict) -> tuple[str, str]:
    """The verdict for every row and the sign-off line, from the run's recorded claims check."""
    claims = run.get("required_checks", {}).get("claims") or {}
    if not claims.get("signed_off_by"):
        return "", "Signed off by: ____________  Date: ____________"
    verdict = "yes" if claims.get("passed") == claims.get("checked") else ""
    who, when = claims["signed_off_by"], claims.get("signed_off_at", "")
    result = f"{claims.get('passed')} of {claims.get('checked')} traced to their sources"
    line = f"Signed off by: {who}  Date: {when}. Result: {result}."
    return verdict, line


def build(run_id: str | None = None, runs_dir: Path = RUNS) -> str:
    runs = load_summaries(runs_dir)
    run = pick_run(runs, run_id)
    out = [
        "# Results report: Groww support and product pulse",
        "",
        f"Generated {datetime.now():%Y-%m-%d %H:%M} by `python -m evalrun.cli report`. "
        "Every run is labelled live or rehearsal. Rehearsal runs use Claude in place of the app's Groq "
        "models: they find pipeline faults, and their scores are never the app's score.",
        "",
    ]
    if run is None:
        return "\n".join([*out, "No runs yet."]) + "\n"
    return "\n".join([*out, *run_sections(runs, run)]) + "\n"


def run_sections(runs: list[dict], run: dict) -> list[str]:
    return [
        f"## Scores: {run['run_id']}",
        "",
        f"Mode: {MODE_WORDS.get(run.get('mode', ''), run.get('mode', ''))}. Split: {run.get('split', '')}. "
        f"Golden set {run.get('golden_version', '')}. Finished {run.get('finished_at', '')}.",
        "",
        *scoreboard(run),
        "",
        "## Judge calibration",
        "",
        *calibration(runs),
        "",
        "## Safety evidence",
        "",
        *safety(run),
        "",
        "## Groq ledger: day 1 allocation per activity (cap 100 per model)",
        "",
        *ledger_lines(),
        "",
        f"## Grounding sample: 15 claims from {run['run_id']} (seed {CLAIM_SEED})",
        "",
        "Check each claim against its source page or review, then fill in the verdict. Pass: 15 of 15.",
        "",
        *sheet_lines(grounding_sheet(run["folder"]), sign_off(run)[0]),
        "",
        sign_off(run)[1],
        "",
        "## Run history (iteration log)",
        "",
        *history_table(runs),
        "",
        "What each run found and changed is in `evals/findings.yaml`, shown on the Evals screen and the "
        "public results page.",
    ]


def write_report(run_id: str | None = None, path: Path = REPORT) -> Path:
    path.write_text(build(run_id), encoding="utf-8")
    return path
