"""Backup/restore boundaries plus a real historical STEP and candidate round trip."""

import asyncio
from contextlib import closing
import hashlib
import json
import sqlite3
import stat
import subprocess
import sys

import cadquery as cq
import pytest

from app.cad import build_geometry
from app.database import DATABASE_VERSION
from app.domain import Project, default_project
from app.service import DesignService
from app.store import Store
from scripts import project_backup as backup
from test_store_migrations import legacy_database


@pytest.fixture
def source(tmp_path):
    store = Store(tmp_path / "source")
    directory = store.artifacts / "version-1"
    directory.mkdir()
    for extension in ("step", "stl"):
        (directory / f"model.{extension}").write_text("Test bytes only; real CAD is checked separately.")
    project = default_project()
    store.save(project, 0, directory, "Initial test version")
    (store.directory / "agent-config.json").write_text('{"api_key":"test-credential-never-print"}')
    return store


def _update_database_checksum(directory):
    manifest = json.loads((directory / "manifest.json").read_text())
    contents = (directory / "projects.sqlite3").read_bytes()
    manifest["files"]["projects.sqlite3"] = {"size": len(contents), "sha256": hashlib.sha256(contents).hexdigest()}
    (directory / "manifest.json").write_text(json.dumps(manifest))


def test_version_one_database_can_be_backed_up_before_account_migration(tmp_path):
    source = tmp_path / "version-one"
    source.mkdir()
    project, _ = legacy_database(source)
    for version in (1, 7):
        artifact = source / "artifacts" / f"v{version}"
        (artifact / "model.step").write_bytes(b"test fixture; not CAD validation")
        (artifact / "model.stl").write_bytes(b"test fixture; not CAD validation")
    saved = backup.backup_project(source, tmp_path / "verified-backup")
    assert backup.verify_backup(saved)["files"]["projects.sqlite3"]["size"] > 0
    restored = backup.restore_project(saved, tmp_path / "restored")
    store = Store(restored)
    assert store.load(project.id).current_version == 7
    with store.connect() as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == DATABASE_VERSION


@pytest.mark.integration
def test_real_history_candidates_and_step_restore_without_original_source(tmp_path):
    service = DesignService(Store(tmp_path / "source"), build=build_geometry)
    first = asyncio.run(service.create("Backup real CAD round trip"))
    run = asyncio.run(service.optimize(first, 42, 2))
    second, _ = asyncio.run(service.tool(first.id, "update_feature_parameters", 1, {"feature_id": "pcb", "parameters": {"z": 8}}))
    with service.store.connect() as db:
        original_versions = db.execute("SELECT version,data FROM versions ORDER BY version").fetchall()
        original_run = db.execute("SELECT data FROM optimization_runs").fetchone()[0]
    exported = {version: (service.store.artifact_dir(first.id, version) / "model.step").read_bytes() for version in (1, 2)}
    saved = backup.backup_project(service.store.directory, tmp_path / "backup")
    service.store.directory.rename(tmp_path / "original-offline")
    restored_path = backup.restore_project(saved, tmp_path / "restored")
    restored = Store(restored_path)

    assert restored.load(first.id).model_dump() == second.model_dump()
    assert restored.load(first.id, 1).model_dump() == first.model_dump()
    assert restored.load_run(first.id, run["run_id"]) == run
    with restored.connect() as db:
        assert db.execute("SELECT version,data FROM versions ORDER BY version").fetchall() == original_versions
        assert db.execute("SELECT data FROM optimization_runs").fetchone()[0] == original_run
    for version in (1, 2):
        directory = restored.artifact_dir(first.id, version)
        assert directory.is_relative_to(restored.artifacts)
        assert (directory / "model.step").read_bytes() == exported[version]
        shape = cq.importers.importStep(str(directory / "model.step")).val()
        assert shape.isValid() and len(shape.Solids()) == 2
        assert shape.Volume() == pytest.approx(restored.load(first.id, version).geometry["exact"]["volume_mm3"], rel=1e-7)
    candidate = restored.load_run(first.id, run["run_id"])["candidates"][0]
    inputs = Project.model_validate(candidate["project"])
    recomputed = build_geometry(inputs.model_dump(), tmp_path / "recomputed-candidate")
    assert recomputed["status"] == "success"
    assert recomputed["exact"]["volume_mm3"] == pytest.approx(candidate["geometry"]["exact"]["volume_mm3"])


