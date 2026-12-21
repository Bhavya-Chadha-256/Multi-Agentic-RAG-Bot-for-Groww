"""The question pipeline end to end with stubbed models (tasks 3.4 to 3.11; rules 4, 5 and 8)."""

import json
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from agents.pipeline import QuestionRejected, Services, SourceInfo, process, submit
from agents.schemas import OrchestratorOut, ReplanOut, ReviewOut, SufficiencyOut
from agents.settings import load_agent_settings
from agents.templates import load_templates
from pulse.llm.providers import LiveCallsOff
from pulse.llm.schema import LLMRequest, LLMSchemaError
from rag.retriever import ChunkIndex
from rag.schema import ChatResponse
from store.files import DbFile, Program, connect
from store.migrations import migrate

KIM_URL = "https://files.hdfcfund.com/s3fs-public/2025-11/Common Equity KIM dated November 28, 2025.pdf"
BOOKLET = (
    "https://www.amfiindia.com/uploads/AMFI_Understanding_Mutual_Funds_IAP_Booklet_Final_Website_version.pdf"
)
EXIT_TEXT = (
    "Exit Load: 1.00% if units are redeemed within 1 year from the date of allotment. Nil after 1 year."
)
NOW = datetime(2026, 12, 21, 10, 0, tzinfo=UTC)


class FileStore:
    def __init__(self, folder: Path) -> None:
        self.conn = connect(folder, DbFile.APP, Program.APP)
        migrate(self.conn, DbFile.APP, Program.APP)
        self.writes = 0

    def write(self, change: Callable) -> Any:  # matches the AppStore protocol
        result = change(self.conn)
        self.conn.commit()
        self.writes += 1
        return result

    def read(self, query: Callable) -> Any:
        return query(self.conn)


class StubLLM:
    """Answers each stage from a queue; a stage with no answers left raises LiveCallsOff."""

    def __init__(self, answers: dict[str, list]) -> None:
        self.answers = {stage: list(items) for stage, items in answers.items()}
        self.stages: list[str] = []

    def structured(self, request: LLMRequest) -> Any:
        self.stages.append(request.stage)
        queue = self.answers.get(request.stage) or []
        if not queue:
            raise LiveCallsOff("stub")
        answer = queue.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def route(intent: str, topic: str = "exit_load", fund: str = "hdfc_mid_cap") -> OrchestratorOut:
    return OrchestratorOut(
        intent=intent, topic=topic, fund=fund, confidence=0.9, rephrased_question="What is it?"
    )


def chunk_index(vector: np.ndarray) -> ChunkIndex:
    row = {
        "chunk_id": "07-0001",
        "doc_id": 7,
        "content": EXIT_TEXT,
        "document_name": "Common Equity KIM",
        "publisher": "HDFC AMC",
        "year": "2025",
        "section_heading": "Load structure",
        "source_url": KIM_URL,
        "fund": "multiple",
    }
    return ChunkIndex([row], vector.reshape(1, -1).astype(np.float32))


def services(tmp_path: Path, llm: StubLLM, chunk_vector: np.ndarray | None = None) -> Services:
    query_vector = np.array([1, 0, 0, 0], dtype=np.float32)
    sources = {
        7: SourceInfo("Common Equity KIM", "HDFC AMC", KIM_URL, "2026-12-20T10:00:00", "hash-7"),
        21: SourceInfo("Mutual Funds Made Simple", "AMFI", BOOKLET, "2026-12-19T09:00:00", "hash-21"),
    }
    vector = query_vector if chunk_vector is None else chunk_vector
    return Services(
        llm,
        FileStore(tmp_path),
        chunk_index(vector),
        lambda text: query_vector,
        sources,
        load_agent_settings(),
        load_templates(),
        clock=lambda: NOW,
    )


def ask(svc: Services, text: str) -> tuple[int, dict]:
    question_id = submit(svc.store, text, now=NOW)
    draft_id = process(svc, question_id)
    svc.store.conn.row_factory = sqlite3.Row
    draft = svc.store.conn.execute("SELECT * FROM drafts WHERE id = ?", (draft_id,)).fetchone()
    svc.store.conn.row_factory = None
    return question_id, dict(draft) if draft else {}


