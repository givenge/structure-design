"""Shared SQLite structure metadata; usable without the application dependencies."""
from contextlib import closing
import re
import sqlite3


DATABASE_VERSION = 6
SCHEMA_V1 = (
    "CREATE TABLE projects (id TEXT PRIMARY KEY, version INTEGER NOT NULL)",
    """CREATE TABLE versions (
        project_id TEXT NOT NULL, version INTEGER NOT NULL, created_at TEXT NOT NULL,
        message TEXT NOT NULL, data TEXT NOT NULL, artifact_dir TEXT NOT NULL,
        PRIMARY KEY(project_id, version))""",
    """CREATE TABLE operations (
        id TEXT PRIMARY KEY, project_id TEXT NOT NULL, created_at TEXT NOT NULL,
        actor TEXT NOT NULL, tool TEXT NOT NULL, version INTEGER NOT NULL,
        status TEXT NOT NULL, message TEXT NOT NULL)""",
    "CREATE TABLE optimization_runs (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, data TEXT NOT NULL)",
)
SCHEMA_V2 = (
    """CREATE TABLE users (
        id TEXT PRIMARY KEY, username TEXT NOT NULL UNIQUE COLLATE NOCASE,
        password_hash TEXT NOT NULL, is_admin INTEGER NOT NULL CHECK(is_admin IN (0,1)),
        created_at TEXT NOT NULL)""",
    """CREATE TABLE sessions (
        token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        created_at INTEGER NOT NULL, expires_at INTEGER NOT NULL)""",
    """CREATE TABLE project_members (
        project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        role TEXT NOT NULL CHECK(role IN ('owner','editor','viewer')),
        PRIMARY KEY(project_id,user_id))""",
)
SCHEMA_V3 = (
    """CREATE TABLE design_tasks (
        id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        kind TEXT NOT NULL CHECK(kind IN ('agent')),
        status TEXT NOT NULL CHECK(status IN ('queued','running','paused','cancelled','completed','failed')),
        stage TEXT NOT NULL, source_version INTEGER NOT NULL, payload_json TEXT NOT NULL,
        conversation_json TEXT NOT NULL, result_json TEXT, error_json TEXT,
        cancel_requested INTEGER NOT NULL DEFAULT 0 CHECK(cancel_requested IN (0,1)),
        pause_requested INTEGER NOT NULL DEFAULT 0 CHECK(pause_requested IN (0,1)),
        lease_owner TEXT, lease_expires_at INTEGER, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""",
    "CREATE UNIQUE INDEX one_active_task_per_project ON design_tasks(project_id) WHERE status IN ('queued','running')",
    "CREATE INDEX design_tasks_project_created ON design_tasks(project_id,created_at)",
    """CREATE TABLE task_events (
        task_id TEXT NOT NULL REFERENCES design_tasks(id) ON DELETE CASCADE,
        sequence INTEGER NOT NULL, event TEXT NOT NULL, data_json TEXT NOT NULL,
        created_at TEXT NOT NULL, PRIMARY KEY(task_id,sequence))""",
    """CREATE TABLE task_steps (
        task_id TEXT NOT NULL REFERENCES design_tasks(id) ON DELETE CASCADE,
        step_key TEXT NOT NULL, tool TEXT NOT NULL, arguments_json TEXT NOT NULL,
        source_version INTEGER NOT NULL, status TEXT NOT NULL CHECK(status IN ('running','completed','failed')),
        result_json TEXT, error_json TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
        PRIMARY KEY(task_id,step_key))""",
)
SCHEMA_V4 = (
    """CREATE TABLE analysis_runs (
        id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        design_version INTEGER NOT NULL, status TEXT NOT NULL CHECK(status IN ('running','completed','failed','timed_out','cancelled')),
        request_json TEXT NOT NULL, input_sha256 TEXT, material_revisions_json TEXT NOT NULL,
        result_json TEXT, error_json TEXT, stale INTEGER NOT NULL DEFAULT 0 CHECK(stale IN (0,1)),
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""",
    "CREATE INDEX analysis_runs_project_created ON analysis_runs(project_id,created_at)",
    "CREATE UNIQUE INDEX one_active_analysis_per_project ON analysis_runs(project_id) WHERE status='running'",
)
SCHEMA_V5 = (
    "ALTER TABLE analysis_runs ADD COLUMN analysis_type TEXT NOT NULL DEFAULT 'dynamics' CHECK(analysis_type IN ('dynamics','static'))",
)
SCHEMA_V6 = (
    "CREATE TABLE project_archives (project_id TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE, archived_at TEXT NOT NULL)",
)


def _schema_layout(db):
    return {
        (kind, name): re.sub(r"\s*([(),])\s*", r"\1", " ".join((sql or "").split()))
        for kind, name, sql in db.execute("SELECT type, name, sql FROM sqlite_master")
    }


def matches_schema_v1(db: sqlite3.Connection) -> bool:
    """Recognize the original project-only database before the account migration."""
    with closing(sqlite3.connect(":memory:")) as reference:
        for statement in SCHEMA_V1:
            reference.execute(statement)
        return _schema_layout(db) == _schema_layout(reference)


def matches_current_schema(db: sqlite3.Connection) -> bool:
    with closing(sqlite3.connect(":memory:")) as reference:
        for statement in (*SCHEMA_V1, *SCHEMA_V2, *SCHEMA_V3, *SCHEMA_V4, *SCHEMA_V5, *SCHEMA_V6):
            reference.execute(statement)
        return _schema_layout(db) == _schema_layout(reference)


def matches_schema_v2(db: sqlite3.Connection) -> bool:
    with closing(sqlite3.connect(":memory:")) as reference:
        for statement in (*SCHEMA_V1, *SCHEMA_V2):
            reference.execute(statement)
        return _schema_layout(db) == _schema_layout(reference)


def matches_schema_v3(db: sqlite3.Connection) -> bool:
    with closing(sqlite3.connect(":memory:")) as reference:
        for statement in (*SCHEMA_V1, *SCHEMA_V2, *SCHEMA_V3):
            reference.execute(statement)
        return _schema_layout(db) == _schema_layout(reference)


def matches_schema_v4(db: sqlite3.Connection) -> bool:
    with closing(sqlite3.connect(":memory:")) as reference:
        for statement in (*SCHEMA_V1, *SCHEMA_V2, *SCHEMA_V3, *SCHEMA_V4):
            reference.execute(statement)
        return _schema_layout(db) == _schema_layout(reference)


def matches_schema_v5(db: sqlite3.Connection) -> bool:
    with closing(sqlite3.connect(":memory:")) as reference:
        for statement in (*SCHEMA_V1, *SCHEMA_V2, *SCHEMA_V3, *SCHEMA_V4, *SCHEMA_V5):
            reference.execute(statement)
        return _schema_layout(db) == _schema_layout(reference)


def matches_known_schema(db: sqlite3.Connection) -> bool:
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version == DATABASE_VERSION:
        return matches_current_schema(db)
    if version == 2:
        return matches_schema_v2(db)
    if version == 3:
        return matches_schema_v3(db)
    if version == 4:
        return matches_schema_v4(db)
    if version == 5:
        return matches_schema_v5(db)
    return version in (0, 1) and matches_schema_v1(db)
