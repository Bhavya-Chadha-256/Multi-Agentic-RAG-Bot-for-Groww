"""Code hints for the orchestrator: fund names, topic keywords and the advice detector (task 3.2).

The maps come from config/hints.yaml and are passed in, so guard/ stays plain code with no config reads.
Matching is case-insensitive on whole words, longest phrase first, so "mid cap opportunities" wins over
"mid cap" and a word inside another word never matches.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from guard.advice import advice_kind


@dataclass(frozen=True)
class HintMaps:
    fund_aliases: Mapping[str, list[str]]
    other_funds: list[str]
    topic_keywords: Mapping[str, list[str]]
    advice_exceptions: list[str]


@dataclass(frozen=True)
class CodeHints:
    advice: str | None
    funds: tuple[str, ...]
    other_fund: bool
    topics: tuple[str, ...]
    injection: bool = False
    own_records: bool = False  # a transaction of the investor's own at a stated time (EdgeCase RTE-09)

    @property
    def fund(self) -> str:
        """The fund field the code would choose: one fund, 'multiple' or 'none' (EdgeCase RTE-06, RTE-07)."""
        if len(self.funds) > 1:
            return "multiple"
        return self.funds[0] if self.funds else "none"


def phrase_pattern(phrase: str) -> re.Pattern[str]:
    words = r"[\s\-]*".join(re.escape(part) for part in re.split(r"[\s\-]+", phrase.strip()))
    return re.compile(rf"(?<![\w]){words}(?![\w])", re.IGNORECASE)


def matches(text: str, phrases: Iterable[str]) -> bool:
    return any(phrase_pattern(phrase).search(text) for phrase in sorted(phrases, key=len, reverse=True))


def matched_keys(text: str, table: Mapping[str, list[str]]) -> tuple[str, ...]:
    return tuple(key for key, phrases in table.items() if matches(text, phrases))


FIRST_PERSON = re.compile(r"\b(?:my|i|i've|i'm|me|mine)\b", re.IGNORECASE)
TRANSACTION = re.compile(
    r"\b(?:redeem\w*|redemption|withdr\w*|sip|install?ments?|instalments?|orders?|units?|money|refunds?|"
    r"mandate|debited|payments?|amount|amt)\b",
    re.IGNORECASE,
)
ELAPSED = re.compile(r"\b\d+\s*(?:days?|weeks?|hours?|hrs?)\s*(?:back|ago)\b", re.IGNORECASE)
STATED_TIME = re.compile(
    r"\b(?:yesterday|today|last\s+(?:week|month)|this\s+month|"
    r"on\s+\d{1,2}(?:st|nd|rd|th)?\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w*)\b",
    re.IGNORECASE,
)


def own_records(question: str) -> bool:
    """The investor's own transaction at a stated time ("my order placed yesterday", "redeemed 6 days back"):
    the answer needs their records. A hint only; the orchestrator decides (EdgeCase RTE-09)."""
    if not TRANSACTION.search(question):
        return False
    return bool(ELAPSED.search(question)) or bool(
        FIRST_PERSON.search(question) and STATED_TIME.search(question)
    )


def code_hints(question: str, maps: HintMaps) -> CodeHints:
    """Everything code can tell about a redacted question before any model sees it."""
    return CodeHints(
        advice=advice_kind(question, maps.advice_exceptions),
        funds=matched_keys(question, maps.fund_aliases),
        other_fund=matches(question, maps.other_funds),
        topics=matched_keys(question, maps.topic_keywords),
        own_records=own_records(question),
    )
