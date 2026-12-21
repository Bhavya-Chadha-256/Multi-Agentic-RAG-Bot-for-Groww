"""The reviewer agent (task 3.9; ProblemStatement "Pipeline" step 6; EdgeCase DRF-09, DRF-10).

Code checks run first, because they are free and exact (guard/reply.py). Only a draft that passes them
goes to the LLM check, on qwen, a different model family from the drafter. The model sees only the
answer, its cited chunk and the fund that chunk's section is about. Invalid JSON twice counts as a failed
review, never as a pass (rule 8).
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from agents.drafter import trim
from agents.prompts import load_agent_prompt
from agents.schemas import ReviewOut
from guard.reply import Supporting, check_reply
from pulse.llm.schema import LLMRequest, LLMSchemaError
from rag.retriever import RetrievedChunk
from rag.schemes import NAMES as SCHEME_NAMES


@dataclass(frozen=True)
class Verdict:
    passed: bool
    issues: list[str]
    by: str  # "code" or "model"


def code_review(body: str, chunk: RetrievedChunk) -> Verdict:
    issues = check_reply(body, [Supporting(chunk.source_url, chunk.content)])
    return Verdict(not issues, [issue.detail for issue in issues], "code")


def model_review(llm: object, sentences: list[str], chunk: RetrievedChunk) -> Verdict:
    system = load_agent_prompt("reviewer").text
    answer = " ".join(sentences)
    passage = trim(chunk.content, answer)  # about 250 tokens around the answer's words keeps it near 700
    payload = {"answer": answer, "passage": passage}
    if chunk.fund in SCHEME_NAMES:  # the section's fund (rag/schemes.py); KIM text rarely repeats it
        payload["scheme"] = SCHEME_NAMES[chunk.fund]
    user = json.dumps(payload, ensure_ascii=False)
    try:
        out = llm.structured(LLMRequest("review", system, user, ReviewOut))
    except LLMSchemaError:
        return Verdict(False, ["the reviewer's output could not be read"], "model")
    return Verdict(out.passed and not out.issues, list(out.issues), "model")


def review(
    llm: object, body: str, sentences: list[str], chunk: RetrievedChunk
) -> Verdict:  # craftsman-ignore: WARN-PY001
    verdict = code_review(body, chunk)
    return model_review(llm, sentences, chunk) if verdict.passed else verdict
