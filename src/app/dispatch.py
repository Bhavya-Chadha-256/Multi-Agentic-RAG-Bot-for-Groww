"""Start a scheduled job by hand, through GitHub's workflow_dispatch API."""

from __future__ import annotations

import httpx

API = "https://api.github.com"


def start_workflow(
    repo: str,
    token: str,
    workflow: str,
    inputs: dict[str, str] | None = None,
    client: httpx.Client | None = None,
) -> None:
    """Ask GitHub to run one workflow on main. Raises httpx.HTTPStatusError if GitHub refuses."""
    http = client or httpx.Client(timeout=30)
    response = http.post(
        f"{API}/repos/{repo}/actions/workflows/{workflow}/dispatches",
        headers={"Authorization": f"Bearer {token}", "X-GitHub-Api-Version": "2022-11-28"},
        json={"ref": "main", "inputs": inputs or {}},
    )
    response.raise_for_status()
