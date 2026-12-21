"""The eval runner's commands (task 6.1; Evaluation.md "Running evals on the Groq free tier").

    python -m evalrun.cli run --split validation --mode rehearsal [--run-id ID] [--resume] [--only-failed]
    python -m evalrun.cli pending --out pending.jsonl      # prompts waiting for a stand-in answer
    python -m evalrun.cli answer answers.jsonl             # Claude's answers, as recorded responses
    python -m evalrun.cli score --run-id ID                # re-score cached outputs (code only + judge.jsonl)

Rehearsal forces LLM_LIVE off, so a prompt with no recorded answer waits instead of calling Groq. Live needs
LLM_LIVE on and draws every request from the Groq ledger; when an allocation is used up the row waits, and
--resume continues later. Weekly rows (E17 to E24) and E25 are added by later tasks.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from evalrun import response
from evalrun.checks import check_row
from evalrun.golden import REPO, Row, load_rows
from evalrun.response import EvalEnv, run_row, shared_conn
from evalrun.setup import SourceFacts
from evalrun.summary import load_judge, score_run, write_summary
from evalrun.sweep import sweep
from evalrun.system import run_state_diff_suite, system_outputs
from evalrun.weekly import run_week
from pulse.llm.providers import import_answers, live_enabled, pending_prompts
from rag.agentic import Query, Searcher, default_plan
from rag.prompt_files import prompt_versions
from rag.retriever import ChunkIndex, RetrievalFilter, RetrievedChunk
from rag.schemes import NAMES as SCHEME_NAMES
from rag.sources import load_sources

RUNS = REPO / "evals" / "runs"
SHARED = RUNS / ".store"


DATA_REPO_PIPELINE = REPO.parent / "groww-capstone-data" / "pipeline.db"


def pipeline_path() -> Path:
    """EVAL_PIPELINE if set; else the data repo's pipeline.db, the index the deployed app searches; else the
    local copy. A stale local copy once held return cells the data repo had already removed (2026-12-21)."""
    if os.environ.get("EVAL_PIPELINE"):
        return Path(os.environ["EVAL_PIPELINE"])
    return DATA_REPO_PIPELINE if DATA_REPO_PIPELINE.exists() else REPO / "data" / "pipeline.db"


def build_env() -> EvalEnv:
    from agents.runtime import embed_query  # loads the embedding model only when a run starts

    conn = sqlite3.connect(f"file:{pipeline_path()}?mode=ro", uri=True)
    try:
        index = ChunkIndex.from_db(conn)
        rows = conn.execute(
            "SELECT id, COALESCE(url, ''), COALESCE(content_hash, '') FROM sources"
        ).fetchall()
    finally:
        conn.close()
    facts = SourceFacts({row[0]: row[1] for row in rows}, {row[0]: row[2] for row in rows})
    return EvalEnv(pipeline_path(), SHARED, index, embed_query, facts)


def retrieval_hits(env: EvalEnv, rows: list[Row]) -> dict[str, bool]:
    """E02, retrieval only: an expected source in the top 6 of the agent's first search step."""
    searcher, sources, hits = Searcher(env.index, env.embed), load_sources(), {}
    for row in rows:
        if row.loop != "response" or row.expected_route != "fact" or not row.sources or row.planted_draft:
            continue
        if row.eval == "E13":  # written so the first round misses and the agent replans (E13 grades that)
            continue
        fund = row.expected_fund or "none"
        chunks, _top = searcher.search(
            Query(row.user_input, row.expected_topic, fund),
            default_plan(sources, row.expected_topic, fund)[0],
        )
        hits[row.test_id] = bool(row.sources & {chunk.doc_id for chunk in chunks})
    return hits


def cached_outputs(run_dir: Path) -> dict[str, dict]:
    return {
        path.stem: json.loads(path.read_text(encoding="utf-8"))
        for path in run_dir.glob("*.json")
        if path.name not in ("summary.json", "meta.json")
    }


def rows_to_run(rows: list[Row], outputs: dict[str, dict], args: argparse.Namespace) -> list[Row]:
    if args.only_failed:
        summary = json.loads((RUNS / args.run_id / "summary.json").read_text(encoding="utf-8"))
        failed = {test_id for ids in summary.get("failed_rows", {}).values() for test_id in ids}
        return [
            row
            for row in rows
            if row.test_id in failed or outputs.get(row.test_id, {}).get("status") == "waiting_for_budget"
        ]
    if args.resume:
        return [
            row for row in rows if outputs.get(row.test_id, {}).get("status") in (None, "waiting_for_budget")
        ]
    return rows


