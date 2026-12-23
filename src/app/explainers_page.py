"""Approvals > Explainers (ProblemStatement "6. Explainers"; tasks 4.5, 4.6; EdgeCase EXP-04 to EXP-06).

One card per explainer: its place on the path Draft, Waiting, Live, Needs review, Retired; its bullets and
sources; and its reuse count. Approving a waiting draft makes it live (retiring an older one on the same topic
and fund) and creates one pending Doc append, which needs its own approval under Actions. A live explainer
whose source changed shows as "needs review" until approved again. Retire stops future reuse.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime
from html import escape
from urllib.parse import urlparse

import streamlit

from agents.runtime import embed_query
from app import ui
from app.data import app_conn, delivery_target, pipeline_conn
from app.queue_page import RuntimeStore
from app.runtime import Runtime
from approvals.explainers import ExplainerForApproval, approve_explainer
from approvals.model import DecisionRefused
from link import explainers

Secret = Callable[[str], str | None]
FLASH = "explainers"
STEPS = ("Draft", "Waiting", "Live", "Needs review", "Retired")
STATES = {  # stored (shown) status -> (word, tone, step on the path)
    "draft": ("Waiting", "warning", "Waiting"),  # a weekly draft arrives ready for a person's approval
    "active": ("Live", "success", "Live"),
    "needs_review": ("Needs review", "warning", "Needs review"),
    "retired": ("Retired", "neutral", "Retired"),
    "rejected": ("Rejected", "danger", ""),  # off the path: no step is marked
}
ORDER = {"draft": 0, "needs_review": 1, "active": 2, "retired": 3, "rejected": 4}
STYLE = """<style>
.ex-steps { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; margin: 10px 0 14px; }
.ex-step { padding: 3px 10px; border-radius: 9999px; font-size: 12.5px; color: rgba(245,243,239,0.6);
  box-shadow: inset 0 0 0 1px rgba(255,255,255,0.08); }
