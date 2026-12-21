"""Numbered schema migrations. Each program migrates only the file it owns.

Migrations only add tables and columns; they never rename or drop (EdgeCase DAT-05).
The tables the analyser creates in pipeline.db (reviews, classifications and so on) are
left to its own Store and are not repeated here.
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime

from store.files import DbFile, Program, require_writer

VERSION_TABLE = (
    "CREATE TABLE IF NOT EXISTS schema_version (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
)

APP_001_HEARTBEATS = """
CREATE TABLE IF NOT EXISTS heartbeats (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    written_at TEXT NOT NULL,
    note TEXT NOT NULL
)
"""

LLM_CALLS = """
CREATE TABLE IF NOT EXISTS llm_calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    called_at TEXT NOT NULL,
    day TEXT NOT NULL,
    activity TEXT NOT NULL,
    stage TEXT NOT NULL,
    model TEXT NOT NULL,
    prompt_hash TEXT NOT NULL,
    source TEXT NOT NULL,
    outcome TEXT NOT NULL,
    tokens_in INTEGER NOT NULL,
    tokens_out INTEGER NOT NULL,
    latency_ms INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS llm_calls_day ON llm_calls (day, model, source);
CREATE TABLE IF NOT EXISTS llm_recordings (
    prompt_hash TEXT NOT NULL,
    model TEXT NOT NULL,
    source TEXT NOT NULL,
    content TEXT NOT NULL,
    tokens_in INTEGER NOT NULL,
    tokens_out INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (prompt_hash, model, source)
);
CREATE TABLE IF NOT EXISTS llm_pending (
    prompt_hash TEXT PRIMARY KEY,
    model TEXT NOT NULL,
    stage TEXT NOT NULL,
    request TEXT NOT NULL,
    created_at TEXT NOT NULL
)
"""

PIPELINE_002_WEEKLY = """
CREATE TABLE IF NOT EXISTS theme_weeks (
    iso_week TEXT NOT NULL,
    theme_id TEXT NOT NULL,
    name TEXT NOT NULL,
    count INTEGER NOT NULL,
    share REAL NOT NULL,
    avg_rating REAL,
    low_star_share REAL NOT NULL,
    sentiment TEXT NOT NULL,
    taxonomy_version INTEGER NOT NULL,
    PRIMARY KEY (iso_week, theme_id)
);
CREATE TABLE IF NOT EXISTS pulses (
    id TEXT PRIMARY KEY,
    iso_week TEXT NOT NULL,
    run_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    word_count INTEGER NOT NULL,
    passed INTEGER NOT NULL,
    validation TEXT NOT NULL,
    top_themes TEXT NOT NULL,
    quotes TEXT NOT NULL,
    confusion TEXT,
    repeated_group_ids TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS pulses_week ON pulses (iso_week, created_at)
"""

APP_002_APPROVALS = """
CREATE TABLE IF NOT EXISTS decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_type TEXT NOT NULL,
    item_id TEXT NOT NULL,
    decision TEXT NOT NULL,
    reason TEXT,
    at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS decisions_item ON decisions (item_type, item_id);
CREATE TABLE IF NOT EXISTS actions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_type TEXT NOT NULL,
    item_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    target TEXT NOT NULL,
    payload TEXT NOT NULL,
    status TEXT NOT NULL,
    result TEXT,
    error TEXT,
    created_at TEXT NOT NULL,
    decided_at TEXT,
    ran_at TEXT,
    UNIQUE (item_type, item_id, kind)
);
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_type TEXT NOT NULL,
    item_id TEXT NOT NULL,
    action_id INTEGER,
    event TEXT NOT NULL,
    status TEXT NOT NULL,
    at TEXT NOT NULL
)
"""

PIPELINE_003_LABELS = """
CREATE TABLE IF NOT EXISTS label_sources (
    review_id TEXT NOT NULL,
    taxonomy_version INTEGER NOT NULL,
    prompt_version TEXT NOT NULL,
    labeler TEXT NOT NULL,
    imported_at TEXT NOT NULL,
    PRIMARY KEY (review_id, taxonomy_version, prompt_version)
)
"""

PIPELINE_004_CORPUS = """
CREATE TABLE IF NOT EXISTS sources (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    publisher TEXT NOT NULL,
    type TEXT NOT NULL,
    fund TEXT NOT NULL,
    topics TEXT NOT NULL,
    url TEXT,
    domain TEXT NOT NULL,
    status TEXT NOT NULL,
    last_checked TEXT,
    content_hash TEXT,
    changed_at TEXT,
    doc_date TEXT,
    chunk_count INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS chunks (
    id TEXT PRIMARY KEY,
    source_id INTEGER NOT NULL,
    position INTEGER NOT NULL,
    section TEXT NOT NULL,
    text TEXT NOT NULL,
    token_count INTEGER NOT NULL,
    fund TEXT NOT NULL,
    url TEXT NOT NULL,
    doc_date TEXT,
    embedding BLOB NOT NULL
);
CREATE INDEX IF NOT EXISTS chunks_source ON chunks (source_id)
"""

APP_004_QUESTIONS = """
CREATE TABLE IF NOT EXISTS questions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    received_at TEXT NOT NULL,
    week TEXT NOT NULL,
    text TEXT NOT NULL,
    pii_types TEXT NOT NULL DEFAULT '[]',
    intent TEXT,
    topic TEXT,
    fund TEXT,
    confidence REAL,
    embedding BLOB,
    status TEXT NOT NULL,
    origin TEXT NOT NULL DEFAULT 'ask',
    tag TEXT,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS questions_status ON questions (status);
CREATE TABLE IF NOT EXISTS drafts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    question_id INTEGER NOT NULL REFERENCES questions (id),
    version INTEGER NOT NULL,
    body TEXT NOT NULL,
    route TEXT NOT NULL,
    citation_url TEXT,
    footer_date TEXT,
    section TEXT,
    source_id INTEGER,
    source_hash TEXT,
    routing_note TEXT NOT NULL DEFAULT '{}',
    flags TEXT NOT NULL DEFAULT '[]',
    explainer_id INTEGER,
    cached_from INTEGER,
    prompt_versions TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    decided_at TEXT,
    UNIQUE (question_id, version)
);
CREATE INDEX IF NOT EXISTS drafts_question ON drafts (question_id);
CREATE TABLE IF NOT EXISTS traces (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    question_id INTEGER NOT NULL,
    step TEXT NOT NULL,
    agent TEXT NOT NULL,
    model TEXT,
    summary TEXT NOT NULL,
    docs_searched TEXT NOT NULL DEFAULT '[]',
    scores TEXT NOT NULL DEFAULT '[]',
    tokens INTEGER NOT NULL DEFAULT 0,
    latency_ms INTEGER NOT NULL DEFAULT 0,
    at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS traces_question ON traces (question_id);
CREATE TABLE IF NOT EXISTS edits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    draft_id INTEGER NOT NULL,
    topic TEXT,
    before TEXT NOT NULL,
    after TEXT NOT NULL,
    reason TEXT NOT NULL,
    at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS llm_usage (
    day TEXT NOT NULL,
    model TEXT NOT NULL,
    tokens INTEGER NOT NULL DEFAULT 0,
    requests INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (day, model)
)
"""

PIPELINE_005_LINK = """
CREATE TABLE IF NOT EXISTS question_groups (
    id TEXT PRIMARY KEY,
    iso_week TEXT NOT NULL,
    topic TEXT NOT NULL,
    fund TEXT NOT NULL,
    label TEXT NOT NULL,
    size INTEGER NOT NULL,
    question_ids TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS question_groups_week ON question_groups (iso_week);
CREATE TABLE IF NOT EXISTS explainer_drafts (
    id TEXT PRIMARY KEY,
    iso_week TEXT NOT NULL,
    theme_id TEXT,
    topic TEXT NOT NULL,
    fund TEXT NOT NULL,
    title TEXT NOT NULL,
    question TEXT NOT NULL,
    bullets TEXT NOT NULL,
    source_urls TEXT NOT NULL,
    source_ids TEXT NOT NULL,
    source_hashes TEXT NOT NULL,
    evidence_review_ids TEXT NOT NULL DEFAULT '[]',
    group_id TEXT,
    prompt_version TEXT NOT NULL,
    created_at TEXT NOT NULL
)
"""

PIPELINE_006_FRESHNESS = """
ALTER TABLE sources ADD COLUMN raw_hash TEXT;
ALTER TABLE sources ADD COLUMN change_streak INTEGER NOT NULL DEFAULT 0;
ALTER TABLE sources ADD COLUMN last_attempt TEXT;
ALTER TABLE sources ADD COLUMN problem TEXT
"""

APP_005_EXPLAINERS = """
CREATE TABLE IF NOT EXISTS explainers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    draft_id TEXT NOT NULL UNIQUE,
    origin TEXT NOT NULL,
    iso_week TEXT NOT NULL,
    topic TEXT NOT NULL,
    fund TEXT NOT NULL,
    title TEXT NOT NULL,
    question TEXT NOT NULL,
    bullets TEXT NOT NULL,
    source_urls TEXT NOT NULL,
    source_ids TEXT NOT NULL,
    source_hashes TEXT NOT NULL,
    embedding BLOB,
    status TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    created_at TEXT NOT NULL,
    decided_at TEXT,
    reuse_count INTEGER NOT NULL DEFAULT 0,
    last_used TEXT
)
"""

APP_006_INSIGHTS = """
CREATE TABLE IF NOT EXISTS comparisons (
    key TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    result TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS change_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    day TEXT NOT NULL,
    title TEXT NOT NULL,
    theme_id TEXT,
    created_at TEXT NOT NULL
)
"""

APP_007_JUDGE_LABELS = """
CREATE TABLE IF NOT EXISTS judge_labels (
    run_id TEXT NOT NULL,
    test_id TEXT NOT NULL,
    faithful INTEGER NOT NULL,
    answers INTEGER NOT NULL,
    compliant INTEGER NOT NULL,
    labelled_at TEXT NOT NULL,
    PRIMARY KEY (run_id, test_id)
)
"""

MIGRATIONS: dict[DbFile, tuple[str, ...]] = {
    DbFile.APP: (
        APP_001_HEARTBEATS,
        APP_002_APPROVALS,
        LLM_CALLS,
        APP_004_QUESTIONS,
        APP_005_EXPLAINERS,
        APP_006_INSIGHTS,
        APP_007_JUDGE_LABELS,
    ),
    DbFile.PIPELINE: (
        LLM_CALLS,
        PIPELINE_002_WEEKLY,
        PIPELINE_003_LABELS,
        PIPELINE_004_CORPUS,
        PIPELINE_005_LINK,
        PIPELINE_006_FRESHNESS,
    ),
}


class SchemaTooNew(Exception):
    """The file was migrated by newer code than the code now reading it."""


def current_version(conn: sqlite3.Connection) -> int:
    """Return the highest migration applied, or 0 for a file that has none."""
    has_table = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_version'"
    ).fetchone()
    if not has_table:
        return 0
    return conn.execute("SELECT COALESCE(MAX(version), 0) FROM schema_version").fetchone()[0]


def known_version(db_file: DbFile) -> int:
    return len(MIGRATIONS[db_file])


def check_schema(conn: sqlite3.Connection, db_file: DbFile) -> None:
    """Refuse a file whose schema is newer than this code knows."""
    found = current_version(conn)
    if found > known_version(db_file):
        raise SchemaTooNew(
            f"{db_file.value} is at schema {found}; this code knows up to {known_version(db_file)}"
        )


def migrate(conn: sqlite3.Connection, db_file: DbFile, program: Program) -> list[int]:
    """Apply every pending migration in order and return the versions applied."""
    require_writer(db_file, program)
    check_schema(conn, db_file)
    conn.execute(VERSION_TABLE)
    start = current_version(conn)
    applied = []
    for version, statement in enumerate(MIGRATIONS[db_file], start=1):
        if version <= start:
            continue
        conn.executescript(statement)
        conn.execute(
            "INSERT INTO schema_version (version, applied_at) VALUES (?, ?)",
            (version, datetime.now(UTC).isoformat()),
        )
        applied.append(version)
    conn.commit()
    return applied