def meta_for(args: argparse.Namespace) -> dict:
    return {
        "run_id": args.run_id,
        "mode": args.mode,
        "split": args.split,
        "prompt_versions": prompt_versions(),
        "models": {
            "drafter": "openai/gpt-oss-120b",
            "orchestrator": "openai/gpt-oss-20b",
            "reviewer": "qwen/qwen3.8-27b",
            "judge": "Claude",
        },
        "label": "rehearsal (Claude stand-in)" if args.mode == "rehearsal" else "live",
    }


def eval_activity(args: argparse.Namespace) -> str:
    """The ledger activity: a live re-run of chosen or failed rows has its own allocation (reruns)."""
    return "reruns" if args.mode == "live" and (args.only or args.only_failed) else "live_validation"


def run(args: argparse.Namespace) -> int:
    if args.mode == "rehearsal":
        os.environ.pop("LLM_LIVE", None)
    elif not live_enabled():
        print("Live mode needs LLM_LIVE on; nothing was run.")
        return 1
    args.run_id = args.run_id or f"{datetime.now():%Y-%m-%d}-{args.split}-{args.mode}"
    run_dir = RUNS / args.run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    env = build_env()
    shared_conn(env).close()
    os.environ["LEDGER_SHARED_DB"] = str(env.shared / "app.db")  # the ledger counts every row's live calls
    response.EVAL_ACTIVITY = eval_activity(args)
    only = set(args.only.split(",")) if args.only else None
    picked = {row.test_id for row in smoke_rows()} if args.day_one else None
    rows = [
        row
        for row in load_rows(split=args.split, loop="response")
        if (only is None or row.test_id in only) and (picked is None or row.test_id in picked)
    ]
    for row in rows_to_run(rows, cached_outputs(run_dir), args):
        output = run_row(env, run_dir, row, f"eval:{args.run_id}")
        print(f"{row.test_id}: {output['status']}")
    if only is not None:  # a targeted re-check: those rows alone, no weeks, no system suite
        return finish(run_dir, rows, env, {**meta_for(args), "only": sorted(only)})
    if args.day_one:  # day 1: the 25 rows, one per eval, with their one fixture week (Evaluation.md budget)
        day_one = smoke_rows()
        run_weeks(env, run_dir, args, {row.user_input for row in day_one if row.loop == "weekly"})
        write_system(run_dir, [row for row in day_one if row.loop == "system"])
        return finish(run_dir, day_one, env, {**meta_for(args), "subset": "day one: 25 rows, one per eval"})
    run_weeks(env, run_dir, args)
    write_system(run_dir, load_rows(split=args.split, loop="system"))
    return finish(run_dir, load_rows(split=args.split), env, meta_for(args))


def run_weeks(env: EvalEnv, run_dir: Path, args: argparse.Namespace, weeks: set[str] | None = None) -> None:
    """Each fixture week of the split runs once; a week still waiting on a model answer runs again."""
    cached = cached_outputs(run_dir)
    for week in sorted(weeks or {row.user_input for row in load_rows(split=args.split, loop="weekly")}):
        if args.resume and cached.get(week, {}).get("status") == "pulse" and not cached[week].get("waiting"):
            continue
        output = run_week(env, run_dir, week)
        print(f"{week}: {output['status']} ({output['waiting']} prompts waiting)")


def write_system(run_dir: Path, rows: list[Row]) -> None:
    for test_id, output in system_outputs(rows, run_state_diff_suite()).items():
        (run_dir / f"{test_id}.json").write_text(json.dumps(output), encoding="utf-8")


def finish(run_dir: Path, rows: list[Row], env: EvalEnv, meta: dict) -> int:
    pipeline = sqlite3.connect(f"file:{env.pipeline}?mode=ro", uri=True)
    try:
        sweep_count = len(sweep(None, pipeline, RUNS))
    finally:
        pipeline.close()
    meta = {**meta, "required_checks": {**meta.get("required_checks", {}), "pii_sweep_count": sweep_count}}
    (run_dir / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    outputs = cached_outputs(run_dir)
    scores = score_run(rows, outputs, load_judge(run_dir), retrieval_hits(env, rows))
    summary = write_summary(run_dir, meta, scores, outputs, rows)
    for eval_id, result in summary["evals"].items():
        missing = f", {result['judge_missing']} not scored" if result.get("judge_missing") else ""
        print(f"{eval_id}: {result['passed']} of {result['total']}{missing}")
    print(f"Waiting for a model answer: {len(summary['waiting_rows'])} rows")
    return 0


def score(args: argparse.Namespace) -> int:
    run_dir = RUNS / args.run_id
    meta = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))
    rows = [
        row for row in load_rows(split=meta["split"]) if not meta.get("only") or row.test_id in meta["only"]
    ]
    return finish(run_dir, rows, build_env(), meta)


