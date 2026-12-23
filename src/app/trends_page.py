"""Trends screen (ProblemStatement "5. Trends"; tasks 5.6 to 5.8; EdgeCase TRD-01, TRD-07, PII-11).

Pick weeks or months and 2 or 3 complete periods, then Compare. A saved comparison is shown with its date
until Refresh. Numbers and the chart come from code; the issues table from the checked model answer. The
change log is a table plus an Add change form; its text is redacted before it is saved.
"""

from __future__ import annotations

import sqlite3
from datetime import date, datetime
from zoneinfo import ZoneInfo

import streamlit

from agents.runtime import build_llm
from app.data import pipeline_conn
from app.frame import badge, page_title
from app.queue_page import RuntimeStore
from app.runtime import Runtime
from guard.redact import redact
from insights.changelog import add_change, all_changes, changes_between
from insights.compare import Comparison, compare, comparison_key, load, save
from insights.evidence import build_pack, complete_periods, latest_taxonomy
from pulse.llm.providers import activity
from pulse.llm.schema import DailyBudgetExhausted

IST = ZoneInfo("Asia/Kolkata")
STATUS_BADGE = {
    "new": "pending",
    "persisting": "pending",
    "worsening": "rejected",
    "improving": "approved",
    "resolved": "approved",
    "resolved_with_new_bugs": "pending",
}


def themes(runtime: Runtime) -> dict[str, str]:
    conn = pipeline_conn(runtime.folder)
    if conn is None:
        return {}
    try:
        found = latest_taxonomy(conn)
    except sqlite3.OperationalError:
        return {}
    finally:
        conn.close()
    return found[1] if found else {}


def run_comparison(runtime: Runtime, kind: str, count: int) -> Comparison | None:
    periods = complete_periods(kind, count, datetime.now(IST).date())
    store = RuntimeStore(runtime)
    changes = store.read(lambda conn: changes_between(conn, periods[0].start, periods[-1].end))
    conn = pipeline_conn(runtime.folder)
    try:
        pack = build_pack(conn, periods, changes) if conn else None
    finally:
        if conn:
            conn.close()
    if pack is None or sum(1 for total in pack.totals.values() if total) < 2:  # TRD-01
        streamlit.warning(
            "Fewer than 2 complete periods have labelled reviews, so there is nothing to compare yet."
        )
        return None
    with streamlit.spinner("Comparing periods"), activity("comparison"):
        try:
            result = compare(build_llm(runtime.folder), pack)
        except DailyBudgetExhausted:
            streamlit.warning(
                "Live model calls are off or today's allocation is used. Try again after the reset."
            )
            return None
    store.write(lambda db: save(db, comparison_key(kind, result.periods), result))
    return result


def show_result(result: Comparison, names: dict[str, str]) -> None:
    streamlit.caption(f"Saved {result.created_at[:16].replace('T', ' ')} UTC. Refresh to compare again.")
    streamlit.write(result.summary)
    if result.note:
        streamlit.info(result.note)
    chart = {
        period: {names.get(theme, theme): values["share"] for theme, values in by_theme.items()}
        for period, by_theme in result.numbers.items()
    }
    streamlit.line_chart(chart)
    if not result.issues:
        return
    table = [
        {
            "Issue": row["issue"],
            "Theme": names.get(row["theme_id"], row["theme_id"]),
            "Status": row["status"].replace("_", " ") + (" (low volume)" if row["low_volume"] else ""),
            **{f"Reviews {period}": count for period, count in row["cited_reviews"].items()},
            "Reason": row["reason"],
        }
        for row in result.issues
    ]
    streamlit.dataframe(table, hide_index=True)
    for row in result.issues:
        with streamlit.expander(f"{row['issue']} · {badge(STATUS_BADGE.get(row['status'], 'pending'))}"):
            show_evidence(row["evidence"])


def show_evidence(evidence: dict[str, list[dict]]) -> None:
    for period, quotes in evidence.items():
        streamlit.markdown(f"**{period}**")
        streamlit.markdown("\n".join(f"> {quote['text']}" for quote in quotes) or "_none cited_")


def show_change_log(runtime: Runtime, names: dict[str, str]) -> None:
    streamlit.subheader("Change log")
    store = RuntimeStore(runtime)
    rows = store.read(all_changes)
    if rows:
        streamlit.dataframe(rows, hide_index=True)
    else:
        streamlit.caption("No changes logged yet. Add launches and fixes so comparisons can show them.")
    with streamlit.form("add-change", clear_on_submit=True):
        day = streamlit.date_input("Date", value=date.today())
        title = streamlit.text_input("What changed", max_chars=200)
        theme = streamlit.selectbox("Theme", ["", *names], format_func=lambda key: names.get(key, "None"))
        added = streamlit.form_submit_button("Add change")
    if added and title.strip():
        clean = redact(title).text  # PII-11: staff-typed text is an entry point
        store.write(lambda conn: add_change(conn, day, clean, theme or None))
        streamlit.rerun()


def show(runtime: Runtime) -> None:
    page_title("Trends")
    names = themes(runtime)
    left, middle, right = streamlit.columns(3)
    kind = left.radio("Period", ["weeks", "months"], horizontal=True)
    count = middle.radio("How many", [2, 3], horizontal=True)
    periods = complete_periods(kind, count, datetime.now(IST).date())
    key = comparison_key(kind, [period.label for period in periods])
    saved = RuntimeStore(runtime).read(lambda conn: load(conn, key))
    refresh = right.button("Refresh" if saved else "Compare", type="primary")
    result = run_comparison(runtime, kind, count) if refresh else saved  # TRD-07: reused until Refresh
    if result:
        show_result(result, names)
    else:
        streamlit.caption(
            f"Compare {', '.join(period.label for period in periods)} to see issue by issue status."
        )
    show_change_log(runtime, names)
