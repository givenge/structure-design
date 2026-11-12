import asyncio
import json
import sqlite3
from contextlib import contextmanager

import pytest

from app.agent import ConfigPatch, run_agent, update_config
from app.service import DesignService
from app.store import DesignError, Store
from test_domain_service import fake_geometry


def task_fixture(tmp_path):
    store = Store(tmp_path)
    owner = store.create_initial_admin("admin", "test-hash")
    service = DesignService(store, build=fake_geometry)
    project = asyncio.run(service.create(owner_id=owner["id"]))
    task = store.create_task(project.id, owner["id"], project.current_version, {"message": "壁厚改为 2.5 mm", "attempt": 0})
    return store, service, owner, project, task


def test_task_commit_audit_and_step_completion_are_atomic_and_replayable(tmp_path):
    store, service, owner, project, task = task_fixture(tmp_path)
    try:
        with pytest.raises(DesignError) as error:
            store.create_task(project.id, owner["id"], 1, {"message": "另一任务", "attempt": 0})
        assert error.value.code == "project_busy"
        claimed = store.claim_task("worker-1")
        assert claimed["id"] == task["id"]
        key = "0:call-wall"
        arguments = {"feature_id": "shell", "parameters": {"wall_thickness": 2.5}}
        step = store.begin_task_step(task["id"], "worker-1", key, "update_feature_parameters", arguments)
        assert step == {"status": "running", "source_version": 1, "result": None}

        saved, result = asyncio.run(service.tool(
            project.id, "update_feature_parameters", 1, arguments, actor="ai", actor_user_id=owner["id"],
            task_context={"task_id": task["id"], "worker_id": "worker-1", "step_key": key},
        ))
        assert saved.current_version == 2
        assert result["version"] == 2
        with store.connect() as db:
            assert db.execute("SELECT COUNT(*) FROM operations WHERE tool='update_feature_parameters' AND version=2").fetchone()[0] == 1
            assert db.execute("SELECT status,result_json FROM task_steps WHERE task_id=? AND step_key=?", (task["id"], key)).fetchone()[0] == "completed"

        store.release_worker_tasks("worker-1")
        assert store.claim_task("worker-2")["id"] == task["id"]
        replay = store.begin_task_step(task["id"], "worker-2", key, "update_feature_parameters", arguments)
        assert replay["status"] == "completed"
        assert replay["result"] == result
        assert store.load(project.id).current_version == 2
        assert store.finish_task(task["id"], "worker-2", "completed", result={"project": saved.model_dump()})
        events = store.task_events(project.id, task["id"])
        assert [event["sequence"] for event in events] == list(range(1, len(events) + 1))
    finally:
        asyncio.run(service.close())


def test_queued_task_holds_the_project_write_right(tmp_path):
    store, service, owner, project, _ = task_fixture(tmp_path)
    try:
        with pytest.raises(DesignError) as error:
            asyncio.run(service.tool(project.id, "update_feature_parameters", 1,
                                     {"feature_id": "shell", "parameters": {"wall_thickness": 2.4}},
                                     actor_user_id=owner["id"]))
        assert error.value.code == "project_busy"
        assert store.load(project.id).current_version == 1
    finally:
        asyncio.run(service.close())


def test_cancel_requested_during_cad_prevents_atomic_design_and_audit_commit(tmp_path):
    store, service, owner, project, task = task_fixture(tmp_path)
    try:
        store.claim_task("worker-1")
        key = "0:call-wall"
        arguments = {"feature_id": "shell", "parameters": {"wall_thickness": 2.5}}
        store.begin_task_step(task["id"], "worker-1", key, "update_feature_parameters", arguments)
        store.control_task(project.id, task["id"], "cancel")
        changed = store.load(project.id)
        changed.current_version = 2
        artifact = store.artifacts / "cancelled-result"
        artifact.mkdir()

        with pytest.raises(DesignError) as error:
            store.save(changed, 1, artifact, "should not commit",
                       audit=("ai", "update_feature_parameters", "success", "should not be audited"),
                       task_context=(task["id"], "worker-1", key, {"version": 2}))
        assert error.value.code == "task_interrupted"
        assert store.load(project.id).current_version == 1
        assert store.task_checkpoint(task["id"], "worker-1") == "cancelled"
        with store.connect() as db:
            assert db.execute("SELECT COUNT(*) FROM operations WHERE version=2").fetchone()[0] == 0
        assert store.get_task(project.id, task["id"])["status"] == "cancelled"
    finally:
        asyncio.run(service.close())


