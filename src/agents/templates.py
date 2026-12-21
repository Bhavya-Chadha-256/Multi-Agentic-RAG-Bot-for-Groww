"""The router's templates and the reply renderer (task 3.5; ProblemStatement "Draft format").

Code renders every reply: the answer, one Source line and the "Last updated from sources" footer. The
notice about personal data is the first sentence whenever the question had any (PII-08); it counts toward
the three-sentence limit.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from pathlib import Path

import yaml

from agents.schemas import ADVICE_INTENTS

REPLIES = Path(__file__).resolve().parents[2] / "config" / "replies.yaml"
ROUTES = {"fact": "rag", "account_specific": "handover", "out_of_scope": "fallback"}


@dataclass(frozen=True)
class Templates:
    refusal_source: int
    refusal: str
    handover: str  # the placeholder an account question's draft holds until the agent writes the reply
    fallback: str
    notice: str
    injection: str  # a message that is only an instruction (EdgeCase INJ-02)
    out_of_scope: str  # what the app covers, for a question outside it (EdgeCase RTE-04)


@cache
def load_templates(path: Path = REPLIES) -> Templates:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return Templates(
        int(data["refusal_source"]),
        data["refusal"],
        data["handover"],
        data["fallback"],
        data["notice"],
        data["injection"],
        data["out_of_scope"],
    )


def route_for(intent: str) -> str:
    """Advice, comparison and performance get the refusal; fact goes to retrieval (rag)."""
    return "refusal" if intent in ADVICE_INTENTS else ROUTES.get(intent, "fallback")


@dataclass(frozen=True)
class Citation:
    url: str
    footer_date: str
    section: str = ""


def render(sentences: list[str], citation: Citation | None, notice: str | None = None) -> str:
    """The reply text. A template with no link (handover, fallback, injection) has no Source line or
    footer."""
    answer = " ".join([notice, *sentences] if notice else sentences)
    if citation is None:
        return answer
    return f"{answer}\nSource: {citation.url}\nLast updated from sources: {citation.footer_date}"


def awaits_agent(body: str, handover: str) -> bool:
    """True while an account question's draft still holds the placeholder, so it cannot be approved."""
    return handover in body or "[Look up this investor" in body


def strip_notice(body: str, notice: str) -> str:
    """The reply without the notice sentence, for the answer cache (PII-16)."""
    return body.replace(notice + " ", "", 1) if body.startswith(notice) else body
