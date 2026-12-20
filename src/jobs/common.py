"""What every scheduled job shares: the data folder, pipeline.db and the LLM.

Jobs write only pipeline.db and read app.db read-only. They never import MCP code (rule 3).
"""

from __future__ import annotations

import gzip
import os
import shutil
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from pulse.config import Settings, load_settings
from pulse.llm.client import GroqLLM
from pulse.llm.providers import Budget, Ledger, ProviderClient
from pulse.store import Store
from pulse.timeutil import today_in_tz
from store.files import DbFile, Program, connect
from store.migrations import migrate

REPO = Path(__file__).resolve().parents[2]
CONFIG = REPO / "config" / "pulse.yaml"
SNAPSHOT = REPO / "deploy" / "snapshot" / "pulse.db.gz"


def data_dir() -> Path:
    """The checked-out data repo in GitHub Actions, or ./data on a laptop."""
    return Path(os.environ.get("DATA_DIR", REPO / "data"))


def job_settings(folder: Path) -> Settings:
    """The analyser's settings, pointed at the data folder's pipeline.db."""
    settings = load_settings(CONFIG)
    paths = settings.paths.model_copy(update={"db": str(folder / DbFile.PIPELINE.value)})
    return settings.model_copy(update={"paths": paths})


def seed_pipeline(folder: Path, snapshot: Path | None = None) -> bool:
    """Create pipeline.db from the committed snapshot if it does not exist yet. True if seeded."""
    snapshot = snapshot or SNAPSHOT
    target = folder / DbFile.PIPELINE.value
    if target.exists():
        return False
    folder.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(".seeding")
    with gzip.open(snapshot, "rb") as source, partial.open("wb") as out:
        shutil.copyfileobj(source, out)
    partial.replace(target)
    return True


def open_pipeline(folder: Path) -> Store:
    """pipeline.db, seeded if missing and migrated to the current schema."""
    seed_pipeline(folder)
    store = Store(folder / DbFile.PIPELINE.value)
    migrate(store.conn, DbFile.PIPELINE, Program.JOBS)
    return store


def app_db_readonly(folder: Path) -> sqlite3.Connection | None:
    """app.db for reading (questions, and its share of today's Groq usage), if it exists yet."""
    try:
        return connect(folder, DbFile.APP, Program.JOBS)
    except FileNotFoundError:
        return None


@dataclass
class JobLLM:
    llm: GroqLLM
    client: ProviderClient


def job_llm(settings: Settings, store: Store, folder: Path) -> JobLLM:
    usage = [store.conn]
    app_conn = app_db_readonly(folder)
    if app_conn is not None:
        usage.append(app_conn)
    client = ProviderClient(store.conn, Ledger(Budget.load(), usage))
    return JobLLM(GroqLLM(settings.llm, store, client), client)


def today_ist(settings: Settings) -> datetime:
    return datetime.now(UTC), today_in_tz(settings.window.timezone, datetime.now(UTC))


def waiting_note(client: ProviderClient) -> str | None:
    """Explain a stop caused by LLM_LIVE being off or the ledger, or None if nothing was refused."""
    if not client.refused:
        return None
    pending = client.conn.execute("SELECT COUNT(*) FROM llm_pending").fetchone()[0]
    return (
        f"Stopped before {client.refused} live LLM call(s): LLM_LIVE is off or the Groq ledger "
        f"has no allocation left. {pending} prompt(s) wait for a rehearsal answer "
        "(python -m jobs.rehearsal export)."
    )