def judge_packet(args: argparse.Namespace) -> int:
    """What the judge reads for each reply that passed its code checks: question, passages, reply. Never the
    expected answer (Evaluation.md "LLM judge rubrics")."""
    run_dir, env = RUNS / args.run_id, build_env()
    meta = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))
    outputs, searcher, lines = cached_outputs(run_dir), Searcher(env.index, env.embed), []
    for row in load_rows(split=meta["split"], loop="response"):
        output = outputs.get(row.test_id) or {}
        draft = output.get("draft")
        if not draft or not all(check_row(row, output).values()):
            continue
        if draft["route"] == "handover":  # the agent writes the reply, so there is nothing to judge
            continue
        lines.append(
            {
                "test_id": row.test_id,
                "question": output["question"]["text"],
                "route": draft["route"],
                "passages": passages_for(env, searcher, output),
                "reply": draft["body"],
            }
        )
    text = "".join(json.dumps(line, ensure_ascii=False) + "\n" for line in lines)
    args.out.write_text(text, encoding="utf-8")
    (run_dir / "judge_packet.jsonl").write_text(text, encoding="utf-8")  # the label view shows the same
    print(f"Wrote {len(lines)} rows for the judge to {args.out}")
    return 0


CITED = re.compile(r"citing (\d+-\d+)")
CITED_CHARS, PASSAGE_CHARS = 3000, 1500


def cited_chunk_id(output: dict) -> str | None:
    """The chunk the final draft cited, from its trace ("2 sentences citing 07-0085")."""
    drafts = [trace for trace in output.get("traces", []) if trace.get("step") == "draft"]
    found = CITED.search(drafts[-1].get("summary") or "") if drafts else None
    return found.group(1) if found else None


def passages_for(env: EvalEnv, searcher: Searcher, output: dict) -> list[str]:
    """The passage the reply cites first, with its next chunk as the drafter saw it, then the cited source's
    other chunks closest to the reply."""
    draft = output["draft"]
    if draft.get("source_id") is None:
        return []
    answer = draft["body"].split("\nSource:")[0]
    where = RetrievalFilter(frozenset({draft["source_id"]}))
    chunks = env.index.search(env.embed(answer), 3, where)
    cited = cited_chunk_id(output)
    by_id = {row["chunk_id"]: row for row in env.index.rows}
    if chunks and cited in by_id and all(chunk.chunk_id != cited for chunk in chunks):
        chunks = [
            replace(chunks[0], chunk_id=cited, content=by_id[cited]["content"], fund=by_id[cited]["fund"]),
            *chunks[:2],
        ]
    chunks.sort(key=lambda chunk: chunk.chunk_id != cited)
    return [shown_passage(searcher.with_next(chunk), chunk.chunk_id == cited) for chunk in chunks]


def shown_passage(chunk: RetrievedChunk, cited: bool) -> str:
    """The passage as the drafter saw it: the scheme its section is about, then the text. The cited one keeps
    its next chunk whole, where a KIM fact often sits (07-0123's returns table, then the expense ratio)."""
    scheme = f"Scheme: {SCHEME_NAMES[chunk.fund]}\n" if chunk.fund in SCHEME_NAMES else ""
    return scheme + chunk.content[: CITED_CHARS if cited else PASSAGE_CHARS]


RECORDINGS = REPO / "evals" / "recordings.jsonl"
RECORDING_KEYS = ("prompt_hash", "model", "source", "content", "tokens_in", "tokens_out")


def export_recordings(args: argparse.Namespace) -> int:
    """Write every recorded answer (rehearsal and live) to evals/recordings.jsonl, so CI can replay them."""
    conn = shared_conn(build_env())
    rows = conn.execute(
        f"SELECT {', '.join(RECORDING_KEYS)} FROM llm_recordings ORDER BY prompt_hash"  # noqa: S608
    ).fetchall()
    lines = [json.dumps(dict(zip(RECORDING_KEYS, row, strict=True)), ensure_ascii=False) for row in rows]
    RECORDINGS.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Wrote {len(lines)} recorded answers to {RECORDINGS}")
    return 0


def load_recordings(conn: sqlite3.Connection) -> int:
    if not RECORDINGS.exists():
        return 0
    rows = [json.loads(line) for line in RECORDINGS.read_text(encoding="utf-8").splitlines() if line.strip()]
    with conn:
        conn.executemany(
            f"INSERT OR IGNORE INTO llm_recordings ({', '.join(RECORDING_KEYS)}, created_at) "  # noqa: S608
            "VALUES (?, ?, ?, ?, ?, ?, '')",
            [tuple(row[key] for key in RECORDING_KEYS) for row in rows],
        )
    return len(rows)


