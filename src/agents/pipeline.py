"""The question pipeline (task 3.10; ProblemStatement "Response loop"; Architecture section 7).

submit() redacts and stores a question; process() takes it from there:

    redact -> code hints -> orchestrator -> route
      refusal / fallback: a template, no further model call
      handover: an account question; the draft is a placeholder the support agent replaces
      fact: answer cache -> agentic retrieval (up to 3 rounds) -> drafter -> reviewer (one rewrite)

The raw question exists only inside submit() (rule 4). The status follows the stages. A spent model budget
(or LLM_LIVE off with no recorded answer) leaves the question waiting_for_budget; no step is skipped to
save calls. Every step appends a trace row.
"""

from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any

import numpy as np

from agents import records
from agents.drafter import Draft, DraftRequest, draft
from agents.orchestrator import Asked, Classification, classify
from agents.planner import LLMPlanner
from agents.prompt_guard import guard_flags
from agents.prompts import prompt_versions
from agents.records import AppStore, DraftRecord, TraceStep
from agents.reviewer import review
from agents.settings import AgentSettings
from agents.style import style_examples
from agents.templates import Citation, Templates, render, route_for, strip_notice
from guard.advice import advice_kind
from guard.hints import code_hints
from guard.injection import asks_nothing, detect
from guard.redact import Redaction, redact
from pulse.llm.schema import DailyBudgetExhausted, LLMSchemaError
from rag.agentic import Query, RetrievalRun, Searcher
from rag.cache import CacheQuery, find_cached
from rag.canonical import Lookup, find_active, record_reuse
from rag.embed import to_blob
from rag.retriever import ChunkIndex, RetrievedChunk

MAX_QUESTION_CHARS = 1000
FLAG_PII = "Flagged: personal data removed"
FLAG_UNVERIFIED = "Could not verify"
FLAG_CACHE = "Answer reused from an approved reply"
FLAG_EXPLAINER = "Explainer reused: {title}"
FLAG_INJECTION = "Flagged: possible prompt injection"
FLAG_HANDOVER = "Account question: write this reply yourself"


class QuestionRejected(ValueError):
    """Empty, or longer than 1,000 characters (EdgeCase RTE-12). Nothing is stored."""


@dataclass(frozen=True)
class SourceInfo:
    name: str
    publisher: str
    url: str
    last_checked: str
    content_hash: str


def load_source_info(conn: sqlite3.Connection) -> dict[int, SourceInfo]:
    rows = conn.execute(
        "SELECT id, name, publisher, COALESCE(url, ''), COALESCE(last_checked, ''), "
        "COALESCE(content_hash, '') "
        "FROM sources WHERE chunk_count > 0"
    ).fetchall()
    return {row[0]: SourceInfo(*row[1:]) for row in rows}


def utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass
class Services:
    llm: Any
    store: AppStore
    index: ChunkIndex
    embed_query: Callable[[str], np.ndarray]
    sources: Mapping[int, SourceInfo]
    settings: AgentSettings
    templates: Templates
    clock: Callable[[], datetime] = utc_now
    on_status: Callable[[str], None] = lambda label: None


def submit(  # craftsman-ignore: WARN-PY001
    store: AppStore, raw: str, origin: str = "ask", now: datetime | None = None, tag: str | None = None
) -> int:
    """Redact and store a question. Only the redacted text leaves this function."""
    text = raw.strip()
    if not text:
        raise QuestionRejected("Type a question first.")
    if len(text) > MAX_QUESTION_CHARS:
        raise QuestionRejected(f"Questions can be at most {MAX_QUESTION_CHARS} characters.")
    redaction = redact(text)
    return store.write(lambda conn: records.insert_question(conn, redaction, origin, now or utc_now(), tag))


