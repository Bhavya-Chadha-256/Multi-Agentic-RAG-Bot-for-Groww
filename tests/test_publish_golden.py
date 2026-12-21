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