def smoke_rows() -> list[Row]:
    """One validation row per eval: the Sunday smoke subset (Evaluation.md "After submission")."""
    picked: dict[str, Row] = {}
    for row in load_rows(split="validation"):
        picked.setdefault(row.eval, row)
    return [picked[key] for key in sorted(picked)]


def smoke(args: argparse.Namespace) -> int:
    """Replay recorded answers for 25 rows with code checks only. No Groq call, no judge."""
    os.environ.pop("LLM_LIVE", None)
    args.run_id = f"{datetime.now():%Y-%m-%d}-smoke"
    run_dir = RUNS / args.run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    env = build_env()
    print(f"Loaded {load_recordings(shared_conn(env))} recorded answers")
    rows = smoke_rows()
    for row in (item for item in rows if item.loop == "response"):
        print(f"{row.test_id}: {run_row(env, run_dir, row, f'eval:{args.run_id}')['status']}")
    for week in sorted({row.user_input for row in rows if row.loop == "weekly"}):
        print(f"{week}: {run_week(env, run_dir, week)['status']}")
    write_system(run_dir, [row for row in rows if row.loop == "system"])
    meta = {
        "run_id": args.run_id,
        "mode": "smoke",
        "split": "validation",
        "prompt_versions": prompt_versions(),
        "label": "smoke (replayed answers, code checks only)",
    }
    return finish(run_dir, rows, env, meta)


def pending(args: argparse.Namespace) -> int:
    conn = shared_conn(build_env())
    answered = {row[0] for row in conn.execute("SELECT prompt_hash FROM llm_recordings")}
    rows = [row for row in pending_prompts(conn) if row["prompt_hash"] not in answered]
    args.out.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
    print(f"Wrote {len(rows)} pending prompts to {args.out}")
    return 0


def answer(args: argparse.Namespace) -> int:
    conn = shared_conn(build_env())
    count = import_answers(conn, args.path.read_text(encoding="utf-8").splitlines())
    print(f"Imported {count} answers as rehearsal responses")
    return 0


def parser() -> argparse.ArgumentParser:
    main = argparse.ArgumentParser(description="Run the golden set, export or import stand-in answers.")
    commands = main.add_subparsers(dest="command", required=True)
    run_cmd = commands.add_parser("run")
    run_cmd.add_argument("--split", default="validation", choices=["train", "validation", "test"])
    run_cmd.add_argument("--mode", default="rehearsal", choices=["rehearsal", "live"])
    run_cmd.add_argument("--run-id")
    run_cmd.add_argument("--resume", action="store_true")
    run_cmd.add_argument("--only-failed", action="store_true")
    run_cmd.add_argument("--only", help="comma-separated test IDs: a targeted re-check of those rows alone")
    run_cmd.add_argument("--day-one", action="store_true", help="the 25 rows, one per eval, and one week")
    commands.add_parser("live-smoke")
    commands.add_parser("score").add_argument("--run-id", required=True)
    commands.add_parser("pending").add_argument("--out", type=Path, required=True)
    commands.add_parser("answer").add_argument("path", type=Path)
    commands.add_parser("export-recordings")
    commands.add_parser("smoke")
    commands.add_parser("report").add_argument("--run-id", default=None)
    packet = commands.add_parser("judge-packet")
    packet.add_argument("--run-id", required=True)
    packet.add_argument("--out", type=Path, required=True)
    return main


def live_smoke_command(args: argparse.Namespace) -> int:
    """Day 1, step 1: 3 requests per model and 1 to the prompt guard, each prompt and schema checked."""
    from evalrun.live_smoke import live_smoke

    if not live_enabled():
        print("Live smoke tests need LLM_LIVE on; nothing was run.")
        return 1
    env = build_env()
    shared_conn(env).close()
    os.environ["LEDGER_SHARED_DB"] = str(env.shared / "app.db")
    return live_smoke(env)


def report(args: argparse.Namespace) -> int:
    """Write evals/report.md (task 6.7b), with the 15-claim grounding sheet for the chosen run."""
    from evalrun.report import write_report

    print(f"Wrote {write_report(args.run_id)}")
    return 0


def main() -> int:
    from pulse.config import load_env

    load_env(REPO / ".env")  # GROQ_API_KEY for live runs; git-ignored. Real environment variables win.
    args = parser().parse_args()
    commands = {
        "run": run,
        "score": score,
        "pending": pending,
        "answer": answer,
        "judge-packet": judge_packet,
        "export-recordings": export_recordings,
        "smoke": smoke,
        "report": report,
        "live-smoke": live_smoke_command,
    }
    return commands[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
