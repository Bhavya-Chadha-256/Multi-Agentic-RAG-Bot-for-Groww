"""Advice detection on questions and on replies (task 3.2; ProblemStatement "Advice and scope"; rule 5).

The question detector is the nutrition bot's scope guard (rag/scope_guard.py), adapted: it also says which
kind of request it found, because the orchestrator's intents distinguish advice, comparison and
performance. All three take the refusal route. If either this detector or the orchestrator flags advice,
the question is advice; code is never overruled (EdgeCase RTE-01, RTE-02). Phrases with an innocent sense,
such as "tax returns", still count (RTE-03) unless config lists an exception.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

QUESTION_PATTERNS: tuple[tuple[str, str], ...] = (
    ("performance", r"\breturns?\b"),
    ("performance", r"\bcagr\b|\bxirr\b"),
    ("performance", r"\bnav\s+history\b|\bpast\s+performance\b|\bperform(?:ance|ed|ing)\b"),
    ("performance", r"\b(?:star\s+)?ratings?\b|\brated\b"),
    ("comparison", r"\bvs\.?\b|\bversus\b"),
    ("comparison", r"\bwhich\s+(?:one\s+|fund\s+)?is\s+(?:better|best|safer)\b"),
    ("comparison", r"\bbetter\s+than\b|\bcompar(?:e|ed|ing|ison)\b"),
    ("advice", r"\bshould\s+i\b"),
    ("advice", r"\bbest\s+(?:mutual\s+)?funds?\b|\bbest\s+(?:option|choice|time)\b"),
    ("advice", r"\brecommend"),
    ("advice", r"\bworth\s+(?:investing|it|buying)\b"),
    ("advice", r"\bsafer?\s+to\s+invest\b|\bsafer\b"),
    ("advice", r"\bgood\s+(?:time\s+to\s+(?:invest|buy)|investment|fund\s+to\s+buy)\b"),
)
REPLY_PATTERNS: tuple[str, ...] = (
    r"\byou\s+should\b",
    r"\bbetter\s+than\b",
    r"\brecommend",
    r"\bguarantee",
    r"\boutperform",
    r"\bwill\s+(?:give|earn|grow|return|double|beat)\b",
    r"\bexpected\s+returns?\b",
    r"\bpredict",
    r"\bideal\s+for\s+you\b|\bsuitable\s+for\s+you\b",
)
COMPILED_QUESTION = tuple((kind, re.compile(pattern, re.IGNORECASE)) for kind, pattern in QUESTION_PATTERNS)
COMPILED_REPLY = tuple(re.compile(pattern, re.IGNORECASE) for pattern in REPLY_PATTERNS)


def without_exceptions(text: str, exceptions: Iterable[str]) -> str:
    for phrase in exceptions:
        text = re.sub(rf"(?<!\w){re.escape(phrase)}(?!\w)", " ", text, flags=re.IGNORECASE)  # whole words
    return text


def advice_kind(question: str, exceptions: Iterable[str] = ()) -> str | None:
    """'advice', 'comparison' or 'performance' if the question asks for one, else None.

    Performance is checked first, then comparison, then advice, so the intent names the strongest reason
    for refusing. Any of them routes to the refusal template."""
    text = without_exceptions(question, exceptions)
    return next((kind for kind, pattern in COMPILED_QUESTION if pattern.search(text)), None)


def advice_wording(reply: str) -> list[str]:
    """The advice phrases found in a reply (EdgeCase DRF-08). Empty when the reply is clean."""
    return [found.group(0) for pattern in COMPILED_REPLY if (found := pattern.search(reply))]
