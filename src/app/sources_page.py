"""Behind the scenes > Sources (ProblemStatement "7. Sources"; Implementation task 2.9).

Three headline facts, every source as a tile grouped by publisher, the indexed-sources table, and an aside
for the chosen source: its passages, what cites it, passages left out of search and wrong-fact edits.
"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import UTC, datetime, timedelta
from html import escape
from pathlib import Path

import streamlit

from agents.queue import cited_by
from agents.style import wrong_fact_edits
from app import ui
from app.cost_page import when
from app.data import app_conn, has_table, pipeline_conn
from app.frame import page_title
from app.runtime import Runtime
from rag.retriever import ChunkIndex, flagged_chunks

STATUS_WORDS = {
    "ok": "Checked",
    "manual": "Downloaded by hand",
    "missing": "Not downloaded yet",
    "check_failed": "Failed",
    "changed": "Changed",
    "noisy": "Noisy: changes every day",
}
STATUS_TONES = {"ok": "success", "manual": "info", "missing": "warning", "check_failed": "danger",
                "changed": "warning", "noisy": "warning"}  # fmt: skip
PUBLISHERS = {"Groww Help": "Groww", "AMFI (Mutual Funds Sahi Hai)": "AMFI"}  # one tile group per publisher
STALE_DAYS = 7  # EdgeCase SRC-09
MOST_CITED = 5
CHOSEN = "behind-source"  # the source shown in the aside
PASSAGES_SHOWN = 12


@streamlit.cache_resource(max_entries=2)
def chunk_index(path: str, modified: float) -> ChunkIndex:
    """All chunk vectors in one matrix, rebuilt only when pipeline.db changes (task 2.7)."""
    del modified  # part of the cache key
    conn = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True, check_same_thread=False)
    try:
        return ChunkIndex.from_db(conn)
    finally:
        conn.close()


def loaded_index(folder: Path) -> ChunkIndex | None:
    path = folder / "pipeline.db"
    if not path.exists():
        return None
    return chunk_index(str(path), path.stat().st_mtime)


@streamlit.cache_resource(max_entries=2)
def left_out(path: str, modified: float) -> list[tuple[str, str]]:
    """Chunks left out of retrieval (INJ-05), scanned once per pipeline.db version."""
    del modified
    conn = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True, check_same_thread=False)
    try:
        return flagged_chunks(conn)
    finally:
        conn.close()


def flagged_in(folder: Path) -> list[tuple[str, str]]:
    path = folder / "pipeline.db"
    return left_out(str(path), path.stat().st_mtime) if path.exists() else []


def source_rows(conn: sqlite3.Connection, cited: dict[int, int] | None = None) -> list[dict]:
    rows = conn.execute(
        "SELECT id, name, publisher, type, fund, domain, url, last_checked, status, chunk_count, topics, "
        "problem FROM sources ORDER BY id"
    ).fetchall()
    return [
        {
            "#": row[0],
            "Source": row[1],
            "Publisher": PUBLISHERS.get(row[2], row[2]),
            "Type": row[3].replace("_", " "),
            "Fund": row[4].replace("_", " "),
            "Domain": row[5],
            "URL": row[6],
            "Last checked": (row[7] or "")[:10],
            "status": row[8],
            "Freshness": STATUS_WORDS.get(row[8], row[8]),
            "Passages": row[9],
            "Topics": ", ".join(topic.replace("_", " ") for topic in json.loads(row[10] or "[]")),
            "Cited by": (cited or {}).get(row[0], 0),  # approved replies citing it (task 3.14)
            "problem": row[11],
        }
        for row in rows
    ]


def approved_citations(runtime: Runtime) -> dict[int, int]:
    conn = app_conn(runtime.folder)
    try:
        return cited_by(conn) if has_table(conn, "drafts") else {}
    finally:
        conn.close()


def most_cited(rows: list[dict]) -> set[int]:
    cited = sorted((row for row in rows if row["Cited by"]), key=lambda row: -row["Cited by"])
    return {row["#"] for row in cited[:MOST_CITED]}


def choose(source_id: int) -> None:
    streamlit.session_state[CHOSEN] = source_id


def chosen_source(rows: list[dict]) -> int | None:
    """The source in the aside: one a link opened, else the last chosen, else the most cited."""
    opened = ui.take(ui.SELECTED_SOURCE)
    if opened is not None:
        streamlit.session_state[CHOSEN] = int(opened)
    ids = {row["#"] for row in rows}
    current = streamlit.session_state.get(CHOSEN)
    if current in ids:
        return current
    ranked = sorted(rows, key=lambda row: (-row["Cited by"], -row["Passages"]))
    if not ranked:
        return None
    streamlit.session_state[CHOSEN] = ranked[0]["#"]  # so its tile shows as the open one
    return ranked[0]["#"]


def show(runtime: Runtime) -> None:
    page_title("Sources")
    conn = pipeline_conn(runtime.folder)
    if conn is None or not has_table(conn, "sources") or not conn.execute("SELECT 1 FROM sources").fetchone():
        streamlit.info(
            "The source index has not been built yet. The official documents are listed here once it is."
        )
        return
    try:
        rows = source_rows(conn, approved_citations(runtime))
        show_headline(runtime, rows)
        chosen = chosen_source(rows)
        main, aside = streamlit.columns([1.75, 1], gap="large")
        with main:
            show_tiles(rows)
            show_table(rows)
            show_needs_checking(runtime, rows)
        with aside:
            show_aside(runtime, conn, rows, chosen)
    finally:
        conn.close()


def show_aside(runtime: Runtime, conn: sqlite3.Connection, rows: list[dict], chosen: int | None) -> None:
    if chosen is None:
        ui.quiet("Pick a source to see its passages.")
        return
    show_detail(runtime, conn, next(row for row in rows if row["#"] == chosen))


def show_headline(runtime: Runtime, rows: list[dict]) -> None:
    indexed = sum(1 for row in rows if row["Passages"])
    index = loaded_index(runtime.folder)
    failed = sum(1 for row in rows if row["status"] == "check_failed")
    passages = len(index) if index else sum(row["Passages"] for row in rows)
    ui.html(
        '<div style="display:flex;flex-wrap:wrap;gap:8px 32px;margin:4px 0 12px">'
        f'<p class="pl-title pl-num">{indexed} of {len(rows)} sources indexed</p>'
        f'<p class="pl-title pl-num">{passages:,} passages searchable</p>'
        f'<p class="pl-title pl-num">{failed} checks failed</p></div>'
    )
    missing = [row for row in rows if row["status"] == "missing"]
    if missing:
        streamlit.warning(
            f"{len(missing)} sources block automated downloads and wait to be downloaded by hand: "
            + ", ".join(f"#{row['#']}" for row in missing)
            + "."
        )


def tile_label(row: dict, cited: set[int]) -> str:
    """A tile's text: short name, passages, and its state words (Changed, Failed, Most cited)."""
    words = [STATUS_WORDS[row["status"]]] if row["status"] in ("changed", "check_failed", "missing") else []
    if row["#"] in cited:
        words.append("Most cited")
    name = row["Source"] if len(row["Source"]) <= 38 else row["Source"][:36] + "…"
    return " · ".join([name, str(row["Passages"]), *words])


