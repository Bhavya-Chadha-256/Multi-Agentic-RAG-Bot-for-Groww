"""Post-retrieval relevance gate (task 2.6): a translation of lib/relevanceGate.ts.

If no chunk clears the threshold, the question is a corpus miss, and the reply names every document
searched. The capstone adds a second, lower threshold: between the two is the grey band, where a small
model checks sufficiency (Phase 3).
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from typing import Literal

from rag.retriever import RetrievedChunk

DEFAULT_RELEVANCE_THRESHOLD = 0.75  # the nutrition bot's working value


@dataclass(frozen=True)
class GateResult:
    passed: bool
    relevant_chunks: list[RetrievedChunk]
    searched_documents: list[str]


def get_searched_documents(conn: sqlite3.Connection) -> list[str]:
    """Indexed documents for the "not covered" reply. Publishers with many pages become one entry."""
    rows = conn.execute("SELECT name, publisher FROM sources WHERE chunk_count > 0 ORDER BY id").fetchall()
    by_publisher: dict[str, list[str]] = {}
    for name, publisher in rows:
        by_publisher.setdefault(publisher, []).append(name)
    single, grouped = [], []
    for publisher, names in by_publisher.items():
        short = (re.search(r"\(([^)]+)\)\s*$", publisher) or [None, publisher])[1]
        if len(names) > 2:
            grouped.append(f"{len(names)} {short} pages")
        else:
            single.extend(f"{name} ({short})" for name in names)
    return single + grouped


def relevance_gate(
    chunks: list[RetrievedChunk],
    searched_documents: list[str],
    threshold: float = DEFAULT_RELEVANCE_THRESHOLD,
) -> GateResult:
    relevant = [chunk for chunk in chunks if chunk.similarity_score >= threshold]
    return GateResult(bool(relevant), relevant, searched_documents)


def gate_band(top_score: float | None, high: float, low: float) -> Literal["pass", "grey", "fail"]:
    """At or above high passes; below low fails; in between is the grey band (EdgeCase RAG-04)."""
    if top_score is None or top_score < low:
        return "fail"
    return "pass" if top_score >= high else "grey"


def build_corpus_miss_response(searched_documents: list[str]) -> str:
    """The fallback template, naming the documents checked (ProblemStatement "Templates")."""
    return (
        "I can share only facts from official documents, and I couldn't find this in the ones I checked: "
        f"{'; '.join(searched_documents)}. Please contact Groww support in the app for help."
    )