def test_failed_task_event_insert_rolls_back_version_audit_and_step(monkeypatch, tmp_path):
    store, service, owner, project, task = task_fixture(tmp_path)
    try:
        store.claim_task("worker-1")
        key = "0:call-wall"
        store.begin_task_step(task["id"], "worker-1", key, "update_feature_parameters",
                             {"feature_id": "shell", "parameters": {"wall_thickness": 2.5}})
        original_connect = Store.connect

        @contextmanager
        def deny_task_events(self):
            with original_connect(self) as db:
                def authorize(action, first, second, database, source):
                    if action == sqlite3.SQLITE_INSERT and first == "task_events":
                        return sqlite3.SQLITE_DENY
                    return sqlite3.SQLITE_OK
                db.set_authorizer(authorize)
                yield db

        monkeypatch.setattr(Store, "connect", deny_task_events)
        changed = store.load(project.id)
        changed.current_version = 2
        artifact = store.artifacts / "failed-atomic-save"
        artifact.mkdir()
        with pytest.raises(sqlite3.DatabaseError, match="not authorized"):
            store.save(changed, 1, artifact, "atomic test",
                       audit=("ai", "update_feature_parameters", "success", "atomic test"),
                       task_context=(task["id"], "worker-1", key, {"version": 2}))
        monkeypatch.setattr(Store, "connect", original_connect)
        assert store.load(project.id).current_version == 1
        with store.connect() as db:
            assert db.execute("SELECT COUNT(*) FROM operations WHERE version=2").fetchone()[0] == 0
            assert db.execute("SELECT status FROM task_steps WHERE task_id=? AND step_key=?", (task["id"], key)).fetchone()[0] == "running"
    finally:
        asyncio.run(service.close())


def test_paused_task_requeues_from_latest_project_revision(tmp_path):
    store, service, owner, project, task = task_fixture(tmp_path)
    try:
        assert store.control_task(project.id, task["id"], "pause")["status"] == "paused"
        saved, _ = asyncio.run(service.tool(project.id, "update_feature_parameters", 1,
                                             {"feature_id": "shell", "parameters": {"wall_thickness": 2.4}},
                                             actor_user_id=owner["id"]))
        assert saved.current_version == 2
        resumed = store.control_task(project.id, task["id"], "resume")
        assert resumed["status"] == "queued"
        assert resumed["source_version"] == 2
        assert resumed["payload"]["attempt"] == 1
        assert resumed["conversation"] == {}
    finally:
        asyncio.run(service.close())


