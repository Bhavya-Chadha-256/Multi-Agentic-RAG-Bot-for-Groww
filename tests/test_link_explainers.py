"""Explainers: validator, writer, lifecycle, approval and canonical-first use (tasks 4.4 to 4.7)."""

import json
import sqlite3
from pathlib import Path

import numpy as np

from approvals.explainers import ExplainerForApproval, approve_explainer
from approvals.model import DeliveryTarget
from guard.explainer import check_explainer
from guard.reply import Supporting
from link import explainers
from link.explainer import ExplainerInputs, ExplainerOut, ExplainerSpec, write_explainer
from rag.canonical import Lookup, find_active
from rag.retriever import ChunkIndex
from rag.sources import Source
from store.files import DbFile, Program, connect
from store.migrations import migrate

URL_A = "https://groww.in/help/charges-on-withdrawal"
URL_B = "https://www.amfiindia.com/investor/exit-load"
TEXT_A = (
    "Groww doesn't charge any fees for withdrawals or redemptions. An exit load may apply under the scheme."
)
TEXT_B = "Exit load is charged when units are redeemed within a period set by the scheme, such as 1 year."
RETRIEVED = [Supporting(URL_A, TEXT_A), Supporting(URL_B, TEXT_B)]


def unit(*values: float) -> np.ndarray:
    vector = np.array(values, dtype=np.float32)
    return vector / np.linalg.norm(vector)


def app_db(tmp_path: Path) -> sqlite3.Connection:
    conn = connect(tmp_path, DbFile.APP, Program.APP)
    migrate(conn, DbFile.APP, Program.APP)
    return conn


def add_explainer(conn: sqlite3.Connection, draft_id: str, **values: object) -> int:
    row = {
        "draft_id": draft_id,
        "iso_week": "2026-W52",
        "topic": "charges",
        "fund": "none",
        "title": "Withdrawal charges",
        "question": "Are there charges for withdrawing?",
        "bullets": json.dumps(["Groww charges no fee."]),
        "source_urls": json.dumps([URL_A, URL_B]),
        "source_ids": json.dumps([45, 22]),
        "source_hashes": json.dumps(["h45", "h22"]),
        "prompt_version": "explainer-v1",
        "created_at": "2026-12-21",
    }
    row.update(values)
    explainers.insert(conn, row, "weekly", unit(1, 0, 0).tobytes())
    return conn.execute("SELECT id FROM explainers WHERE draft_id = ?", (draft_id,)).fetchone()[0]


HASHES = {45: "h45", 22: "h22"}


def test_explainer_validator_passes_a_good_one_and_catches_each_rule() -> None:
    assert (
        check_explainer(["Groww doesn't charge any fees for withdrawals."], [URL_A, URL_B], RETRIEVED) == []
    )
    codes = lambda bullets, urls: {issue.code for issue in check_explainer(bullets, urls, RETRIEVED)}  # noqa: E731
    assert "bullet_count" in codes(["x"] * 7, [URL_A, URL_B])
    assert "source_count" in codes(["Fact."], [URL_A, URL_A])  # EXP-09
    assert "source_not_retrieved" in codes(["Fact."], [URL_A, "https://groww.in/other"])
    assert "source_not_allowed" in codes(["Fact."], [URL_A, "https://example.com/x"])
    assert "advice_wording" in codes(["You should redeem after 1 year."], [URL_A, URL_B])
    assert "number_not_in_source" in codes(["The exit load lasts 2 years."], [URL_A, URL_B])


class OneAnswer:
    def __init__(self, *answers: ExplainerOut) -> None:
        self.answers = list(answers)

    def structured(self, request: object) -> ExplainerOut:
        return self.answers.pop(0)


def inputs() -> ExplainerInputs:
    rows = [
        {
            "chunk_id": f"{sid:02d}-0000",
            "doc_id": sid,
            "content": text,
            "document_name": f"Doc {sid}",
            "publisher": "x",
            "year": "2026",
            "section_heading": "",
            "source_url": url,
            "fund": "none",
        }
        for sid, text, url in [(45, TEXT_A, URL_A), (22, TEXT_B, URL_B)]
    ]
    index = ChunkIndex(rows, np.vstack([unit(1, 0, 0), unit(1, 0.2, 0)]))
    sources = [
        Source(45, "Doc 45", "Groww Help", "help", "none", ["charges"], URL_A),
        Source(22, "Doc 22", "AMFI", "amfi", "none", ["charges"], URL_B),
    ]
    return ExplainerInputs(index, lambda text: unit(1, 0, 0), sources, {45: "h45", 22: "h22"}, 0.5)


SPEC = ExplainerSpec(
    "2026-W52-charges-none", "2026-W52", "charges", "none", "Are there charges for withdrawing?"
)


