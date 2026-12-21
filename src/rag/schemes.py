"""Label each chunk of a multi-scheme document with its scheme (Phase 6 rehearsal fix, task 6.12).

The Common Equity KIM and the monthly factsheet cover every HDFC scheme, but name a scheme only in its
section heading, so their chunks carried fund "multiple" and a question naming a fund never matched them
(fund-manager, benchmark and expense-ratio questions fell back). Here each chunk gets the scheme of its
section: the one in a "NAME OF SCHEME" heading, or one of our five named alone, or, for a chunk naming no
scheme, the section it continues. Everything else stays "multiple", so a label only boosts ranking and
adds the scheme's name to what is embedded; it never hides a chunk from a search.
"""

from __future__ import annotations

import re
from collections import Counter

OURS = {
    "hdfc_large_cap": r"HDFC\s+Large\s*Cap\s+Fund|\(HLCF\)|HDFC\s+Top\s*100",
    "hdfc_mid_cap": r"HDFC\s+Mid[\s-]*Cap(?:\s+Opportunities)?\s+Fund|\(HMCF\)",
    "hdfc_small_cap": r"HDFC\s+Small\s*Cap\s+Fund|\(HSCF\)",
    "hdfc_flexi_cap": r"HDFC\s+Flexi\s*Cap\s+Fund|HDFC\s+Equity\s+Fund|\(HFCF\)",
    "hdfc_elss": r"HDFC\s+ELSS\s+Tax\s*[Ss]aver|HDFC\s+TaxSaver|HDFC\s+Long\s+Term\s+Advantage|\(HETS\)",
}
OUR_PATTERNS = {fund: re.compile(pattern, re.IGNORECASE) for fund, pattern in OURS.items()}
ANY_SCHEME = re.compile(r"HDFC\s+(?:[A-Z0-9][\w&-]*\s+){0,6}?(?:Fund|FoF|ETF|Saver)\b", re.IGNORECASE)
SECTION_START = re.compile(r"Date\s+Of\s+Inception", re.IGNORECASE)  # each factsheet scheme page opens so
BENCHMARKS = {  # benchmarks that name one of our five; the NIFTY 500 (Flexi Cap and ELSS) decides nothing
    "hdfc_mid_cap": re.compile(r"midcap\s*150", re.IGNORECASE),
    "hdfc_small_cap": re.compile(
        r"(?:bse\s*250\s*)?small\s*cap\s*250|bse\s*250\s*small\s*cap", re.IGNORECASE
    ),
    "hdfc_large_cap": re.compile(r"nifty\s*100\b(?!\s*low)", re.IGNORECASE),
}
HEADING = re.compile(r"NAME\s+OF\s+(?:THE\s+)?SCHEME[^A-Za-z]{0,20}(HDFC[^\n<|()]{3,80})", re.IGNORECASE)
NAMES = {
    "hdfc_large_cap": "HDFC Large Cap Fund",
    "hdfc_mid_cap": "HDFC Mid Cap Fund",
    "hdfc_small_cap": "HDFC Small Cap Fund",
    "hdfc_flexi_cap": "HDFC Flexi Cap Fund",
    "hdfc_elss": "HDFC ELSS Tax Saver",
}


def scheme_of(name: str) -> str:
    """Our fund ID for a scheme name, or "other" for any other HDFC scheme."""
    return next((fund for fund, pattern in OUR_PATTERNS.items() if pattern.search(name)), "other")


def mentioned(text: str) -> Counter:
    """How often each scheme is named in the text, ours by fund ID and the rest as "other"."""
    counts: Counter = Counter()
    for fund, pattern in OUR_PATTERNS.items():
        counts[fund] += len(pattern.findall(text))
    ours = sum(counts.values())
    counts["other"] += max(0, len(ANY_SCHEME.findall(text)) - ours)
    return +counts


def chunk_scheme(text: str, current: str, headings_only: bool = False) -> str:
    """The section's scheme: a heading decides; one of our five named alone sets it; other schemes named
    reset it to "multiple"; a chunk naming no scheme continues the section it is in."""
    heading = HEADING.search(text)
    if heading:
        return scheme_of(heading.group(1))
    if headings_only:  # the KIM: only its "NAME OF SCHEME" headings are trusted
        return current
    counts = mentioned(text)
    if SECTION_START.search(text):  # a new scheme's page: its name, else its benchmark, else none of ours
        named = [fund for fund in counts if fund != "other"]
        if len(named) == 1 and "other" not in counts:
            return named[0]
        by_benchmark = [fund for fund, pattern in BENCHMARKS.items() if pattern.search(text)]
        return by_benchmark[0] if len(by_benchmark) == 1 else "multiple"
    if not counts:
        return current
    ours = [fund for fund in counts if fund != "other"]
    if len(ours) == 1 and "other" not in counts:
        return ours[0]
    return "multiple"


MAX_CARRY = 3  # a label runs on at most this many chunks past the last chunk that showed it
KIM_CARRY = 8  # a KIM page: each opens with its "NAME OF SCHEME ... (Contd...)" line, then up to 8 chunks


def label_schemes(chunks: list[dict], headings_only: bool = False) -> list[dict]:
    """Give each chunk of one multi-scheme document a "fund" (one of our five, else "multiple") and a
    "scheme" name. Nothing is labelled "other", so no chunk is ever hidden from a search by its label.

    A label carried into chunks that name no scheme lapses after MAX_CARRY of them: a wrong label is worse
    than none, because the drafter is told which scheme a passage is about. headings_only (the KIM, whose
    tables garble scheme names) switches scheme only on "NAME OF SCHEME" headings; a label runs to the end
    of the page (KIM_CARRY), and a chunk naming that scheme alone renews it. The expense ratio sits at the
    foot of each scheme's page, past where three chunks reach."""
    current, carried = "multiple", 0
    limit = KIM_CARRY if headings_only else MAX_CARRY
    for chunk in chunks:
        found = chunk_scheme(chunk["content"], current, headings_only)
        signal = (
            kim_signal(chunk["content"], current) if headings_only else not mentions_nothing(chunk["content"])
        )
        explicit = found != current or bool(signal)
        carried = 0 if explicit else carried + 1
        current = found if carried <= limit else "multiple"
        chunk["fund"] = current if current in NAMES else "multiple"
        chunk["scheme"] = NAMES.get(current, "")
    return chunks


def kim_signal(text: str, current: str) -> bool:
    """A KIM chunk renews its label with a heading, or by naming the current scheme and no other."""
    return bool(HEADING.search(text)) or (current in NAMES and set(mentioned(text)) == {current})


def mentions_nothing(text: str) -> bool:
    return not HEADING.search(text) and not SECTION_START.search(text) and not mentioned(text)
