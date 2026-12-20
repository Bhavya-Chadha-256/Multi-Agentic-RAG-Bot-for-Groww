"""The source list in config/sources.yaml, and fetching each source (Implementation task 2.1)."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

import httpx
import yaml

from guard.allowlist import is_allowed_url

REPO = Path(__file__).resolve().parents[2]
SOURCES_PATH = REPO / "config" / "sources.yaml"
CORPUS = REPO / "corpus"
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0 Safari/537.36"
)
MIN_TEXT_BYTES = 2_000  # EdgeCase SRC-03: a block page or an empty shell is a failed fetch


@dataclass(frozen=True)
class Source:
    id: int
    name: str
    publisher: str
    type: str
    fund: str
    topics: list[str]
    url: str | None
    notes: dict = field(default_factory=dict)

    @property
    def domain(self) -> str:
        return urlparse(self.url or "").hostname or ""


def load_sources(path: Path = SOURCES_PATH) -> list[Source]:
    rows = yaml.safe_load(path.read_text(encoding="utf-8"))["sources"]
    known = {"id", "name", "publisher", "type", "fund", "topics", "url"}
    return [
        Source(
            **{key: row[key] for key in known},
            notes={key: value for key, value in row.items() if key not in known},
        )
        for row in rows
    ]


@dataclass
class FetchResult:
    source_id: int
    url: str | None
    ok: bool
    status: int | None
    kind: str
    size: int
    sha256: str | None
    problem: str | None
    fetched_at: str


def raw_path(source: Source, kind: str, corpus: Path = CORPUS) -> Path:
    return corpus / "raw" / f"{source.id:02d}.{kind}"


def fetch_source(source: Source, client: httpx.Client, corpus: Path = CORPUS) -> FetchResult:
    stamp = datetime.now(UTC).isoformat(timespec="seconds")

    def failed(problem: str, status: int | None = None) -> FetchResult:
        return FetchResult(source.id, source.url, False, status, "", 0, None, problem, stamp)

    if not source.url:
        return failed("no URL")
    if not is_allowed_url(source.url):
        return failed("URL is off the allowed domains")
    try:
        response = client.get(source.url)
    except httpx.HTTPError as error:
        return failed(f"{type(error).__name__}: {error}"[:200])
    if response.status_code >= 400:
        return failed(f"HTTP {response.status_code}", response.status_code)
    if not is_allowed_url(str(response.url)):  # EdgeCase SRC-04
        return failed(f"redirected off the allowed domains to {response.url.host}", response.status_code)
    content_type = response.headers.get("content-type", "")
    kind = "pdf" if "pdf" in content_type or response.content[:4] == b"%PDF" else "html"
    if len(response.content) < MIN_TEXT_BYTES:
        return failed(f"only {len(response.content)} bytes", response.status_code)
    path = raw_path(source, kind, corpus)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(response.content)
    digest = hashlib.sha256(response.content).hexdigest()
    return FetchResult(
        source.id,
        str(response.url),
        True,
        response.status_code,
        kind,
        len(response.content),
        digest,
        None,
        stamp,
    )


def fetch_all(sources: list[Source], corpus: Path = CORPUS) -> list[FetchResult]:
    headers = {"User-Agent": USER_AGENT, "Accept-Language": "en-IN,en;q=0.9"}
    with httpx.Client(headers=headers, timeout=45, follow_redirects=True) as client:
        results = [fetch_source(source, client, corpus) for source in sources]
    report = corpus / "fetch_report.json"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps([result.__dict__ for result in results], indent=2), encoding="utf-8")
    return results


FACTSHEET_LINK = re.compile(
    r"https://files\.hdfcfund\.com/[^\"' >]*HDFC%20MF%20Factsheet%20-[^\"' >]*\.pdf(?:\?[^\"' >]*)?"
)


def latest_factsheet_url(page_html: str) -> str | None:
    """The monthly Fund Facts PDF linked from the factsheet page (ProblemStatement "Knowledge corpus":
    the link changes every month, so it is read from the page each time). Index factsheets are skipped."""
    links = [link for link in FACTSHEET_LINK.findall(page_html) if "Index%20Solutions" not in link]
    return links[0] if links else None


def fetch_factsheet(page: Path, client: httpx.Client, corpus: Path = CORPUS) -> FetchResult:
    """Fetch the PDF the factsheet page links to, and save it as the factsheet source's raw file."""
    url = latest_factsheet_url(page.read_text(encoding="utf-8", errors="ignore"))
    factsheet = next(source for source in load_sources() if source.type == "factsheet_index")
    if url is None:
        return FetchResult(
            factsheet.id,
            None,
            False,
            None,
            "",
            0,
            None,
            "no factsheet link on the page",
            datetime.now(UTC).isoformat(timespec="seconds"),
        )
    return fetch_source(
        Source(
            factsheet.id,
            factsheet.name,
            factsheet.publisher,
            factsheet.type,
            factsheet.fund,
            factsheet.topics,
            url,
        ),
        client,
        corpus,
    )
