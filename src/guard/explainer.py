"""The explainer validator (task 4.4; ProblemStatement "Sources and brevity"; EdgeCase EXP-09).

An explainer has at most 6 bullets and exactly 2 different official URLs, both among the chunks it was
written from. Bullets carry no URL and no advice wording, and every number in them appears in those chunks.
"""

from __future__ import annotations

from guard.advice import advice_wording
from guard.allowlist import is_allowed_url
from guard.reply import URL, Issue, Supporting, normalise_url, numbers_in

MAX_BULLETS = 6
SOURCES = 2


def link_issues(urls: list[str], retrieved: list[Supporting]) -> list[Issue]:
    clean = [normalise_url(url) for url in urls]
    if len(clean) != SOURCES or len(set(clean)) != SOURCES:
        return [Issue("source_count", f"{len(set(clean))} different links; exactly {SOURCES} are needed")]
    allowed = {normalise_url(item.url) for item in retrieved}
    issues = [
        Issue("source_not_allowed", f"Not an official source: {url}")
        for url in clean
        if not is_allowed_url(url)
    ]
    issues += [
        Issue("source_not_retrieved", f"Not a retrieved source: {url}") for url in clean if url not in allowed
    ]
    return issues


def bullet_issues(bullets: list[str], retrieved: list[Supporting]) -> list[Issue]:
    if not 1 <= len(bullets) <= MAX_BULLETS:
        return [Issue("bullet_count", f"{len(bullets)} bullets; 1 to {MAX_BULLETS} are allowed")]
    text = " ".join(bullets)
    issues = [Issue("url_in_bullets", "A web address is in the bullets")] if URL.search(text) else []
    issues += [Issue("advice_wording", f"Advice wording: '{phrase}'") for phrase in advice_wording(text)]
    known = numbers_in(" ".join(item.text for item in retrieved))
    issues += [
        Issue("number_not_in_source", f"{value} is not in the sources")
        for value in sorted(numbers_in(text) - known)
    ]
    return issues


def check_explainer(bullets: list[str], urls: list[str], retrieved: list[Supporting]) -> list[Issue]:
    """Every rule the explainer breaks; an empty list means it passes."""
    return bullet_issues(bullets, retrieved) + link_issues(urls, retrieved)
