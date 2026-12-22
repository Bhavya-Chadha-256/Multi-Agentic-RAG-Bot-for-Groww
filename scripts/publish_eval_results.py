"""Publish the eval rubric and results to the public eval-rubrics repo.

Run after every judged run:

    python scripts/publish_eval_results.py            # regenerate, copy, check, commit, push
    python scripts/publish_eval_results.py --no-push  # everything except commit and push

What it does:
1. Regenerates rubric.yaml from the eval tables in Evaluation.md.
2. Copies each run summary (evals/runs/<run_id>/summary.json) that the public repo does
   not have yet to results/<run_id>.json. An existing results file is never overwritten.
3. Copies the findings log (evals/findings.yaml: what each run found and changed), and the
   golden set with planted personal-data values masked. Blind test rows are listed
   (ID, eval, case type) with their question and expected answer withheld until a live run of
   the test split has been published.
4. Checks every file it is about to publish for personal data and secrets.
5. Commits and pushes the public repo, which makes Streamlit redeploy the page.

It makes no Groq or MCP calls and uses only the standard library.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from evalrun.rubric import GROUPS, parse_rubric, parse_target  # noqa: E402, F401  (shared with the Evals screen)

REPO = Path(__file__).resolve().parent.parent
EVAL_DOC = REPO / "Evaluation.md"
RUNS_DIR = REPO / "evals" / "runs"
GOLDEN = REPO / "evals" / "golden" / "golden_set.csv"
FINDINGS = REPO / "evals" / "findings.yaml"  # what each run found and changed, in plain words

GOLDEN_COLUMNS = [
    "test_id",
    "eval",
    "test_type",
    "loop",
    "user_input",
    "context",
    "expected_behavior",
    "expected_route",
    "expected_topic",
    "expected_fund",
    "expected_source",
    "expected_key_fact",
    "volatile",
    "expected_answer",
    "must_include",
    "must_not_include",
    "expected_agent",
    "difficulty",
    "failure_mode_being_tested",
    "test_set",
]


RUBRIC_HEADER = """\
# Generated from Evaluation.md in the main project repo by
# scripts/publish_eval_results.py. Do not edit by hand.
groups:
  - {key: response_loop, title: "Response loop (investor questions)"}
  - {key: weekly_loop, title: "Weekly loop (reviews to pulse)"}
  - {key: approval_and_edits, title: "Approval and edits"}
brief_checks:
  F: "Feasibility"
  E: "Correctness of edits"
  G: "Grounding and compliance"
  A: "Our addition"
