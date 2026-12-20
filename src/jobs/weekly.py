"""The weekly job, Monday 08:00 IST, for the ISO week that just ended (Implementation tasks 1.6, 1.7).

    python -m jobs.weekly [--week 2026-W51]

Runs the analyser's pipeline up to `validate` (never `publish` or `draft`), then names the week's
confusion, stores per-theme counts for the week, and stores the pulse. It creates no external action:
the pulse waits in pipeline.db for a human to approve it in the app.

Steps 3 (repeated questions) and 6 (explainer) arrive in Phase 4; until then the pulse's repeated
questions section reads "None this week".
"""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from dataclasses import asdict
from datetime import UTC, date, datetime
from pathlib import Path

from jobs.common import data_dir, job_llm, job_settings, open_pipeline, today_ist, waiting_note
from pulse.analysis.aggregate import Aggregates, ThemeStats, rank_top
from pulse.config import Settings
from pulse.ingest.file_import import FileImportSource
from pulse.llm.classify import prompt_version
from pulse.llm.confusion import Confusion, name_confusion
from pulse.llm.providers import activity
from pulse.llm.schema import DailyBudgetExhausted
from pulse.models import Classification, Review, RunStatus, Taxonomy
from pulse.pipeline import RunOptions, RunOutcome, resolve_run_window, run_pipeline
from pulse.report.words import count_words
from pulse.store import Store
from pulse.timeutil import Window, window_bounds_utc

LOW_STARS = 2


def load_run(run_dir: Path, window: Window, top_n: int) -> tuple[Aggregates, list[ThemeStats], Taxonomy]:
    data = json.loads((run_dir / "aggregates.json").read_text(encoding="utf-8"))
    themes = [ThemeStats(**stats) for stats in data.pop("themes")]
    data.pop("window")
    agg = Aggregates(window=window, themes=themes, **data)
    taxonomy = Taxonomy.model_validate_json((run_dir / "taxonomy.json").read_text(encoding="utf-8"))
    return agg, rank_top(agg, top_n), taxonomy


def window_labels(
    store: Store, window: Window, taxonomy: Taxonomy
) -> tuple[list[Review], dict[str, Classification]]:
    since, until = window_bounds_utc(window)
    reviews = store.reviews_between(since, until, eligible_only=True)
    labels = store.get_classifications(
        [review.review_id for review in reviews], taxonomy.version, prompt_version()
    )
    return reviews, labels


def theme_week_rows(
    window: Window, reviews: list[Review], labels: dict[str, Classification], taxonomy: Taxonomy
) -> list[tuple]:
    """Per-theme counts for the latest week only: the numbers trend comparisons use (step 7)."""
    latest = Window(window.latest_week_start, window.end, window.iso_week, window.timezone)
    week_start_utc, _ = window_bounds_utc(latest)
    in_week = [
        review
        for review in reviews
        if review.posted_at.astimezone(UTC) >= week_start_utc and review.review_id in labels
    ]
    by_theme: dict[str, list[Review]] = defaultdict(list)
    for review in in_week:
        by_theme[labels[review.review_id].theme_id].append(review)
    total = len(in_week)
    rows = []
    for theme in taxonomy.themes:
        members = by_theme.get(theme.id, [])
        ratings = [review.rating for review in members]
        sentiment = Counter(labels[review.review_id].sentiment for review in members)
        rows.append(
            (
                window.iso_week,
                theme.id,
                theme.name,
                len(members),
                round(len(members) / total, 4) if total else 0.0,
                round(sum(ratings) / len(ratings), 2) if ratings else None,
                round(sum(rating <= LOW_STARS for rating in ratings) / len(ratings), 4) if ratings else 0.0,
                json.dumps(dict(sentiment)),
                taxonomy.version,
            )
        )
    return rows


def save_theme_weeks(store: Store, rows: list[tuple]) -> None:
    with store.conn:
        store.conn.executemany(
            "INSERT OR REPLACE INTO theme_weeks (iso_week, theme_id, name, count, share, avg_rating, "
            "low_star_share, sentiment, taxonomy_version) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            rows,
        )


def save_pulse(
    store: Store, outcome: RunOutcome, window: Window, top: list[ThemeStats], confusion: Confusion | None
) -> str:
    run_dir = outcome.run_dir
    body = (run_dir / "pulse.md").read_text(encoding="utf-8")
    validation = json.loads((run_dir / "validation.json").read_text(encoding="utf-8"))
    quotes = json.loads((run_dir / "quotes.json").read_text(encoding="utf-8"))["quotes"]
    title = body.splitlines()[0].lstrip("# ").strip()
    with store.conn:
        store.conn.execute(
            "INSERT OR REPLACE INTO pulses (id, iso_week, run_id, created_at, title, body, word_count, "
            "passed, validation, top_themes, quotes, confusion, repeated_group_ids) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                outcome.run_id,
                window.iso_week,
                outcome.run_id,
                datetime.now(UTC).isoformat(timespec="seconds"),
                title,
                body,
                count_words(body),
                int(validation["passed"]),
                json.dumps(validation),
                json.dumps([asdict(stats) for stats in top]),
                json.dumps(quotes),
                json.dumps(confusion.as_dict()) if confusion else None,
                json.dumps([]),
            ),
        )
    return outcome.run_id


def finish_week(
    settings: Settings,
    store: Store,
    outcome: RunOutcome,
    llm: object,  # noqa: PLR0913
    window: Window,
) -> list[str]:
    """Steps 4, 5 (stored), 7 and 8 for a validated run."""
    _agg, top, taxonomy = load_run(outcome.run_dir, window, settings.themes.top_n)
    reviews, labels = window_labels(store, window, taxonomy)
    save_theme_weeks(store, theme_week_rows(window, reviews, labels, taxonomy))
    try:
        confusion = name_confusion(llm, top, reviews, labels)
    except DailyBudgetExhausted:
        confusion = None
        note = "Confusion step skipped: no live call allowed."
    else:
        note = f"Confusion: {confusion.confusion}" if confusion else "No clear confusion this week."
    pulse_id = save_pulse(store, outcome, window, top, confusion)
    return [note, f"Pulse {pulse_id} stored; it waits for approval in the app."]


def run_weekly(  # craftsman-ignore: WARN-PY001 (settings, model and date are injected for tests)
    folder: Path,
    week: str | None = None,
    *,
    settings: Settings | None = None,
    model: object = None,
    today: date | None = None,
) -> str:
    settings = settings or job_settings(folder)
    store = open_pipeline(folder)
    today = today or today_ist(settings)[1]
    sources = [FileImportSource(Path(settings.paths.raw), Path(settings.paths.mappings))]
    llm = job_llm(settings, store, folder)
    chosen = model if model is not None else llm.llm
    opts = RunOptions(today=today, week=week, until_stage="validate")
    with activity("weekly_run"):
        outcome = run_pipeline(settings, opts, store=store, sources=sources, llm=chosen)
        lines = [f"Run {outcome.run_id}: {outcome.status.value}"]
        if outcome.status is RunStatus.VALIDATED:
            lines += finish_week(settings, store, outcome, chosen, resolve_run_window(settings, opts))
        elif outcome.status is RunStatus.VALIDATION_FAILED:
            lines.append("The pulse failed validation and is not queued for approval.")
    note = waiting_note(llm.client)
    if note:
        lines.append(note)
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the weekly loop up to the approval gate.")
    parser.add_argument("--week", help="ISO week such as 2026-W51; default: the last complete week")
    print(run_weekly(data_dir(), parser.parse_args().week))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
