"""Entry point: password gate, shared frame, then the chosen screen."""

from __future__ import annotations

import os
from pathlib import Path

import streamlit

from app.frame import show_header
from app.gate import signed_in
from app.runtime import Runtime, build_runtime
from app.screens import build_navigation
from store.github import GitHubRepo


def secret(name: str) -> str | None:
    """Read a setting from the environment first, then from Streamlit secrets."""
    if os.environ.get(name):
        return os.environ[name]
    try:
        return streamlit.secrets.get(name)
    except (FileNotFoundError, streamlit.errors.StreamlitSecretNotFoundError):
        return None


@streamlit.cache_resource
def get_runtime(folder: str, data_repo: str | None, token: str | None) -> Runtime:
    repo = GitHubRepo(data_repo, token) if data_repo and token else None
    runtime = build_runtime(Path(folder), repo)
    if runtime.pusher:
        runtime.pusher.start()
    return runtime


def run() -> None:
    streamlit.set_page_config(page_title="Groww support and product pulse", layout="wide")
    if not signed_in(secret("APP_PASSWORD")):
        return
    folder = secret("DATA_DIR") or ".data"
    runtime = get_runtime(folder, secret("DATA_REPO"), secret("GITHUB_TOKEN"))
    show_header(runtime.notes, unsynced=runtime.unsynced)
    streamlit.navigation(build_navigation(runtime)).run()
