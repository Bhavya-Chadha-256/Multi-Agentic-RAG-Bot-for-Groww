"""Numbered migrations (Implementation task 0.3; EdgeCase DAT-03, DAT-05)."""

from pathlib import Path

import pytest

from store import migrations
from store.files import DbFile, Program, WrongWriter, connect
from store.migrations import SchemaTooNew, check_schema, current_version, migrate


def test_first_start_creates_app_db_through_migrations(tmp_path: Path) -> None:  # DAT-03
    conn = connect(tmp_path, DbFile.APP, Program.APP)
    assert current_version(conn) == 0
    assert migrate(conn, DbFile.APP, Program.APP) == [1, 2, 3, 4, 5, 6, 7]
    assert conn.execute("SELECT COUNT(*) FROM heartbeats").fetchone()[0] == 0


def test_migrations_apply_once_and_in_order(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    conn = connect(tmp_path, DbFile.APP, Program.APP)
    migrate(conn, DbFile.APP, Program.APP)
    assert migrate(conn, DbFile.APP, Program.APP) == []
    extra = (*migrations.MIGRATIONS[DbFile.APP], "CREATE TABLE later_table (id INTEGER)")
    monkeypatch.setitem(migrations.MIGRATIONS, DbFile.APP, extra)
    assert migrate(conn, DbFile.APP, Program.APP) == [len(extra)]
    assert current_version(conn) == len(extra)


def test_a_program_cannot_migrate_the_other_file(tmp_path: Path) -> None:
    conn = connect(tmp_path, DbFile.APP, Program.APP)
    with pytest.raises(WrongWriter):
        migrate(conn, DbFile.APP, Program.JOBS)


def test_schema_newer_than_the_code_is_refused(tmp_path: Path) -> None:  # DAT-05
    conn = connect(tmp_path, DbFile.PIPELINE, Program.JOBS)
    conn.execute(migrations.VERSION_TABLE)
    conn.execute("INSERT INTO schema_version VALUES (99, 'later')")
    conn.commit()
    reader = connect(tmp_path, DbFile.PIPELINE, Program.APP)
    with pytest.raises(SchemaTooNew, match="schema 99"):
        check_schema(reader, DbFile.PIPELINE)
