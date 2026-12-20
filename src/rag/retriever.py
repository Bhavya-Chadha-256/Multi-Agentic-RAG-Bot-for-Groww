"""Retrieval: query embedding, then cosine similarity over chunk vectors held in memory (task 2.6).

A Python translation of the nutrition bot's lib/retriever.ts, with the same names. Two changes for the
capstone: vectors are float32 blobs loaded once into one numpy matrix (task 2.7), and the search can be
filtered by source and fund.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field

import numpy as np

from guard.injection import detect
from rag.embed import DIMENSIONS, embed
from rag.settings import load_rag_settings


@dataclass(frozen=True)
class RetrievedChunk:
    chunk_id: str
    doc_id: int
    content: str
    document_name: str
    publisher: str
    year: str
    section_heading: str
    source_url: str
    similarity_score: float
    fund: str


@dataclass(frozen=True)
class RetrievalFilter:
    source_ids: frozenset[int] | None = None
    fund: str | None = None


@dataclass
class ChunkIndex:
    """Every chunk's vector in one matrix, with its metadata. Rebuilt only when pipeline.db changes."""

    rows: list[dict] = field(default_factory=list)
    matrix: np.ndarray = field(default_factory=lambda: np.zeros((0, DIMENSIONS), dtype=np.float32))

    @classmethod
    def from_db(cls, conn: sqlite3.Connection, allowed: frozenset[str] | None = None) -> ChunkIndex:
        """Every chunk except those the injection detector flags, unless config allows them (INJ-05)."""
        found = conn.execute(
            "SELECT c.id, c.source_id, c.text, s.name, s.publisher, "
            "COALESCE(c.doc_date, s.last_checked, ''), c.section, c.url, c.fund, c.embedding "
            "FROM chunks c JOIN sources s ON s.id = c.source_id ORDER BY c.id"
        ).fetchall()
        allowed = load_rag_settings().allowed_chunks if allowed is None else allowed
        found = [row for row in found if row[0] in allowed or not detect(row[2]).flagged]
        names = (
            "chunk_id",
            "doc_id",
            "content",
            "document_name",
            "publisher",
            "year",
            "section_heading",
            "source_url",
            "fund",
        )
        rows = [dict(zip(names, row[:9], strict=True)) for row in found]
        if not found:
            return cls()
        matrix = np.vstack([np.frombuffer(row[9], dtype=np.float32) for row in found])
        return cls(rows, matrix)

    def __len__(self) -> int:
        return len(self.rows)

    def following(self, chunk_id: str) -> dict | None:
        """The next chunk of the same document, or None. Chunk IDs are '<source>-<position>'."""
        if not hasattr(self, "_positions"):
            self._positions = {row["chunk_id"]: number for number, row in enumerate(self.rows)}
        number = self._positions.get(chunk_id)
        if number is None or number + 1 >= len(self.rows):
            return None
        after = self.rows[number + 1]
        return after if after["doc_id"] == self.rows[number]["doc_id"] else None

    def mask(self, where: RetrievalFilter | None) -> np.ndarray:
        keep = np.ones(len(self.rows), dtype=bool)
        if where and where.source_ids is not None:
            keep &= np.array([row["doc_id"] in where.source_ids for row in self.rows], dtype=bool)
        if where and where.fund and where.fund not in ("none", "multiple"):
            keep &= np.array(
                [row["fund"] in (where.fund, "none", "multiple") for row in self.rows], dtype=bool
            )
        return keep

    def search(
        self, vector: np.ndarray, k: int = 6, where: RetrievalFilter | None = None
    ) -> list[RetrievedChunk]:
        if not self.rows:
            return []
        scores = self.matrix @ np.asarray(vector, dtype=np.float32)
        scores = np.where(self.mask(where), scores, -np.inf)
        top = [index for index in np.argsort(-scores)[:k] if np.isfinite(scores[index])]
        return [RetrievedChunk(**self.rows[index], similarity_score=float(scores[index])) for index in top]


def retrieve_chunks(
    index: ChunkIndex, query: str, k: int = 6, where: RetrievalFilter | None = None
) -> list[RetrievedChunk]:
    """Embed the query with the same model as the index, then return the top k chunks."""
    return index.search(embed([query])[0], k, where)


def flagged_chunks(conn: sqlite3.Connection, allowed: frozenset[str] | None = None) -> list[tuple[str, str]]:
    """(chunk ID, what was flagged) for chunks left out of retrieval, for the Sources screen (INJ-05)."""
    allowed = load_rag_settings().allowed_chunks if allowed is None else allowed
    rows = conn.execute("SELECT id, text FROM chunks ORDER BY id").fetchall()
    return [
        (chunk_id, "; ".join(detect(text).hits))
        for chunk_id, text in rows
        if chunk_id not in allowed and detect(text).flagged
    ]
