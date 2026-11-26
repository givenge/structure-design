import json
import re
import shutil
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from .database import (DATABASE_VERSION, SCHEMA_V1, SCHEMA_V2, SCHEMA_V3, SCHEMA_V4, SCHEMA_V5, SCHEMA_V6,
                       matches_current_schema, matches_schema_v1, matches_schema_v2, matches_schema_v3,
                       matches_schema_v4, matches_schema_v5)
from .artifact_files import file_record, snapshot_files
from .domain import Project, now


class DesignError(Exception):
    def __init__(self, code: str, message: str, status: int = 422, **details):
        self.code, self.message, self.status, self.details = code, message, status, details
        super().__init__(message)


def _migrate_database(db):
    with db:
        db.execute("BEGIN IMMEDIATE")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version == DATABASE_VERSION:
            if not matches_current_schema(db):
                raise DesignError("invalid_database_schema", "数据库结构与当前版本不匹配；未执行迁移", 500)
            return
        if version == 2:
            if not matches_schema_v2(db):
                raise DesignError("invalid_database_schema", "数据库结构与已知版本不匹配；未执行迁移", 500)
            for statement in SCHEMA_V3:
                db.execute(statement)
            for statement in SCHEMA_V4:
                db.execute(statement)
            for statement in SCHEMA_V5:
                db.execute(statement)
            for statement in SCHEMA_V6:
                db.execute(statement)
            db.execute(f"PRAGMA user_version={DATABASE_VERSION}")
            return
        if version == 3:
            if not matches_schema_v3(db):
                raise DesignError("invalid_database_schema", "数据库结构与已知版本不匹配；未执行迁移", 500)
            for statement in SCHEMA_V4:
                db.execute(statement)
            for statement in SCHEMA_V5:
                db.execute(statement)
            for statement in SCHEMA_V6:
                db.execute(statement)
            db.execute(f"PRAGMA user_version={DATABASE_VERSION}")
            return
        if version == 4:
            if not matches_schema_v4(db):
                raise DesignError("invalid_database_schema", "数据库结构与已知版本不匹配；未执行迁移", 500)
            for statement in SCHEMA_V5:
                db.execute(statement)
            for statement in SCHEMA_V6:
                db.execute(statement)
            db.execute(f"PRAGMA user_version={DATABASE_VERSION}")
            return
        if version == 5:
            if not matches_schema_v5(db):
                raise DesignError("invalid_database_schema", "数据库结构与已知版本不匹配；未执行迁移", 500)
            for statement in SCHEMA_V6:
                db.execute(statement)
            db.execute(f"PRAGMA user_version={DATABASE_VERSION}")
            return
        if version not in (0, 1):
            raise DesignError("unsupported_database_version", f"数据库结构版本 {version} 不受当前程序支持", 500)
        has_schema = db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
        if has_schema:
            if not matches_schema_v1(db):
                raise DesignError("invalid_database_schema", "未版本化数据库结构与已知旧版不匹配；未执行迁移", 500)
        else:
            for statement in SCHEMA_V1:
                db.execute(statement)
        for statement in SCHEMA_V2:
            db.execute(statement)
        for statement in SCHEMA_V3:
            db.execute(statement)
        for statement in SCHEMA_V4:
            db.execute(statement)
        for statement in SCHEMA_V5:
            db.execute(statement)
        for statement in SCHEMA_V6:
            db.execute(statement)
        db.execute(f"PRAGMA user_version={DATABASE_VERSION}")


def _validate_files(snapshot, directory):
    try:
        records = snapshot_files(snapshot)
    except ValueError:
        raise DesignError("invalid_snapshot", "设计快照的文件索引无效", 500) from None
    for name, expected in records.items():
        try:
            actual = file_record(directory / name)
            matches = actual == expected if expected is not None else actual["size"] > 0
        except (ValueError, OSError):
            matches = False
        if not matches:
            raise DesignError("invalid_artifact", "工程文件与设计快照的校验信息不符", 409)


