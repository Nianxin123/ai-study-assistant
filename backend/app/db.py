from __future__ import annotations

import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from .config import DB_PATH, ensure_directories

DEFAULT_PROJECT_NAME = "我的学习"


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="microseconds")


def connect() -> sqlite3.Connection:
    ensure_directories()
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


@contextmanager
def database():
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _column_names(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}


def _ensure_default_project(conn: sqlite3.Connection) -> str:
    row = conn.execute(
        "SELECT id FROM projects ORDER BY created_at ASC, rowid ASC LIMIT 1"
    ).fetchone()
    if row:
        return row["id"]
    project_id = uuid.uuid4().hex
    stamp = now_iso()
    conn.execute(
        "INSERT INTO projects (id, name, created_at, updated_at) VALUES (?, ?, ?, ?)",
        (project_id, DEFAULT_PROJECT_NAME, stamp, stamp),
    )
    return project_id


def _migrate_project_columns(conn: sqlite3.Connection) -> None:
    """Attach a project to legacy rows so old single-library data stays usable.

    A default project is only created when there is data that still needs one.
    An empty database (for example after deleting every project) stays empty,
    so the user is free to remove all projects and start over.
    """
    tables = ("documents", "plans", "messages")
    for table in tables:
        if "project_id" not in _column_names(conn, table):
            conn.execute(f"ALTER TABLE {table} ADD COLUMN project_id TEXT")

    has_orphans = any(
        conn.execute(
            f"SELECT 1 FROM {table} "
            "WHERE project_id IS NULL OR project_id = '' LIMIT 1"
        ).fetchone()
        for table in tables
    )
    if has_orphans:
        default_project_id = _ensure_default_project(conn)
        for table in tables:
            conn.execute(
                f"UPDATE {table} SET project_id = ? "
                "WHERE project_id IS NULL OR project_id = ''",
                (default_project_id,),
            )
    conn.executescript(
        """
        CREATE INDEX IF NOT EXISTS idx_documents_project
            ON documents(project_id, created_at);
        CREATE INDEX IF NOT EXISTS idx_plans_project
            ON plans(project_id, updated_at);
        CREATE INDEX IF NOT EXISTS idx_messages_project
            ON messages(project_id, created_at);
        """
    )


def _migrate_quiz_columns(conn: sqlite3.Connection) -> None:
    """Attach daily-plan metadata to quizzes created before day-based testing."""
    columns = _column_names(conn, "quizzes")
    if "plan_id" not in columns:
        conn.execute("ALTER TABLE quizzes ADD COLUMN plan_id TEXT")
    if "day_index" not in columns:
        conn.execute("ALTER TABLE quizzes ADD COLUMN day_index INTEGER")
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_quizzes_day
            ON quizzes(project_id, plan_id, day_index);
        """
    )


def init_db() -> None:
    ensure_directories()
    with database() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS projects (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS documents (
                id TEXT PRIMARY KEY,
                project_id TEXT,
                title TEXT NOT NULL,
                original_name TEXT NOT NULL,
                stored_name TEXT NOT NULL,
                file_type TEXT NOT NULL,
                size_bytes INTEGER NOT NULL DEFAULT 0,
                page_count INTEGER NOT NULL DEFAULT 0,
                char_count INTEGER NOT NULL DEFAULT 0,
                chunk_count INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'ready',
                error TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS chunks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                document_id TEXT NOT NULL,
                chunk_index INTEGER NOT NULL,
                location TEXT,
                content TEXT NOT NULL,
                char_count INTEGER NOT NULL DEFAULT 0,
                FOREIGN KEY(document_id) REFERENCES documents(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_chunks_document
                ON chunks(document_id, chunk_index);
            CREATE INDEX IF NOT EXISTS idx_documents_created
                ON documents(created_at);

            CREATE TABLE IF NOT EXISTS plans (
                id TEXT PRIMARY KEY,
                project_id TEXT,
                title TEXT NOT NULL,
                overview TEXT NOT NULL DEFAULT '',
                start_date TEXT NOT NULL,
                days_count INTEGER NOT NULL,
                generated_by TEXT NOT NULL DEFAULT 'local',
                source_doc_ids TEXT NOT NULL DEFAULT '[]',
                plan_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS messages (
                id TEXT PRIMARY KEY,
                project_id TEXT,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                citations_json TEXT NOT NULL DEFAULT '[]',
                mode TEXT NOT NULL DEFAULT 'local',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS knowledge_graphs (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                title TEXT NOT NULL DEFAULT '',
                generated_by TEXT NOT NULL DEFAULT 'local',
                source_doc_ids TEXT NOT NULL DEFAULT '[]',
                graph_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_graphs_project
                ON knowledge_graphs(project_id, updated_at);

            CREATE TABLE IF NOT EXISTS quizzes (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                plan_id TEXT,
                day_index INTEGER,
                title TEXT NOT NULL DEFAULT '',
                difficulty TEXT NOT NULL DEFAULT 'medium',
                question_count INTEGER NOT NULL DEFAULT 0,
                question_type TEXT NOT NULL DEFAULT 'short',
                generated_by TEXT NOT NULL DEFAULT 'local',
                source_doc_ids TEXT NOT NULL DEFAULT '[]',
                quiz_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_quizzes_project
                ON quizzes(project_id, created_at);

            CREATE TABLE IF NOT EXISTS quiz_attempts (
                id TEXT PRIMARY KEY,
                quiz_id TEXT NOT NULL,
                project_id TEXT NOT NULL,
                score INTEGER NOT NULL DEFAULT 0,
                max_score INTEGER NOT NULL DEFAULT 100,
                correct_count INTEGER NOT NULL DEFAULT 0,
                total_count INTEGER NOT NULL DEFAULT 0,
                answers_json TEXT NOT NULL DEFAULT '{}',
                result_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_quiz_attempts_quiz
                ON quiz_attempts(quiz_id, created_at);

            CREATE INDEX IF NOT EXISTS idx_quiz_attempts_project
                ON quiz_attempts(project_id, created_at);

            CREATE INDEX IF NOT EXISTS idx_messages_created
                ON messages(created_at);
            """
        )
        _migrate_project_columns(conn)
        _migrate_quiz_columns(conn)


def document_file_path(stored_name: str) -> Path:
    from .config import UPLOAD_DIR

    return UPLOAD_DIR / stored_name
