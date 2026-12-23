"""Approvals > Actions: every write to Google waits here (ProblemStatement "3. Approvals"; task 1.13).

Each pending action shows its sealed payload: the exact text and where it goes. Approve opens a one-sentence
confirmation (ProblemStatement: "Approve opens a confirmation that restates the action in one sentence"),
and only then runs that one action (rule 2). Finished actions keep their history, links and Retry.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from html import escape
from zoneinfo import ZoneInfo

import streamlit

from app import ui
from app.data import app_conn
from app.runtime import Runtime
from approvals.executor import NotSynced, run_action
from approvals.model import DecisionRefused, decide_action, list_actions, resolve_unknown
from store.pusher import WRITE_LOCK

WAITING = ("pending", "approved", "running", "unknown")
FINISHED = ("done", "failed", "rejected", "superseded")
FLASH = "approvals"
RECENT = 3  # finished actions shown under the pending ones
IST = ZoneInfo("Asia/Kolkata")
GMAIL_DRAFTS = "https://mail.google.com/mail/#drafts"
NO_MCP = "The MCP server is not set up: add MCP_AUTH_TOKEN to the app's secrets."
STATE_TAGS = {  # stored status -> (word, tone)
    "pending": ("Waiting for you", "warning"),
    "approved": ("Running", "info"),
    "running": ("Running", "info"),
    "unknown": ("Outcome unknown", "danger"),
    "done": ("Done", "success"),
    "failed": ("Failed", "danger"),
    "rejected": ("Rejected", "neutral"),
    "superseded": ("Superseded", "neutral"),
}
STYLE = """<style>
.ap-meta { color: rgba(245,243,239,0.6); font-size: 14px; margin: 2px 0 10px; }
.ap-seal { color: rgba(245,243,239,0.72); font-size: 14px; margin: 10px 0 4px; }
.ap-where { font-size: 14px; color: rgba(245,243,239,0.72); margin: 0 0 6px; }
.ap-where code { color: #C9C6FF; background: #18181B; padding: 1px 5px; border-radius: 6px; }
</style>"""


def short_time(stamp: str | None) -> str:
    """A stored UTC time as "21 Dec, 22:47 IST"; empty when there is none."""
    if not stamp:
        return ""
    try:
        moment = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return stamp[:16]
    return moment.astimezone(IST).strftime("%-d %b, %H:%M IST")


def week_of(action: dict) -> str:
    """The ISO week a pulse action is about ("2026-W51"), from its item id."""
    item = str(action["item_id"])
    return item[:8] if action["item_type"] == "pulse" and item[4:6] == "-W" else ""


def plain_title(action: dict) -> str:
    """The action in plain words: "Add the W51 pulse to the Groww review pulse doc"."""
    target, week = action["target"], week_of(action)
    what = f"the {week[-3:]} pulse" if week else f"the {action['item_type']}"
    if action["kind"] == "append_doc":
        return f"Add {what} to the {target.get('doc_title', 'Google')} doc"
    if action["kind"] == "create_draft":
        return f"Create a Gmail draft of {what}"
    return action["title"]


def target_name(action: dict) -> str:
    return "Google Docs" if action["kind"] == "append_doc" else "Gmail"


def where_text(action: dict) -> str:
    """Where the payload goes, as HTML: the tool and the exact Doc or recipient."""
    target = action["target"]
    tool = f"<code>{escape(target['tool'])}</code>"
    if action["kind"] == "append_doc":
        doc_id = f"<code>{escape(target['doc_id'])}</code>"
        return f"{tool} appends to the Doc “{escape(target['doc_title'])}” (ID {doc_id})"
    return f"{tool} drafts to {escape(target['recipient'])}, subject “{escape(target['subject'])}”"


def written_text(action: dict) -> str:
    payload = action["payload"]
    return payload.get("body") or payload.get("text") or ""


def state_tag(status: str) -> str:
    word, tone = STATE_TAGS.get(status, (status, None))
    return ui.tag(word, tone)


def show(runtime: Runtime, gateway_factory: Callable | None) -> None:
    streamlit.html(STYLE)
    conn = app_conn(runtime.folder)
    try:
        waiting, finished = list_actions(conn, WAITING), list_actions(conn, FINISHED)
    finally:
        conn.close()
    ui.sub("Nothing leaves this app until you approve that exact action.")
    ui.show_flash(FLASH)
    view = ui.tabs(
        "approvals-view", [("pending", f"Pending {len(waiting)}"), ("done", f"Done {len(finished)}")]
    )
    if view == "done":
        show_history(runtime, gateway_factory, finished)
        return
    if not waiting:
        with ui.panel("no-actions"):
            ui.title("No actions are waiting.", "One appears here when a pulse or explainer is approved.")
    if waiting and gateway_factory is None:
        streamlit.warning(NO_MCP)
    for number, action in enumerate(waiting):
        show_waiting(runtime, gateway_factory, action, first=number == 0)
    if finished:
        show_history(runtime, gateway_factory, finished[:RECENT], more=len(finished) - RECENT)


def show_waiting(  # craftsman-ignore: WARN-PY001
    runtime: Runtime, gateway_factory: Callable | None, action: dict, *, first: bool
) -> None:
    """One pending action, sealed: what it is, where it goes, the exact text, and Reject / Approve."""
    text = written_text(action)
    with ui.gate(f"action-{action['id']}"):
        ui.html(
            f'<p class="pl-title">{escape(plain_title(action))}</p>'
            f'<p class="ap-meta">Created {escape(short_time(action["created_at"]))} · '
            f"{target_name(action)} · from {escape(action['item_type'])} {escape(str(action['item_id']))}</p>"
            f"{state_tag(action['status'])}"
            '<p class="ap-seal">This content can\'t change after approval</p>'
            f'<p class="pl-title" style="font-size:18px">Sealed payload</p>'
            f'<p class="ap-where">{where_text(action)} · {len(text.split())} words</p>'
        )
        streamlit.text_area(
            "Exact text",
            text,
            height=200,
            disabled=True,
            key=f"text-{action['id']}",
            label_visibility="collapsed",
        )
        if action["status"] == "unknown":
            show_unknown(runtime, action)
            return
        if action["status"] != "pending":
            ui.quiet("Running…")
            return
        ui.quiet("Runs once. Approving this approves nothing else.")
        show_decision(runtime, gateway_factory, action, first=first)


def show_decision(  # craftsman-ignore: WARN-PY001
    runtime: Runtime, gateway_factory: Callable | None, action: dict, *, first: bool
) -> None:
    """Reject / Approve; Approve first restates the action, then "Yes, do it" runs it."""
    confirming = streamlit.session_state.get("confirm") == action["id"]
    if confirming:
        streamlit.warning(
            f"This will {plain_title(action)[0].lower()}{plain_title(action)[1:]} once, with the text above. "
            "It cannot be taken back from here."
        )
        yes, cancel, _ = streamlit.columns([1, 1, 4])
        if yes.button("Yes, do it", key=f"confirm-{action['id']}", type="primary"):
            streamlit.session_state.pop("confirm", None)
            approve_and_run(runtime, gateway_factory, action["id"])
        cancel.button("Cancel", key=f"cancel-{action['id']}", on_click=streamlit.session_state.pop,
                      args=("confirm", None))  # fmt: skip
        return
    reject, approve, _ = streamlit.columns([1, 1, 4])
    if reject.button("Reject", key=f"reject-{action['id']}"):
        change(
            runtime,
            lambda conn: decide_action(conn, action["id"], approve=False),
            "Rejected. Nothing was sent.",
        )
    if approve.button("Approve", key=f"approve-{action['id']}", type="primary" if first else "secondary"):
        streamlit.session_state["confirm"] = action["id"]
        streamlit.rerun()


def show_unknown(runtime: Runtime, action: dict) -> None:
    streamlit.warning(
        "Outcome unknown: the call timed out, so the write may have happened. Check the Doc or "
        "the Gmail drafts folder, then say what you found."
    )
    happened, missing, _ = streamlit.columns([1, 1, 3])
    if happened.button("It happened", key=f"happened-{action['id']}"):
        change(runtime, lambda conn: resolve_unknown(conn, action["id"], happened=True), "Marked as done.")
    if missing.button("It did not happen", key=f"missing-{action['id']}"):
        change(
            runtime,
            lambda conn: resolve_unknown(conn, action["id"], happened=False),
            "Released for retry: it is in Done with a Retry button.",
        )


def open_link(action: dict) -> tuple[str, str] | None:
    """The label and URL to open a finished action's result, only when it is stored."""
    result = action["result"] or {}
    if action["status"] != "done":
        return None
    if result.get("url"):
        return ("Open doc" if action["kind"] == "append_doc" else "Open"), result["url"]
    if action["kind"] == "create_draft" and result.get("resource_id"):
        return "Open draft", GMAIL_DRAFTS
    return None


def history_words(action: dict) -> str:
    """What happened, in words: "Added to Google Doc" or "Gmail draft failed"."""
    done = {"append_doc": "Added to Google Doc", "create_draft": "Gmail draft created"}
    failed = {"append_doc": "Google Doc append failed", "create_draft": "Gmail draft failed"}
    if action["status"] == "done":
        return done.get(action["kind"], action["title"])
    if action["status"] == "failed":
        return failed.get(action["kind"], action["title"])
    return plain_title(action)


def show_history(
    runtime: Runtime, gateway_factory: Callable | None, finished: list[dict], more: int = 0
) -> None:
    """Done: recent history, each row with its result link, or its reason and Retry."""
    with ui.panel("history"):
        ui.title("Done", "Recent history")
        if not finished:
            ui.quiet("Nothing has run yet.")
        for action in finished:
            show_history_row(runtime, gateway_factory, action)
        if more > 0:
            streamlit.button(
                f"Show all {more + len(finished)}",
                key="history-all",
                type="tertiary",
                on_click=ui.go_after,
                args=("approvals", "actions", {ui.tab_key("approvals-view"): "done"}),
            )


def show_history_row(runtime: Runtime, gateway_factory: Callable | None, action: dict) -> None:
    text, button = streamlit.columns([5, 1], vertical_alignment="center")
    when = short_time(action["ran_at"] or action["created_at"])
    reason = f" · {escape(action['error'])}" if action["status"] == "failed" and action["error"] else ""
    text.html(
        f'<div class="pl">{state_tag(action["status"])} <b>{escape(history_words(action))}</b> '
        f'<span class="pl-quiet">{escape(when)}{reason}</span><br>'
        f'<span class="pl-quiet">{escape(plain_title(action))}</span></div>'
    )
    found = open_link(action)
    if found:
        button.link_button(found[0], found[1])
    if action["status"] == "failed" and button.button("Retry", key=f"retry-{action['id']}"):
        execute(runtime, gateway_factory, action["id"])


def change(runtime: Runtime, update: Callable, message: str) -> None:
    with WRITE_LOCK:
        conn = app_conn(runtime.folder)
        try:
            update(conn)
        except DecisionRefused as error:
            streamlit.error(str(error))
            return
        finally:
            conn.close()
    if runtime.pusher:
        runtime.pusher.request(urgent=True)
    ui.flash(FLASH, message)
    streamlit.rerun()


def approve_and_run(runtime: Runtime, gateway_factory: Callable | None, action_id: int) -> None:
    """Approving an action runs that one action, and nothing else (rule 2)."""
    if gateway_factory is None:
        streamlit.error(NO_MCP)
        return
    if runtime.unsynced:
        streamlit.error("Some changes are not saved to the data repo yet. Try again in a few seconds.")
        return
    with WRITE_LOCK:
        conn = app_conn(runtime.folder)
        try:
            decide_action(conn, action_id, approve=True)
        except DecisionRefused as error:
            streamlit.error(str(error))
            return
        finally:
            conn.close()
    execute(runtime, gateway_factory, action_id)


def outcome_message(runtime: Runtime, action_id: int) -> tuple[str, str]:
    """What the run did, for the flash message: done, failed with its reason, or unknown."""
    conn = app_conn(runtime.folder)
    try:
        row = conn.execute("SELECT status, error, title FROM actions WHERE id = ?", (action_id,)).fetchone()
    finally:
        conn.close()
    status, error, title = row or ("unknown", None, "The action")
    if status == "done":
        return f"Done: {title}.", "success"
    if status == "failed":
        return f"Failed: {error or 'the call failed'}. Retry it from Done.", "danger"
    return "The outcome is unknown. Check Google, then say what you found.", "warning"


def run_once(runtime: Runtime, gateway_factory: Callable, action_id: int) -> None:
    """Run one approved action through MCP under the write lock (raises NotSynced while unsaved)."""
    with WRITE_LOCK:
        conn = app_conn(runtime.folder)
        try:
            run_action(conn, action_id, gateway_factory, unsynced=runtime.unsynced)
        finally:
            conn.close()


def execute(runtime: Runtime, gateway_factory: Callable | None, action_id: int) -> None:
    if gateway_factory is None:
        streamlit.error(NO_MCP)
        return
    try:
        with streamlit.spinner("Calling the MCP server. The first call after it sleeps can take a minute."):
            run_once(runtime, gateway_factory, action_id)
    except NotSynced as error:
        streamlit.error(str(error))
        return
    if runtime.pusher:
        runtime.pusher.request(urgent=True)
    ui.flash(FLASH, *outcome_message(runtime, action_id))
    streamlit.rerun()
