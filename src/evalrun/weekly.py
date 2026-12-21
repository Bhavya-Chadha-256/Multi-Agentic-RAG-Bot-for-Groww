"""Weekly-loop golden rows (E17 to E24) on the fixture weeks (task 6.2; Evaluation.md "Weekly fixture weeks").

Each fixture week runs the real weekly job once, and every weekly eval grades that one run ("Shared weekly
runs"). The week's reviews go in as a raw CSV, so the planted personal data meets the real ingest scrubber;
the saved taxonomy is copied in; the week's fixture questions are stored as processed questions in app.db, so
step 3 can group them. Fixture weeks hold 25 to 40 reviews, so the minimum-reviews threshold is lowered
for these runs. Model answers come from the shared store, as for response rows.
"""

from __future__ import annotations

import csv
import hashlib
import json
import sqlite3
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np

from evalrun.golden import REPO
from evalrun.response import EVAL_ACTIVITY, copy_live
from jobs.common import job_settings
from jobs.weekly import run_weekly
from pulse.store import Store
from store.files import DbFile, Program, connect
from store.migrations import migrate

WEEKS = REPO / "evals" / "golden" / "weeks"
MIN_REVIEWS = 20
SUMMARY = json.loads((WEEKS / "weeks_summary.json").read_text(encoding="utf-8"))


def stored_id(native_id: str) -> str:
    """The analyser's review ID for a Play Store review (pulse.ingest.normalize)."""
    return hashlib.sha256(f"play_store:{native_id}".encode()).hexdigest()[:16]


def fixture(name: str, kind: str = "") -> list[dict]:
    path = WEEKS / f"{name}{kind}.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def write_raw(folder: Path, reviews: list[dict]) -> None:
    raw = folder / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    with (raw / "generic__data.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["id", "title", "text", "rating", "date", "version"])
        for review in reviews:
            posted = datetime.fromisoformat(review["posted_at"]).strftime("%Y-%m-%d %H:%M:%S")
            writer.writerow([review["review_id"], "", review["text"], review["rating"], posted, "18.30.0"])


def seed_pipeline(folder: Path, real: Path) -> None:
    store = Store(folder / "pipeline.db")
    migrate(store.conn, DbFile.PIPELINE, Program.JOBS)
    store.conn.execute("ATTACH ? AS real", (str(Path(real).resolve()),))  # only read from
    for table in ("taxonomies", "sources", "chunks"):  # the explainer step searches the real index
        store.conn.execute(f"INSERT OR IGNORE INTO {table} SELECT * FROM real.{table}")  # noqa: S608
    store.conn.commit()
    store.conn.execute("DETACH real")
    store.conn.close()


def seed_questions(folder: Path, name: str, embed: Callable[[str], np.ndarray]) -> None:
    conn = connect(folder, DbFile.APP, Program.APP)
    migrate(conn, DbFile.APP, Program.APP)
    for question in fixture(name, "_questions"):
        asked = datetime.fromisoformat(question["asked_at"])
        year, week, _ = asked.isocalendar()
        conn.execute(
            "INSERT INTO questions (received_at, week, text, intent, topic, fund, embedding, status, "
            "updated_at) VALUES (?, ?, ?, 'fact', ?, ?, ?, 'needs_review', ?)",
            (
                asked.isoformat(),
                f"{year}-W{week:02d}",
                question["text"],
                question["topic"],
                question["fund"],
                np.asarray(embed(question["text"]), dtype=np.float32).tobytes(),
                asked.isoformat(),
            ),
        )
    conn.commit()
    conn.close()


def share_answers(folder: Path, shared: Path, direction: str) -> None:
    """Recorded answers in before the run; prompts still waiting for an answer out after it."""
    conn = sqlite3.connect(folder / "pipeline.db")
    conn.execute("ATTACH ? AS shared", (str(shared / "app.db"),))
    if direction == "in":
        conn.execute("INSERT OR IGNORE INTO llm_recordings SELECT * FROM shared.llm_recordings")
    else:
        conn.execute("INSERT OR IGNORE INTO shared.llm_pending SELECT * FROM llm_pending")
        copy_live(conn)
    conn.commit()
    conn.close()


def rows_of(conn: sqlite3.Connection, sql: str, args: tuple = ()) -> list[dict]:
    conn.row_factory = sqlite3.Row
    try:
        return [dict(row) for row in conn.execute(sql, args).fetchall()]
    except sqlite3.OperationalError:
        return []
    finally:
        conn.row_factory = None


def collect(folder: Path, iso_week: str, log: str) -> dict:
    conn = sqlite3.connect(folder / "pipeline.db")
    pulse = rows_of(
        conn, "SELECT * FROM pulses WHERE iso_week = ? ORDER BY created_at DESC LIMIT 1", (iso_week,)
    )
    reviews = {
        row["review_id"]: json.loads(row["data"])
        for row in rows_of(conn, "SELECT review_id, data FROM reviews")
    }
    labels = {
        row["review_id"]: json.loads(row["data"])["theme_id"]
        for row in rows_of(conn, "SELECT review_id, data FROM classifications")
    }
    output = {
        "status": "pulse" if pulse else "no_pulse",
        "log": log,
        "pulse": pulse[0] if pulse else None,
        "theme_weeks": rows_of(
            conn, "SELECT theme_id, count FROM theme_weeks WHERE iso_week = ?", (iso_week,)
        ),
        "groups": rows_of(
            conn, "SELECT label, size, topic, fund FROM question_groups WHERE iso_week = ?", (iso_week,)
        ),
        "explainer": (
            rows_of(conn, "SELECT title, bullets, source_urls, source_ids FROM explainer_drafts") or [None]
        )[0],
        "review_texts": {review_id: data.get("text", "") for review_id, data in reviews.items()},
        "labels": labels,
        "waiting": conn.execute("SELECT COUNT(*) FROM llm_pending").fetchone()[0],
    }
    conn.close()
    return output


def run_week(env: object, run_dir: Path, name: str) -> dict:
    """Run one fixture week through the real weekly job and cache what the weekly evals grade."""
    meta = SUMMARY[name]
    folder = run_dir / "weeks" / name
    if folder.exists():
        for path in folder.glob("*.db"):
            path.unlink()
    folder.mkdir(parents=True, exist_ok=True)
    write_raw(folder, fixture(name))
    seed_pipeline(folder, env.pipeline)
    seed_questions(folder, name, env.embed)
    share_answers(folder, env.shared, "in")
    settings = job_settings(folder)
    paths = settings.paths.model_copy(update={"raw": str(folder / "raw"), "runs": str(folder / "runs")})
    themes = settings.themes.model_copy(update={"min_reviews": MIN_REVIEWS})
    settings = settings.model_copy(update={"paths": paths, "themes": themes})
    today = date.fromisoformat(meta["end"]) + timedelta(days=1)
    log = run_weekly(folder, meta["iso_week"], settings=settings, today=today, activity_name=EVAL_ACTIVITY)
    share_answers(folder, env.shared, "out")
    output = {"week": name, **collect(folder, meta["iso_week"], log)}
    (run_dir / f"{name}.json").write_text(json.dumps(output, indent=2, default=str), encoding="utf-8")
    return output
