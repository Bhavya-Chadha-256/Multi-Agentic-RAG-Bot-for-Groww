"""The Streamlit skeleton (Implementation task 0.7; EdgeCase UI-01, UI-03)."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from fake_repo import FakeRepo
from streamlit.testing.v1 import AppTest

from app.frame import SCREENS, badge, current_week
from app.gate import password_matches
from app.runtime import build_runtime, heartbeat_count, write_heartbeat

ENTRY = str(Path(__file__).resolve().parents[1] / "streamlit_app.py")


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AppTest:
    monkeypatch.setenv("APP_PASSWORD", "correct horse")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("DATA_REPO", raising=False)
    monkeypatch.setattr("app.gate.FAILURE_DELAY_SECONDS", 0)
    return AppTest.from_file(ENTRY, default_timeout=30)


def page_text(app: AppTest) -> str:
    parts = [*app.title, *app.info, *app.error, *app.warning, *app.metric]
    return " ".join(str(part.value) for part in parts)


def sign_in(app: AppTest, password: str) -> None:
    app.text_input[0].set_value(password)
    app.button[0].click().run()


def test_nothing_loads_before_sign_in(app: AppTest) -> None:  # UI-01
    app.run()
    assert not app.exception
    assert "Overview" not in page_text(app) and not app.metric


def test_wrong_password_shows_a_plain_error_and_no_content(app: AppTest) -> None:  # UI-01
    app.run()
    sign_in(app, "wrong")
    assert [error.value for error in app.error] == ["That password is not right."]
    assert not app.metric


def test_right_password_opens_the_overview_with_its_empty_state(app: AppTest) -> None:  # UI-03
    app.run()
    sign_in(app, "correct horse")
    assert not app.exception
    text = page_text(app)
    assert "Overview" in text and "Nothing to show yet" in text
    assert "Data sync is not set up" in text


def test_missing_password_setting_keeps_everyone_out(app: AppTest, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("APP_PASSWORD")
    app.run()
    assert "APP_PASSWORD is not set" in page_text(app) and not app.text_input


def test_nine_screens_in_four_groups_each_with_an_empty_state() -> None:  # UI-03
    assert len(SCREENS) == 9
    assert {screen.group for screen in SCREENS} == {"", "Daily work", "Weekly", "Trust"}
    assert all(len(screen.empty) > 20 for screen in SCREENS)
    assert len({screen.path for screen in SCREENS}) == 9


def test_password_check_and_badges() -> None:
    assert password_matches("abc", "abc") and not password_matches("abc", "abd")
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
