"""The data repo on GitHub, reached through its REST API.

A file is downloaded by its blob SHA, which works for files up to 100 MB, with retries on a dropped
connection: a 21 MB pipeline.db once failed mid-download. Checked against the real data repo on
2026-12-21: pipeline.db downloads and app.db uploads.
"""

from __future__ import annotations

import base64

import httpx

from store.sync import PushConflict, RemoteFile

API = "https://api.github.com"
ATTEMPTS = 3


class GitHubRepo:
    def __init__(self, repo: str, token: str, client: httpx.Client | None = None) -> None:
        self.repo = repo
        self.client = client or httpx.Client(timeout=120)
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
        if sha is None:
            return None
        url = f"{API}/repos/{self.repo}/git/blobs/{sha}"
        headers = {**self.headers, "Accept": "application/vnd.github.raw"}
        for attempt in range(ATTEMPTS):
            try:
                response = self.client.get(url, headers=headers)
                response.raise_for_status()
                return RemoteFile(response.content, sha)
            except httpx.TransportError:
                if attempt == ATTEMPTS - 1:
                    raise
        return None

    def upload(self, name: str, content: bytes, expected_sha: str | None) -> str:
        body = {"message": f"Update {name}", "content": base64.b64encode(content).decode("ascii")}
        if expected_sha:
            body["sha"] = expected_sha
        response = self.client.put(self._url(name), headers=self.headers, json=body)
        if response.status_code in (409, 422):
            raise PushConflict(f"{name} changed on the data repo since it was last read")
        response.raise_for_status()
        return response.json()["content"]["sha"]
