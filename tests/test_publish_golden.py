"""The public golden set lists every row, but hides blind test content until the blind run."""

import csv
import importlib.util
import io
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "publish_eval_results.py"


def load_script() -> object:
    spec = importlib.util.spec_from_file_location("publish_eval_results", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_blind_rows_are_listed_without_their_question_or_answer() -> None:
    publish = load_script()
    text, published, withheld = publish.render_golden(include_test_rows=False)
    rows = list(csv.DictReader(io.StringIO(text)))
    assert len(rows) == 360 and (published, withheld) == (270, 90)
    blind = [row for row in rows if row["test_set"] == "test"]
    assert all(row["test_id"] and row["eval"] and not row["user_input"] for row in blind)
    assert all(not row["expected_answer"] and not row["must_include"] for row in blind)


def test_after_the_blind_run_every_row_is_published_in_full() -> None:
    publish = load_script()
    text, published, withheld = publish.render_golden(include_test_rows=True)
    rows = list(csv.DictReader(io.StringIO(text)))
    assert (published, withheld) == (360, 0)
    assert all(row["user_input"] for row in rows)


def test_a_published_run_may_gain_a_sign_off_with_its_earlier_checks_kept() -> None:
    script = load_script()
    before = {"run_id": "r", "mode": "live", "required_checks": {"pii_sweep_count": 1}}
    signed = {**before, "required_checks": {"pii_sweep_count": 0, "claims": {"checked": 15}},
              "required_checks_history": [{"checks": {"pii_sweep_count": 1}}]}  # fmt: skip
    assert script.only_checks_added(before, signed)
    hidden = {**signed, "required_checks_history": []}  # the earlier value must stay visible
    assert not script.only_checks_added(before, hidden)
    changed = {**signed, "mode": "rehearsal"}
    assert not script.only_checks_added(before, changed)


def test_verdicts_may_be_added_to_questions_published_as_not_scored() -> None:
    script = load_script()
    before = {"run_id": "r", "mode": "live", "rows": {"A": {"status": "not_scored"}, "B": {"status": "pass"}}}
    after = {
        **before,
        "rows": {"A": {"status": "pass"}, "B": {"status": "pass"}},
        "judged_after_publish": "x",
    }
    assert script.judged_later(before, after)
    unmarked = {**after}
    del unmarked["judged_after_publish"]
    assert not script.judged_later(before, unmarked)  # the run must say it was judged later
    flipped = {**after, "rows": {"A": {"status": "pass"}, "B": {"status": "fail"}}}
    assert not script.judged_later(before, flipped)  # a result already published never changes
