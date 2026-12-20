"""Building the source index (Implementation tasks 2.1, 2.3, 2.4; EdgeCase RAG-02, SRC-03, SRC-07)."""

import httpx
import pytest

from rag.index import doc_date, drop_performance, load_script
from rag.sources import Source, fetch_source, load_sources


def source(**fields: object) -> Source:
    defaults = {
        "id": 99,
        "name": "x",
        "publisher": "Groww",
        "type": "help",
        "fund": "none",
        "topics": [],
        "url": "https://groww.in/help/x",
    }
    return Source(**(defaults | fields))


def test_the_source_list_has_57_official_sources_with_known_topics() -> None:
    import yaml

    topics = set(yaml.safe_load(open("config/topics.yaml"))["topics"])
    sources = load_sources()
    assert [item.id for item in sources] == list(range(1, 58))
    assert all(item.url and item.url.startswith("https://") for item in sources)
    assert all(set(item.topics) <= topics for item in sources)


def test_chunks_respect_the_size_limit_and_tables_stay_whole() -> None:  # RAG-02
    builder = load_script("build_index")
    assert (builder.MAX_CHUNK_SIZE, builder.MAX_TABLE_SIZE) == (400, 1200)
    row = "Plan {} | Exit load | 1% if redeemed within {} days | Nil after"
    fee_table = "\n".join(row.format(index, index) for index in range(40))
    assert 400 < builder.token_count(fee_table) <= 1200 and builder.is_table(fee_table)
    assert builder.split_into_chunks(fee_table, "Loads") == [fee_table]
    header = "Scheme | Exit load | Minimum\n--- | --- | ---"
    big_table = header + "\n" + "\n".join(row.format(index, index) for index in range(200))
    parts = builder.split_into_chunks(big_table, "All schemes")
    assert len(parts) > 3 and all(part.startswith(header) for part in parts)
    assert all(builder.token_count(part) <= 400 for part in parts)
    prose = "\n\n".join(
        "Mutual funds pool money from many investors into one portfolio. " * 12 for _ in range(10)
    )
    assert all(builder.token_count(chunk) <= 400 for chunk in builder.split_into_chunks(prose, "Basics"))


def test_fund_pages_lose_return_and_rating_lines_but_keep_facts() -> None:  # task 2.4
    page = (
        "Expense ratio 0.75%\nExit load 1% within 1 year\n3Y returns 24.1%\nRating 5 stars\n"
        "Fund manager Chirag Setalvad"
    )
    kept = drop_performance(page)
    assert "Expense ratio" in kept and "Exit load" in kept and "Fund manager" in kept
    assert "returns" not in kept and "Rating" not in kept


def test_document_dates_come_from_the_source_name() -> None:
    assert doc_date(source(name="Master Circular for Mutual Funds (Mar 20, 2026)")) == "2026-03-20"
    assert doc_date(source(name="SAI (June 30, 2026, with addenda)")) == "2026-06-30"
    assert doc_date(source(name="How do I cancel my SIP?")) is None


def fetch_with(handler, url: str = "https://groww.in/help/x"):  # noqa: ANN001, ANN201
    with httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True) as client:
        return fetch_source(source(url=url), client, corpus=pytest.tmp_corpus)


@pytest.fixture(autouse=True)
def tmp_corpus(tmp_path) -> None:  # noqa: ANN001
    pytest.tmp_corpus = tmp_path


def test_a_block_page_or_tiny_response_is_a_failed_fetch() -> None:  # SRC-03
    result = fetch_with(lambda request: httpx.Response(200, text="Access denied"))
    assert not result.ok and "only" in result.problem
    assert not fetch_with(lambda request: httpx.Response(403)).ok


def test_an_off_list_url_or_redirect_is_never_fetched() -> None:  # SRC-04
    assert (
        fetch_with(lambda request: httpx.Response(200, text="x" * 5000), url="https://example.com/x").problem
        == "URL is off the allowed domains"
    )

    def redirect(request: httpx.Request) -> httpx.Response:
        if request.url.host == "groww.in":
            return httpx.Response(302, headers={"location": "https://evil.example/x"})
        return httpx.Response(200, text="x" * 5000)

    assert "redirected off" in fetch_with(redirect).problem


def test_a_good_page_is_saved_with_its_hash() -> None:
    result = fetch_with(lambda request: httpx.Response(200, text="<p>" + "facts " * 1000 + "</p>"))
    assert result.ok and result.kind == "html" and len(result.sha256) == 64
    assert (pytest.tmp_corpus / "raw" / "99.html").exists()


def test_the_latest_factsheet_is_read_from_the_page_and_index_factsheets_are_skipped() -> None:
    from rag.sources import latest_factsheet_url

    page = (
        '<a href="https://files.hdfcfund.com/s3fs-public/2026-12/HDFC%20MF%20Index%20Solutions%20Factsheet%20-'
        '%2030th%20November%202026.pdf">Index</a>'
        '<a href="https://files.hdfcfund.com/s3fs-public/2026-12/HDFC%20MF%20Factsheet%20-%2030th%20November'
        '%202026.pdf?VersionId=abc">Factsheet</a>'
    )
    assert latest_factsheet_url(page).endswith("November%202026.pdf?VersionId=abc")
    assert latest_factsheet_url("<p>no links</p>") is None
