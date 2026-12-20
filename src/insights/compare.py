"""Trend comparison, steps 2 to 5 (task 5.6; ProblemStatement "Trend comparison"; EdgeCase TRD-03 to TRD-08).

One LLM call (stage "comparison", the large model) finds issues finer than themes and matches them across
periods. Code checks every status against the fixed set and every cited review against its period; a bad
answer is retried once, then the screen shows code-made numbers without the issues table (TRD-05). The
prompt is trimmed to about 5,000 tokens by lowering samples per theme evenly (TRD-06). Low-volume themes
keep their mark beside the status (TRD-03, TRD-04). Change-log entries in the range are added to the
summary as "signal, not proof" (TRD-08). Results are saved and reused until Refresh (TRD-07).
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel

from guard.injection import detect
from insights.evidence import MAX_SAMPLES, TOKEN_LIMIT, EvidencePack
from pulse.llm.prompts import load_prompt
from pulse.llm.schema import DailyBudgetExhausted, LLMError, LLMRequest

PROMPTS = Path(__file__).resolve().parent / "prompts"
STATUSES = ("new", "persisting", "worsening", "improving", "resolved", "resolved_with_new_bugs")


class EvidenceOut(BaseModel):
    period: str
    keys: list[int]


class IssueOut(BaseModel):
    name: str
    theme_id: str
    status: str
    reason: str
    evidence: list[EvidenceOut]


class ComparisonOut(BaseModel):
    issues: list[IssueOut]
    summary: str


@dataclass
class Prompt:
    text: str
    keys: dict[int, tuple[str, str, str]]  # k -> (period, review_id, sample text)
    samples: int


def build_prompt(pack: EvidencePack, samples: int) -> Prompt:
    keys: dict[int, tuple[str, str, str]] = {}
    periods = []
    for period in pack.periods:
        themes = []
        for theme_id, entry in pack.stats[period.label].items():
            items = []
            for review_id, text in entry.samples[:samples]:
                key = len(keys) + 1
                keys[key] = (period.label, review_id, text)
                items.append({"k": key, "text": text})
            themes.append(
                {"theme_id": theme_id, **entry.numbers(pack.totals[period.label]), "samples": items}
            )
        periods.append(
            {
                "period": period.label,
                "reviews": pack.totals[period.label],
                "themes": themes,
                "repeated_questions": pack.question_topics.get(period.label, {}),
            }
        )
    changes = [change for change in pack.changes if not detect(change["title"]).flagged]  # INJ-08
    body = {"themes": pack.themes, "periods": periods, "change_log": changes}
    return Prompt(json.dumps(body, ensure_ascii=False), keys, samples)


def fitted_prompt(pack: EvidencePack, system: str) -> Prompt:
    """The richest prompt under about 5,000 tokens: samples per theme go down evenly (TRD-06)."""
    for samples in range(MAX_SAMPLES, -1, -1):
        prompt = build_prompt(pack, samples)
        if (len(system) + len(prompt.text)) / 4 <= TOKEN_LIMIT:
            return prompt
    return build_prompt(pack, 0)


def problems_in(out: ComparisonOut, prompt: Prompt, themes: dict[str, str]) -> list[str]:
    problems = []
    for issue in out.issues:
        if issue.status not in STATUSES:
            problems.append(f"'{issue.name}': status {issue.status!r} is not one of {', '.join(STATUSES)}")
        if issue.theme_id not in themes:
            problems.append(f"'{issue.name}': theme {issue.theme_id!r} is not one of the themes")
        for evidence in issue.evidence:
            wrong = [
                key
                for key in evidence.keys
                if key not in prompt.keys or prompt.keys[key][0] != evidence.period
            ]
            if wrong:
                problems.append(f"'{issue.name}': keys {wrong} are not reviews from {evidence.period}")
    return problems


@dataclass
class Comparison:
    created_at: str
    periods: list[str]
    numbers: dict[str, dict[str, dict]]
    issues: list[dict] = field(default_factory=list)
    summary: str = ""
    note: str = ""


def low_volume_periods(pack: EvidencePack, theme_id: str) -> list[str]:
    return [
        period.label
        for period in pack.periods
        if theme_id not in pack.stats[period.label]
        or pack.stats[period.label][theme_id].numbers(pack.totals[period.label])["low_volume"]
    ]


def issue_rows(out: ComparisonOut, prompt: Prompt, pack: EvidencePack) -> list[dict]:
    rows = []
    for issue in out.issues:
        evidence = {
            item.period: [
                {"review_id": prompt.keys[key][1], "text": prompt.keys[key][2]} for key in item.keys
            ]
            for item in issue.evidence
        }
        counts = {period.label: len(evidence.get(period.label, [])) for period in pack.periods}
        rows.append(
            {
                "issue": issue.name,
                "theme_id": issue.theme_id,
                "status": issue.status,
                "reason": issue.reason,
                "cited_reviews": counts,
                "evidence": evidence,
                "low_volume": low_volume_periods(pack, issue.theme_id),
            }
        )  # TRD-04
    return rows


def numbers(pack: EvidencePack) -> dict[str, dict[str, dict]]:
    return {
        period.label: {
            theme_id: entry.numbers(pack.totals[period.label])
            for theme_id, entry in pack.stats[period.label].items()
        }
        for period in pack.periods
    }


def change_note(pack: EvidencePack) -> str:
    """Launches inside the range: signal, not proof (TRD-08)."""
    lines = [f"{change['day']}: {change['title']}" for change in pack.changes]
    return ("Change log in this range (signal, not proof): " + "; ".join(lines) + ".") if lines else ""


def compare(llm: object, pack: EvidencePack) -> Comparison:
    system = load_prompt("comparison", PROMPTS).text
    prompt = fitted_prompt(pack, system)
    result = Comparison(
        datetime.now(UTC).isoformat(timespec="seconds"),
        [period.label for period in pack.periods],
        numbers(pack),
        note=change_note(pack),
    )
    feedback = ""
    for _attempt in range(2):
        user = prompt.text if not feedback else f"{prompt.text}\n\nFix these problems:\n{feedback}"
        try:
            out = llm.structured(LLMRequest("comparison", system, user, ComparisonOut))
        except DailyBudgetExhausted:
            raise
        except LLMError:
            break
        problems = problems_in(out, prompt, pack.themes)
        if not problems:
            result.issues, result.summary = issue_rows(out, prompt, pack), out.summary.strip()
            return result
        feedback = "\n".join(f"- {problem}" for problem in problems)
    result.summary = "The issue analysis could not be checked, so only the numbers are shown."
    return result


def comparison_key(kind: str, periods: list[str]) -> str:
    return f"{kind}:{periods[0]}..{periods[-1]}"


def save(conn: sqlite3.Connection, key: str, result: Comparison) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO comparisons (key, created_at, result) VALUES (?, ?, ?)",
        (key, result.created_at, json.dumps(result.__dict__)),
    )


def load(conn: sqlite3.Connection, key: str) -> Comparison | None:
    row = conn.execute("SELECT result FROM comparisons WHERE key = ?", (key,)).fetchone()
    return Comparison(**json.loads(row[0])) if row else None
