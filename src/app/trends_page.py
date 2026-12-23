"""Weekly pulse > Trends (ProblemStatement "5. Trends"; tasks 5.6 to 5.8; EdgeCase TRD-01, TRD-07, PII-11).

Pick weeks or months and 2 or 3 complete periods, then Compare. A saved comparison is shown with its date
until Compare again. Shares, changes and the chart come from code; each issue's status and reason from the
checked model answer. The change log is a list plus an Add form; its text is redacted before it is saved.
"""

from __future__ import annotations

import sqlite3
from datetime import date, datetime
from html import escape
from zoneinfo import ZoneInfo

import altair
import streamlit

from agents.runtime import build_llm
from app import ui
from app.data import pipeline_conn
from app.frame import page_title
from app.queue_page import RuntimeStore
from app.runtime import Runtime
from guard.redact import redact
from insights.changelog import add_change, all_changes, changes_between
from insights.compare import Comparison, compare, comparison_key, load, save
from insights.evidence import Period, build_pack, complete_periods, latest_taxonomy
from pulse.llm.providers import activity
from pulse.llm.schema import DailyBudgetExhausted

IST = ZoneInfo("Asia/Kolkata")
STATUS_WORDS = {  # the model's status, in the design's words
    "new": "New issue",
    "persisting": "Not solved",
    "worsening": "Worsening",
    "improving": "Improving",
    "resolved": "Solved",
    "resolved_with_new_bugs": "Solved, new bugs",
}
STATUS_TONES = {"Worsening": "danger"}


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


def period_words(period: Period) -> str:
    """ "W50 (7–13 Dec)" for a week, "Nov 2026" for a month."""
    if "-W" in period.label:
        return f"{period.label[-3:]} ({period.start:%-d}–{period.end:%-d %b})"
    return f"{period.start:%b %Y}"


def share_cell(result: Comparison, theme_id: str) -> tuple[str, str]:
    """The theme's share in each period ("12% → 3%") and the change from first to last, in points."""
    shares = [result.numbers.get(period, {}).get(theme_id, {}).get("share", 0.0) for period in result.periods]
    points = round((shares[-1] - shares[0]) * 100)
    change = "0 pts" if points == 0 else f"{points:+d} pts"
    return " → ".join(f"{share:.0%}" for share in shares), change


def trajectory_rows(result: Comparison, names: dict[str, str]) -> list[list[str]]:
    """One row per issue the model found; with no checked issues, one row per theme, numbers only."""
    if result.issues:
        rows = []
        for row in result.issues:
            shares, change = share_cell(result, row["theme_id"])
            word = STATUS_WORDS.get(row["status"], row["status"].replace("_", " "))
            low = '<br><span class="pl-quiet">low volume</span>' if row["low_volume"] else ""
            theme = escape(names.get(row["theme_id"], ""))
            issue = f'{escape(row["issue"])}<br><span class="pl-quiet">{theme}</span>'
            rows.append(
                [issue, shares, change, ui.tag(word, STATUS_TONES.get(word)) + low, escape(row["reason"])]
            )
        return rows
    theme_ids = sorted({theme for by_theme in result.numbers.values() for theme in by_theme})
    return [
        [escape(names.get(theme_id, theme_id)), *share_cell(result, theme_id), ui.tag("not checked"), ""]
        for theme_id in theme_ids
    ]


def share_chart(result: Comparison, names: dict[str, str]) -> altair.Chart:
    values = [
        {"period": period, "theme": names.get(theme, theme), "share": numbers["share"]}
        for period, by_theme in result.numbers.items()
        for theme, numbers in by_theme.items()
    ]
    return (
        altair.Chart(altair.Data(values=values))
        .mark_line(point=True)
        .encode(
            x=altair.X("period:N", sort=result.periods, title=None, axis=altair.Axis(labelAngle=0)),
            y=altair.Y("share:Q", title=None, axis=altair.Axis(format="%", tickCount=4)),
            color=altair.Color("theme:N", title=None, legend=altair.Legend(orient="bottom")),
            tooltip=[
                altair.Tooltip("theme:N"),
                altair.Tooltip("period:N"),
                altair.Tooltip("share:Q", format=".0%"),
            ],  # fmt: skip
        )
        .properties(height=220, background="transparent")
        .configure_view(strokeWidth=0)
    )


