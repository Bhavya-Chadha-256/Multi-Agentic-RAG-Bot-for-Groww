"""Question queue screen (ProblemStatement "2. Question queue"; task 3.13; EdgeCase PII-09, PII-13, RAG-09,
UI-02, UI-04, UI-05).

The screen shows what agents/ returns and calls agents/ and approvals/ for every change. The raw question
is passed straight to submit(), which redacts it before anything is stored; the Ask box clears on submit.
"""

from __future__ import annotations

import csv
import io
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import streamlit

from agents import queue
from agents.edits import REASONS, vet_edit
from agents.pipeline import QuestionRejected, process, submit
from agents.records import unfinished
from agents.runtime import ACTIVITY, build_services
from app.data import app_conn, pipeline_conn
from app.frame import badge, page_title
from app.runtime import Runtime
from app.sources_page import loaded_index
from approvals.drafts import Edit, approve_draft, draft_history, edit_and_approve, reject_draft
from approvals.model import DecisionRefused
from guard.reply import Supporting
from pulse.llm.providers import activity
from store.pusher import WRITE_LOCK

CSV_LIMIT = 100
STALE = timedelta(minutes=2)


class RuntimeStore:
    """app.db for the pipeline: writes under the process-wide lock, then a push."""

    def __init__(self, runtime: Runtime) -> None:
        self.runtime = runtime

    def write(self, change: Callable[[sqlite3.Connection], Any]) -> Any:
        with WRITE_LOCK:
            conn = app_conn(self.runtime.folder)
            try:
                result = change(conn)
                conn.commit()
            finally:
                conn.close()
        if self.runtime.pusher:
            self.runtime.pusher.request()
        return result

    def read(self, query: Callable[[sqlite3.Connection], Any]) -> Any:
        conn = app_conn(self.runtime.folder)
        try:
            return query(conn)
        finally:
            conn.close()


def run_question(runtime: Runtime, question_id: int, status: Any) -> None:
    index = loaded_index(runtime.folder)
    services = build_services(
        runtime.folder, RuntimeStore(runtime), index, lambda label: status.update(label=label)
    )
    with activity(ACTIVITY):
        process(services, question_id)


def ask_box(runtime: Runtime) -> None:
    index = loaded_index(runtime.folder)
    if index is None or len(index) == 0:  # RAG-09
        streamlit.info("The source index has not been built yet, so questions cannot be answered.")
        return
    with streamlit.form("ask", clear_on_submit=True):  # PII-13: the box is cleared after Submit
        text = streamlit.text_area(
            "Ask a question about the five HDFC funds or the Groww app", max_chars=1000
        )
        sent = streamlit.form_submit_button("Submit")
    if not sent:
        return
    store = RuntimeStore(runtime)
    try:
        question_id = submit(store, text)
    except QuestionRejected as error:
        streamlit.error(str(error))
        return
    question = store.read(lambda conn: queue.question_detail(conn, question_id))
    streamlit.caption("Your question, as stored:")
    streamlit.write(question["text"])
    with streamlit.status("Classifying", expanded=False) as status:
        run_question(runtime, question_id, status)
    streamlit.session_state["selected"] = question_id


def row_problem(number: int, value: str) -> str:
    if not value:
        return f"Row {number}: blank question"
    if len(value) > 1000:
        return f"Row {number}: longer than 1,000 characters"
    return ""


def run_all(runtime: Runtime, question_ids: list[int], label: str) -> None:
    with streamlit.status(label, expanded=False) as status:
        for question_id in question_ids:
            run_question(runtime, question_id, status)


def read_csv(upload: Any) -> tuple[list[str], list[str]]:
    """The question column only (PII-09). Problem rows are listed with the reason (UI-05)."""
    try:
        text = upload.getvalue().decode("utf-8-sig")
    except UnicodeDecodeError:
        return [], ["The file is not UTF-8 text. Save it as CSV UTF-8 and upload it again."]
    reader = csv.DictReader(io.StringIO(text))
    if "question" not in (reader.fieldnames or []):
        return [], ["The file has no column named 'question'."]
    rows = [(number, (row.get("question") or "").strip()) for number, row in enumerate(reader, start=2)]
    problems = [problem for number, value in rows if (problem := row_problem(number, value))]
    questions = [value for number, value in rows if not row_problem(number, value)]
    if len(questions) > CSV_LIMIT:
        problems.append(
            f"Only the first {CSV_LIMIT} questions are used; {len(questions) - CSV_LIMIT} were skipped."
        )
    return questions[:CSV_LIMIT], problems


