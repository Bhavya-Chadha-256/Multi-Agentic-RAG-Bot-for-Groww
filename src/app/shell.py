"""What wraps every page: the sidebar's tour and refresh buttons, the intro banner, the tour panel and the
search results under the header."""

from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Callable
from html import escape
from pathlib import Path

import streamlit

from app import ui
from app.data import app_conn, pipeline_conn
from app.frame import INTROS, TOUR

TOUR_STEP = "tour-step"


def synced_words(checked: float | None, now: float | None = None) -> str:
    """When the data was last fetched, in words: "Synced 2 min ago"."""
    if not checked:
        return "Not synced yet"
    minutes = int(((now or time.time()) - checked) // 60)
    return "Synced just now" if minutes < 1 else f"Synced {minutes} min ago"


def show_sidebar(refresh: Callable[[], None]) -> None:
    """Under the navigation: the tour and the data refresh, with when the data was last fetched."""
    with streamlit.sidebar:
        streamlit.button("Take the tour", key="tour-start", on_click=start_tour, width="stretch")
        streamlit.button("Refresh data", key="refresh-data", on_click=refresh, width="stretch",
                         help="Fetch the latest job results from the data repo.")  # fmt: skip
        ui.quiet(synced_words(streamlit.session_state.get("pipeline_checked")))


def start_tour() -> None:
    move_tour(0)


def move_tour(step: int) -> None:
    """Go to a tour stop, or end the tour past its last stop."""
    if step < 0 or step >= len(TOUR):
        streamlit.session_state.pop(TOUR_STEP, None)
        return
    streamlit.session_state[TOUR_STEP] = step
    page, tab, *_ = TOUR[step]
    ui.go_after(page, tab or None)


def show_tour() -> None:
    """The tour panel above a page: this stop, and Back / Next / End tour."""
    step = streamlit.session_state.get(TOUR_STEP)
    if step is None:
        return
    _, _, name, text = TOUR[step]
    with ui.gate("tour"):
        ui.html(
            f'<p class="pl-quiet">Tour · stop {step + 1} of {len(TOUR)}</p>'
            f'<p class="pl-title">{escape(name)}</p><p class="pl-sub">{escape(text)}</p>'
        )
        back, forward, end, _ = streamlit.columns([1, 1, 1, 4])
        back.button("Back", key="tour-back", on_click=move_tour, args=(step - 1,), disabled=step == 0)
        last = step == len(TOUR) - 1
        forward.button("Finish" if last else "Next", key="tour-next", on_click=move_tour, args=(step + 1,),
                       type="primary")  # fmt: skip
        end.button("End tour", key="tour-end", on_click=move_tour, args=(-1,), type="tertiary")


def dismiss_intro(key: str) -> None:
    streamlit.session_state.setdefault("intros-dismissed", set()).add(key)


def show_intro(page: str, tab: str = "") -> None:
    """The page's one-line explanation, until Dismiss is pressed (for this session)."""
    key = f"{page}:{tab}"
    text = INTROS.get((page, tab))
    if not text or key in streamlit.session_state.get("intros-dismissed", set()):
        return
    left, right = streamlit.columns([8, 1], vertical_alignment="center")
    with left:
        ui.sub(text)
    right.button("Dismiss", key=f"intro-{key}", on_click=dismiss_intro, args=(key,), type="tertiary")


# Search: questions in app.db, themes and sources in pipeline.db. Plain LIKE matches; the text is already
# redacted, so nothing personal can be found or shown.


def find_questions(conn: sqlite3.Connection, words: str, limit: int = 8) -> list[dict]:
    try:
        found = conn.execute(
            "SELECT id, text, week, status FROM questions WHERE tag IS NULL AND text LIKE ? "
            "ORDER BY id DESC LIMIT ?",
            (f"%{words}%", limit),
        ).fetchall()
    except sqlite3.OperationalError:
        return []
    return [{"id": row[0], "text": row[1], "week": row[2], "status": row[3]} for row in found]


def find_themes(conn: sqlite3.Connection | None, words: str, limit: int = 6) -> list[dict]:
    if conn is None:
        return []
    try:
        found = conn.execute(
            "SELECT iso_week, theme_id, name, count FROM theme_weeks WHERE name LIKE ? "
            "ORDER BY iso_week DESC, count DESC LIMIT ?",
            (f"%{words}%", limit),
        ).fetchall()
    except sqlite3.OperationalError:
        return []
    return [{"week": row[0], "theme_id": row[1], "name": row[2], "count": row[3]} for row in found]


def find_sources(conn: sqlite3.Connection | None, words: str, limit: int = 6) -> list[dict]:
    if conn is None:
        return []
    try:
        found = conn.execute(
            "SELECT id, name, publisher, topics FROM sources WHERE name LIKE ? OR publisher LIKE ? "
            "OR topics LIKE ? ORDER BY id LIMIT ?",
            (f"%{words}%", f"%{words}%", f"%{words.replace(' ', '_')}%", limit),
        ).fetchall()
    except sqlite3.OperationalError:
        return []
    return [
        {"id": row[0], "name": row[1], "publisher": row[2], "topics": ", ".join(json.loads(row[3] or "[]"))}
        for row in found
    ]


def search(folder: Path, words: str) -> dict[str, list[dict]]:
    app, pipe = app_conn(folder), pipeline_conn(folder)
    try:
        return {
            "questions": find_questions(app, words),
            "themes": find_themes(pipe, words),
            "sources": find_sources(pipe, words),
        }
    finally:
        app.close()
        if pipe is not None:
            pipe.close()


def clear_search() -> None:
    streamlit.session_state["search"] = ""


def open_result(page: str, tab: str, state: dict) -> None:
    clear_search()
    ui.go_after(page, tab, state)


def results(found: dict[str, list[dict]]) -> list[tuple[str, str, str, tuple]]:
    """Each match as (label, note, button key, where Open goes: page, tab, state)."""
    rows = [
        (
            item["text"][:120],
            f"Question · {item['week']} · {item['status'].replace('_', ' ')}",
            f"search-q-{item['id']}",
            ("questions", "all", {ui.SELECTED_QUESTION: item["id"]}),
        )
        for item in found["questions"]
    ]
    rows += [
        (
            item["name"],
            f"Theme · {item['week']} · {item['count']} reviews",
            f"search-t-{item['week']}-{item['theme_id']}",
            ("pulse", "week", {ui.SELECTED_WEEK: item["week"], ui.SELECTED_THEME: item["theme_id"]}),
        )
        for item in found["themes"]
    ]
    rows += [
        (
            item["name"],
            f"Source · {item['publisher']} · {item['topics']}",
            f"search-s-{item['id']}",
            ("behind", "sources", {ui.SELECTED_SOURCE: item["id"]}),
        )
        for item in found["sources"]
    ]
    return rows  # fmt: skip


def show_search(folder: Path, words: str) -> None:
    """Results for what was typed in the header, each with an Open button that goes to it."""
    if len(words) < 2:
        return
    rows = results(search(folder, words))
    with ui.panel("search"):
        top, close = streamlit.columns([6, 1], vertical_alignment="center")
        top.html(f'<p class="pl-title">{len(rows)} results for "{escape(words)}"</p>')
        close.button("Close", key="search-close", on_click=clear_search, type="tertiary")
        if not rows:
            ui.quiet("Nothing matched. Try a fund, a topic such as exit load, or a theme such as charges.")
        for label, note, key, (page, tab, state) in rows:
            text, button = streamlit.columns([6, 1], vertical_alignment="center")
            text.html(
                f'<div class="pl"><b>{escape(label)}</b> <span class="pl-quiet">{escape(note)}</span></div>'
            )
            button.button("Open", key=key, on_click=open_result, args=(page, tab, state))
