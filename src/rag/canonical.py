"""Canonical first: active explainers are checked before any search (task 4.7; EdgeCase EXP-04, EXP-07).

An explainer is used only when it is active, its cited sources are unchanged since it was written, it is
on the question's topic, it covers the question's fund or is general, and the question is close enough to
the explainer's own question. The reply then cites one of the explainer's two official links (EXP-12).
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import numpy as np

ACTIVE = "active"


def explainer_rows(conn: sqlite3.Connection, sql: str, args: tuple = ()) -> list[dict[str, Any]]:
    conn.row_factory = sqlite3.Row
    try:
        found = [dict(row) for row in conn.execute(sql, args).fetchall()]
    finally:
        conn.row_factory = None
    for row in found:
        for key in ("bullets", "source_urls", "source_ids", "source_hashes"):
            row[key] = json.loads(row[key])
    return found


def changed(row: dict[str, Any], hashes: Mapping[int, str]) -> bool:
    """True when a cited source's content differs from when the explainer was written (EXP-04)."""
    pairs = zip(row["source_ids"], row["source_hashes"], strict=False)
    return any(hashes.get(int(source_id), "") != digest for source_id, digest in pairs)


@dataclass(frozen=True)
class Lookup:
    topic: str
    fund: str
    vector: np.ndarray
    match: float


def find_active(conn: sqlite3.Connection, lookup: Lookup, hashes: Mapping[int, str]) -> dict[str, Any] | None:
    candidates = explainer_rows(
        conn,
        "SELECT * FROM explainers WHERE status = ? AND topic = ? AND fund IN (?, 'none')",
        (ACTIVE, lookup.topic, lookup.fund),
    )
    best, best_score = None, lookup.match
    query = np.asarray(lookup.vector, dtype=np.float32)
    for row in candidates:
        if changed(row, hashes) or row["embedding"] is None:
            continue
        score = float(np.frombuffer(row["embedding"], dtype=np.float32) @ query)
        if score >= best_score:
            best, best_score = row, score
    return best


def record_reuse(conn: sqlite3.Connection, explainer_id: int) -> None:
    conn.execute(
        "UPDATE explainers SET reuse_count = reuse_count + 1, last_used = ? WHERE id = ?",
        (datetime.now(UTC).isoformat(timespec="seconds"), explainer_id),
    )
