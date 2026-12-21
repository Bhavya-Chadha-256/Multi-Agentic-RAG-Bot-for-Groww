"""Agentic retrieval: up to 3 rounds of search, gate and replan (task 3.6; Architecture "Retrieval rounds").

The default plan comes from the topic-to-source map in config/sources.yaml: round 1 searches the sources
tagged with the question's topic, and the next step searches every source in the fund's scope. On the
2026-12-21 golden tuning rows, topic sources first found the expected source in 58 of 62 rows, against
54 for the whole corpus.

Fund scope (EdgeCase RTE-06, RTE-07): one fund searches that fund's sources plus those covering all or no
funds; "multiple" searches only sources covering every scheme (the KIM, the factsheet); "none" searches the
general sources. The scope never changes between rounds (RAG-06).

The gate: at or above the high threshold passes with no model call; below the low threshold fails; in
between, one small-model call checks sufficiency (RAG-04). After a miss the planner picks the next move:
another source, a rewritten query, or stop. A choice that is not in config, or already tried, is replaced
by the next step of the default plan, and the round still counts (RAG-05). After 3 failed rounds the
caller uses the fallback naming every document searched (RAG-07).

The model calls are passed in (`Planner`), because rag/ may not import agents/.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from typing import Protocol

import numpy as np

from rag.relevance_gate import gate_band
from rag.retriever import ChunkIndex, RetrievalFilter, RetrievedChunk
from rag.sources import Source

MAX_ROUNDS = 3
TOP_K = 6
DRAFT_CHUNKS = 3
TOPIC_BOOST = 0.02  # added for ranking only; the gate always sees the raw cosine score
FUND_BOOST = 0.03  # ranking only: the named fund's own documents beat the multi-scheme KIM
GROWW_BOOST = 0.05  # ranking only: "on Groww" is answered first by Groww's own short help pages
GROWW_NAMED = re.compile(r"\bgroww\b", re.IGNORECASE)
MIN_CHUNK_CHARS = 80  # a title or heading alone holds no fact, yet scores high
CANDIDATE_LIMIT = 20


@dataclass(frozen=True)
class Scope:
    label: str
    source_ids: frozenset[int]


@dataclass(frozen=True)
class Move:
    kind: str  # source, rewrite or stop
    source_id: int = 0
    query: str = ""


@dataclass(frozen=True)
class Query:
    text: str
    topic: str
    fund: str
    topic_terms: tuple[str, ...] = ()
    about_groww: bool = (
        False  # explainers answer confusions in Groww app reviews, so they count as naming Groww
    )


@dataclass
class Round:
    number: int
    scope: str
    query: str
    top_score: float
    band: str
    passed: bool
    move: str = ""


@dataclass
class RetrievalResult:
    passed: bool
    chunks: list[RetrievedChunk]
    rounds: list[Round] = field(default_factory=list)
    searched: list[int] = field(default_factory=list)


class Planner(Protocol):
    def enough(self, question: str, chunks: list[RetrievedChunk]) -> bool: ...

    def next_move(self, query: Query, tried: list[str], candidates: list[dict]) -> Move: ...


def fund_scope(sources: Sequence[Source], fund: str) -> frozenset[int]:
    if fund == "multiple":
        return frozenset(item.id for item in sources if item.fund == "multiple")
    if fund in ("none", ""):
        return frozenset(item.id for item in sources if item.fund == "none")
    return frozenset(item.id for item in sources if item.fund in (fund, "multiple", "none"))


def merged(first: list[RetrievedChunk], second: list[RetrievedChunk]) -> list[RetrievedChunk]:
    """Both lists, each chunk once, best raw score first (the gate reads the first one)."""
    seen = {chunk.chunk_id: chunk for chunk in [*first, *second]}
    return sorted(seen.values(), key=lambda chunk: chunk.similarity_score, reverse=True)


def default_plan(sources: Sequence[Source], topic: str, fund: str) -> list[Scope]:
    """The fund's own documents on the topic, then general documents on the topic, then the whole scope.

    For "exit load of HDFC Mid Cap" that is the scheme page, KIM and factsheet first, then the AMFI and
    SEBI pages on exit loads, then everything in scope (ProblemStatement "Default plan")."""
    scope = fund_scope(sources, fund)
    tagged = frozenset(item.id for item in sources if topic in item.topics) & scope
    own = frozenset(item.id for item in sources if item.id in tagged and item.fund != "none")
    steps = [Scope("the fund's documents on this topic", own), Scope("topic sources", tagged),
             Scope("all sources for this fund", scope)]  # fmt: skip
    plan: list[Scope] = []
    for step in steps:
        if step.source_ids and all(step.source_ids != kept.source_ids for kept in plan):
            plan.append(step)
    return plan


@dataclass(frozen=True)
class Searcher:
    index: ChunkIndex
    embed_query: Callable[[str], np.ndarray]

    def search(self, query: Query, scope: Scope) -> tuple[list[RetrievedChunk], float]:
        """Top chunks, ranked with a small boost for the topic's words, and the best raw score."""
        fund = query.fund if query.fund not in ("none", "multiple") else None
        vector = self.embed_query(query.text)
        found = self.index.search(vector, TOP_K * 4, RetrievalFilter(scope.source_ids, fund))
        groww = query.about_groww or bool(GROWW_NAMED.search(query.text))
        if groww:  # Groww's help pages are short, so long legal passages outscore them; fetch theirs too
            found = merged(found, self.groww_chunks(vector, scope, fund))
        found = [chunk for chunk in found if len(chunk.content.strip()) >= MIN_CHUNK_CHARS]
        if not found:
            return [], 0.0
        terms = [term.lower() for term in query.topic_terms]

        def ranked(chunk: RetrievedChunk) -> float:
            text = f"{chunk.document_name}\n{chunk.content}".lower()  # a help page's title is its question
            boost = TOPIC_BOOST if any(term in text for term in terms) else 0.0
            boost += GROWW_BOOST if groww and chunk.publisher.startswith("Groww") else 0.0
            return chunk.similarity_score + boost + (FUND_BOOST if fund and chunk.fund == fund else 0.0)

        top = sorted(found, key=ranked, reverse=True)[:TOP_K]
        return [self.with_next(chunk) for chunk in top[:DRAFT_CHUNKS]] + top[DRAFT_CHUNKS:], found[
            0
        ].similarity_score

    def groww_chunks(self, vector: np.ndarray, scope: Scope, fund: str | None) -> list[RetrievedChunk]:
        own = frozenset(row["doc_id"] for row in self.index.rows if row["publisher"].startswith("Groww"))
        ids = own if scope.source_ids is None else own & scope.source_ids
        return self.index.search(vector, TOP_K, RetrievalFilter(ids, fund)) if ids else []

    def with_next(self, chunk: RetrievedChunk) -> RetrievedChunk:
        """The chunk with the next one of its document appended: a fact often sits just past a heading
        (the factsheet's "HDFC Mid Cap Fund" page start, then its benchmark). Trimming keeps it short."""
        after = self.index.following(chunk.chunk_id)
        return replace(chunk, content=f"{chunk.content}\n{after['content']}") if after else chunk


