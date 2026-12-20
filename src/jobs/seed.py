"""Create pipeline.db from deploy/snapshot/pulse.db.gz and migrate it (Implementation task 1.1).

python -m jobs.seed
"""

from __future__ import annotations

from jobs.common import data_dir, open_pipeline, seed_pipeline


def main() -> int:
    folder = data_dir()
    seeded = seed_pipeline(folder)
    store = open_pipeline(folder)
    reviews = store.conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0]
    labels = store.conn.execute("SELECT COUNT(*) FROM classifications").fetchone()[0]
    newest = store.latest_posted_at()
    print(
        f"{'Seeded' if seeded else 'Kept'} {folder / 'pipeline.db'}: {reviews} reviews, {labels} labels, "
        f"newest review {newest:%Y-%m-%d}"
        if newest
        else "no reviews"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
