"""The Streamlit skeleton (Implementation task 0.7; EdgeCase UI-01, UI-03)."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from fake_repo import FakeRepo
from streamlit.testing.v1 import AppTest

from app.frame import SCREENS, badge, current_week
from app.runtime import build_runtime, heartbeat_count, write_heartbeat

ENTRY = str(Path(__file__).resolve().parents[1] / "streamlit_app.py")


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AppTest:
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("DATA_REPO", raising=False)
    return AppTest.from_file(ENTRY, default_timeout=30)


def page_text(app: AppTest) -> str:
    parts = [*app.title, *app.info, *app.error, *app.warning, *app.metric]
    return " ".join(str(part.value) for part in parts)


def test_the_overview_opens_with_no_sign_in(app: AppTest) -> None:  # UI-01, UI-03
    app.run()
    assert not app.exception
    text = page_text(app)
    assert "Data sync is not set up" in text  # the Overview screen (task 7.1), empty data
    assert [item.placeholder for item in app.text_input] == ["Search questions, themes, sources"]


def test_five_pages_hold_the_nine_screens_as_tabs_each_with_an_empty_state() -> None:  # UI-03
    assert [screen.title for screen in SCREENS] == [
        "Overview",
        "Questions",
        "Weekly pulse",
        "Approvals",
        "Behind the scenes",
    ]
    tabs = [label for screen in SCREENS for _, label in screen.tabs]
    assert tabs == ["Needs you", "All questions", "This week", "Trends", "Actions", "Explainers", "Sources",
                    "Evaluations", "Runs and cost", "Errors and health"]  # fmt: skip
    assert all(len(screen.empty) > 20 for screen in SCREENS)


def test_badges() -> None:
    assert badge("approved").startswith(":green[") and badge("failed").startswith(":red[")
    assert badge("superseded").startswith(":gray[") and badge("pending").startswith(":orange[")


def test_week_is_worked_out_in_ist_not_utc() -> None:  # DAT-08, GRP-02
    sunday_evening_utc = datetime(2026, 12, 20, 19, 0, tzinfo=UTC)  # already Monday 00:30 in IST
    week, dates = current_week(sunday_evening_utc)
    assert week == "2026-W52" and dates.startswith("21")


def test_a_test_row_survives_a_restart_through_the_data_repo(tmp_path: Path) -> None:
    repo = FakeRepo()
    first = build_runtime(tmp_path / "first", repo)
    write_heartbeat(first, "storage check")
    assert not first.unsynced
    restarted = build_runtime(tmp_path / "second", repo)
    assert heartbeat_count(restarted) == 1 and restarted.notes == []


def test_app_starts_when_the_data_repo_is_down(tmp_path: Path) -> None:  # DAT-02
    class DownRepo(FakeRepo):
        def head_sha(self, name: str) -> str | None:
            raise ConnectionError("unreachable")

    runtime = build_runtime(tmp_path / "data", DownRepo())
    assert heartbeat_count(runtime) == 0
    assert runtime.notes == ["Could not load data from the data repo: ConnectionError"]
