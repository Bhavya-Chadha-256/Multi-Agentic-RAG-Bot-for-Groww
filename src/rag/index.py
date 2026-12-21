"""Build the source index (Implementation tasks 2.3 to 2.5).

Parsing and chunking reuse the nutrition bot's scripts in scripts/rag/ as they are, with the chunk size
set to about 400 tokens and fee and load tables kept whole. Embedding uses the same ONNX model the app
uses for questions (rag.embed), and the result goes straight into pipeline.db.

Fund pages also show returns and ratings; those lines are dropped before chunking, because replies
never state returns (task 2.4).
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType

from rag.embed import embed, to_blob
from rag.schemes import label_schemes
from rag.sources import CORPUS, Source, load_sources

REPO = Path(__file__).resolve().parents[2]
SCRIPTS = REPO / "scripts" / "rag"
CHUNK_TOKENS = 400
FUND_PAGE_TYPES = frozenset({"scheme_page", "groww_fund_page", "factsheet_index"})
PERFORMANCE = re.compile(
    r"\b(returns?|cagr|annuali[sz]ed|xirr|since inception|\d+\s*(?:y|yr|yrs|year|years)\b.*%|"
    r"rating|rank(?:ed|ing|s)?|calculator|past performance|top holdings|sip returns|value of investment|"
    r"sip performance|market value as on|total amount invested)\b",
    re.IGNORECASE,
)
NEXT_DATA = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.DOTALL)
DATE_IN_NAME = re.compile(r"\(([A-Z][a-z]{2,8} \d{1,2}, \d{4})")


def load_script(name: str, corpus: Path = CORPUS) -> ModuleType:
    """Import one of the copied scripts by path, with the capstone's corpus folder and chunk size."""
    os.environ["CORPUS_DIR"] = str(corpus)
    os.environ["MAX_CHUNK_SIZE"] = str(CHUNK_TOKENS)
    spec = importlib.util.spec_from_file_location(f"nutrition_{name}", SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SIGNED_PERCENT = re.compile(r"(?<![\w.])[+\-−]\s?\d+(?:\.\d+)?\s?%")
PERIOD_HEADER = re.compile(r"\|\s*(?:1|3|5|10)\s*Y\s*\||^\s*(?:1|3|5|10)\s*Y\s*$", re.IGNORECASE)
GROWTH_ROW = re.compile(r"\bbenchmark\s*\(rs\.?\)", re.IGNORECASE)  # "Benchmark (Rs.)# | 59,313.00"
LONE_PERCENT = re.compile(r"^\W*\d+(?:\.\d+)?\s?%\W*$")
HOLDING_ROW = re.compile(r"\|\s*(?:Equity|Debt|Repo|Cash|Others?)\s*\|\s*\d+(?:\.\d+)?\s?%", re.IGNORECASE)


def drop_performance(text: str) -> str:
    """Remove lines about returns, ratings or rankings; keep the fact fields.

    Also drops table rows of returns, which name no "return": a row with a signed percentage such as
    "+12.21%", period headers such as "| 1Y | 3Y |", a percentage alone on a line, and portfolio holding
    rows (EdgeCase RTE-15: performance is never indexed; holdings answer no topic)."""
    return "\n".join(
        line
        for line in text.split("\n")
        if not any(
            pattern.search(line)
            for pattern in (PERFORMANCE, SIGNED_PERCENT, PERIOD_HEADER, LONE_PERCENT, HOLDING_ROW, GROWTH_ROW)
        )
    )


PERCENTS = re.compile(r"-?\d+(?:\.\d+)?\s?%")
FACT_CELL = re.compile(
    r"exit load|expense|\bter\b|(?:regular|direct) plan\s*:|minimum|lock-in|benchmark|\(tri\)|\brisk\b|"
    r"withdrawal|composite",
    re.IGNORECASE,
)
RETURNS_WORD = re.compile(
    r"(?<!guaranteed )\breturns?\b|past performance|since inception|\bcagr\b", re.IGNORECASE
)


CHARGE_CELL = re.compile(
    r"exit load|expense|\bter\b|(?:regular|direct) plan\s*:|minimum|lock-in|withdrawal", re.IGNORECASE
)
LONE_CELL_PERCENT = re.compile(r"^\W*-?\d+(?:\.\d+)?\s?%\W*$")
PERIOD_TABLE = re.compile(r"\bperiod\b.*\bscheme\b.*\bbenchmark\b", re.IGNORECASE)


def performance_cell(cell: str) -> bool:
    """A KIM table cell about performance: returns wording, or a run of percentages with no fact beside it.
    A cell that states an exit load, expenses or a plan's figure is kept unless it talks about returns, and
    "no guaranteed returns" in an investment objective is not performance."""
    if LONE_CELL_PERCENT.match(cell) or (PERIOD_TABLE.search(cell) and PERCENTS.search(cell)):
        return True  # a returns chart's figure, or its "Period Scheme Benchmark" heading with figures
    if not CHARGE_CELL.search(cell) and (SIGNED_PERCENT.search(cell) or len(PERCENTS.findall(cell)) >= 2):
        return True  # a benchmark's name beside its returns, with no charge or limit stated
    if FACT_CELL.search(cell) and not RETURNS_WORD.search(cell):
        return False
    return bool(RETURNS_WORD.search(cell) or len(PERCENTS.findall(cell)) >= 2)


def drop_performance_cells(text: str) -> str:
    """drop_performance for the KIM, whose tables are single lines of cells joined by <br>: removing a whole
    line would take each scheme's exit load and expenses with its returns table, so cells go one by one."""
    return "\n".join(
        "<br>".join(cell for cell in line.split("<br>") if not performance_cell(cell))
        for line in text.split("\n")
    )


def without_performance(text: str, source_type: str) -> str:
    if source_type in FUND_PAGE_TYPES:
        return drop_performance(text)
    return drop_performance_cells(text) if source_type == "kim" else text


def doc_date(source: Source) -> str | None:
    found = DATE_IN_NAME.search(source.name)
    if not found:
        return None
    text = found.group(1)
    for pattern in ("%b %d, %Y", "%B %d, %Y"):
        try:
            return datetime.strptime(text, pattern).date().isoformat()
        except ValueError:
            continue
    return None


@dataclass
class Parsed:
    source: Source
    text: str
    status: str
    checked: str


def embedded_answer(path: Path) -> str:
    """Groww help pages send the answer as page data that the browser renders; the parser sees only
    the heading. Read the question and its answer from that data. Empty when the page has none."""
    match = NEXT_DATA.search(path.read_text(encoding="utf-8", errors="ignore"))
    if match is None:
        return ""
    try:
        landing = json.loads(match.group(1))["props"]["pageProps"].get("initialLandingData") or []
    except (ValueError, KeyError, TypeError):
        return ""
    for record in landing:
        if isinstance(record, dict) and record.get("answerHtml"):
            return f"# {record.get('questionTitle', '')}\n\n{html_to_text(record['answerHtml'])}"
    return ""


def html_to_text(fragment: str) -> str:
    from bs4 import BeautifulSoup  # corpus extra; only the laptop index build needs it

    return BeautifulSoup(fragment, "html.parser").get_text("\n", strip=True)


def parse_raw(parser: ModuleType, path: Path) -> str:
    if path.suffix == ".pdf":
        return parser.parse_pdf(path)
    return "\n\n".join(part for part in (parser.parse_html(path), embedded_answer(path)) if part.strip())


def raw_file(source: Source, corpus: Path) -> Path | None:
    for kind in ("pdf", "html"):
        path = corpus / "raw" / f"{source.id:02d}.{kind}"
        if path.exists():
            return path
    return None


def parse_sources(sources: list[Source], corpus: Path = CORPUS) -> tuple[list[Parsed], list[Source]]:
    """Parse every source with a raw file. A file not fetched by the job counts as downloaded by hand."""
    parser = load_script("parse_documents")
    report = {row["source_id"]: row for row in _fetch_report(corpus)}
    parsed, missing = [], []
    for source in sources:
        path = raw_file(source, corpus)
        if path is None:
            missing.append(source)
            continue
        out = corpus / "parsed" / f"{source.id:02d}.txt"
        if out.exists() and out.stat().st_mtime >= path.stat().st_mtime:
            text = out.read_text(encoding="utf-8")  # parsed already; the KIM alone takes minutes
        else:
            text = parse_raw(parser, path)
        text = without_performance(text, source.type)
        fetched = report.get(source.id, {})
        status = "ok" if fetched.get("ok") else "manual"
        checked = fetched.get("fetched_at") if fetched.get("ok") else _mtime(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        parsed.append(Parsed(source, text, status, checked))
    return parsed, missing


def _fetch_report(corpus: Path) -> list[dict]:
    path = corpus / "fetch_report.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


def _mtime(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime, UTC).isoformat(timespec="seconds")


def chunk_sources(parsed: list[Parsed], corpus: Path = CORPUS) -> list[dict]:
    builder = load_script("build_index", corpus)
    chunks = []
    for item in parsed:
        meta = {
            "doc_id": f"{item.source.id:02d}",
            "document_name": item.source.name,
            "publisher": item.source.publisher,
            "year": (doc_date(item.source) or item.checked or "")[:4],
        }
        document = []
        for chunk in builder.process_document(meta):
            chunk["source"] = item.source
            document.append(chunk)
        if item.source.type == "sai":
            document = [chunk for chunk in document if not per_unit_statistics(chunk["content"])]
        if (
            item.source.fund == "multiple"
        ):  # the factsheet is page-structured; the KIM is trusted by heading only
            document = label_schemes(document, headings_only=item.source.type == "kim")
        for before, chunk in zip([None, *document], document, strict=False):
            chunk["embed_content"] = without_repeated_lead(chunk["content"], before and before["content"])
        chunks.extend(document)
    return chunks


PER_UNIT_STATS = re.compile(
    r"historical per unit statistics|nav at (?:the )?beginning of the year|"
    r"returns from the date of allotment|computed as absolute returns|absolute returns \(%\)|"
    r"returns on investment of rs|"
    r"net assets at the end of the year/period|benchmark \(in rs\.?\)",
    re.IGNORECASE,
)


def per_unit_statistics(text: str) -> bool:
    """A chunk of the SAI's "Historical Per Unit Statistics": NAV history and returns of each scheme, year by
    year. Performance data is never indexed (EdgeCase RTE-15), and these tables hold no other fact."""
    return bool(PER_UNIT_STATS.search(text))


REPEATED_LEAD_CHARS = 120  # an opening paragraph this long, copied from the chunk before, is the chunker's


def lead(text: str) -> str:
    return text.split("\n", 1)[0].strip()


def without_repeated_lead(text: str, before: str | None) -> str:
    """The chunk without an opening paragraph repeated from the chunk before it. The reused chunker copies a
    section's first paragraph into each of its chunks; embedded every time, that paragraph outweighs the
    chunk's own facts (an ELSS expense passage scored below every chunk around it)."""
    first = lead(text)
    if before is None or len(first) <= REPEATED_LEAD_CHARS or lead(before) != first or "\n" not in text:
        return text
    return text.split("\n", 1)[1]


def embedding_text(chunk: dict) -> str:
    """What is embedded for a chunk: its document's name, then its text. A chunk such as "Exit Load of
    1.00% within 1 year" never names its fund; with the name in front, "exit load of HDFC Mid Cap Fund"
    finds it (0.78 to 0.93 on 2026-12-21). The stored text is unchanged."""
    label = f"{chunk['source'].name}: {chunk['scheme']}" if chunk.get("scheme") else chunk["source"].name
    return f"{label}\n{chunk.get('embed_content', chunk['content'])}"


def insert_chunks(conn: sqlite3.Connection, chunks: list[dict], vectors: object) -> dict[int, int]:
    """Insert chunks with their vectors; returns the number of chunks per source. Shared with freshness."""
    counts: dict[int, int] = {}
    for chunk, vector in zip(chunks, vectors, strict=True):
        source: Source = chunk["source"]
        counts[source.id] = counts.get(source.id, 0) + 1
        conn.execute(
            "INSERT INTO chunks (id, source_id, position, section, text, token_count, fund, url, doc_date, "
            "embedding) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                f"{source.id:02d}-{chunk['chunk_index']:04d}",
                source.id,
                chunk["chunk_index"],
                chunk["section_heading"],
                chunk["content"],
                chunk["token_count"],
                chunk.get("fund", source.fund),
                source.url,
                doc_date(source),
                to_blob(vector),
            ),
        )
    return counts


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def write_index(
    conn: sqlite3.Connection, parsed: list[Parsed], missing: list[Source], chunks: list[dict]
) -> int:
    vectors = embed([embedding_text(chunk) for chunk in chunks])
    with conn:
        conn.execute("DELETE FROM chunks")
        counts = insert_chunks(conn, chunks, vectors)
        for item in parsed:
            _upsert_source(
                conn,
                item.source,
                item.status,
                item.checked,
                text_hash(item.text),
                counts.get(item.source.id, 0),
            )
        for source in missing:
            _upsert_source(conn, source, "missing", None, None, 0)
    return len(chunks)


def _upsert_source(
    conn: sqlite3.Connection,
    source: Source,
    status: str,
    checked: str | None,  # noqa: PLR0913
    digest: str | None,
    chunk_count: int,
) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO sources (id, name, publisher, type, fund, topics, url, domain, status, "
        "last_checked, content_hash, changed_at, doc_date, chunk_count) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            source.id,
            source.name,
            source.publisher,
            source.type,
            source.fund,
            json.dumps(source.topics),
            source.url,
            source.domain,
            status,
            checked,
            digest,
            None,
            doc_date(source),
            chunk_count,
        ),
    )


def build_index(conn: sqlite3.Connection, corpus: Path = CORPUS) -> dict:
    sources = load_sources()
    parsed, missing = parse_sources(sources, corpus)
    chunks = chunk_sources(parsed)
    total = write_index(conn, parsed, missing, chunks)
    return {
        "sources_indexed": len(parsed),
        "sources_missing": [source.id for source in missing],
        "chunks": total,
        "largest_chunk": max((chunk["token_count"] for chunk in chunks), default=0),
    }
