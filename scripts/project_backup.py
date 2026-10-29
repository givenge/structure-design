"""Verified, private directory backups of v1/v2 project snapshots and their files."""

import argparse
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import sqlite3
import stat
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.database import DATABASE_VERSION, matches_known_schema
from app.artifact_files import snapshot_files


class BackupError(ValueError):
    pass


def _directory(path):
    path = Path(path)
    if path.is_symlink() or not path.is_dir():
        raise BackupError("Expected a directory, not a symlink")
    return path.resolve()


def _relative(value):
    if not isinstance(value, str) or not value or "\\" in value:
        raise BackupError("Invalid manifest path")
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or path.as_posix() != value:
        raise BackupError("Invalid manifest path")
    return Path(value)


def _files(directory):
    for path in sorted(directory.iterdir()):
        mode = path.lstat().st_mode
        if stat.S_ISDIR(mode):
            yield from _files(path)
        elif stat.S_ISREG(mode):
            yield path
        else:
            raise BackupError("Symlinks and special files are not supported")


def _check_path(root, relative, *, directory=False):
    path = root
    for part in relative.parts:
        path = path / part
        if path.is_symlink():
            raise BackupError("Symlinks are not supported")
    mode = path.stat().st_mode
    if not (stat.S_ISDIR(mode) if directory else stat.S_ISREG(mode)):
        raise BackupError("Referenced file or directory has an invalid type")
    return path


