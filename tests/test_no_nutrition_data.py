"""The nutrition bot is a reference for the method only: none of its scripts beyond the two index
scripts, and none of its food data, may be in this repo."""

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
# Markers of the nutrition bot's documents. Plain "food" is allowed: HDFC's market commentary discusses
# food prices, which is finance content.
FOOD = re.compile(
    r"\b(nutrition|nutrient|dietary|calorie|vitamin|saksham|fssai|foodsafety\.gov|food safety|"
    r"food poisoning|eatwell|healthy diet|recipe)\b",
    re.I,
)
DATA_FOLDERS = ("corpus/parsed", "config", "evals", "deploy", "tests/fixtures")


def test_only_the_two_index_scripts_are_copied() -> None:
    assert sorted(path.name for path in (REPO / "scripts" / "rag").glob("*.py")) == [
        "build_index.py",
        "parse_documents.py",
    ]


def test_no_food_content_in_any_data_file() -> None:
    hits = []
    for folder in DATA_FOLDERS:
        for path in (REPO / folder).rglob("*"):
            if path.is_file() and path.suffix in {".txt", ".json", ".jsonl", ".csv", ".yaml", ".md", ".html"}:
                found = FOOD.findall(path.read_text(encoding="utf-8", errors="ignore"))
                if found:
                    hits.append(f"{path.relative_to(REPO)}: {sorted(set(map(str.lower, found)))}")
    assert hits == []
