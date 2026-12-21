"""Agentic retrieval rounds (task 3.6; EdgeCase RAG-04 to RAG-07, RTE-06, RTE-07)."""

import numpy as np

from rag.agentic import Move, Query, RetrievalRun, Scope, Searcher, default_plan, fund_scope
from rag.retriever import ChunkIndex
from rag.sources import Source

DIM = 4
PASSAGE = "Passage {}: an exit load of 1.00% applies if units are redeemed within one year of allotment."


def source(source_id: int, fund: str, topics: list[str]) -> Source:
    return Source(
        id=source_id,
        name=f"Doc {source_id}",
        publisher="HDFC AMC",
        type="scheme_page",
        fund=fund,
        topics=topics,
        url=f"https://www.hdfcfund.com/{source_id}",
    )


SOURCES = [
    source(1, "hdfc_mid_cap", ["exit_load"]),
    source(2, "multiple", ["exit_load", "expense_ratio"]),
    source(3, "none", ["withdrawals"]),
    source(4, "hdfc_small_cap", ["exit_load"]),
]


def unit(*values: float) -> np.ndarray:
    vector = np.array(values, dtype=np.float32)
    return vector / np.linalg.norm(vector)


def index(vectors: dict[int, np.ndarray]) -> ChunkIndex:
    rows = [
        {
            "chunk_id": f"{sid:02d}-0000",
            "doc_id": sid,
            "content": PASSAGE.format(sid),
            "document_name": f"Doc {sid}",
            "publisher": "HDFC AMC",
            "year": "2026",
            "section_heading": "",
            "source_url": f"https://www.hdfcfund.com/{sid}",
            "fund": next(item.fund for item in SOURCES if item.id == sid),
        }
        for sid in vectors
    ]
    return ChunkIndex(rows, np.vstack(list(vectors.values())))


class FakePlanner:
    def __init__(self, enough: bool = False, moves: list[Move] | None = None) -> None:
        self.enough_answer = enough
        self.moves = list(moves or [])
        self.enough_calls = 0
        self.move_calls = 0

    def enough(self, question: str, chunks: list) -> bool:
        self.enough_calls += 1
        return self.enough_answer

    def next_move(self, query: Query, tried: list[str], candidates: list[dict]) -> Move:
        self.move_calls += 1
        return self.moves.pop(0) if self.moves else Move("stop")


def run(vectors: dict[int, np.ndarray], query_vector: np.ndarray, planner: FakePlanner) -> RetrievalRun:
    searcher = Searcher(index(vectors), lambda text: query_vector)
    return RetrievalRun(searcher, planner, SOURCES, (0.9, 0.5))


def test_rte_06_and_rte_07_fund_scopes() -> None:
    assert fund_scope(SOURCES, "hdfc_mid_cap") == {1, 2, 3}
    assert fund_scope(SOURCES, "multiple") == {2}
    assert fund_scope(SOURCES, "none") == {3}


def test_the_default_plan_tries_topic_sources_first_then_the_fund_scope() -> None:
    plan = default_plan(SOURCES, "exit_load", "hdfc_mid_cap")
    assert [scope.source_ids for scope in plan] == [{1, 2}, {1, 2, 3}]
    general = default_plan(SOURCES + [source(5, "none", ["exit_load"])], "exit_load", "hdfc_mid_cap")
    assert [scope.source_ids for scope in general] == [{1, 2}, {1, 2, 5}, {1, 2, 3, 5}]


def test_rag_04_a_score_at_the_high_threshold_passes_with_no_model_call() -> None:
    planner = FakePlanner()
    query = unit(1, 0, 0, 0)
    result = run({1: query}, query, planner).run(Query("exit load?", "exit_load", "hdfc_mid_cap"))
    assert result.passed and result.chunks[0].doc_id == 1
    assert planner.enough_calls == 0 and planner.move_calls == 0


def test_the_grey_band_asks_the_sufficiency_check() -> None:
    planner = FakePlanner(enough=True)
    result = run({1: unit(1, 1, 0, 0)}, unit(1, 0, 0, 0), planner).run(
        Query("q", "exit_load", "hdfc_mid_cap")
    )
    assert result.passed and planner.enough_calls == 1
    assert result.rounds[0].band == "grey"