class Store:
    def __init__(self, directory: Path):
        self.directory = directory.resolve()
        self.directory.mkdir(parents=True, exist_ok=True)
        self.artifacts = self.directory / "artifacts"
        self.artifacts.mkdir(exist_ok=True)
        self.database = self.directory / "projects.sqlite3"
        with self.connect() as db:
            _migrate_database(db)
            db.execute("PRAGMA journal_mode=WAL")

    @contextmanager
    def connect(self):
        database = sqlite3.connect(self.database, timeout=15)
        database.execute("PRAGMA foreign_keys=ON")
        try:
            with database:
                yield database
        finally:
            database.close()

    def load_raw(self, project_id: str, version: int | None = None) -> str:
        with self.connect() as db:
            if version is None:
                row = db.execute("SELECT version FROM projects WHERE id=?", (project_id,)).fetchone()
                if not row:
                    raise DesignError("not_found", "项目不存在", 404)
                version = row[0]
            row = db.execute("SELECT data FROM versions WHERE project_id=? AND version=?", (project_id, version)).fetchone()
            if not row:
                raise DesignError("not_found", "设计版本不存在", 404)
            try:
                snapshot = json.loads(row[0])
            except (TypeError, ValueError):
                raise DesignError("invalid_snapshot", "设计快照不是有效 JSON", 500) from None
            if not isinstance(snapshot, dict):
                raise DesignError("invalid_snapshot", "设计快照必须是 JSON 对象", 500)
            if snapshot.get("schema_version") != "1.0":
                raise DesignError("unsupported_schema", "不支持该设计快照版本", 409)
            if snapshot.get("id") != project_id or type(snapshot.get("current_version")) is not int or snapshot["current_version"] != version:
                raise DesignError("invalid_snapshot", "设计快照与存储版本不一致", 500)
            return row[0]

    def load(self, project_id: str, version: int | None = None) -> Project:
        raw = self.load_raw(project_id, version)
        try:
            project = Project.model_validate_json(raw)
        except ValueError:
            raise DesignError("invalid_snapshot", "设计快照不符合 v1 契约", 500) from None
        reports = (project.geometry or {}).get("sketch_reports", [])
        report_ids = [report.get("sketch_id") for report in reports if isinstance(report, dict)] if isinstance(reports, list) else []
        without_geometry = not project.active_features and not project.step_imports and project.geometry is None
        if (not without_geometry and
                (len(report_ids) != len(reports) or len(report_ids) != len(set(report_ids))
                 or set(report_ids) != project.evaluation_sketch_ids)):
            raise DesignError("invalid_snapshot", "草图求解报告与当前项目定义不一致", 500)
        if any(report.get("status") in ("contradictory", "invalid_geometry") for report in reports):
            raise DesignError("invalid_snapshot", "有效项目版本不能包含失败的草图求解结果", 500)
        if (project.step_imports or (project.geometry or {}).get("part_fdm_exports")
                or (project.geometry or {}).get("part_cnc_exports")
                or (project.geometry or {}).get("part_sheet_exports")):
            _validate_files(project.model_dump(mode="json"), self.artifact_dir(project_id, project.current_version))
        return project

    def assert_version(self, project_id: str, expected_version: int) -> Project:
        project = self.load(project_id)
        if project.current_version != expected_version:
            raise DesignError("version_conflict", "设计已被其他操作修改，请加载最新版本", 409, current_version=project.current_version)
        return project

    def save(self, project: Project, expected_version: int, artifact_dir: Path, message: str,
             owner_id: str | None = None, audit=None, task_context=None):
        if type(expected_version) is not int or expected_version < 0 or type(project.current_version) is not int or project.current_version != expected_version + 1:
            raise DesignError("version_conflict", "新设计版本必须是来源版本的下一版本", 409)
        artifact_dir = artifact_dir.resolve()
        if not artifact_dir.is_relative_to(self.artifacts) or artifact_dir == self.artifacts:
            raise DesignError("invalid_artifact", "工程文件路径无效", 500)
        if not artifact_dir.is_dir():
            if project.geometry is not None or project.step_imports or artifact_dir.exists():
                raise DesignError("invalid_artifact", "工程文件路径无效", 500)
            try:
                artifact_dir.mkdir()
            except OSError:
                raise DesignError("invalid_artifact", "工程文件路径无效", 500) from None
        if (project.step_imports or (project.geometry or {}).get("part_fdm_exports")
                or (project.geometry or {}).get("part_cnc_exports")
                or (project.geometry or {}).get("part_sheet_exports")):
            _validate_files(project.model_dump(mode="json"), artifact_dir)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if expected_version:
                if not db.execute("SELECT 1 FROM projects WHERE id=?", (project.id,)).fetchone():
                    raise DesignError("not_found", "项目不存在", 404)
                if db.execute("SELECT 1 FROM project_archives WHERE project_id=?", (project.id,)).fetchone():
                    raise DesignError("project_archived", "项目已归档；请先恢复后修改", 409)
                active = db.execute("SELECT id FROM design_tasks WHERE project_id=? AND status IN ('queued','running')", (project.id,)).fetchone()
                task_id = task_context[0] if task_context else None
                if active and (task_id is None or active[0] != task_id):
                    raise DesignError("project_busy", "该项目有一个持久任务正在写入；请先暂停或取消任务", 409)
                if task_context:
                    task_id, worker_id, step_key, step_result = task_context
                    lease = db.execute("SELECT status,lease_owner,lease_expires_at,cancel_requested,pause_requested FROM design_tasks WHERE id=? AND project_id=?", (task_id, project.id)).fetchone()
                    if not lease or lease[0] != "running" or lease[1] != worker_id or lease[2] is None or lease[2] <= int(time.time()):
                        raise DesignError("task_lease_lost", "任务写入租约已失效；本次设计未提交", 409)
                    if lease[3] or lease[4]:
                        raise DesignError("task_interrupted", "任务已请求暂停或取消；本次设计未提交", 409)
                    step = db.execute("SELECT status FROM task_steps WHERE task_id=? AND step_key=?", (task_id, step_key)).fetchone()
                    if not step or step[0] != "running":
                        raise DesignError("task_step_invalid", "任务步骤状态不允许提交设计", 409)
            if expected_version == 0:
                try:
                    db.execute("INSERT INTO projects VALUES (?,?)", (project.id, project.current_version))
                except sqlite3.IntegrityError:
                    raise DesignError("version_conflict", "项目已存在", 409)
            else:
                changed = db.execute("UPDATE projects SET version=? WHERE id=? AND version=?", (project.current_version, project.id, expected_version)).rowcount
                if changed != 1:
                    raise DesignError("version_conflict", "计算期间设计已更新；旧结果未覆盖新版本", 409)
            db.execute("INSERT INTO versions VALUES (?,?,?,?,?,?)", (project.id, project.current_version, now(), message, project.model_dump_json(), str(artifact_dir)))
            if owner_id is not None:
                db.execute("INSERT INTO project_members VALUES (?,?,?)", (project.id, owner_id, "owner"))
            if audit:
                actor, tool, status, audit_message = audit
                db.execute("INSERT INTO operations VALUES (?,?,?,?,?,?,?,?)", (str(uuid4()), project.id, now(), actor, tool, project.current_version, status, audit_message))
            if task_context:
                self._complete_task_step(db, task_id, step_key, step_result)
                self._append_task_event(db, task_id, "step_completed", {"step_key": step_key, "design_version": project.current_version})

    @staticmethod
    def _append_task_event(db, task_id, event, data):
        sequence = db.execute("SELECT COALESCE(MAX(sequence),0)+1 FROM task_events WHERE task_id=?", (task_id,)).fetchone()[0]
        db.execute("INSERT INTO task_events VALUES (?,?,?,?,?)", (task_id, sequence, event,
                   json.dumps(data, ensure_ascii=False, allow_nan=False), now()))
        return sequence

    @staticmethod
    def _complete_task_step(db, task_id, step_key, result):
        changed = db.execute("UPDATE task_steps SET status='completed',result_json=?,error_json=NULL,updated_at=? WHERE task_id=? AND step_key=? AND status='running'",
                             (json.dumps(result, ensure_ascii=False, allow_nan=False), now(), task_id, step_key)).rowcount
        if changed != 1:
            raise DesignError("task_step_invalid", "任务步骤状态不允许完成", 409)

    @staticmethod
    def _task(row):
        if row is None:
            return None
        names = ("id", "project_id", "user_id", "kind", "status", "stage", "source_version", "payload_json",
                 "conversation_json", "result_json", "error_json", "cancel_requested", "pause_requested", "created_at", "updated_at")
        task = dict(zip(names, row))
        for name in ("payload", "conversation", "result", "error"):
            value = task.pop(f"{name}_json")
            task[name] = json.loads(value) if value is not None else None
        task["cancel_requested"] = bool(task["cancel_requested"])
        task["pause_requested"] = bool(task["pause_requested"])
        return task

    def create_task(self, project_id: str, user_id: str, expected_version: int, payload: dict, conversation=None):
        task_id = str(uuid4())
        timestamp = now()
        encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False)
        conversation_state = ("{}" if conversation is None else json.dumps(
            {"messages": conversation, "new_message_pending": bool(conversation)},
            ensure_ascii=False, allow_nan=False))
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            project = db.execute("SELECT version FROM projects WHERE id=?", (project_id,)).fetchone()
            if project is None:
                raise DesignError("not_found", "项目不存在", 404)
            if db.execute("SELECT 1 FROM project_archives WHERE project_id=?", (project_id,)).fetchone():
                raise DesignError("project_archived", "项目已归档；请先恢复后修改", 409)
            user = db.execute("SELECT is_admin FROM users WHERE id=?", (user_id,)).fetchone()
            if not user or (not user[0] and db.execute("SELECT 1 FROM project_members WHERE project_id=? AND user_id=? AND role IN ('owner','editor')", (project_id, user_id)).fetchone() is None):
                raise DesignError("read_only", "当前用户没有项目写入权限", 403)
            if project[0] != expected_version:
                raise DesignError("version_conflict", "设计已被其他操作修改，请加载最新版本", 409, current_version=project[0])
            if db.execute("SELECT 1 FROM design_tasks WHERE project_id=? AND status IN ('queued','running')", (project_id,)).fetchone():
                raise DesignError("project_busy", "该项目已有任务正在写入", 409)
            db.execute("INSERT INTO design_tasks (id,project_id,user_id,kind,status,stage,source_version,payload_json,conversation_json,created_at,updated_at) VALUES (?,?,?,'agent','queued','queued',?,?,?,?,?)",
                       (task_id, project_id, user_id, expected_version, encoded, conversation_state, timestamp, timestamp))
            self._append_task_event(db, task_id, "task_queued", {"source_version": expected_version})
        return self.get_task(project_id, task_id)

    def latest_conversation(self, project_id: str, user_id: str) -> list[dict]:
        with self.connect() as db:
            row = db.execute("SELECT payload_json,conversation_json,result_json FROM design_tasks WHERE project_id=? AND user_id=? AND status IN ('completed','failed','cancelled') ORDER BY updated_at DESC,created_at DESC LIMIT 1",
                             (project_id, user_id)).fetchone()
        if row is None:
            return []
        try:
            payload, state = json.loads(row[0]), json.loads(row[1] or "{}")
            raw_messages = state.get("messages", []) if isinstance(state, dict) else []
            messages = [{"role": item["role"], "content": item["content"]} for item in raw_messages
                        if isinstance(item, dict) and item.get("role") in ("user", "assistant")
                        and isinstance(item.get("content"), str) and item["content"].strip()]
            if not any(item["role"] == "user" for item in messages):
                messages.insert(0, {"role": "user", "content": payload["message"]})
            result = json.loads(row[2]) if row[2] else None
            if not any(item["role"] == "assistant" for item in messages):
                for text in (result or {}).get("messages", []):
                    if isinstance(text, str) and text.strip():
                        messages.append({"role": "assistant", "content": text})
            return messages[-32:]
        except (KeyError, TypeError, ValueError):
            raise DesignError("invalid_task_conversation", "上次设计对话记录无效", 500) from None

    def get_task(self, project_id: str, task_id: str):
        with self.connect() as db:
            row = db.execute("SELECT id,project_id,user_id,kind,status,stage,source_version,payload_json,conversation_json,result_json,error_json,cancel_requested,pause_requested,created_at,updated_at FROM design_tasks WHERE id=? AND project_id=?", (task_id, project_id)).fetchone()
        if row is None:
            raise DesignError("not_found", "任务不存在", 404)
        return self._task(row)

    def list_tasks(self, project_id: str, limit: int = 50):
        with self.connect() as db:
            rows = db.execute("SELECT id,project_id,user_id,kind,status,stage,source_version,payload_json,cancel_requested,pause_requested,created_at,updated_at FROM design_tasks WHERE project_id=? ORDER BY created_at DESC LIMIT ?", (project_id, limit)).fetchall()
        return [{"id": row[0], "project_id": row[1], "user_id": row[2], "kind": row[3], "status": row[4],
                 "stage": row[5], "source_version": row[6], "payload": json.loads(row[7]),
                 "cancel_requested": bool(row[8]), "pause_requested": bool(row[9]),
                 "created_at": row[10], "updated_at": row[11]} for row in rows]

    def task_events(self, project_id: str, task_id: str, after: int = 0):
        self.get_task(project_id, task_id)
        with self.connect() as db:
            rows = db.execute("SELECT sequence,event,data_json,created_at FROM task_events WHERE task_id=? AND sequence>? ORDER BY sequence", (task_id, after)).fetchall()
        return [{"sequence": row[0], "event": row[1], "data": json.loads(row[2]), "created_at": row[3]} for row in rows]

    def claim_task(self, worker_id: str, lease_seconds: int = 30):
        at = int(time.time())
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT id,project_id,user_id,kind,status,stage,source_version,payload_json,conversation_json,result_json,error_json,cancel_requested,pause_requested,created_at,updated_at FROM design_tasks WHERE status='queued' OR (status='running' AND (lease_expires_at IS NULL OR lease_expires_at<=?)) ORDER BY CASE status WHEN 'queued' THEN 0 ELSE 1 END,created_at LIMIT 1", (at,)).fetchone()
            if row is None:
                return None
            previous_status = row[4]
            db.execute("UPDATE design_tasks SET status='running',stage='running',lease_owner=?,lease_expires_at=?,updated_at=? WHERE id=?",
                       (worker_id, at + lease_seconds, now(), row[0]))
            self._append_task_event(db, row[0], "task_reclaimed" if previous_status == "running" else "task_started", {})
        return self.get_task(row[1], row[0])

    def renew_task_lease(self, task_id: str, worker_id: str, lease_seconds: int = 30):
        with self.connect() as db:
            changed = db.execute("UPDATE design_tasks SET lease_expires_at=?,updated_at=? WHERE id=? AND status='running' AND lease_owner=?",
                                 (int(time.time()) + lease_seconds, now(), task_id, worker_id)).rowcount
        return changed == 1

    def task_checkpoint(self, task_id: str, worker_id: str, *, stage: str | None = None, conversation=None):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT project_id,cancel_requested,pause_requested,status,lease_owner,stage FROM design_tasks WHERE id=?", (task_id,)).fetchone()
            if not row or row[3] != "running" or row[4] != worker_id:
                return "lease_lost"
            if conversation is not None:
                db.execute("UPDATE design_tasks SET conversation_json=?,updated_at=? WHERE id=?",
                           (json.dumps(conversation, ensure_ascii=False, allow_nan=False), now(), task_id))
            if row[1] or row[2]:
                status = "cancelled" if row[1] else "paused"
                event = "task_cancelled" if row[1] else "task_paused"
                db.execute("UPDATE task_steps SET status='failed',error_json=?,updated_at=? WHERE task_id=? AND status='running'",
                           (json.dumps({"code": f"task_{status}", "message": "任务在该步骤完成前暂停或取消"}, ensure_ascii=False), now(), task_id))
                db.execute("UPDATE design_tasks SET status=?,stage=?,cancel_requested=0,pause_requested=0,lease_owner=NULL,lease_expires_at=NULL,updated_at=? WHERE id=?",
                           (status, status, now(), task_id))
                self._append_task_event(db, task_id, event, {})
                return status
            updates, params = [], []
            if stage is not None:
                updates.append("stage=?"); params.append(stage)
            if conversation is not None:
                updates.append("conversation_json=?"); params.append(json.dumps(conversation, ensure_ascii=False, allow_nan=False))
            if updates:
                updates.append("updated_at=?"); params.append(now()); params.append(task_id)
                db.execute(f"UPDATE design_tasks SET {','.join(updates)} WHERE id=?", params)
                if stage is not None and stage != row[5]:
                    self._append_task_event(db, task_id, "task_stage", {"stage": stage})
            return "running"

    def begin_task_step(self, task_id: str, worker_id: str, step_key: str, tool: str, arguments: dict):
        encoded = json.dumps(arguments, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            task = db.execute("SELECT project_id,status,lease_owner,lease_expires_at,cancel_requested,pause_requested FROM design_tasks WHERE id=?", (task_id,)).fetchone()
            if not task or task[1] != "running" or task[2] != worker_id or task[3] is None or task[3] <= int(time.time()):
                raise DesignError("task_lease_lost", "任务租约已失效", 409)
            if task[4] or task[5]:
                raise DesignError("task_interrupted", "任务已请求暂停或取消", 409)
            row = db.execute("SELECT tool,arguments_json,source_version,status,result_json,error_json FROM task_steps WHERE task_id=? AND step_key=?", (task_id, step_key)).fetchone()
            if row:
                if row[0] != tool or row[1] != encoded:
                    raise DesignError("task_step_conflict", "任务步骤标识已用于不同调用", 409)
                if row[3] == "completed":
                    return {"status": "completed", "source_version": row[2], "result": json.loads(row[4])}
                if row[3] == "running":
                    return {"status": "running", "source_version": row[2], "result": None}
                source_version = db.execute("SELECT version FROM projects WHERE id=?", (task[0],)).fetchone()[0]
                db.execute("UPDATE task_steps SET status='running',source_version=?,result_json=NULL,error_json=NULL,updated_at=? WHERE task_id=? AND step_key=?",
                           (source_version, now(), task_id, step_key))
            else:
                source_version = db.execute("SELECT version FROM projects WHERE id=?", (task[0],)).fetchone()[0]
                timestamp = now()
                db.execute("INSERT INTO task_steps VALUES (?,?,?,?,?,'running',NULL,NULL,?,?)", (task_id, step_key, tool, encoded, source_version, timestamp, timestamp))
            db.execute("UPDATE design_tasks SET stage=?,updated_at=? WHERE id=?", (f"tool:{tool}", now(), task_id))
            self._append_task_event(db, task_id, "step_started", {"step_key": step_key, "tool": tool, "source_version": source_version})
            return {"status": "running", "source_version": source_version, "result": None}

    def complete_task_step(self, task_id: str, worker_id: str, step_key: str, result):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            task = db.execute("SELECT lease_owner,status FROM design_tasks WHERE id=?", (task_id,)).fetchone()
            if not task or task[0] != worker_id or task[1] != "running":
                raise DesignError("task_lease_lost", "任务租约已失效", 409)
            self._complete_task_step(db, task_id, step_key, result)
            self._append_task_event(db, task_id, "step_completed", {"step_key": step_key})

    def fail_task_step(self, task_id: str, worker_id: str, step_key: str, error):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            task = db.execute("SELECT lease_owner,status FROM design_tasks WHERE id=?", (task_id,)).fetchone()
            if not task or task[0] != worker_id or task[1] != "running":
                raise DesignError("task_lease_lost", "任务租约已失效", 409)
            changed = db.execute("UPDATE task_steps SET status='failed',error_json=?,updated_at=? WHERE task_id=? AND step_key=? AND status='running'",
                                 (json.dumps(error, ensure_ascii=False, allow_nan=False), now(), task_id, step_key)).rowcount
            if changed:
                self._append_task_event(db, task_id, "step_failed", {"step_key": step_key, "error": error})

    def finish_task(self, task_id: str, worker_id: str, status: str, *, result=None, error=None):
        if status not in ("completed", "failed"):
            raise ValueError("invalid final task status")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            changed = db.execute("UPDATE design_tasks SET status=?,stage=?,result_json=?,error_json=?,lease_owner=NULL,lease_expires_at=NULL,updated_at=? WHERE id=? AND status='running' AND lease_owner=?",
                                 (status, status, json.dumps(result, ensure_ascii=False, allow_nan=False) if result is not None else None,
                                  json.dumps(error, ensure_ascii=False, allow_nan=False) if error is not None else None, now(), task_id, worker_id)).rowcount
            if changed != 1:
                return False
            if status == "failed":
                db.execute("UPDATE task_steps SET status='failed',error_json=?,updated_at=? WHERE task_id=? AND status='running'",
                           (json.dumps(error or {"code": "internal_error", "message": "任务执行失败"}, ensure_ascii=False), now(), task_id))
            self._append_task_event(db, task_id, "task_completed" if status == "completed" else "task_failed",
                                    {"status": status} if status == "completed" else error or {})
            return True

    def release_worker_tasks(self, worker_id: str):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            rows = db.execute("SELECT id FROM design_tasks WHERE status='running' AND lease_owner=?", (worker_id,)).fetchall()
            for (task_id,) in rows:
                db.execute("UPDATE design_tasks SET status='queued',stage='queued',lease_owner=NULL,lease_expires_at=NULL,updated_at=? WHERE id=?", (now(), task_id))
                self._append_task_event(db, task_id, "task_requeued", {"reason": "service_shutdown"})

    def control_task(self, project_id: str, task_id: str, action: str):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT status,project_id,payload_json,conversation_json,stage,cancel_requested FROM design_tasks WHERE id=? AND project_id=?", (task_id, project_id)).fetchone()
            if not row:
                raise DesignError("not_found", "任务不存在", 404)
            status = row[0]
            if action == "resume":
                if status != "paused":
                    raise DesignError("task_not_paused", "只有已暂停的任务可以继续", 409)
                project_version = db.execute("SELECT version FROM projects WHERE id=?", (project_id,)).fetchone()[0]
                payload = json.loads(row[2])
                conversation = json.loads(row[3] or "{}")
                same_revision = (isinstance(conversation, dict)
                                 and type(conversation.get("design_version")) is int
                                 and conversation["design_version"] == project_version)
                if not same_revision:
                    payload["attempt"] = payload.get("attempt", 0) + 1
                db.execute("UPDATE design_tasks SET status='queued',stage='queued',source_version=?,payload_json=?,conversation_json=?,cancel_requested=0,pause_requested=0,updated_at=? WHERE id=?",
                           (project_version, json.dumps(payload, ensure_ascii=False, allow_nan=False),
                            row[3] if same_revision else "{}", now(), task_id))
                event, data = "task_resumed", {"source_version": project_version}
            elif action in ("pause", "cancel"):
                if status not in (("queued", "running") if action == "pause" else ("queued", "running", "paused")):
                    raise DesignError("task_not_active", "任务已结束，无法暂停或取消", 409)
                waiting_for_model = (row[4] == "waiting_for_model" and not row[5] and not db.execute(
                    "SELECT 1 FROM task_steps WHERE task_id=? AND status='running'", (task_id,)).fetchone())
                if status in ("queued", "paused") or action == "pause" and waiting_for_model:
                    target = "paused" if action == "pause" else "cancelled"
                    db.execute("UPDATE design_tasks SET status=?,stage=?,cancel_requested=0,pause_requested=0,lease_owner=NULL,lease_expires_at=NULL,updated_at=? WHERE id=?", (target, target, now(), task_id))
                    event, data = f"task_{target}", {}
                else:
                    column = "pause_requested" if action == "pause" else "cancel_requested"
                    db.execute(f"UPDATE design_tasks SET {column}=1,updated_at=? WHERE id=?", (now(), task_id))
                    event, data = f"task_{action}_requested", {}
            else:
                raise ValueError("invalid task action")
            self._append_task_event(db, task_id, event, data)
        return self.get_task(project_id, task_id)

    def list_projects(self, schema_version: str | None = None):
        with self.connect() as db:
            rows = db.execute("SELECT v.data FROM projects p JOIN versions v ON p.id=v.project_id AND p.version=v.version ORDER BY v.created_at DESC").fetchall()
        snapshots = [json.loads(row[0]) for row in rows]
        return [{key: value for key, value in snapshot.items() if key in ("id", "name", "current_version", "created_at", "status", "units")}
                for snapshot in snapshots if schema_version is None or snapshot.get("schema_version") == schema_version]

    def list_projects_for(self, user_id: str, is_admin: bool, schema_version: str | None = None):
        with self.connect() as db:
            if is_admin:
                rows = db.execute("SELECT v.data, 'admin' FROM projects p JOIN versions v ON p.id=v.project_id AND p.version=v.version WHERE NOT EXISTS (SELECT 1 FROM project_archives a WHERE a.project_id=p.id) ORDER BY v.created_at DESC").fetchall()
            else:
                rows = db.execute("SELECT v.data,m.role FROM project_members m JOIN projects p ON p.id=m.project_id JOIN versions v ON p.id=v.project_id AND p.version=v.version WHERE m.user_id=? AND NOT EXISTS (SELECT 1 FROM project_archives a WHERE a.project_id=p.id) ORDER BY v.created_at DESC", (user_id,)).fetchall()
        result = []
        for raw, role in rows:
            snapshot = json.loads(raw)
            if schema_version is None or snapshot.get("schema_version") == schema_version:
                result.append({**{key: value for key, value in snapshot.items() if key in ("id", "name", "current_version", "created_at", "status", "units")}, "role": role})
        return result

    def list_project_management_for(self, user_id: str, is_admin: bool):
        with self.connect() as db:
            if is_admin:
                rows = db.execute("SELECT v.data,'admin',a.archived_at FROM projects p JOIN versions v ON p.id=v.project_id AND p.version=v.version LEFT JOIN project_archives a ON a.project_id=p.id ORDER BY v.created_at DESC").fetchall()
            else:
                rows = db.execute("SELECT v.data,m.role,a.archived_at FROM project_members m JOIN projects p ON p.id=m.project_id JOIN versions v ON p.id=v.project_id AND p.version=v.version LEFT JOIN project_archives a ON a.project_id=p.id WHERE m.user_id=? ORDER BY v.created_at DESC", (user_id,)).fetchall()
        result = []
        for raw, role, archived_at in rows:
            snapshot = json.loads(raw)
            if snapshot.get("schema_version") == "1.0":
                result.append({**{key: value for key, value in snapshot.items()
                                  if key in ("id", "name", "current_version", "created_at")},
                               "role": role, "archived_at": archived_at})
        return result

    def set_project_archived(self, project_id: str, archived: bool):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone():
                raise DesignError("not_found", "项目不存在", 404)
            if archived:
                if (db.execute("SELECT 1 FROM design_tasks WHERE project_id=? AND status IN ('queued','running')", (project_id,)).fetchone()
                        or db.execute("SELECT 1 FROM analysis_runs WHERE project_id=? AND status='running'", (project_id,)).fetchone()):
                    raise DesignError("project_busy", "项目有任务或分析正在运行；完成或取消后再归档", 409)
                row = db.execute("SELECT archived_at FROM project_archives WHERE project_id=?", (project_id,)).fetchone()
                archived_at = row[0] if row else now()
                db.execute("INSERT INTO project_archives VALUES (?,?) ON CONFLICT(project_id) DO NOTHING", (project_id, archived_at))
            else:
                db.execute("DELETE FROM project_archives WHERE project_id=?", (project_id,))
                archived_at = None
        return {"archived": archived, "archived_at": archived_at}

    def delete_project(self, project_id: str):
        artifact_root = self.artifacts.resolve()
        if self.artifacts.is_symlink():
            raise DesignError("invalid_artifact", "工程文件根目录路径无效", 500)
        analysis_root = self.artifacts / "analyses"
        if analysis_root.is_symlink() or analysis_root.resolve().parent != artifact_root:
            raise DesignError("invalid_artifact", "项目分析文件根目录路径无效", 500)
        artifact_dirs, analysis_dirs, attachment_ids = set(), set(), set()
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone():
                raise DesignError("not_found", "项目不存在", 404)
            if (db.execute("SELECT 1 FROM design_tasks WHERE project_id=? AND status IN ('queued','running')", (project_id,)).fetchone()
                    or db.execute("SELECT 1 FROM analysis_runs WHERE project_id=? AND status='running'", (project_id,)).fetchone()):
                raise DesignError("project_busy", "项目有任务或分析正在运行；完成或取消后再删除", 409)
            for (raw_path,) in db.execute("SELECT artifact_dir FROM versions WHERE project_id=?", (project_id,)):
                if not isinstance(raw_path, str) or not Path(raw_path).is_absolute():
                    raise DesignError("invalid_artifact", "项目工程文件路径无效；未删除项目", 500)
                path = Path(raw_path)
                resolved = path.resolve()
                if (path != resolved or path.is_symlink() or resolved == artifact_root or not resolved.is_relative_to(artifact_root)
                        or resolved.parent != artifact_root):
                    raise DesignError("invalid_artifact", "项目工程文件路径超出私有存储目录；未删除项目", 500)
                if not db.execute("SELECT 1 FROM versions WHERE project_id<>? AND artifact_dir=? LIMIT 1", (project_id, raw_path)).fetchone():
                    artifact_dirs.add(resolved)
            for (run_id,) in db.execute("SELECT id FROM analysis_runs WHERE project_id=?", (project_id,)):
                if not isinstance(run_id, str) or not re.fullmatch(r"[0-9a-f-]{36}", run_id):
                    raise DesignError("invalid_artifact", "项目分析文件标识无效；未删除项目", 500)
                path = self.artifacts / "analyses" / run_id
                resolved = path.resolve()
                if (path.is_symlink() or resolved == artifact_root or not resolved.is_relative_to(artifact_root)
                        or resolved.parent != analysis_root.resolve()):
                    raise DesignError("invalid_artifact", "项目分析文件路径无效；未删除项目", 500)
                analysis_dirs.add(resolved)
            for (payload,) in db.execute("SELECT payload_json FROM design_tasks WHERE project_id=?", (project_id,)):
                try:
                    bundle_id = json.loads(payload).get("attachment_bundle_id")
                except (TypeError, ValueError, AttributeError):
                    continue
                if isinstance(bundle_id, str) and re.fullmatch(r"[0-9a-f]{32}", bundle_id):
                    attachment_ids.add(bundle_id)
            db.execute("DELETE FROM optimization_runs WHERE project_id=?", (project_id,))
            db.execute("DELETE FROM operations WHERE project_id=?", (project_id,))
            db.execute("DELETE FROM versions WHERE project_id=?", (project_id,))
            db.execute("DELETE FROM projects WHERE id=?", (project_id,))
        cleanup_pending = False
        for directory in artifact_dirs | analysis_dirs:
            try:
                shutil.rmtree(directory)
            except FileNotFoundError:
                pass
            except OSError:
                cleanup_pending = True
        if attachment_ids:
            from .attachments import remove_attachment_bundle
            for bundle_id in attachment_ids:
                remove_attachment_bundle(self.directory, bundle_id)
                cleanup_pending |= (self.directory / "agent-attachments" / bundle_id).exists()
        return {"deleted": True, "artifact_cleanup_pending": cleanup_pending}

    def create_initial_admin(self, username: str, password_hash: str):
        from .domain import now
        from uuid import uuid4
        user_id = str(uuid4())
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM users LIMIT 1").fetchone():
                raise DesignError("setup_closed", "管理员已初始化", 409)
            db.execute("INSERT INTO users VALUES (?,?,?,?,?)", (user_id, username, password_hash, 1, now()))
            db.execute("INSERT INTO project_members SELECT id, ?, 'owner' FROM projects", (user_id,))
        return self.user_by_id(user_id)

    def create_user(self, username: str, password_hash: str):
        from uuid import uuid4
        user_id = str(uuid4())
        try:
            with self.connect() as db:
                db.execute("INSERT INTO users VALUES (?,?,?,?,?)", (user_id, username, password_hash, 0, now()))
        except sqlite3.IntegrityError:
            raise DesignError("username_taken", "用户名已存在", 409) from None
        return self.user_by_id(user_id)

    def reset_user_password(self, user_id: str, password_hash: str, current_session_hash: str):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM users WHERE id=?", (user_id,)).fetchone():
                raise DesignError("user_not_found", "用户不存在", 404)
            db.execute("UPDATE users SET password_hash=? WHERE id=?", (password_hash, user_id))
            db.execute("DELETE FROM sessions WHERE user_id=? AND token_hash<>?", (user_id, current_session_hash))
        return {"password_reset": True}

    def delete_user(self, user_id: str):
        artifact_root = self.artifacts.resolve()
        analysis_root = self.artifacts / "analyses"
        if self.artifacts.is_symlink() or analysis_root.is_symlink() or analysis_root.resolve().parent != artifact_root:
            raise DesignError("invalid_artifact", "用户分析文件根目录路径无效；未删除用户", 500)
        attachment_ids, analysis_dirs = set(), set()
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            user = db.execute("SELECT is_admin FROM users WHERE id=?", (user_id,)).fetchone()
            if user is None:
                raise DesignError("user_not_found", "用户不存在", 404)
            if user[0]:
                raise DesignError("admin_account_protected", "管理员账户不能删除", 409)
            if db.execute("SELECT 1 FROM project_members WHERE user_id=? AND role='owner' LIMIT 1", (user_id,)).fetchone():
                raise DesignError("user_owns_projects", "该用户仍拥有项目；请先处理所有权或相关项目", 409)
            if (db.execute("SELECT 1 FROM design_tasks WHERE user_id=? AND status IN ('queued','running') LIMIT 1", (user_id,)).fetchone()
                    or db.execute("SELECT 1 FROM analysis_runs WHERE user_id=? AND status='running' LIMIT 1", (user_id,)).fetchone()):
                raise DesignError("user_busy", "该用户有任务或分析正在运行；完成或取消后再删除", 409)
            for (payload,) in db.execute("SELECT payload_json FROM design_tasks WHERE user_id=?", (user_id,)):
                try:
                    bundle_id = json.loads(payload).get("attachment_bundle_id")
                except (TypeError, ValueError, AttributeError):
                    continue
                if isinstance(bundle_id, str) and re.fullmatch(r"[0-9a-f]{32}", bundle_id):
                    attachment_ids.add(bundle_id)
            for (run_id,) in db.execute("SELECT id FROM analysis_runs WHERE user_id=?", (user_id,)):
                if not isinstance(run_id, str) or not re.fullmatch(r"[0-9a-f-]{36}", run_id):
                    raise DesignError("invalid_artifact", "用户分析文件标识无效；未删除用户", 500)
                path = analysis_root / run_id
                resolved = path.resolve()
                if (path.is_symlink() or not resolved.is_relative_to(artifact_root)
                        or resolved.parent != analysis_root.resolve()):
                    raise DesignError("invalid_artifact", "用户分析文件路径无效；未删除用户", 500)
                analysis_dirs.add(resolved)
            db.execute("DELETE FROM users WHERE id=?", (user_id,))
        cleanup_pending = False
        for directory in analysis_dirs:
            try:
                shutil.rmtree(directory)
            except FileNotFoundError:
                pass
            except OSError:
                cleanup_pending = True
        if attachment_ids:
            from .attachments import remove_attachment_bundle
            for bundle_id in attachment_ids:
                remove_attachment_bundle(self.directory, bundle_id)
                cleanup_pending |= (self.directory / "agent-attachments" / bundle_id).exists()
        return {"deleted": True, "artifact_cleanup_pending": cleanup_pending}

    @staticmethod
    def _user(row):
        return None if row is None else {"id": row[0], "username": row[1], "is_admin": bool(row[2]), "created_at": row[3]}

    def user_by_id(self, user_id: str):
        with self.connect() as db:
            row = db.execute("SELECT id,username,is_admin,created_at FROM users WHERE id=?", (user_id,)).fetchone()
        return self._user(row)

    def user_by_username(self, username: str):
        with self.connect() as db:
            row = db.execute("SELECT id,username,is_admin,created_at,password_hash FROM users WHERE username=? COLLATE NOCASE", (username,)).fetchone()
        return None if row is None else {**self._user(row[:4]), "password_hash": row[4]}

    def users(self):
        with self.connect() as db:
            rows = db.execute("SELECT id,username,is_admin,created_at FROM users ORDER BY username COLLATE NOCASE").fetchall()
        return [self._user(row) for row in rows]

    def save_session(self, token_hash: str, user_id: str, created_at: int, expires_at: int):
        with self.connect() as db:
            db.execute("DELETE FROM sessions WHERE expires_at<=?", (created_at,))
            db.execute("INSERT INTO sessions VALUES (?,?,?,?)", (token_hash, user_id, created_at, expires_at))

    def session_user(self, token_hash: str, at: int):
        with self.connect() as db:
            row = db.execute("SELECT u.id,u.username,u.is_admin,u.created_at,s.expires_at FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=?", (token_hash,)).fetchone()
            if row and row[4] <= at:
                db.execute("DELETE FROM sessions WHERE token_hash=?", (token_hash,))
                row = None
        return self._user(row[:4]) if row else None

    def revoke_session(self, token_hash: str):
        with self.connect() as db:
            db.execute("DELETE FROM sessions WHERE token_hash=?", (token_hash,))

    def project_role(self, project_id: str, user_id: str):
        with self.connect() as db:
            row = db.execute("SELECT role FROM project_members WHERE project_id=? AND user_id=?", (project_id, user_id)).fetchone()
        return row[0] if row else None

    def project_archived(self, project_id: str):
        with self.connect() as db:
            if not db.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone():
                raise DesignError("not_found", "项目不存在", 404)
            return db.execute("SELECT 1 FROM project_archives WHERE project_id=?", (project_id,)).fetchone() is not None

    def can_write_project(self, project_id: str, user_id: str):
        user = self.user_by_id(user_id)
        if user is None:
            return False
        if user["is_admin"]:
            return True
        return self.project_role(project_id, user_id) in ("owner", "editor")

    def project_members(self, project_id: str):
        self.load_raw(project_id)
        with self.connect() as db:
            return [dict(zip(("id", "username", "role"), row)) for row in db.execute(
                "SELECT u.id,u.username,m.role FROM project_members m JOIN users u ON u.id=m.user_id WHERE m.project_id=? ORDER BY CASE m.role WHEN 'owner' THEN 0 WHEN 'editor' THEN 1 ELSE 2 END,u.username COLLATE NOCASE", (project_id,))]

    def project_assignable_users(self, project_id: str):
        self.load_raw(project_id)
        with self.connect() as db:
            return [dict(zip(("id", "username"), row)) for row in db.execute(
                "SELECT u.id,u.username FROM users u WHERE u.is_admin=0 AND NOT EXISTS (SELECT 1 FROM project_members m WHERE m.project_id=? AND m.user_id=u.id AND m.role='owner') ORDER BY u.username COLLATE NOCASE",
                (project_id,))]

    def set_project_member(self, project_id: str, username: str, role: str):
        self.load_raw(project_id)
        with self.connect() as db:
            if db.execute("SELECT 1 FROM project_archives WHERE project_id=?", (project_id,)).fetchone():
                raise DesignError("project_archived", "项目已归档；请先恢复后调整权限", 409)
            user = db.execute("SELECT id FROM users WHERE username=? COLLATE NOCASE", (username,)).fetchone()
            if not user:
                raise DesignError("user_not_found", "用户不存在", 404)
            current = db.execute("SELECT role FROM project_members WHERE project_id=? AND user_id=?", (project_id, user[0])).fetchone()
            if current and current[0] == "owner":
                raise DesignError("owner_role_fixed", "项目所有者不能通过此操作降级", 409)
            db.execute("INSERT INTO project_members VALUES (?,?,?) ON CONFLICT(project_id,user_id) DO UPDATE SET role=excluded.role", (project_id, user[0], role))
        return {"id": user[0], "username": username, "role": role}

    def remove_project_member(self, project_id: str, username: str):
        self.load_raw(project_id)
        with self.connect() as db:
            if db.execute("SELECT 1 FROM project_archives WHERE project_id=?", (project_id,)).fetchone():
                raise DesignError("project_archived", "项目已归档；请先恢复后调整权限", 409)
            row = db.execute("SELECT u.id,m.role FROM project_members m JOIN users u ON u.id=m.user_id WHERE m.project_id=? AND u.username=? COLLATE NOCASE", (project_id, username)).fetchone()
            if not row:
                raise DesignError("member_not_found", "项目成员不存在", 404)
            if row[1] == "owner":
                raise DesignError("owner_role_fixed", "项目所有者不能移除", 409)
            db.execute("DELETE FROM project_members WHERE project_id=? AND user_id=?", (project_id, row[0]))
        return {"removed": True}

    def versions(self, project_id):
        self.load_raw(project_id)
        with self.connect() as db:
            return [dict(zip(("version", "created_at", "message"), row)) for row in db.execute("SELECT version,created_at,message FROM versions WHERE project_id=? ORDER BY version DESC", (project_id,))]

    def artifact_dir(self, project_id, version):
        self.load_raw(project_id, version)
        with self.connect() as db:
            path = Path(db.execute("SELECT artifact_dir FROM versions WHERE project_id=? AND version=?", (project_id, version)).fetchone()[0]).resolve()
        if not path.is_relative_to(self.artifacts) or path == self.artifacts or not path.is_dir():
            raise DesignError("invalid_artifact", "工程文件路径无效", 500)
        return path

    def log(self, project_id, actor, tool, version, status, message):
        with self.connect() as db:
            db.execute("INSERT INTO operations VALUES (?,?,?,?,?,?,?,?)", (str(uuid4()), project_id, now(), actor, tool, version, status, message))

    def add_drawing_approval(self, project_id, version, actor, approval):
        message = json.dumps(approval, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT version FROM projects WHERE id=?", (project_id,)).fetchone()
            if not row:
                raise DesignError("not_found", "项目不存在", 404)
            if row[0] != version:
                raise DesignError("version_conflict", "项目已更新；请重新导出当前工程图后再批准", 409,
                                  current_version=row[0])
            existing = db.execute(
                "SELECT created_at,actor,message FROM operations WHERE project_id=? AND version=? AND tool='drawing_approval' AND status='approved' ORDER BY created_at",
                (project_id, version),
            ).fetchall()
            for created_at, existing_actor, existing_message in existing:
                try:
                    record = json.loads(existing_message)
                except (TypeError, ValueError):
                    continue
                if existing_actor == actor and record == approval:
                    return {"created_at": created_at, "actor": actor, **record}
            created_at = now()
            db.execute("INSERT INTO operations VALUES (?,?,?,?,?,?,?,?)",
                       (str(uuid4()), project_id, created_at, actor, "drawing_approval", version, "approved", message))
        return {"created_at": created_at, "actor": actor, **approval}

    def drawing_approvals(self, project_id, version, drawing_sha256):
        self.load_raw(project_id, version)
        with self.connect() as db:
            rows = db.execute(
                "SELECT created_at,actor,message FROM operations WHERE project_id=? AND version=? AND tool='drawing_approval' AND status='approved' ORDER BY created_at DESC LIMIT 200",
                (project_id, version),
            ).fetchall()
        approvals = []
        for created_at, actor, message in rows:
            try:
                record = json.loads(message)
            except (TypeError, ValueError):
                continue
            if record.get("drawing_sha256") == drawing_sha256:
                approvals.append({"created_at": created_at, "actor": actor, **record})
        return list(reversed(approvals))

    def operations(self, project_id):
        self.load_raw(project_id)
        with self.connect() as db:
            return [dict(zip(("id", "created_at", "actor", "tool", "version", "status", "message"), row)) for row in db.execute("SELECT id,created_at,actor,tool,version,status,message FROM operations WHERE project_id=? ORDER BY created_at DESC LIMIT 200", (project_id,))]

    def save_run(self, project_id, run):
        with self.connect() as db:
            db.execute("INSERT INTO optimization_runs VALUES (?,?,?)", (run["run_id"], project_id, json.dumps(run, ensure_ascii=False, allow_nan=False)))

    def load_run(self, project_id, run_id):
        with self.connect() as db:
            row = db.execute("SELECT data FROM optimization_runs WHERE id=? AND project_id=?", (run_id, project_id)).fetchone()
        if not row:
            raise DesignError("not_found", "候选搜索记录不存在", 404)
        return json.loads(row[0])

    @staticmethod
    def _analysis_run(row):
        names = ("run_id", "project_id", "user_id", "design_version", "status", "request_json",
                 "input_sha256", "material_revisions_json", "result_json", "error_json", "stale",
                 "created_at", "updated_at", "analysis_type")
        run = dict(zip(names, row))
        for source, target in (("request_json", "request"), ("material_revisions_json", "material_revisions"),
                               ("result_json", "result"), ("error_json", "error")):
            value = run.pop(source)
            run[target] = json.loads(value) if value is not None else None
        run["stale"] = bool(run["stale"])
        if run["analysis_type"] == "dynamics":
            run.pop("analysis_type")
        return run

    def create_analysis_run(self, run: dict, user_id: str, task_context=None):
        analysis_type = run.get("analysis_type", "dynamics")
        if analysis_type not in ("dynamics", "static"):
            raise DesignError("invalid_analysis_type", "分析类型无效", 422)
        if task_context is not None:
            if (not isinstance(task_context, dict)
                    or any(not isinstance(task_context.get(key), str) or not task_context[key]
                           for key in ("task_id", "worker_id", "step_key", "tool"))
                    or not isinstance(task_context.get("arguments"), dict) or run["status"] != "running"):
                raise DesignError("task_step_invalid", "分析提交的任务上下文无效", 409)
            if task_context["tool"] != {"dynamics": "run_dynamics", "static": "run_static_analysis"}[analysis_type]:
                raise DesignError("task_step_conflict", "任务步骤工具与分析类型不一致", 409)
            try:
                arguments = json.dumps(task_context["arguments"], ensure_ascii=False, sort_keys=True,
                                       separators=(",", ":"), allow_nan=False)
            except (TypeError, ValueError):
                raise DesignError("task_step_invalid", "分析提交的任务参数无效", 409) from None
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            project = db.execute("SELECT version FROM projects WHERE id=?", (run["project_id"],)).fetchone()
            if project is None:
                raise DesignError("not_found", "项目不存在", 404)
            if db.execute("SELECT 1 FROM project_archives WHERE project_id=?", (run["project_id"],)).fetchone():
                raise DesignError("project_archived", "项目已归档；请先恢复后运行分析", 409)
            user = db.execute("SELECT is_admin FROM users WHERE id=?", (user_id,)).fetchone()
            if not user or (not user[0] and db.execute(
                    "SELECT 1 FROM project_members WHERE project_id=? AND user_id=? AND role IN ('owner','editor')",
                    (run["project_id"], user_id)).fetchone() is None):
                raise DesignError("read_only", "当前用户没有项目写入权限", 403)
            if project[0] != run["design_version"]:
                raise DesignError("version_conflict", "设计已被其他操作修改，请加载最新版本", 409,
                                  current_version=project[0])
            if task_context is not None:
                task_id, worker_id, step_key = (task_context[key] for key in ("task_id", "worker_id", "step_key"))
                task = db.execute("SELECT project_id,user_id,status,lease_owner,lease_expires_at,cancel_requested,pause_requested FROM design_tasks WHERE id=?",
                                  (task_id,)).fetchone()
                if not task or task[0] != run["project_id"] or task[1] != user_id:
                    raise DesignError("task_step_invalid", "分析提交与任务项目或发起人不一致", 409)
                if task[2] != "running" or task[3] != worker_id or task[4] is None or task[4] <= int(time.time()):
                    raise DesignError("task_lease_lost", "任务租约已失效；本次分析未提交", 409)
                if task[5] or task[6]:
                    raise DesignError("task_interrupted", "任务已请求暂停或取消；本次分析未提交", 409)
                step = db.execute("SELECT tool,arguments_json,source_version,status,result_json FROM task_steps WHERE task_id=? AND step_key=?",
                                  (task_id, step_key)).fetchone()
                if not step or step[3] not in ("running", "completed"):
                    raise DesignError("task_step_invalid", "任务步骤状态不允许提交分析", 409)
                if step[0] != task_context["tool"] or step[1] != arguments or step[2] != run["design_version"]:
                    raise DesignError("task_step_conflict", "任务步骤与分析调用或来源版本不一致", 409)
                if step[3] == "completed":
                    try:
                        receipt = json.loads(step[4])
                    except (TypeError, ValueError):
                        raise DesignError("task_step_invalid", "任务步骤的分析提交回执无效", 409) from None
                    if (not isinstance(receipt, dict) or not isinstance(receipt.get("run_id"), str)
                            or receipt.get("analysis_type") != analysis_type
                            or receipt.get("design_version") != run["design_version"] or receipt.get("status") != "running"):
                        raise DesignError("task_step_invalid", "任务步骤的分析提交回执无效", 409)
                    original = db.execute("SELECT id,project_id,user_id,design_version,status,request_json,input_sha256,material_revisions_json,result_json,error_json,stale,created_at,updated_at,analysis_type FROM analysis_runs WHERE project_id=? AND id=?",
                                          (run["project_id"], receipt["run_id"])).fetchone()
                    if not original or original[2] != user_id or original[3] != run["design_version"] or original[-1] != analysis_type:
                        raise DesignError("task_step_invalid", "分析提交回执与持久分析记录不一致", 409)
                    return self._analysis_run(original)
            try:
                db.execute("INSERT INTO analysis_runs (id,project_id,user_id,design_version,status,request_json,input_sha256,material_revisions_json,result_json,error_json,stale,created_at,updated_at,analysis_type) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                           (run["run_id"], run["project_id"], user_id, run["design_version"], run["status"],
                            json.dumps(run["request"], ensure_ascii=False, allow_nan=False), run.get("input_sha256"),
                            json.dumps(run.get("material_revisions", {}), ensure_ascii=False, allow_nan=False),
                            None, None, 0, run["created_at"], run["updated_at"], analysis_type))
            except sqlite3.IntegrityError:
                raise DesignError("analysis_busy", "该项目已有动力学分析正在运行", 409) from None
            if task_context is not None:
                receipt = {"run_id": run["run_id"], "analysis_type": analysis_type,
                           "design_version": run["design_version"], "status": "running"}
                self._complete_task_step(db, task_id, step_key, receipt)
                self._append_task_event(db, task_id, "step_completed", {
                    "step_key": step_key, "run_id": run["run_id"],
                    "design_version": run["design_version"], "analysis_type": analysis_type,
                })
        return run

    def update_analysis_run(self, project_id: str, run_id: str, updates: dict):
        with self.connect() as db:
            changed = db.execute(
                "UPDATE analysis_runs SET status=?,input_sha256=?,material_revisions_json=?,result_json=?,error_json=?,stale=?,updated_at=? WHERE project_id=? AND id=? AND status='running'",
                (updates["status"], updates.get("input_sha256"),
                 json.dumps(updates.get("material_revisions", {}), ensure_ascii=False, allow_nan=False),
                 json.dumps(updates["result"], ensure_ascii=False, allow_nan=False) if updates.get("result") is not None else None,
                 json.dumps(updates["error"], ensure_ascii=False, allow_nan=False) if updates.get("error") is not None else None,
                 int(updates.get("stale", False)), updates["updated_at"], project_id, run_id)).rowcount
            if changed != 1:
                raise DesignError("analysis_state_conflict", "动力学分析状态已改变", 409)
        return self.get_analysis_run(project_id, run_id, updates.get("analysis_type", "dynamics"))

    def analysis_artifact_dir(self, run_id: str):
        if not re.fullmatch(r"[0-9a-f-]{36}", run_id):
            raise DesignError("not_found", "分析文件不存在", 404)
        root = self.artifacts / "analyses"
        directory = root / run_id
        root.mkdir(mode=0o700, exist_ok=True)
        if root.is_symlink() or directory.is_symlink():
            raise DesignError("invalid_artifact", "分析文件路径无效", 500)
        return directory

    def get_analysis_run(self, project_id: str, run_id: str, analysis_type: str = "dynamics"):
        with self.connect() as db:
            row = db.execute("SELECT id,project_id,user_id,design_version,status,request_json,input_sha256,material_revisions_json,result_json,error_json,stale,created_at,updated_at,analysis_type FROM analysis_runs WHERE project_id=? AND id=?",
                             (project_id, run_id)).fetchone()
        if row is None or row[-1] != analysis_type:
            raise DesignError("not_found", "动力学分析不存在", 404)
        return self._analysis_run(row)

    def get_analysis_run_for_id(self, run_id: str):
        with self.connect() as db:
            row = db.execute("SELECT id,project_id,user_id,design_version,status,request_json,input_sha256,material_revisions_json,result_json,error_json,stale,created_at,updated_at,analysis_type FROM analysis_runs WHERE id=?",
                             (run_id,)).fetchone()
        return self._analysis_run(row) if row else None

    def get_static_analysis_run(self, project_id: str, run_id: str):
        with self.connect() as db:
            row = db.execute("SELECT id,project_id,user_id,design_version,status,request_json,input_sha256,material_revisions_json,result_json,error_json,stale,created_at,updated_at,analysis_type FROM analysis_runs WHERE project_id=? AND id=? AND analysis_type='static'",
                             (project_id, run_id)).fetchone()
        if row is None:
            raise DesignError("not_found", "静力分析不存在", 404)
        return self._analysis_run(row)

    def list_analysis_runs(self, project_id: str, limit: int = 20, analysis_type: str = "dynamics"):
        with self.connect() as db:
            rows = db.execute("SELECT id,design_version,status,stale,created_at,updated_at,error_json FROM analysis_runs WHERE project_id=? AND analysis_type=? ORDER BY created_at DESC LIMIT ?",
                              (project_id, analysis_type, limit)).fetchall()
        return [{"run_id": row[0], "design_version": row[1], "status": row[2], "stale": bool(row[3]),
                 "created_at": row[4], "updated_at": row[5],
                 "error": json.loads(row[6]) if row[6] else None}
                for row in rows]

    def get_latest_completed_analysis_run(self, project_id: str, design_version: int, analysis_type: str):
        with self.connect() as db:
            row = db.execute(
                "SELECT id FROM analysis_runs WHERE project_id=? AND design_version=? AND analysis_type=? AND status='completed' AND stale=0 ORDER BY created_at DESC LIMIT 1",
                (project_id, design_version, analysis_type)).fetchone()
        return self.get_analysis_run(project_id, row[0], analysis_type) if row else None

    def recover_interrupted_analysis_runs(self):
        with self.connect() as db:
            db.execute("UPDATE analysis_runs SET status='failed',error_json=json_object('code','worker_interrupted','message',CASE analysis_type WHEN 'static' THEN '静力分析worker中断；请重新运行' ELSE '服务在分析完成前退出；请重新运行' END),stale=CASE WHEN design_version=(SELECT version FROM projects WHERE id=analysis_runs.project_id) THEN 0 ELSE 1 END,updated_at=? WHERE status='running'",
                       (now(),))
