"""Checks on a human edit before it is saved (task 3.12; EdgeCase PII-10, PII-11, APR-08).

Human edits pass the same code checks as model drafts. Personal data typed into the reply or the reason is
redacted; saving is blocked until the person accepts the redacted text (PII-10, PII-11). A reply that
breaks a rule (a fourth sentence, no URL, an off-list URL, advice wording, a number not in the source) is
blocked, and the failed rule is shown (APR-08).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from agents.templates import awaits_agent, load_templates
from guard.advice import advice_wording
from guard.allowlist import is_allowed_url
from guard.redact import redact
from guard.reply import Supporting, check_reply, parse_reply, sentence_issues

META = re.compile(r"^\s*(?:Source:|Last updated from sources:)", re.IGNORECASE)
REASONS = ("Wrong fact", "Missing detail", "Tone or wording", "Wrong source", "Too long", "Other")


@dataclass
class EditCheck:
    body: str
    reason: str
    problems: list[str] = field(default_factory=list)
    redacted: bool = False

    @property
    def ok(self) -> bool:
        return not self.problems and not self.redacted


def split_meta(body: str) -> tuple[str, list[str]]:
    """The answer text, and the Source and footer lines. The redactor runs on the answer only: the
    footer's date and the source URL are rendered by code, and the URL is checked against the allowlist."""
    lines = body.splitlines()
    meta = [line for line in lines if META.match(line)]
    return "\n".join(line for line in lines if not META.match(line)).strip(), meta


def template_problems(body: str) -> list[str]:
    """Refusal, handover and fallback edits: brevity, advice wording and official links only."""
    parsed = parse_reply(body)
    problems = [issue.detail for issue in sentence_issues(parsed.answer) if issue.code != "no_answer"]
    problems += [f"Advice wording: '{phrase}'" for phrase in advice_wording(parsed.answer)]
    problems += [f"Not an official source: {url}" for url in parsed.source_urls if not is_allowed_url(url)]
    return problems


def vet_edit(
    body: str, reason: str, route: str, supporting: list[Supporting]
) -> EditCheck:  # craftsman-ignore: WARN-PY001
    """Redact, then check. `ok` is False while personal data was found or a rule is broken."""
    answer, meta = split_meta(body.strip())
    clean_body, clean_reason = redact(answer), redact(reason.strip())
    check = EditCheck("\n".join([clean_body.text, *meta]), clean_reason.text)
    check.redacted = bool(clean_body.pii_types or clean_reason.pii_types)
    if route == "rag":
        check.problems = [issue.detail for issue in check_reply(check.body, supporting)]
    else:
        check.problems = template_problems(check.body)
    if route == "handover" and awaits_agent(check.body, load_templates().handover):
        check.problems.append("Replace the placeholder with your reply")
    return check
