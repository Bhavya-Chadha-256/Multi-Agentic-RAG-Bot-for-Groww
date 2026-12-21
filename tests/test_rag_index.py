"""Building the source index (Implementation tasks 2.1, 2.3, 2.4; EdgeCase RAG-02, SRC-03, SRC-07)."""

import httpx
import pytest

from rag.index import doc_date, drop_performance, embedded_answer, load_script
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


def test_the_source_list_has_52_official_sources_with_known_topics() -> None:
    import yaml

    topics = set(yaml.safe_load(open("config/topics.yaml"))["topics"])
    sources = load_sources()
    removed = {20, 24, 31, 49, 56}  # no usable text; IDs are not renumbered
    assert [item.id for item in sources] == [n for n in range(1, 58) if n not in removed]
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


def test_rte_15_return_tables_without_the_word_return_are_dropped() -> None:
    page = (
        "| Name | 1Y | 3Y | Fund Size(Cr)\n"
        " | Invesco India Large Cap Fund Direct Growth | +12.21% | +13.90% | 2,355\n"
        "Category average (Equity Large Cap) | +9.4% | +11.5%\n"
        "Expense ratio 1.01%\nExit load 1.00% within 1 year\n"
        "13.33%\nICICI Bank Ltd | Financial | Equity | 10.36%"
    )
    kept = drop_performance(page)
    assert "+12.21%" not in kept and "+9.4%" not in kept and "1Y" not in kept
    assert "13.33%" not in kept and "ICICI" not in kept
    assert "Expense ratio 1.01%" in kept and "Exit load 1.00%" in kept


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


GROWW_HELP_PAGE = """<html><head><title>My order failed | Groww</title></head><body><h1>Customer Support</h1>
<script id="__NEXT_DATA__" type="application/json">{"props": {"pageProps": {"initialLandingData": [{},
{"questionTitle": "My order failed, what should I do now?",
 "answerHtml": "<span>Your money is safe.</span><div>The amount is refunded in 3-4 working days.</div>"}]}}}
</script></body></html>"""


def test_a_groww_help_answer_is_read_from_the_page_data(tmp_path) -> None:
    page = tmp_path / "35.html"
    page.write_text(GROWW_HELP_PAGE, encoding="utf-8")
    text = embedded_answer(page)
    assert text.startswith("# My order failed, what should I do now?")
    assert "Your money is safe." in text
    assert "refunded in 3-4 working days" in text


def test_a_page_without_embedded_answer_gives_nothing(tmp_path) -> None:
    page = tmp_path / "31.html"
    page.write_text(GROWW_HELP_PAGE.replace('"answerHtml"', '"other"'), encoding="utf-8")
    assert embedded_answer(page) == ""
    plain = tmp_path / "01.html"
    plain.write_text("<html><body><p>Plain page</p></body></html>", encoding="utf-8")
    assert embedded_answer(plain) == ""


KIM_CELLS = [
    "NAME OF SCHEME  HDFC Small Cap Fund (HSCF)  (Contd...)",
    "Returns for last 1 year  -1.56  -9.75 120.00% 103.34%",
    "^ Past performance may or may not be sustained in the future 40.00% 34.35%",
    "140.00% 127.45%",
    "#BSE 250 SmallCap Index (TRI)  0.00%",
    "Expenses of the Scheme Exit Load :",
    "an Exit Load of 1.00% is payable if Units are redeemed within 1 year",
    "• Regular Plan : 1.58%  p.a.",
    "• Direct Plan : 0.68%  p.a.",
    "objective of the Scheme will be achieved. No guaranteed returns are being offered under the Scheme.",
]
KIM_ROW = "<br>".join(KIM_CELLS)


def test_rte_15_kim_returns_cells_go_and_its_facts_stay() -> None:
    from rag.index import without_performance

    kept = without_performance(KIM_ROW, "kim")
    assert "Returns for last" not in kept and "Past performance" not in kept and "140.00%" not in kept
    for fact in (
        "HDFC Small Cap Fund (HSCF)",
        "Exit Load of 1.00%",
        "Regular Plan : 1.58%",
        "Direct Plan : 0.68%",
        "BSE 250 SmallCap Index (TRI)",
        "No guaranteed returns",
    ):
        assert fact in kept


def test_only_fund_pages_and_the_kim_are_filtered() -> None:
    from rag.index import without_performance

    assert without_performance(KIM_ROW, "amfi_guide") == KIM_ROW


def test_rte_15_fund_page_rank_and_growth_rows_are_dropped() -> None:
    page = "\n".join(
        [
            "Rank (Equity ELSS) | 9 | 3 | 19 | --",
            "1Y",
            "3Y",
            "Value of Investment of Rs 10,000",
            "Benchmark (Rs.)# | 59,313.00",
            "Exit Load: 1% within 1 year",
            "Benchmark: NIFTY 500 Index (TRI)",
        ]
    )
    assert drop_performance(page) == "Exit Load: 1% within 1 year\nBenchmark: NIFTY 500 Index (TRI)"


def test_a_paragraph_the_chunker_repeats_is_left_out_of_what_is_embedded() -> None:
    from rag.index import without_repeated_lead

    lead = "As per clause 2.9 of the Master Circular, in the event of passive breaches the fund manager " * 2
    first, second = f"{lead}\nExit Load: Nil", f"{lead}\nActual expenses: Direct Plan : 0.65% p.a."
    assert without_repeated_lead(first, None) == first
    assert without_repeated_lead(second, first) == "Actual expenses: Direct Plan : 0.65% p.a."
    assert without_repeated_lead("Short line\nfact", "Short line\nother") == "Short line\nfact"


def test_rte_15_the_sais_per_unit_statistics_are_never_indexed() -> None:
    from rag.index import per_unit_statistics

    table = (
        "|Particulars||HDFC Fund|| |NAV at beginning of the year/period (Rs.)|10.000|"
        " |Absolute returns (%)||| |Scheme|35.59|36.44|"
    )
    assert per_unit_statistics(table)
    assert per_unit_statistics("|Scheme (in Rs.)|8,930| |Benchmark (in Rs.)|8,986|")
    assert not per_unit_statistics("The AMC shall provide the account statement within 5 business days.")
    assert not per_unit_statistics("Past performance of the Sponsor does not indicate future performance.")


def test_the_eval_runner_reads_the_index_the_deployed_app_searches(monkeypatch: pytest.MonkeyPatch) -> None:
    from evalrun import cli

    monkeypatch.delenv("EVAL_PIPELINE", raising=False)
    local = cli.REPO / "data" / "pipeline.db"
    expected = cli.DATA_REPO_PIPELINE if cli.DATA_REPO_PIPELINE.exists() else local
    assert cli.pipeline_path() == expected
    monkeypatch.setenv("EVAL_PIPELINE", "/tmp/x.db")
    assert str(cli.pipeline_path()) == "/tmp/x.db"


def test_rte_15_returns_chart_cells_and_sip_performance_rows_are_removed() -> None:
    from rag.index import drop_performance, performance_cell

    assert performance_cell("59.31%")
    assert performance_cell("#BSE 250 SmallCap Index (TRI)  0.00% -3.14%")
    assert not performance_cell("• Regular Plan : 1.58%  p.a.   • Direct Plan : 0.70%  p.a.")
    assert not performance_cell("an Exit Load of 1.00% is payable")
    table = "|**SIP PERFORMANCE ^ - Regular Plan**|\n|Total Amount Invested|22.40|\nPLANS : Regular"
    kept = drop_performance(table)
    assert kept == "PLANS : Regular"