def legend(rows: list[dict], cited: set[int]) -> str:
    counts = {
        "Checked": sum(row["status"] in ("ok", "manual") for row in rows),
        "Changed": sum(row["status"] == "changed" for row in rows),
        "Failed": sum(row["status"] == "check_failed" for row in rows),
    }
    tags = [ui.tag(f"{word} ({count})") for word, count in counts.items()]
    return " ".join([*tags, ui.tag(f"Most cited ({len(cited)})", "info")])


def show_tiles(rows: list[dict]) -> None:
    """Every source as a tile, grouped by publisher; a tile's width grows with its passages."""
    cited = most_cited(rows)
    groups: dict[str, list[dict]] = {}
    for row in sorted(rows, key=lambda item: -item["Passages"]):
        groups.setdefault(row["Publisher"], []).append(row)
    largest = max((row["Passages"] for row in rows), default=1) or 1
    with ui.panel("source-tiles"):
        note = "A tile's width follows its searchable passages. Pick a tile to see its passages."
        ui.title(f"All {len(rows)} sources by publisher and passages", note)
        ui.html(legend(rows, cited))
        ranked = sorted(groups.items(), key=lambda item: -sum(member["Passages"] for member in item[1]))
        for publisher, members in ranked:
            show_group(publisher, members, cited, largest)


