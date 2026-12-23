"""Weekly pulse screen (ProblemStatement "4. Weekly pulse"; Implementation task 1.12)."""

from __future__ import annotations

import re
from collections.abc import Callable

import streamlit

from app import link_panel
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
from app.frame import badge, page_title
from app.runtime import Runtime
from approvals.model import (
    DecisionRefused,
    PulseForApproval,
    approve_pulse,
    content_status,
    reject_item,
    supersede_older_pulses,
)
from store.pusher import WRITE_LOCK

Secret = Callable[[str], str | None]


def show(runtime: Runtime, secret: Secret) -> None:
    page_title("Weekly pulse")
    conn = pipeline_conn(runtime.folder)
    weeks = pulse_weeks(conn) if conn else []
    if not weeks:
        streamlit.info("No pulse yet. The weekly job writes one every Monday.")
        show_generate(secret, None)
        return
    week = streamlit.selectbox("Week", weeks, index=0)
    pulse = latest_pulse(conn, week)
    conn.close()
    with WRITE_LOCK:
        app = app_conn(runtime.folder)
        if supersede_older_pulses(app, week, pulse.id) and runtime.pusher:
            runtime.pusher.request(urgent=True)
        state = content_status(app, "pulse", pulse.id)
        app.close()
    show_top_bar(runtime, secret, pulse, state)
    left, right = streamlit.columns([3, 2])
    with left:
        show_pulse(pulse)
    with right:
        show_numbers(runtime, pulse)
    link_panel.show(runtime, week)


def show_top_bar(runtime: Runtime, secret: Secret, pulse: PulseRow, state: str) -> None:
    streamlit.markdown(f"{badge(state)} · created {pulse.created_at.replace('T', ' ')[:16]} UTC")
    columns = streamlit.columns(3)
    target = delivery_target(secret)
    can_decide = state == "pending" and pulse.passed
    if columns[0].button("Approve pulse", type="primary", disabled=not can_decide or target is None):
        decide(
            runtime,
            lambda conn: approve_pulse(
                conn,
                PulseForApproval(pulse.id, pulse.iso_week, pulse.title, pulse.body, pulse.passed),
                target,
            ),
        )
    if columns[1].button("Reject", disabled=not can_decide):
        decide(runtime, lambda conn: reject_item(conn, "pulse", pulse.id))
    with columns[2]:
        show_generate(secret, pulse.iso_week)
    if target is None:
        streamlit.warning("Set DOC_ID in the app's secrets before a pulse can be approved.")
    if not pulse.passed:
        streamlit.error("This pulse failed validation, so it cannot be approved.")


def decide(runtime: Runtime, change: Callable) -> None:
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
    streamlit.rerun()


def show_generate(secret: Secret, week: str | None) -> None:
    repo, token = secret("CODE_REPO"), secret("DATA_REPO_TOKEN")
    if streamlit.button(
        "Generate",
        disabled=not (repo and token),
        help="Reruns the weekly job for this week on GitHub Actions.",
    ):
        try:
            start_workflow(repo, token, "weekly.yml", {"week": week} if week else {})
        except Exception as error:  # noqa: BLE001 - shown to the user; nothing else changes (JOB-05)
            streamlit.error(f"GitHub did not start the weekly job: {type(error).__name__}.")
        else:
            streamlit.success("The weekly job has started. Its pulse appears here when it finishes.")


def smaller_headings(body: str) -> str:
    """The pulse's own headings, two levels down, so the report reads as a document inside the page."""
    return re.sub(r"^(#{1,4}) ", lambda found: "#" * min(len(found.group(1)) + 2, 6) + " ", body, flags=re.M)


def show_pulse(pulse: PulseRow) -> None:
    with streamlit.container(border=True):
        streamlit.markdown(smaller_headings(pulse.body))
    streamlit.caption(f"{pulse.word_count} words of 250")
    if pulse.passed:
        streamlit.markdown(":green[✓] Every check passed: word count, quotes, numbers, structure, privacy.")
    for issue in pulse.issues:
        streamlit.markdown(f":red[✗] {issue['code']}: {issue['message']}")


def show_numbers(runtime: Runtime, pulse: PulseRow) -> None:
    streamlit.subheader("Behind the numbers")
    for theme in pulse.top_themes:
        rating = f"{theme['mean_rating']:.1f}★" if theme.get("mean_rating") else "no rating"
        trend = theme.get("trend_pts")
        trend_text = "" if trend is None else f", {trend:+d} pts this week"
        streamlit.markdown(
            f"**{theme['name']}**: {theme['count']} reviews, {theme['share']:.0%} share, {rating}{trend_text}"
        )
        with streamlit.expander("View reviews"):
            rows = theme_reviews(runtime.folder, pulse.iso_week, theme["theme_id"])
            if rows:
                streamlit.dataframe(rows, hide_index=True)
            else:
                streamlit.caption("No reviews for this theme in the week.")
    if pulse.quotes:
        streamlit.subheader("Where each quote came from")
        for quote in pulse.quotes:
            streamlit.markdown(
                f"> {quote['text']}\n\nReview `{quote['review_id']}`, {quote['rating']}★, {quote['month']}"
            )
    if pulse.confusion:
        streamlit.caption(
            f"Recurring confusion this week: {pulse.confusion['confusion']} ({pulse.confusion['topic']})."
        )
