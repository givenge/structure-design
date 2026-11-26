import asyncio
import json
import sqlite3
import threading
import time
from contextlib import contextmanager

from fastapi.testclient import TestClient
import pytest

from app.agent import ConfigPatch, run_agent, update_config
from app.main import create_app
from app.service import DesignService
from app.store import DesignError, Store
from test_domain_service import fake_geometry
from auth_helpers import login


def task_fixture(tmp_path):
    store = Store(tmp_path)
    owner = store.create_initial_admin("admin", "test-hash")
    service = DesignService(store, build=fake_geometry)
    project = asyncio.run(service.create(owner_id=owner["id"]))
    task = store.create_task(project.id, owner["id"], project.current_version, {"message": "壁厚改为 2.5 mm", "attempt": 0})
    return store, service, owner, project, task


@pytest.mark.parametrize("resume_before_old_reply", [False, True])
def test_waiting_model_pause_allows_http_manual_edit_and_same_task_replanning(tmp_path, monkeypatch,
                                                                          resume_before_old_reply):
    old_request_sent, release_old_reply, old_reply_returned = threading.Event(), threading.Event(), threading.Event()
    requests = []
    reads = ("get_capabilities", "get_design_brief", "get_design_spec", "list_features", "inspect_geometry", "run_manufacturing_checks")

    class Reply:
        def __init__(self, message):
            self.message = message
        def raise_for_status(self):
            pass
        def json(self):
            return {"choices": [{"message": self.message}]}

    class Provider:
        def __init__(self, **kwargs):
            pass
        async def __aenter__(self):
            return self
        async def __aexit__(self, *args):
            pass
        async def post(self, *args, **kwargs):
            requests.append(json.loads(json.dumps(kwargs["json"])))
            number = len(requests)
            if number in (1, 3):
                return Reply({"role": "assistant", "content": None, "tool_calls": [
                    {"id": f"read-{number}-{name}", "type": "function", "function": {"name": name, "arguments": "{}"}}
                    for name in reads]})
            if number == 2:
                old_request_sent.set()
                assert await asyncio.to_thread(release_old_reply.wait, 10), "test did not release old provider reply"
                old_reply_returned.set()
                wall, key = 3, "stale-wall"
            elif number == 4:
                assert any('"wall_thickness": 2.4' in message.get("content", "")
                           for message in kwargs["json"]["messages"] if message["role"] == "tool")
                wall, key = 2.5, "fresh-wall"
            else:
                return Reply({"role": "assistant", "content": "已按最新版本完成", "tool_calls": []})
            return Reply({"role": "assistant", "content": None, "tool_calls": [{"id": key, "type": "function",
                "function": {"name": "update_feature_parameters", "arguments": json.dumps({
                    "feature_id": "shell", "parameters": {"wall_thickness": wall}})}}]})

    monkeypatch.setattr("app.agent.httpx.AsyncClient", Provider)
    with TestClient(create_app(tmp_path / "store", build=fake_geometry)) as client:
        try:
            login(client)
            store = client.app.state.service.store
            claim_owners = []
            original_claim = store.claim_task

            def capture_claim(worker_id):
                task = original_claim(worker_id)
                if task is not None:
                    claim_owners.append(worker_id)
                return task

            monkeypatch.setattr(store, "claim_task", capture_claim)
            update_config(store.directory, ConfigPatch(mode="openai_compatible", model="test-model", base_url="https://model.example/v1"))
            project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
            url = f"/api/v1/projects/{project['id']}"
            started = client.post(url + "/agent", json={"message": "壁厚改为2.5 mm", "expected_version": 1})
            assert started.status_code == 202, started.text
            task_id = started.json()["task_id"]
            task_url = url + f"/tasks/{task_id}"
            assert old_request_sent.wait(5), "provider did not reach its second request"
            pause = client.post(task_url + "/pause")
            assert pause.status_code == 200, pause.text
            edited = client.post(url + "/tools", json={"tool": "update_feature_parameters", "expected_version": 1,
                "arguments": {"feature_id": "shell", "parameters": {"wall_thickness": 2.4}}})
            assert edited.status_code == 200, edited.text
            assert not old_reply_returned.is_set(), "manual edit happened after the old response"
            manual = edited.json()["project"]
            assert manual["current_version"] == 2 and manual["ai_paused"]
            paused = client.get(task_url).json()
            assert paused["status"] == "paused" and set(paused["conversation"]["read_tools"]) == set(reads)
            if not resume_before_old_reply:
                release_old_reply.set()
                assert old_reply_returned.wait(5)
                time.sleep(0.05)
                assert client.get(task_url).json() == paused
                assert client.get(url).json() == manual
            resumed = client.post(task_url + "/resume")
            assert resumed.status_code == 200, resumed.text
            assert resumed.json()["id"] == task_id and resumed.json()["source_version"] == 3
            assert resumed.json()["payload"]["attempt"] == 1
            release_old_reply.set()
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                final_task = client.get(task_url).json()
                if final_task["status"] in ("completed", "failed", "cancelled", "paused"):
                    break
                time.sleep(0.01)
            assert final_task["status"] == "completed", final_task
            final = client.get(url).json()
            assert final["current_version"] == 4
            assert final["features"][0]["parameters"]["wall_thickness"] == 2.5
            assert len(claim_owners) == 2 and claim_owners[0] != claim_owners[1]
            assert client.get(url + "/versions/2").json() == manual
            with store.connect() as db:
                assert db.execute("SELECT COUNT(*) FROM task_steps WHERE task_id=? AND step_key LIKE '%stale-wall'", (task_id,)).fetchone()[0] == 0
                assert db.execute("SELECT COUNT(*) FROM task_steps WHERE task_id=? AND tool='update_feature_parameters' AND status='completed'", (task_id,)).fetchone()[0] == 1
                assert db.execute("SELECT COUNT(*) FROM versions WHERE project_id=?", (project["id"],)).fetchone()[0] == 4
            events = client.get(task_url + "/events?after=0").json()
            assert [event["sequence"] for event in events] == list(range(1, len(events) + 1))
            assert sum(event["event"] == "task_paused" for event in events) == 1
        finally:
            release_old_reply.set()


