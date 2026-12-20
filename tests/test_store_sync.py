"""Sync with the data repo (Implementation tasks 0.4 and 0.5; EdgeCase DAT-01 to DAT-06)."""

from pathlib import Path

import httpx
import pytest
from fake_repo import FakeRepo

from store.files import DbFile, Program, WrongWriter, connect
from store.github import GitHubRepo
from store.pusher import DELAY_SECONDS, Pusher
from store.sync import CorruptDownload, DataSync, PullResult, PushConflict, PushResult, snapshot_bytes


def db_bytes(folder: Path, db_file: DbFile, owner: Program, rows: int) -> bytes:
    folder.mkdir(parents=True, exist_ok=True)
    conn = connect(folder, db_file, owner)
    conn.execute("CREATE TABLE IF NOT EXISTS notes (body TEXT)")
    conn.executemany("INSERT INTO notes VALUES (?)", [("row",)] * rows)
    conn.commit()
    conn.close()
    return snapshot_bytes(folder / db_file.value)


def note_count(folder: Path, db_file: DbFile, program: Program) -> int:
    return connect(folder, db_file, program).execute("SELECT COUNT(*) FROM notes").fetchone()[0]


@pytest.fixture
def repo() -> FakeRepo:
    return FakeRepo()


def test_pull_downloads_then_skips_an_unchanged_file(tmp_path: Path, repo: FakeRepo) -> None:
    repo.put("pipeline.db", db_bytes(tmp_path / "jobs", DbFile.PIPELINE, Program.JOBS, 3))
    sync = DataSync(repo, tmp_path / "app", Program.APP)
    assert sync.pull(DbFile.PIPELINE) is PullResult.REPLACED
    assert sync.pull(DbFile.PIPELINE) is PullResult.UNCHANGED
    assert repo.downloads == 1
    assert note_count(tmp_path / "app", DbFile.PIPELINE, Program.APP) == 3


def test_pull_reports_a_file_the_repo_does_not_have(tmp_path: Path, repo: FakeRepo) -> None:  # DAT-03
    sync = DataSync(repo, tmp_path / "app", Program.APP)
    assert sync.pull_all() == {DbFile.PIPELINE: PullResult.MISSING, DbFile.APP: PullResult.MISSING}


def test_corrupt_download_keeps_the_previous_copy(tmp_path: Path, repo: FakeRepo) -> None:  # DAT-04
    repo.put("pipeline.db", db_bytes(tmp_path / "jobs", DbFile.PIPELINE, Program.JOBS, 2))
    sync = DataSync(repo, tmp_path / "app", Program.APP)
    sync.pull(DbFile.PIPELINE)
    repo.put("pipeline.db", b"this is not a database")
    with pytest.raises(CorruptDownload):
        sync.pull(DbFile.PIPELINE)
    assert note_count(tmp_path / "app", DbFile.PIPELINE, Program.APP) == 2
    assert not (tmp_path / "app" / "pipeline.db.incoming").exists()


def test_push_uploads_the_owned_file_and_survives_a_restart(tmp_path: Path, repo: FakeRepo) -> None:
    db_bytes(tmp_path / "app", DbFile.APP, Program.APP, 1)
    assert DataSync(repo, tmp_path / "app", Program.APP).push(DbFile.APP) is PushResult.PUSHED
    restarted = DataSync(repo, tmp_path / "fresh", Program.APP)
    assert restarted.pull(DbFile.APP) is PullResult.REPLACED
    assert note_count(tmp_path / "fresh", DbFile.APP, Program.APP) == 1


def test_a_program_cannot_push_the_other_file(tmp_path: Path, repo: FakeRepo) -> None:
    db_bytes(tmp_path / "app", DbFile.PIPELINE, Program.JOBS, 1)
    with pytest.raises(WrongWriter):
        DataSync(repo, tmp_path / "app", Program.APP).push(DbFile.PIPELINE)


def test_push_that_loses_a_race_reloads_the_newer_file(tmp_path: Path, repo: FakeRepo) -> None:  # DAT-06
    db_bytes(tmp_path / "first", DbFile.APP, Program.APP, 1)
    first = DataSync(repo, tmp_path / "first", Program.APP)
    first.push(DbFile.APP)
    second = DataSync(repo, tmp_path / "second", Program.APP)
    second.pull(DbFile.APP)
    db_bytes(tmp_path / "second", DbFile.APP, Program.APP, 4)
    second.push(DbFile.APP)
    db_bytes(tmp_path / "first", DbFile.APP, Program.APP, 1)
    assert first.push(DbFile.APP) is PushResult.RELOADED
    assert note_count(tmp_path / "first", DbFile.APP, Program.APP) == 5


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def test_pusher_waits_for_ordinary_writes_and_pushes_decisions_at_once() -> None:  # DAT-01
    pushes: list[float] = []
    clock = Clock()
    pusher = Pusher(lambda: pushes.append(clock.now), clock)
    pusher.request()
    assert pusher.unsynced and not pusher.tick()
    clock.now = DELAY_SECONDS
    assert pusher.tick() and not pusher.unsynced
    pusher.request(urgent=True)
    assert pushes == [DELAY_SECONDS, DELAY_SECONDS] and not pusher.unsynced


def test_failed_push_stays_unsynced_and_is_retried(tmp_path: Path, repo: FakeRepo) -> None:  # DAT-02
    db_bytes(tmp_path / "app", DbFile.APP, Program.APP, 1)
    sync = DataSync(repo, tmp_path / "app", Program.APP)
    repo.fail_uploads = 1
    pusher = Pusher(lambda: sync.push(DbFile.APP))
    pusher.request(urgent=True)
    assert pusher.unsynced and "ConnectionError" in (pusher.last_error or "")
    assert pusher.tick() and not pusher.unsynced and pusher.last_error is None
    assert repo.head_sha("app.db") is not None


def github_with(handler: httpx.MockTransport) -> GitHubRepo:
    return GitHubRepo("owner/data", "token-for-tests", httpx.Client(transport=handler))


def test_github_repo_downloads_by_blob_sha_and_retries_a_dropped_connection() -> None:
    calls = {"blob": 0}

    def handle(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer token-for-tests"
        if "/git/blobs/abc" in request.url.path:
            calls["blob"] += 1
            if calls["blob"] == 1:
                raise httpx.RemoteProtocolError("peer closed connection")
            return httpx.Response(200, content=b"bytes")
        return httpx.Response(200, json={"sha": "abc"})

    remote = github_with(httpx.MockTransport(handle)).download("app.db")
    assert remote is not None and (remote.content, remote.sha) == (b"bytes", "abc") and calls["blob"] == 2


def test_github_repo_treats_404_as_missing_and_409_as_conflict() -> None:
    missing = github_with(httpx.MockTransport(lambda request: httpx.Response(404)))
    assert missing.head_sha("app.db") is None and missing.download("app.db") is None
    conflict = github_with(httpx.MockTransport(lambda request: httpx.Response(409)))
    with pytest.raises(PushConflict):
        conflict.upload("app.db", b"new", "old-sha")
