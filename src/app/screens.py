"""The five pages of the Pulse design. Each draws its intro banner, title and pill tabs, then only the chosen
tab's view, which lives in its own page module."""

from __future__ import annotations

from collections.abc import Callable

import streamlit

from app import (
    approvals_page,
    cost_page,
    evals_page,
    explainers_page,
    health_page,
    overview_page,
    pulse_page,
    queue_page,
    shell,
    sources_page,
    trends_page,
    ui,
)
from app.frame import SCREENS, Screen, as_tab
from app.runtime import Runtime

Secret = Callable[[str], str | None]

VIEWS: dict[tuple[str, str], Callable[[Runtime, Secret], None]] = {  # (page, tab) -> its view
    ("overview", ""): lambda runtime, secret: overview_page.show(runtime),
    ("questions", "needs"): lambda runtime, secret: queue_page.show_needs_you(runtime),
    ("questions", "all"): lambda runtime, secret: queue_page.show_all(runtime),
    ("pulse", "week"): lambda runtime, secret: pulse_page.show(runtime, secret),
    ("pulse", "trends"): lambda runtime, secret: trends_page.show(runtime),
    ("approvals", "actions"): lambda runtime, secret: approvals_page.show(runtime, runtime.gateway_factory),
    ("approvals", "explainers"): lambda runtime, secret: explainers_page.show(runtime, secret),
    ("behind", "sources"): lambda runtime, secret: sources_page.show(runtime),
    ("behind", "evals"): lambda runtime, secret: evals_page.show(runtime),
    ("behind", "runs"): lambda runtime, secret: cost_page.show(runtime),
    ("behind", "health"): lambda runtime, secret: health_page.show(runtime),
}
SUBTITLES = {"behind": "The proof that it works: sources, quality checks and costs."}


def show_budget_warning(runtime: Runtime) -> None:  # craftsman-ignore: NEST001
    """At 80% of a model's daily requests, warn; nothing is blocked (EdgeCase LLM-04)."""
    for item in cost_page.usage_now(runtime.folder):
        if item.level == "full":
            streamlit.error(
                f"{item.model}: today's {item.request_limit} requests are used. New questions wait."
            )
        elif item.level == "warning":
            streamlit.warning(f"{item.model}: {item.requests} of {item.request_limit} requests used today.")


def tab_labels(screen: Screen, counts: dict[str, int]) -> list[tuple[str, str]]:
    """The page's tabs, with a count on the ones that hold work for a person ("Needs you 7")."""
    return [
        (key, f"{label} {counts[f'{screen.path}:{key}']}" if f"{screen.path}:{key}" in counts else label)
        for key, label in screen.tabs
    ]


def make_screen(
    screen: Screen, runtime: Runtime, secret: Secret, counts: dict[str, int]
) -> Callable[[], None]:
    def show() -> None:
        options = tab_labels(screen, counts)
        tab = ui.current_tab(screen.path, options) if options else ""
        shell.show_tour()
        shell.show_intro(screen.path, tab)
        if screen.path == "overview":
            show_budget_warning(runtime)
        else:
            streamlit.title(screen.title, anchor=False)
            if screen.path in SUBTITLES:
                ui.sub(SUBTITLES[screen.path])
        if options:
            tab = ui.tabs(screen.path, options)
        view = VIEWS.get((screen.path, tab))
        if view is None:
            streamlit.info(screen.empty)
            return
        with as_tab():  # the page modules' own titles are left out; the shell drew this one
            view(runtime, secret)

    show.__name__ = f"show_{screen.path}"
    return show


def build_navigation(  # craftsman-ignore: WARN-PY001
    runtime: Runtime, secret: Secret, pending: int = 0, needs_you: int = 0
) -> list:
    """The five pages for the sidebar. Questions and Approvals carry what waits for a person."""
    counts = {"questions:needs": needs_you}
    titles = {"questions": f"Questions  {needs_you}", "approvals": f"Approvals  {pending}"}
    pages = []
    for screen in SCREENS:
        page = streamlit.Page(
            make_screen(screen, runtime, secret, counts),
            title=titles.get(screen.path, screen.title),
            url_path=screen.path,
            default=screen.path == "overview",
        )
        ui.PAGES[screen.path] = page
        pages.append(page)
    return pages