@pytest.mark.parametrize("next_owner", [None, "worker-2"])
def test_waiting_model_pause_revokes_old_worker_without_overwriting_resume(tmp_path, next_owner):
    store, service, owner, project, task = task_fixture(tmp_path)
    try:
        store.claim_task("worker-1")
        conversation = {"design_version": 1, "messages": [{"role": "user", "content": "继续"}],
                        "pending_calls": [{"id": "pending"}], "turns": 2}
        assert store.task_checkpoint(task["id"], "worker-1", stage="waiting_for_model", conversation=conversation) == "running"
        assert store.control_task(project.id, task["id"], "pause")["status"] == "paused"
        resumed = store.control_task(project.id, task["id"], "resume")
        assert resumed["conversation"] == conversation and resumed["payload"]["attempt"] == 0
        if next_owner:
            assert store.claim_task(next_owner)["id"] == task["id"]
            store.begin_task_step(task["id"], next_owner, "fresh", "update_feature_parameters", {})
        before = store.get_task(project.id, task["id"])
        assert store.renew_task_lease(task["id"], "worker-1") is False
        assert store.task_checkpoint(task["id"], "worker-1", stage="completed", conversation={"stale": True}) == "lease_lost"
        assert store.finish_task(task["id"], "worker-1", "failed", error={"code": "old_response"}) is False
        with pytest.raises(DesignError) as error:
            store.begin_task_step(task["id"], "worker-1", "stale", "update_feature_parameters", {})
        assert error.value.code == "task_lease_lost"
        for finish_step in (store.complete_task_step, store.fail_task_step):
            with pytest.raises(DesignError) as error:
                finish_step(task["id"], "worker-1", "fresh", {"stale": True})
            assert error.value.code == "task_lease_lost"
        changed = project.model_copy(deep=True)
        changed.current_version = 2
        artifact = store.artifacts / "stale-result"
        artifact.mkdir()
        with pytest.raises(DesignError) as error:
            store.save(changed, 1, artifact, "old reply", task_context=(task["id"], "worker-1", "fresh", {"version": 2}))
        assert error.value.code == "task_lease_lost"
        assert store.load(project.id).current_version == 1
        store.release_worker_tasks("worker-1")
        assert store.get_task(project.id, task["id"]) == before
        with store.connect() as db:
            row = db.execute("SELECT lease_owner,lease_expires_at FROM design_tasks WHERE id=?", (task["id"],)).fetchone()
        assert row == (None, None) if next_owner is None else row[0] == next_owner and row[1] is not None
    finally:
        asyncio.run(service.close())


