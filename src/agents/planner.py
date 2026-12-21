"""The agentic RAG agent's two model calls: the sufficiency check and the replanner (task 3.6).

Both run on the small model, only when code is unsure: the sufficiency check only in the grey band, the
replanner only after a failed round (low-token rule 2). A failed call (not a spent budget) never helps a
draft through: an unreadable sufficiency answer counts as "not enough", and an unreadable plan falls back
to the default plan (EdgeCase RAG-05).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from agents.drafter import trim
from agents.prompts import load_agent_prompt
from agents.schemas import ReplanOut, SufficiencyOut
from pulse.llm.schema import DailyBudgetExhausted, LLMError, LLMRequest
from rag.agentic import Move, Query
from rag.retriever import RetrievedChunk
from rag.schemes import NAMES as SCHEME_NAMES

SUFFICIENCY_CHARS = 500  # about 120 tokens a passage keeps the check near its 600-token budget


@dataclass
class LLMPlanner:
    llm: object
    calls: list[str] = field(default_factory=list)

    def enough(self, question: str, chunks: list[RetrievedChunk]) -> bool:
        passages = [
            {"id": chunk.chunk_id, "text": trim(chunk.content, question, SUFFICIENCY_CHARS)}
            | ({"scheme": SCHEME_NAMES[chunk.fund]} if chunk.fund in SCHEME_NAMES else {})
            for chunk in chunks
        ]
        user = json.dumps({"question": question, "passages": passages}, ensure_ascii=False)
        self.calls.append("sufficiency")
        try:
            out = self.llm.structured(
                LLMRequest("sufficiency", load_agent_prompt("sufficiency").text, user, SufficiencyOut)
            )
        except DailyBudgetExhausted:
            raise
        except LLMError:
            return False
        return out.enough

    def next_move(self, query: Query, tried: list[str], candidates: list[dict]) -> Move:
        body = {
            "question": query.text,
            "topic": query.topic,
            "fund": query.fund,
            "tried": tried,
            "candidates": candidates,
        }
        self.calls.append("replan")
        try:
            out = self.llm.structured(
                LLMRequest("replan", load_agent_prompt("replan").text, json.dumps(body), ReplanOut)
            )
        except DailyBudgetExhausted:
            raise
        except LLMError:
            return Move("invalid")
        return Move(out.move, out.source_id, out.query)