def _read_file(path, destination=None):
    digest = hashlib.sha256()
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as source:
        before = os.fstat(source.fileno())
        if not stat.S_ISREG(before.st_mode):
            raise BackupError("Expected a regular file")
        output = None
        try:
            if destination is not None:
                missing = []
                parent = destination.parent
                while not parent.exists():
                    missing.append(parent)
                    parent = parent.parent
                for parent in reversed(missing):
                    parent.mkdir(mode=0o700)
                output = os.fdopen(os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb")
            while chunk := source.read(1024 * 1024):
                digest.update(chunk)
                if output is not None:
                    output.write(chunk)
            after = os.fstat(source.fileno())
            if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                raise BackupError("A file changed while it was being copied; retry the backup")
        finally:
            if output is not None:
                output.close()
    return {"size": before.st_size, "sha256": digest.hexdigest()}


def _database_paths(database, source_directory):
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise BackupError("Database integrity check failed")
        if db.execute("PRAGMA user_version").fetchone()[0] not in (0, 1, 2, 3, 4, 5, DATABASE_VERSION):
            raise BackupError("Unsupported database version; update the backup tool before continuing")
        if not matches_known_schema(db):
            raise BackupError("Unsupported database schema")
        if db.execute("SELECT 1 FROM projects p LEFT JOIN versions v ON v.project_id=p.id AND v.version=p.version WHERE v.project_id IS NULL LIMIT 1").fetchone():
            raise BackupError("Database has a missing current design version")
        paths, required = {}, {}
        for project_id, version, raw, value in db.execute("SELECT project_id,version,data,artifact_dir FROM versions"):
            if not isinstance(value, str):
                raise BackupError("Invalid artifact directory")
            path = Path(value)
            if not path.is_absolute() or ".." in path.parts or str(path) != value:
                raise BackupError("Artifact directory must be an absolute path without traversal")
            try:
                relative = path.relative_to(source_directory)
            except ValueError:
                raise BackupError("Artifact directory escapes the project store") from None
            if len(relative.parts) < 2 or relative.parts[0] != "artifacts":
                raise BackupError("Artifact directory escapes the artifacts directory")
            paths[value] = relative
            try:
                snapshot = json.loads(raw)
                if not isinstance(snapshot, dict) or snapshot.get("id") != project_id or type(snapshot.get("current_version")) is not int or snapshot["current_version"] != version or version < 1:
                    raise ValueError("Snapshot identity does not match its stored version")
                for name, record in snapshot_files(snapshot).items():
                    file = relative / name
                    if file in required and required[file] is not None and record is not None and required[file] != record:
                        raise ValueError("Versions disagree about a shared file")
                    required[file] = record if record is not None else required.get(file)
            except (TypeError, ValueError):
                raise BackupError("Invalid design snapshot or version-bound file index") from None
    return paths, required


def _payload_files(root, paths, required, include_config):
    files = {Path("projects.sqlite3")}
    for relative in paths.values():
        directory = _check_path(root, relative, directory=True)
        files.update(path.relative_to(root) for path in _files(directory))
    for relative, expected in required.items():
        file = _check_path(root, relative)
        if file.stat().st_size == 0:
            raise BackupError("A committed version has an empty CAD export")
        if expected is not None and _read_file(file) != expected:
            raise BackupError("CAD export does not match its design snapshot")
    if include_config:
        _check_path(root, Path("agent-config.json"))
        files.add(Path("agent-config.json"))
    return files


def _artifact_directories(root, paths):
    for relative in paths.values():
        directory = root
        for part in relative.parts:
            directory = directory / part
            directory.mkdir(mode=0o700, exist_ok=True)


def _destination(source, destination):
    destination = Path(destination).absolute()
    if destination.exists() or destination.is_symlink():
        raise BackupError("Destination already exists; choose a new directory")
    destination = _directory(destination.parent) / destination.name
    if destination.is_relative_to(source):
        raise BackupError("Destination must be outside the source directory")
    return destination


def _publish(temporary, destination):
    # Reserve the name exclusively so a concurrent creator cannot be overwritten.
    try:
        destination.mkdir(mode=0o700)
    except FileExistsError:
        raise BackupError("Destination already exists; choose a new directory") from None
    reservation = destination.stat()
    try:
        temporary.rename(destination)
    except BaseException:
        if destination.stat(follow_symlinks=False) == reservation:
            destination.rmdir()
        raise


def backup_project(source, destination):
    source = _directory(source)
    destination = _destination(source, destination)
    database = _check_path(source, Path("projects.sqlite3"))
    # SQLite may read these beside the database; never let a sidecar escape through a symlink.
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = source / (database.name + suffix)
        if sidecar.exists() or sidecar.is_symlink():
            _check_path(source, Path(sidecar.name))
    with tempfile.TemporaryDirectory(prefix=f".{destination.name}.partial-", dir=destination.parent) as name:
        temporary = Path(name)
        snapshot = temporary / database.name
        with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as live:
            with closing(sqlite3.connect(snapshot)) as target:
                live.backup(target)
                target.execute("PRAGMA journal_mode=DELETE")
        snapshot.chmod(0o600)
        paths, required = _database_paths(snapshot, source)
        _artifact_directories(temporary, paths)
        include_config = (source / "agent-config.json").exists() or (source / "agent-config.json").is_symlink()
        files = {database.name: _read_file(snapshot)}
        for relative in sorted(_payload_files(source, paths, required, include_config) - {Path(database.name)}):
            files[relative.as_posix()] = _read_file(_check_path(source, relative), temporary / relative)
        manifest = {
            "format_version": 1,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "source_directory": str(source),
            "files": files,
        }
        manifest_path = temporary / "manifest.json"
        with os.fdopen(os.open(manifest_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as stream:
            json.dump(manifest, stream, ensure_ascii=False, indent=2)
        verify_backup(temporary)
        _publish(temporary, destination)
    return destination


def verify_backup(directory):
    directory = _directory(directory)
    manifest_path = _check_path(directory, Path("manifest.json"))
    with manifest_path.open() as stream:
        manifest = json.load(stream)
    if not isinstance(manifest, dict) or manifest.get("format_version") != 1 or not isinstance(manifest.get("files"), dict):
        raise BackupError("Invalid or unsupported backup manifest")
    source_value = manifest.get("source_directory")
    if not isinstance(source_value, str):
        raise BackupError("Invalid source directory in manifest")
    source = Path(source_value)
    if not source.is_absolute() or ".." in source.parts or str(source) != source_value:
        raise BackupError("Invalid source directory in manifest")
    files = manifest["files"]
    for name, expected in files.items():
        relative = _relative(name)
        if name == "manifest.json" or not isinstance(expected, dict) or set(expected) != {"size", "sha256"}:
            raise BackupError("Invalid file record in manifest")
        if type(expected["size"]) is not int or expected["size"] < 0 or not isinstance(expected["sha256"], str) or len(expected["sha256"]) != 64:
            raise BackupError("Invalid file checksum in manifest")
        if _read_file(_check_path(directory, relative)) != expected:
            raise BackupError("Backup file checksum mismatch")
    actual = {path.relative_to(directory).as_posix() for path in _files(directory)} - {"manifest.json"}
    if actual != files.keys() or "projects.sqlite3" not in files:
        raise BackupError("Backup contains missing or unlisted files")
    paths, required = _database_paths(directory / "projects.sqlite3", source)
    expected_files = _payload_files(directory, paths, required, "agent-config.json" in files)
    if {path.as_posix() for path in expected_files} != files.keys():
        raise BackupError("Backup contains files outside committed artifact directories")
    return manifest


def restore_project(backup, destination):
    backup = _directory(backup)
    destination = _destination(backup, destination)
    manifest = verify_backup(backup)
    with tempfile.TemporaryDirectory(prefix=f".{destination.name}.partial-", dir=destination.parent) as name:
        temporary = Path(name)
        for relative, expected in manifest["files"].items():
            path = _relative(relative)
            if _read_file(_check_path(backup, path), temporary / path) != expected:
                raise BackupError("Backup changed during restore")
        snapshot = temporary / "projects.sqlite3"
        paths, required = _database_paths(snapshot, Path(manifest["source_directory"]))
        _artifact_directories(temporary, paths)
        with closing(sqlite3.connect(snapshot)) as db:
            versions = db.execute("SELECT project_id,version,artifact_dir FROM versions").fetchall()
            with db:
                for project_id, version, previous in versions:
                    db.execute("UPDATE versions SET artifact_dir=? WHERE project_id=? AND version=?", (str(destination / paths[previous]), project_id, version))
        _database_paths(snapshot, destination)
        (temporary / "artifacts").mkdir(exist_ok=True, mode=0o700)
        _publish(temporary, destination)
    return destination


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("backup", "restore", "verify"):
        subparser = commands.add_parser(command)
        subparser.add_argument("source", type=Path)
        if command != "verify":
            subparser.add_argument("destination", type=Path)
    arguments = parser.parse_args(argv)
    try:
        if arguments.command == "verify":
            manifest = verify_backup(arguments.source)
            print(f"Verified {len(manifest['files'])} files")
        else:
            operation = backup_project if arguments.command == "backup" else restore_project
            print(f"Completed: {operation(arguments.source, arguments.destination)}")
    except (BackupError, OSError, sqlite3.Error, json.JSONDecodeError) as exc:
        message = str(exc) if isinstance(exc, BackupError) else type(exc).__name__
        print(f"Backup operation failed: {message}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
