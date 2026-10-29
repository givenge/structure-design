"""Database structure versions are independent of stored Project schema versions."""
import json
import sqlite3
import subprocess
import sys
from contextlib import closing, contextmanager
from pathlib import Path

import pytest

from app.domain import default_project
from app.database import SCHEMA_V2, SCHEMA_V3, SCHEMA_V4, matches_current_schema, matches_schema_v1, matches_schema_v2, matches_schema_v3, matches_schema_v4
from app.store import DATABASE_VERSION, DesignError, Store


# Freeze the DDL read from the pre-migration backup, including its original whitespace.
LEGACY_SCHEMA = (
    "CREATE TABLE projects (id TEXT PRIMARY KEY, version INTEGER NOT NULL)",
    """CREATE TABLE versions (
                    project_id TEXT NOT NULL, version INTEGER NOT NULL, created_at TEXT NOT NULL,
                    message TEXT NOT NULL, data TEXT NOT NULL, artifact_dir TEXT NOT NULL,
                    PRIMARY KEY(project_id, version))""",
    """CREATE TABLE operations (
                    id TEXT PRIMARY KEY, project_id TEXT NOT NULL, created_at TEXT NOT NULL,
                    actor TEXT NOT NULL, tool TEXT NOT NULL, version INTEGER NOT NULL,
                    status TEXT NOT NULL, message TEXT NOT NULL)""",
    """CREATE TABLE optimization_runs (
                    id TEXT PRIMARY KEY, project_id TEXT NOT NULL, data TEXT NOT NULL)""",
)


def legacy_database(directory):
    project = default_project("迁移测试工程")
    project.id = "migration-fixture-project"
    project.history = [{"actor": "user", "message": "原始历史原文"}]
    run = {"run_id": "candidate-run", "design_version": 7, "seed": 19,
           "candidates": [{"candidate_id": "candidate-1", "feasible": False, "score": None}]}
    with closing(sqlite3.connect(directory / "projects.sqlite3")) as db, db:
        for statement in LEGACY_SCHEMA:
            db.execute(statement.replace("CREATE TABLE", "CREATE TABLE IF NOT EXISTS", 1))
        db.execute("INSERT INTO projects VALUES (?, ?)", (project.id, 7))
        for version in (1, 7):
            project.current_version = version
            artifact = directory / "artifacts" / f"v{version}"
            artifact.mkdir(parents=True)
            db.execute("INSERT INTO versions VALUES (?, ?, ?, ?, ?, ?)",
                       (project.id, version, project.created_at, "历史版本", project.model_dump_json(indent=2), str(artifact)))
        db.execute("INSERT INTO operations VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                   ("operation-1", project.id, project.created_at, "user", "edit", 7, "success", "旧操作记录"))
        db.execute("INSERT INTO optimization_runs VALUES (?, ?, ?)",
                   (run["run_id"], project.id, json.dumps(run, ensure_ascii=False, indent=2)))
    return project, run


def database_state(path):
    with closing(sqlite3.connect(path)) as db:
        return (db.execute("PRAGMA user_version").fetchone()[0],
                db.execute("PRAGMA journal_mode").fetchone()[0], tuple(db.iterdump()))


def test_new_database_initializes_current_structure_and_wal(tmp_path):
    store = Store(tmp_path)
    with store.connect() as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == DATABASE_VERSION
        assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")} == {
            "projects", "versions", "operations", "optimization_runs",
            "users", "sessions", "project_members", "design_tasks", "task_events", "task_steps",
            "analysis_runs", "project_archives",
        }
    project = default_project()
    store.save(project, 0, store.artifacts / "new-version", "新项目")
    assert store.load(project.id).schema_version == "1.0"


def test_legacy_adoption_preserves_raw_history_versions_and_candidates(tmp_path):
    project, run = legacy_database(tmp_path)
    path = tmp_path / "projects.sqlite3"
    before = database_state(path)
    assert before[0] == 0

    store = Store(tmp_path)
    after = database_state(path)
    assert after[:2] == (6, "wal")
    assert set(before[2]) <= set(after[2])
    assert store.load(project.id).model_dump() == project.model_dump()
    assert store.load(project.id, 1).current_version == 1
    assert [item["version"] for item in store.versions(project.id)] == [7, 1]
    assert store.load_run(project.id, run["run_id"]) == run
    assert store.operations(project.id)[0]["id"] == "operation-1"
    assert store.artifact_dir(project.id, 7) == tmp_path / "artifacts" / "v7"

    Store(tmp_path)
    assert database_state(path) == after


def test_schema_validation_accepts_original_ddl_without_writing(tmp_path):
    legacy_database(tmp_path)
    path = tmp_path / "projects.sqlite3"
    before = path.read_bytes()
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        assert matches_schema_v1(db)
        assert db.total_changes == 0
        assert not db.in_transaction
    assert path.read_bytes() == before


