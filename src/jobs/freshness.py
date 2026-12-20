"""The freshness job, 07:00 IST (Implementation task 5.4): re-check every corpus source.

    python -m jobs.freshness

Makes no LLM call. Fetches each source (the monthly Fund Facts PDF is read from its page each time,
EdgeCase SRC-05), then rag.freshness decides: unchanged, changed (re-chunked and re-embedded), failed,
noisy or skipped. It writes only pipeline.db.
"""

from __future__ import annotations

import json
import tempfile
from collections import Counter
from pathlib import Path

import httpx

from jobs.common import data_dir, open_pipeline
from rag.embed import embed
from rag.freshness import Fetched, Tools, run_freshness
from rag.index import load_script, parse_raw
from rag.sources import USER_AGENT, Source, fetch_factsheet, fetch_source, load_sources


def fetcher(client: httpx.Client, corpus: Path):  # noqa: ANN201 - returns the Tools.fetch callable
    def fetch(source: Source) -> Fetched:
        result = fetch_source(source, client, corpus)
        if not result.ok and not (result.problem or "").startswith(
            "HTTP 4"
        ):  # a dropped connection: once more
            result = fetch_source(source, client, corpus)
        if result.ok and source.type == "factsheet_index":  # the page names this month's PDF (SRC-05)
            page = corpus / "raw" / f"{source.id:02d}.{result.kind}"
            result = fetch_factsheet(page, client, corpus)
        if not result.ok:
            return Fetched(False, problem=result.problem or "fetch failed")
        return Fetched(True, corpus / "raw" / f"{source.id:02d}.{result.kind}", result.sha256)

    return fetch


def parser(corpus: Path):  # noqa: ANN201 - returns the Tools.parse callable
    script = load_script("parse_documents", corpus)
    return lambda source, path: parse_raw(script, path)


def main() -> int:
    store = open_pipeline(data_dir())
    headers = {"User-Agent": USER_AGENT, "Accept-Language": "en-IN,en;q=0.9"}
    with (
        tempfile.TemporaryDirectory() as folder,
        httpx.Client(headers=headers, timeout=60, follow_redirects=True) as client,
    ):
        corpus = Path(folder)
        outcomes = run_freshness(
            store.conn, load_sources(), Tools(fetcher(client, corpus), parser(corpus), embed, corpus)
        )
    print(json.dumps(dict(Counter(outcome.result for outcome in outcomes))))
    for outcome in outcomes:
        if outcome.result in ("failed", "changed", "noisy", "removed"):
            print(f"  source {outcome.source_id}: {outcome.result} {outcome.detail}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
