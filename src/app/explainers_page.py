"""Explainers screen (ProblemStatement "6. Explainers"; tasks 4.5, 4.6; EdgeCase EXP-04 to EXP-06).

Each explainer shows its state, reuse count and last use. Approving a draft makes it active (retiring an
older one on the same topic and fund) and creates one pending Doc append, which needs its own approval on
the Approvals screen. An active explainer whose source changed shows as "needs review" until approved again.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable

import streamlit

from agents.runtime import embed_query
from app.data import app_conn, delivery_target, pipeline_conn
from app.frame import badge, page_title
from app.queue_page import RuntimeStore
from app.runtime import Runtime
from approvals.explainers import ExplainerForApproval, approve_explainer
from approvals.model import DecisionRefused
from link import explainers

Secret = Callable[[str], str | None]
STATE_WORDS = {
    "draft": "pending",
    "active": "approved",
    "needs_review": "pending",
    "rejected": "rejected",
    "retired": "superseded",
}


def copy_new_drafts(runtime: Runtime) -> int:
    """On load: copy the weekly job's new explainer drafts into app.db (task 4.5; EXP-11)."""
    pipeline = pipeline_conn(runtime.folder)
    if pipeline is None:
        return 0
    try:
        has_drafts = pipeline.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE name = 'explainer_drafts'"
        ).fetchone()[0]
        if not has_drafts:
            return 0
        drafts = {row[0] for row in pipeline.execute("SELECT id FROM explainer_drafts")}
        store = RuntimeStore(runtime)
        have = store.read(lambda conn: {row[0] for row in conn.execute("SELECT draft_id FROM explainers")})
        if not drafts - have:
            return 0  # nothing new: no write, so no push
        return store.write(lambda conn: explainers.copy_new_drafts(conn, pipeline, embed_query))
    finally:
        pipeline.close()


def source_hashes(runtime: Runtime) -> dict[int, str]:
    conn = pipeline_conn(runtime.folder)
    if conn is None:
        return {}
    try:
        return dict(conn.execute("SELECT id, COALESCE(content_hash, '') FROM sources").fetchall())
    finally:
        conn.close()


def show(runtime: Runtime, secret: Secret) -> None:
    page_title("Explainers")
    hashes = source_hashes(runtime)
    conn = app_conn(runtime.folder)
    try:
        found = explainers.list_explainers(conn, hashes)
    finally:
        conn.close()
    if not found:
        streamlit.info("No explainers yet. The weekly job drafts one for the most repeated confusion.")
        return
    table = [
        {
            "#": row["id"],
            "Title": row["title"],
            "Topic": row["topic"].replace("_", " "),
            "Fund": row["fund"].replace("hdfc_", "").replace("_", " "),
            "State": row["shown_status"].replace("_", " "),
            "Reused": row["reuse_count"],
            "Last used": (row["last_used"] or "")[:10],
            "From": row["origin"],
        }
        for row in found
    ]
    event = streamlit.dataframe(table, hide_index=True, on_select="rerun", selection_mode="single-row")
    chosen = event.selection.rows if event and event.selection else []
    row = found[chosen[0]] if chosen else found[0]
    show_detail(runtime, secret, row, hashes)


def show_detail(runtime: Runtime, secret: Secret, row: dict, hashes: dict[int, str]) -> None:
    status = row["shown_status"]
    streamlit.markdown(
        f"**{row['title']}** · {badge(STATE_WORDS.get(status, status))} {status.replace('_', ' ')}"
    )
    with streamlit.container(border=True):
        streamlit.markdown("\n".join(f"- {bullet}" for bullet in row["bullets"]))
        streamlit.markdown("Sources: " + " · ".join(f"[{url}]({url})" for url in row["source_urls"]))
    if status == "needs_review":
        streamlit.warning("A source this explainer cites has changed. It is not used until approved again.")
    approve, reject = streamlit.columns(2)
    if status == "draft" and approve.button("Approve", type="primary", key=f"approve-x-{row['id']}"):
        target = delivery_target(secret)
        if target is None:
            streamlit.error("Set DOC_ID in the app's secrets first: approval creates the Doc append action.")
            return
        change(runtime, lambda conn: approve_content(conn, row, target))
    if status == "needs_review" and approve.button("Approve again", key=f"reapprove-x-{row['id']}"):
        change(runtime, lambda conn: explainers.reapprove(conn, row["id"], hashes))
    if status == "draft" and reject.button("Reject", key=f"reject-x-{row['id']}"):
        change(runtime, lambda conn: explainers.reject(conn, row["id"]))


def approve_content(conn: sqlite3.Connection, row: dict, target: object) -> None:
    explainers.activate(conn, row["id"])
    approve_explainer(conn, ExplainerForApproval(row["id"], row["title"], explainers.doc_text(row)), target)


def change(runtime: Runtime, update: Callable[[sqlite3.Connection], object]) -> None:
    try:
        RuntimeStore(runtime).write(update)
    except (DecisionRefused, ValueError) as error:
        streamlit.error(str(error))
        return
    if runtime.pusher:
        runtime.pusher.request(urgent=True)
    streamlit.rerun()
