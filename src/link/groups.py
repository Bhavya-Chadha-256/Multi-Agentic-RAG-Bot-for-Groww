"""Repeated questions: group a week's questions (task 4.1; ProblemStatement "Questions feed the pulse").

Within a week, questions with the same topic and fund form a group when they are close to the group's
central question (cosine similarity at or above the threshold). A group forms around the question with the
most close neighbours; a question joins only if it is close to that centre, so A~B~C chains never make
one group (EdgeCase GRP-04). The label is the central question, already redacted. A group of 5 or more is
a repeated question (GRP-01). The weekly job stores groups; the app computes the week in progress in
memory with this same function.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

THRESHOLD = 0.80  # the brief's starting value; tuned in config/link.yaml on the paraphrase fixtures
REPEATED = 5


@dataclass(frozen=True)
class GroupInput:
    question_id: str
    text: str
    topic: str
    fund: str
    vector: np.ndarray


@dataclass(frozen=True)
class Group:
    topic: str
    fund: str
    label: str
    question_ids: tuple[str, ...]

    @property
    def size(self) -> int:
        return len(self.question_ids)

    @property
    def repeated(self) -> bool:
        return self.size >= REPEATED


def bucket_groups(items: Sequence[GroupInput], threshold: float) -> list[Group]:
    """Groups within one topic and fund: take the most central question, gather its close neighbours."""
    vectors = np.vstack([item.vector for item in items]).astype(np.float32)
    close = (vectors @ vectors.T) >= threshold
    left = set(range(len(items)))
    groups = []
    while left:
        order = sorted(left)
        centre = max(order, key=lambda index: (int(close[index, order].sum()), -index))
        members = [index for index in order if close[centre, index]]
        groups.append(
            Group(
                items[centre].topic,
                items[centre].fund,
                items[centre].text,
                tuple(items[index].question_id for index in members),
            )
        )
        left -= set(members)
    return groups


def group_questions(items: Sequence[GroupInput], threshold: float = THRESHOLD) -> list[Group]:
    """Every group, largest first. Questions with a different topic or fund never share a group (GRP-05)."""
    buckets: dict[tuple[str, str], list[GroupInput]] = {}
    for item in items:
        buckets.setdefault((item.topic, item.fund), []).append(item)
    groups = [group for bucket in buckets.values() for group in bucket_groups(bucket, threshold)]
    return sorted(groups, key=lambda group: (-group.size, group.label))


def repeated_groups(items: Sequence[GroupInput], threshold: float = THRESHOLD) -> list[Group]:
    return [group for group in group_questions(items, threshold) if group.repeated]
