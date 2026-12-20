"""The answer cache (task 3.7; ProblemStatement "Pipeline" step 4.1; EdgeCase EXP-01 to EXP-03, PII-16).

A question reuses an approved reply, with no LLM call, when all of these hold:
- a past question with the same topic and fund scores 0.95 or more by cosine similarity;
- its draft was approved within the last 30 days (a rejected draft never counts, EXP-02);
- the cited source's content is unchanged since the draft was written (EXP-01);
- neither question came from an eval run.

The reused text is the final approved version, so a human edit carries over (EXP-03). It is stored without
the personal-data notice; the notice is added per question (PII-16). The reuse still goes to a human.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta

import numpy as np

SIMILARITY = 0.95
MAX_AGE = timedelta(days=30)


@dataclass(frozen=True)
class CachedReply:
    draft_id: int
    body: str
    citation_url: str | None
    footer_date: str | None
    section: str | None
    source_id: int | None
    source_hash: str | None
    similarity: float


@dataclass(frozen=True)
class CacheQuery:
    vector: np.ndarray
    topic: str
    fund: str
    now: datetime


CANDIDATES = """
SELECT d.id, d.body, d.citation_url, d.footer_date, d.section, d.source_id, d.source_hash, q.embedding
FROM drafts d JOIN questions q ON q.id = d.question_id
WHERE d.status = 'approved' AND d.route = 'rag' AND q.topic = ? AND q.fund = ? AND q.tag IS NULL
  AND q.embedding IS NOT NULL AND d.decided_at >= ?
ORDER BY d.decided_at DESC
"""


def find_cached(
    conn: sqlite3.Connection, query: CacheQuery, source_hashes: Mapping[int, str]
) -> CachedReply | None:
    """The best reusable approved reply, or None. `source_hashes` maps source ID to its current hash."""
    since = (query.now - MAX_AGE).isoformat(timespec="seconds")
    best: CachedReply | None = None
    for row in conn.execute(CANDIDATES, (query.topic, query.fund, since)).fetchall():
        if row[5] is not None and source_hashes.get(row[5]) != row[6]:
            continue  # EXP-01: the source changed after approval
        score = float(np.frombuffer(row[7], dtype=np.float32) @ np.asarray(query.vector, dtype=np.float32))
        if score >= SIMILARITY and (best is None or score > best.similarity):
            best = CachedReply(row[0], row[1], row[2], row[3], row[4], row[5], row[6], score)
    return best
