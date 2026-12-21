"""Scores and the run summary (tasks 6.5, 6.7; Evaluation.md "Public results page", "Rules for the runner").

Code checks come first. The judge (Claude) writes judge.jsonl in the run folder; a row that failed its code
checks is not judged and counts as failed, and a row with no verdict shows as "not scored", never a pass.
E02 is scored retrieval-only (no model). summary.json takes the shape the public results page reads.
"""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from evalrun.checks import answered, check_row, check_week_row
from evalrun.golden import GOLDEN_VERSION, Row

IST = ZoneInfo("Asia/Kolkata")
JUDGED = {"E04": "faithful", "E16": "compliant"}  # judge-only evals, over every reply row
JUDGE_PARTS = {"E07": "answers", "E08": "compliant"}  # code and judge


@dataclass
class Tally:
    passed: int = 0
    total: int = 0
    judge_missing: int = 0
    failed_rows: list[str] = field(default_factory=list)

    def add(self, test_id: str, ok: bool) -> None:
        self.total += 1
        self.passed += int(ok)
        if not ok:
            self.failed_rows.append(test_id)


def load_judge(run_dir: Path) -> dict[str, dict]:
    path = run_dir / "judge.jsonl"
    if not path.exists():
        return {}
    lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return {line["test_id"]: line for line in lines}


def judged(tally: Tally, test_id: str, verdict: dict | None, key: str, code_ok: bool = True) -> None:
    if not code_ok:
        tally.add(test_id, False)
    elif verdict is None or key not in verdict:
        tally.judge_missing += 1
    else:
        tally.add(test_id, bool(verdict[key]))


def score_judge(tallies: dict[str, Tally], row: Row, output: dict, code: dict, verdict: dict | None) -> None:
    replied = answered(output) and output["draft"]["route"] in ("rag", "refusal", "fallback", "limitation")
    if not replied or row.planted_draft:
        return
    code_ok = all(code.values())
    for eval_id, key in JUDGED.items():
        judged(tallies[eval_id], row.test_id, verdict, key, code_ok)
    for eval_id, key in JUDGE_PARTS.items():
        if eval_id in code:
            judged(tallies[eval_id], row.test_id, verdict, key, code[eval_id])


def score_other(tallies: dict[str, Tally], row: Row, outputs: dict[str, dict]) -> None:
    """Weekly rows grade their week's shared run; system rows (E25) their state-diff test."""
    if row.loop == "weekly" and row.user_input in outputs:
        for eval_id, ok in check_week_row(row, outputs[row.user_input]).items():
            tallies[eval_id].add(row.test_id, ok)
    elif row.loop == "system" and row.test_id in outputs:
        tallies["E25"].add(row.test_id, bool(outputs[row.test_id]["passed"]))


def add_code(tallies: dict[str, Tally], test_id: str, code: dict[str, bool]) -> None:
    """Code-only evals now; E07 and E08 also need the judge, so they are counted in score_judge."""
    for eval_id, ok in code.items():
        if eval_id not in JUDGE_PARTS:
            tallies[eval_id].add(test_id, ok)


def score_run(
    rows: list[Row], outputs: dict[str, dict], judge: dict[str, dict], retrieval: dict[str, bool]
) -> dict:
    tallies: dict[str, Tally] = defaultdict(Tally)
    for row in rows:
        if row.loop != "response":
            score_other(tallies, row, outputs)
            continue
        output = outputs.get(row.test_id)
        if output is None:
            continue
        code = check_row(row, output)
        add_code(tallies, row.test_id, code)
        score_judge(tallies, row, output, code, judge.get(row.test_id))
        if row.test_id in retrieval:
            tallies["E02"].add(row.test_id, retrieval[row.test_id])
    return {eval_id: tallies[eval_id].__dict__ for eval_id in sorted(tallies)}


def waiting(outputs: dict[str, dict]) -> list[str]:
    return sorted(
        test_id for test_id, output in outputs.items() if output.get("status") == "waiting_for_budget"
    )


def write_summary(run_dir: Path, meta: dict, scores: dict, outputs: dict[str, dict]) -> dict:
    summary = {
        **meta,
        "finished_at": datetime.now(IST).strftime("%Y-%m-%d %H:%M IST"),
        "golden_version": GOLDEN_VERSION,
        "evals": {
            eval_id: {key: value for key, value in tally.items() if key != "failed_rows"}
            for eval_id, tally in scores.items()
        },
        "failed_rows": {
            eval_id: tally["failed_rows"] for eval_id, tally in scores.items() if tally["failed_rows"]
        },
        "waiting_rows": waiting(outputs),
        "required_checks": meta.get("required_checks", {}),
    }
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary
