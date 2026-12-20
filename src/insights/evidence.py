"""Trend comparison, step 1: periods and the evidence pack, in code (task 5.6; EdgeCase TRD-01 to TRD-06).

Only complete ISO weeks or calendar months (in IST) are offered. For each period and theme: review count,
share, average rating, share of 1 and 2 star reviews, sentiment mix and up to 5 sample reviews cut to 40
words. Injection-flagged reviews are never samples. A theme with fewer than 10 reviews in a period is low
volume. Samples are lowered evenly until the prompt is under about 5,000 tokens.
"""

from __future__ import annotations

import json
import sqlite3
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from guard.injection import review_flagged

IST = ZoneInfo("Asia/Kolkata")
LOW_VOLUME = 10
MAX_SAMPLES = 5
SAMPLE_WORDS = 40
TOKEN_LIMIT = 5_000


@dataclass(frozen=True)
class Period:
    label: str
    start: date
    end: date  # inclusive


def complete_periods(kind: str, count: int, today: date) -> list[Period]:
    """The last `count` complete weeks or months before today, oldest first (TRD-02)."""
    periods: list[Period] = []
    if kind == "weeks":
        end = today - timedelta(days=today.weekday() + 1)  # last Sunday
        for _ in range(count):
            start = end - timedelta(days=6)
            year, week, _day = start.isocalendar()
            periods.append(Period(f"{year}-W{week:02d}", start, end))
            end = start - timedelta(days=1)
    else:
        end = today.replace(day=1) - timedelta(days=1)
        for _ in range(count):
            start = end.replace(day=1)
            periods.append(Period(f"{start:%Y-%m}", start, end))
            end = start - timedelta(days=1)
    return list(reversed(periods))


@dataclass
class ThemePeriod:
    count: int = 0
    ratings: list[int] = field(default_factory=list)
    sentiment: Counter = field(default_factory=Counter)
    samples: list[tuple[str, str]] = field(default_factory=list)  # (review_id, text cut to 40 words)

    def numbers(self, total: int) -> dict:
        low = sum(rating <= 2 for rating in self.ratings)
        return {
            "count": self.count,
            "share": round(self.count / total, 3) if total else 0.0,
            "avg_rating": round(sum(self.ratings) / len(self.ratings), 2) if self.ratings else None,
            "low_star_share": round(low / len(self.ratings), 3) if self.ratings else 0.0,
            "sentiment": dict(self.sentiment),
            "low_volume": self.count < LOW_VOLUME,
        }


@dataclass
class EvidencePack:
    periods: list[Period]
    themes: dict[str, str]  # id -> name
    stats: dict[str, dict[str, ThemePeriod]]  # period label -> theme id -> numbers and samples
    totals: dict[str, int]
    question_topics: dict[str, dict[str, int]] = field(default_factory=dict)
    changes: list[dict] = field(default_factory=list)


def cut(text: str) -> str:
    words = text.split()
    return " ".join(words[:SAMPLE_WORDS]) + (" …" if len(words) > SAMPLE_WORDS else "")


def as_utc(posted_at: str) -> datetime:
    """Stored times are naive UTC ("2026-10-18T18:22:10.000000")."""
    moment = datetime.fromisoformat(posted_at)
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def utc_bound(day: date) -> str:
    """Midnight IST at the start of `day`, written the way review times are stored."""
    return datetime.combine(day, datetime.min.time(), IST).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S")


def period_of(posted_at: str, periods: list[Period]) -> Period | None:
    day = as_utc(posted_at).astimezone(IST).date()
    return next((period for period in periods if period.start <= day <= period.end), None)


def latest_taxonomy(conn: sqlite3.Connection) -> tuple[int, dict[str, str]] | None:
    row = conn.execute("SELECT version, data FROM taxonomies ORDER BY version DESC LIMIT 1").fetchone()
    if row is None:
        return None
    return row[0], {theme["id"]: theme["name"] for theme in json.loads(row[1])["themes"]}


def labelled_reviews(conn: sqlite3.Connection, version: int, periods: list[Period]) -> list[tuple]:
    """(posted_at, review data, label data) for eligible reviews in the range with a label."""
    since, until = utc_bound(periods[0].start), utc_bound(periods[-1].end + timedelta(days=1))
    return conn.execute(
        "SELECT r.posted_at, r.data, c.data FROM reviews r "
        "JOIN classifications c ON c.review_id = r.review_id "
        "WHERE r.eligible = 1 AND c.taxonomy_version = ? AND r.posted_at >= ? AND r.posted_at < ? "
        "ORDER BY r.review_id",
        (version, since, until),
    ).fetchall()


def build_stats(rows: list[tuple], periods: list[Period]) -> tuple[dict, dict[str, int]]:
    stats: dict[str, dict[str, ThemePeriod]] = {period.label: {} for period in periods}
    totals = dict.fromkeys(stats, 0)
    for posted_at, review_data, label_data in rows:
        period = period_of(posted_at, periods)
        if period is None:
            continue
        review, label = json.loads(review_data), json.loads(label_data)
        entry = stats[period.label].setdefault(label["theme_id"], ThemePeriod())
        entry.count += 1
        entry.ratings.append(int(review.get("rating") or 0))
        entry.sentiment[label.get("sentiment", "unknown")] += 1
        totals[period.label] += 1
        text = review.get("text") or ""
        if len(entry.samples) < MAX_SAMPLES and text and not review_flagged(review.get("title"), text):
            entry.samples.append((review["review_id"], cut(text)))
    return stats, totals


def build_pack(
    pipeline: sqlite3.Connection, periods: list[Period], changes: list[dict]
) -> EvidencePack | None:
    taxonomy = latest_taxonomy(pipeline)
    if taxonomy is None or len(periods) < 2:
        return None
    version, themes = taxonomy
    stats, totals = build_stats(labelled_reviews(pipeline, version, periods), periods)
    pack = EvidencePack(periods, themes, stats, totals, changes=changes)
    pack.question_topics = question_topics(pipeline, periods)
    return pack


def question_topics(conn: sqlite3.Connection, periods: list[Period]) -> dict[str, dict[str, int]]:
    """Repeated-question counts by topic per period, from the stored weekly groups."""
    result: dict[str, dict[str, int]] = {period.label: {} for period in periods}
    try:
        rows = conn.execute("SELECT iso_week, topic, size FROM question_groups").fetchall()
    except sqlite3.OperationalError:
        return result
    for week, topic, size in rows:
        monday = date.fromisocalendar(int(week[:4]), int(week[6:]), 1)
        period = next((item for item in periods if item.start <= monday <= item.end), None)
        if period:
            result[period.label][topic] = result[period.label].get(topic, 0) + size
    return result
