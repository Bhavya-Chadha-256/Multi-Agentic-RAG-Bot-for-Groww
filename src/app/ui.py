"""The design system every screen shares (docs/design/pulse-design-system.md): tokens, styled parts and the
helpers that move between pages and tabs. Screens build with these instead of their own CSS."""

from __future__ import annotations

from collections.abc import Iterable
from html import escape
from pathlib import Path
from typing import Any

import streamlit

# Session keys other pages read when a link opens them on one item (search, Overview, drill-downs).
SELECTED_QUESTION = "open-question"  # a question id, opened in Questions > All questions
SELECTED_SOURCE = "open-source"  # a source id, opened in Behind the scenes > Sources
SELECTED_WEEK = "open-week"  # an ISO week, opened in Weekly pulse > This week
SELECTED_THEME = "open-theme"  # a theme id, its reviews opened in Weekly pulse > This week
QUESTION_FILTER = "open-question-filter"  # a dict of queue.Filters fields for All questions

TONES = {  # status tags: colour always paired with a word
    "success": ("#5AD08A", "rgba(90,208,138,0.12)"),
    "warning": ("#FFD48A", "rgba(255,212,138,0.12)"),
    "info": ("#C9C6FF", "rgba(201,198,255,0.12)"),
    "danger": ("#FF8A8A", "rgba(255,138,138,0.12)"),
    "neutral": ("#F5F3EF", "#232327"),
    "purple": ("#FFFFFF", "#453DD3"),
}
STATUS_TONE = {  # every status word the app shows, in one place
    "approved": "success", "active": "success", "live": "success", "done": "success", "pass": "success",
    "passed": "success", "checked": "success", "ok": "success", "healthy": "success", "holding": "success",
    "meets target": "success", "solved": "success", "improving": "success", "edited": "info",
    "pending": "warning", "waiting": "warning", "needs review": "warning", "needs you": "warning",
    "flagged": "warning", "changed": "warning", "partial": "warning", "below target": "warning",
    "draft": "info", "not solved": "warning", "new issue": "warning", "solved, new bugs": "warning",
    "rejected": "danger", "failed": "danger", "fail": "danger", "error": "danger",
    "retired": "neutral", "superseded": "neutral", "not run": "neutral", "not tested": "neutral",
}  # fmt: skip

CSS = Path(__file__).with_name("pulse.css")


def inject_css() -> None:
    """The global styles, once per run, before anything else is drawn."""
    streamlit.html(f"<style>{CSS.read_text(encoding='utf-8')}</style>")


def tone_of(word: str) -> str:
    return STATUS_TONE.get(word.lower().strip(), "neutral")


def tag(word: str, tone: str | None = None) -> str:
    """A status tag as HTML: a word on a tinted chip, never colour alone."""
    colour, background = TONES[tone or tone_of(word)]
    return f'<span class="pl-tag" style="color:{colour};background:{background}">{escape(word)}</span>'


def html(markup: str) -> None:
    streamlit.html(f'<div class="pl">{markup}</div>')


def sub(text: str) -> None:
    """Supporting copy, at 72%."""
    html(f'<p class="pl-sub">{escape(text)}</p>')


def quiet(text: str) -> None:
    """The quietest caption, at 60%."""
    html(f'<p class="pl-quiet">{escape(text)}</p>')


def title(text: str, note: str | None = None) -> None:
    """A card title, with an optional line of supporting copy under it."""
    note_html = f'<p class="pl-sub">{escape(note)}</p>' if note else ""
    html(f'<p class="pl-title">{escape(text)}</p>{note_html}')


def panel(key: str) -> Any:
    """A panel (22px radius, inset hairline); key must be unique on the page."""
    return streamlit.container(key=f"panel-{key}")


def card(key: str) -> Any:
    """An inner card (12px radius)."""
    return streamlit.container(key=f"card-{key}")


def gate(key: str) -> Any:
    """The one panel that is the screen's most important step: outlined in brand purple."""
    return streamlit.container(key=f"gate-{key}")


def bar(share: float) -> str:
    return f'<div class="pl-bar"><i style="width:{max(0.0, min(share, 1.0)):.0%}"></i></div>'


