"""Judge calibration (task 6.10; Evaluation.md "Calibrating the judges").

You label 30 judged outputs (25 replies, 5 pulses or explainers when there are some) before seeing the
judge's verdicts. Agreement, false passes (judge YES, you NO) and false fails are reported per criterion.
The judge is accepted at 90% agreement or more with at most 1 false pass on Faithful.
"""

from __future__ import annotations

import random
from collections.abc import Mapping

CRITERIA = ("faithful", "answers", "compliant")
SAMPLE = 30
SEED = 6  # fixed, so the same 30 come up every time


def sample_rows(judged: list[str], size: int = SAMPLE, seed: int = SEED) -> list[str]:
    ids = sorted(judged)
    return sorted(random.Random(seed).sample(ids, min(size, len(ids))))


def agreement(human: Mapping[str, dict], judge: Mapping[str, dict]) -> dict[str, dict]:
    """Per criterion: agreement share, false passes, false fails, and how many rows were labelled."""
    report = {}
    for criterion in CRITERIA:
        pairs = [
            (bool(human[key][criterion]), bool(judge[key][criterion]))
            for key in human
            if key in judge and criterion in human[key] and criterion in judge[key]
        ]
        agree = sum(you == it for you, it in pairs)
        report[criterion] = {
            "agreement": round(agree / len(pairs), 3) if pairs else None,
            "false_passes": sum(it and not you for you, it in pairs),
            "false_fails": sum(you and not it for you, it in pairs),
            "labelled": len(pairs),
        }
    return report


def accepted(report: Mapping[str, dict]) -> bool:
    shares = [entry["agreement"] for entry in report.values()]
    return (
        all(share is not None and share >= 0.9 for share in shares)
        and report["faithful"]["false_passes"] <= 1
    )
