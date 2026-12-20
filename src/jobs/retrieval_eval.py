"""E02 retrieval hit rate and threshold suggestions, on train and validation rows (task 2.11).

python -m jobs.retrieval_eval
"""

from __future__ import annotations

import json

from jobs.common import data_dir, open_pipeline
from rag.evaluate import hit_rate, score_rows, suggest_thresholds, tuning_rows
from rag.retriever import ChunkIndex


def main() -> int:
    store = open_pipeline(data_dir())
    results = score_rows(ChunkIndex.from_db(store.conn), tuning_rows())
    hits, total = hit_rate(results)
    misses = [
        {"test_id": r.test_id, "expected": sorted(r.expected_sources), "got": r.top_sources}
        for r in results
        if r.expected_source is not None and not r.hit
    ]
    print(
        json.dumps(
            {
                "E02_hit_rate": f"{hits} of {total}" + (f" ({hits / total:.0%})" if total else ""),
                "thresholds": suggest_thresholds(results),
                "misses": misses,
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