def good_draft() -> ChatResponse:
    return ChatResponse(
        sentences=["The exit load is 1.00% if units are redeemed within 1 year."], citation_chunk_id="07-0001"
    )


def test_a_fact_question_becomes_a_cited_reviewed_draft(tmp_path: Path) -> None:
    llm = StubLLM(
        {
            "orchestrate": [route("fact")],
            "draft": [good_draft()],
            "review": [ReviewOut(passed=True, issues=[])],
        }
    )
    question_id, draft = ask(services(tmp_path, llm), "What is the exit load of HDFC Mid Cap Fund?")
    assert draft["route"] == "rag" and draft["status"] == "needs_review"
    assert draft["body"].splitlines()[1] == f"Source: {KIM_URL}"
    assert draft["body"].splitlines()[2] == "Last updated from sources: 2026-12-20"
    assert json.loads(draft["prompt_versions"])["drafter"] == "drafter-v4"
    assert llm.stages == ["orchestrate", "draft", "review"]


def test_the_trace_shows_orchestrator_retrieval_and_reviewer_as_separate_steps(tmp_path: Path) -> None:
    llm = StubLLM(
        {
            "orchestrate": [route("fact")],
            "draft": [good_draft()],
            "review": [ReviewOut(passed=True, issues=[])],
        }
    )
    svc = services(tmp_path, llm)
    question_id, _ = ask(svc, "What is the exit load of HDFC Mid Cap Fund?")
    agents = [
        row[0]
        for row in svc.store.conn.execute(
            "SELECT agent FROM traces WHERE question_id = ? ORDER BY id", (question_id,)
        )
    ]
    assert agents == ["guard", "orchestrator", "rag", "drafter", "reviewer"]


def test_rte_02_code_overrides_the_orchestrator_on_advice(tmp_path: Path) -> None:
    llm = StubLLM({"orchestrate": [route("fact")]})
    _, draft = ask(services(tmp_path, llm), "What is the exit load, and should I invest?")
    assert draft["route"] == "refusal"
    assert f"Source: {BOOKLET}" in draft["body"]
    assert "Flagged: user asked for advice" in json.loads(draft["flags"])
    assert llm.stages == ["orchestrate"]


def test_account_specific_and_out_of_scope_use_their_templates(tmp_path: Path) -> None:
    llm = StubLLM({"orchestrate": [route("account_specific"), route("out_of_scope")]})
    svc = services(tmp_path, llm)
    _, handover = ask(svc, "Where is my redemption money?")
    _, fallback = ask(svc, "How do I buy a car loan?")
    assert handover["route"] == "handover" and "Source:" not in handover["body"]
    assert handover["body"] == load_templates().handover  # no drafted answer: the agent writes it (RTE-16)
    assert "Account question: write this reply yourself" in json.loads(handover["flags"])
    assert fallback["route"] == "fallback" and fallback["body"] == load_templates().out_of_scope


def test_rte_10_an_unreadable_orchestrator_answer_falls_back_with_a_flag(tmp_path: Path) -> None:
    llm = StubLLM({"orchestrate": [LLMSchemaError("bad json twice")]})
    _, draft = ask(services(tmp_path, llm), "What is the exit load of HDFC Mid Cap Fund?")
    assert draft["route"] == "fallback" and "Could not classify" in json.loads(draft["flags"])


def test_rag_07_three_failed_rounds_give_the_fallback_naming_documents(tmp_path: Path) -> None:
    llm = StubLLM(
        {"orchestrate": [route("fact")], "replan": [ReplanOut(move="rewrite", source_id=0, query="load")] * 2}
    )
    svc = services(tmp_path, llm, chunk_vector=np.array([0, 1, 0, 0], dtype=np.float32))
    _, draft = ask(svc, "What is the exit load of HDFC Mid Cap Fund?")
    assert draft["route"] == "fallback"
    assert "Common Equity KIM" in draft["body"]
    assert json.loads(draft["routing_note"])["retrieval_rounds"] == 3


