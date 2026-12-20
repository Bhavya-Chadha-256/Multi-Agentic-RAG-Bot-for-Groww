"""Build the question pipeline's services inside the app (Architecture section 9, "One way to call a model").

The app uses the analyser's LLM client with the provider layer: replay first, then live Groq only when
LLM_LIVE is on and the ledger allows. Calls are logged to app.db's llm_calls; the ledger counts both
files' logs. The client's rate limiter keeps its token counts in app.db's llm_usage.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from pathlib import Path

import numpy as np

from agents.pipeline import Services, load_source_info
from agents.records import AppStore
from agents.settings import load_agent_settings
from agents.templates import load_templates
from pulse.config import load_settings
from pulse.llm.client import GroqLLM
from pulse.llm.providers import Budget, Ledger, ProviderClient
from rag.embed import embed
from rag.retriever import ChunkIndex
from store.files import DbFile, Program, connect

PULSE_CONFIG = Path(__file__).resolve().parents[2] / "config" / "pulse.yaml"
ACTIVITY = "live_questions"


class AppUsage:
    """The two Store methods the rate limiter needs, on app.db's llm_usage table."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def add_llm_usage(self, day: str, model: str, tokens: int, requests: int = 1) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO llm_usage (day, model, tokens, requests) VALUES (?, ?, ?, ?) "
                "ON CONFLICT (day, model) DO UPDATE SET tokens = tokens + excluded.tokens, "
                "requests = requests + excluded.requests",
                (day, model, tokens, requests),
            )

    def llm_usage(self, day: str, model: str) -> tuple[int, int]:
        row = self.conn.execute(
            "SELECT tokens, requests FROM llm_usage WHERE day = ? AND model = ?", (day, model)
        ).fetchone()
        return (row[0], row[1]) if row else (0, 0)


def embed_query(text: str) -> np.ndarray:
    return embed([text])[0]


def build_llm(folder: Path) -> GroqLLM:
    app_conn = connect(folder, DbFile.APP, Program.APP)
    usage = [app_conn]
    if (folder / DbFile.PIPELINE.value).exists():
        usage.append(connect(folder, DbFile.PIPELINE, Program.APP))
    client = ProviderClient(app_conn, Ledger(Budget.load(), usage))
    return GroqLLM(load_settings(PULSE_CONFIG).llm, AppUsage(app_conn), client)


def build_services(
    folder: Path, store: AppStore, index: ChunkIndex, on_status: Callable[[str], None] = lambda label: None
) -> Services:
    pipeline = connect(folder, DbFile.PIPELINE, Program.APP)
    try:
        sources = load_source_info(pipeline)
    finally:
        pipeline.close()
    return Services(
        build_llm(folder),
        store,
        index,
        embed_query,
        sources,
        load_agent_settings(),
        load_templates(),
        on_status=on_status,
    )
