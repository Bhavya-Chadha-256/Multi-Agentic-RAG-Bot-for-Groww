"""Settings the agents read from config/: hints, topics, sources and retrieval thresholds."""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from pathlib import Path

import yaml

from guard.hints import HintMaps
from rag.settings import RagSettings, load_rag_settings
from rag.sources import Source, load_sources

CONFIG = Path(__file__).resolve().parents[2] / "config"


@dataclass(frozen=True)
class AgentSettings:
    hints: HintMaps
    low_confidence: float
    topics: tuple[str, ...]
    rag: RagSettings
    sources: tuple[Source, ...]
    explainer_match: float = 0.80
    guard_models: tuple[str, ...] = ()
    guard_threshold: float = 0.5

    def source(self, source_id: int) -> Source | None:
        return next((item for item in self.sources if item.id == source_id), None)


@cache
def load_agent_settings(folder: Path = CONFIG) -> AgentSettings:
    hints = yaml.safe_load((folder / "hints.yaml").read_text(encoding="utf-8"))
    topics = yaml.safe_load((folder / "topics.yaml").read_text(encoding="utf-8"))["topics"]
    keys = ("fund_aliases", "other_funds", "topic_keywords", "advice_exceptions")
    return AgentSettings(
        HintMaps(*(hints[key] or [] for key in keys)),
        float(hints["low_confidence"]),
        tuple(topics),
        load_rag_settings(folder / "rag.yaml"),
        tuple(load_sources(folder / "sources.yaml")),
        float(yaml.safe_load((folder / "link.yaml").read_text(encoding="utf-8"))["explainers"]["match"]),
        tuple(hints.get("prompt_guard_models", [])),
        float(hints.get("prompt_guard_threshold", 0.5)),
    )