def test_drf_10_a_double_reviewer_failure_is_flagged_could_not_verify(tmp_path: Path) -> None:
    failed = ReviewOut(passed=False, issues=["claim not in passage"])
    llm = StubLLM(
        {"orchestrate": [route("fact")], "draft": [good_draft(), good_draft()], "review": [failed, failed]}
    )
    _, draft = ask(services(tmp_path, llm), "What is the exit load of HDFC Mid Cap Fund?")
    assert draft["route"] == "fallback" and "Could not verify" in json.loads(draft["flags"])
    assert llm.stages.count("draft") == 2


def test_drf_01_a_citation_not_sent_is_rewritten_once(tmp_path: Path) -> None:
    wrong = ChatResponse(sentences=["The exit load is 1.00%."], citation_chunk_id="99-0000")
    llm = StubLLM(
        {
            "orchestrate": [route("fact")],
            "draft": [wrong, good_draft()],
            "review": [ReviewOut(passed=True, issues=[])],
        }
    )
    _, draft = ask(services(tmp_path, llm), "What is the exit load of HDFC Mid Cap Fund?")
    assert draft["route"] == "rag" and llm.stages.count("draft") == 2


def test_the_grey_band_runs_the_sufficiency_check(tmp_path: Path) -> None:
    grey = np.array([0.85, 0.5268, 0, 0], dtype=np.float32)
    llm = StubLLM(
        {
            "orchestrate": [route("fact")],
            "sufficiency": [SufficiencyOut(enough=True, chunk_id="07-0001")],
            "draft": [good_draft()],
            "review": [ReviewOut(passed=True, issues=[])],
        }
    )
    _, draft = ask(services(tmp_path, llm, chunk_vector=grey), "What is the exit load of HDFC Mid Cap Fund?")
    assert draft["route"] == "rag" and "sufficiency" in llm.stages


def test_pii_08_the_notice_takes_the_first_sentence_and_the_draft_gets_two(tmp_path: Path) -> None:
    llm = StubLLM(
        {
            "orchestrate": [route("fact")],
            "draft": [good_draft()],
            "review": [ReviewOut(passed=True, issues=[])],
        }
    )
    question_id, draft = ask(
        services(tmp_path, llm), "My PAN is ABCDE1234F. What is the exit load of HDFC Mid Cap?"
    )
    assert draft["body"].startswith("Please don't share personal details")
    assert "Flagged: personal data removed" in json.loads(draft["flags"])


def test_rule_4_the_raw_pan_never_reaches_storage(tmp_path: Path) -> None:
    llm = StubLLM(
        {
            "orchestrate": [route("fact")],
            "draft": [good_draft()],
            "review": [ReviewOut(passed=True, issues=[])],
        }
    )
    svc = services(tmp_path, llm)
    ask(svc, "My PAN is ABCDE1234F and phone 9870123456. What is the exit load of HDFC Mid Cap?")
    svc.store.conn.commit()
    dump = "\n".join(svc.store.conn.iterdump())
    assert "ABCDE1234F" not in dump and "9870123456" not in dump
    assert "[pan]" in dump


def test_pii_07_a_question_of_only_personal_data_gets_the_fallback_with_no_model_call(tmp_path: Path) -> None:
    llm = StubLLM({})
    _, draft = ask(services(tmp_path, llm), "ABCDE1234F 9870123456")
    assert draft["route"] == "fallback" and draft["body"].startswith("Please don't share")
    assert llm.stages == []


def test_a_spent_budget_leaves_the_question_waiting(tmp_path: Path) -> None:
    svc = services(tmp_path, StubLLM({}))
    question_id = submit(svc.store, "What is the exit load of HDFC Mid Cap Fund?", now=NOW)
    assert process(svc, question_id) is None
    status = svc.store.conn.execute("SELECT status FROM questions WHERE id = ?", (question_id,)).fetchone()[0]
    assert status == "waiting_for_budget"


