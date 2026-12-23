"""Weekly pulse > This week (ProblemStatement "4. Weekly pulse"; task 1.12), in the Pulse design.

The heading row holds the week, its state and the decisions. The main column shows the report as parts: the
theme share over 8 weeks (from labelled reviews, in code), the top themes, the quotes, the action ideas and
the word count. The aside shows the numbers behind each theme, where each quote came from, repeated
questions and the week's recurring confusion. Every number is code's (rule 6): shares and counts come from
the stored pulse and the labelled reviews; the theme summaries and action ideas are the pulse's own text.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from html import escape
from zoneinfo import ZoneInfo

import altair
import streamlit

from app import link_panel, ui
from app.data import (
    PulseRow,
    app_conn,
    delivery_target,
    latest_pulse,
    pipeline_conn,
    pulse_weeks,
    theme_reviews,
)
from app.dispatch import start_workflow
from app.frame import page_title
from app.runtime import Runtime
from approvals.model import (
    DecisionRefused,
    PulseForApproval,
    approve_pulse,
    content_status,
    reject_item,
    supersede_older_pulses,
)
from insights.evidence import Period, build_stats, labelled_reviews, latest_taxonomy
from pulse.analysis.aggregate import trend_arrow
from store.pusher import WRITE_LOCK

Secret = Callable[[str], str | None]
IST = ZoneInfo("Asia/Kolkata")
WEEK_KEY = "pulse-week"
CHART_WEEKS = 8
STORES = {"play_store": "Play Store", "app_store": "App Store"}
TREND_WORDS = {"↑": "up", "↓": "down", "→": "steady"}
STATE_WORDS = {"pending": "Waiting for approval", "approved": "Approved", "rejected": "Rejected",
               "superseded": "Replaced"}  # fmt: skip
KIND_WORDS = {"append_doc": "Added to Google Doc", "create_draft": "Gmail draft created"}
STYLE = """<style>
.pw-theme { display: flex; gap: 16px; align-items: baseline; padding: 14px 0;
  box-shadow: inset 0 -1px 0 rgba(255,255,255,0.08); }
.pw-theme:last-child { box-shadow: none; }
.pw-share { font-size: 32px; line-height: 36px; letter-spacing: -0.04em; color: #FFFFFF; min-width: 72px;
  font-variant-numeric: tabular-nums; }