def test_shared_schema_module_needs_only_standard_library():
    result = subprocess.run(
        [sys.executable, "-S", "-c", "from app.database import DATABASE_VERSION, matches_current_schema; assert DATABASE_VERSION > 0 and callable(matches_current_schema)"],
        cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr


def test_repeated_start_does_not_rewrite_current_database(tmp_path):
    store = Store(tmp_path)
    before = database_state(store.database)
    Store(tmp_path)
    Store(tmp_path)
    assert database_state(store.database) == before


@pytest.mark.parametrize("version", [DATABASE_VERSION + 1, -1])
def test_unsupported_database_version_is_rejected_without_changes(tmp_path, version):
    legacy_database(tmp_path)
    path = tmp_path / "projects.sqlite3"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(f"PRAGMA user_version={version}")
    before = path.read_bytes()
    with pytest.raises(DesignError) as error:
        Store(tmp_path)
    assert error.value.code == "unsupported_database_version"
    assert path.read_bytes() == before


@pytest.mark.parametrize("version", [0, 1])
@pytest.mark.parametrize("change", [
    "DROP TABLE optimization_runs",
    "ALTER TABLE versions ADD COLUMN unexpected TEXT",
    "ALTER TABLE versions ADD COLUMN unexpected TEXT GENERATED ALWAYS AS (data) VIRTUAL",
    "CREATE TABLE unrelated (data TEXT)",
    "CREATE TABLE sqliteevil (data TEXT)",
    "CREATE VIEW unexpected AS SELECT * FROM projects",
])
def test_unrecognized_schema_is_not_adopted_or_opened(tmp_path, change, version):
    legacy_database(tmp_path)
    path = tmp_path / "projects.sqlite3"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(change)
        db.execute(f"PRAGMA user_version={version}")
    before = database_state(path)
    with pytest.raises(DesignError) as error:
        Store(tmp_path)
    assert error.value.code == "invalid_database_schema"
    assert database_state(path) == before


def test_database_with_only_sqlite_named_user_table_is_not_initialized(tmp_path):
    path = tmp_path / "projects.sqlite3"
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE sqliteevil (data TEXT)")
    before = database_state(path)
    with pytest.raises(DesignError) as error:
        Store(tmp_path)
    assert error.value.code == "invalid_database_schema"
    assert database_state(path) == before


@pytest.mark.parametrize(("table", "definition"), [
    ("projects", "CREATE TABLE projects (id TEXT PRIMARY KEY, version INTEGER NOT NULL, CHECK(version >= 1))"),
    ("projects", "CREATE TABLE projects (id TEXT PRIMARY KEY, version INTEGER NOT NULL, UNIQUE(version))"),
    ("versions", LEGACY_SCHEMA[1] + " WITHOUT ROWID"),
])
def test_same_columns_with_unknown_constraints_are_not_adopted(tmp_path, table, definition):
    legacy_database(tmp_path)
    path = tmp_path / "projects.sqlite3"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(f"ALTER TABLE {table} RENAME TO original_table")
        db.execute(definition)
        db.execute(f"INSERT INTO {table} SELECT * FROM original_table")
        db.execute("DROP TABLE original_table")
    before = database_state(path)
    with pytest.raises(DesignError) as error:
        Store(tmp_path)
    assert error.value.code == "invalid_database_schema"
    assert database_state(path) == before


@pytest.mark.parametrize("legacy", [False, True])
def test_migration_failure_rolls_back_schema_and_preserves_old_data(tmp_path, monkeypatch, legacy):
    if legacy:
        legacy_database(tmp_path)
    path = tmp_path / "projects.sqlite3"
    before = database_state(path)
    original_connect = Store.connect

    @contextmanager
    def refuse_version_update(self):
        with original_connect(self) as db:
            def authorize(action, first, second, database, source):
                if action == sqlite3.SQLITE_PRAGMA and first == "user_version" and second is not None:
                    return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK
            db.set_authorizer(authorize)
            yield db

    with monkeypatch.context() as patch:
        patch.setattr(Store, "connect", refuse_version_update)
        with pytest.raises(sqlite3.DatabaseError, match="not authorized"):
            Store(tmp_path)
    assert database_state(path) == before
    Store(tmp_path)
    assert database_state(path)[0] == 6


def test_version_one_database_migrates_account_tables_without_changing_design_rows(tmp_path):
    project, _ = legacy_database(tmp_path)
    path = tmp_path / "projects.sqlite3"
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA user_version=1")
    before = database_state(path)
    store = Store(tmp_path)
    after = database_state(path)
    assert after[0] == 6
    assert store.load(project.id).current_version == 7
    assert store.versions(project.id)[0]["version"] == 7
    with store.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM project_members").fetchone()[0] == 0
        assert matches_current_schema(db)
    assert set(before[2]) <= set(after[2])


def test_version_two_database_adds_task_tables_without_changing_account_or_design_rows(tmp_path):
    project, _ = legacy_database(tmp_path)
    path = tmp_path / "projects.sqlite3"
    with closing(sqlite3.connect(path)) as db, db:
        for statement in SCHEMA_V2:
            db.execute(statement)
        db.execute("INSERT INTO users VALUES (?,?,?,?,?)", ("user-1", "owner", "hash", 1, project.created_at))
        db.execute("INSERT INTO project_members VALUES (?,?,?)", (project.id, "user-1", "owner"))
        db.execute("PRAGMA user_version=2")
    before = database_state(path)
    with closing(sqlite3.connect(path)) as db:
        assert matches_schema_v2(db)
    store = Store(tmp_path)
    after = database_state(path)
    assert after[0] == 6
    assert set(before[2]) <= set(after[2])
    assert store.load(project.id).current_version == 7
    assert store.project_role(project.id, "user-1") == "owner"
    with store.connect() as db:
        assert matches_current_schema(db)


def test_version_three_database_adds_analysis_runs_without_changing_existing_rows(tmp_path):
    project, _ = legacy_database(tmp_path)
    path = tmp_path / "projects.sqlite3"
    with closing(sqlite3.connect(path)) as db, db:
        for statement in SCHEMA_V2:
            db.execute(statement)
        db.execute("INSERT INTO users VALUES (?,?,?,?,?)", ("user-1", "owner", "hash", 1, project.created_at))
        db.execute("INSERT INTO project_members VALUES (?,?,?)", (project.id, "user-1", "owner"))
        for statement in SCHEMA_V3:
            db.execute(statement)
        db.execute("PRAGMA user_version=3")
    before = database_state(path)
    with closing(sqlite3.connect(path)) as db:
        assert matches_schema_v3(db)
    store = Store(tmp_path)
    after = database_state(path)
    assert after[0] == 6
    assert set(before[2]) <= set(after[2])
    assert store.load(project.id).current_version == 7
    assert store.project_role(project.id, "user-1") == "owner"
    with store.connect() as db:
        assert matches_current_schema(db)


def test_version_four_database_adds_analysis_kind_without_changing_existing_rows(tmp_path):
    project, _ = legacy_database(tmp_path)
    path = tmp_path / "projects.sqlite3"
    with closing(sqlite3.connect(path)) as db, db:
        for statement in SCHEMA_V2:
            db.execute(statement)
        db.execute("INSERT INTO users VALUES (?,?,?,?,?)", ("user-1", "owner", "hash", 1, project.created_at))
        db.execute("INSERT INTO project_members VALUES (?,?,?)", (project.id, "user-1", "owner"))
        for statement in SCHEMA_V3:
            db.execute(statement)
        for statement in SCHEMA_V4:
            db.execute(statement)
        db.execute("INSERT INTO analysis_runs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   ("run-1", project.id, "user-1", 7, "completed", "{}", "a" * 64, "{}", "{}", None, 0,
                    project.created_at, project.created_at))
        db.execute("PRAGMA user_version=4")
    before = database_state(path)
    with closing(sqlite3.connect(path)) as db:
        assert matches_schema_v4(db)
    store = Store(tmp_path)
    after = database_state(path)
    assert after[0] == 6
    assert before[1] == "delete" and after[1] == "wal"
    with store.connect() as db:
        assert db.execute("SELECT analysis_type FROM analysis_runs WHERE id='run-1'").fetchone() == ("dynamics",)
        assert db.execute("SELECT version FROM projects WHERE id=?", (project.id,)).fetchone() == (7,)
        assert db.execute("SELECT result_json FROM analysis_runs WHERE id='run-1'").fetchone() == ("{}",)
        assert matches_current_schema(db)


@pytest.mark.parametrize(("raw", "expected"), [("not JSON", "invalid_snapshot"), ("[]", "invalid_snapshot"), ("null", "invalid_snapshot"), ('{"schema_version":"2.0","id":"migration-fixture-project","current_version":true}', "unsupported_schema")])
def test_invalid_or_second_schema_is_rejected(tmp_path, raw, expected):
    project, _ = legacy_database(tmp_path)
    store = Store(tmp_path)
    with store.connect() as db:
        db.execute("UPDATE versions SET data=?", (raw,))
    for read in (store.load_raw, store.load):
        with pytest.raises(DesignError) as error:
            read(project.id)
        assert error.value.code == expected


@pytest.mark.parametrize("version", [1, 3])
def test_save_rejects_reusing_or_skipping_versions_without_changes(tmp_path, version):
    store = Store(tmp_path)
    project = default_project()
    store.save(project, 0, store.artifacts / "v1", "Initial")
    before = database_state(store.database)
    project.current_version = version
    with pytest.raises(DesignError) as error:
        store.save(project, 1, store.artifacts / "next", "Invalid transition")
    assert error.value.code == "version_conflict"
    assert database_state(store.database) == before