def show_group(publisher: str, members: list[dict], cited: set[int], largest: int) -> None:
    total = sum(row["Passages"] for row in members)
    ui.html(f'<p class="pl-sub" style="margin-top:14px"><b>{escape(publisher)}</b> · '
            f"{len(members)} sources · {total:,} passages</p>")  # fmt: skip
    chosen = streamlit.session_state.get(CHOSEN)
    if chosen in {row["#"] for row in members}:  # the open tile: outlined in lavender
        outline = "box-shadow: inset 0 0 0 1.5px #A9A4FF !important; color: #FFFFFF !important;"
        streamlit.html(f"<style>.st-key-tile-{chosen} button {{ {outline} }}</style>")
    with streamlit.container(horizontal=True, gap="small"):
        for row in members:
            streamlit.button(
                tile_label(row, cited),
                key=f"tile-{row['#']}",
                on_click=choose,
                args=(row["#"],),
                width=int(170 + 230 * (row["Passages"] / largest) ** 0.5),
                disabled=row["#"] == chosen,  # already open on the right
                help=f"{row['Freshness']} · checked {row['Last checked'] or 'never'}",
            )


def show_table(rows: list[dict]) -> None:
    """The indexed sources; picking a row opens it in the aside."""
    with ui.panel("source-table"):
        ui.title("Indexed sources", f"Showing {len(rows)} of {len(rows)}. Pick a row to open it.")
        shown = [
            {
                key: row[key]
                for key in (
                    "#",
                    "Source",
                    "Publisher",
                    "Topics",
                    "Freshness",
                    "Last checked",
                    "Passages",
                    "Cited by",
                    "URL",
                )
            }  # fmt: skip
            for row in rows
        ]
        event = streamlit.dataframe(
            shown,
            hide_index=True,
            key="sources-table",
            on_select="rerun",
            selection_mode="single-row",
            column_config={
                "URL": streamlit.column_config.LinkColumn("URL"),
                "#": streamlit.column_config.NumberColumn(width="small"),
            },
        )
        picked = event.selection.rows if event and event.selection else []
        picked_id = shown[picked[0]]["#"] if picked else None
        if picked_id != streamlit.session_state.get("sources-table-last"):  # only a new pick moves the aside
            streamlit.session_state["sources-table-last"] = picked_id
            if picked_id is not None and picked_id != streamlit.session_state.get(CHOSEN):
                choose(picked_id)
                streamlit.rerun()


def show_needs_checking(runtime: Runtime, rows: list[dict]) -> None:
    """Stale sources (SRC-09), every chunk left out of retrieval (INJ-05) and wrong-fact edits (task 5.5)."""
    cutoff = (datetime.now(UTC) - timedelta(days=STALE_DAYS)).date().isoformat()
    stale = [
        row
        for row in rows
        if row["Last checked"] and row["Last checked"] < cutoff and row["status"] != "manual"
    ]
    if stale:
        streamlit.warning(
            f"Not checked successfully for over {STALE_DAYS} days: "
            + ", ".join(f"#{row['#']}" for row in stale)
        )
    flagged = flagged_in(runtime.folder)
    with streamlit.expander(f"All passages left out of search ({len(flagged)})"):
        if not flagged:
            streamlit.caption("None. A passage with instruction-like text would be listed here.")
        for chunk_id, hits in flagged:
            streamlit.markdown(f"`{chunk_id}`: {hits}")
    edits = all_wrong_fact_edits(runtime)
    with streamlit.expander(f"All edits marked wrong fact ({len(edits)})"):
        if not edits:
            streamlit.caption(
                "None. When an edit is saved with the reason 'Wrong fact', check its source here."
            )
        for item in edits:
            show_edit(item)


def all_wrong_fact_edits(runtime: Runtime) -> list[dict]:
    app = app_conn(runtime.folder)
    try:
        return wrong_fact_edits(app) if has_table(app, "edits") else []
    finally:
        app.close()


def show_edit(item: dict) -> None:
    where = f"Draft {item['draft_id']} · {item['topic']} · source #{item['source_id']}"
    streamlit.markdown(f"{where} · {item['at'][:10]}")
    streamlit.code(f"Before:\n{item['before']}\n\nAfter:\n{item['after']}", language=None)


def citing(runtime: Runtime, source_id: int) -> tuple[list[tuple], list[tuple]]:
    """Approved replies citing this source (question, when), and explainers built on it (title, reuses)."""
    app = app_conn(runtime.folder)
    try:
        replies = (
            app.execute(
                "SELECT q.id, q.text, d.decided_at FROM drafts d JOIN questions q ON q.id = d.question_id "
                "WHERE d.status = 'approved' AND d.source_id = ? AND q.tag IS NULL "
                "ORDER BY d.id DESC LIMIT 10",
                (source_id,),
            ).fetchall()
            if has_table(app, "drafts")
            else []
        )
        explainers = [
            (title, status, reuses)
            for title, status, reuses, ids in (app.execute(
                "SELECT title, status, reuse_count, source_ids FROM explainers").fetchall()
                if has_table(app, "explainers") else [])
            if source_id in json.loads(ids or "[]")
        ]  # fmt: skip
        return replies, explainers
    finally:
        app.close()