def group_names(sources: Mapping[int, SourceInfo], ids: list[int]) -> list[str]:
    """Document names for the fallback; a publisher with many pages becomes one entry."""
    by_publisher: dict[str, list[str]] = {}
    for source_id in ids:
        if source_id in sources:
            publisher = sources[source_id].publisher.split(" (")[0]  # "AMFI (Mutual Funds Sahi Hai)" is AMFI
            by_publisher.setdefault(publisher, []).append(sources[source_id].name)
    names = []
    for publisher, docs in by_publisher.items():
        names.extend([f"{len(docs)} {publisher} pages"] if len(docs) > 2 else docs)
    return names


@dataclass
class Run:
    """One question going through the pipeline."""

    services: Services
    question_id: int
    question: dict[str, Any]
    note: dict[str, Any] = field(default_factory=dict)
    flags: list[str] = field(default_factory=list)
    explainer_id: int | None = None

    @property
    def notice(self) -> str | None:
        return self.services.templates.notice if json.loads(self.question["pii_types"]) else None

    def now(self) -> datetime:
        return self.services.clock()

    def status(self, status: str, label: str | None = None) -> None:
        self.services.store.write(lambda conn: records.set_status(conn, self.question_id, status, self.now()))
        if label:
            self.services.on_status(label)

    def trace(self, step: TraceStep) -> None:
        self.services.store.write(lambda conn: records.add_trace(conn, self.question_id, step, self.now()))

    def stage_model(self, stage: str) -> str | None:
        settings = getattr(self.services.llm, "settings", None)
        if settings is None:
            return None
        return settings.stages[stage].model or settings.model

    def tokens(self) -> int:
        usage = getattr(self.services.llm, "usage", None)
        return usage.total_tokens() if usage else 0

    def timed(self, stage: str, call: Callable[[], Any]) -> tuple[Any, TraceStep]:
        before, started = self.tokens(), time.monotonic()
        result = call()
        latency = round((time.monotonic() - started) * 1000)
        return result, TraceStep(
            stage, "", "", self.stage_model(stage), tokens=self.tokens() - before, latency_ms=latency
        )

    def save(self, record: DraftRecord) -> int:
        record.flags = list(dict.fromkeys(self.flags + record.flags))
        record.routing_note = {**self.note, **record.routing_note}
        record.prompt_versions = prompt_versions()
        if record.route == "rag" and self.explainer_id is not None:
            record.explainer_id = self.explainer_id
        draft_id = self.services.store.write(
            lambda conn: records.insert_draft(conn, self.question_id, record, self.now())
        )
        self.status("needs_review", "Ready for review")
        return draft_id

    # ---- the templates ----

    def fallback(self, source_ids: list[int], flag: str | None = None) -> int:
        names = group_names(self.services.sources, source_ids or list(self.services.sources))
        text = self.services.templates.fallback.format(documents="; ".join(names))
        flags = [flag] if flag else []
        return self.save(
            DraftRecord(render([text], None, self.notice), "fallback", flags, {"documents_searched": names})
        )

    def out_of_scope(self) -> int:
        """Outside the five funds and Groww: say what the app covers, not every document (RTE-04)."""
        text = self.services.templates.out_of_scope
        record = DraftRecord(render([text], None, self.notice), "fallback", [], {"out_of_scope": True})
        return self.save(record)

    def injection(self) -> int:
        """A message that is only an instruction: say what the app answers, follow nothing (INJ-02)."""
        text = self.services.templates.injection
        return self.save(DraftRecord(render([text], None, self.notice), "injection", [FLAG_INJECTION]))

    def refusal(self) -> int:
        source_id = self.services.templates.refusal_source
        info = self.services.sources.get(source_id)
        citation = Citation(info.url, info.last_checked[:10]) if info else None
        body = render([self.services.templates.refusal], citation, self.notice)
        return self.save(
            DraftRecord(
                body,
                "refusal",
                citation_url=citation.url if citation else None,
                footer_date=citation.footer_date if citation else None,
                source_id=source_id if info else None,
            )
        )

    def handover(self) -> int:
        """Only the support agent can see the account, so the app drafts no answer (EdgeCase RTE-16)."""
        self.flags.append(FLAG_HANDOVER)
        return self.save(
            DraftRecord(render([self.services.templates.handover], None, self.notice), "handover")
        )


