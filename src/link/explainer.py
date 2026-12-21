"""Write an explainer from corpus chunks (task 4.4 weekly step 6; task 4.8 the Draft explainer button).

Facts come from retrieval over the official corpus, never from reviews. The large model writes at most 6
bullets and picks 2 passages from 2 documents as sources; code renders the links and checks everything
(guard/explainer.py). An invalid answer is retried once with its problems; a second failure, no clear
confusion, or no passage above the gate's low threshold means no explainer (EdgeCase EXP-08). A spent
budget propagates, so the caller can stop cleanly.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

import numpy as np
from pydantic import BaseModel

from guard.explainer import check_explainer
from guard.reply import Supporting
from pulse.llm.schema import DailyBudgetExhausted, LLMError, LLMRequest
from rag.agentic import Query, Scope, Searcher, default_plan
from rag.prompt_files import load_agent_prompt
from rag.retriever import ChunkIndex, RetrievedChunk
from rag.sources import Source

PASSAGES = 6
WHOLE_SCOPE = "all sources for this fund"  # the default plan's last, widest step
PASSAGE_CHARS = 1000  # about 250 tokens each


class ExplainerOut(BaseModel):
    found: bool
    title: str
    bullets: list[str]
    source_chunk_ids: list[str]


@dataclass(frozen=True)
class ExplainerSpec:
    """What to explain: the week's confusion or a repeated question."""

    draft_id: str
    iso_week: str
    topic: str
    fund: str
    question: str
    theme_id: str | None = None
    group_id: str | None = None
    evidence_review_ids: tuple[str, ...] = ()


@dataclass
class ExplainerDraft:
    spec: ExplainerSpec
    title: str
    bullets: list[str]
    source_urls: list[str]
    source_ids: list[int]
    source_hashes: list[str] = field(default_factory=list)
    prompt_version: str = ""


@dataclass(frozen=True)
class ExplainerInputs:
    index: ChunkIndex
    embed_query: Callable[[str], np.ndarray]
    sources: Sequence[Source]
    hashes: Mapping[int, str]
    low_threshold: float


PER_SOURCE = 4  # of the PASSAGES, so a second source always gets in


def varied(ranked: list[RetrievedChunk]) -> list[RetrievedChunk]:
    """The best passages, at most PER_SOURCE from one document."""
    kept: list[RetrievedChunk] = []
    for chunk in ranked:
        if sum(other.doc_id == chunk.doc_id for other in kept) < PER_SOURCE:
            kept.append(chunk)
    return kept[:PASSAGES]


def passages_above(searcher: Searcher, query: Query, scope: Scope, low: float) -> dict[str, RetrievedChunk]:
    chunks, top = searcher.search(query, scope)
    return {chunk.chunk_id: chunk for chunk in chunks} if top >= low else {}


def retrieve(inputs: ExplainerInputs, spec: ExplainerSpec) -> list[RetrievedChunk]:
    """The top passages for the topic: the fund's documents first, then general ones on the topic."""
    searcher = Searcher(inputs.index, inputs.embed_query)
    query = Query(spec.question, spec.topic, spec.fund, about_groww=True)
    plan = default_plan(inputs.sources, spec.topic, spec.fund)
    on_topic = [scope for scope in plan if scope.label != WHOLE_SCOPE]  # unrelated help pages crowd it out
    found: dict[str, RetrievedChunk] = {}
    for scope in on_topic[:2]:
        found.update(passages_above(searcher, query, scope, inputs.low_threshold))
    used = {chunk.doc_id for chunk in found.values()}
    if len(used) < 2:  # an explainer cites two different sources: look in the rest of the scope too
        for scope in (scope for scope in plan if scope.label == WHOLE_SCOPE):
            rest = Scope(scope.label, frozenset(scope.source_ids) - used)
            found.update(passages_above(searcher, query, rest, inputs.low_threshold))
    return varied(sorted(found.values(), key=lambda chunk: chunk.similarity_score, reverse=True))