@pytest.mark.parametrize("text", ["", "   ", "x" * 1001])
def test_rte_12_empty_or_long_questions_are_rejected_and_not_stored(tmp_path: Path, text: str) -> None:
    store = FileStore(tmp_path)
    with pytest.raises(QuestionRejected):
        submit(store, text)
    assert store.conn.execute("SELECT COUNT(*) FROM questions").fetchone()[0] == 0


def test_a_near_identical_question_reuses_the_approved_reply(tmp_path: Path) -> None:
    llm = StubLLM(
        {
            "orchestrate": [route("fact"), route("fact")],
            "draft": [good_draft()],
            "review": [ReviewOut(passed=True, issues=[])],
        }
    )
    svc = services(tmp_path, llm)
    _, first = ask(svc, "What is the exit load of HDFC Mid Cap Fund?")
    svc.store.conn.execute(
        "UPDATE drafts SET status = 'approved', decided_at = ? WHERE id = ?",
        (NOW.isoformat(timespec="seconds"), first["id"]),
    )
    _, second = ask(svc, "What's the exit load for HDFC Mid Cap Fund?")
    assert second["cached_from"] == first["id"] and second["body"] == first["body"]
    assert llm.stages.count("draft") == 1


def test_exp_01_a_changed_source_is_not_reused(tmp_path: Path) -> None:
    llm = StubLLM(
        {
            "orchestrate": [route("fact"), route("fact")],
            "draft": [good_draft(), good_draft()],
            "review": [ReviewOut(passed=True, issues=[])] * 2,
        }
    )
    svc = services(tmp_path, llm)
    _, first = ask(svc, "What is the exit load of HDFC Mid Cap Fund?")
    svc.store.conn.execute(
        "UPDATE drafts SET status = 'approved', decided_at = ?, source_hash = 'old' WHERE id = ?",
        (NOW.isoformat(timespec="seconds"), first["id"]),
    )
    _, second = ask(svc, "What is the exit load of HDFC Mid Cap Fund?")
    assert second["cached_from"] is None and llm.stages.count("draft") == 2


def test_an_active_explainer_is_used_before_search_and_its_reuse_count_rises(tmp_path: Path) -> None:
    llm = StubLLM(
        {
            "orchestrate": [route("fact")],
            "draft": [
                ChatResponse(
                    sentences=["The exit load is 1.00% within 1 year."], citation_chunk_id="explainer-1-0"
                )
            ],
            "review": [ReviewOut(passed=True, issues=[])],
        }
    )
    svc = services(tmp_path, llm, chunk_vector=np.array([0, 1, 0, 0], dtype=np.float32))
    svc.store.conn.execute(
        "INSERT INTO explainers (draft_id, origin, iso_week, topic, fund, title, question, bullets, "
        "source_urls, source_ids, source_hashes, embedding, status, prompt_version, created_at) "
        "VALUES ('d1', 'weekly', "
        "'2026-W52', 'exit_load', 'none', 'Exit load basics', 'What is an exit load?', ?, ?, '[7, 21]', "
        "'[\"hash-7\", \"hash-21\"]', ?, 'active', 'explainer-v1', '2026-12-21')",
        (
            json.dumps(["The exit load is 1.00% within 1 year."]),
            json.dumps([KIM_URL, BOOKLET]),
            np.array([1, 0, 0, 0], dtype=np.float32).tobytes(),
        ),
    )
    _, draft = ask(svc, "What is the exit load of HDFC Mid Cap Fund?")
    assert draft["route"] == "rag" and draft["explainer_id"] == 1
    assert f"Source: {KIM_URL}" in draft["body"]
    assert "Explainer reused: Exit load basics" in json.loads(draft["flags"])
    assert svc.store.conn.execute("SELECT reuse_count FROM explainers").fetchone()[0] == 1


def test_rte_04_an_out_of_scope_question_says_what_the_app_covers(tmp_path: Path) -> None:
    llm = StubLLM({"orchestrate": [route("out_of_scope")]})
    _, draft = ask(services(tmp_path, llm), "What is the exit load of SBI Small Cap Fund?")
    assert draft["route"] == "fallback" and draft["body"] == load_templates().out_of_scope
    assert "five HDFC funds" in draft["body"] and "Groww support" not in draft["body"]