def test_the_writer_retries_once_with_problems_then_saves_a_checked_draft() -> None:
    bad = ExplainerOut(
        found=True, title="Charges", bullets=["Fact."], source_chunk_ids=["45-0000", "45-0000"]
    )
    good = ExplainerOut(
        found=True,
        title="Withdrawal charges",
        bullets=["Groww doesn't charge any fees for withdrawals."],
        source_chunk_ids=["45-0000", "22-0000"],
    )
    draft = write_explainer(OneAnswer(bad, good), inputs(), SPEC)
    assert draft is not None and draft.source_urls == [URL_A, URL_B] and draft.source_hashes == ["h45", "h22"]


def test_exp_08_no_facts_or_not_found_means_no_explainer() -> None:
    missing = ExplainerOut(found=False, title="", bullets=[], source_chunk_ids=[])
    assert write_explainer(OneAnswer(missing), inputs(), SPEC) is None
    empty = ExplainerInputs(ChunkIndex(), lambda text: unit(1, 0, 0), [], {}, 0.5)
    assert write_explainer(OneAnswer(), empty, SPEC) is None


def test_exp_11_copying_drafts_twice_makes_one_explainer(tmp_path: Path) -> None:
    app = app_db(tmp_path)
    pipeline = connect(tmp_path, DbFile.PIPELINE, Program.JOBS)
    migrate(pipeline, DbFile.PIPELINE, Program.JOBS)
    pipeline.execute(
        "INSERT INTO explainer_drafts (id, iso_week, topic, fund, title, question, bullets, source_urls, "
        "source_ids, source_hashes, prompt_version, created_at) VALUES ('d1', '2026-W52', 'charges', 'none', "
        "'t', 'q', '[]', '[]', '[]', '[]', 'v1', '2026-12-21')"
    )
    pipeline.commit()
    assert explainers.copy_new_drafts(app, pipeline, lambda text: unit(1, 0, 0)) == 1
    assert explainers.copy_new_drafts(app, pipeline, lambda text: unit(1, 0, 0)) == 0
    assert app.execute("SELECT COUNT(*) FROM explainers").fetchone()[0] == 1


def test_exp_05_approving_a_second_explainer_retires_the_first(tmp_path: Path) -> None:
    conn = app_db(tmp_path)
    first, second = add_explainer(conn, "a"), add_explainer(conn, "b")
    explainers.activate(conn, first)
    explainers.activate(conn, second)
    states = dict(conn.execute("SELECT id, status FROM explainers").fetchall())
    assert states == {first: "retired", second: "active"}


def test_approval_creates_one_pending_doc_append_and_exp_06_keeps_it_independent(tmp_path: Path) -> None:
    conn = app_db(tmp_path)
    explainer_id = add_explainer(conn, "a")
    explainers.activate(conn, explainer_id)
    target = DeliveryTarget("doc-1", "Test Doc", None)
    action = approve_explainer(
        conn, ExplainerForApproval(explainer_id, "Withdrawal charges", "• fact"), target
    )
    actions = conn.execute("SELECT id, kind, status FROM actions").fetchall()
    assert actions == [(action, "append_doc", "pending")]
    conn.execute("UPDATE actions SET status = 'rejected' WHERE id = ?", (action,))
    assert (
        conn.execute("SELECT status FROM explainers WHERE id = ?", (explainer_id,)).fetchone()[0] == "active"
    )


def test_only_an_active_explainer_is_used_and_exp_07_only_for_its_fund(tmp_path: Path) -> None:
    conn = app_db(tmp_path)
    draft = add_explainer(conn, "draft")
    lookup = Lookup("charges", "none", unit(1, 0, 0), 0.8)
    assert find_active(conn, lookup, HASHES) is None
    explainers.activate(conn, draft)
    assert find_active(conn, lookup, HASHES)["id"] == draft
    rejected = add_explainer(conn, "fund", fund="hdfc_mid_cap", status="draft")
    explainers.reject(conn, rejected)
    assert (
        find_active(conn, Lookup("charges", "hdfc_small_cap", unit(1, 0, 0), 0.8), HASHES)["fund"] == "none"
    )
    assert find_active(conn, Lookup("exit_load", "none", unit(1, 0, 0), 0.8), HASHES) is None


def test_exp_04_a_changed_source_shows_needs_review_with_no_write(tmp_path: Path) -> None:
    conn = app_db(tmp_path)
    explainer_id = add_explainer(conn, "a")
    explainers.activate(conn, explainer_id)
    conn.commit()
    before = list(conn.iterdump())
    changed = {45: "new-hash", 22: "h22"}
    assert explainers.list_explainers(conn, changed)[0]["shown_status"] == "needs_review"
    assert find_active(conn, Lookup("charges", "none", unit(1, 0, 0), 0.8), changed) is None
    assert list(conn.iterdump()) == before
