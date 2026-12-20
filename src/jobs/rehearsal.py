"""Rehearsal answers: Claude stands in for the Groq models before day 1.

    python -m jobs.rehearsal export --out pending.jsonl
    python -m jobs.rehearsal import answers.jsonl

Export writes each prompt that waited for an answer: {"prompt_hash", "model", "stage", "request"}.
Import reads {"prompt_hash", "content"} lines, where content is the JSON the model would have
returned. The next run replays these answers and labels any score as rehearsal.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from jobs.common import data_dir, open_pipeline
from pulse.llm.providers import import_answers, pending_prompts


def main() -> int:
    parser = argparse.ArgumentParser(description="Export pending prompts, or import rehearsal answers.")
    commands = parser.add_subparsers(dest="command", required=True)
    export = commands.add_parser("export")
    export.add_argument("--out", type=Path, required=True)
    load = commands.add_parser("import")
    load.add_argument("path", type=Path)
    args = parser.parse_args()
    store = open_pipeline(data_dir())
    if args.command == "export":
        rows = pending_prompts(store.conn)
        args.out.write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8"
        )
        print(f"Wrote {len(rows)} pending prompts to {args.out}")
        return 0
    print(
        f"Imported {import_answers(store.conn, args.path.read_text(encoding='utf-8').splitlines())} answers"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
