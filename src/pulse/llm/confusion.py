"""Weekly step 4: name the single most recurring product or fee confusion (capstone task 1.6).

One LLM call on the pipeline model. Code checks every reference it returns; a bad answer is
retried once with the problems, then the week goes ahead with no confusion (EdgeCase WKL-08, WKL-11).
Token estimate: about 1,100 in (3 themes x 5 reviews cut to 40 words, plus a 250-token prompt) and
at most 1,500 out, so one call fits the per-minute limit.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import yaml
from pydantic import BaseModel

from pulse.analysis.aggregate import ThemeStats
from pulse.llm.compose import evidence_sample
from pulse.llm.prompts import load_prompt
from pulse.llm.schema import DailyBudgetExhausted, LLMError, LLMRequest
from pulse.models import Classification, Review

TOPICS_PATH = Path(__file__).resolve().parents[3] / "config" / "topics.yaml"
SAMPLES_PER_THEME = 5
WORDS_PER_SAMPLE = 40
MAX_CONFUSION_WORDS = 12


class ConfusionPick(BaseModel):
    found: bool
    confusion: str
    topic: str
    theme_id: str
    evidence: list[int]
    question_id: str | None


@dataclass(frozen=True)
class Confusion:
    confusion: str
    topic: str
    theme_id: str
    evidence_review_ids: list[str]
    question_group_id: str | None

    def as_dict(self) -> dict:
        return {
            "confusion": self.confusion,
            "topic": self.topic,
            "theme_id": self.theme_id,
            "evidence_review_ids": self.evidence_review_ids,
            "question_group_id": self.question_group_id,
        }


def load_topics(path: Path = TOPICS_PATH) -> list[str]:
    return list(yaml.safe_load(path.read_text(encoding="utf-8"))["topics"])


def _cut(text: str) -> str:
    words = text.split()
    return " ".join(words[:WORDS_PER_SAMPLE]) + (" …" if len(words) > WORDS_PER_SAMPLE else "")


def build_payload(
    top: Sequence[ThemeStats],
    reviews: Sequence[Review],
    labels: Mapping[str, Classification],
    groups: Mapping[str, str],
    topics: Sequence[str],
    flagged: frozenset[str] = frozenset(),
) -> tuple[str, dict[int, tuple[str, str]]]:
    """The user prompt and the map from each `k` to (review_id, theme_id)."""
    usable = [review for review in reviews if review.review_id not in flagged]
    keys: dict[int, tuple[str, str]] = {}
    themes = []
    for stats in top:
        samples = []
        for review in evidence_sample(stats.theme_id, usable, labels, SAMPLES_PER_THEME):
            key = len(keys) + 1
            keys[key] = (review.review_id, stats.theme_id)
            samples.append({"k": key, "text": _cut(review.text)})
        themes.append({"theme_id": stats.theme_id, "name": stats.name, "reviews": samples})
    payload = {
        "themes": themes,
        "topics": list(topics),
        "repeated_questions": [{"id": group_id, "question": label} for group_id, label in groups.items()],
    }
    return json.dumps(payload, ensure_ascii=False), keys


def check_pick(
    pick: ConfusionPick, keys: Mapping[int, tuple[str, str]], topics: Sequence[str], groups: Mapping[str, str]
) -> list[str]:
    """Every problem with the answer. An empty list means it is usable."""
    if not pick.found:
        return []
    problems = []
    if pick.topic not in topics:
        problems.append(f"topic {pick.topic!r} is not one of the allowed topics")
    if pick.question_id is not None and pick.question_id not in groups:
        problems.append(f"question_id {pick.question_id!r} is not one of the repeated questions")
    if not 2 <= len(set(pick.evidence)) <= 5:
        problems.append("evidence must list 2 to 5 reviews")
    unknown = [key for key in pick.evidence if key not in keys]
    if unknown:
        problems.append(f"evidence keys {unknown} do not exist")
    elif any(keys[key][1] != pick.theme_id for key in pick.evidence):
        problems.append("every evidence review must come from the chosen theme")
    if not pick.confusion.strip() or len(pick.confusion.split()) > MAX_CONFUSION_WORDS:
        problems.append(f"confusion must be 1 to {MAX_CONFUSION_WORDS} words")
    if any(character.isdigit() for character in pick.confusion):
        problems.append("confusion must not contain numbers")
    return problems


def name_confusion(  # craftsman-ignore: WARN-PY001 (each input is a separate, named piece of evidence)
    llm: object,
    top: Sequence[ThemeStats],
    reviews: Sequence[Review],
    labels: Mapping[str, Classification],
    groups: Mapping[str, str] | None = None,
    flagged: frozenset[str] = frozenset(),
) -> Confusion | None:
    """The week's confusion, or None when there is no clear one or the model's answer stays invalid."""
    groups = groups or {}
    topics = load_topics()
    user, keys = build_payload(top, reviews, labels, groups, topics, flagged)
    if not keys:
        return None
    system = load_prompt("confusion").text
    feedback = ""
    for attempt in range(2):
        prompt = (
            user if attempt == 0 else f"{user}\n\nFix these problems from your previous answer:\n{feedback}"
        )
        try:
            pick = llm.structured(LLMRequest("confusion", system, prompt, ConfusionPick))
        except DailyBudgetExhausted:
            raise  # out of budget, or LLM_LIVE is off: stop, never retry
        except LLMError:
            if attempt == 1:
                return None
            feedback = "- the answer was not valid JSON for the schema"
            continue
        problems = check_pick(pick, keys, topics, groups)
        if not problems:
            break
        feedback = "\n".join(f"- {problem}" for problem in problems)
    else:
        return None
    if not pick.found:
        return None
    return Confusion(
        pick.confusion.strip(),
        pick.topic,
        pick.theme_id,
        [keys[key][0] for key in dict.fromkeys(pick.evidence)],
        pick.question_id,
    )
