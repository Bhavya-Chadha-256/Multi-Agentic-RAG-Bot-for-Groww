"""The frame every page shares in the Pulse design: header, search, tour, intro banners."""

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from app import shell
from app.frame import INTROS, SCREENS, TOUR, week_words
from store.files import DbFile, Program, connect
from store.migrations import migrate


def test_the_header_names_the_week_in_ist() -> None:
    assert week_words(datetime(2026, 12, 23, 10, 0, tzinfo=UTC)) == "Week 52 · 21–27 Dec"
    assert week_words(datetime(2026, 12, 30, 10, 0, tzinfo=UTC)) == "Week 53 · 28 Dec – 3 Jan"


def test_every_page_and_tab_has_an_intro_and_the_tour_visits_each_page() -> None:
    wanted = {(screen.path, key) for screen in SCREENS for key, _ in screen.tabs} | {("overview", "")}
    assert wanted == set(INTROS)
    assert [stop[0] for stop in TOUR] == [screen.path for screen in SCREENS]


def test_synced_words() -> None:
    assert shell.synced_words(None) == "Not synced yet"
    assert shell.synced_words(1000.0, now=1030.0) == "Synced just now"
    assert shell.synced_words(1000.0, now=1000.0 + 125) == "Synced 2 min ago"


def test_search_finds_questions_themes_and_sources(tmp_path: Path) -> None:
    app = connect(tmp_path, DbFile.APP, Program.APP)
    migrate(app, DbFile.APP, Program.APP)
    app.execute(
        "INSERT INTO questions (received_at, week, text, status, updated_at) VALUES (?, ?, ?, ?, ?)",
        ("2026-12-23T10:00:00", "2026-W52", "What is the exit load on HDFC Small Cap?", "answered", "x"),
    )
    app.commit()
    app.close()
    pipe = sqlite3.connect(tmp_path / "pipeline.db")
    pipe.execute("CREATE TABLE theme_weeks (iso_week TEXT, theme_id TEXT, name TEXT, count INTEGER)")
    pipe.execute("INSERT INTO theme_weeks VALUES ('2026-W51', 'charges_fees', 'Charges & Fees', 13)")
    pipe.execute("CREATE TABLE sources (id INTEGER, name TEXT, publisher TEXT, topics TEXT)")
    pipe.execute(
        "INSERT INTO sources VALUES (3, 'HDFC Small Cap Fund (Direct)', 'HDFC AMC', ?)", ('["exit_load"]',)
    )
    pipe.commit()
    pipe.close()
    found = shell.search(tmp_path, "small cap")
    assert [item["id"] for item in found["questions"]] == [1]
    assert [item["id"] for item in found["sources"]] == [3]
    assert shell.search(tmp_path, "charges")["themes"][0]["theme_id"] == "charges_fees"
    assert shell.search(tmp_path, "exit load")["sources"][0]["topics"] == "exit_load"
    rows = shell.results(shell.search(tmp_path, "small cap"))
    assert [row[3][:2] for row in rows] == [("questions", "all"), ("behind", "sources")]
