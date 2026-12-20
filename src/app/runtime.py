"""What the app holds for the life of the process: its data folder, sync and pusher."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from store.files import DbFile, Program, connect
from store.migrations import migrate
from store.pusher import WRITE_LOCK, Pusher
from store.sync import DataSync, RemoteRepo


@dataclass
class Runtime:
    folder: Path
    sync: DataSync | None = None
    pusher: Pusher | None = None
    notes: list[str] = field(default_factory=list)
    gateway_factory: Callable | None = None

    @property
    def unsynced(self) -> bool:
        return bool(self.pusher and self.pusher.unsynced)


def pull_at_start(sync: DataSync) -> list[str]:
    """Download both files. A failure is reported, and the app still starts."""
    try:
        sync.pull_all()
    except Exception as error:  # noqa: BLE001 - the app must start even if the data repo is down
        return [f"Could not load data from the data repo: {type(error).__name__}"]
    return []


def build_runtime(folder: Path, repo: RemoteRepo | None) -> Runtime:
    folder.mkdir(parents=True, exist_ok=True)
    runtime = Runtime(folder=folder)
    if repo is None:
        runtime.notes.append("Data sync is not set up. Changes stay on this machine and are lost on restart.")
    else:
        runtime.sync = DataSync(repo, folder, Program.APP)
        runtime.notes.extend(pull_at_start(runtime.sync))
        runtime.pusher = Pusher(lambda: runtime.sync.push(DbFile.APP))
    with WRITE_LOCK:
        conn = connect(folder, DbFile.APP, Program.APP)
        migrate(conn, DbFile.APP, Program.APP)
        conn.close()
    return runtime


def write_heartbeat(runtime: Runtime, note: str) -> None:
    """Write one test row to app.db and push it at once."""
    with WRITE_LOCK:
        conn = connect(runtime.folder, DbFile.APP, Program.APP)
        conn.execute(
            "INSERT INTO heartbeats (written_at, note) VALUES (?, ?)",
            (datetime.now(UTC).isoformat(timespec="seconds"), note),
        )
        conn.commit()
        conn.close()
    if runtime.pusher:
        runtime.pusher.request(urgent=True)


def heartbeat_count(runtime: Runtime) -> int:
    conn = connect(runtime.folder, DbFile.APP, Program.APP)
    try:
        return conn.execute("SELECT COUNT(*) FROM heartbeats").fetchone()[0]
    finally:
        conn.close()
