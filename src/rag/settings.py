"""Retrieval settings from config/rag.yaml."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

RAG_CONFIG = Path(__file__).resolve().parents[2] / "config" / "rag.yaml"


@dataclass(frozen=True)
class RagSettings:
    chunk_tokens: int
    top_k: int
    gate_high: float
    gate_low: float
    allowed_chunks: frozenset[str] = frozenset()


def load_rag_settings(path: Path = RAG_CONFIG) -> RagSettings:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    settings = RagSettings(
        data["chunk_tokens"],
        data["top_k"],
        data["gate"]["high"],
        data["gate"]["low"],
        frozenset(data.get("allowed_chunks") or []),
    )
    if not 0 <= settings.gate_low <= settings.gate_high <= 1:
        raise ValueError("config/rag.yaml: need 0 <= gate.low <= gate.high <= 1")
    return settings
