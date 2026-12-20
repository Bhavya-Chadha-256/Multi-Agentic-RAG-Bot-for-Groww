"""Rehearsal answers for the question pipeline: Claude stands in for the Groq models before day 1.

Run it on a laptop against a local app.db (never the live data repo's copy, which the deployed app owns):

    DATA_DIR=data python -m agents.rehearsal export --out pending.jsonl
    DATA_DIR=data python -m agents.rehearsal import answers.jsonl

Then process the waiting questions again (the Queue screen's "Retry" button, or a local app); the stored
answers replay with no request spent. Scores from these runs are always labelled rehearsal.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from pulse.llm.providers import import_answers, pending_prompts
from store.files import DbFile, Program, connect
from store.migrations import migrate


def main() -> int:
    parser = argparse.ArgumentParser(description="Export the app's pending prompts, or import answers.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("export").add_argument("--out", type=Path, required=True)
    commands.add_parser("import").add_argument("path", type=Path)
    args = parser.parse_args()
    conn = connect(Path(os.environ.get("DATA_DIR", "data")), DbFile.APP, Program.APP)
    migrate(conn, DbFile.APP, Program.APP)
    if args.command == "export":
        rows = pending_prompts(conn)
        args.out.write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8"
        )
        print(f"Wrote {len(rows)} pending prompts to {args.out}")
        return 0
    print(f"Imported {import_answers(conn, args.path.read_text(encoding='utf-8').splitlines())} answers")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
