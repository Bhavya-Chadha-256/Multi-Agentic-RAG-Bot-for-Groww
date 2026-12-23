"""The frame every screen shares: navigation groups, header strip and status badges."""

from __future__ import annotations

import contextlib
import contextvars
from collections.abc import Callable, Iterator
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
    title: str
    path: str
    empty: str
    tabs: tuple[tuple[str, str], ...] = ()  # (key, label); the first is the default


SCREENS = (  # five pages, as in the Pulse design (2026-12-23); the old nine screens are their tabs
    Screen("Overview", "overview", "Nothing to show yet. Counts appear once questions and reviews arrive."),
    Screen(
        "Questions",
        "questions",
        "No questions yet. Ask one above or upload a CSV.",
        (("needs", "Needs you"), ("all", "All questions")),
    ),
    Screen(
        "Weekly pulse",
        "pulse",
        "No report yet. The weekly job writes one every Monday.",
        (("week", "This week"), ("trends", "Trends")),
    ),
    Screen(
        "Approvals",
        "approvals",
        "Nothing is waiting. An item appears when a report or explainer is approved.",
        (("actions", "Actions"), ("explainers", "Explainers")),
    ),
    Screen(
        "Behind the scenes",
        "behind",
        "Nothing has run yet. Sources, tests, costs and job health appear once they do.",
        (
            ("sources", "Sources"),
            ("evals", "Evaluations"),
            ("runs", "Runs and cost"),
            ("health", "Errors and health"),
        ),
    ),
)
INTROS = {  # the one-line banner under the header, per page and tab, until dismissed
    (
        "overview",
        "",
    ): "Pulse has two jobs: support reviews AI-drafted answers to investor questions, and product "
    "reads the weekly pulse built from Play Store reviews. Every number and tag below opens its items.",
    ("questions", "needs"): "Ask or review investor questions on the left, and see how Router, Researcher, "
    "Checker and Safety produced each draft on the right.",
    (
        "questions",
        "all",
    ): "Filter every investor question by category, topic, fund or how often it was asked. "
    "Pick a row to see how its reply was made, or switch to the map to see what repeats.",
    (
        "pulse",
        "week",
    ): "Every Monday, Pulse turns the week's Play Store reviews into a one-page brief. Questions "
    "asked 5 or more times on the desk show on the right, so an explainer can be drafted and reused.",
    ("pulse", "trends"): "Compare complaint themes across weeks or months. The AI tags each theme as solved, "
    "improving or bringing new bugs, and ties changes to the launches in your change log.",
    (
        "approvals",
        "actions",
    ): "Every write to Google, a Gmail draft or a Google Doc append, stops here first. "
    "The content is sealed before you approve, so nothing can change after you sign off.",
    (
        "approvals",
        "explainers",
    ): "Explainers turn a week's main confusion into a short, verified answer. Once "
    "approved and live, the drafter uses them first, before searching the source documents.",
    ("behind", "sources"): "Every answer cites one of these indexed documents. A daily freshness check flags "
    "changed or broken sources before they reach investors.",
    (
        "behind",
        "evals",
    ): "25 checks run against 360 test questions. 90 hidden questions are held back for one "
    "final test, so the bot cannot be tuned to them.",
    ("behind", "runs"): "Daily AI request limits reset at 05:30 IST (midnight UTC). Each answer logs a "
    "stage-by-stage receipt, so you can see where time and tokens go.",
    ("behind", "health"): "Failed jobs, broken source links and storage sync checks appear here in one quiet "
    "log, so nothing fails silently.",
}
TOUR = (  # "Take the tour": one stop per page
    (
        "overview",
        "",
        "Overview",
        "What needs a person today: drafts to review, actions to approve, and this "
        "week's report. Every number opens its items.",
    ),
    (
        "questions",
        "needs",
        "Questions",
        "Ask a question or upload a CSV. Each draft shows how the three agents "
        "made it. Approve, edit or reject it; account questions you answer yourself.",
    ),
    (
        "pulse",
        "week",
        "Weekly pulse",
        "Monday's one-page brief from Play Store reviews: top themes, quotes and "
        "action ideas, with questions asked 5 or more times. Trends compares weeks.",
    ),
    (
        "approvals",
        "actions",
        "Approvals",
        "Nothing reaches Google Docs or Gmail until you approve that exact, "
        "sealed action. Explainers are approved here too.",
    ),
    (
        "behind",
        "sources",
        "Behind the scenes",
        "The proof that it works: the official sources, the 25 checks and "
        "their scores, AI use and cost, and job health.",
    ),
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


def week_words(now: datetime | None = None) -> str:
    """This week as the header says it: "Week 52 · 21–27 Dec", or "Week 1 · 29 Dec – 4 Jan"."""
    today: date = today_in_tz(TIMEZONE, now or datetime.now(UTC))
    monday = today - timedelta(days=today.weekday())
    sunday = monday + timedelta(days=6)
    week = iso_week_label(today)
    if monday.month == sunday.month:
        dates = f"{monday.day}–{sunday.day} {sunday:%b}"
    else:
        dates = f"{monday.day} {monday:%b} – {sunday.day} {sunday:%b}"
    return f"Week {int(week[-2:])} · {dates}"


def show_header(  # craftsman-ignore: WARN-PY001
    notes: list[str],
    *,
    unsynced: bool,
    pending: int = 0,
    last_run: str = "none yet",
    usage: tuple[int, int] | None = None,
    save: Callable[[], None] | None = None,
) -> str:
    """The search field and one quiet line: the week, what waits for approval, today's AI requests and the
    latest report. Returns what was typed in the search field."""
    used, limit = usage or (0, 0)
    ai = f"{used} of {limit}" if limit else "none yet"
    search_col, line_col = streamlit.columns([1, 2.2], vertical_alignment="center")
    query = search_col.text_input(
        "Search", placeholder="Search questions, themes, sources", key="search", label_visibility="collapsed"
    )
    line_col.html(
        '<div class="pl-head">'
        f"<div>{escape(week_words())}</div>"
        f"<div>Waiting for approval<b>{pending}</b></div>"
        f"<div>AI requests today<b>{escape(ai)}</b></div>"
        f"<div>Last report<b>{escape(run_words(last_run))}</b></div></div>"
    )
    for note in notes:
        streamlit.warning(note)
    if unsynced:
        left, right = streamlit.columns([5, 1], vertical_alignment="center")
        left.warning("Some changes aren't saved yet. Sending to Google is paused until they are.")
        if save is not None:
            right.button("Save changes", key="save-changes-header", on_click=save)
    return query.strip()
