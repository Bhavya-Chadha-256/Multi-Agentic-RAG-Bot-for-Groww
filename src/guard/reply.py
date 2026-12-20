"""The reply validator (task 3.3; ProblemStatement "Sources and brevity"; EdgeCase section 4, APR-08).

It checks a rendered reply, the same way for a model draft and for a human edit:

    <answer: at most 3 sentences>
    Source: <exactly one official URL>
    Last updated from sources: <date>

Checks: sentence count (the personal-data notice counts), no URL inside the answer, exactly one source URL
on the allowlist and equal to a supporting chunk's URL, every number grounded in the supporting text, and
no advice wording. Each failed check is one Issue; an empty list means the reply passes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import quote, unquote

from guard.advice import advice_wording
from guard.allowlist import is_allowed_url

MAX_SENTENCES = 3
URL = re.compile(r"https?://[^\s<>\"]+")
SOURCE_LINE = re.compile(r"^\s*Source:\s*(.+?)\s*$", re.IGNORECASE | re.MULTILINE)
FOOTER_LINE = re.compile(r"^\s*Last updated from sources:.*$", re.IGNORECASE | re.MULTILINE)
ABBREVIATIONS = ("Rs", "e.g", "i.e", "No", "Nos", "etc", "approx", "viz", "vs", "Mr", "Ms", "Dr", "Ltd", "St")
ABBREVIATION = re.compile(
    r"\b(?:" + "|".join(re.escape(item) for item in ABBREVIATIONS) + r")\.", re.IGNORECASE
)
TIME_MARK = re.compile(r"\b([ap])\.(?=m\.)", re.IGNORECASE)  # only the inner dot; "p.m." can end a sentence
DECIMAL_POINT = re.compile(r"(?<=\d)\.(?=\d)")
SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"“(₹])")
NUMBER = re.compile(r"(?<![\w.])(?:₹|rs\.?\s*|inr\s*)?(\d[\d,]*(?:\.\d+)?)", re.IGNORECASE)
NUMBER_WORDS = (
    r"\b(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|"
    r"hundred|thousand|lakh|crore)\s+(?:percent|per\s+cent|years?|months?|days?|rupees?)\b"
)
NUMBER_WORD = re.compile(NUMBER_WORDS, re.IGNORECASE)
DOT = "\x01"


@dataclass(frozen=True)
class Issue:
    code: str
    detail: str


@dataclass(frozen=True)
class Supporting:
    """A chunk the reply may rely on: its URL and its text."""

    url: str
    text: str


def split_sentences(text: str) -> list[str]:
    """Split answer text into sentences without breaking on "Rs.", "e.g.", decimals or web addresses."""
    protected = URL.sub(lambda found: found.group(0).replace(".", DOT), text)
    protected = ABBREVIATION.sub(lambda found: found.group(0).replace(".", DOT), protected)
    protected = TIME_MARK.sub(lambda found: found.group(0).replace(".", DOT), protected)
    protected = DECIMAL_POINT.sub(DOT, protected)
    parts = [part.strip() for part in SENTENCE_END.split(protected.strip()) if part.strip()]
    return [part.replace(DOT, ".") for part in parts]


def normalise_url(url: str) -> str:
    """Percent-encode spaces and other unsafe characters, so a PDF link with spaces is one URL (DRF-05)."""
    return quote(unquote(url.strip()), safe=":/?&=#%+@,;~")


def normalise_number(raw: str) -> str:
    """Digits only: commas and currency removed, trailing zeros after a decimal point dropped (DRF-06)."""
    digits = raw.replace(",", "")
    if "." in digits:
        digits = digits.rstrip("0").rstrip(".")
    return digits


def numbers_in(text: str) -> set[str]:
    return {normalise_number(found.group(1)) for found in NUMBER.finditer(URL.sub(" ", text))}


@dataclass(frozen=True)
class ParsedReply:
    answer: str
    source_urls: list[str]


def parse_reply(body: str) -> ParsedReply:
    sources = [normalise_url(found.group(1)) for found in SOURCE_LINE.finditer(body)]
    answer = FOOTER_LINE.sub("", SOURCE_LINE.sub("", body)).strip()
    return ParsedReply(answer, sources)


def sentence_issues(answer: str) -> list[Issue]:
    issues = []
    count = len(split_sentences(answer))
    if count == 0:
        issues.append(Issue("no_answer", "The reply has no answer text"))
    if count > MAX_SENTENCES:
        issues.append(Issue("too_many_sentences", f"{count} sentences; at most {MAX_SENTENCES}"))
    if URL.search(answer):
        issues.append(Issue("url_in_answer", "A web address is in the answer; only the Source line has one"))
    return issues


def source_issues(urls: list[str], supporting: list[Supporting]) -> list[Issue]:
    if len(urls) != 1:
        return [Issue("source_count", f"{len(urls)} Source lines; exactly one is needed")]
    url = urls[0]
    if not is_allowed_url(url):
        return [Issue("source_not_allowed", "The source is not on an official domain")]
    if url not in {normalise_url(item.url) for item in supporting}:
        return [Issue("source_not_supporting", "The source is not one of the supporting documents")]
    return []


def grounding_issues(answer: str, supporting: list[Supporting]) -> list[Issue]:
    source_text = " ".join(item.text for item in supporting)
    known = numbers_in(source_text)
    missing = sorted(numbers_in(answer) - known)
    issues = [Issue("number_not_in_source", f"{value} is not in the source") for value in missing]
    lowered = source_text.lower()
    phrases = [found.group(0) for found in NUMBER_WORD.finditer(answer)]
    converted = [phrase for phrase in phrases if phrase.lower() not in lowered]
    issues.extend(
        Issue("number_converted", f"'{phrase}' is not written so in the source") for phrase in converted
    )
    return issues


def check_reply(body: str, supporting: list[Supporting]) -> list[Issue]:
    """Every rule a reply breaks. Templates (refusal, limitation, fallback) are not checked here."""
    parsed = parse_reply(body)
    issues = sentence_issues(parsed.answer) + source_issues(parsed.source_urls, supporting)
    issues += grounding_issues(parsed.answer, supporting)
    found = advice_wording(parsed.answer)
    issues += [Issue("advice_wording", f"Advice wording: '{phrase}'") for phrase in found]
    return issues