def bulk_box(runtime: Runtime) -> None:
    with streamlit.expander("Upload CSV"):
        upload = streamlit.file_uploader("CSV with a 'question' column, at most 100 rows", type="csv")
        if upload is None or not streamlit.button("Process the file"):
            return
        questions, problems = read_csv(upload)  # the file itself is never stored
        for problem in problems:
            streamlit.warning(problem)
        store = RuntimeStore(runtime)
        question_ids = [submit(store, text, origin="csv") for text in questions]
    run_all(runtime, question_ids, f"Processing {len(question_ids)} questions")


def resume_unfinished(runtime: Runtime) -> None:
    """Pick up questions left mid-way by a restart (UI-02); a recent one may still be running elsewhere."""
    store = RuntimeStore(runtime)
    cutoff = (datetime.now(UTC) - STALE).isoformat(timespec="seconds")
    stale = store.read(
        lambda conn: [
            question_id
            for question_id in unfinished(conn)
            if conn.execute("SELECT updated_at FROM questions WHERE id = ?", (question_id,)).fetchone()[0]
            < cutoff
        ]
    )
    if stale:
        run_all(runtime, stale, f"Resuming {len(stale)} unfinished questions")


def retry_waiting(runtime: Runtime) -> None:
    store = RuntimeStore(runtime)
    waiting = store.read(
        lambda conn: sorted(set(unfinished(conn, include_waiting=True)) - set(unfinished(conn)))
    )
    if waiting and streamlit.button(f"Retry questions waiting for model budget ({len(waiting)})"):
        run_all(runtime, waiting, "Retrying")


def filters_box(conn: sqlite3.Connection) -> queue.Filters:
    options = queue.filter_options(conn)
    columns = streamlit.columns(6)
    picked = {
        name: columns[position].selectbox(name.title(), options[name], key=f"filter-{name}")
        for position, name in enumerate(("status", "intent", "topic", "fund", "week"))
    }
    flagged = columns[5].checkbox("Flagged only")
    return queue.Filters(**picked, flagged_only=flagged)


def list_table(found: list[dict], key: str = "all") -> int | None:
    table = [
        {
            "#": row["id"],
            "Question": row["text"][:80] + ("…" if len(row["text"]) > 80 else ""),
            "Path": queue.path_of(row.get("route"), row.get("routing_note"), row["status"])[0],
            "Fund": (row["fund"] or "").replace("hdfc_", "").replace("_", " "),
            "Flags": "⚑" * len(row["flags"]),
            "Status": row["status"].replace("_", " "),
            "Received": row["received_at"][:16].replace("T", " "),
        }
        for row in found
    ]
    event = streamlit.dataframe(
        table, hide_index=True, on_select="rerun", selection_mode="single-row", key=f"list-{key}"
    )
    chosen = event.selection.rows if event and event.selection else []
    if chosen:
        return table[chosen[0]]["#"]
    return streamlit.session_state.get("selected") if key == "all" else None  # one detail pane at a time


def show(runtime: Runtime) -> None:
    page_title("Question queue")
    ask_box(runtime)
    bulk_box(runtime)
    resume_unfinished(runtime)
    retry_waiting(runtime)
    conn = app_conn(runtime.folder)
    try:
        show_queue(runtime, conn)
    finally:
        conn.close()


def show_queue(runtime: Runtime, conn: sqlite3.Connection) -> None:
    waiting = queue.count_needs_you(conn)
    needs_you, everything = streamlit.tabs([f"Needs you ({waiting})", "All questions"])
    with needs_you:
        streamlit.caption(
            "Account questions: the app cannot see investor accounts, so it drafted no answer. Look up the "
            "account in Groww's tools, then use Edit to write the reply and approve it."
        )
        found = queue.list_questions(conn, queue.Filters(needs_you=True))
        if not found:
            streamlit.success("Nothing needs you: every account question has a reply.")
        else:
            show_list_and_detail(runtime, conn, found, "needs-you")
    with everything:
        found = queue.list_questions(conn, filters_box(conn))
        if not found:
            streamlit.info("No questions yet. Ask one above or upload a CSV.")
            return
        show_list_and_detail(runtime, conn, found, "all")


def show_list_and_detail(runtime: Runtime, conn: sqlite3.Connection, found: list[dict], key: str) -> None:
    left, right = streamlit.columns([2, 3])
    with left:
        selected = list_table(found, key)
    detail = queue.question_detail(conn, selected) if selected else None
    with right:
        if detail is None:
            streamlit.caption("Select a question to see its draft.")
            return
        show_detail(runtime, conn, detail)


