"""Weekly step 3: the week's repeated questions (task 4.2; Architecture "Data that crosses ...").

The weekly job reads the week's questions from app.db (read-only), groups them, and stores groups of 5 or
more in pipeline.db's question_groups. A question still waiting for budget has no topic yet, so it is left
out until processed (EdgeCase GRP-07). Questions from eval runs carry a tag and are left out (GRP-09). CSV
and test-set questions count like any other (GRP-10).
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cache
from pathlib import Path

import numpy as np
import yaml

from link.groups import Group, GroupInput, group_questions

LINK_CONFIG = Path(__file__).resolve().parents[2] / "config" / "link.yaml"


@dataclass(frozen=True)
class LinkSettings:
    threshold: float
    repeated_min: int
    pulse_max: int
    explainer_match: float


@cache
def load_link_settings(path: Path = LINK_CONFIG) -> LinkSettings:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    grouping = data["grouping"]
    return LinkSettings(
        float(grouping["threshold"]),
        int(grouping["repeated_min"]),
        int(grouping["pulse_max"]),
        float(data["explainers"]["match"]),
    )


def week_questions(app_conn: sqlite3.Connection, iso_week: str) -> list[GroupInput]:
    rows = app_conn.execute(
        "SELECT id, text, topic, fund, embedding FROM questions WHERE week = ? AND tag IS NULL "
        "AND topic IS NOT NULL AND embedding IS NOT NULL ORDER BY id",
        (iso_week,),
    ).fetchall()
    return [
        GroupInput(str(row[0]), row[1], row[2], row[3] or "none", np.frombuffer(row[4], dtype=np.float32))
        for row in rows
    ]


def repeated_for_week(app_conn: sqlite3.Connection, iso_week: str, settings: LinkSettings) -> list[Group]:
    groups = group_questions(week_questions(app_conn, iso_week), settings.threshold)
    return [group for group in groups if group.size >= settings.repeated_min]


def group_id(iso_week: str, number: int) -> str:
    return f"{iso_week}-g{number:02d}"


def store_groups(conn: sqlite3.Connection, iso_week: str, groups: list[Group]) -> dict[str, Group]:
    """Replace the week's stored groups. Returns them by ID."""
    now = datetime.now(UTC).isoformat(timespec="seconds")
    by_id = {group_id(iso_week, number): group for number, group in enumerate(groups, start=1)}
    with conn:
        conn.execute("DELETE FROM question_groups WHERE iso_week = ?", (iso_week,))
        conn.executemany(
            "INSERT INTO question_groups (id, iso_week, topic, fund, label, size, question_ids, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    key,
                    iso_week,
                    group.topic,
                    group.fund,
                    group.label,
                    group.size,
                    json.dumps(group.question_ids),
                    now,
                )
                for key, group in by_id.items()
            ],
        )
    return by_id


def active_explainer_titles(app_conn: sqlite3.Connection | None) -> dict[tuple[str, str], str]:
    """(topic, fund) of each active explainer -> its title, for the pulse's repeated-questions line."""
    if app_conn is None:
        return {}
    try:
        query = "SELECT topic, fund, title FROM explainers WHERE status = 'active'"
        rows = app_conn.execute(query).fetchall()
    except sqlite3.OperationalError:
        return {}
    return {(row[0], row[1]): row[2] for row in rows}
