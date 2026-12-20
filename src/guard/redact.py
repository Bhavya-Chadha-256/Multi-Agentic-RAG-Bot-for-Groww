"""Redact personal data from a question before it is stored, logged or sent to a model (task 3.1, rule 4).

Patterns follow ProblemStatement "Personal data". Text patterns (email, UPI, IFSC, PAN) run on the text as
written. Digit patterns run on a view with spaces, dots and hyphens between digits removed, so "98701 23456"
and "2345-6789-0123" are caught; each match is mapped back to the original characters. Patterns run from
most to least specific (EdgeCase PII-02): PAN, Aadhaar, card, phone, OTP, account, then the catch-all.
Over-redaction is accepted; under-redaction is not.

The email, UPI and IFSC patterns are copied from src/pulse/privacy/scrub.py: guard/ imports nothing from
the project (Architecture section 4).
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass

MASK = "\x00"
SEPARATOR = re.compile(r"(?<=\d)[\s.\-](?=\d)")
NEAR_WORDS = 5
TEXT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("email", re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")),
    (
        "email",
        re.compile(
            r"[\w.+-]+\s*(?:\[at\]|\(at\)|\sat\s)\s*[\w-]+\s*(?:\[dot\]|\(dot\)|\sdot\s)\s*[a-z]{2,}",
            re.IGNORECASE,
        ),
    ),
    ("upi", re.compile(r"[\w.-]{2,}@[A-Za-z]{2,}(?!\w|\.\w)")),
    ("ifsc", re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b")),
    ("pan", re.compile(r"\b[A-Z]{5}[\s.\-]?\d{4}[\s.\-]?[A-Z]\b")),
    ("pan", re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b", re.IGNORECASE)),
)
AADHAAR = re.compile(r"(?<![\d+])[2-9]\d{11}(?!\d)")
CARD = re.compile(r"(?<!\d)\d{13,19}(?!\d)")
PHONE = re.compile(r"(?<!\d)(?:\+?91|0)?[6-9]\d{9}(?!\d)")
SHORT_NUMBER = re.compile(r"(?<!\d)\d{4,8}(?!\d)")
LONG_NUMBER = re.compile(r"(?<!\d)\d{9,18}(?!\d)")
ANY_NUMBER = re.compile(r"(?<!\d)\d{4,}(?!\d)")
CATCH_ALL = re.compile(r"(?<!\d)\d{8,}(?!\d)")
OTP_WORDS = re.compile(r"\b(?:otp|code|pin|verification)\b", re.IGNORECASE)
ACCOUNT_WORDS = re.compile(r"\baccount\b|\ba/c\b", re.IGNORECASE)


@dataclass(frozen=True)
class Redaction:
    text: str
    pii_types: tuple[str, ...]

    @property
    def empty(self) -> bool:
        """True when nothing but placeholders and punctuation is left (EdgeCase PII-07)."""
        return not re.sub(r"\[[a-z]+\]|[\W_]", "", self.text)


@dataclass(frozen=True)
class Span:
    kind: str
    start: int
    end: int


def luhn_ok(digits: str) -> bool:
    total = 0
    for position, char in enumerate(reversed(digits)):
        value = int(char) * (2 if position % 2 else 1)
        total += value - 9 if value > 9 else value
    return total % 10 == 0


def near(text: str, span: Span, words: re.Pattern[str]) -> bool:
    """A keyword within five words before or after the span."""
    before = text[: span.start].split()[-NEAR_WORDS:]
    after = text[span.end :].split()[:NEAR_WORDS]
    return bool(words.search(" ".join(before + after)))


def normalised(text: str) -> tuple[str, list[int]]:
    """The text without separators between digits, and each kept character's original position."""
    kept, positions, last = [], [], 0
    for found in SEPARATOR.finditer(text):
        kept.append(text[last : found.start()])
        positions.extend(range(last, found.start()))
        last = found.end()
    kept.append(text[last:])
    positions.extend(range(last, len(text)))
    return "".join(kept), positions


Rule = tuple[str, re.Pattern[str], Callable[[str, Span], bool]]


def always(_text: str, _span: Span) -> bool:
    return True


def card_rule(text: str, span: Span) -> bool:
    digits = re.sub(r"\D", "", text[span.start : span.end])
    return luhn_ok(digits) and not near(text, span, ACCOUNT_WORDS)


def phone_rule(text: str, span: Span) -> bool:
    return not near(text, span, ACCOUNT_WORDS)  # PII-03: next to "account" it is an account number


def otp_rule(text: str, span: Span) -> bool:
    return near(text, span, OTP_WORDS)


def account_rule(text: str, span: Span) -> bool:
    return near(text, span, ACCOUNT_WORDS)


DIGIT_RULES: tuple[Rule, ...] = (
    ("aadhaar", AADHAAR, always),
    ("card", CARD, card_rule),
    ("phone", PHONE, phone_rule),
    ("otp", SHORT_NUMBER, otp_rule),
    ("account", LONG_NUMBER, always),
    ("account", ANY_NUMBER, account_rule),
    ("number", CATCH_ALL, always),
)


def masked(text: str, spans: list[Span]) -> str:
    chars = list(text)
    for span in spans:
        chars[span.start : span.end] = MASK * (span.end - span.start)
    return "".join(chars)


def text_spans(text: str) -> list[Span]:
    spans: list[Span] = []
    for kind, pattern in TEXT_PATTERNS:
        current = masked(text, spans)
        spans.extend(Span(kind, found.start(), found.end()) for found in pattern.finditer(current))
    return spans


def rule_spans(text: str, rule: Rule) -> list[Span]:
    kind, pattern, accept = rule
    view, positions = normalised(text)
    spans = [
        Span(kind, positions[hit.start()], positions[hit.end() - 1] + 1) for hit in pattern.finditer(view)
    ]
    return [span for span in spans if accept(text, span)]


def digit_spans(text: str, spans: list[Span]) -> list[Span]:
    for rule in DIGIT_RULES:
        spans.extend(rule_spans(masked(text, spans), rule))
    return spans


def redact(text: str) -> Redaction:
    """Replace each piece of personal data with its placeholder, such as [pan] or [phone]."""
    spans = digit_spans(text, text_spans(text))
    result = text
    for span in sorted(spans, key=lambda item: item.start, reverse=True):
        result = result[: span.start] + f"[{span.kind}]" + result[span.end :]
    kinds = [span.kind for span in sorted(spans, key=lambda item: item.start)]
    return Redaction(result, tuple(dict.fromkeys(kinds)))


class RedactingFilter(logging.Filter):
    """Runs the redactor on every log record (ProblemStatement "Personal data", EdgeCase PII-12)."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact(record.getMessage()).text
        record.args = None
        return True