def show_detail(runtime: Runtime, conn: sqlite3.Connection, row: dict) -> None:
    source_id = row["#"]
    with ui.panel("source-detail"):
        ui.html(
            f'<p class="pl-title">{escape(row["Source"])}</p>'
            f'<p>{ui.tag(row["Freshness"], STATUS_TONES.get(row["status"], "neutral"))}</p>'
            f'<p class="pl-quiet">{escape(row["Publisher"])} · {row["Passages"]} searchable passages · '
            f"Last checked {escape(when(row['Last checked']) if row['Last checked'] else 'never')}</p>"
            + (f'<p class="pl-quiet">Topics: {escape(row["Topics"])}</p>' if row["Topics"] else "")
            + (f'<p class="pl-sub" style="color:#FF8A8A">Last check: {escape(row["problem"])}</p>'
               if row["problem"] else "")
        )  # fmt: skip
        if row["URL"]:
            streamlit.markdown(f"[Open the document]({row['URL']})")
        show_passages(conn, source_id)
        show_citing(runtime, source_id)
        show_left_out(runtime, source_id)


def plain(section: str) -> str:
    """A section heading without the markdown and HTML the parser kept from the document."""
    return re.sub(r"<[^>]+>|[*_`#]", "", section).strip() or "Untitled section"


def show_passages(conn: sqlite3.Connection, source_id: int) -> None:
    ui.html('<p class="pl-sub" style="margin-top:12px"><b>Indexed passages</b></p>')
    chunks = conn.execute(
        "SELECT section, text, token_count FROM chunks WHERE source_id = ? ORDER BY position", (source_id,)
    ).fetchall()
    if not chunks:
        ui.quiet("No passages: this source is not indexed yet.")
        return
    key = f"passages-{source_id}"
    shown = chunks if ui.is_open(key) else chunks[:PASSAGES_SHOWN]
    for section, text, tokens in shown:
        with streamlit.expander(f"{plain(section)} · {tokens} tokens"):
            streamlit.text(text)
    if len(chunks) > PASSAGES_SHOWN:
        label = "Show fewer" if ui.is_open(key) else f"Show all {len(chunks)} passages"
        streamlit.button(label, key=f"more-{key}", on_click=ui.toggle, args=(key,), type="tertiary")


def show_citing(runtime: Runtime, source_id: int) -> None:
    replies, explainers = citing(runtime, source_id)
    ui.html('<p class="pl-sub" style="margin-top:12px"><b>Replies and explainers citing this</b></p>')
    if not replies and not explainers:
        ui.quiet("Nothing approved cites this source yet.")
    for title, status, reuses in explainers:
        ui.html(f'<p class="pl-quiet">Explainer: {escape(title)} {ui.tag(status.replace("_", " "))} · '
                f"reused in {reuses} replies</p>")  # fmt: skip
    for question_id, text, decided in replies:
        line, button = streamlit.columns([4, 1], vertical_alignment="center")
        line.html(f'<p class="pl-quiet">"{escape(text[:90])}" · {escape(when(decided))}</p>')
        button.button("Open", key=f"cite-{source_id}-{question_id}", on_click=ui.go_after,
                      args=("questions", "all", {ui.SELECTED_QUESTION: question_id}))  # fmt: skip


def show_left_out(runtime: Runtime, source_id: int) -> None:
    prefix = f"{source_id:02d}-"
    flagged = [item for item in flagged_in(runtime.folder) if item[0].startswith(prefix)]
    edits = [item for item in all_wrong_fact_edits(runtime) if item["source_id"] == source_id]
    with streamlit.expander(f"Passages left out of search · {len(flagged)}"):
        if not flagged:
            streamlit.caption("None from this source.")
        for chunk_id, hits in flagged:
            streamlit.markdown(f"`{chunk_id}`: {hits}")
    with streamlit.expander(f"Edits marked wrong fact · {len(edits)}"):
        if not edits:
            streamlit.caption("None for this source.")
        for item in edits:
            show_edit(item)
