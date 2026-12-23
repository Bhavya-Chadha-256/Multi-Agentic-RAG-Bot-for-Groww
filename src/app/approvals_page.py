"""Approvals screen: external actions only (ProblemStatement "3. Approvals"; task 1.13)."""

from __future__ import annotations

from collections.abc import Callable

import streamlit

from app.data import app_conn
from app.frame import badge, page_title
from app.runtime import Runtime
from approvals.executor import NotSynced, run_action
from approvals.model import DecisionRefused, decide_action, list_actions, resolve_unknown
from store.pusher import WRITE_LOCK

WAITING = ("pending", "approved", "running", "unknown")
FINISHED = ("done", "failed", "rejected", "superseded")


def show(runtime: Runtime, gateway_factory: Callable | None) -> None:
    page_title("Approvals")
    conn = app_conn(runtime.folder)
    waiting, finished = list_actions(conn, WAITING), list_actions(conn, FINISHED)
    conn.close()
    pending_tab, done_tab = streamlit.tabs([f"Pending ({len(waiting)})", f"Done ({len(finished)})"])
    with pending_tab:
        if not waiting:
            streamlit.info("No actions are waiting. One appears here when a pulse or explainer is approved.")
        for action in waiting:
            show_waiting(runtime, gateway_factory, action)
    with done_tab:
        if not finished:
            streamlit.info("Nothing has run yet.")
        for action in finished:
            show_finished(runtime, gateway_factory, action)


def where_text(action: dict) -> str:
    target = action["target"]
    if action["kind"] == "append_doc":
        return f"`{target['tool']}` into the Doc “{target['doc_title']}” (ID `{target['doc_id']}`)"
    return f"`{target['tool']}` to {target['recipient']}, subject “{target['subject']}”"


def written_text(action: dict) -> str:
    payload = action["payload"]
    return payload.get("body") or payload.get("text") or ""


def show_card(action: dict) -> None:
    streamlit.markdown(f"**{action['title']}** · {badge(action['status'])}")
    streamlit.markdown(f"Where: {where_text(action)}")
    text = written_text(action)
    streamlit.caption(
        f"What will be written ({len(text.split())} words), created by {action['item_type']} "
        f"`{action['item_id']}` at {action['created_at'].replace('T', ' ')[:16]} UTC:"
    )
    streamlit.text_area(
        "Exact text",
        text,
        height=200,
        disabled=True,
        key=f"text-{action['id']}",
        label_visibility="collapsed",
    )


def show_waiting(runtime: Runtime, gateway_factory: Callable | None, action: dict) -> None:
    with streamlit.container(border=True):
        show_card(action)
        if action["status"] == "unknown":
            show_unknown(runtime, action)
            return
        if action["status"] != "pending":
            streamlit.caption("Running…")
            return
        confirming = streamlit.session_state.get("confirm") == action["id"]
        columns = streamlit.columns(2)
        if not confirming and columns[0].button("Approve", key=f"approve-{action['id']}", type="primary"):
            streamlit.session_state["confirm"] = action["id"]
            streamlit.rerun()
        if columns[1].button("Reject", key=f"reject-{action['id']}"):
            change(runtime, lambda conn: decide_action(conn, action["id"], approve=False))
        if confirming:
            streamlit.warning(
                f"This will {action['title'].lower()} once, with the text above. "
                "It cannot be taken back from here."
            )
            if streamlit.button("Yes, do it", key=f"confirm-{action['id']}", type="primary"):
                streamlit.session_state.pop("confirm", None)
                approve_and_run(runtime, gateway_factory, action["id"])


def show_unknown(runtime: Runtime, action: dict) -> None:
    streamlit.warning(
        "Outcome unknown: the call timed out, so the write may have happened. Check the Doc or "
        "the Gmail drafts folder, then say what you found."
    )
    columns = streamlit.columns(2)
    if columns[0].button("It happened", key=f"happened-{action['id']}"):
        change(runtime, lambda conn: resolve_unknown(conn, action["id"], happened=True))
    if columns[1].button("It did not happen", key=f"missing-{action['id']}"):
        change(runtime, lambda conn: resolve_unknown(conn, action["id"], happened=False))


def show_finished(runtime: Runtime, gateway_factory: Callable | None, action: dict) -> None:
    with streamlit.container(border=True):
        streamlit.markdown(f"**{action['title']}** · {badge(action['status'])}")
        result = action["result"] or {}
        if result.get("url"):
            streamlit.markdown(f"[Open the Doc]({result['url']})")
        elif result.get("resource_id"):
            streamlit.caption(f"Result ID: {result['resource_id']}")
        if action["status"] == "failed":
            streamlit.error(action["error"] or "The call failed.")
            if streamlit.button("Retry", key=f"retry-{action['id']}"):
                execute(runtime, gateway_factory, action["id"])


def change(runtime: Runtime, update: Callable) -> None:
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
    streamlit.rerun()


def approve_and_run(runtime: Runtime, gateway_factory: Callable | None, action_id: int) -> None:
    """Approving an action runs that one action, and nothing else (rule 2)."""
    if gateway_factory is None:
        streamlit.error("The MCP server is not set up: add MCP_AUTH_TOKEN to the app's secrets.")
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


def execute(runtime: Runtime, gateway_factory: Callable | None, action_id: int) -> None:
    if gateway_factory is None:
        streamlit.error("The MCP server is not set up: add MCP_AUTH_TOKEN to the app's secrets.")
        return
    with streamlit.spinner("Calling the MCP server. The first call after it sleeps can take a minute."):
        try:
            with WRITE_LOCK:
                conn = app_conn(runtime.folder)
                try:
                    run_action(conn, action_id, gateway_factory, unsynced=runtime.unsynced)
                finally:
                    conn.close()
        except NotSynced as error:
            streamlit.error(str(error))
            return
    if runtime.pusher:
        runtime.pusher.request(urgent=True)
    streamlit.rerun()
