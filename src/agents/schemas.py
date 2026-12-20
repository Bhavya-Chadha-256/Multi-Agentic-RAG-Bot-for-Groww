"""Strict JSON outputs of the agents (ProblemStatement "Orchestrator output"; Architecture section 9).

The topic list here must equal config/topics.yaml; a test checks it.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

Intent = Literal["fact", "advice", "comparison", "performance", "account_specific", "out_of_scope"]
Topic = Literal[
    "expense_ratio", "exit_load", "min_investment", "lock_in", "riskometer", "benchmark", "fund_manager",
    "category", "kyc", "statements", "withdrawals", "sip_changes", "autopay", "nominee", "tax_reports",
    "charges", "cut_off_nav", "taxation", "orders", "switch_direct", "other",
]  # fmt: skip
Fund = Literal[
    "hdfc_large_cap", "hdfc_mid_cap", "hdfc_small_cap", "hdfc_flexi_cap", "hdfc_elss", "none", "multiple"
]
ADVICE_INTENTS = frozenset({"advice", "comparison", "performance"})


class OrchestratorOut(BaseModel):
    intent: Intent
    topic: Topic
    fund: Fund
    confidence: float
    rephrased_question: str


class SufficiencyOut(BaseModel):
    enough: bool
    chunk_id: str


class ReplanOut(BaseModel):
    move: Literal["source", "rewrite", "stop"]
    source_id: int
    query: str


class ReviewOut(BaseModel):
    passed: bool
    issues: list[str]
