"""Retrieval-only evaluation and threshold tuning (Implementation task 2.11; Evaluation E02).

No model is called: each golden row's question is embedded, searched with its expected fund, and scored
on whether its expected source is in the top 6. Thresholds are suggested from train and validation rows
only; test rows are never read here.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from rag.embed import embed
from rag.retriever import ChunkIndex, RetrievalFilter

GOLDEN = Path(__file__).resolve().parents[2] / "evals" / "golden" / "golden_set.csv"
TUNING_SPLITS = frozenset({"train", "validation"})


@dataclass(frozen=True)
class RowResult:
    test_id: str
    route: str
    expected_sources: frozenset[int]
    top_sources: list[int]
    top_score: float

    @property
    def expected_source(self) -> int | None:
        return min(self.expected_sources) if self.expected_sources else None

    @property
    def hit(self) -> bool:
        return bool(self.expected_sources & set(self.top_sources))


def tuning_rows(path: Path = GOLDEN) -> list[dict]:
    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    return [row for row in rows if row["test_set"] in TUNING_SPLITS and row["loop"] == "response"]


def score_rows(index: ChunkIndex, rows: list[dict], k: int = 6) -> list[RowResult]:
    questions = [row["user_input"] for row in rows]
    vectors = embed(questions)
    results = []
    for row, vector in zip(rows, vectors, strict=True):
        fund = row.get("expected_fund") or None
        top = index.search(vector, k, RetrievalFilter(fund=fund))
        expected = frozenset(
            int(part) for part in row.get("expected_source", "").split("|") if part.strip().isdigit()
        )
        results.append(
            RowResult(
                row["test_id"],
                row["expected_route"],
                expected,
                [chunk.doc_id for chunk in top],
                top[0].similarity_score if top else 0.0,
            )
        )
    return results


def hit_rate(results: list[RowResult]) -> tuple[int, int]:
    scored = [result for result in results if result.expected_source is not None]
    return sum(result.hit for result in scored), len(scored)


def suggest_thresholds(results: list[RowResult]) -> dict:
    """High: the score above which nearly every answerable row's correct source is found (no LLM check
    needed). Low: below the lowest answerable top score, so no answerable row is failed outright."""
    answerable = np.array([r.top_score for r in results if r.route == "fact" and r.hit])
    uncovered = np.array([r.top_score for r in results if r.route == "out_of_scope"])
    if len(answerable) == 0:
        return {"high": None, "low": None, "answerable": 0, "uncovered": int(len(uncovered))}
    low = float(np.floor(answerable.min() * 100) / 100)
    high = float(
        np.ceil(max(np.percentile(answerable, 25), uncovered.max() if len(uncovered) else 0) * 100) / 100
    )
    return {
        "high": max(high, low),
        "low": low,
        "answerable": int(len(answerable)),
        "uncovered": int(len(uncovered)),
        "answerable_scores": [round(float(score), 3) for score in sorted(answerable)],
        "uncovered_scores": [round(float(score), 3) for score in sorted(uncovered)],
    }
