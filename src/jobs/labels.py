"""Backfill review labels written by Claude, not Groq (Implementation task 1.3).

    python -m jobs.labels export --out labels_todo.jsonl [--limit 3000]
    python -m jobs.labels import labels_done.jsonl

Export: eligible, unlabelled reviews in the current 12-week window, newest first, already scrubbed.
Import: one JSON object per line, {"review_id", "theme_id", "sentiment"}. Unknown review IDs and
unknown theme IDs are rejected; nothing is written unless every line is valid. Each row is tagged
labeler = claude-build. The human gold set is never exported.
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from jobs.common import data_dir, job_settings, open_pipeline
from pulse.config import Settings
from pulse.llm.classify import prompt_version
from pulse.models import UNTHEMED, Classification
from pulse.store import Store
from pulse.timeutil import resolve_window, today_in_tz, window_bounds_utc

LABELER = "claude-build"
DEFAULT_LIMIT = 3000
GOLD_DIR = Path(__file__).resolve().parents[2] / "evals" / "gold"


class LabelImportError(Exception):
    pass


def gold_ids(gold_dir: Path = GOLD_DIR) -> set[str]:
    """Review IDs in the human gold set, which the build agent must never label."""
    ids: set[str] = set()
    for path in gold_dir.glob("*.csv") if gold_dir.exists() else []:
        for line in path.read_text(encoding="utf-8").splitlines()[1:]:
            ids.add(line.split(",", 1)[0].strip('"'))
    return ids


def export_unlabelled(
    settings: Settings,
    store: Store,
    limit: int = DEFAULT_LIMIT,
    now: datetime | None = None,
    exclude: set[str] | None = None,
) -> list[dict]:
    taxonomy = store.latest_taxonomy()
    if taxonomy is None:
        raise LabelImportError("pipeline.db has no taxonomy yet")
    today = today_in_tz(settings.window.timezone, now or datetime.now(UTC))
    since, until = window_bounds_utc(resolve_window(today, settings.window.weeks, settings.window.timezone))
    reviews = store.reviews_between(since, until, eligible_only=True)
    labelled = store.get_classifications(
        [review.review_id for review in reviews], taxonomy.version, prompt_version()
    )
    skip = (exclude if exclude is not None else gold_ids()) | set(labelled)
    todo = [review for review in reversed(reviews) if review.review_id not in skip][:limit]
    return [{"review_id": review.review_id, "rating": review.rating, "text": review.text} for review in todo]


def import_labels(store: Store, lines: list[str]) -> int:
    """Validate every line first, then write them all. Returns the number imported."""
    taxonomy = store.latest_taxonomy()
    if taxonomy is None:
        raise LabelImportError("pipeline.db has no taxonomy yet")
    allowed_themes = {theme.id for theme in taxonomy.themes} | {UNTHEMED}
    rows = [json.loads(line) for line in lines if line.strip()]
    known = store.review_ids()
    problems = []
    for number, row in enumerate(rows, start=1):
        if row.get("review_id") not in known:
            problems.append(f"line {number}: unknown review_id")
        if row.get("theme_id") not in allowed_themes:
            problems.append(f"line {number}: unknown theme_id {row.get('theme_id')!r}")
        if row.get("sentiment") not in ("negative", "mixed", "positive"):
            problems.append(f"line {number}: sentiment must be negative, mixed or positive")
    if problems:
        raise LabelImportError("; ".join(problems[:20]) + (" …" if len(problems) > 20 else ""))
    version = prompt_version()
    labels = [
        Classification(
            review_id=row["review_id"],
            theme_id=row["theme_id"],
            sentiment=row["sentiment"],
            taxonomy_version=taxonomy.version,
            prompt_version=version,
        )
        for row in rows
    ]
    store.save_classifications(labels)
    stamp = datetime.now(UTC).isoformat(timespec="seconds")
    with store.conn:
        store.conn.executemany(
            "INSERT OR REPLACE INTO label_sources VALUES (?, ?, ?, ?, ?)",
            [
                (label.review_id, label.taxonomy_version, label.prompt_version, LABELER, stamp)
                for label in labels
            ],
        )
    return len(labels)


def main() -> int:
    parser = argparse.ArgumentParser(description="Export reviews to label, or import Claude's labels.")
    commands = parser.add_subparsers(dest="command", required=True)
    export = commands.add_parser("export")
    export.add_argument("--out", type=Path, required=True)
    export.add_argument("--limit", type=int, default=DEFAULT_LIMIT)
    load = commands.add_parser("import")
    load.add_argument("path", type=Path)
    args = parser.parse_args()
    folder = data_dir()
    store = open_pipeline(folder)
    if args.command == "export":
        rows = export_unlabelled(job_settings(folder), store, args.limit)
        args.out.write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8"
        )
        print(f"Wrote {len(rows)} reviews to {args.out}")
        return 0
    count = import_labels(store, args.path.read_text(encoding="utf-8").splitlines())
    print(f"Imported {count} labels, tagged {LABELER}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
