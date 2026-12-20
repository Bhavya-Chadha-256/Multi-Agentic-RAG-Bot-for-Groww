"""Sources screen (ProblemStatement "7. Sources"; Implementation task 2.9).

The table and each source's chunks. "Cited by" and the wrong-fact edits fill in from Phase 3.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import streamlit

from agents.queue import cited_by
from app.data import app_conn, has_table, pipeline_conn
from app.frame import badge
from app.runtime import Runtime
from rag.retriever import ChunkIndex

STATUS_WORDS = {
    "ok": "OK",
    "manual": "downloaded by hand",
    "missing": "not downloaded yet",
    "check_failed": "check failed",
    "changed": "changed",
}
STATUS_BADGE = {
    "ok": "pass",
    "manual": "approved",
    "missing": "flagged",
    "check_failed": "failed",
    "changed": "needs review",
}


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


def source_rows(conn: sqlite3.Connection, cited: dict[int, int] | None = None) -> list[dict]:
    rows = conn.execute(
        "SELECT id, name, type, fund, domain, url, last_checked, status, chunk_count FROM sources ORDER BY id"
    ).fetchall()
    return [
        {
            "#": row[0],
            "Source": row[1],
            "Type": row[2].replace("_", " "),
            "Fund": row[3].replace("_", " "),
            "Domain": row[4],
            "URL": row[5],
            "Last checked": (row[6] or "")[:10],
            "Status": STATUS_WORDS.get(row[7], row[7]),
            "Chunks": row[8],
            "Cited by": (cited or {}).get(row[0], 0),  # approved replies citing it (task 3.14)
        }
        for row in rows
    ]


def approved_citations(runtime: Runtime) -> dict[int, int]:
    conn = app_conn(runtime.folder)
    try:
        return cited_by(conn) if has_table(conn, "drafts") else {}
    finally:
        conn.close()


def show(runtime: Runtime) -> None:
    streamlit.title("Sources")
    conn = pipeline_conn(runtime.folder)
    if conn is None or not has_table(conn, "sources") or not conn.execute("SELECT 1 FROM sources").fetchone():
        streamlit.info(
            "The source index has not been built yet. The official documents are listed here once it is."
        )
        return
    rows = source_rows(conn, approved_citations(runtime))
    indexed = sum(1 for row in rows if row["Chunks"])
    index = loaded_index(runtime.folder)
    streamlit.caption(
        f"{indexed} of {len(rows)} sources indexed · {len(index) if index else 0} chunks loaded for search"
    )
    missing = [row for row in rows if row["Status"] == STATUS_WORDS["missing"]]
    if missing:
        streamlit.warning(
            f"{len(missing)} sources block automated downloads and wait to be downloaded by hand: "
            + ", ".join(f"#{row['#']}" for row in missing)
            + "."
        )
    streamlit.dataframe(rows, hide_index=True, column_config={"URL": streamlit.column_config.LinkColumn()})
    choice = streamlit.selectbox(
        "Show a source's chunks",
        [row["#"] for row in rows if row["Chunks"]],
        format_func=lambda source_id: next(r["Source"] for r in rows if r["#"] == source_id),
    )
    if choice is not None:
        show_detail(conn, choice)
    conn.close()


def show_detail(conn: sqlite3.Connection, source_id: int) -> None:
    status, topics = conn.execute("SELECT status, topics FROM sources WHERE id = ?", (source_id,)).fetchone()
    streamlit.markdown(
        f"{badge(STATUS_BADGE.get(status, 'pending'))} · topics: {', '.join(json.loads(topics))}"
    )
    chunks = conn.execute(
        "SELECT section, text, token_count FROM chunks WHERE source_id = ? ORDER BY position LIMIT 60",
        (source_id,),
    ).fetchall()
    for section, text, tokens in chunks:
        with streamlit.expander(f"{section} ({tokens} tokens)"):
            streamlit.text(text)
    streamlit.caption(
        "Replies and explainers that cite this source appear here once the question queue is live."
    )
