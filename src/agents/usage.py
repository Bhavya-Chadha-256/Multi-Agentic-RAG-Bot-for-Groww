"""Today's Groq usage and cost (tasks 5.1, 5.2, 5.9; ProblemStatement "Cost and latency log", "Budget guard").

Each program logs its own calls in its own file, so usage is summed over app.db and pipeline.db (the job's
side can be up to 10 minutes old). Only live calls count: replays spend no request. At 80% of a model's
daily requests the Overview warns (EdgeCase LLM-04); at 100% the Groq ledger refuses the call and the
question waits as waiting_for_budget (LLM-02, LLM-10).
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cache
from pathlib import Path

import yaml

COSTS = Path(__file__).resolve().parents[2] / "config" / "costs.yaml"
MODELS = ("openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.8-27b")
MAIN_MODEL = MODELS[0]


@dataclass(frozen=True)
class Usage:
    model: str
    requests: int
    request_limit: int
    tokens: int
    token_limit: int
    warning_share: float = 0.8

    @property
    def share(self) -> float:
        return self.requests / self.request_limit if self.request_limit else 0.0

    @property
    def level(self) -> str:
        """ok below 80%, warning from 80%, full at 100% (EdgeCase LLM-04, LLM-02)."""
        if self.share >= 1:
            return "full"
        return "warning" if self.share >= self.warning_share else "ok"


@cache
def cost_settings(path: Path = COSTS) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def today() -> str:
    return datetime.now(UTC).date().isoformat()


def live_totals(conns: Sequence[sqlite3.Connection], day: str) -> dict[str, tuple[int, int]]:
    """model -> (live requests, live tokens) for one UTC day, over both files."""
    totals: dict[str, tuple[int, int]] = {}
    for conn in conns:
        try:
            rows = conn.execute(
                "SELECT model, COUNT(*), COALESCE(SUM(tokens_in + tokens_out), 0) FROM llm_calls "
                "WHERE day = ? AND source = 'live' GROUP BY model",
                (day,),
            ).fetchall()
        except sqlite3.OperationalError:  # a file from before llm_calls existed
            continue
        for model, requests, tokens in rows:
            before = totals.get(model, (0, 0))
            totals[model] = (before[0] + requests, before[1] + tokens)
    return totals


def usage_today(
    conns: Sequence[sqlite3.Connection], limits: tuple[int, int], day: str | None = None
) -> list[Usage]:
    """Each model's usage against its daily request and token limits (requests, tokens)."""
    totals = live_totals(conns, day or today())
    share = float(cost_settings()["warning_share"])
    usage = []
    for model in MODELS:
        requests, tokens = totals.get(model, (0, 0))
        usage.append(Usage(model, requests, limits[0], tokens, limits[1], share))
    return usage


def estimated_cost(model: str, tokens_in: int, tokens_out: int) -> float:
    """USD at the paid reference price in config/costs.yaml; 0 for an unknown model."""
    price = cost_settings()["reference_prices"].get(model)
    if not price:
        return 0.0
    return (tokens_in * price["input"] + tokens_out * price["output"]) / 1_000_000
