"""The reviewer sees which fund the cited passage's section is about (KIM text rarely repeats the name)."""

import json

from agents.reviewer import model_review
from agents.schemas import ReviewOut
from rag.retriever import RetrievedChunk

PASSAGE = (
    "Actual expenses for the previous financial year ended March 31, 2025 (Audited): Direct Plan : 1.01% p.a."
)


class Recorder:
    def __init__(self) -> None:
        self.requests: list = []

    def structured(self, request: object) -> ReviewOut:
        self.requests.append(request)
        return ReviewOut(passed=True, issues=[])


def chunk(fund: str) -> RetrievedChunk:
    return RetrievedChunk(
        "07-0085",
        7,
        PASSAGE,
        "Common Equity KIM",
        "HDFC AMC",
        "2025",
        "HLCF (Contd...)",
        "https://files.hdfcfund.com/kim.pdf",
        0.88,
        fund,
    )


def payload(fund: str) -> dict:
    llm = Recorder()
    model_review(llm, ["HDFC Large Cap Fund's Direct Plan expenses were 1.01% p.a."], chunk(fund))
    return json.loads(llm.requests[0].user)


def test_the_reviewer_gets_the_scheme_of_a_labelled_passage() -> None:
    assert payload("hdfc_large_cap")["scheme"] == "HDFC Large Cap Fund"


def test_a_passage_about_several_funds_carries_no_scheme() -> None:
    assert "scheme" not in payload("multiple")


def test_the_reviewer_prompt_explains_the_scheme_field() -> None:
    from agents.prompts import load_agent_prompt

    prompt = load_agent_prompt("reviewer")
    assert prompt.version == "reviewer-v2" and "`scheme`" in prompt.text
