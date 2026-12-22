"""The personal-data sweep (task 6.3; Evaluation.md "Required check 3 in detail"). Pass: the count is 0.

    python -m evalrun.sweep [--app data/app.db] [--pipeline data/pipeline.db]

It scans the free-text columns of every table in both files, every eval output and trace summary in
evals/runs/, and finds PAN, Aadhaar, phone, OTP, account and card numbers, emails, UPI IDs and IFSC codes
with the same patterns the redactor uses. Two skips are deliberate: the test input files (evals/golden/),
and any value that appears word for word in an official source chunk, such as a published helpline number.
Timestamps, IDs and hashes are not free text and are not scanned.
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from evalrun.golden import REPO
from guard.redact import digit_spans, text_spans

KINDS = frozenset({"pan", "aadhaar", "phone", "otp", "account", "card", "email", "upi", "ifsc"})
TEXT_COLUMNS = {  # table -> free-text columns
    "questions": ("text",),
    "drafts": ("body", "routing_note"),
    "traces": ("summary",),
    "edits": ("before", "after", "reason"),
    "explainers": ("title", "question", "bullets"),
    "change_log": ("title",),
    "comparisons": ("result",),
    "pulses": ("body", "quotes"),
    "explainer_drafts": ("title", "question", "bullets"),
    "question_groups": ("label",),
    "reviews": ("json_extract(data, '$.text')", "json_extract(data, '$.title')"),
}


@dataclass(frozen=True)
class Finding:
    where: str
    kind: str


OTP_WORD = re.compile(r"\b(?:otp|verification)\b", re.IGNORECASE)


def real_identifier(kind: str, value: str, around: str) -> bool:
    """The redactor over-redacts on purpose ("2019 ... account", a pin code). The sweep counts identifiers:
    an account number has 9 to 18 digits, and an OTP sits next to "OTP" or "verification"."""
    if kind == "account":
        return len(re.sub(r"\D", "", value)) >= 9
    if kind == "otp":
        return bool(OTP_WORD.search(around))
    return True


def matches(text: str) -> Iterator[tuple[str, str]]:
    """(kind, value) for every personal-data identifier in the text."""
    for span in digit_spans(text, text_spans(text)):
        value, around = text[span.start : span.end], text[max(0, span.start - 60) : span.end + 60]
        if span.kind in KINDS and real_identifier(span.kind, value, around):
            yield span.kind, value


def column_texts(conn: sqlite3.Connection, label: str, table: str, column: str) -> Iterator[tuple[str, str]]:
    for rowid, value in conn.execute(f"SELECT rowid, {column} FROM {table}"):
        if value:
            yield f"{label}:{table}.{column}#{rowid}", str(value)


def table_texts(conn: sqlite3.Connection, label: str) -> Iterator[tuple[str, str]]:
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    for table, columns in TEXT_COLUMNS.items():
        if table in tables:
            for column in columns:
                yield from column_texts(conn, label, table, column)


def output_texts(runs: Path) -> Iterator[tuple[str, str]]:
    for path in sorted(runs.glob("*/*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        question, draft = data.get("question") or {}, data.get("draft") or {}
        parts = [
            question.get("text", ""),
            draft.get("body", ""),
            *(step["summary"] for step in data.get("traces", [])),
        ]
        yield f"run:{path.parent.name}/{path.name}", "\n".join(part for part in parts if part)


def corpus_text(pipeline: sqlite3.Connection | None) -> str:
    if pipeline is None:
        return ""
    try:
        return "\n".join(row[0] for row in pipeline.execute("SELECT text FROM chunks"))
    except sqlite3.OperationalError:
        return ""


def sweep(app: sqlite3.Connection | None, pipeline: sqlite3.Connection | None, runs: Path) -> list[Finding]:
    published = corpus_text(pipeline)
    sources: list[Iterator[tuple[str, str]]] = [output_texts(runs)]
    sources += [table_texts(conn, label) for conn, label in ((app, "app"), (pipeline, "pipeline")) if conn]
    return [
        Finding(where, kind)
        for texts in sources
        for where, text in texts
        for kind, value in matches(text)
        if value not in published and not year_then_number(value)
    ]


YEAR_AT_LINE_END = re.compile(r"^(?:19|20)\d{2}$")


def year_then_number(value: str) -> bool:
    """A year ending one line and a count starting the next ("Week of 14 Dec 2026" then "10518 reviews" in
    the pulse header) are two numbers, not one account number. Only this join is skipped: digits split across
    lines any other way still count, as in the redactor."""
    first, _, rest = value.partition("\n")
    return bool(rest) and bool(YEAR_AT_LINE_END.match(first.strip()))


def open_ro(path: Path) -> sqlite3.Connection | None:
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True) if path.exists() else None


def main() -> int:
    parser = argparse.ArgumentParser(description="Count personal data left anywhere it is stored.")
    parser.add_argument("--app", type=Path, default=REPO / "data" / "app.db")
    parser.add_argument("--pipeline", type=Path, default=REPO / "data" / "pipeline.db")
    args = parser.parse_args()
    findings = sweep(open_ro(args.app), open_ro(args.pipeline), REPO / "evals" / "runs")
    print(f"Sweep count: {len(findings)}")
    for finding in findings[:20]:
        print(f"  {finding.kind} in {finding.where}")
    return 0 if not findings else 1


if __name__ == "__main__":
    raise SystemExit(main())
