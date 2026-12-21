"""The orchestrator (task 3.4; ProblemStatement "Pipeline" step 2; EdgeCase section 2).

It runs on every question, on the small model, with the code hints passed in. Code can override it, never
the reverse (rule 5): if the advice detector fires, the intent is advice whatever the model says. A failed
call (invalid JSON twice, an error) routes to the refusal if code saw advice, otherwise to the fallback
flagged "Could not classify" (RTE-10). A spent budget is not a failure: it propagates, and the question
waits (Architecture "Pipeline state").
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from agents.prompts import load_agent_prompt
from agents.schemas import ADVICE_INTENTS, OrchestratorOut
from guard.hints import CodeHints
from pulse.llm.schema import DailyBudgetExhausted, LLMError, LLMRequest

FLAG_ADVICE = "Flagged: user asked for advice"
FLAG_UNCLASSIFIED = "Could not classify"
FLAG_LOW_CONFIDENCE = "Low confidence routing"


@dataclass(frozen=True)
class Asked:
    """A redacted question and the hints code found in it."""

    question: str
    hints: CodeHints


@dataclass
class Classification:
    intent: str
    topic: str
    fund: str
    confidence: float
    question: str
    flags: list[str] = field(default_factory=list)
    model_ok: bool = True


def hints_payload(hints: CodeHints) -> dict:
    payload = {
        "advice": hints.advice,
        "funds": list(hints.funds),
        "other_fund": hints.other_fund,
        "topics": list(hints.topics),
        "injection": hints.injection,
    }
    if hints.own_records:  # sent only when set, so every other question's prompt stays the same
        payload["needs_own_records"] = True
    return payload


def ask_model(llm: object, question: str, hints: CodeHints) -> OrchestratorOut:
    prompt = load_agent_prompt("orchestrator")
    user = json.dumps({"question": question, "hints": hints_payload(hints)}, ensure_ascii=False)
    return llm.structured(LLMRequest("orchestrate", prompt.text, user, OrchestratorOut))


def without_model(question: str, hints: CodeHints) -> Classification:
    """RTE-10: the refusal if code saw advice, otherwise the fallback with "Could not classify"."""
    if hints.advice:
        return Classification(hints.advice, "other", hints.fund, 0.0, question, [FLAG_ADVICE], False)
    return Classification("out_of_scope", "other", hints.fund, 0.0, question, [FLAG_UNCLASSIFIED], False)


def other_house_fund(question: str, hints: CodeHints) -> bool:
    """Another fund house named beside a fund name, and HDFC not named. "My SBI bank account" names no fund,
    so it is not caught."""
    return hints.other_fund and bool(hints.funds) and "hdfc" not in question.lower()


def apply_code(out: OrchestratorOut, asked: Asked, low_confidence: float) -> Classification:
    question, hints = asked.question, asked.hints
    intent = out.intent
    flags = []
    if hints.advice and intent not in ADVICE_INTENTS:
        intent = hints.advice  # rule 5: code overrides the model (RTE-02)
    elif other_house_fund(question, hints) and intent not in ADVICE_INTENTS:
        intent = "out_of_scope"  # "SBI Small Cap Fund" is not HDFC's, though "small cap" matched (RTE-04)
    if intent in ADVICE_INTENTS:
        flags.append(FLAG_ADVICE)
    fund = hints.fund if out.fund == "none" and hints.funds else out.fund
    if intent == "out_of_scope" and other_house_fund(question, hints):
        fund = "none"
    if out.confidence < low_confidence:
        flags.append(FLAG_LOW_CONFIDENCE)
    rephrased = out.rephrased_question.strip() or question
    return Classification(intent, out.topic, fund, out.confidence, rephrased, flags)


def classify(llm: object, asked: Asked, low_confidence: float) -> Classification:
    try:
        out = ask_model(llm, asked.question, asked.hints)
    except DailyBudgetExhausted:
        raise
    except LLMError:
        return without_model(asked.question, asked.hints)
    return apply_code(out, asked, low_confidence)
