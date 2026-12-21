"""The eval rubric from Evaluation.md's eval tables (used by the Evals screen and the publish script)."""

from __future__ import annotations

import re
from pathlib import Path

EVAL_DOC = Path(__file__).resolve().parents[2] / "Evaluation.md"
GROUPS = {
    "Response loop (investor questions)": "response_loop",
    "Weekly loop (reviews to pulse)": "weekly_loop",
    "Approval and edits": "approval_and_edits",
}


def parse_target(text: str) -> float:
    """Turn a target such as '90% or more', '100%' or '0 leaks' into a minimum pass rate."""
    percent = re.match(r"\s*(\d+)\s*%", text)
    if percent:
        return int(percent.group(1)) / 100
    if re.match(r"\s*0\b", text):
        return 1.0
    raise ValueError(f"Cannot read target: {text!r}")


def parse_eval_row(line: str, group: str) -> dict:
    cells = [cell.strip().replace("`", "") for cell in line.strip().strip("|").split("|")]
    if len(cells) != 6:
        raise ValueError(f"Expected 6 columns in eval row: {line}")
    eval_id, name, brief, grader, pass_rule, target = cells
    return {
        "id": eval_id,
        "group": group,
        "eval": name,
        "brief": brief,
        "grader": grader,
        "pass_rule": pass_rule,
        "target": target,
        "min_rate": parse_target(target),
    }


def eval_rows(markdown: str) -> list[tuple[str, str]]:
    """Return each eval table row with the group of the heading above it."""
    rows, group = [], None
    for line in markdown.splitlines():
        if line.startswith("### "):
            group = GROUPS.get(line[4:].strip())
        if group and re.match(r"\| E\d\d \|", line):
            rows.append((line, group))
    return rows


def parse_rubric(markdown: str) -> list[dict]:
    evals = [parse_eval_row(line, group) for line, group in eval_rows(markdown)]
    found = [entry["id"] for entry in evals]
    if found != [f"E{number:02d}" for number in range(1, 26)]:
        raise ValueError(f"Expected E01 to E25 in order, found: {found}")
    return evals


def load_rubric(path: Path = EVAL_DOC) -> list[dict]:
    return parse_rubric(path.read_text(encoding="utf-8"))
