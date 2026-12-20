"""The drafter's model call (task 2.6): a translation of lib/groq.ts.

The original built its own Groq client. Here the call goes through the analyser's LLM client, so it is
logged, replayed when recorded, gated by LLM_LIVE and drawn from the Groq ledger; the schema check and
one retry happen there too.
"""

from __future__ import annotations

from pulse.llm.schema import LLMRequest
from rag.prompt_builder import PromptResult
from rag.schema import ChatResponse


def call_model(llm: object, prompt: PromptResult) -> ChatResponse:
    return llm.structured(LLMRequest("draft", prompt.system_prompt, prompt.user_message, ChatResponse))
