"""An explainer cites two different official sources, so one document never fills its passages."""

from link.explainer import PASSAGES, PER_SOURCE, varied
from rag.retriever import RetrievedChunk


def chunk(doc: int, number: int, score: float) -> RetrievedChunk:
    return RetrievedChunk(
        f"{doc:02d}-{number:04d}", doc, "text", "doc", "pub", "2026", "", "url", score, "none"
    )


def test_one_document_never_fills_every_passage() -> None:
    ranked = [chunk(29, n, 0.9 - n / 100) for n in range(8)] + [chunk(30, 0, 0.7), chunk(30, 1, 0.69)]
    kept = varied(ranked)
    assert len(kept) == PASSAGES
    assert sum(item.doc_id == 29 for item in kept) == PER_SOURCE
    assert [item.chunk_id for item in kept if item.doc_id == 30] == ["30-0000", "30-0001"]
