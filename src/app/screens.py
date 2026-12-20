"""The nine screens. In Phase 0 each shows its empty state; Overview also checks storage."""

from __future__ import annotations

from collections.abc import Callable

import streamlit

from app.frame import SCREENS, Screen, badge
from app.runtime import Runtime, heartbeat_count, write_heartbeat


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


def make_screen(screen: Screen, runtime: Runtime) -> Callable[[], None]:
    def show() -> None:
        streamlit.title(screen.title)
        streamlit.info(screen.empty)
        if screen.path == "overview":
            show_storage_check(runtime)

    show.__name__ = f"show_{screen.path}"
    return show


def build_navigation(runtime: Runtime) -> dict[str, list]:
    """Group the nine screens for the sidebar."""
    groups: dict[str, list] = {}
    for screen in SCREENS:
        page = streamlit.Page(
            make_screen(screen, runtime),
            title=screen.title,
            url_path=screen.path,
            default=screen.path == "overview",
        )
        groups.setdefault(screen.group, []).append(page)
    return groups