.pw-name { color: #FFFFFF; font-weight: 500; font-size: 16px; }
.pw-quote { margin: 0; padding: 12px 0; box-shadow: inset 0 -1px 0 rgba(255,255,255,0.08); }
.pw-quote:last-child { box-shadow: none; }
.pw-quote q { color: #F5F3EF; font-size: 16px; line-height: 24px; }
.pw-idea { display: flex; gap: 14px; padding: 12px 0; box-shadow: inset 0 -1px 0 rgba(255,255,255,0.08); }
.pw-idea:last-child { box-shadow: none; }
.pw-idea b { color: #A9A4FF; font-weight: 500; font-variant-numeric: tabular-nums; }
.pw-foot { display: flex; gap: 12px; align-items: center; color: rgba(245,243,239,0.72); font-size: 14px;
  padding-top: 6px; font-variant-numeric: tabular-nums; }
</style>"""


@dataclass(frozen=True)
class ReportParts:
    """The parts of a pulse's Markdown body that are not stored as fields (the pulse's own words)."""

    header: str  # "10518 reviews · 28 Sep – 20 Dec 2026 · Play Store + App Store · avg 4.4★"
    summaries: dict[str, str]  # theme name -> one-line summary
    ideas: list[tuple[str, str]]  # (idea, themes it serves)


THEME_LINE = re.compile(r"^\d+\.\s+\*\*(?P<name>.+?)\*\*\s+[—-].*?\)\.\s*(?P<summary>.*)$")
IDEA_LINE = re.compile(r"^\d+\.\s+(?P<idea>.+?)(?:\s+\*\((?P<themes>[^)]*)\)\*)?\s*$")


def section_lines(body: str, heading: str) -> list[str]:
    """The non-empty lines under one "## heading" of the body, up to the next heading."""
    found = re.search(rf"^## {re.escape(heading)}\s*$(?P<text>.*?)(?=^## |\Z)", body, flags=re.M | re.S)
    return [line.strip() for line in (found.group("text") if found else "").splitlines() if line.strip()]


def report_parts(body: str) -> ReportParts:
    lines = body.splitlines()
    header = next((line.strip() for line in lines[1:4] if " reviews · " in line), "")
    summaries = {
        found.group("name"): found.group("summary")
        for found in map(THEME_LINE.match, section_lines(body, "Top themes"))
        if found
    }
    ideas = [
        (found.group("idea"), found.group("themes") or "")
        for found in map(IDEA_LINE.match, section_lines(body, "Action ideas"))
        if found
    ]
    return ReportParts(header, summaries, ideas)


def monday_of(iso_week: str) -> date:
    year, week = iso_week.split("-W")
    return date.fromisocalendar(int(year), int(week), 1)


def short_time(stamp: str | None) -> str:
    """A stored UTC time as "21 Dec, 04:17" in IST."""
    if not stamp:
        return ""
    moment = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    return f"{moment.astimezone(IST):%d %b, %H:%M}"


def trend_word(theme: dict) -> str:
    return TREND_WORDS.get(trend_arrow(theme.get("trend_pts"), bool(theme.get("trend_significant"))), "")


def chart_weeks(iso_week: str, count: int = CHART_WEEKS) -> list[Period]:
    """The `count` ISO weeks ending with this one, oldest first."""
    monday = monday_of(iso_week)
    periods = []
    for back in range(count - 1, -1, -1):
        start = monday - timedelta(weeks=back)
        year, week, _day = start.isocalendar()
        periods.append(Period(f"{year}-W{week:02d}", start, start + timedelta(days=6)))
    return periods


def weekly_shares(conn: sqlite3.Connection | None, iso_week: str, theme_ids: list[str]) -> list[dict]:
    """Each theme's share of the week's labelled reviews, for the 8 weeks to this one (rows for a chart)."""
    if conn is None:
        return []
    try:
        taxonomy = latest_taxonomy(conn)
        if taxonomy is None:
            return []
        periods = chart_weeks(iso_week)
        stats, totals = build_stats(labelled_reviews(conn, taxonomy[0], periods), periods)
    except sqlite3.OperationalError:
        return []
    names = taxonomy[1]
    return [
        {
            "week": period.label[-3:],
            "theme": names.get(theme_id, theme_id),
            "share": round(stats[period.label][theme_id].count / totals[period.label], 3)
            if theme_id in stats[period.label]
            else 0.0,
            "reviews": totals[period.label],
        }
        for period in periods
        if totals[period.label]
        for theme_id in theme_ids
    ]


def share_sentence(rows: list[dict], theme: str, week: str) -> str:
    """One plain sentence on the top theme's move from the week before, worked out in code."""
    shares = [row for row in rows if row["theme"] == theme]
    if len(shares) < 2 or shares[-1]["week"] != week[-3:]:
        return ""
    now, before = shares[-1]["share"], shares[-2]["share"]
    points = round((now - before) * 100)
    move = "no change from" if points == 0 else f"{'up' if points > 0 else 'down'} {abs(points)} points on"
    week_name = shares[-1]["week"]
    return f"In {week_name} alone, {theme} was {now:.0%} of labelled reviews, {move} {shares[-2]['week']}."


def change_weeks(runtime: Runtime, periods: list[Period]) -> list[dict]:
    """Change-log entries inside the chart's weeks, as markers."""
    conn = app_conn(runtime.folder)
    try:
        rows = conn.execute(
            "SELECT day, title FROM change_log WHERE day BETWEEN ? AND ? ORDER BY day",
            (periods[0].start.isoformat(), periods[-1].end.isoformat()),
        ).fetchall()
    except sqlite3.OperationalError:
        return []
    finally:
        conn.close()
    marks = []
    for day, title in rows:
        year, week, _day = date.fromisoformat(day).isocalendar()
        marks.append({"week": f"W{week:02d}", "change": title})
    return marks


def share_chart(rows: list[dict], week: str, marks: list[dict]) -> altair.Chart:
    order = list(dict.fromkeys(row["week"] for row in rows))
    base = altair.Chart(altair.Data(values=rows))
    axis_x = altair.X("week:N", sort=order, title=None, axis=altair.Axis(labelAngle=0))
    lines = base.mark_line(strokeWidth=2).encode(
        x=axis_x,
        y=altair.Y("share:Q", title=None, axis=altair.Axis(format="%", tickCount=4)),
        color=altair.Color("theme:N", title=None, legend=altair.Legend(orient="bottom")),
        tooltip=[altair.Tooltip("theme:N"), altair.Tooltip("week:N"), altair.Tooltip("share:Q", format=".0%"),
                 altair.Tooltip("reviews:Q", title="labelled reviews that week")],
    )  # fmt: skip
    points = base.mark_point(filled=True).encode(
        x=axis_x,
        y="share:Q",
        color=altair.Color("theme:N", legend=None),
        size=altair.condition(f"datum.week == '{week[-3:]}'", altair.value(110), altair.value(28)),
    )
    layers = [lines, points]
    current = (
        altair.Chart(altair.Data(values=[{"week": week[-3:]}]))
        .mark_rule(color="#A9A4FF", strokeDash=[4, 4])
        .encode(x=altair.X("week:N", sort=order))
    )
    layers.append(current)
    if marks:
        layers.append(
            altair.Chart(altair.Data(values=marks))
            .mark_rule(color="#F9A8D4", strokeWidth=1.5)
            .encode(
                x=altair.X("week:N", sort=order), tooltip=[altair.Tooltip("change:N", title="Change log")]
            )
        )
    return (
        altair.layer(*layers).properties(height=240, background="transparent").configure_view(strokeWidth=0)
    )


def decided_at(runtime: Runtime, pulse_id: str) -> str:
    conn = app_conn(runtime.folder)
    try:
        row = conn.execute(
            "SELECT at FROM decisions WHERE item_type = 'pulse' AND item_id = ? ORDER BY id DESC LIMIT 1",
            (pulse_id,),
        ).fetchone()
    except sqlite3.OperationalError:
        return ""
    finally:
        conn.close()
    return short_time(row[0]) if row else ""


def delivered(runtime: Runtime, pulse_id: str) -> list[dict]:
    """The pulse's external actions that ran, with the link MCP returned (never the recipient's address)."""
    conn = app_conn(runtime.folder)
    try:
        rows = conn.execute(
            "SELECT kind, target, result, ran_at FROM actions WHERE item_type = 'pulse' AND item_id = ? "
            "AND status = 'done' ORDER BY id",
            (pulse_id,),
        ).fetchall()
    except sqlite3.OperationalError:
        return []
    finally:
        conn.close()
    found = []
    for kind, target, result, ran_at in rows:
        where, outcome = json.loads(target or "{}"), json.loads(result or "{}")
        found.append({"kind": kind, "doc_title": where.get("doc_title"), "url": outcome.get("url"),
                      "ran_at": short_time(ran_at)})  # fmt: skip
    return found


def show(runtime: Runtime, secret: Secret) -> None:
    page_title("Weekly pulse")
    streamlit.html(STYLE)
    conn = pipeline_conn(runtime.folder)
    weeks = pulse_weeks(conn) if conn else []
    if not weeks:
        if conn:
            conn.close()
        ui.sub("No report yet. The weekly job writes one every Monday.")
        show_generate(secret, None)
        return
    chosen = ui.take(ui.SELECTED_WEEK)
    if chosen in weeks:
        streamlit.session_state[WEEK_KEY] = chosen
    if streamlit.session_state.get(WEEK_KEY) not in weeks:
        streamlit.session_state[WEEK_KEY] = weeks[0]
    week = streamlit.session_state[WEEK_KEY]
    pulse = latest_pulse(conn, week)
    rows = weekly_shares(conn, week, [theme["theme_id"] for theme in pulse.top_themes])
    conn.close()
    with WRITE_LOCK:
        app = app_conn(runtime.folder)
        if supersede_older_pulses(app, week, pulse.id) and runtime.pusher:
            runtime.pusher.request(urgent=True)
        state = content_status(app, "pulse", pulse.id)
        app.close()
    ui.show_flash("pulse")
    show_top_bar(runtime, secret, pulse, state, weeks)
    parts = report_parts(pulse.body)
    main, aside = streamlit.columns([3, 2], gap="large")
    with main:
        show_report(runtime, pulse, parts, rows)
    with aside:
        show_numbers(runtime, pulse)
        link_panel.show(runtime, week)
        show_confusion(runtime, pulse)


def show_top_bar(  # craftsman-ignore: WARN-PY001
    runtime: Runtime, secret: Secret, pulse: PulseRow, state: str, weeks: list[str]
) -> None:
    """The week's heading and picker, its state, where it went, and the decisions."""
    heading, picker, actions = streamlit.columns([3, 1.4, 3], vertical_alignment="bottom")
    heading.html(f'<p class="pl-headline">Week of {monday_of(pulse.iso_week):%-d %b}</p>')
    picker.selectbox("Week", weeks, key=WEEK_KEY, format_func=week_label, label_visibility="collapsed")
    when = decided_at(runtime, pulse.id) if state != "pending" else short_time(pulse.created_at)
    word = STATE_WORDS.get(state, state)
    line = ui.tag(word, ui.tone_of(state)) + (
        f' <span class="pl-quiet">{escape(when)}</span>' if when else ""
    )
    sent = delivered(runtime, pulse.id)
    if sent:
        line += " · " + " · ".join(
            escape(KIND_WORDS.get(item["kind"], item["kind"]))
            + (f" “{escape(item['doc_title'])}”" if item["doc_title"] else "")
            + (f' (<a href="{escape(item["url"])}" target="_blank">open</a>)' if item["url"] else "")
            for item in sent
        )
    ui.html(f'<p class="pl-sub">{line}</p>')
    with actions:
        show_decisions(runtime, secret, pulse, state)


def week_dates(start: date) -> str:
    return f"{start:%-d %b}–{start + timedelta(days=6):%-d %b}"


def week_label(week: str) -> str:
    return f"{week[-3:]} · {week_dates(monday_of(week))}"


def show_decisions(runtime: Runtime, secret: Secret, pulse: PulseRow, state: str) -> None:
    """Regenerate, Reject and Approve pulse: the decisions are offered only while the pulse is pending."""
    target = delivery_target(secret)
    pending = state == "pending"
    regen, reject, approve = streamlit.columns(3)
    with regen:
        show_generate(secret, pulse.iso_week, label="Regenerate")
    if pending and reject.button("Reject", key="pulse-reject"):
        decide(
            runtime,
            lambda conn: reject_item(conn, "pulse", pulse.id),
            "Pulse rejected. Nothing goes to Google.",
        )
    if pending and approve.button(
        "Approve pulse", type="primary", key="pulse-approve", disabled=not pulse.passed or target is None
    ):
        decide(
            runtime,
            lambda conn: approve_pulse(
                conn,
                PulseForApproval(pulse.id, pulse.iso_week, pulse.title, pulse.body, pulse.passed),
                target,
            ),
            "Pulse approved. Its Google Doc and Gmail actions now wait for you in Approvals.",
        )
    show_decision_notes(pulse, pending, target is None)


def show_decision_notes(pulse: PulseRow, pending: bool, no_target: bool) -> None:
    if pending:
        ui.quiet(
            "Approving sends nothing yet: it queues the Google Doc append and the Gmail draft in Approvals, "
            "each waiting for its own approval. Reject keeps this pulse out of Google. Regenerate runs the "
            "weekly job again; its new pulse replaces this one here."
        )
    if pending and no_target:
        streamlit.warning("Set DOC_ID in the app's secrets before a pulse can be approved.")
    if not pulse.passed:
        streamlit.error("This pulse failed validation, so it cannot be approved.")


def decide(runtime: Runtime, change: Callable, done: str) -> None:
    with WRITE_LOCK:
        conn = app_conn(runtime.folder)
        try:
            change(conn)
        except DecisionRefused as error:
            streamlit.error(str(error))
            return
        finally:
            conn.close()
    if runtime.pusher:
        runtime.pusher.request(urgent=True)
    ui.flash("pulse", done)
    streamlit.rerun()


def show_generate(secret: Secret, week: str | None, label: str = "Generate") -> None:
    """Run the weekly job again on GitHub Actions. Offered only when the app can start it."""
    repo, token = secret("CODE_REPO"), secret("DATA_REPO_TOKEN")
    if not (repo and token):
        streamlit.caption(f"{label} is off", help="Needs CODE_REPO and DATA_REPO_TOKEN in the app's secrets.")
        return
    if streamlit.button(label, key=f"pulse-{label.lower()}", help="Reruns the weekly job on GitHub Actions."):
        try:
            start_workflow(repo, token, "weekly.yml", {"week": week} if week else {})
        except Exception as error:  # noqa: BLE001 - shown to the user; nothing else changes (JOB-05)
            streamlit.error(f"GitHub did not start the weekly job: {type(error).__name__}.")
        else:
            ui.flash("pulse", "The weekly job has started. Its new pulse appears here when it finishes.")
            streamlit.rerun()


def show_report(runtime: Runtime, pulse: PulseRow, parts: ReportParts, rows: list[dict]) -> None:
    """The report as parts: the chart, top themes, quotes, action ideas and the word count."""
    show_chart(runtime, pulse, parts, rows)
    with ui.panel("pulse-themes"):
        ui.title(
            "Top themes", "Shares cover the report's whole window; the chart shows each week on its own."
        )
        ui.html(
            "".join(theme_row(theme, parts.summaries.get(theme["name"], "")) for theme in pulse.top_themes)
        )
    if pulse.quotes:
        with ui.panel("pulse-quotes"):
            ui.title("What users said")
            ui.html("".join(quote_row(quote) for quote in pulse.quotes))
    if parts.ideas:
        with ui.panel("pulse-ideas"):
            ui.title("Action ideas")
            ui.html("".join(idea_row(number, idea) for number, idea in enumerate(parts.ideas, start=1)))
    show_checks(pulse)
    with streamlit.expander("The report as approved, word for word"):
        streamlit.markdown(smaller_headings(pulse.body))


def show_chart(runtime: Runtime, pulse: PulseRow, parts: ReportParts, rows: list[dict]) -> None:
    with ui.panel("pulse-chart"):
        ui.title("Theme share over 8 weeks")
        top = pulse.top_themes[0]["name"] if pulse.top_themes else ""
        sentence = share_sentence(rows, top, pulse.iso_week)
        if sentence:
            ui.sub(sentence)
        if not rows:
            ui.quiet("No labelled reviews for these weeks yet, so there is no chart.")
        else:
            marks = change_weeks(runtime, chart_weeks(pulse.iso_week))
            streamlit.altair_chart(share_chart(rows, pulse.iso_week, marks), width="stretch")
            ui.quiet("Pink lines are launches and fixes from the change log in Trends." if marks else "")
        if parts.header:
            ui.quiet(parts.header)


def idea_row(number: int, idea: tuple[str, str]) -> str:
    text, themes = idea
    tag = f"<br>{ui.tag(themes, 'neutral')}" if themes else ""
    return f'<div class="pw-idea"><b>{number:02d}</b><div class="grow">{escape(text)}{tag}</div></div>'


def theme_row(theme: dict, summary: str) -> str:
    trend = trend_word(theme)
    rating = f" · {theme['mean_rating']:.1f}★ average" if theme.get("mean_rating") else ""
    return (
        f'<div class="pw-theme"><div class="pw-share">{theme["share"]:.0%}</div><div class="grow">'
        f'<span class="pw-name">{escape(theme["name"])}</span> '
        + (ui.tag(trend, {"up": "warning", "down": "success"}.get(trend, "neutral")) if trend else "")
        + (f'<p class="pl-sub">{escape(summary)}</p>' if summary else "")
        + f'<p class="pl-quiet">{theme["count"]} reviews{rating}</p></div></div>'
    )


def quote_row(quote: dict) -> str:
    text, where = escape(quote["text"]), escape(quote_source(quote))
    return f'<p class="pw-quote"><q>{text}</q><br><span class="pl-quiet">{where}</span></p>'


def show_checks(pulse: PulseRow) -> None:
    verdict = (
        ui.tag("Every check passed", "success")
        if pulse.passed
        else ui.tag(f"{len(pulse.issues)} checks failed", "danger")
    )
    ui.html(f'<div class="pw-foot"><span>{pulse.word_count} of 250 words</span>{verdict}</div>')
    if pulse.passed:
        ui.quiet("Checked: word count, quotes, numbers, structure and privacy.")
    for issue in pulse.issues:
        streamlit.error(f"{issue['code']}: {issue['message']}")


def smaller_headings(body: str) -> str:
    """The pulse's own headings, two levels down, so the report reads as a document inside the page."""
    return re.sub(r"^(#{1,4}) ", lambda found: "#" * min(len(found.group(1)) + 2, 6) + " ", body, flags=re.M)


def show_numbers(runtime: Runtime, pulse: PulseRow) -> None:
    """Behind the numbers: each theme's counts, with its reviews opened inline; then each quote's source."""
    opened = ui.take(ui.SELECTED_THEME)
    if opened:
        ui.set_open(f"reviews-{opened}", True)
    with ui.panel("pulse-numbers"):
        ui.title("Behind the numbers")
        for theme in pulse.top_themes:
            show_theme_numbers(runtime, pulse, theme)
        if pulse.quotes:
            ui.html('<p class="pl-title" style="margin-top:18px">Where each quote came from</p>')
            ui.html(
                '<ul class="pl-list">'
                + "".join(
                    f'<li><span class="grow">{escape(quote["review_id"])}</span>'
                    f'<span class="pl-quiet">{escape(quote_source(quote))}</span></li>'
                    for quote in pulse.quotes
                )
                + "</ul>"
            )


def quote_source(quote: dict) -> str:
    parts = (f"{quote['rating']}★" if quote.get("rating") else "", STORES.get(quote.get("source"), ""),
             quote.get("month", ""))  # fmt: skip
    return " · ".join(part for part in parts if part)


def show_theme_numbers(runtime: Runtime, pulse: PulseRow, theme: dict) -> None:
    key = f"reviews-{theme['theme_id']}"
    rating = f"{theme['mean_rating']:.1f}★" if theme.get("mean_rating") else "no rating"
    trend = theme.get("trend_pts")
    trend_text = "steady" if trend_word(theme) == "steady" else f"{trend:+d} pts" if trend is not None else ""
    name, button = streamlit.columns([3, 1.4], vertical_alignment="center")
    name.html(
        f'<div class="pl"><span class="pw-name">{escape(theme["name"])}</span><br><span class="pl-quiet">'
        f"{theme['count']} reviews · {theme['share']:.0%} · {rating}"
        + (f" · {escape(trend_text)}" if trend_text else "")
        + "</span></div>"
    )
    label = "Hide reviews" if ui.is_open(key) else "View reviews"
    button.button(label, key=f"view-{key}", on_click=ui.toggle, args=(key,))
    if not ui.is_open(key):
        return
    rows = theme_reviews(runtime.folder, pulse.iso_week, theme["theme_id"])
    start = monday_of(pulse.iso_week)
    if not rows:
        ui.quiet(f"No reviews in {theme['name']} in the week of {start:%-d %b}.")
        return
    ui.quiet(
        f"{len(rows)} of this week's {theme['name']} reviews ({week_dates(start)}), "
        "with names and device details removed before analysis."
    )
    streamlit.dataframe(rows, hide_index=True, height=240)


def show_confusion(runtime: Runtime, pulse: PulseRow) -> None:
    """The week's recurring confusion, and the explainer drafted for it (reviewed in Approvals)."""
    if not pulse.confusion:
        return
    found = link_panel.week_explainers(runtime, pulse.iso_week)
    with ui.panel("pulse-confusion"):
        ui.title("Recurring confusion")
        ui.sub(pulse.confusion["confusion"][:1].upper() + pulse.confusion["confusion"][1:])
        for row in found:
            show_explainer(row)
        if not found:
            ui.quiet("No explainer was drafted for it this week.")
            return
        verb = "Open approved explainer" if found[0]["status"] == "active" else "Review the explainer"
        ui.link(verb, "approvals", "explainers", key="pulse-open-explainer")


def show_explainer(row: dict) -> None:
    ui.html(f'<p class="pl-sub">{escape(row["title"])} {ui.tag(row["status"])}</p>')
    with streamlit.expander("Its bullets and sources"):
        streamlit.markdown("\n".join(f"- {bullet}" for bullet in row["bullets"]))
        ui.quiet("Sources: " + " · ".join(row["source_urls"]))
