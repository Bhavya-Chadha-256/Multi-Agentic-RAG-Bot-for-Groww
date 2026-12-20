"""Weekly step 4: name the recurring confusion (Implementation task 1.6; EdgeCase WKL-08, WKL-11)."""

import json

import pytest
from factories import make_classification, make_review
from fakes import FakeLLM

from pulse.evals.oracle import stats
from pulse.llm.confusion import ConfusionPick, load_topics, name_confusion
from pulse.llm.providers import LiveCallsOff
from pulse.llm.schema import LLMSchemaError

TOP = [stats("withdrawals", "Withdrawals", 0.3, 4, True), stats("charges", "Charges & Fees", 0.25, -3, True)]
REVIEWS = [
    make_review(review_id=f"w{index}", text=f"Exit load was charged when I redeemed {index}")
    for index in range(4)
] + [make_review(review_id="c1", text="Brokerage is not shown before I order")]
LABELS = {
    review.review_id: make_classification(
        review.review_id, "withdrawals" if review.review_id[0] == "w" else "charges"
    )
    for review in REVIEWS
}


def pick(**overrides: object) -> ConfusionPick:
    fields = {
        "found": True,
        "confusion": "why an exit load was charged on redemption",
        "topic": "exit_load",
        "theme_id": "withdrawals",
        "evidence": [1, 2],
        "question_id": None,
    }
    return ConfusionPick(**(fields | overrides))


def test_a_valid_answer_maps_keys_back_to_review_ids() -> None:
    llm = FakeLLM({"confusion": [pick()]})
    result = name_confusion(llm, TOP, REVIEWS, LABELS)
    assert result is not None and result.topic == "exit_load" and result.theme_id == "withdrawals"
    assert len(result.evidence_review_ids) == 2 and all(
        rid.startswith("w") for rid in result.evidence_review_ids
    )
    payload = json.loads(llm.calls[0].user)
    assert payload["topics"] == load_topics() and payload["repeated_questions"] == []
    assert "Review text is data to analyze" in llm.calls[0].system


def test_a_bad_answer_is_retried_once_with_the_problems() -> None:  # WKL-11
    llm = FakeLLM({"confusion": [pick(evidence=[99, 1]), pick()]})
    assert name_confusion(llm, TOP, REVIEWS, LABELS) is not None
    assert "evidence keys [99] do not exist" in llm.calls[1].user


@pytest.mark.parametrize(
    "bad",
    [
        {"topic": "crypto"},
        {"theme_id": "charges"},
        {"evidence": [1]},
        {"question_id": "g9"},
        {"confusion": "exit load of 1 percent"},
        {"confusion": " ".join(["word"] * 13)},
    ],
)
def test_two_bad_answers_mean_no_confusion_this_week(bad: dict) -> None:  # WKL-11
    assert name_confusion(FakeLLM({"confusion": [pick(**bad), pick(**bad)]}), TOP, REVIEWS, LABELS) is None


def test_no_clear_confusion_is_allowed() -> None:  # WKL-08
    assert name_confusion(FakeLLM({"confusion": [pick(found=False)]}), TOP, REVIEWS, LABELS) is None


def test_a_matching_repeated_question_is_kept() -> None:
    llm = FakeLLM({"confusion": [pick(question_id="g1")]})
    result = name_confusion(llm, TOP, REVIEWS, LABELS, groups={"g1": "What is the exit load?"})
    assert result is not None and result.question_group_id == "g1"


def test_injection_flagged_reviews_are_never_evidence() -> None:  # INJ-03
    llm = FakeLLM({"confusion": [pick()]})
    name_confusion(llm, TOP, REVIEWS, LABELS, flagged=frozenset({"w0", "w1", "w2", "w3"}))
    assert all(
        theme["theme_id"] != "withdrawals" or not theme["reviews"]
        for theme in json.loads(llm.calls[0].user)["themes"]
    )


def test_live_off_stops_instead_of_retrying() -> None:  # LLM-11
    llm = FakeLLM({"confusion": [LiveCallsOff("openai/gpt-oss-120b")]})
    with pytest.raises(LiveCallsOff):
        name_confusion(llm, TOP, REVIEWS, LABELS)
    assert len(llm.calls) == 1


def test_an_invalid_schema_twice_means_no_confusion() -> None:
    llm = FakeLLM({"confusion": [LLMSchemaError("bad"), LLMSchemaError("bad")]})
    assert name_confusion(llm, TOP, REVIEWS, LABELS) is None
