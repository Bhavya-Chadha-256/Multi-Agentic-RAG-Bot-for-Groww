"""The five pages; Weekly and Trust hold their parts as tabs."""

from __future__ import annotations

from collections.abc import Callable

import streamlit

from app import (
    approvals_page,
    cost_page,
    evals_page,
    explainers_page,
    overview_page,
    pulse_page,
    queue_page,
    sources_page,
    trends_page,
)
from app.frame import SCREENS, TRUST_TABS, WEEKLY_TABS, Screen, as_tab, badge
from app.runtime import Runtime, heartbeat_count, write_heartbeat

Secret = Callable[[str], str | None]


def show_storage_check(runtime: Runtime) -> None:
    """Prove that a write survives a restart: write a row, restart the app, count again."""
    with streamlit.expander("Storage check"):
        streamlit.write(f"Test rows stored in app.db: {heartbeat_count(runtime)}")
        state = "pending" if runtime.unsynced else "approved"
        label = "not saved to the data repo yet" if runtime.unsynced else "saved"
        streamlit.markdown(badge(state).replace(state, label))
        if streamlit.button("Write a test row"):
            write_heartbeat(runtime, "storage check")
            streamlit.rerun()


def show_budget_warning(runtime: Runtime) -> None:
    """At 80% of a model's daily requests, warn; nothing is blocked (EdgeCase LLM-04)."""
    for item in cost_page.usage_now(runtime.folder):
        if item.level == "full":
            streamlit.error(
                f"{item.model}: today's {item.request_limit} requests are used. New questions wait."
            )
        elif item.level == "warning":
            streamlit.warning(f"{item.model}: {item.requests} of {item.request_limit} requests used today.")


def show_weekly(runtime: Runtime, secret: Secret) -> None:
    """The week in three tabs: the report, the explainers written about it, and how themes are trending."""
    streamlit.title("Weekly")
    report, explainers, trends = streamlit.tabs(list(WEEKLY_TABS))
    with as_tab():
        with report:
            pulse_page.show(runtime, secret)
        with explainers:
            explainers_page.show(runtime, secret)
        with trends:
            trends_page.show(runtime)


def show_trust(runtime: Runtime) -> None:
    """The evidence in three tabs: how well the bot works, the documents it may use, and today's AI use."""
    streamlit.title("Trust")
    evals, sources, use = streamlit.tabs(list(TRUST_TABS))
    with as_tab():
        with evals:
            evals_page.show(runtime)
        with sources:
            sources_page.show(runtime)
        with use:
            cost_page.show(runtime)


def make_screen(screen: Screen, runtime: Runtime, secret: Secret) -> Callable[[], None]:
    def show() -> None:
        if screen.path == "overview":
            show_budget_warning(runtime)
            overview_page.show(runtime)
            show_storage_check(runtime)
        elif screen.path == "queue":
            queue_page.show(runtime)
        elif screen.path == "approvals":
            approvals_page.show(runtime, runtime.gateway_factory)
        elif screen.path == "weekly":
            show_weekly(runtime, secret)
        elif screen.path == "trust":
            show_trust(runtime)
        else:
            streamlit.title(screen.title)
            streamlit.info(screen.empty)

    show.__name__ = f"show_{screen.path}"
    return show


def build_navigation(
    runtime: Runtime, secret: Secret, pending: int = 0, needs_you: int = 0
) -> dict[str, list]:
    """The five pages. Questions and Approvals carry the count of what is waiting for a person."""
    counts = {"approvals": pending, "queue": needs_you}
    pages = []
    for screen in SCREENS:
        waiting = counts.get(screen.path, 0)
        pages.append(
            streamlit.Page(
                make_screen(screen, runtime, secret),
                title=f"{screen.title} ({waiting})" if waiting else screen.title,
                url_path=screen.path,
                default=screen.path == "overview",
            )
        )
    return {"": pages}