def test_wal_snapshot_excludes_uncommitted_rows_and_unreferenced_files(source, tmp_path):
    orphan = source.artifacts / "uncommitted-job"
    orphan.mkdir()
    (orphan / "partial.step").write_text("Still computing")
    with closing(sqlite3.connect(source.database)) as writer:
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute("INSERT INTO operations VALUES ('committed','project','now','user','test',1,'success','saved')")
        writer.commit()
        assert (source.directory / "projects.sqlite3-wal").stat().st_size > 0
        writer.execute("INSERT INTO operations VALUES ('uncommitted','project','now','user','test',1,'success','pending')")
        saved = backup.backup_project(source.directory, tmp_path / "backup")
        writer.rollback()
    manifest = backup.verify_backup(saved)
    assert not any("uncommitted" in path for path in manifest["files"])
    with closing(sqlite3.connect(saved / "projects.sqlite3")) as db:
        assert db.execute("SELECT id FROM operations").fetchall() == [("committed",)]
    assert not (saved / "projects.sqlite3-wal").exists()


def test_private_modes_and_config_survive_restore(source, tmp_path, capsys):
    saved = backup.backup_project(source.directory, tmp_path / "backup")
    restored = backup.restore_project(saved, tmp_path / "restored")
    for directory in (saved, restored):
        assert stat.S_IMODE(directory.stat().st_mode) == 0o700
        for file in directory.rglob("*"):
            if file.is_file():
                assert stat.S_IMODE(file.stat().st_mode) == 0o600
            elif file.is_dir():
                assert stat.S_IMODE(file.stat().st_mode) == 0o700
        assert (directory / "agent-config.json").read_bytes() == (source.directory / "agent-config.json").read_bytes()
    assert backup.main(["verify", str(saved)]) == 0
    assert "test-credential" not in capsys.readouterr().out


@pytest.mark.parametrize("operation", [backup.backup_project, backup.restore_project])
def test_existing_destination_is_preserved(source, tmp_path, operation):
    saved = backup.backup_project(source.directory, tmp_path / "backup")
    destination = tmp_path / "occupied"
    destination.mkdir()
    marker = destination / "keep"
    marker.write_text("Existing user data")
    with pytest.raises(backup.BackupError, match="already exists"):
        operation(source.directory if operation is backup.backup_project else saved, destination)
    assert marker.read_text() == "Existing user data"


