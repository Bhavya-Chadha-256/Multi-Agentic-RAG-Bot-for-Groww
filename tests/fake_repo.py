"""An in-memory stand-in for the data repo, for sync tests."""

from __future__ import annotations

import hashlib

from store.sync import PushConflict, RemoteFile


class FakeRepo:
    def __init__(self) -> None:
        self.files: dict[str, RemoteFile] = {}
        self.downloads = 0
        self.fail_uploads = 0

    def put(self, name: str, content: bytes) -> str:
        sha = hashlib.sha1(content, usedforsecurity=False).hexdigest()
        self.files[name] = RemoteFile(content, sha)
        return sha

    def head_sha(self, name: str) -> str | None:
        return self.files[name].sha if name in self.files else None

    def download(self, name: str) -> RemoteFile | None:
        self.downloads += 1
        return self.files.get(name)

    def upload(self, name: str, content: bytes, expected_sha: str | None) -> str:
        if self.fail_uploads:
            self.fail_uploads -= 1
            raise ConnectionError("data repo unreachable")
        if self.head_sha(name) != expected_sha:
            raise PushConflict(name)
        return self.put(name, content)