@dataclass
class RetrievalRun:
    """One question's retrieval: the plan, the rounds so far and the sources already searched."""

    searcher: Searcher
    planner: Planner
    sources: Sequence[Source]
    thresholds: tuple[float, float]  # high, low
    plan: list[Scope] = field(default_factory=list)
    tried: list[int] = field(default_factory=list)
    plan_step: int = 0

    def names(self, ids: Sequence[int]) -> list[str]:
        by_id = {item.id: item.name for item in self.sources}
        return [by_id[source_id] for source_id in ids if source_id in by_id]

    def candidates(self, query: Query) -> list[dict]:
        scope = fund_scope(self.sources, query.fund)
        left = [item for item in self.sources if item.id in scope and item.id not in self.tried]
        return [{"id": item.id, "name": item.name} for item in left[:CANDIDATE_LIMIT]]

    def next_plan_scope(self) -> Scope | None:
        self.plan_step += 1
        return self.plan[self.plan_step] if self.plan_step < len(self.plan) else None

    def apply(self, move: Move, query: Query, scope: Scope) -> tuple[Query, Scope | None]:
        """The query and scope for the next round, or no scope to stop. Invalid choices fall back (RAG-05)."""
        if move.kind == "stop":  # code overrides: a broader step of the default plan is tried first (RAG-12)
            return query, self.next_plan_scope()
        if move.kind == "rewrite" and move.query.strip():
            return Query(move.query.strip(), query.topic, query.fund, query.topic_terms), scope
        allowed = {item["id"] for item in self.candidates(query)}
        if move.kind == "source" and move.source_id in allowed:
            return query, Scope(f"source {move.source_id}", frozenset({move.source_id}))
        return query, self.next_plan_scope() or scope

    def gate(self, query: Query, chunks: list[RetrievedChunk], top: float) -> tuple[str, bool]:
        band = gate_band(top if chunks else None, *self.thresholds)
        if band == "grey":
            return band, self.planner.enough(query.text, chunks[:DRAFT_CHUNKS])
        return band, band == "pass"

    def record_search(self, scope: Scope) -> None:
        self.tried.extend(sorted(scope.source_ids - set(self.tried)))

    def run(self, query: Query) -> RetrievalResult:
        self.plan = default_plan(self.sources, query.topic, query.fund)
        result = RetrievalResult(False, [])
        scope: Scope | None = self.plan[0]
        for number in range(1, MAX_ROUNDS + 1):
            chunks, top = self.searcher.search(query, scope)
            self.record_search(scope)
            band, passed = self.gate(query, chunks, top)
            result.rounds.append(Round(number, scope.label, query.text, round(top, 4), band, passed))
            if passed:
                result.passed, result.chunks = True, chunks[:DRAFT_CHUNKS]
                break
            if number == MAX_ROUNDS:
                break
            move = self.planner.next_move(query, self.names(self.tried), self.candidates(query))
            result.rounds[-1].move = move.kind
            query, scope = self.apply(move, query, scope)
            if scope is None:
                break
        result.searched = list(self.tried)
        return result