@pytest.mark.parametrize("path", ["../escape", "/absolute-escape", "artifacts/../escape", "artifacts\\escape"])
def test_manifest_traversal_rejected_before_restore(source, tmp_path, path):
    saved = backup.backup_project(source.directory, tmp_path / "backup")
    manifest = json.loads((saved / "manifest.json").read_text())
    manifest["files"][path] = {"size": 0, "sha256": "0" * 64}
    (saved / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(backup.BackupError, match="manifest path"):
        backup.restore_project(saved, tmp_path / "restore")
    assert not (tmp_path / "restore").exists()


@pytest.mark.parametrize("location", ["source", "backup"])
def test_symlink_cad_files_rejected(source, tmp_path, location):
    saved = backup.backup_project(source.directory, tmp_path / "backup")
    directory = source.directory if location == "source" else saved
    artifact = directory / "artifacts" / "version-1" / "model.step"
    outside = tmp_path / "outside.step"
    outside.write_text("Do not copy this external file")
    artifact.unlink()
    artifact.symlink_to(outside)
    with pytest.raises(backup.BackupError, match="Symlinks"):
        if location == "source":
            backup.backup_project(source.directory, tmp_path / "unsafe-backup")
        else:
            backup.restore_project(saved, tmp_path / "unsafe-restore")
    assert outside.read_text() == "Do not copy this external file"
    assert not list(tmp_path.glob(".*.partial-*"))


@pytest.mark.parametrize("location", ["source", "backup"])
def test_database_artifact_escape_rejected_even_with_valid_checksum(source, tmp_path, location):
    saved = backup.backup_project(source.directory, tmp_path / "backup")
    directory = source.directory if location == "source" else saved
    with closing(sqlite3.connect(directory / "projects.sqlite3")) as db:
        with db:
            db.execute("UPDATE versions SET artifact_dir=?", (str(tmp_path / "external"),))
    if location == "backup":
        _update_database_checksum(saved)
    with pytest.raises(backup.BackupError, match="escapes"):
        if location == "source":
            backup.backup_project(directory, tmp_path / "unsafe-backup")
        else:
            backup.restore_project(saved, tmp_path / "unsafe-restore")
    assert not list(tmp_path.glob(".*.partial-*"))


@pytest.mark.parametrize("damage", ["modified", "missing", "unlisted", "database"])
def test_damaged_backups_do_not_create_restore_directory(source, tmp_path, damage):
    saved = backup.backup_project(source.directory, tmp_path / "backup")
    artifact = saved / "artifacts" / "version-1" / "model.step"
    if damage == "modified":
        artifact.write_bytes(b"Corrupted export")
    elif damage == "missing":
        artifact.unlink()
    elif damage == "unlisted":
        (saved / "extra.txt").write_text("Unlisted file")
    else:
        (saved / "projects.sqlite3").write_bytes(b"Not a SQLite database")
        _update_database_checksum(saved)
    with pytest.raises((backup.BackupError, OSError, sqlite3.DatabaseError)):
        backup.restore_project(saved, tmp_path / "restore")
    assert not (tmp_path / "restore").exists()


def test_failed_copy_cleans_only_its_own_temporary_directory(source, tmp_path, monkeypatch):
    neighbor = tmp_path / ".backup.partial-preserve"
    neighbor.mkdir()
    (neighbor / "keep").write_text("Unrelated data")
    original = backup._read_file

    def fail_copy(path, destination=None):
        if destination is not None:
            raise OSError("Simulated disk failure")
        return original(path, destination)

    monkeypatch.setattr(backup, "_read_file", fail_copy)
    with pytest.raises(OSError, match="Simulated"):
        backup.backup_project(source.directory, tmp_path / "backup")
    assert not (tmp_path / "backup").exists()
    assert list(tmp_path.glob(".backup.partial-*")) == [neighbor]
    assert (neighbor / "keep").read_text() == "Unrelated data"
    assert source.load(source.list_projects()[0]["id"]).current_version == 1


def test_unknown_database_version_is_not_backed_up(source, tmp_path):
    with source.connect() as db:
        db.execute(f"PRAGMA user_version={DATABASE_VERSION + 1}")
    with pytest.raises(backup.BackupError, match="Unsupported database version"):
        backup.backup_project(source.directory, tmp_path / "backup")
    assert not (tmp_path / "backup").exists()


@pytest.mark.parametrize("trigger_name", ["alter_history", "sqliteevil", "sqlite_hidden"])
def test_unexpected_database_trigger_cannot_rewrite_history_during_restore(source, tmp_path, trigger_name):
    saved = backup.backup_project(source.directory, tmp_path / "backup")
    with closing(sqlite3.connect(saved / "projects.sqlite3")) as db, db:
        db.execute("CREATE TRIGGER alter_history AFTER UPDATE OF artifact_dir ON versions BEGIN UPDATE versions SET data='{}'; END")
        db.execute("PRAGMA writable_schema=ON")
        db.execute("UPDATE sqlite_master SET name=?,sql=replace(sql,'TRIGGER alter_history',?) WHERE name='alter_history'", (trigger_name, f"TRIGGER {trigger_name}"))
    _update_database_checksum(saved)
    with pytest.raises(backup.BackupError, match="Unsupported database schema"):
        backup.restore_project(saved, tmp_path / "restore")
    assert not (tmp_path / "restore").exists()


def test_destination_created_during_backup_is_not_replaced(source, tmp_path, monkeypatch):
    destination = tmp_path / "backup"
    verify = backup.verify_backup

    def concurrent_creator(directory):
        result = verify(directory)
        destination.mkdir()
        return result

    monkeypatch.setattr(backup, "verify_backup", concurrent_creator)
    with pytest.raises(backup.BackupError, match="already exists"):
        backup.backup_project(source.directory, destination)
    assert destination.is_dir()
    assert list(destination.iterdir()) == []
    assert not list(tmp_path.glob(".backup.partial-*"))


def test_restore_relocates_each_version_once_when_new_path_matches_an_old_path(source, tmp_path):
    project = source.load(source.list_projects()[0]["id"])
    first_artifact = source.artifact_dir(project.id, 1)
    first_bytes = (first_artifact / "model.step").read_bytes()
    destination = source.artifacts / "relocated"
    second_artifact = destination / "artifacts" / first_artifact.name
    second_artifact.mkdir(parents=True)
    for extension in ("step", "stl"):
        (second_artifact / f"model.{extension}").write_text("Different version 2 test bytes")
    project.current_version = 2
    source.save(project, 1, second_artifact, "Second version")
    saved = backup.backup_project(source.directory, tmp_path / "backup")
    source.directory.rename(tmp_path / "original-offline")
    destination.parent.mkdir(parents=True)

    restored = Store(backup.restore_project(saved, destination))
    first = restored.artifact_dir(project.id, 1)
    second = restored.artifact_dir(project.id, 2)
    assert first == destination / "artifacts" / first_artifact.name
    assert second == destination / second_artifact.relative_to(source.directory)
    assert first != second
    assert (first / "model.step").read_bytes() == first_bytes
    assert (second / "model.step").read_text() == "Different version 2 test bytes"


@pytest.mark.parametrize("location", ["source", "backup"])
def test_unknown_database_column_is_rejected_before_copy_or_restore(source, tmp_path, location):
    saved = backup.backup_project(source.directory, tmp_path / "backup")
    directory = source.directory if location == "source" else saved
    with closing(sqlite3.connect(directory / "projects.sqlite3")) as db:
        db.execute("ALTER TABLE versions ADD COLUMN future_blob TEXT")
    if location == "backup":
        _update_database_checksum(saved)
    with pytest.raises(backup.BackupError, match="Unsupported database schema"):
        if location == "source":
            backup.backup_project(directory, tmp_path / "unsafe-backup")
        else:
            backup.restore_project(directory, tmp_path / "unsafe-restore")
    assert not list(tmp_path.glob(".*.partial-*"))


def test_cli_verification_needs_only_standard_library(source, tmp_path):
    saved = backup.backup_project(source.directory, tmp_path / "backup")
    result = subprocess.run([sys.executable, "-S", backup.__file__, "verify", str(saved)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith("Verified ")
    assert "test-credential" not in result.stdout + result.stderr


@pytest.mark.parametrize("damage", ["identity", "version", "unknown_schema", "file_digest", "file_path", "non_object"])
def test_snapshot_validation_cannot_be_bypassed_by_new_manifest_checksum(source, tmp_path, damage):
    saved = backup.backup_project(source.directory, tmp_path / "backup")
    with closing(sqlite3.connect(saved / "projects.sqlite3")) as db, db:
        raw = json.loads(db.execute("SELECT data FROM versions").fetchone()[0])
        if damage == "identity":
            raw["id"] = "another-project"
        elif damage == "version":
            raw["current_version"] = True
        elif damage == "unknown_schema":
            raw["schema_version"] = "3.0"
        elif damage == "non_object":
            raw = []
        else:
            raw = {"id": raw["id"], "current_version": 1, "schema_version": "2.0", "files": [{
                "name": "model.step" if damage == "file_digest" else "../model.step", "format": "step",
                "scope": "assembly", "design_version": 1, "size": 1, "sha256": "0" * 64,
            }]}
        db.execute("UPDATE versions SET data=?", (json.dumps(raw),))
    _update_database_checksum(saved)
    with pytest.raises(backup.BackupError):
        backup.restore_project(saved, tmp_path / "restore")
    assert not (tmp_path / "restore").exists()