def payload(spec: ExplainerSpec, chunks: list[RetrievedChunk], fix: list[str]) -> str:
    passages = [
        {"id": chunk.chunk_id, "document": chunk.document_name, "text": chunk.content[:PASSAGE_CHARS]}
        for chunk in chunks
    ]
    body: dict = {"confusion": spec.question, "topic": spec.topic, "fund": spec.fund, "passages": passages}
    if fix:
        body["fix"] = fix
    return json.dumps(body, ensure_ascii=False)


def to_draft(
    out: ExplainerOut, spec: ExplainerSpec, chunks: list[RetrievedChunk]
) -> tuple[ExplainerDraft | None, list[str]]:
    by_id = {chunk.chunk_id: chunk for chunk in chunks}
    cited = [by_id[chunk_id] for chunk_id in out.source_chunk_ids if chunk_id in by_id]
    if len(cited) != len(out.source_chunk_ids):
        return None, ["a source id is not one of the passages"]
    urls = [chunk.source_url for chunk in cited]
    supporting = [Supporting(chunk.source_url, chunk.content) for chunk in chunks]
    problems = [issue.detail for issue in check_explainer(out.bullets, urls, supporting)]
    if problems:
        return None, problems
    draft = ExplainerDraft(
        spec,
        out.title.strip(),
        [bullet.strip() for bullet in out.bullets],
        urls,
        [chunk.doc_id for chunk in cited],
    )
    return draft, []


def write_explainer(llm: object, inputs: ExplainerInputs, spec: ExplainerSpec) -> ExplainerDraft | None:
    chunks = retrieve(inputs, spec)
    if not chunks:
        return None
    prompt = load_agent_prompt("explainer")
    fix: list[str] = []
    for _attempt in range(2):
        try:
            out = llm.structured(
                LLMRequest("explainer", prompt.text, payload(spec, chunks, fix), ExplainerOut)
            )
        except DailyBudgetExhausted:
            raise
        except LLMError:
            return None
        if not out.found:
            return None
        draft, fix = to_draft(out, spec, chunks)
        if draft is not None:
            draft.source_hashes = [inputs.hashes.get(source_id, "") for source_id in draft.source_ids]
            draft.prompt_version = prompt.version
            return draft
    return None


def explainer_row(draft: ExplainerDraft, created_at: str) -> dict:
    """The shared columns of explainer_drafts (pipeline.db) and explainers (app.db)."""
    spec = draft.spec
    return {
        "draft_id": spec.draft_id,
        "iso_week": spec.iso_week,
        "topic": spec.topic,
        "fund": spec.fund,
        "title": draft.title,
        "question": spec.question,
        "bullets": json.dumps(draft.bullets),
        "source_urls": json.dumps(draft.source_urls),
        "source_ids": json.dumps(draft.source_ids),
        "source_hashes": json.dumps(draft.source_hashes),
        "prompt_version": draft.prompt_version,
        "created_at": created_at,
    }


def save_weekly_draft(conn: object, draft: ExplainerDraft, created_at: str) -> None:
    row = explainer_row(draft, created_at)
    with conn:
        conn.execute(
            "INSERT OR REPLACE INTO explainer_drafts (id, iso_week, theme_id, topic, fund, title, question, "
            "bullets, source_urls, source_ids, source_hashes, evidence_review_ids, group_id, prompt_version, "
            "created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                row["draft_id"],
                row["iso_week"],
                draft.spec.theme_id,
                row["topic"],
                row["fund"],
                row["title"],
                row["question"],
                row["bullets"],
                row["source_urls"],
                row["source_ids"],
                row["source_hashes"],
                json.dumps(list(draft.spec.evidence_review_ids)),
                draft.spec.group_id,
                row["prompt_version"],
                row["created_at"],
            ),
        )


def button_spec(iso_week: str, topic: str, fund: str, question: str) -> ExplainerSpec:
    """The Draft explainer button's request for a repeated question (task 4.8)."""
    return ExplainerSpec(f"button-{iso_week}-{topic}-{fund}", iso_week, topic, fund, question)
