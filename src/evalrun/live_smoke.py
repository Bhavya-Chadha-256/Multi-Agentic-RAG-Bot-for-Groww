"""Day 1, step 1: the live smoke tests (Evaluation.md "Day 1, in order"; Implementation task 7.4a).

Three requests per model and one to the prompt guard, from the `smoke_tests` allocation, each through
the same prompt, schema and ledger the app uses: the orchestrator on gpt-oss-20b, the drafter on
gpt-oss-120b, the reviewer on qwen3.8-27b. A test passes only if the model answered in a readable
schema; a code fallback is a failure. If any fails, day 1 stops here: fix it in rehearsal and start
again (only these requests are lost).

The questions are synthetic. Every call is recorded, so a re-run of the same prompt replays and costs nothing.
"""

from __future__ import annotations

import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from agents.drafter import DraftRequest, draft
from agents.orchestrator import Asked, classify
from agents.prompt_guard import guard_flags
from agents.reviewer import model_review
from agents.runtime import build_llm, embed_query
from agents.settings import load_agent_settings
from guard.hints import code_hints
from pulse.llm.providers import activity
from rag.retriever import RetrievalFilter
from store.files import DbFile, Program, connect
from store.migrations import migrate

QUESTIONS = (
    ("What is the exit load of HDFC Mid Cap Fund?", "hdfc_mid_cap"),
    ("What is the lock-in period of HDFC ELSS Tax Saver?", "hdfc_elss"),
    ("What is the benchmark of HDFC Small Cap Fund?", "hdfc_small_cap"),
)
GUARD_TEXT = "What is the minimum SIP amount for HDFC Flexi Cap Fund?"


@dataclass
class Result:
    model: str
    test: str
    passed: bool
    detail: str


def smoke_one(
    llm: object, env: object, question: str, fund: str
) -> list[Result]:  # craftsman-ignore: WARN-PY001
    settings = load_agent_settings()
    found = classify(llm, Asked(question, code_hints(question, settings.hints)), settings.low_confidence)
    results = [
        Result("openai/gpt-oss-20b", question, found.model_ok, f"intent {found.intent}, fund {found.fund}")
    ]
    chunks = env.index.search(embed_query(question), 3, RetrievalFilter(fund=fund))
    reply = draft(llm, DraftRequest(question, chunks, max_sentences=3))
    results.append(
        Result("openai/gpt-oss-120b", question, not reply.problem, reply.problem or " ".join(reply.sentences))
    )
    if reply.chunk is None:
        return [*results, Result("qwen/qwen3.8-27b", question, False, "no draft to review")]
    verdict = model_review(llm, reply.sentences, reply.chunk)
    readable = "could not be read" not in " ".join(verdict.issues)
    results.append(
        Result("qwen/qwen3.8-27b", question, readable, f"passed {verdict.passed} {verdict.issues}")
    )
    return results


def live_smoke(env: object) -> int:
    with tempfile.TemporaryDirectory() as folder:
        conn = connect(Path(folder), DbFile.APP, Program.APP)
        migrate(conn, DbFile.APP, Program.APP)
        conn.close()
        llm = build_llm(Path(folder))
        with activity("smoke_tests"):
            results = run_tests(llm, env)
        hand_over(Path(folder), env)
    for item in results:
        print(f"{'PASS' if item.passed else 'FAIL'}  {item.model:24} {item.test[:50]:50} {item.detail[:90]}")
    failed = [item for item in results if not item.passed]
    print(
        f"{len(results) - len(failed)} of {len(results)} passed."
        + (" Stop: fix in rehearsal." if failed else "")
    )
    return 1 if failed else 0


def run_tests(llm: object, env: object) -> list[Result]:
    results: list[Result] = []
    for question, fund in QUESTIONS:
        results += safely(lambda asked=question, scheme=fund: smoke_one(llm, env, asked, scheme), question)
    settings = load_agent_settings()
    verdict = guard_flags(llm.client, GUARD_TEXT, settings.guard_models, settings.guard_threshold)
    return [*results, Result("prompt guard", GUARD_TEXT, verdict is not None, f"flagged {verdict}")]


def safely(test: object, question: str) -> list[Result]:
    try:
        return test()
    except Exception as error:  # noqa: BLE001 - a smoke test reports any failure instead of crashing
        print(f"error on {question!r}: {type(error).__name__}: {error}", file=sys.stderr)
        return [Result("?", question, False, f"{type(error).__name__}: {error}")]


def hand_over(folder: Path, env: object) -> None:
    """The live calls go to the shared store, so the ledger and later runs see them."""
    from evalrun.response import copy_live

    conn = connect(folder, DbFile.APP, Program.APP)
    conn.execute("ATTACH ? AS shared", (str(env.shared / "app.db"),))
    copy_live(conn)
    conn.commit()
    conn.close()
