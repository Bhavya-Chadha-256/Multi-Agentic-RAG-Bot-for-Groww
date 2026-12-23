"""Question queue screen (task 3.13; EdgeCase PII-13, RAG-09, UI-05) with live model calls off."""

import sqlite3
from pathlib import Path

import numpy as np
import pytest
from streamlit.testing.v1 import AppTest

from app.queue_page import read_csv
from store.files import DbFile, Program, connect
from store.migrations import migrate

SCRIPT = """
import os, sys
from pathlib import Path
sys.path.insert(0, "src")
from app.runtime import build_runtime
from app import queue_page
queue_page.show_needs_you(build_runtime(Path(os.environ["DATA_DIR"]), None))
"""


def seed_pipeline(folder: Path, with_chunks: bool = True) -> None:
    conn = connect(folder, DbFile.PIPELINE, Program.JOBS)
    migrate(conn, DbFile.PIPELINE, Program.JOBS)
    conn.execute(
        "INSERT INTO sources (id, name, publisher, type, fund, topics, url, domain, status, last_checked, "
        "chunk_count) VALUES (7, 'Common Equity KIM', 'HDFC AMC', 'kim', 'multiple', '[]', "
        "'https://files.hdfcfund.com/kim.pdf', 'files.hdfcfund.com', 'ok', '2026-12-20', ?)",
        (1 if with_chunks else 0,),
    )
    if with_chunks:
        vector = np.ones(512, dtype=np.float32) / np.sqrt(512)
        conn.execute(
            "INSERT INTO chunks (id, source_id, position, section, text, token_count, fund, url, embedding) "
            "VALUES ('07-0000', 7, 0, '', 'Exit load 1.00%', 4, 'multiple', "
            "'https://files.hdfcfund.com/kim.pdf', ?)",
            (vector.tobytes(),),
        )
    conn.commit()
    conn.close()


def app(folder: Path, monkeypatch: pytest.MonkeyPatch) -> AppTest:
    monkeypatch.setenv("DATA_DIR", str(folder))
    monkeypatch.delenv("LLM_LIVE", raising=False)
    test = AppTest.from_string(SCRIPT, default_timeout=60)
    test.run()
    return test


def test_rag_09_no_index_disables_the_ask_box(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seed_pipeline(tmp_path, with_chunks=False)
    test = app(tmp_path, monkeypatch)
    assert not test.exception
    assert any("has not been built yet" in item.value for item in test.info)
    assert len(test.text_input) == 0


def test_a_question_is_stored_redacted_and_waits_while_live_calls_are_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed_pipeline(tmp_path)
    test = app(tmp_path, monkeypatch)
    test.text_input[0].input("My PAN is ABCDE1234F. What is the exit load of HDFC Mid Cap Fund?")
    next(item for item in test.button if item.label == "Get draft").click()
    test.run()
    assert not test.exception
    conn = sqlite3.connect(tmp_path / "app.db")
    text, status = conn.execute("SELECT text, status FROM questions").fetchone()
    assert "ABCDE1234F" not in text and "[pan]" in text
    assert status == "waiting_for_budget"
    stages = {row[0] for row in conn.execute("SELECT stage FROM llm_pending")}
    assert stages == {"prompt_guard", "orchestrate"}  # saved for a rehearsal answer


class Upload:
    def __init__(self, data: bytes) -> None:
        self.data = data

    def getvalue(self) -> bytes:
        return self.data


def test_ui_05_and_pii_09_csv_rows_with_problems_are_listed_and_only_the_question_column_is_read() -> None:
    text = "question,email\nWhat is the exit load?,a@b.com\n,x@y.com\n" + "q" * 1001 + ",z@z.com\n"
    questions, problems = read_csv(Upload(text.encode("utf-8")))
    assert questions == ["What is the exit load?"]
    assert problems == ["Row 3: blank question", "Row 4: longer than 1,000 characters"]
    assert read_csv(Upload(b"prompt\nhello\n"))[1] == ["The file has no column named 'question'."]
    assert "UTF-8" in read_csv(Upload("question\ncaf\xe9\n".encode("latin-1")))[1][0]
