"""The golden set (Evaluation.md "Golden set", "Columns", "Split", "Route names")."""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
GOLDEN = REPO / "evals" / "golden" / "golden_set.csv"
GOLDEN_VERSION = "v2"
INTENT_TO_ROUTE = {
    "fact": "fact",
    "advice": "advice_refusal",
    "comparison": "advice_refusal",
    "performance": "advice_refusal",
    "account_specific": "account_handover",
    "out_of_scope": "out_of_scope",
}
PLANTED = re.compile(r"^Planted draft:\s*'(.*)'\s*$", re.DOTALL)


@dataclass(frozen=True)
class Row:
    data: dict[str, str]

    def __getattr__(self, name: str) -> str:
        try:
            return self.data[name]
        except KeyError as error:
            raise AttributeError(name) from error

    @property
    def sources(self) -> frozenset[int]:
        return frozenset(
            int(part) for part in self.data["expected_source"].split("|") if part.strip().isdigit()
        )

    def listed(self, column: str) -> list[str]:
        return [part.strip() for part in self.data[column].split("|") if part.strip()]

    @property
    def planted_draft(self) -> str | None:
        """The draft a reviewer row plants (E15). "the expected_answer, verbatim" means that."""
        context = self.data["context"]
        if context.startswith("Planted draft: the expected_answer"):
            return self.data["expected_answer"]
        found = PLANTED.match(context)
        return found.group(1).replace("\\n", "\n") if found else None


def load_rows(path: Path = GOLDEN, split: str | None = None, loop: str | None = None) -> list[Row]:
    with path.open(newline="", encoding="utf-8") as handle:
        rows = [Row(row) for row in csv.DictReader(handle)]
    return [
        row for row in rows if (split is None or row.test_set == split) and (loop is None or row.loop == loop)
    ]