def show_detail(runtime: Runtime, conn: sqlite3.Connection, detail: dict) -> None:
    streamlit.markdown(f"**Question #{detail['id']}** · {badge(detail['status'].replace('_', ' '))}")
    streamlit.write(detail["text"])
    if detail["pii_types"]:
        streamlit.markdown(" ".join(f":orange-badge[{kind} removed]" for kind in detail["pii_types"]))
    draft = detail["draft"]
    if draft is None:
        streamlit.info("No draft yet. " + status_words(detail["status"]))
        return
    label, meaning = queue.path_of(draft["route"], draft["routing_note"], detail["status"])
    streamlit.markdown(f"**Path: {label}.** {meaning}")
    with streamlit.container(border=True):
        streamlit.markdown(draft["body"].replace("\n", "  \n"))
    if draft["flags"]:
        streamlit.markdown(" ".join(f":orange-badge[{flag}]" for flag in draft["flags"]))
    note = {**draft["routing_note"], "prompt versions": draft["prompt_versions"]}
    streamlit.code("\n".join(f"{key}: {value}" for key, value in note.items()), language=None)
    decision_buttons(runtime, conn, detail, draft)
    show_trace_and_history(conn, detail)


def status_words(status: str) -> str:
    if status == "waiting_for_budget":
        return "It waits for model budget: live model calls are off or today's allocation is used."
    return f"Status: {status.replace('_', ' ')}."


def decision_buttons(runtime: Runtime, conn: sqlite3.Connection, detail: dict, draft: dict) -> None:
    if draft["status"] == "approved":
        streamlit.caption("Approved and final. Copy the reply below; the routing note is not included.")
        streamlit.code(draft["body"], language=None)  # UI-04: the copy button copies only the reply
        return
    if draft["status"] != "needs_review":
        streamlit.caption(f"This version is {draft['status']}.")
        return
    handover = draft["route"] == "handover"
    if handover:
        streamlit.info(
            "Account question. This app can't see investor accounts, so it drafted no answer. Look up the "
            "account in Groww's account tools, then use Edit to write the reply and approve it."
        )
    approve, edit, reject = streamlit.columns(3)
    if approve.button("Approve", key=f"approve-{draft['id']}", type="primary", disabled=handover):
        change(runtime, lambda db: approve_draft(db, draft["id"]))
    if reject.button("Reject", key=f"reject-{draft['id']}"):
        change(runtime, lambda db: reject_draft(db, draft["id"]))
    if edit.toggle("Edit", key=f"edit-{draft['id']}"):
        edit_form(runtime, conn, draft)


def supporting_text(runtime: Runtime, draft: dict) -> list[Supporting]:
    """The cited source's chunks, for checking an edit's numbers and link (APR-08)."""
    if not draft["source_id"] or not draft["citation_url"]:
        return []
    pipe = pipeline_conn(runtime.folder)
    if pipe is None:
        return []
    try:
        texts = [
            row[0]
            for row in pipe.execute("SELECT text FROM chunks WHERE source_id = ?", (draft["source_id"],))
        ]
    finally:
        pipe.close()
    return [Supporting(draft["citation_url"], "\n".join(texts))]


def edit_form(runtime: Runtime, conn: sqlite3.Connection, draft: dict) -> None:
    with streamlit.form(f"edit-form-{draft['id']}"):
        body = streamlit.text_area("Reply", draft["body"], height=180)
        reason = streamlit.selectbox("Reason", REASONS)
        saved = streamlit.form_submit_button("Save and approve")
    if not saved:
        return
    check = vet_edit(body, reason, draft["route"], supporting_text(runtime, draft))
    if check.redacted:
        streamlit.warning("Personal data was removed from your edit. Review the text below, then save again.")
        streamlit.code(check.body, language=None)
        return
    if check.problems:
        streamlit.error("This edit breaks a rule: " + "; ".join(check.problems))
        return
    change(runtime, lambda db: edit_and_approve(db, draft["id"], Edit(check.body, check.reason)))


def change(runtime: Runtime, update: Callable[[sqlite3.Connection], Any]) -> None:
    try:
        RuntimeStore(runtime).write(update)
    except DecisionRefused as error:  # APR-09
        streamlit.error(str(error))
        return
    if runtime.pusher:
        runtime.pusher.request(urgent=True)
    streamlit.rerun()


def show_trace_and_history(conn: sqlite3.Connection, detail: dict) -> None:
    with streamlit.expander("Agent trace"):
        if not detail["traces"]:
            streamlit.caption("No steps recorded yet.")
        for step in detail["traces"]:
            model = f" · {step['model']}" if step["model"] else ""
            cost = f" · {step['tokens']} tokens · {step['latency_ms']} ms" if step["tokens"] else ""
            streamlit.markdown(f"**{step['agent']}** ({step['step']}){model}{cost}  \n{step['summary']}")
    with streamlit.expander("Version history"):
        for version in draft_history(conn, detail["id"]):
            reason = f" · reason: {version['reason']}" if version["reason"] else ""
            streamlit.markdown(f"**Version {version['version']}** · {version['status']}{reason}")
            streamlit.code(version["body"], language=None)
