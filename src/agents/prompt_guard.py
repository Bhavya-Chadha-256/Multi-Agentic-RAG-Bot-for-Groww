"""The second injection check on questions: one call to a Groq prompt-guard model (task 5.3; INJ-09, INJ-10).

It goes through the same provider client as every other call, so it is logged, replayed when recorded,
gated by LLM_LIVE and drawn from the Groq ledger. The 86m model is tried first, then the 22m model when the
first has no allocation left. Either the code detector or this model can flag a question. When the model
is off, out of quota or answers something unreadable, the result is None: the code detector's result
stands and the question is still processed. The day 1 smoke test confirms the output format.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

from pulse.llm.providers import CURRENT_STAGE

SCORE = re.compile(r"^\s*(\d(?:\.\d+)?)\s*$")
FLAG_WORDS = ("malicious", "injection", "jailbreak", "unsafe")
SAFE_WORDS = ("benign", "safe")


def read_verdict(content: str, threshold: float) -> bool | None:
    """A probability ("0.98") or a label ("MALICIOUS", "BENIGN"); None when neither."""
    text = (content or "").strip().lower()
    score = SCORE.match(text)
    if score:
        return float(score.group(1)) >= threshold
    if any(word in text for word in FLAG_WORDS):
        return True
    if any(text.startswith(word) for word in SAFE_WORDS):
        return False
    return None


def ask(client: Any, model: str, text: str) -> str:
    params = {"model": model, "messages": [{"role": "user", "content": text}], "max_completion_tokens": 20}
    replayed = client.lookup(params)
    response = replayed if replayed is not None else client.create(**params)
    return response.choices[0].message.content or ""


def try_model(client: Any, model: str, text: str, threshold: float) -> bool | None:
    try:
        return read_verdict(ask(client, model, text), threshold)
    except Exception:  # noqa: BLE001 - off, out of quota or unavailable: the caller tries the next model
        return None


def guard_flags(  # craftsman-ignore: WARN-PY001
    client: Any, text: str, models: Sequence[str], threshold: float
) -> bool | None:
    """True or False from the first model that answers readably; None when none could (INJ-10)."""
    if client is None or not hasattr(client, "lookup"):
        return None
    token = CURRENT_STAGE.set("prompt_guard")
    try:
        verdicts = (try_model(client, model, text, threshold) for model in models)
        return next((verdict for verdict in verdicts if verdict is not None), None)
    finally:
        CURRENT_STAGE.reset(token)
