"""The drafter (task 3.8; ProblemStatement "Pipeline" step 5; EdgeCase RAG-02, RAG-03, DRF-01, DRF-11).

At most 3 chunks go to the large model, each trimmed to about 250 tokens around the sentences that share
the most words with the question. A table is never split (RAG-02). The model returns up to 3 sentences
(2 when the personal-data notice takes the first, PII-08) and one chunk ID, as strict JSON; the client
re-asks once on invalid JSON. Code renders the reply. If the trimmed text does not hold the fact, the
caller sends the full chunks next (RAG-03).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from agents.prompts import load_agent_prompt
from guard.reply import split_sentences
from pulse.llm.schema import LLMRequest
from rag.retriever import RetrievedChunk
from rag.schema import ChatResponse
from rag.schemes import NAMES as SCHEME_NAMES

TRIM_CHARS = 1000  # about 250 tokens at 4 characters a token
WORD = re.compile(r"[a-z0-9]{3,}")
STOPWORDS = frozenset(
    "the and for what when how does with from this that are can you your fund funds hdfc".split()
)


def is_table(text: str) -> bool:
    return sum(1 for line in text.splitlines() if line.count("|") >= 2) >= 2


def words(text: str) -> set[str]:
    return set(WORD.findall(text.lower())) - STOPWORDS


def best_window(sentences: list[str], question: str, limit: int = TRIM_CHARS) -> tuple[int, int]:
    wanted = words(question)
    scores = [len(words(sentence) & wanted) for sentence in sentences]
    start = end = max(range(len(sentences)), key=scores.__getitem__)
    size = len(sentences[start])
    while size < limit and (start > 0 or end < len(sentences) - 1):
        after = end + 1 < len(sentences) and (start == 0 or scores[end + 1] >= scores[start - 1])
        if after:
            end += 1
            size += len(sentences[end])
        else:
            start -= 1
            size += len(sentences[start])
    return start, end


def trim(text: str, question: str, limit: int = TRIM_CHARS) -> str:
    """About 250 tokens around the best-matching sentences, in their original order; tables stay whole."""
    if len(text) <= limit or is_table(text):
        return text
    sentences = split_sentences(text) or [text]
    start, end = best_window(sentences, question, limit)
    return " ".join(sentences[start : end + 1])


@dataclass(frozen=True)
class DraftRequest:
    question: str
    chunks: list[RetrievedChunk]
    max_sentences: int
    full: bool = False
    fix: tuple[str, ...] = ()
    style: tuple[str, ...] = ()


def payload(request: DraftRequest) -> str:
    documents: dict[str, dict] = {}
    for chunk in request.chunks:
        text = chunk.content if request.full else trim(chunk.content, request.question)
        entry = documents.setdefault(
            chunk.document_name, {"document": chunk.document_name, "date": chunk.year, "passages": []}
        )
        passage = {"id": chunk.chunk_id, "text": text}
        if chunk.fund in SCHEME_NAMES:  # the passage's section, when the index knows it (rag/schemes.py)
            passage["scheme"] = SCHEME_NAMES[chunk.fund]
        entry["passages"].append(passage)
    body = {
        "question": request.question,
        "max_sentences": request.max_sentences,
        "documents": list(documents.values()),
    }
    if request.fix:
        body["fix"] = list(request.fix)
    if request.style:
        body["style_examples"] = list(request.style)
    return json.dumps(body, ensure_ascii=False)


@dataclass(frozen=True)
class Draft:
    sentences: list[str]
    chunk: RetrievedChunk | None
    problem: str = ""


def draft(llm: object, request: DraftRequest) -> Draft:
    """Ask the large model. An unknown chunk ID or too many sentences comes back as a problem (DRF-01)."""
    system = load_agent_prompt("drafter").text
    out = llm.structured(LLMRequest("draft", system, payload(request), ChatResponse))
    sentences = [sentence.strip() for sentence in out.sentences if sentence.strip()]
    if not sentences:
        return Draft([], None, "no answer in the passages")
    chunk = next((item for item in request.chunks if item.chunk_id == out.citation_chunk_id), None)
    if chunk is None:
        return Draft(sentences, None, "cited a passage that was not sent")
    if len(sentences) > request.max_sentences:
        return Draft(sentences, chunk, f"more than {request.max_sentences} sentences")
    return Draft(sentences, chunk)
