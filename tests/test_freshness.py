"""The source freshness check (task 5.4; EdgeCase SRC-01 to SRC-03, SRC-06 to SRC-08)."""

import sqlite3
from pathlib import Path

import numpy as np
import pytest

from rag.freshness import Fetched, Tools, run_freshness
from rag.index import text_hash
from rag.sources import Source
from store.files import DbFile, Program, connect
from store.migrations import migrate

PAGE = "Exit load of 1.00% applies if units are redeemed within 1 year from the date of allotment. " * 10
SOURCE = Source(
    44, "How do I withdraw?", "Groww Help", "help", "none", ["withdrawals"], "https://groww.in/help/x"
)


def database(tmp_path: Path, status: str = "ok") -> sqlite3.Connection:
    conn = connect(tmp_path, DbFile.PIPELINE, Program.JOBS)
    migrate(conn, DbFile.PIPELINE, Program.JOBS)
    conn.execute(
        "INSERT INTO sources (id, name, publisher, type, fund, topics, url, domain, status, last_checked, "
        "content_hash, raw_hash, chunk_count) VALUES (44, 'How do I withdraw?', 'Groww Help', 'help', "
        "'none', '[]', 'https://groww.in/help/x', 'groww.in', ?, '2026-12-01', ?, 'raw-1', 1)",
        (status, text_hash(PAGE)),
    )
    conn.execute(
        "INSERT INTO chunks (id, source_id, position, section, text, token_count, fund, url, embedding) "
        "VALUES ('44-0000', 44, 0, '', ?, 2, 'none', 'https://groww.in/help/x', ?)",
        (PAGE, np.zeros(512, dtype=np.float32).tobytes()),
    )
    conn.commit()
    return conn


def tools(tmp_path: Path, fetched: Fetched, text: str = PAGE) -> Tools:
    def parse(source: Source, path: Path) -> str:
        if text == "boom":
            raise ValueError("unreadable PDF")
        return text

    return Tools(
        lambda source: fetched, parse, lambda texts: np.zeros((len(texts), 512), np.float32), tmp_path
    )


def row(conn: sqlite3.Connection) -> tuple:
    return conn.execute(
        "SELECT status, last_checked, change_streak, content_hash FROM sources WHERE id = 44"
    ).fetchone()


def test_an_unchanged_raw_file_only_moves_the_last_checked_date(tmp_path: Path) -> None:
    conn = database(tmp_path)
    outcomes = run_freshness(conn, [SOURCE], tools(tmp_path, Fetched(True, tmp_path / "x", "raw-1")))
    assert outcomes[0].result == "unchanged" and row(conn)[1] > "2026-12-01"


def test_src_01_new_markup_with_the_same_text_is_not_a_change(tmp_path: Path) -> None:
    conn = database(tmp_path)
    outcomes = run_freshness(conn, [SOURCE], tools(tmp_path, Fetched(True, tmp_path / "x", "raw-2")))
    assert outcomes[0].result == "unchanged"
    assert conn.execute("SELECT text FROM chunks").fetchone()[0] == PAGE


def test_a_changed_source_is_rechunked_and_its_hash_moves(tmp_path: Path) -> None:
    conn = database(tmp_path)
    new_text = PAGE.replace("1 year", "2 years")
    outcomes = run_freshness(
        conn, [SOURCE], tools(tmp_path, Fetched(True, tmp_path / "x", "raw-2"), new_text)
    )
    assert outcomes[0].result == "changed"
    assert row(conn)[3] == text_hash(new_text) and row(conn)[0] == "ok"
    assert "2 years" in conn.execute("SELECT text FROM chunks WHERE source_id = 44").fetchone()[0]


@pytest.mark.parametrize(
    "case",
    [
        (Fetched(False, problem="HTTP 503"), PAGE, "HTTP 503"),  # SRC-04
        (
            Fetched(True, Path("x"), "raw-2"),
            "Access denied. Please enable javascript.",
            "characters",
        ),  # SRC-03
        (Fetched(True, Path("x"), "raw-2"), "A much shorter page about exit loads. " * 4, "characters"),
        (Fetched(True, Path("x"), "raw-2"), "boom", "could not parse"),  # SRC-06
    ],
)
def test_a_failed_check_keeps_the_good_chunks(tmp_path: Path, case: tuple) -> None:
    fetched, text, problem = case
    conn = database(tmp_path)
    outcomes = run_freshness(conn, [SOURCE], tools(tmp_path, fetched, text))
    assert outcomes[0].result == "failed" and problem in outcomes[0].detail
    assert row(conn)[0] == "check_failed" and row(conn)[1] == "2026-12-01"
    assert conn.execute("SELECT text FROM chunks").fetchone()[0] == PAGE


def test_src_07_a_hand_downloaded_source_is_skipped(tmp_path: Path) -> None:
    conn = database(tmp_path, status="manual")
    outcomes = run_freshness(conn, [SOURCE], tools(tmp_path, Fetched(False, problem="should not fetch")))
    assert outcomes[0].result == "skipped" and row(conn)[0] == "manual"


def test_src_02_three_changes_running_mark_it_noisy_and_keep_the_stable_hash(tmp_path: Path) -> None:
    conn = database(tmp_path)
    for day in range(3):
        text = PAGE + f" Updated on day {day}."
        outcomes = run_freshness(
            conn, [SOURCE], tools(tmp_path, Fetched(True, Path("x"), f"raw-{day + 10}"), text)
        )
    assert outcomes[0].result == "noisy"
    status, _, streak, digest = row(conn)
    assert status == "noisy" and streak == 3 and digest == text_hash(PAGE + " Updated on day 1.")


def test_src_08_a_source_removed_from_config_loses_its_chunks(tmp_path: Path) -> None:
    conn = database(tmp_path)
    outcomes = run_freshness(conn, [], tools(tmp_path, Fetched(False)))
    assert [outcome.result for outcome in outcomes] == ["removed"]
    assert conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0] == 0


def test_a_short_help_answer_that_stays_short_is_not_a_failure(tmp_path: Path) -> None:
    conn = database(tmp_path)
    conn.execute(
        "UPDATE chunks SET text = ? WHERE source_id = 44", ("Short answer about withdrawals. " * 10,)
    )
    short = "Tap Redeem, enter the amount and confirm; money reaches your bank in 3-4 working days. " * 4
    outcomes = run_freshness(conn, [SOURCE], tools(tmp_path, Fetched(True, tmp_path / "x", "raw-2"), short))
    assert outcomes[0].result == "changed"
