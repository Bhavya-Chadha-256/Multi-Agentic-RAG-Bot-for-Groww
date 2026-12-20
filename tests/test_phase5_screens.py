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
