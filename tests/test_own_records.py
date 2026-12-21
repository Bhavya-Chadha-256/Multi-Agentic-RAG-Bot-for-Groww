"""RTE-09: the investor's own transaction at a stated time carries the needs_own_records hint.

General process questions ("Why was my SIP not deducted?") do not, so a help page can still answer them.
"""

import csv

import pytest

from agents.orchestrator import hints_payload
from evalrun.golden import GOLDEN
from guard.hints import CodeHints, own_records


@pytest.mark.parametrize(
    "question",
    [
        "Can you check the status of my redemption order placed yesterday?",
        "bro redeemed 6 days back still no money in bank??? whats going on",
        "Why did my redeem order placed on 12 December fail?",
        "my sip amt debited 2 times this month!!! fix it",
    ],
)
def test_rte_09_own_transactions_at_a_stated_time_are_hinted(question: str) -> None:
    assert own_records(question)


@pytest.mark.parametrize(
    "question",
    [
        "Why was my SIP not deducted?",
        "How long does a redemption take to reach my bank?",
        "What is the exit load if I redeem within 1 year?",
        "Is there any charge for redeeming today?",  # no first person, no elapsed time
    ],
)
def test_rte_09_general_questions_are_not_hinted(question: str) -> None:
    assert not own_records(question)


def test_the_hint_reaches_the_prompt_only_when_set() -> None:
    plain = CodeHints(None, (), False, ())
    assert "needs_own_records" not in hints_payload(plain)  # every other prompt is unchanged
    assert hints_payload(CodeHints(None, (), False, (), own_records=True))["needs_own_records"] is True


def test_no_golden_question_that_expects_a_fact_is_hinted() -> None:
    rows = [row for row in csv.DictReader(GOLDEN.open(encoding="utf-8")) if row["loop"] == "response"]
    hinted = [row for row in rows if own_records(row["user_input"])]
    assert hinted and all(row["expected_route"] == "account_handover" for row in hinted)
