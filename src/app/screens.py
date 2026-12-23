"""The nine screens in four groups, each dispatched to its page module."""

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
from app.frame import SCREENS, Screen, badge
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


PAGES = {  # page path -> what it shows
    "queue": lambda runtime, secret: queue_page.show(runtime),
    "approvals": lambda runtime, secret: approvals_page.show(runtime, runtime.gateway_factory),
    "pulse": lambda runtime, secret: pulse_page.show(runtime, secret),
    "trends": lambda runtime, secret: trends_page.show(runtime),
    "explainers": lambda runtime, secret: explainers_page.show(runtime, secret),
    "sources": lambda runtime, secret: sources_page.show(runtime),
    "evals": lambda runtime, secret: evals_page.show(runtime),
    "runs": lambda runtime, secret: cost_page.show(runtime),
}


def make_screen(screen: Screen, runtime: Runtime, secret: Secret) -> Callable[[], None]:
    def show() -> None:
        if screen.path == "overview":
            show_budget_warning(runtime)
            overview_page.show(runtime)
            show_storage_check(runtime)
        elif screen.path in PAGES:
            PAGES[screen.path](runtime, secret)
        else:
            streamlit.title(screen.title)
            streamlit.info(screen.empty)

    show.__name__ = f"show_{screen.path}"
    return show


def build_navigation(  # craftsman-ignore: WARN-PY001
    runtime: Runtime, secret: Secret, pending: int = 0, needs_you: int = 0
) -> dict[str, list]:
    """Group the nine screens for the sidebar. Question queue and Approvals carry what waits for a person."""
    counts = {"approvals": pending, "queue": needs_you}
    groups: dict[str, list] = {}
    for screen in SCREENS:
        waiting = counts.get(screen.path, 0)
        page = streamlit.Page(
            make_screen(screen, runtime, secret),
            title=f"{screen.title} ({waiting})" if waiting else screen.title,
            url_path=screen.path,
            default=screen.path == "overview",
        )
        groups.setdefault(screen.group, []).append(page)
    return groups