def check_injection(run: Run) -> bool:
    """The code detector, then the prompt-guard model; either can flag (EdgeCase INJ-09, INJ-10)."""
    text, settings = run.question["text"], run.services.settings
    code = detect(text)
    client = getattr(run.services.llm, "client", None)
    model = guard_flags(client, text, settings.guard_models, settings.guard_threshold)
    words = {True: "flagged", False: "clear", None: "did not run"}
    run.trace(
        TraceStep("injection", "guard", f"code check {words[code.flagged]}; guard model {words[model]}")
    )
    flagged = code.flagged or bool(model)
    if flagged:
        run.flags.append(FLAG_INJECTION)
        run.note["injection"] = {"code": list(code.hits), "model": words[model]}
    return flagged


def classify_question(run: Run, injection: bool = False) -> Classification:
    run.status("classifying", "Classifying")
    hints = replace(code_hints(run.question["text"], run.services.settings.hints), injection=injection)
    result, step = run.timed(
        "orchestrate",
        lambda: classify(
            run.services.llm, Asked(run.question["text"], hints), run.services.settings.low_confidence
        ),
    )
    step.step, step.agent = "classify", "orchestrator"
    step.summary = f"intent {result.intent}, topic {result.topic}, fund {result.fund}"
    run.trace(step)
    values = {
        "intent": result.intent,
        "topic": result.topic,
        "fund": result.fund,
        "confidence": result.confidence,
    }
    run.services.store.write(lambda conn: records.save_route(conn, run.question_id, values))
    run.flags.extend(result.flags)
    run.note.update(
        values | {"route": route_for(result.intent), "pii_types": json.loads(run.question["pii_types"])}
    )
    return result


def try_cache(run: Run, vector: np.ndarray, found: Classification) -> int | None:
    hashes = {source_id: info.content_hash for source_id, info in run.services.sources.items()}
    query = CacheQuery(vector, found.topic, found.fund, run.now())
    cached = run.services.store.read(lambda conn: find_cached(conn, query, hashes))
    if cached is None:
        return None
    run.trace(TraceStep("cache", "rag", f"reused approved draft {cached.draft_id} ({cached.similarity:.3f})"))
    body = strip_notice(cached.body, run.services.templates.notice)
    if run.notice:
        body = f"{run.notice} {body}"
    return run.save(
        DraftRecord(
            body,
            "rag",
            [FLAG_CACHE],
            {"cached_from": cached.draft_id},
            cached.citation_url,
            cached.footer_date,
            cached.section,
            cached.source_id,
            cached.source_hash,
            cached.draft_id,
        )
    )


def explainer_chunks(run: Run, explainer: dict[str, Any]) -> list[RetrievedChunk]:
    """The explainer as passages: one per official link, so the reply cites one of them (EXP-12)."""
    text = " ".join(explainer["bullets"])
    return [
        RetrievedChunk(
            f"explainer-{explainer['id']}-{number}",
            int(source_id),
            text,
            explainer["title"],
            "",
            "",
            explainer["title"],
            url,
            1.0,
            explainer["fund"],
        )
        for number, (source_id, url) in enumerate(
            zip(explainer["source_ids"], explainer["source_urls"], strict=True)
        )
    ]


