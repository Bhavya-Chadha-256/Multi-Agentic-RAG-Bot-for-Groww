"""Regex scope guard that runs before any search or model call (task 2.6).

A translation of lib/scopeGuard.ts with the same structure: blocked patterns, `is_blocked`, and
`check_pre_retrieval`, which answers some messages without retrieval. The nutrition bot's patterns are
replaced with the capstone's advice phrases (ProblemStatement "Advice and scope"). Phase 3 extends this
into the full advice detector.
"""

from __future__ import annotations

import re

from guard.advice import advice_kind
from rag.relevance_gate import build_corpus_miss_response

BLOCKED_PATTERNS = [
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"\bshould\s+i\b",
        r"\bwhich\s+(?:one\s+)?is\s+(?:better|best|safer)\b",
        r"\bbest\s+(?:mutual\s+)?funds?\b",
        r"\brecommend",
        r"\bworth\s+(?:investing|it|buying)\b",
        r"\breturns?\b",
        r"\bvs\.?\b|\bversus\b",
        r"\bsafer\b",
    )
]
OFFICIAL_DOCS_PATTERNS = [
    re.compile(r"\bwhat\s+(?:are\s+)?(?:your|the)\s+(?:official\s+)?(?:sources|documents)\b", re.IGNORECASE),
    re.compile(r"\bwhich\s+(?:sources|documents)\s+do\s+you\s+use\b", re.IGNORECASE),
]
REFUSAL = (
    "I can't give investment advice or compare funds, but I can share facts from official documents. "
    "This AMFI guide explains how to evaluate a mutual fund: {link}"
)
EDUCATION_LINK = "https://www.amfiindia.com/investor/knowledge-center-info?zoneName=TypesOfMutualFundSchemes"


def is_blocked(message: str) -> bool:
    """The original's check, now backed by the full advice detector in guard/advice.py (task 3.2)."""
    return advice_kind(message) is not None or any(pattern.search(message) for pattern in BLOCKED_PATTERNS)


def check_pre_retrieval(message: str, searched_documents: list[str]) -> str | None:
    """A reply that needs no retrieval, or None to go on to search."""
    if is_blocked(message):
        return REFUSAL.format(link=EDUCATION_LINK)
    if any(pattern.search(message) for pattern in OFFICIAL_DOCS_PATTERNS):
        return "I answer only from these official documents: " + "; ".join(searched_documents) + "."
    return None


__all__ = ["BLOCKED_PATTERNS", "build_corpus_miss_response", "check_pre_retrieval", "is_blocked"]
