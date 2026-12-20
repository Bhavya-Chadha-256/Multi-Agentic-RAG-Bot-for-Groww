"""Which program may write which database file (Architecture rule 1).

Scheduled jobs write pipeline.db. The Streamlit app writes app.db. Each reads the other's
file but can never write it: the connection it gets is read-only.
"""

from __future__ import annotations

import sqlite3
from enum import StrEnum
from pathlib import Path


class DbFile(StrEnum):
    PIPELINE = "pipeline.db"
    APP = "app.db"


class Program(StrEnum):
    APP = "app"
    JOBS = "jobs"


OWNERS = {DbFile.PIPELINE: Program.JOBS, DbFile.APP: Program.APP}


class WrongWriter(Exception):
    """A program asked to write a database file it does not own."""


def is_writer(db_file: DbFile, program: Program) -> bool:
    return OWNERS[db_file] is program


def require_writer(db_file: DbFile, program: Program) -> None:
    if not is_writer(db_file, program):
        raise WrongWriter(f"{program.value} may read {db_file.value} but never write it")


def connect(folder: Path, db_file: DbFile, program: Program) -> sqlite3.Connection:
    """Open a database file: read-write for its owner, read-only for the other program."""
    path = folder / db_file.value
    if is_writer(db_file, program):
        return sqlite3.connect(path, check_same_thread=False)
    if not path.exists():
        raise FileNotFoundError(f"{db_file.value} has not been created yet")
    return sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, check_same_thread=False)