def table(headers: Iterable[str], rows: Iterable[Iterable[str]]) -> str:
    """An HTML table; cells are HTML, so escape text before passing it."""
    head = "".join(f"<th>{escape(cell)}</th>" for cell in headers)
    body = "".join("<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for row in rows)
    return f'<table class="pl-table"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'


def is_open(key: str) -> bool:
    return bool(streamlit.session_state.get(f"open-{key}"))


def set_open(key: str, value: bool) -> None:
    streamlit.session_state[f"open-{key}"] = value


def toggle(key: str) -> None:
    set_open(key, not is_open(key))


def stat(key: str, value: int | str, label: str, help: str | None = None) -> bool:  # noqa: A002  # craftsman-ignore: WARN-PY001
    """A big number that opens its items inline: returns whether its drill-down is open."""
    streamlit.button(f"**{value}** {label}", key=f"stat-{key}", on_click=toggle, args=(key,), help=help,
                     width="stretch")  # fmt: skip
    return is_open(key)


def close_button(key: str) -> None:
    """The Close button under an open drill-down."""
    streamlit.button("Close", key=f"close-{key}", on_click=set_open, args=(key, False), type="tertiary")


def flash(key: str, text: str, tone: str = "success") -> None:
    """Keep a result message on screen until its Dismiss is pressed."""
    streamlit.session_state[f"flash-{key}"] = (text, tone)


def show_flash(key: str) -> None:
    """Show the message saved under key, with a Dismiss button that clears it."""
    saved = streamlit.session_state.get(f"flash-{key}")
    if not saved:
        return
    text, tone = saved
    left, right = streamlit.columns([6, 1], vertical_alignment="center")
    with left:
        {"success": streamlit.success, "warning": streamlit.warning, "danger": streamlit.error}.get(
            tone, streamlit.info
        )(text)
    right.button("Dismiss", key=f"dismiss-flash-{key}", on_click=streamlit.session_state.pop,
                 args=(f"flash-{key}", None))  # fmt: skip


# Pages and tabs. frame.build_navigation fills PAGES with the StreamlitPage objects, by path.
PAGES: dict[str, Any] = {}


def tab_key(page: str) -> str:
    return f"tabs-{page}"


def current_tab(page: str, options: list[tuple[str, str]]) -> str:
    """The tab a page will show, read before its tab control is drawn (the intro banner needs it)."""
    chosen = streamlit.session_state.get(tab_key(page))
    keys = [key for key, _ in options]
    return chosen if chosen in keys else keys[0]


def tabs(page: str, options: list[tuple[str, str]]) -> str:
    """Pill tabs under a page title. Only the chosen tab is drawn, so others cost nothing."""
    labels = dict(options)
    current = current_tab(page, options)
    streamlit.session_state[tab_key(page)] = current
    chosen = streamlit.segmented_control(
        "Section", list(labels), format_func=labels.get, key=tab_key(page), required=True,
        label_visibility="collapsed",
    )  # fmt: skip
    return chosen or current


def go(page: str, tab: str | None = None, **state: Any) -> None:
    """Open a page (and one of its tabs), carrying state such as the item to open. Call it from a button."""
    if tab:
        streamlit.session_state[tab_key(page)] = tab
    for key, value in state.items():
        streamlit.session_state[key] = value
    target = PAGES.get(page)
    if target is not None:
        streamlit.switch_page(target)
    else:
        streamlit.rerun()


def go_after(page: str, tab: str | None = None, state: dict | None = None) -> None:
    """The callback form of go: set the tab and state now, switch pages at the top of the next run."""
    if tab:
        streamlit.session_state[tab_key(page)] = tab
    for key, value in (state or {}).items():
        streamlit.session_state[key] = value
    streamlit.session_state["go-to"] = page


def follow(current: str) -> None:
    """Switch to the page a callback asked for, if it is not this one. Called before a page draws."""
    page = streamlit.session_state.pop("go-to", None)
    if page and page != current and page in PAGES:
        streamlit.switch_page(PAGES[page])


def link(  # craftsman-ignore: WARN-PY001
    label: str, page: str, tab: str | None = None, key: str | None = None, **state: Any
) -> None:
    """A text link (tertiary button) that opens a page or tab."""
    if streamlit.button(label, key=key or f"link-{page}-{tab}-{label}", type="tertiary"):
        go(page, tab, **state)


def take(key: str) -> Any:
    """Read and clear a one-time value another page left (search result, deep link)."""
    return streamlit.session_state.pop(key, None)


def peek(key: str) -> Any:
    return streamlit.session_state.get(key)
