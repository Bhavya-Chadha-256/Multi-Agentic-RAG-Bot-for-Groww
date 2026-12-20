"""The daily source freshness check (task 5.4; ProblemStatement "Source freshness check"; EdgeCase 12).

For each source: fetch it, and if the raw file is the same as last time, only the last-checked date moves.
Otherwise parse it and compare a hash of the parsed text, so markup or adverts alone never count as a change
(SRC-01). A changed source is re-chunked and re-embedded; its explainers then count as needing review,
derived from the hash. A failed fetch, a block page or an unparseable file marks it check_failed and keeps
the good chunks (SRC-03, SRC-04, SRC-06). Hand-downloaded sources are skipped (SRC-07). A source that changes
three days running is marked noisy and keeps its last stable hash, so it stops triggering reviews (SRC-02).
A source removed from config loses its chunks (SRC-08). Fetch, parse and embed are passed in.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from rag.index import (
    CORPUS,
    FUND_PAGE_TYPES,
    Parsed,
    chunk_sources,
    drop_performance,
    embedding_text,
    insert_chunks,
    text_hash,
)
from rag.sources import Source

MIN_TEXT_CHARS = 100  # an absolute floor; short help answers are legitimately 300-500 characters
MIN_SHARE_OF_BEFORE = 0.3  # a page that shrinks to under 30% of its indexed text is suspect
NOISY_STREAK = 3
BLOCK_WORDS = re.compile(
    r"access denied|captcha|enable javascript|sign in to continue|request blocked|forbidden", re.IGNORECASE
)


@dataclass(frozen=True)
class Fetched:
    ok: bool
    path: Path | None = None
    raw_hash: str | None = None
    problem: str = ""


@dataclass(frozen=True)
class Outcome:
    source_id: int
    result: str  # unchanged, changed, noisy, failed, skipped, removed
    detail: str = ""


@dataclass(frozen=True)
class Tools:
    fetch: Callable[[Source], Fetched]
    parse: Callable[[Source, Path], str]
    embed: Callable[[list[str]], object]
    corpus: Path = CORPUS


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def sanity_problem(text: str, before: int) -> str:
    """A block page or a nearly empty page is not a new version of the source (SRC-03). `before` is the
    length of the text indexed for the source now."""
    size = len(text.strip())
    if size < MIN_TEXT_CHARS or (before and size < MIN_SHARE_OF_BEFORE * before):
        return f"only {size} characters of text (indexed now: {before})"
    if BLOCK_WORDS.search(text[:2000]) and size < 2_500:
        return "looks like a block page"
    return ""


def mark_failed(conn: sqlite3.Connection, source: Source, problem: str) -> Outcome:
    conn.execute(
        "UPDATE sources SET status = 'check_failed', problem = ?, last_attempt = ? WHERE id = ?",
        (problem[:200], now(), source.id),
    )
    return Outcome(source.id, "failed", problem)


def mark_unchanged(conn: sqlite3.Connection, source: Source, raw_hash: str | None, status: str) -> Outcome:
    stamp = now()
    conn.execute(
        "UPDATE sources SET status = ?, last_checked = ?, last_attempt = ?, "
        "raw_hash = COALESCE(?, raw_hash), "
        "change_streak = 0, problem = NULL WHERE id = ?",
        (status if status == "noisy" else "ok", stamp, stamp, raw_hash, source.id),
    )
    return Outcome(source.id, "unchanged")


def rechunk(conn: sqlite3.Connection, source: Source, text: str, tools: Tools) -> int:
    parsed_file = tools.corpus / "parsed" / f"{source.id:02d}.txt"
    parsed_file.parent.mkdir(parents=True, exist_ok=True)
    parsed_file.write_text(text, encoding="utf-8")  # the copied chunker reads the parsed text from here
    chunks = chunk_sources([Parsed(source, text, "ok", now())], tools.corpus)
    vectors = tools.embed([embedding_text(chunk) for chunk in chunks])
    conn.execute("DELETE FROM chunks WHERE source_id = ?", (source.id,))
    return insert_chunks(conn, chunks, vectors).get(source.id, 0)


def mark_changed(
    conn: sqlite3.Connection, source: Source, text: str, fetched: Fetched, tools: Tools
) -> Outcome:
    streak = (
        conn.execute("SELECT change_streak FROM sources WHERE id = ?", (source.id,)).fetchone()[0] or 0
    ) + 1
    count = rechunk(conn, source, text, tools)
    noisy = streak >= NOISY_STREAK
    stamp = now()
    conn.execute(
        "UPDATE sources SET status = ?, last_checked = ?, last_attempt = ?, raw_hash = ?, changed_at = ?, "
        "chunk_count = ?, change_streak = ?, problem = NULL, "
        "content_hash = CASE WHEN ? THEN content_hash ELSE ? END "
        "WHERE id = ?",
        (
            "noisy" if noisy else "ok",
            stamp,
            stamp,
            fetched.raw_hash,
            stamp,
            count,
            streak,
            noisy,
            text_hash(text),
            source.id,
        ),
    )
    return Outcome(source.id, "noisy" if noisy else "changed", f"{count} chunks")


def check_source(conn: sqlite3.Connection, source: Source, tools: Tools) -> Outcome:
    row = conn.execute(
        "SELECT status, raw_hash, content_hash FROM sources WHERE id = ?", (source.id,)
    ).fetchone()
    if row is None or row[0] in ("manual", "missing"):
        return Outcome(source.id, "skipped", "downloaded by hand" if row else "not indexed")
    fetched = tools.fetch(source)
    if not fetched.ok:
        return mark_failed(conn, source, fetched.problem or "fetch failed")
    if fetched.raw_hash and fetched.raw_hash == row[1]:
        return mark_unchanged(conn, source, None, row[0])
    try:
        text = tools.parse(source, fetched.path)
    except Exception as error:  # noqa: BLE001 - an unparseable file keeps the old chunks (SRC-06)
        return mark_failed(conn, source, f"could not parse: {type(error).__name__}")
    text = drop_performance(text) if source.type in FUND_PAGE_TYPES else text
    before = conn.execute(
        "SELECT COALESCE(SUM(LENGTH(text)), 0) FROM chunks WHERE source_id = ?", (source.id,)
    )
    problem = sanity_problem(text, before.fetchone()[0])
    if problem:
        return mark_failed(conn, source, problem)
    if text_hash(text) == row[2]:
        return mark_unchanged(conn, source, fetched.raw_hash, row[0])
    return mark_changed(conn, source, text, fetched, tools)


def remove_dropped(conn: sqlite3.Connection, sources: Sequence[Source]) -> list[Outcome]:
    """Sources no longer in config lose their chunks and their row (SRC-08)."""
    kept = {source.id for source in sources}
    gone = [row[0] for row in conn.execute("SELECT id FROM sources") if row[0] not in kept]
    for source_id in gone:
        conn.execute("DELETE FROM chunks WHERE source_id = ?", (source_id,))
        conn.execute("DELETE FROM sources WHERE id = ?", (source_id,))
    return [Outcome(source_id, "removed") for source_id in gone]


def run_freshness(conn: sqlite3.Connection, sources: Sequence[Source], tools: Tools) -> list[Outcome]:
    outcomes = []
    for source in sources:
        with conn:
            outcomes.append(check_source(conn, source, tools))
    with conn:
        outcomes += remove_dropped(conn, sources)
    return outcomes
