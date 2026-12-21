"""The results report (task 6.7b): mode labels, the 25-eval scoreboard and the 15-claim grounding sheet."""

import json
from pathlib import Path

from evalrun.report import build, grounding_sheet, pick_run

REPLY = (
    "Please don't share personal details such as your PAN, phone or account number here. "
    "The exit load is 1.00% within 1 year. No exit load applies after 1 year.\n"
    "Source: https://www.hdfcfund.com/x\nLast updated from sources: 2026-12-20"
)


def write_run(root: Path, run_id: str, mode: str, only: list[str] | None = None) -> Path:
    folder = root / run_id
    folder.mkdir(parents=True)
    summary = {
        "run_id": run_id,
        "mode": mode,
        "split": "validation",
        "finished_at": f"2026-12-21 0{len(run_id) % 9}:00 IST",
        "evals": {"E01": {"passed": 9, "total": 10}},
        "required_checks": {"pii_sweep_count": 0},
    }
    if only:
        summary["only"] = only
    (folder / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
    for number in range(12):
        draft = {"route": "rag", "citation_url": "https://www.hdfcfund.com/x", "body": REPLY}
        (folder / f"E03-{number:02}.json").write_text(json.dumps({"draft": draft}), encoding="utf-8")
    return folder


def test_rehearsal_is_labelled_and_never_called_the_apps_score(tmp_path: Path) -> None:
    write_run(tmp_path, "r5", "rehearsal")
    text = build(runs_dir=tmp_path)
    assert "rehearsal (Claude stand-in; not the app's score)" in text
    assert "| E01 |" in text and "9 / 10 (90%)" in text and "| E25 |" in text  # every eval listed
    assert "not run yet" in text  # an eval with no result never shows as a pass


def test_a_full_live_run_is_preferred_and_re_checks_are_skipped(tmp_path: Path) -> None:
    write_run(tmp_path, "rehearsal-run", "rehearsal")
    write_run(tmp_path, "live", "live")
    write_run(tmp_path, "recheck-later", "rehearsal", only=["E01-01"])
    from evalrun.report import load_summaries

    assert pick_run(load_summaries(tmp_path), None)["run_id"] == "live"


def test_the_grounding_sheet_is_reproducible_and_skips_the_notice(tmp_path: Path) -> None:
    folder = write_run(tmp_path, "r5", "rehearsal")
    first, second = grounding_sheet(folder), grounding_sheet(folder)
    assert first == second and len(first) == 10  # no weekly output here, so only reply claims
    assert not any(claim["claim"].startswith("Please don't share") for claim in first)
