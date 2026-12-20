"""Keep the two database files in step with the private data repo.

Each file has one writer, so no merge is ever needed. A push names the version it expects
to replace; if the remote has moved on, the local copy is replaced by the remote one.
A download is checked for integrity and swapped in beside the old file in one step.
"""

from __future__ import annotations

import os
import sqlite3
import tempfile
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from store.files import DbFile, Program, is_writer, require_writer


@dataclass(frozen=True)
class RemoteFile:
    content: bytes
    sha: str


class PushConflict(Exception):
    """The remote file is not the version the push expected to replace."""


class CorruptDownload(Exception):
    """A downloaded file failed SQLite's integrity check."""


class RemoteRepo(Protocol):
    def head_sha(self, name: str) -> str | None: ...

    def download(self, name: str) -> RemoteFile | None: ...

    def upload(self, name: str, content: bytes, expected_sha: str | None) -> str: ...


class PullResult(StrEnum):
    MISSING = "missing"
    UNCHANGED = "unchanged"
    REPLACED = "replaced"


class PushResult(StrEnum):
    PUSHED = "pushed"
    RELOADED = "reloaded"


def passes_integrity_check(path: Path) -> bool:
    try:
        conn = sqlite3.connect(path)
        try:
            return conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        finally:
            conn.close()
    except sqlite3.DatabaseError:
        return False


def snapshot_bytes(path: Path) -> bytes:
    """Return a consistent copy of a live SQLite file, using SQLite's own backup."""
    with tempfile.TemporaryDirectory() as folder:
        copy_path = Path(folder) / "copy.db"
        source = sqlite3.connect(path)
        target = sqlite3.connect(copy_path)
        try:
            source.backup(target)
        finally:
            source.close()
            target.close()
        return copy_path.read_bytes()


class DataSync:
    """Downloads and uploads the database files for one program."""

    def __init__(self, repo: RemoteRepo, folder: Path, program: Program) -> None:
        self.repo = repo
        self.folder = folder
        self.program = program
        self.shas: dict[DbFile, str] = {}
        folder.mkdir(parents=True, exist_ok=True)

    def _swap_in(self, db_file: DbFile, remote: RemoteFile) -> None:
        incoming = self.folder / f"{db_file.value}.incoming"
        incoming.write_bytes(remote.content)
        if not passes_integrity_check(incoming):
            incoming.unlink()
            raise CorruptDownload(f"{db_file.value} failed its integrity check; the old copy is kept")
        os.replace(incoming, self.folder / db_file.value)
        self.shas[db_file] = remote.sha

    def pull(self, db_file: DbFile) -> PullResult:
        """Download a file unless the local copy is already that version."""
        head = self.repo.head_sha(db_file.value)
        if head is None:
            return PullResult.MISSING
        if head == self.shas.get(db_file) and (self.folder / db_file.value).exists():
            return PullResult.UNCHANGED
        remote = self.repo.download(db_file.value)
        if remote is None:
            return PullResult.MISSING
        self._swap_in(db_file, remote)
        return PullResult.REPLACED

    def pull_all(self) -> dict[DbFile, PullResult]:
        return {db_file: self.pull(db_file) for db_file in DbFile}

    def push(self, db_file: DbFile) -> PushResult:
        """Upload this program's own file. On a conflict, take the remote copy instead."""
        require_writer(db_file, self.program)
        content = snapshot_bytes(self.folder / db_file.value)
        try:
            self.shas[db_file] = self.repo.upload(db_file.value, content, self.shas.get(db_file))
        except PushConflict:
            self.shas.pop(db_file, None)
            self.pull(db_file)
            return PushResult.RELOADED
        return PushResult.PUSHED

    def own_file(self) -> DbFile:
        return next(db_file for db_file in DbFile if is_writer(db_file, self.program))
