"""The Trends, Runs and cost, and Explainers screens open on an empty data folder (tasks 4.9, 5.2, 5.8)."""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from store.files import DbFile, Program, connect
from store.migrations import migrate

SCRIPT = """
import os, sys
from pathlib import Path
sys.path.insert(0, "src")
from app.runtime import build_runtime
from app import cost_page, explainers_page, trends_page
runtime = build_runtime(Path(os.environ["DATA_DIR"]), None)
page = os.environ["SCREEN"]
if page == "trends":
    trends_page.show(runtime)
elif page == "runs":
    cost_page.show(runtime)
else:
    explainers_page.show(runtime, lambda name: None)
"""


@pytest.mark.parametrize("screen", ["trends", "runs", "explainers"])
def test_each_screen_opens_with_its_empty_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, screen: str
) -> None:
    pipeline = connect(tmp_path, DbFile.PIPELINE, Program.JOBS)
    migrate(pipeline, DbFile.PIPELINE, Program.JOBS)
    pipeline.close()
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SCREEN", screen)
    test = AppTest.from_string(SCRIPT, default_timeout=60)
    test.run()
    assert not test.exception, test.exception


def test_the_evals_screen_opens_and_shows_the_scoreboard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script = SCRIPT.replace(
        "from app import cost_page, explainers_page, trends_page",
        "from app import cost_page, evals_page, explainers_page, trends_page",
    ).replace(
        'if page == "trends":', 'if page == "evals":\n    evals_page.show(runtime)\nelif page == "trends":'
    )
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SCREEN", "evals")
    test = AppTest.from_string(script, default_timeout=60)
    test.run()
    assert not test.exception, test.exception
    headings = [item.value for item in test.subheader]
    for heading in ("What we did", "Is the bot good enough?", "The 25 checks", "Every test run, in order",
                    "Look up a test question", "Can we trust the grader?", "Behind the scenes"):  # fmt: skip
        assert heading in headings, heading
    assert "(#calibration)" in test.sidebar.markdown[0].value
    assert any("questions shown" in item.value for item in test.caption)
