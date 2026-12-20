"""The daily job, 06:30 IST: fetch new reviews, ingest and scrub them, classify them.

    python -m jobs.daily

Fetches only reviews newer than the newest stored one. Classification runs on gpt-oss-20b when
LLM_LIVE is on; until then it stops cleanly and the job still succeeds (EdgeCase LLM-11).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from jobs.common import data_dir, job_llm, job_settings, open_pipeline, today_ist, waiting_note
from pulse.acquire.app_store_feed import AppStoreFeedClient
from pulse.acquire.play_store import PlayStoreClient
from pulse.acquire.raw_export import write_raw_export
from pulse.config import Settings
from pulse.ingest.file_import import FileImportSource
from pulse.llm.providers import activity
from pulse.pipeline import RunOptions, run_pipeline
from pulse.store import Store
from pulse.timeutil import resolve_window, window_bounds_utc


@dataclass
class FetchSummary:
    since: datetime
    fetched: dict[str, int]


def fetch_start(settings: Settings, store: Store, now: datetime) -> datetime:
    today = now.astimezone(UTC).date()
    window = resolve_window(today, settings.window.weeks, settings.window.timezone)
    start = window_bounds_utc(window)[0]
    newest = store.latest_posted_at()
    if newest is None:
        return start
    return max(start, newest if newest.tzinfo else newest.replace(tzinfo=UTC))


def fetch_new(settings: Settings, store: Store, now: datetime, clients: dict | None = None) -> FetchSummary:
    """Fetch from each enabled store into raw CSV files, which ingest then reads and scrubs."""
    since = fetch_start(settings, store, now)
    clients = clients if clients is not None else default_clients(settings)
    fetched = {}
    for prefix, client in clients.items():
        reviews, _report = client.fetch(since)
        fetched[prefix] = len(reviews)
        if reviews:
            write_raw_export(reviews, Path(settings.paths.raw), prefix, now)
    return FetchSummary(since, fetched)


def default_clients(settings: Settings) -> dict:
    clients: dict = {}
    if settings.sources.play_store.enabled:
        play = settings.sources.play_store
        clients["play_store_feed"] = PlayStoreClient(
            settings.product.play_package,
            lang=play.lang,
            country=settings.product.storefront,
            max_reviews=play.max_reviews,
        )
    if settings.sources.app_store.enabled:
        clients["app_store_feed"] = AppStoreFeedClient(
            settings.product.app_store_id, storefront=settings.product.storefront
        )
    return clients


def run_daily(folder: Path, clients: dict | None = None) -> str:
    settings = job_settings(folder)
    store = open_pipeline(folder)
    now, today = today_ist(settings)
    summary = fetch_new(settings, store, now, clients)
    sources = [FileImportSource(Path(settings.paths.raw), Path(settings.paths.mappings))]
    llm = job_llm(settings, store, folder)
    with activity("daily_classification"):
        outcome = run_pipeline(
            settings,
            RunOptions(today=today, until_stage="classify"),
            store=store,
            sources=sources,
            llm=llm.llm,
        )
    lines = [
        f"Fetched since {summary.since:%Y-%m-%d %H:%M} UTC: {summary.fetched}",
        f"Run {outcome.run_id}: {outcome.status.value}",
    ]
    note = waiting_note(llm.client)
    if note:
        lines.append(note)
    return "\n".join(lines)


def main() -> int:
    print(run_daily(data_dir()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