def show_result(result: Comparison, names: dict[str, str]) -> None:
    with ui.panel("trend-trajectory"):
        ui.title("Theme trajectory", result.summary or None)
        ui.quiet(f"Compared {result.created_at[:16].replace('T', ' ')} UTC. Compare again to refresh it.")
        if result.note:
            streamlit.info(result.note)
        ui.html(ui.table(["Theme", "Share each period", "Change", "Status", "One-line reason"],
                         trajectory_rows(result, names)))  # fmt: skip
        for row in result.issues:
            word = STATUS_WORDS.get(row["status"], row["status"])
            with streamlit.expander(f"Reviews behind “{row['issue']}” · {word}"):
                show_evidence(row["evidence"])
        with streamlit.expander("Every theme's share, as a chart"):
            streamlit.altair_chart(share_chart(result, names), width="stretch")


def show_evidence(evidence: dict[str, list[dict]]) -> None:
    for period, quotes in evidence.items():
        streamlit.markdown(f"**{period}**")
        streamlit.markdown("\n".join(f"> {quote['text']}" for quote in quotes) or "_none cited_")


def show_change_log(runtime: Runtime, names: dict[str, str]) -> None:
    store = RuntimeStore(runtime)
    rows = store.read(all_changes)
    with ui.panel("trend-changes"):
        ui.title("Change log")
        if rows:
            ui.html(
                '<ul class="pl-list">'
                + "".join(
                    f'<li><span class="pl-quiet">{escape(change_day(row["Date"]))}</span>'
                    f'<span class="grow">{escape(row["What changed"])}</span>'
                    + (ui.tag(names.get(row["Theme"], row["Theme"]), "neutral") if row["Theme"] else "")
                    + "</li>"
                    for row in rows
                )
                + "</ul>"
            )
        else:
            ui.quiet("No changes logged yet. Add launches and fixes so comparisons can show them.")
        with streamlit.form("add-change", clear_on_submit=True, border=False):
            day_col, title_col, theme_col, add_col = streamlit.columns(
                [1.2, 3, 1.6, 0.8], vertical_alignment="bottom"
            )
            day = day_col.date_input("Date", value=date.today())
            title = title_col.text_input(
                "What changed", max_chars=200, placeholder="What changed (launch, fix, or policy update)"
            )
            theme = theme_col.selectbox(
                "Theme", ["", *names], format_func=lambda key: names.get(key, "No theme")
            )
            added = add_col.form_submit_button("Add")
    if added and not title.strip():
        streamlit.warning("Write what changed before adding it.")
    if added and title.strip():
        clean = redact(title).text  # PII-11: staff-typed text is an entry point
        store.write(lambda conn: add_change(conn, day, clean, theme or None))
        ui.flash("trends", "Change added to the log.")
        streamlit.rerun()


def change_day(day: str) -> str:
    try:
        return f"{date.fromisoformat(day):%-d %b}"
    except ValueError:
        return day


def show(runtime: Runtime) -> None:
    page_title("Trends")
    names = themes(runtime)
    ui.show_flash("trends")
    period_col, count_col, compare_col = streamlit.columns([1.4, 1, 2], vertical_alignment="bottom")
    kind = period_col.segmented_control("Period", ["weeks", "months"], default="weeks", required=True,
                                        format_func=str.capitalize, key="trend-kind")  # fmt: skip
    count = count_col.segmented_control("How many", [2, 3], default=2, required=True, key="trend-count")
    periods = complete_periods(kind, count, datetime.now(IST).date())
    key = comparison_key(kind, [period.label for period in periods])
    saved = RuntimeStore(runtime).read(lambda conn: load(conn, key))
    asked = compare_col.button("Compare again" if saved else "Compare", type="primary", key="trend-compare")
    ui.quiet("Showing " + " vs ".join(period_words(period) for period in periods))
    result = run_comparison(runtime, kind, count) if asked else saved  # TRD-07: reused until Compare again
    if result:
        show_result(result, names)
    else:
        ui.sub("Press Compare to see how each theme moved, and whether it is solved, improving or new.")
    show_change_log(runtime, names)
