"""Every golden question against every phase of testing (Evals screen)."""

from evalrun.golden import load_rows
from evalrun.ledger import WITHHELD, blind_revealed, ledger, phases, set_grid

REHEARSAL = {
    "mode": "rehearsal",
    "split": "validation",
    "finished_at": "2026-12-21 06:10 IST",
    "rows": {
        "E01-04": {"status": "fail", "checks": {"E03": False}},
        "E01-05": {"status": "pass", "checks": {"E01": True}},
    },
}


def test_runs_come_first_oldest_first_then_the_phases_still_to_come() -> None:
    older = {**REHEARSAL, "finished_at": "2026-12-21 05:28 IST", "rows": {}}
    names = [step.name for step in phases([REHEARSAL, older])]
    assert names == ["Rehearsal 1, validation", "Rehearsal 2, validation", "Live validation", "Blind test"]


def test_a_live_test_run_replaces_the_planned_blind_test_and_reveals_the_blind_questions() -> None:
    blind = {"mode": "live", "split": "test", "finished_at": "2027-01-10 10:00 IST", "rows": {}}
    assert [step.name for step in phases([blind])] == ["Live 1, blind test", "Live validation"]
    assert blind_revealed([blind]) and not blind_revealed([REHEARSAL])


def test_every_question_is_listed_and_blind_ones_are_withheld() -> None:
    rows = load_rows()
    table = ledger(rows, phases([REHEARSAL]), revealed=False)
    assert len(table) == 360
    by_id = {line["ID"]: line for line in table}
    assert by_id["E01-04"]["Rehearsal 1, validation"] == "failed"
    assert by_id["E01-05"]["Rehearsal 1, validation"] == "passed"
    assert by_id["E01-04"]["Live validation"] == "—"
    blind = [line for line in table if line["Set"] == "Blind test"]
    assert len(blind) == 90
    assert all(line["Question or input"] == WITHHELD == line["What should happen"] for line in blind)


def test_the_set_grid_counts_each_phase() -> None:
    grid = {line["Set"]: line for line in set_grid(load_rows(), phases([REHEARSAL]))}
    assert grid["Validation (180)"]["Rehearsal 1, validation"] == "2 run, 1 passed, 1 failed"
    assert grid["Train (90)"]["Rehearsal 1, validation"] == "not run"


def test_a_targeted_re_check_is_named_as_such_and_not_numbered() -> None:
    recheck = {**REHEARSAL, "finished_at": "2026-12-21 07:00 IST", "only": ["E01-04", "E01-05"]}
    later = {**REHEARSAL, "finished_at": "2026-12-22 07:00 IST"}
    names = [step.name for step in phases([REHEARSAL, recheck, later])][:3]
    assert names == ["Rehearsal 1, validation", "Rehearsal re-check, 2 questions", "Rehearsal 2, validation"]


def test_every_findings_entry_names_a_committed_run_and_says_what_it_found() -> None:
    import yaml

    from evalrun.golden import REPO

    entries = yaml.safe_load((REPO / "evals" / "findings.yaml").read_text(encoding="utf-8"))["runs"]
    for entry in entries:
        assert (REPO / "evals" / "runs" / entry["run_id"] / "summary.json").exists(), entry["run_id"]
        assert entry["title"] and entry["summary"] and entry["found"]
        assert isinstance(entry["changed"], list) and isinstance(entry["open"], list)