.ex-step.is-past { color: rgba(245,243,239,0.72); }
.ex-step.is-now { background: #453DD3; color: #FFFFFF; box-shadow: none; font-weight: 600; }
.ex-arrow { color: rgba(245,243,239,0.35); font-size: 12px; }
.ex-bullets { margin: 0 0 10px 1.1rem; padding: 0; }
.ex-bullets li { margin: 0 0 6px; }
.ex-meta { color: rgba(245,243,239,0.6); font-size: 14px; margin: 0 0 4px; }
.ex-sources a { color: #A9A4FF; text-decoration: none; margin-right: 14px; }
</style>"""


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
    streamlit.html(STYLE)
    hashes = source_hashes(runtime)
    conn = app_conn(runtime.folder)
    try:
        found = explainers.list_explainers(conn, hashes)
    finally:
        conn.close()
    ui.sub("Live explainers are used first when answering related questions.")
    ui.show_flash(FLASH)
    if not found:
        with ui.panel("no-explainers"):
            ui.title("No explainers yet.", "The weekly job drafts one for the most repeated confusion.")
        return
    found.sort(key=lambda row: (ORDER.get(row["shown_status"], 9), -row["id"]))
    current = [row for row in found if row["shown_status"] not in ("retired", "rejected")]
    past = [row for row in found if row["shown_status"] in ("retired", "rejected")]
    for number, row in enumerate(current):
        show_card(runtime, secret, row, hashes, first=number == 0)
    if past:
        with streamlit.expander(f"Retired and rejected ({len(past)})"):
            for row in past:
                show_card(runtime, secret, row, hashes, first=False)


def stepper(status: str) -> str:
    """The path Draft → Waiting → Live → Needs review → Retired, with this explainer's step marked."""
    now = STATES.get(status, (status, None, ""))[2]
    reached = STEPS.index(now) if now in STEPS else -1
    parts = []
    for number, step in enumerate(STEPS):
        css = "is-now" if step == now else ("is-past" if number < reached else "")
        parts.append(f'<span class="ex-step {css}">{escape(step)}</span>')
    return '<div class="ex-steps">' + '<span class="ex-arrow">→</span>'.join(parts) + "</div>"


def source_links(urls: list[str]) -> str:
    links = "".join(
        f'<a href="{escape(url)}" target="_blank">{escape(urlparse(url).netloc.removeprefix("www."))}</a>'
        for url in urls
    )
    return f'<p class="ex-meta">Sources</p><p class="ex-sources">{links}</p>'


def fund_name(fund: str) -> str:
    """ "hdfc_small_cap" as "HDFC Small Cap"; no fund ("none") as nothing."""
    if fund in ("", "none"):
        return ""
    words = fund.replace("_", " ").split()
    return " ".join("HDFC" if word == "hdfc" else word.capitalize() for word in words)


def reuse_words(row: dict) -> str:
    count = row.get("reuse_count") or 0
    last = f" · last used {row['last_used'][:10]}" if row.get("last_used") else ""
    return f"{count} answer{'s' if count != 1 else ''} reused this{last}"


def show_card(  # craftsman-ignore: WARN-PY001
    runtime: Runtime, secret: Secret, row: dict, hashes: dict[int, str], *, first: bool
) -> None:
    """One explainer: title, state tag, its step on the path, bullets, sources and what you can do."""
    status = row["shown_status"]
    word, tone, _ = STATES.get(status, (status, None, ""))
    container = ui.gate if status == "draft" and first else ui.panel
    with container(f"explainer-{row['id']}"):
        meta = " · ".join(
            part for part in (row["topic"].replace("_", " ").capitalize(), fund_name(row["fund"])) if part
        )
        meta += f" · {row['iso_week']} · from the {row['origin']} job" if row["origin"] == "weekly" else ""
        reuse = (
            f'<p class="ex-meta">{escape(reuse_words(row))}</p>'
            if status in ("active", "needs_review")
            else ""
        )
        bullets = "".join(f"<li>{escape(bullet)}</li>" for bullet in row["bullets"])
        ui.html(
            f'<p class="pl-title">{escape(row["title"])}</p><p class="ex-meta">{escape(meta)}</p>'
            f"{ui.tag(word, tone)}{stepper(status)}{reuse}"
            f'<ul class="ex-bullets">{bullets}</ul>{source_links(row["source_urls"])}'
        )
        show_buttons(runtime, secret, row, hashes, first=first)


def show_buttons(  # craftsman-ignore: WARN-PY001
    runtime: Runtime, secret: Secret, row: dict, hashes: dict[int, str], *, first: bool
) -> None:
    status, key = row["shown_status"], row["id"]
    if status == "draft":
        reject, approve, _ = streamlit.columns([1, 1, 4])
        if reject.button("Reject", key=f"reject-x-{key}"):
            change(runtime, lambda conn: explainers.reject(conn, key), "Rejected. It will not be used.")
        if approve.button("Approve", key=f"approve-x-{key}", type="primary" if first else "secondary"):
            target = delivery_target(secret)
            if target is None:
                streamlit.error(
                    "Set DOC_ID in the app's secrets first: approval creates the Doc append action."
                )
                return
            change(
                runtime,
                lambda conn: approve_content(conn, row, target),
                "Approved: it is live now. Its Google Doc append waits for your approval under Actions.",
            )
        return
    if status == "needs_review":
        streamlit.warning("A source this explainer cites has changed. It is not used until approved again.")
        if streamlit.button("Approve again", key=f"reapprove-x-{key}"):
            change(
                runtime, lambda conn: explainers.reapprove(conn, key, hashes), "Approved again: it is live."
            )
    if status in ("active", "needs_review"):
        streamlit.button(
            "Retire",
            key=f"retire-x-{key}",
            on_click=retire_now,
            args=(runtime, key),
        )
        ui.quiet(
            "Retiring stops future answers from reusing this explainer. "
            "Existing approved replies stay unchanged."
        )


def retire(conn: sqlite3.Connection, explainer_id: int) -> None:
    """Stop a live explainer being reused; answers already approved keep their text."""
    changed = conn.execute(
        "UPDATE explainers SET status = 'retired', decided_at = ? WHERE id = ? AND status = 'active'",
        (datetime.now(UTC).isoformat(timespec="seconds"), explainer_id),
    ).rowcount
    if not changed:
        raise ValueError("Only a live explainer can be retired.")


def retire_now(runtime: Runtime, explainer_id: int) -> None:
    try:
        RuntimeStore(runtime).write(lambda conn: retire(conn, explainer_id))
    except ValueError as error:
        ui.flash(FLASH, str(error), "danger")
        return
    if runtime.pusher:
        runtime.pusher.request(urgent=True)
    ui.flash(FLASH, "Retired. Future answers will not reuse it.")


def approve_content(conn: sqlite3.Connection, row: dict, target: object) -> None:
    explainers.activate(conn, row["id"])
    approve_explainer(conn, ExplainerForApproval(row["id"], row["title"], explainers.doc_text(row)), target)


def change(runtime: Runtime, update: Callable[[sqlite3.Connection], object], message: str) -> None:
    try:
        RuntimeStore(runtime).write(update)
    except (DecisionRefused, ValueError) as error:
        streamlit.error(str(error))
        return
    if runtime.pusher:
        runtime.pusher.request(urgent=True)
    ui.flash(FLASH, message)
    streamlit.rerun()