@pytest.mark.parametrize("stage", ["tool:update_feature_parameters", "executing_tools", "waiting_for_analysis", "waiting_for_model"])
def test_pause_with_running_step_keeps_cad_commit_protected(tmp_path, stage):
    store, service, owner, project, task = task_fixture(tmp_path)
    try:
        store.claim_task("worker-1")
        arguments = {"feature_id": "shell", "parameters": {"wall_thickness": 2.5}}
        store.begin_task_step(task["id"], "worker-1", "wall", "update_feature_parameters", arguments)
        store.task_checkpoint(task["id"], "worker-1", stage=stage)
        files = {path.relative_to(store.artifacts): path.read_bytes() for path in store.artifacts.rglob("*") if path.is_file()}
        paused = store.control_task(project.id, task["id"], "pause")
        assert paused["status"] == "running" and paused["pause_requested"]
        with pytest.raises(DesignError) as error:
            asyncio.run(service.tool(project.id, "update_feature_parameters", 1, arguments, actor="ai", actor_user_id=owner["id"],
                task_context={"task_id": task["id"], "worker_id": "worker-1", "step_key": "wall"}))
        assert error.value.code == "task_interrupted"
        assert store.load(project.id).current_version == 1
        assert {path.relative_to(store.artifacts): path.read_bytes() for path in store.artifacts.rglob("*") if path.is_file()} == files
        assert store.task_checkpoint(task["id"], "worker-1") == "paused"
        with store.connect() as db:
            assert db.execute("SELECT COUNT(*) FROM operations WHERE status='success' AND version=2").fetchone()[0] == 0
    finally:
        asyncio.run(service.close())


def test_model_wait_pause_does_not_override_pending_cancellation(tmp_path):
    store, service, owner, project, task = task_fixture(tmp_path)
    try:
        store.claim_task("worker-1")
        assert store.task_checkpoint(task["id"], "worker-1", stage="waiting_for_model") == "running"
        assert store.control_task(project.id, task["id"], "cancel")["cancel_requested"]
        paused = store.control_task(project.id, task["id"], "pause")
        assert paused["status"] == "running" and paused["cancel_requested"] and paused["pause_requested"]
        assert store.task_checkpoint(task["id"], "worker-1") == "cancelled"
        with pytest.raises(DesignError) as error:
            store.control_task(project.id, task["id"], "resume")
        assert error.value.code == "task_not_paused"
    finally:
        asyncio.run(service.close())


def test_worker_shutdown_requeues_its_current_claim_and_keeps_conversation(tmp_path, monkeypatch):
    store, service, owner, project, task = task_fixture(tmp_path)

    async def check():
        started = asyncio.Event()
        conversation = {"design_version": 1, "messages": [{"role": "user", "content": "继续"}]}
        claim_owners = []

        async def waiting_agent(*args, **kwargs):
            claim_owners.append(kwargs["worker_id"])
            assert store.task_checkpoint(task["id"], kwargs["worker_id"], stage="waiting_for_model",
                                         conversation=conversation) == "running"
            started.set()
            await asyncio.Event().wait()

        monkeypatch.setattr("app.agent.run_agent", waiting_agent)
        await service.start()
        try:
            await asyncio.wait_for(started.wait(), 2)
            assert len(claim_owners) == 1
            assert claim_owners[0] != service.worker_id
        finally:
            await service.close()
        requeued = store.get_task(project.id, task["id"])
        assert requeued["status"] == "queued" and requeued["conversation"] == conversation
        with store.connect() as db:
            assert db.execute("SELECT lease_owner,lease_expires_at FROM design_tasks WHERE id=?", (task["id"],)).fetchone() == (None, None)

    asyncio.run(check())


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
