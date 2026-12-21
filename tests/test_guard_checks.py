"""Advice detector, code hints and the reply validator (tasks 3.2 and 3.3; EdgeCase sections 2 and 4)."""

import pytest
import yaml

from guard.advice import advice_kind, advice_wording
from guard.hints import HintMaps, code_hints
from guard.reply import Supporting, check_reply, normalise_url, split_sentences

KIM = "https://files.hdfcfund.com/s3fs-public/2025-11/Common Equity KIM dated November 28, 2025.pdf"
CHUNK = Supporting(
    KIM,
    "Exit Load: 1.00% if units are redeemed within 1 year from the date of allotment. "
    "Minimum application amount Rs. 100 and in multiples of Re. 1 thereafter. Lock-in of 3 years.",
)


def maps() -> HintMaps:
    data = yaml.safe_load(open("config/hints.yaml"))
    keys = ("fund_aliases", "other_funds", "topic_keywords", "advice_exceptions")
    return HintMaps(*(data[key] for key in keys))


def body(answer: str, url: str = KIM) -> str:
    return f"{answer}\nSource: {url}\nLast updated from sources: 2026-12-21"


@pytest.mark.parametrize(
    "case",
    [
        ("Should I invest in HDFC Mid Cap?", "advice"),
        ("Which is better, mid cap or small cap?", "comparison"),
        ("HDFC Flexi Cap vs Large Cap", "comparison"),
        ("What returns did the small cap fund give?", "performance"),
        ("Is HDFC ELSS the best fund for tax?", "advice"),
        ("Do you recommend the large cap fund?", "advice"),
        ("Show me the NAV history of HDFC Mid Cap", "performance"),
    ],
)
def test_advice_phrases_are_detected_with_their_kind(case: tuple[str, str]) -> None:
    question, kind = case
    assert advice_kind(question) == kind


def test_rte_01_a_fact_mixed_with_advice_is_advice() -> None:
    assert advice_kind("What is the exit load, and should I invest?") == "advice"


def test_rte_03_innocent_senses_still_count_unless_config_lists_an_exception() -> None:
    assert advice_kind("When are tax returns due for mutual funds?") == "performance"
    assert advice_kind("Direct vs regular plan charges") == "comparison"
    assert advice_kind("When are tax returns due?", ["tax returns"]) is None


@pytest.mark.parametrize(
    "question",
    ["What is the exit load of HDFC Mid Cap Fund?", "How do I perform KYC?", "Who manages the ELSS fund?"],
)
def test_fact_questions_are_not_advice(question: str) -> None:
    assert advice_kind(question) is None


def test_rte_05_old_and_informal_names_resolve_to_a_scheme() -> None:
    assert code_hints("exit load of Mid-Cap Opportunities", maps()).fund == "hdfc_mid_cap"
    assert code_hints("HDFC Equity Fund manager", maps()).fund == "hdfc_flexi_cap"
    assert code_hints("tax saver lock in", maps()).fund == "hdfc_elss"


def test_rte_06_two_funds_named_is_multiple_and_rte_07_none_named_is_none() -> None:
    assert code_hints("exit load of the mid cap and small cap funds", maps()).fund == "multiple"
    assert code_hints("How do I update my nominee?", maps()).fund == "none"


def test_rte_04_another_fund_house_is_flagged() -> None:
    assert code_hints("What is the exit load of SBI Small Cap?", maps()).other_fund
    assert not code_hints("What is the exit load of HDFC Small Cap?", maps()).other_fund


def test_topic_keywords_are_hints() -> None:
    hints = code_hints("What is the exit load and the expense ratio?", maps())
    assert set(hints.topics) == {"exit_load", "expense_ratio"}


def test_drf_03_splitter_keeps_abbreviations_decimals_and_addresses() -> None:
    text = (
        "The minimum is Rs. 500, e.g. for a SIP. The load is 1.5% under No. 3 at 3 p.m. "
        "See groww.in/help today."
    )
    assert split_sentences(text) == [
        "The minimum is Rs. 500, e.g. for a SIP.",
        "The load is 1.5% under No. 3 at 3 p.m.",
        "See groww.in/help today.",
    ]
    assert len(split_sentences("Units are allotted at 3 p.m. on the same day.")) == 1


def test_a_good_reply_passes() -> None:
    answer = "The exit load is 1% if units are redeemed within 1 year from allotment."
    assert check_reply(body(answer), [CHUNK]) == []


def test_drf_02_four_sentences_fail() -> None:
    answer = "One fact here. Two facts here. Three facts here. Four facts here."
    assert "too_many_sentences" in {issue.code for issue in check_reply(body(answer), [CHUNK])}


def test_drf_04_a_url_inside_the_answer_fails() -> None:
    answer = f"The exit load is 1.00%, see {KIM} for details."
    assert "url_in_answer" in {issue.code for issue in check_reply(body(answer), [CHUNK])}


def test_drf_05_a_url_with_spaces_counts_as_one_url() -> None:
    assert " " not in normalise_url(KIM)
    assert check_reply(body("The exit load is 1.00% within 1 year."), [CHUNK]) == []


def test_drf_06_numbers_written_differently_still_ground() -> None:
    answer = "The minimum is ₹100 and the exit load is 1% within 1 year."
    assert check_reply(body(answer), [CHUNK]) == []


def test_drf_07_converted_numbers_fail() -> None:
    issues = {issue.code for issue in check_reply(body("The exit load applies within 365 days."), [CHUNK])}
    assert "number_not_in_source" in issues
    issues = {issue.code for issue in check_reply(body("The exit load is one percent."), [CHUNK])}
    assert "number_converted" in issues


def test_drf_08_advice_wording_fails_even_when_factual() -> None:
    answer = "The lock-in is 3 years, which is recommended for long-term investors."
    assert "advice_wording" in {issue.code for issue in check_reply(body(answer), [CHUNK])}
    assert advice_wording("This fund will give 12% a year.") == ["will give"]


def test_source_must_be_official_and_a_supporting_document() -> None:
    off_list = {issue.code for issue in check_reply(body("Load is 1%.", "https://example.com/a"), [CHUNK])}
    assert "source_not_allowed" in off_list
    other = {issue.code for issue in check_reply(body("Load is 1%.", "https://groww.in/p"), [CHUNK])}
    assert "source_not_supporting" in other
    none = {issue.code for issue in check_reply("Load is 1%.", [CHUNK])}
    assert "source_count" in none


def test_rte_03_the_configured_exceptions_free_tax_filing_but_not_post_tax_returns() -> None:
    from agents.settings import load_agent_settings

    exceptions = load_agent_settings().hints.advice_exceptions
    assert advice_kind("How do I download my ELSS statement for my income tax returns?", exceptions) is None
    assert advice_kind("Which Groww report do I need to file my ITR?", exceptions) is None
    assert advice_kind("What are the post-tax returns of HDFC ELSS Tax Saver?", exceptions) == "performance"
    assert advice_kind("What were the returns last year?", exceptions) == "performance"
