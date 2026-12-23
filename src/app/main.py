"""Entry point: shared frame, then the chosen screen. The app is open to anyone with the link."""

from __future__ import annotations

import functools
import os
import sqlite3
import time
from pathlib import Path

import streamlit

from agents import queue
from app.cost_page import main_usage
from app.data import app_conn, count_waiting_actions, pipeline_conn
from app.explainers_page import copy_new_drafts
from app.frame import show_header
from app.runtime import Runtime, build_runtime
from app.screens import build_navigation
from store.files import DbFile
from store.github import GitHubRepo

REPO = Path(__file__).resolve().parents[2]
MCP_CONFIG = REPO / "config" / "mcp.yaml"
REFRESH_SECONDS = 600


def secret(name: str) -> str | None:
    """Read a setting from the environment first, then from Streamlit secrets."""
    if os.environ.get(name):
        return os.environ[name]
    try:
        value = streamlit.secrets.get(name)
    except (FileNotFoundError, streamlit.errors.StreamlitSecretNotFoundError):
        return None
    return str(value) if value else None


def make_gateway_factory() -> object | None:
    """The MCP gateway, only when its token is set. Imported here: the app, not the jobs, talks to MCP."""
    token = secret("MCP_AUTH_TOKEN")
    if not token:
        return None
    os.environ.setdefault("MCP_AUTH_TOKEN", token)
    from pulse.deliver.mcp_client import load_mcp_config, open_gateway

    return functools.partial(open_gateway, load_mcp_config(MCP_CONFIG))


@streamlit.cache_resource
def get_runtime(folder: str, data_repo: str | None, token: str | None) -> Runtime:
    repo = GitHubRepo(data_repo, token) if data_repo and token else None
    runtime = build_runtime(Path(folder), repo)
    runtime.gateway_factory = make_gateway_factory()
    if runtime.pusher:
        runtime.pusher.start()
    return runtime


def refresh_pipeline(runtime: Runtime, *, force: bool = False) -> None:
    """Fetch pipeline.db again every 10 minutes, or when asked; skipped if its SHA is unchanged."""
    last = streamlit.session_state.get("pipeline_checked", 0.0)
    if runtime.sync is None or (not force and time.time() - last < REFRESH_SECONDS):
        return
    streamlit.session_state["pipeline_checked"] = time.time()
    try:
        runtime.sync.pull(DbFile.PIPELINE)
    except Exception as error:  # noqa: BLE001 - keep the old copy and say so
        streamlit.warning(f"Could not refresh data from the data repo: {type(error).__name__}")


def report_state(folder: Path) -> str:
    """The latest weekly report's week and state, as the header shows it ("W51: approved")."""
    from app.overview_page import latest_pulse, pulse_status

    app, pipe = app_conn(folder), pipeline_conn(folder)
    try:
        pulse = latest_pulse(pipe)
        if pulse is None:
            return "none yet"
        status = pulse_status(app, pulse["id"], pulse["passed"])
        return f"{pulse['week'][-3:]}: {'waiting for approval' if status == 'pending' else status}"
    finally:
        app.close()
        if pipe is not None:
            pipe.close()


def count_needs_you(folder: Path) -> int:
    """Account questions waiting for a person's reply, for the Questions page's label."""
    conn = app_conn(folder)
    try:
        return queue.count_needs_you(conn)
    except sqlite3.OperationalError:
        return 0
    finally:
        conn.close()


def run() -> None:
    streamlit.set_page_config(page_title="Groww support and product pulse", layout="wide")
    folder = secret("DATA_DIR") or ".data"
    token = secret("DATA_REPO_TOKEN") or secret("GITHUB_TOKEN")
    runtime = get_runtime(folder, secret("DATA_REPO"), token)
    if runtime.gateway_factory is None:  # the runtime is cached; a token added later still counts
        runtime.gateway_factory = make_gateway_factory()
    with streamlit.sidebar:
        force = streamlit.button("Refresh data", help="Fetch the latest job results from the data repo.")
    refresh_pipeline(runtime, force=force)
    copy_new_drafts(runtime)
    pending = count_waiting_actions(runtime.folder)
    main = main_usage(runtime.folder)
    show_header(
        runtime.notes,
        unsynced=runtime.unsynced,
        pending=pending,
        last_run=report_state(runtime.folder),
        usage=(main.requests, main.request_limit),
    )
    streamlit.navigation(build_navigation(runtime, secret, pending, count_needs_you(runtime.folder))).run()
