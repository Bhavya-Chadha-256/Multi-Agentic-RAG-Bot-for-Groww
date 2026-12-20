"""The data repo on GitHub, reached through the contents API.

Not yet exercised against GitHub itself: the tests use a mock transport. The first deploy
in Phase 0 is the real check, including that files of several megabytes upload.
"""

from __future__ import annotations

import base64

import httpx

from store.sync import PushConflict, RemoteFile

API = "https://api.github.com"


class GitHubRepo:
    def __init__(self, repo: str, token: str, client: httpx.Client | None = None) -> None:
        self.repo = repo
        self.client = client or httpx.Client(timeout=60)
        self.headers = {"Authorization": f"Bearer {token}", "X-GitHub-Api-Version": "2022-11-28"}

    def _url(self, name: str) -> str:
        return f"{API}/repos/{self.repo}/contents/{name}"

    def _get(self, name: str, accept: str) -> httpx.Response | None:
        response = self.client.get(self._url(name), headers={**self.headers, "Accept": accept})
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response

    def head_sha(self, name: str) -> str | None:
        response = self._get(name, "application/vnd.github.object+json")
        return response.json()["sha"] if response else None

    def download(self, name: str) -> RemoteFile | None:
        sha = self.head_sha(name)
        response = self._get(name, "application/vnd.github.raw") if sha else None
        return RemoteFile(response.content, sha) if response and sha else None

    def upload(self, name: str, content: bytes, expected_sha: str | None) -> str:
        body = {"message": f"Update {name}", "content": base64.b64encode(content).decode("ascii")}
        if expected_sha:
            body["sha"] = expected_sha
        response = self.client.put(self._url(name), headers=self.headers, json=body)
        if response.status_code in (409, 422):
            raise PushConflict(f"{name} changed on the data repo since it was last read")
        response.raise_for_status()
        return response.json()["content"]["sha"]