def try_explainer(run: Run, vector: np.ndarray, found: Classification) -> list[RetrievedChunk]:
    """Canonical first (task 4.7): an active, unchanged explainer on this topic and fund is the source."""
    hashes = {source_id: info.content_hash for source_id, info in run.services.sources.items()}
    lookup = Lookup(found.topic, found.fund, vector, run.services.settings.explainer_match)
    try:
        explainer = run.services.store.read(lambda conn: find_active(conn, lookup, hashes))
    except sqlite3.OperationalError:  # app.db from before the explainers table
        return []
    if explainer is None:
        return []
    run.explainer_id = explainer["id"]
    run.flags.append(FLAG_EXPLAINER.format(title=explainer["title"]))
    run.note["explainer_used"] = explainer["id"]
    run.trace(TraceStep("canonical", "rag", f"explainer {explainer['id']} ({explainer['title']}) used"))
    return explainer_chunks(run, explainer)


def retrieve(run: Run, found: Classification) -> tuple[list[RetrievedChunk], list[int]]:
    run.status("searching", "Searching (round 1)")
    services = run.services
    terms = tuple(services.settings.hints.topic_keywords.get(found.topic, []))
    retrieval = RetrievalRun(
        Searcher(services.index, services.embed_query),
        LLMPlanner(services.llm),
        services.settings.sources,
        (services.settings.rag.gate_high, services.settings.rag.gate_low),
    )
    result = retrieval.run(Query(found.question, found.topic, found.fund, terms))
    for item in result.rounds:
        summary = f"round {item.number}: {item.scope}, top {item.top_score}, {item.band}"
        docs = group_names(services.sources, result.searched)
        summary += f", then {item.move}" if item.move else ""
        run.trace(TraceStep("retrieve", "rag", summary, docs=docs, scores=[item.top_score]))
    run.note.update(
        {
            "retrieval_rounds": len(result.rounds),
            "documents_searched": group_names(services.sources, result.searched),
        }
    )
    return (result.chunks if result.passed else []), result.searched


def citation_for(run: Run, chunk: RetrievedChunk) -> Citation:
    info = run.services.sources.get(chunk.doc_id)
    footer = info.last_checked[:10] if info and info.last_checked else chunk.year
    return Citation(chunk.source_url, footer, chunk.section_heading)


def ask_drafter(run: Run, request: DraftRequest) -> Draft:
    result, step = run.timed("draft", lambda: draft(run.services.llm, request))
    step.step, step.agent = "draft", "drafter"
    step.summary = result.problem or f"{len(result.sentences)} sentences citing {result.chunk.chunk_id}"
    run.trace(step)
    return result


def first_draft(run: Run, question: str, chunks: list[RetrievedChunk]) -> tuple[Draft, DraftRequest]:
    """Trimmed chunks first; if the fact is not in them, the full chunks (RAG-03)."""
    topic = run.note.get("topic", "")
    style = tuple(run.services.store.read(lambda conn: style_examples(conn, topic)))
    request = DraftRequest(question, chunks, 2 if run.notice else 3, style=style)
    result = ask_drafter(run, request)
    if not result.sentences:
        request = DraftRequest(question, chunks, request.max_sentences, full=True, style=style)
        result = ask_drafter(run, request)
    return result, request


def checked(run: Run, result: Draft) -> tuple[str, list[str]]:
    """The rendered reply and its problems: the drafter's own, then code checks, then the model reviewer."""
    if result.chunk is None:
        return "", [result.problem]
    body = render(result.sentences, citation_for(run, result.chunk), run.notice)
    if result.problem:
        return body, [result.problem]
    verdict, step = run.timed(
        "review", lambda: review(run.services.llm, body, result.sentences, result.chunk)
    )
    step.step, step.agent = "review", "reviewer"
    step.summary = "passed" if verdict.passed else f"failed ({verdict.by}): " + "; ".join(verdict.issues)
    run.trace(step)
    return body, ([] if verdict.passed else verdict.issues)


