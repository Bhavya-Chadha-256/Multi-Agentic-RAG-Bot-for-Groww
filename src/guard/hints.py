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


def code_hints(question: str, maps: HintMaps) -> CodeHints:
    """Everything code can tell about a redacted question before any model sees it."""
    return CodeHints(
        advice=advice_kind(question, maps.advice_exceptions),
        funds=matched_keys(question, maps.fund_aliases),
        other_fund=matches(question, maps.other_funds),
        topics=matched_keys(question, maps.topic_keywords),
    )