def test_rag_07_three_failed_rounds_list_every_document_searched() -> None:
    planner = FakePlanner(moves=[Move("rewrite", query="exit load charge"), Move("rewrite", query="load")])
    result = run({1: unit(0, 1, 0, 0), 3: unit(0, 0, 1, 0)}, unit(1, 0, 0, 0), planner).run(
        Query("q", "exit_load", "hdfc_mid_cap")
    )
    assert not result.passed and len(result.rounds) == 3
    assert set(result.searched) == {1, 2}


def test_rag_05_an_invalid_or_tried_source_falls_back_to_the_default_plan() -> None:
    planner = FakePlanner(moves=[Move("source", source_id=99), Move("source", source_id=1)])
    retrieval = run({1: unit(0, 1, 0, 0)}, unit(1, 0, 0, 0), planner)
    result = retrieval.run(Query("q", "exit_load", "hdfc_mid_cap"))
    assert [item.scope for item in result.rounds] == [
        "the fund's documents on this topic",
        "all sources for this fund",
        "all sources for this fund",
    ]
    assert len(result.rounds) == 3


def test_rag_06_a_rewrite_keeps_the_source_and_fund_filters() -> None:
    planner = FakePlanner(moves=[Move("rewrite", query="drifted to small cap"), Move("stop")])
    result = run({4: unit(1, 0, 0, 0), 1: unit(0, 1, 0, 0)}, unit(1, 0, 0, 0), planner).run(
        Query("q", "exit_load", "hdfc_mid_cap")
    )
    assert 4 not in result.searched
    assert result.rounds[1].query == "drifted to small cap"
    assert result.rounds[1].scope == "the fund's documents on this topic"


def test_a_valid_source_choice_searches_that_source_alone() -> None:
    planner = FakePlanner(moves=[Move("source", source_id=3)])
    result = run({3: unit(1, 0, 0, 0), 1: unit(0, 1, 0, 0)}, unit(1, 0, 0, 0), planner).run(
        Query("q", "exit_load", "hdfc_mid_cap")
    )
    assert result.passed and result.rounds[1].scope == "source 3"


def test_a_top_chunk_carries_the_next_chunk_of_its_document() -> None:
    rows = [
        {
            "chunk_id": cid,
            "doc_id": doc,
            "content": text,
            "document_name": "Doc",
            "publisher": "HDFC AMC",
            "year": "2026",
            "section_heading": "",
            "source_url": "https://www.hdfcfund.com/x",
            "fund": "multiple",
        }
        for cid, doc, text in [
            ("06-0111", 6, PASSAGE.format("HDFC Mid Cap Fund page")),
            ("06-0112", 6, "Benchmark: NIFTY Midcap 150 Index (TRI)."),
            ("07-0000", 7, PASSAGE.format("another document")),
        ]
    ]
    index = ChunkIndex(rows, np.vstack([unit(1, 0, 0, 0), unit(0, 1, 0, 0), unit(0, 0, 1, 0)]))
    chunks, _ = Searcher(index, lambda text: unit(1, 0, 0, 0)).search(
        Query("benchmark?", "benchmark", "multiple"), Scope("test", frozenset({6, 7}))
    )
    assert "NIFTY Midcap 150" in chunks[0].content
    assert index.following("06-0112") is None


def test_rag_12_a_stop_with_broader_plan_steps_left_tries_the_next_step() -> None:
    planner = FakePlanner(moves=[Move("stop")])  # the fact is only in source 3, the plan's broadest step
    result = run({1: unit(0, 1, 0, 0), 3: unit(1, 0, 0, 0)}, unit(1, 0, 0, 0), planner).run(
        Query("q", "exit_load", "hdfc_mid_cap")
    )
    assert result.passed and result.chunks[0].doc_id == 3
    assert [item.scope for item in result.rounds] == [
        "the fund's documents on this topic",
        "all sources for this fund",
    ]


def test_rag_12_stop_is_honoured_once_the_plan_is_used_up() -> None:
    planner = FakePlanner(moves=[Move("stop"), Move("stop")])
    result = run({1: unit(0, 1, 0, 0)}, unit(1, 0, 0, 0), planner).run(
        Query("q", "exit_load", "hdfc_mid_cap")
    )
    assert not result.passed and len(result.rounds) == 2
