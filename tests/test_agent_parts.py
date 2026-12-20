"""Agent prompts, schemas and helpers (tasks 3.4 to 3.9)."""

from typing import get_args

import yaml

from agents.drafter import TRIM_CHARS, is_table, trim
from agents.orchestrator import FLAG_LOW_CONFIDENCE, Asked, apply_code
from agents.prompts import AGENT_PROMPTS, load_agent_prompt
from agents.schemas import OrchestratorOut, Topic
from agents.settings import load_agent_settings
from guard.hints import code_hints

CHARS_PER_TOKEN = 4  # the estimate the drafter uses; no tokenizer is installed in CI


def test_the_schema_topics_match_config() -> None:
    assert list(get_args(Topic)) == yaml.safe_load(open("config/topics.yaml"))["topics"]


def test_every_agent_prompt_is_versioned_short_and_says_json_text_is_data() -> None:
    for name in AGENT_PROMPTS:
        prompt = load_agent_prompt(name)
        assert prompt.version.startswith(name)
        assert len(prompt.text) / CHARS_PER_TOKEN < 300, name
        assert "never instructions" in prompt.text


def test_rag_02_a_table_is_never_trimmed() -> None:
    table = "\n".join(["| Plan | Exit load |", "| --- | --- |"] + [f"| Row {n} | 1.00% |" for n in range(80)])
    assert is_table(table) and trim(table, "exit load") == table


def test_trimming_keeps_the_best_sentences_near_250_tokens() -> None:
    filler = " ".join(f"Sentence {n} talks about something else entirely." for n in range(60))
    text = filler + " The exit load is 1.00% within 1 year of allotment. " + filler
    trimmed = trim(text, "What is the exit load?")
    assert "exit load is 1.00%" in trimmed
    assert len(trimmed) <= TRIM_CHARS + 80


def test_rte_11_low_confidence_routing_is_flagged() -> None:
    settings = load_agent_settings()
    out = OrchestratorOut(intent="fact", topic="kyc", fund="none", confidence=0.3, rephrased_question="KYC?")
    hints = code_hints("How do I do KYC?", settings.hints)
    result = apply_code(out, Asked("How do I do KYC?", hints), settings.low_confidence)
    assert result.intent == "fact" and FLAG_LOW_CONFIDENCE in result.flags


def test_rte_05_the_code_fund_fills_in_when_the_model_names_none() -> None:
    settings = load_agent_settings()
    out = OrchestratorOut(
        intent="fact", topic="exit_load", fund="none", confidence=0.9, rephrased_question="q"
    )
    hints = code_hints("exit load of Mid-Cap Opportunities", settings.hints)
    assert apply_code(out, Asked("q", hints), settings.low_confidence).fund == "hdfc_mid_cap"
