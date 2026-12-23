"""The frame every screen shares: navigation groups, header strip and status badges."""

from __future__ import annotations

import contextlib
import contextvars
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from html import escape

import streamlit

from pulse.timeutil import format_range, iso_week_label, today_in_tz

TIMEZONE = "Asia/Kolkata"

BADGE_COLOURS = {
    "approved": "green",
    "active": "green",
    "pass": "green",
    "pending": "orange",
    "flagged": "orange",
    "needs review": "orange",
    "rejected": "red",
    "failed": "red",
    "superseded": "gray",
    "retired": "gray",
}


@dataclass(frozen=True)
class Screen:
    group: str
    title: str
    path: str
    empty: str


SCREENS = (  # nine pages in four groups; the app restored this division on 2026-12-23
    Screen(
        "", "Overview", "overview", "Nothing to show yet. Counts appear once questions and reviews arrive."
    ),
    Screen("Daily work", "Question queue", "queue", "No questions yet. Ask one above or upload a CSV."),
    Screen(
        "Daily work",
        "Approvals",
        "approvals",
        "Nothing is waiting. An item appears when a report is approved.",
    ),
    Screen("Weekly", "Weekly pulse", "pulse", "No report yet. The weekly job writes one every Monday."),
    Screen("Weekly", "Trends", "trends", "No comparison yet. Pick two or three periods and compare them."),
    Screen(
        "Weekly",
        "Explainers",
        "explainers",
        "No explainers yet. The weekly job drafts one for the main confusion.",
    ),
    Screen(
        "Trust",
        "Sources",
        "sources",
        "The source index has not been built yet. The documents appear once it is.",
    ),
    Screen("Trust", "Evals", "evals", "No test has been run yet. Each run adds a section here."),
    Screen("Trust", "Runs and cost", "runs", "No jobs have run yet. Each scheduled job adds a row here."),
)
IN_TAB: contextvars.ContextVar[bool] = contextvars.ContextVar("in_tab", default=False)


def page_title(text: str) -> None:
    """A page's title, left out when the page is shown inside a tab that already names it."""
    if not IN_TAB.get():
        streamlit.title(text)


@contextlib.contextmanager
def as_tab() -> Iterator[None]:
    token = IN_TAB.set(True)
    try:
        yield
    finally:
        IN_TAB.reset(token)


RUN_WORDS = {  # the weekly job's states, in the words of the person reading the header
    "VALIDATED": "ready for approval",
    "VALIDATION_FAILED": "failed its checks",
    "CLASSIFIED": "reviews labelled",
    "INGESTED": "reviews collected",
    "FAILED": "failed",
    "INSUFFICIENT_DATA": "too few reviews",
}


def run_words(status: str) -> str:
    return RUN_WORDS.get(status, status)


def badge(status: str) -> str:
    """Return a status as coloured Markdown, the same on every screen."""
    colour = BADGE_COLOURS.get(status.lower(), "gray")
    return f":{colour}[●] {status}"


def current_week(now: datetime | None = None) -> tuple[str, str]:
    """Return this ISO week's label and its Monday-to-Sunday range, in IST."""
    today: date = today_in_tz(TIMEZONE, now or datetime.now(UTC))
    monday = today - timedelta(days=today.weekday())
    return iso_week_label(today), format_range(monday, monday + timedelta(days=6))


HEADER_STYLE = """<style>
.hs { display: flex; flex-wrap: wrap; gap: 0.6rem 2.2rem; align-items: baseline; color: #1B2233;
  padding: 0.2rem 0 0.6rem; border-bottom: 1px solid #E3E6EE; margin-bottom: 0.4rem; }
.hs div { min-width: 9rem; }
.hs span { display: block; color: #5B6478; font-size: 0.82rem; }
.hs b { font-size: 1.15rem; font-weight: 600; }
.hs small { color: #5B6478; font-size: 0.82rem; margin-left: 0.3rem; }
.hs .bar { height: 4px; background: #E3E6EE; border-radius: 2px; margin-top: 0.3rem; width: 9rem; }
.hs .bar i { display: block; height: 4px; background: #2F47C2; border-radius: 2px; }
</style>"""


def show_header(  # craftsman-ignore: WARN-PY001
    notes: list[str],
    *,
    unsynced: bool,
    pending: int = 0,
    last_run: str = "none yet",
    usage: tuple[int, int] | None = None,
) -> None:
    """One slim line: the week, what waits for approval, today's AI use, and the latest report's state."""
    week, dates = current_week()
    used, limit = usage or (0, 0)
    share = min(used / limit, 1.0) if limit else 0.0
    bar = f'<div class="bar"><i style="width:{share:.0%}"></i></div>'
    ai = f"<b>{used} of {limit}</b>{bar}" if limit else "<b>none yet</b>"
    streamlit.html(
        f'{HEADER_STYLE}<div class="hs">'
        f"<div><span>This week</span><b>{escape(week)}</b><small>{escape(dates)}</small></div>"
        f"<div><span>Waiting for approval</span><b>{pending}</b></div>"
        f"<div><span>AI requests today (main model)</span>{ai}</div>"
        f"<div><span>Weekly report</span><b>{escape(run_words(last_run))}</b></div></div>"
    )
    for note in notes:
        streamlit.warning(note)
    if unsynced:
        streamlit.warning(
            "Some changes are not saved to the data repo yet. Approving external actions is blocked."
        )
