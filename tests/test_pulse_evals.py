"""Behind the scenes > Evaluations in the Pulse design: the numbers it shows and every control on it."""

import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest
from streamlit.testing.v1 import AppTest

from app import evals_page

SCRIPT = """
import os, sys
from pathlib import Path
sys.path.insert(0, "src")
from app.runtime import build_runtime
from app import evals_page
evals_page.show(build_runtime(Path(os.environ["DATA_DIR"]), None))
"""


def test_the_claims_check_counts_the_persons_verdicts(tmp_path: Path) -> None:
    sheet = tmp_path / "claims.md"
    sheet.write_text(
        "| # | Claim | Source | Your verdict |\n|---|---|---|---|\n"
        "| 1 | A | x | yes |\n| 2 | B | y | no |\n| 3 | C | z | yes |\n",
        encoding="utf-8",
    )
    assert evals_page.claims_traced(sheet) == (2, 3)
    assert evals_page.claims_traced(tmp_path / "missing.md") == (0, 0)


def test_the_real_claims_sheet_holds_15_of_15() -> None:
    assert evals_page.claims_traced() == (15, 15)


def test_the_story_counts_come_from_the_runs() -> None:
    runs = evals_page.load_runs()
    steps = evals_page.summary_steps(runs)
    assert len(steps) == 6 and steps[-1][2] and not any(upcoming for _, _, upcoming in steps[:-1])
    assert steps[1][0] == "Wrote 360 test questions"
    assert steps[4][0] == "Real AI day 1: 20 of 25"  # the day 1 run with its re-runs, not the run in progress


def test_runs_are_listed_newest_first_and_practice_runs_are_numbered() -> None:
    shown = evals_page.shown_runs(evals_page.load_runs())
    stamps = [run.get("finished_at", "") for run, _ in shown]
    assert stamps == sorted(stamps, reverse=True)
    numbers = [number for _, number in shown if number is not None]
    assert numbers == sorted(numbers, reverse=True) and numbers[-1] == 1


def test_a_hidden_question_can_be_found_by_id_only() -> None:
    hidden = SimpleNamespace(
        test_id="T01-02", test_set="test", user_input="secret words", expected_behavior="x"
    )
    shown = SimpleNamespace(
        test_id="V01-02", test_set="validation", user_input="exit load", expected_behavior="y"
    )
    assert "secret" not in evals_page.searchable(hidden, revealed=False)
    assert "t01-02" in evals_page.searchable(hidden, revealed=False)
    assert "secret" in evals_page.searchable(hidden, revealed=True)
    assert "exit load" in evals_page.searchable(shown, revealed=False)


def test_labelling_uses_the_run_that_holds_the_grader_regrades(tmp_path: Path) -> None:
    from app.runtime import build_runtime

    runtime = build_runtime(tmp_path, None)
    run = evals_page.label_run(runtime, evals_page.load_runs())
    assert run is not None and run["run_id"] == "2026-12-22-validation-rehearsal-5"


@pytest.fixture
def screen(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AppTest:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    test = AppTest.from_string(SCRIPT, default_timeout=90)
    test.run()
    assert not test.exception, test.exception
    return test


def html_of(test: AppTest) -> str:
    return " ".join(str(item.proto.body) for item in test.get("html"))


def test_a_check_tile_opens_and_closes_its_check(screen: AppTest) -> None:
    screen.button(key="evtile-E01").click().run()
    assert "Real models, day 1" in html_of(screen)
    screen.button(key="evals-check-close").click().run()
    assert "Real models, day 1" not in html_of(screen)
    screen.button(key="evtile-E02").click().run()
    screen.button(key="evtile-E02").click().run()  # a second press closes it too
    assert "Real models, day 1" not in html_of(screen)


def test_a_question_opens_with_its_reply_in_each_run(screen: AppTest) -> None:
    screen.text_input(key="ledger-search").set_value("E02-01").run()
    screen.button(key="ledger-open-E02-01").click().run()
    assert not screen.exception
    assert "What should happen" in html_of(screen) and screen.code


def test_a_label_is_saved_to_app_db(screen: AppTest, tmp_path: Path) -> None:
    radios = [radio for radio in screen.radio if radio.key and radio.key.endswith("-faithful")]
    test_id = radios[0].key.removesuffix("-faithful")
    for criterion in ("faithful", "answers", "compliant"):
        screen.radio(key=f"{test_id}-{criterion}").set_value("Yes")
    next(button for button in screen.button if button.label == "Save label").click().run()
    assert not screen.exception
    conn = sqlite3.connect(tmp_path / "app.db")
    try:
        saved = conn.execute(
            "SELECT faithful, answers, compliant FROM judge_labels WHERE test_id = ?", (test_id,)
        )
        assert saved.fetchone() == (1, 1, 1)
    finally:
        conn.close()
    assert any("Label saved" in str(item.value) for item in screen.success)
    screen.button(key="dismiss-flash-evals-label").click().run()
    assert not any("Label saved" in str(item.value) for item in screen.success)


def test_a_label_needs_all_three_answers(screen: AppTest, tmp_path: Path) -> None:
    next(button for button in screen.button if button.label == "Save label").click().run()
    assert any("Answer all three" in str(item.value) for item in screen.error)


def test_only_a_real_model_run_under_way_shows_as_in_progress() -> None:
    runs = evals_page.load_runs()
    scores = {run["run_id"]: evals_page.run_score(run, runs) for run, _ in evals_page.shown_runs(runs)}
    assert scores["2026-12-22-validation-rehearsal"] == "42 / 64 passed"  # 36 rows never asked: history
    assert scores["2026-12-22-validation-rehearsal-5"] == "162 / 180 passed"
    assert scores["2026-12-22-validation-live"] == "20 / 25 passed"
    assert scores["2026-12-23-validation-live-full"].endswith("no score yet")