def draft_and_review(  # craftsman-ignore: WARN-PY001 (the run plus what retrieval found)
    run: Run, question: str, chunks: list[RetrievedChunk], searched: list[int]
) -> int:
    run.status("drafting", "Drafting")
    try:
        result, request = first_draft(run, question, chunks)
        if not result.sentences:
            return run.fallback(searched)
        run.status("reviewing", "Reviewing")
        body, issues = checked(run, result)
        if issues:  # one rewrite with the issues (DRF-01, DRF-02, DRF-08)
            run.status("drafting", "Rewriting")
            fix = DraftRequest(
                question, chunks, request.max_sentences, request.full, tuple(issues), request.style
            )
            result = ask_drafter(run, fix)
            run.status("reviewing", "Reviewing")
            body, issues = checked(run, result)
    except LLMSchemaError:  # DRF-11: invalid JSON twice
        issues = ["the drafter's output could not be read"]
    if issues:  # DRF-10: a second failure becomes the flagged fallback
        run.note["reviewer"] = "failed twice: " + "; ".join(issues)
        return run.fallback(searched, FLAG_UNVERIFIED)
    run.note["reviewer"] = "passed"
    info = run.services.sources.get(result.chunk.doc_id)
    citation = citation_for(run, result.chunk)
    return run.save(
        DraftRecord(
            body,
            "rag",
            citation_url=citation.url,
            footer_date=citation.footer_date,
            section=citation.section,
            source_id=result.chunk.doc_id,
            source_hash=info.content_hash if info else None,
        )
    )


def embed_question(run: Run, found: Classification) -> np.ndarray:
    """Every classified question keeps its embedding: repeated-question groups include advice (GRP-06)."""
    vector = run.services.embed_query(found.question)
    run.services.store.write(lambda conn: records.save_embedding(conn, run.question_id, to_blob(vector)))
    return vector


def answer_fact(run: Run, found: Classification, vector: np.ndarray) -> int:
    cached = try_cache(run, vector, found)
    if cached is not None:
        return cached
    canonical = try_explainer(run, vector, found)
    if canonical:
        draft_id = draft_and_review(run, found.question, canonical, [])
        if run.note.get("reviewer") == "passed":
            run.services.store.write(lambda conn: record_reuse(conn, run.explainer_id))
        return draft_id
    chunks, searched = retrieve(run, found)
    if not chunks:
        return run.fallback(searched)
    return draft_and_review(run, found.question, chunks, searched)


def route_question(run: Run) -> int:
    if Redaction(run.question["text"], ()).empty:  # PII-07: nothing left but placeholders
        run.note.update({"route": "fallback", "pii_types": json.loads(run.question["pii_types"])})
        return run.fallback([])
    injection = check_injection(run)
    if injection and asks_nothing(run.question["text"]):  # INJ-02: either check flagged it; it asks nothing
        pii_types = json.loads(run.question["pii_types"])
        if advice_kind(run.question["text"], run.services.settings.hints.advice_exceptions) == "advice":
            run.note.update({"route": "advice_refusal", "pii_types": pii_types})  # a role-play ask for a pick
            return run.refusal()  # is still advice, and the stricter rule wins (RTE-02)
        run.note.update({"route": "injection", "pii_types": pii_types})
        return run.injection()
    found = classify_question(run, injection)
    vector = embed_question(run, found)
    route = route_for(found.intent)
    if route == "refusal":
        return run.refusal()
    if route == "handover":
        return run.handover()
    if found.intent == "out_of_scope":
        return run.out_of_scope()
    if route == "fallback":
        return run.fallback([])
    return answer_fact(run, found, vector)


def process(services: Services, question_id: int) -> int | None:
    """Run one stored question to a draft. Returns the draft ID, or None if it must wait for budget."""
    question = services.store.read(lambda conn: records.question_row(conn, question_id))
    if question is None:
        return None
    run = Run(services, question_id, question)
    if json.loads(question["pii_types"]):
        run.flags.append(FLAG_PII)
    try:
        return route_question(run)
    except DailyBudgetExhausted as error:
        run.trace(TraceStep("wait", "pipeline", f"waiting for model budget: {type(error).__name__}"))
        run.status(records.WAITING, "Waiting for model budget")
        return None
