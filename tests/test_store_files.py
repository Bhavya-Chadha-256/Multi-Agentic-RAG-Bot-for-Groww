"""Rule 1: one writer per database file (Implementation task 0.2)."""

import sqlite3
from pathlib import Path

import pytest

from store.files import DbFile, Program, WrongWriter, connect, require_writer


def make_file(folder: Path, db_file: DbFile, owner: Program) -> None:
    conn = connect(folder, db_file, owner)
    conn.execute("CREATE TABLE notes (body TEXT)")
    conn.commit()
    conn.close()


def test_owner_can_write_its_own_file(tmp_path: Path) -> None:
    make_file(tmp_path, DbFile.APP, Program.APP)
    conn = connect(tmp_path, DbFile.APP, Program.APP)
    conn.execute("INSERT INTO notes VALUES ('hello')")
    assert conn.execute("SELECT COUNT(*) FROM notes").fetchone()[0] == 1


@pytest.mark.parametrize(
    "case",
    [(DbFile.APP, Program.APP, Program.JOBS), (DbFile.PIPELINE, Program.JOBS, Program.APP)],
)
def test_other_program_can_read_but_not_write(tmp_path: Path, case: tuple) -> None:
    db_file, owner, other = case
    make_file(tmp_path, db_file, owner)
    conn = connect(tmp_path, db_file, other)
    assert conn.execute("SELECT COUNT(*) FROM notes").fetchone()[0] == 0
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        conn.execute("INSERT INTO notes VALUES ('nope')")


def test_require_writer_names_the_wrong_program() -> None:
    require_writer(DbFile.APP, Program.APP)
    with pytest.raises(WrongWriter, match="jobs may read app.db"):
        require_writer(DbFile.APP, Program.JOBS)


def test_reader_gets_a_clear_error_before_the_file_exists(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="pipeline.db has not been created"):
        connect(tmp_path, DbFile.PIPELINE, Program.APP)


def test_folder_names_with_spaces_work_read_only(tmp_path: Path) -> None:
    folder = tmp_path / "a folder with spaces"
    folder.mkdir()
    make_file(folder, DbFile.PIPELINE, Program.JOBS)
    assert connect(folder, DbFile.PIPELINE, Program.APP).execute("SELECT 1").fetchone() == (1,)