def test_restart_replays_persisted_model_tool_call_without_duplicate_commit(tmp_path, monkeypatch):
    store, service, owner, project, task = task_fixture(tmp_path)
    update_config(tmp_path, ConfigPatch(mode="openai_compatible", model="test-model", base_url="https://model.example/v1"))
    requests = []

    class Reply:
        def __init__(self, message):
            self.message = message
        def raise_for_status(self):
            pass
        def json(self):
            return {"choices": [{"message": self.message}]}

    class Client:
        def __init__(self, **kwargs):
            pass
        async def __aenter__(self):
            return self
        async def __aexit__(self, *args):
            pass
        async def post(self, *args, **kwargs):
            requests.append(kwargs["json"])
            if len(requests) == 1:
                names = ("get_capabilities", "get_design_brief", "get_design_spec", "list_features", "inspect_geometry", "run_manufacturing_checks")
                calls = [{"id": f"read-{name}", "type": "function", "function": {"name": name, "arguments": "{}"}} for name in names]
                return Reply({"role": "assistant", "content": None, "tool_calls": calls})
            if len(requests) == 2:
                return Reply({"role": "assistant", "content": None, "tool_calls": [{
                    "id": "call-1", "type": "function", "function": {
                        "name": "update_feature_parameters",
                        "arguments": json.dumps({"feature_id": "shell", "parameters": {"wall_thickness": 2.5}}),
                    },
                }]})
            return Reply({"role": "assistant", "content": "壁厚修改已完成。"})

    monkeypatch.setattr("app.agent.httpx.AsyncClient", Client)
    original_checkpoint = Store.task_checkpoint
    crashed = False

    def crash_after_commit(self, task_id, worker_id, **kwargs):
        nonlocal crashed
        if kwargs.get("stage") == "waiting_for_model":
            with self.connect() as db:
                committed = db.execute("SELECT 1 FROM task_steps WHERE task_id=? AND tool='update_feature_parameters' AND status='completed'", (task_id,)).fetchone()
            if committed and not crashed:
                crashed = True
                raise RuntimeError("simulated process interruption")
        return original_checkpoint(self, task_id, worker_id, **kwargs)

    monkeypatch.setattr(Store, "task_checkpoint", crash_after_commit)
    try:
        store.claim_task("worker-1")
        with pytest.raises(RuntimeError, match="simulated"):
            asyncio.run(run_agent(service, project.id, 1, task["payload"]["message"], user_id=owner["id"],
                                  task_id=task["id"], worker_id="worker-1", conversation_state=task["conversation"]))

        frozen_system = store.get_task(project.id, task["id"])["conversation"]["messages"][0]
        assert frozen_system == requests[0]["messages"][0]
        assert "name: mechanical-dfm-review" in frozen_system["content"]
        assert "name: mechanical-engineering-review" in frozen_system["content"]
        monkeypatch.setattr("app.agent.DESIGN_SKILL", "更新后的机械设计技能")
        store.release_worker_tasks("worker-1")
        recovered = store.claim_task("worker-2")
        result = asyncio.run(run_agent(service, project.id, store.load(project.id).current_version,
                                       recovered["payload"]["message"], user_id=owner["id"],
                                       task_id=task["id"], worker_id="worker-2",
                                       conversation_state=recovered["conversation"]))
        assert result["project"]["current_version"] == 2
        assert result["project"]["features"][0]["parameters"]["wall_thickness"] == 2.5
        assert len(requests) == 3
        assert requests[-1]["messages"][0] == frozen_system
        with store.connect() as db:
            assert db.execute("SELECT COUNT(*) FROM versions WHERE project_id=?", (project.id,)).fetchone()[0] == 2
            assert db.execute("SELECT COUNT(*) FROM operations WHERE tool='update_feature_parameters' AND version=2").fetchone()[0] == 1
        assert store.finish_task(task["id"], "worker-2", "completed", result=result)

        followup = store.create_task(project.id, owner["id"], 2, {"message": "检查当前设计", "attempt": 0},
                                     conversation=store.latest_conversation(project.id, owner["id"]))
        store.claim_task("worker-3")
        updated = asyncio.run(run_agent(service, project.id, 2, followup["payload"]["message"], user_id=owner["id"],
                                       task_id=followup["id"], worker_id="worker-3",
                                       conversation_state=followup["conversation"]))
        assert "更新后的机械设计技能" in requests[-1]["messages"][0]["content"]
        assert requests[-1]["messages"][0] != frozen_system
        assert updated["project"]["current_version"] == 2
        assert store.finish_task(followup["id"], "worker-3", "completed", result=updated)
    finally:
        asyncio.run(service.close())
