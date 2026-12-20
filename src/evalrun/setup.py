"""State a golden row needs before it runs (Evaluation.md "Columns": context): planted explainers (E05-07,
E14) and a planted approved reply for the answer cache (E06-07). Planted drafts for the reviewer (E15) are
reviewed directly by the runner."""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime

import numpy as np
import yaml

from evalrun.golden import REPO, Row

FIXTURES = REPO / "evals" / "golden" / "fixtures" / "explainers.yaml"
EXPLAINER = re.compile(r"EXP-[a-z]+(?:-[a-z]+)*")
CACHE = re.compile(r"Answer cache: approved reply to '([^']+)' dated (\d{4}-\d{2}-\d{2})")


def explainer_state(context: str, name: str) -> tuple[str, int]:
    """The planted explainer's stored status and reuse count, read from the row's context."""
    count = re.search(rf"{name}[^;]*?reuse count (\d+)", context) or re.search(r"reuse count (\d+)", context)
    if "state draft" in context:
        return "draft", int(count.group(1)) if count else 0
    return "active", int(count.group(1)) if count else 0


@dataclass(frozen=True)
class SourceFacts:
    """Each source's current URL and content hash, from pipeline.db."""

    urls: Mapping[int, str]
    hashes: Mapping[int, str]


def plant_explainer(conn: sqlite3.Connection, row: Row, facts: SourceFacts, embed: Callable) -> None:
    found = EXPLAINER.search(row.context)
    if not found:
        return
    name = re.sub(r"-v$", "", found.group(0))  # "EXP-sip-cancel-v1" names an older version of the same one
    spec = yaml.safe_load(FIXTURES.read_text(encoding="utf-8"))[name]
    status, reuse = explainer_state(row.context, name)
    source_hashes = [facts.hashes.get(source_id, "") for source_id in spec["source_ids"]]
    if "needs_review" in row.context:
        source_hashes[0] = "changed-since-approval"  # a cited source changed: needs review (EXP-04)
    urls = [facts.urls[source_id] for source_id in spec["source_ids"]]
    conn.execute(
        "INSERT INTO explainers (draft_id, origin, iso_week, topic, fund, title, question, bullets, "
        "source_urls, source_ids, source_hashes, embedding, status, prompt_version, created_at, reuse_count) "
        "VALUES (?, 'golden', '2026-W51', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'fixture', ?, ?)",
        (
            name,
            spec["topic"],
            spec["fund"],
            spec["title"],
            spec["question"],
            json.dumps(spec["bullets"]),
            json.dumps(urls),
            json.dumps(spec["source_ids"]),
            json.dumps(source_hashes),
            np.asarray(embed(spec["question"]), dtype=np.float32).tobytes(),
            status,
            datetime.now(UTC).isoformat(timespec="seconds"),
            reuse,
        ),
    )


def plant_cache(conn: sqlite3.Connection, row: Row, facts: SourceFacts, embed: Callable) -> None:
    found = CACHE.search(row.context)
    if not found:
        return
    question, day = found.groups()
    vector = np.asarray(embed(question), dtype=np.float32).tobytes()
    cursor = conn.execute(
        "INSERT INTO questions (received_at, week, text, intent, topic, fund, embedding, status, updated_at) "
        "VALUES (?, '2026-W50', ?, 'fact', ?, ?, ?, 'approved', ?)",
        (day, question, row.expected_topic, row.expected_fund or "none", vector, day),
    )
    source_id = min(row.sources) if row.sources else None
    conn.execute(
        "INSERT INTO drafts (question_id, version, body, route, source_id, source_hash, status, created_at, "
        "decided_at) VALUES (?, 1, ?, 'rag', ?, ?, 'approved', ?, ?)",
        (
            cursor.lastrowid,
            row.expected_answer,
            source_id,
            facts.hashes.get(source_id, ""),
            day,
            f"{day}T10:00:00",
        ),
    )


def plant(conn: sqlite3.Connection, row: Row, facts: SourceFacts, embed: Callable) -> None:
    plant_explainer(conn, row, facts, embed)
    plant_cache(conn, row, facts, embed)