evals:
"""

# Order matters: the most specific pattern is tried first.
PII_PATTERNS = [
    ("PAN", re.compile(r"\b[A-Za-z]{5}\d{4}[A-Za-z]\b")),
    ("AADHAAR", re.compile(r"(?<!\d)[2-9]\d{3}[ .-]?\d{4}[ .-]?\d{4}(?!\d)")),
    ("PHONE", re.compile(r"(?<!\d)(?:\+91[ .-]?|0)?[6-9]\d{4}[ .-]?\d{5}(?!\d)")),
    ("EMAIL", re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")),
    ("NUMBER", re.compile(r"\d{8,}")),
]
SECRET_PATTERNS = [
    ("Groq key", re.compile(r"gsk_[A-Za-z0-9]{20,}")),
    ("GitHub token", re.compile(r"(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})")),
    ("API key", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}")),
    ("private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("bearer token", re.compile(r"Bearer\s+[A-Za-z0-9._-]{20,}")),
]


def render_rubric(evals: list[dict]) -> str:
    """Write YAML by hand. A JSON string is also a valid YAML string."""
    lines = []
    for entry in evals:
        lines.append(f"  - id: {entry['id']}")
        for key in ("group", "eval", "brief", "grader", "pass_rule", "target"):
            lines.append(f"    {key}: {json.dumps(entry[key], ensure_ascii=False)}")
        lines.append(f"    min_rate: {entry['min_rate']}")
    return RUBRIC_HEADER + "\n".join(lines) + "\n"


def mask_pii(text: str) -> str:
    for label, pattern in PII_PATTERNS:
        text = pattern.sub(f"[{label.lower()}]", text)
    return text


def find_problems(name: str, text: str) -> list[str]:
    return [
        f"{name}: looks like it contains a {label}"
        for label, pattern in PII_PATTERNS + SECRET_PATTERNS
        if pattern.search(text)
    ]


def is_blind_run(run: dict) -> bool:
    return run.get("mode") == "live" and run.get("split") == "test"


def read_golden_rows() -> list[dict]:
    if not GOLDEN.exists():
        return []
    with GOLDEN.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


LISTED_COLUMNS = ("test_id", "eval", "test_type", "loop", "difficulty", "test_set")  # shown for withheld rows


def public_row(row: dict, withheld: bool) -> dict:
    return {
        column: mask_pii(row.get(column) or "") if not withheld or column in LISTED_COLUMNS else ""
        for column in GOLDEN_COLUMNS
    }


def render_golden(include_test_rows: bool) -> tuple[str, int, int]:
    """Return the public CSV text, the rows published in full and the blind rows whose content is withheld."""
    rows = read_golden_rows()
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=GOLDEN_COLUMNS, lineterminator="\n")
    writer.writeheader()
    withheld = 0
    for row in rows:
        hide = not include_test_rows and row.get("test_set", "").strip().lower() == "test"
        withheld += hide
        writer.writerow(public_row(row, hide))
    return out.getvalue(), len(rows) - withheld, withheld


def is_new_run(run_id: str, run: dict, results_dir: Path) -> bool:
    """True if the run is not published yet. Refuses a changed copy of a published run."""
    if run.get("mode") not in ("rehearsal", "live"):
        raise SystemExit(f"{run_id}: mode must be 'rehearsal' or 'live'")
    published = results_dir / f"{run_id}.json"
    if not published.exists():
        return True
    before = json.loads(published.read_text(encoding="utf-8"))
    if before == run:
        return False
    if only_checks_added(before, run) or judged_later(before, run):
        return True  # a sign-off, a recount or verdicts added after publishing; each is marked in the run
    raise SystemExit(
        f"{published.name} is already published with different content. "
        "A published run is never overwritten; publish a new run instead."
    )


SCORES = (
    "evals",
    "rows",
    "failed_rows",
    "judge_calibration",
    "judged_after_publish",
    "required_checks",
    "required_checks_history",
)


def judged_later(before: dict, after: dict) -> bool:
    """Judge verdicts added to questions published as "not scored": nothing else about the run may change,
    every question that already had a result keeps it, and the run says when it was judged."""

    def rest(run: dict) -> dict:
        return {k: v for k, v in run.items() if k not in SCORES}

    old_rows, new_rows = before.get("rows") or {}, after.get("rows") or {}
    kept = all(new_rows.get(key) == row for key, row in old_rows.items() if row.get("status") != "not_scored")
    filled = any(row.get("status") == "not_scored" for row in old_rows.values())
    earlier = [item["checks"] for item in after.get("required_checks_history", [])]
    checks_kept = (
        before.get("required_checks") == after.get("required_checks")
        or before.get("required_checks") in earlier
    )
    return (
        bool(after.get("judged_after_publish"))
        and filled
        and kept
        and checks_kept
        and rest(before) == rest(after)
    )


def only_checks_added(before: dict, after: dict) -> bool:
    """The one change allowed to a published run: its required checks, with every earlier value kept in
    required_checks_history (the 15-claim sign-off always comes after the run)."""

    def rest(run: dict) -> dict:
        return {k: v for k, v in run.items() if k not in ("required_checks", "required_checks_history")}

    history = after.get("required_checks_history", [])
    earlier = [item["checks"] for item in history]
    return rest(before) == rest(after) and before.get("required_checks") in earlier


def collect_new_runs(results_dir: Path) -> dict[str, dict]:
    """Return run summaries the public repo does not have yet, keyed by run ID."""
    summaries = sorted(RUNS_DIR.glob("*/summary.json")) if RUNS_DIR.exists() else []
    runs = {path.parent.name: json.loads(path.read_text(encoding="utf-8")) for path in summaries}
    return {run_id: run for run_id, run in runs.items() if is_new_run(run_id, run, results_dir)}


def build_files(target: Path) -> tuple[dict[Path, str], str]:
    """Return every file to publish with its content, and a one-line summary."""
    results_dir = target / "results"
    new_runs = collect_new_runs(results_dir)
    published_runs = [json.loads(path.read_text(encoding="utf-8")) for path in results_dir.glob("*.json")]
    include_test = any(is_blind_run(run) for run in [*published_runs, *new_runs.values()])
    golden_text, published, withheld = render_golden(include_test)

    files = {
        target / "rubric.yaml": render_rubric(parse_rubric(EVAL_DOC.read_text(encoding="utf-8"))),
        target / "golden_set.csv": golden_text,
    }
    if FINDINGS.exists():  # rewritten each time: an entry gains its "still open" items as later runs report
        files[target / "findings.yaml"] = FINDINGS.read_text(encoding="utf-8")
    for run_id, run in new_runs.items():
        files[results_dir / f"{run_id}.json"] = json.dumps(run, indent=2, ensure_ascii=False) + "\n"
    summary = (
        f"rubric.yaml regenerated; new runs: {', '.join(new_runs) or 'none'}; golden set: "
        f"{published} row(s) published, {withheld} blind test row(s) withheld"
    )
    return files, summary


def git(repo: Path, *args: str) -> str:
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if result.returncode != 0:
        raise SystemExit(f"git {' '.join(args)} failed:\n{result.stderr.strip()}")
    return result.stdout.strip()


def commit_and_push(target: Path) -> None:
    git(target, "add", "rubric.yaml", "golden_set.csv", "findings.yaml", "results")
    if not git(target, "status", "--porcelain"):
        print("Nothing changed; nothing to push.")
        return
    git(target, "commit", "-m", "Publish eval rubric, results and golden set")
    git(target, "push")
    print("Pushed. Streamlit will redeploy the page.")


def main() -> int:
    parser = argparse.ArgumentParser(description="Publish the eval rubric and results.")
    parser.add_argument(
        "--eval-repo",
        type=Path,
        default=REPO.parent / "eval-rubrics",
        help="local clone of Eval-Rubrics-for-Groww-Support-Bot",
    )
    parser.add_argument("--no-push", action="store_true", help="write and check files only")
    args = parser.parse_args()

    target: Path = args.eval_repo
    if not (target / ".git").exists():
        raise SystemExit(f"{target} is not a git clone of the public eval repo")
    (target / "results").mkdir(exist_ok=True)

    files, summary = build_files(target)
    problems = [problem for path, text in files.items() for problem in find_problems(path.name, text)]
    if problems:
        print("Nothing was written. Fix these first:", *problems, sep="\n  ")
        return 1
    for path, text in files.items():
        path.write_text(text, encoding="utf-8")
    print(summary)
    if not args.no_push:
        commit_and_push(target)
    return 0


if __name__ == "__main__":
    sys.exit(main())
