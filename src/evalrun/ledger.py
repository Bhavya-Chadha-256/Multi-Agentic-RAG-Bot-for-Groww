"""Every golden question against every phase of testing, for the Evals screen.

A phase is one eval run (oldest first), followed by the planned phases that have not run yet: the live
validation and the blind test. A question's state in a phase comes from that run's summary.json "rows".
Blind test questions are listed by ID, eval and case only, until a live run of the test split exists.
"""

from __future__ import annotations

from dataclasses import dataclass

from evalrun.golden import Row

SETS = {"train": "Train", "validation": "Validation", "test": "Blind test"}
SET_USE = {
    "train": "Examples and tuning; never used to report a score",
    "validation": "Rehearsal runs, then the live validation",
    "test": "Run once, live, after submission, when prompts and models are frozen",
}
PLANNED = (("live", "validation", "Live validation"), ("live", "test", "Blind test"))
STATE_WORDS = {
    "pass": "passed",
    "fail": "failed",
    "not_scored": "judge verdict missing",
    "waiting": "waiting for a model answer",
    "not_graded": "ran, no check applies",
    "not_run": "—",
}
WITHHELD = "Withheld until the blind run"


@dataclass(frozen=True)
class Phase:
    name: str
    when: str
    run: dict | None

    def state(self, test_id: str) -> str:
        if self.run is None:
            return "not_run"
        return ((self.run.get("rows") or {}).get(test_id) or {}).get("status", "not_run")

    def record(self, test_id: str) -> dict | None:
        return ((self.run or {}).get("rows") or {}).get(test_id)


def phases(runs: list[dict]) -> list[Phase]:
    """Runs oldest first, numbered within their mode, then the planned phases still to come."""
    ordered = sorted(runs, key=lambda run: run.get("finished_at", ""))
    counts: dict[str, int] = {}
    named = []
    for run in ordered:
        mode = run.get("mode", "")
        counts[mode] = counts.get(mode, 0) + 1
        kind = "Rehearsal" if mode == "rehearsal" else "Live"
        split = SETS.get(run.get("split", ""), run.get("split", "")).lower()
        name = f"{kind} {counts[mode]}, {split}"
        if run.get("only"):  # a targeted re-check of a few rows, not a full pass over the set
            counts[mode] -= 1
            name = f"{kind} re-check, {len(run['only'])} questions"
        named.append(Phase(name, run.get("finished_at", ""), run))
    done = {(run.get("mode"), run.get("split")) for run in ordered}
    named += [Phase(name, "not run yet", None) for mode, split, name in PLANNED if (mode, split) not in done]
    return named


def blind_revealed(runs: list[dict]) -> bool:
    return any(run.get("mode") == "live" and run.get("split") == "test" for run in runs)


def set_grid(rows: list[Row], steps: list[Phase]) -> list[dict]:
    """One line per set: how many of its questions each phase ran, passed and failed."""
    grid = []
    for key, name in SETS.items():
        ids = [row.test_id for row in rows if row.test_set == key]
        line = {"Set": f"{name} ({len(ids)})"}
        for step in steps:
            states = [step.state(test_id) for test_id in ids]
            ran = len(ids) - states.count("not_run")
            line[step.name] = (
                f"{ran} run, {states.count('pass')} passed, {states.count('fail')} failed"
                if ran
                else "not run"
            )
        grid.append(line)
    return grid


def question_text(row: Row, revealed: bool) -> str:
    return WITHHELD if row.test_set == "test" and not revealed else row.user_input


def ledger(rows: list[Row], steps: list[Phase], revealed: bool) -> list[dict]:
    """Every question: ID, set, eval, case, its state in each phase, then what it asks and expects."""
    table = []
    for row in rows:
        hidden = row.test_set == "test" and not revealed
        line = {
            "ID": row.test_id,
            "Set": SETS.get(row.test_set, row.test_set),
            "Eval": row.eval,
            "Case": row.test_type,
        }
        line.update({step.name: STATE_WORDS[step.state(row.test_id)] for step in steps})
        line["Question or input"] = question_text(row, revealed)
        line["What should happen"] = WITHHELD if hidden else row.expected_behavior
        table.append(line)
    return table
