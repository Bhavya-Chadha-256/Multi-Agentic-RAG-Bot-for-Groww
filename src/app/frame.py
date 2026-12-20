"""The frame every screen shares: navigation groups, header strip and status badges."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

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


SCREENS = (
    Screen(
        "",
        "Overview",
        "overview",
        "Nothing to show yet. Cards appear here once questions and reviews arrive.",
    ),
    Screen("Daily work", "Question queue", "queue", "No questions yet. Ask one above or load the test set."),
    Screen(
        "Daily work",
        "Approvals",
        "approvals",
        "No actions are waiting. One appears here when a pulse or explainer is approved.",
    ),
    Screen("Weekly", "Weekly pulse", "pulse", "No pulse yet. The weekly job writes one every Monday."),
    Screen("Weekly", "Trends", "trends", "No comparison yet. Pick two or three periods and compare them."),
    Screen(
        "Weekly",
        "Explainers",
        "explainers",
        "No explainers yet. The weekly job drafts one for the most repeated confusion.",
    ),
    Screen(
        "Trust",
        "Sources",
        "sources",
        "The source index has not been built yet. The official documents are listed here once it is.",
    ),
    Screen("Trust", "Evals", "evals", "No eval has been run yet. Each run adds a row here."),
    Screen("Trust", "Runs and cost", "runs", "No jobs have run yet. Each scheduled job adds a row here."),
)


def badge(status: str) -> str:
    """Return a status as coloured Markdown, the same on every screen."""
    colour = BADGE_COLOURS.get(status.lower(), "gray")
    return f":{colour}[●] {status}"


def current_week(now: datetime | None = None) -> tuple[str, str]:
    """Return this ISO week's label and its Monday-to-Sunday range, in IST."""
    today: date = today_in_tz(TIMEZONE, now or datetime.now(UTC))
    monday = today - timedelta(days=today.weekday())
    return iso_week_label(today), format_range(monday, monday + timedelta(days=6))


def show_header(  # craftsman-ignore: WARN-PY001
    notes: list[str],
    *,
    unsynced: bool,
    pending: int = 0,
    last_run: str = "none yet",
    usage: tuple[int, int] | None = None,
) -> None:
    week, dates = current_week()
    columns = streamlit.columns(4)
    columns[0].metric("This week", week)
    columns[0].caption(dates)
    columns[1].metric("Pending approvals", pending)
    if usage:
        used, limit = usage
        columns[2].metric("Groq calls today (gpt-oss-120b)", f"{used} of {limit}")
        columns[2].progress(min(used / limit, 1.0) if limit else 0.0)
    else:
        columns[2].metric("Groq calls today", "none yet")
    columns[3].metric("Last weekly run", last_run)
    for note in notes:
        streamlit.warning(note)
    if unsynced:
        streamlit.warning(
            "Some changes are not saved to the data repo yet. Approving external actions is blocked."
        )
    streamlit.divider()
