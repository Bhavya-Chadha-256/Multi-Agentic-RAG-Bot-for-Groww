"""Scheme labels for chunks of multi-scheme documents (task 6.12)."""

from rag.schemes import label_schemes


def chunks(*texts: str) -> list[dict]:
    return label_schemes([{"content": text} for text in texts])


def test_a_heading_sets_the_scheme_and_unnamed_chunks_continue_it() -> None:
    labelled = chunks(
        "Introduction to all schemes.",
        "|**NAME OF SCHEME**|**HDFC Small Cap Fund (HSCF)**|",
        "Exit Load of 1.00% if redeemed within 1 year.",
    )
    assert [chunk["fund"] for chunk in labelled] == ["multiple", "hdfc_small_cap", "hdfc_small_cap"]
    assert labelled[2]["scheme"] == "HDFC Small Cap Fund"


def test_other_schemes_reset_to_multiple_and_nothing_is_labelled_other() -> None:
    labelled = chunks(
        "HDFC Mid Cap Fund fund manager: Chirag Setalvad.",
        "HDFC Manufacturing Fund and HDFC Balanced Advantage Fund details.",
        "Exit load 1% within 1 month.",
    )
    assert [chunk["fund"] for chunk in labelled] == ["hdfc_mid_cap", "multiple", "multiple"]


def test_large_and_mid_cap_is_not_mid_cap() -> None:
    assert chunks("HDFC Large and Mid Cap Fund (HLMCF) exit load.")[0]["fund"] == "multiple"


def test_a_carried_label_lapses_after_three_unnamed_chunks() -> None:
    labelled = chunks("HDFC Mid Cap Fund section.", "a", "b", "c", "d")
    assert [chunk["fund"] for chunk in labelled] == ["hdfc_mid_cap"] * 4 + ["multiple"]


def test_the_kim_trusts_only_scheme_headings() -> None:
    labelled = label_schemes(
        [
            {"content": "Product labelling: HDFC Mid Cap Fund ..."},
            {"content": "NAME OF SCHEME HDFC Small Cap Fund (HSCF)"},
            {"content": "Exit load 1.00% within 1 year."},
        ],
        headings_only=True,
    )
    assert [chunk["fund"] for chunk in labelled] == ["multiple", "hdfc_small_cap", "hdfc_small_cap"]
