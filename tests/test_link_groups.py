"""Repeated-question grouping (task 4.1; EdgeCase GRP-01, GRP-04, GRP-05)."""

import json
from pathlib import Path

import numpy as np

from link.groups import GroupInput, group_questions, repeated_groups


def unit(*values: float) -> np.ndarray:
    vector = np.array(values, dtype=np.float32)
    return vector / np.linalg.norm(vector)


def item(question_id: str, vector: np.ndarray, topic: str = "exit_load", fund: str = "none") -> GroupInput:
    return GroupInput(question_id, f"question {question_id}", topic, fund, vector)


def test_six_paraphrases_form_one_group_and_unrelated_questions_do_not() -> None:
    paraphrases = [item(f"p{n}", unit(1, 0.05 * n, 0)) for n in range(6)]
    unrelated = [item("u1", unit(0, 1, 0)), item("u2", unit(0, 0, 1))]
    groups = group_questions(paraphrases + unrelated, 0.8)
    assert groups[0].size == 6 and set(groups[0].question_ids) == {f"p{n}" for n in range(6)}
    assert all(group.size == 1 for group in groups[1:])


def test_grp_01_five_is_repeated_and_four_is_not() -> None:
    five = [item(f"a{n}", unit(1, 0, 0)) for n in range(5)]
    four = [item(f"b{n}", unit(0, 1, 0)) for n in range(4)]
    assert [group.size for group in repeated_groups(five + four, 0.8)] == [5]


def test_grp_04_a_chain_does_not_make_one_group() -> None:
    angles = {"a": 0, "b": 40, "c": 80, "d": 120}  # neighbours are 40 degrees apart; the threshold allows 45
    chain = [
        item(name, unit(np.cos(np.radians(deg)), np.sin(np.radians(deg)), 0)) for name, deg in angles.items()
    ]
    groups = group_questions(chain, float(np.cos(np.radians(45))))
    assert not any({"a", "d"} <= set(group.question_ids) for group in groups)
    assert sum(group.size for group in groups) == 4


def test_grp_05_a_named_fund_and_no_fund_are_separate_groups() -> None:
    same = unit(1, 0, 0)
    groups = group_questions([item("x", same, fund="none"), item("y", same, fund="hdfc_mid_cap")], 0.8)
    assert len(groups) == 2


def test_the_label_is_the_most_central_question() -> None:
    members = [item("edge", unit(1, 0.6, 0)), item("centre", unit(1, 0.3, 0)), item("other", unit(1, 0, 0))]
    assert group_questions(members, 0.95)[0].label == "question centre"


def test_the_fixture_weeks_mark_one_repeated_question_each() -> None:
    week = [
        json.loads(line)
        for line in Path("evals/golden/weeks/week_01_questions.jsonl").read_text().splitlines()
    ]
    assert {row["group"] for row in week if row["expected_repeated"]} == {"redeem_charges"}
