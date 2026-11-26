"""SQLite submission/step boundaries only; no model, CAD or solver is run."""

import json
import sqlite3
from contextlib import contextmanager
from uuid import uuid4

import pytest

from app.domain import Project, now
from app.store import DesignError, Store


def setup_submission(tmp_path, analysis_type="dynamics", role="editor"):
    store = Store(tmp_path)
    admin = store.create_initial_admin("admin", "test-hash")
    owner = store.create_user("owner", "test-hash")
    user = admin if role == "admin" else owner if role == "owner" else store.create_user("editor", "test-hash")
    project = Project(template_id="blank", name="analysis receipt")
    store.save(project, 0, store.artifacts / "initial", "test setup", owner_id=owner["id"])
    if role == "editor":
        store.set_project_member(project.id, user["username"], "editor")
    task = store.create_task(project.id, user["id"], 1, {"message": "analysis", "attempt": 0})
    store.claim_task("worker-1")
    arguments = {"expected_version": 1, "duration_s": 0.01}
    tool = "run_dynamics" if analysis_type == "dynamics" else "run_static_analysis"
    context = {"task_id": task["id"], "worker_id": "worker-1", "step_key": "0:analysis",
               "tool": tool, "arguments": arguments}
    store.begin_task_step(task["id"], "worker-1", context["step_key"], tool, arguments)
    run = {"run_id": str(uuid4()), "project_id": project.id, "user_id": user["id"],
           "design_version": 1, "analysis_type": analysis_type, "status": "running",
           "request": arguments, "material_revisions": {}, "input_sha256": None,
           "result": None, "error": None, "stale": False, "created_at": now(), "updated_at": now()}
    return store, admin, owner, user, project, context, run


@pytest.mark.parametrize("analysis_type", ["dynamics", "static"])
def test_analysis_receipt_replays_original_run_after_restart_and_allows_new_step(tmp_path, analysis_type):
    store, _, _, user, project, context, run = setup_submission(tmp_path, analysis_type)
    assert store.create_analysis_run(run, user["id"], context) == run
    receipt = {"run_id": run["run_id"], "analysis_type": analysis_type, "design_version": 1, "status": "running"}
    step = store.begin_task_step(context["task_id"], "worker-1", context["step_key"],
                                 context["tool"], dict(reversed(list(context["arguments"].items()))))
    assert step == {"status": "completed", "source_version": 1, "result": receipt}
    completed_events = [event for event in store.task_events(project.id, context["task_id"])
                        if event["event"] == "step_completed"]
    assert [event["data"] for event in completed_events] == [{
        "step_key": context["step_key"], "run_id": run["run_id"],
        "design_version": 1, "analysis_type": analysis_type,
    }]

    store.release_worker_tasks("worker-1")
    restarted = Store(tmp_path)
    restarted.recover_interrupted_analysis_runs()
    assert restarted.claim_task("worker-2")["id"] == context["task_id"]
    replay_context = {**context, "worker_id": "worker-2"}
    replay = restarted.create_analysis_run({**run, "run_id": str(uuid4())}, user["id"], replay_context)
    assert replay["run_id"] == run["run_id"]
    assert replay["status"] == "failed"
    assert replay["error"]["code"] == "worker_interrupted"
    assert restarted.get_analysis_run(project.id, run["run_id"], analysis_type) == replay
    with restarted.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM analysis_runs").fetchone()[0] == 1
        assert json.loads(db.execute("SELECT result_json FROM task_steps WHERE task_id=? AND step_key=?",
                                     (context["task_id"], context["step_key"])).fetchone()[0]) == receipt
    assert len([event for event in restarted.task_events(project.id, context["task_id"])
                if event["event"] == "step_completed"]) == 1

    retry_context = {**replay_context, "step_key": "0:explicit-retry"}
    restarted.begin_task_step(context["task_id"], "worker-2", retry_context["step_key"],
                              context["tool"], context["arguments"])
    retry = {**run, "run_id": str(uuid4())}
    assert restarted.create_analysis_run(retry, user["id"], retry_context)["run_id"] == retry["run_id"]
    with restarted.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM analysis_runs").fetchone()[0] == 2
    assert restarted.load(project.id).current_version == 1


@pytest.mark.parametrize("table,action", [("task_steps", sqlite3.SQLITE_UPDATE),
                                         ("task_events", sqlite3.SQLITE_INSERT)])
def test_analysis_submission_rolls_back_run_receipt_and_event(monkeypatch, tmp_path, table, action):
    store, _, _, user, project, context, run = setup_submission(tmp_path)
    original_connect = Store.connect

    @contextmanager
    def deny_receipt_write(self):
        with original_connect(self) as db:
            def authorize(operation, first, second, database, source):
                return sqlite3.SQLITE_DENY if operation == action and first == table else sqlite3.SQLITE_OK
            db.set_authorizer(authorize)
            yield db

    monkeypatch.setattr(Store, "connect", deny_receipt_write)
    with pytest.raises(sqlite3.DatabaseError, match="not authorized"):
        store.create_analysis_run(run, user["id"], context)
    monkeypatch.setattr(Store, "connect", original_connect)
    with store.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM analysis_runs").fetchone()[0] == 0
        assert db.execute("SELECT status,result_json FROM task_steps WHERE task_id=? AND step_key=?",
                          (context["task_id"], context["step_key"])).fetchone() == ("running", None)
    assert not [event for event in store.task_events(project.id, context["task_id"])
                if event["event"] == "step_completed"]


@pytest.mark.parametrize("role", ["owner", "admin"])
def test_analysis_submission_accepts_project_owner_or_admin_task(tmp_path, role):
    store, _, _, user, _, context, run = setup_submission(tmp_path, role=role)
    assert store.create_analysis_run(run, user["id"], context)["run_id"] == run["run_id"]


@pytest.mark.parametrize("change,code", [("revoked", "read_only"), ("viewer", "read_only"),
                                        ("revision", "version_conflict")])
def test_analysis_submission_rechecks_role_and_revision(tmp_path, change, code):
    store, _, _, user, project, context, run = setup_submission(tmp_path)
    if change == "revoked":
        store.remove_project_member(project.id, user["username"])
    elif change == "viewer":
        store.set_project_member(project.id, user["username"], "viewer")
    else:
        with store.connect() as db:
            db.execute("UPDATE projects SET version=2 WHERE id=?", (project.id,))
    with pytest.raises(DesignError) as error:
        store.create_analysis_run(run, user["id"], context)
    assert error.value.code == code
    with store.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM analysis_runs").fetchone()[0] == 0
        assert db.execute("SELECT status FROM task_steps WHERE task_id=? AND step_key=?",
                          (context["task_id"], context["step_key"])).fetchone()[0] == "running"


@pytest.mark.parametrize("change,code", [
    ("missing_context", "task_step_invalid"), ("project", "task_step_invalid"),
    ("actor", "task_step_invalid"), ("worker", "task_lease_lost"),
    ("expired_lease", "task_lease_lost"), ("queued", "task_lease_lost"),
    ("pause", "task_interrupted"), ("cancel", "task_interrupted"),
    ("tool", "task_step_conflict"), ("arguments", "task_step_conflict"),
    ("source", "task_step_conflict"), ("missing_step", "task_step_invalid"),
    ("failed_step", "task_step_invalid"), ("unbound_receipt", "task_step_invalid"),
])
def test_analysis_submission_rejects_invalid_task_context(tmp_path, change, code):
    store, admin, owner, user, project, context, run = setup_submission(tmp_path)
    context = {**context, "arguments": dict(context["arguments"])}
    actor_id = user["id"]
    if change == "missing_context":
        context.pop("arguments")
    elif change == "project":
        other = Project(template_id="blank", name="other project")
        store.save(other, 0, store.artifacts / "other", "test setup", owner_id=owner["id"])
        store.set_project_member(other.id, user["username"], "editor")
        run = {**run, "project_id": other.id}
    elif change == "actor":
        actor_id = admin["id"]
    elif change == "worker":
        context["worker_id"] = "worker-2"
    elif change == "expired_lease":
        with store.connect() as db:
            db.execute("UPDATE design_tasks SET lease_expires_at=0 WHERE id=?", (context["task_id"],))
    elif change == "queued":
        store.release_worker_tasks("worker-1")
    elif change in ("pause", "cancel"):
        store.control_task(project.id, context["task_id"], change)
    elif change == "tool":
        with store.connect() as db:
            db.execute("UPDATE task_steps SET tool='run_static_analysis' WHERE task_id=? AND step_key=?",
                       (context["task_id"], context["step_key"]))
    elif change == "arguments":
        context["arguments"]["duration_s"] = 0.02
    elif change == "source":
        with store.connect() as db:
            db.execute("UPDATE task_steps SET source_version=2 WHERE task_id=? AND step_key=?",
                       (context["task_id"], context["step_key"]))
    elif change == "missing_step":
        context["step_key"] = "0:not-started"
    elif change == "failed_step":
        store.fail_task_step(context["task_id"], "worker-1", context["step_key"], {"code": "failed"})
    elif change == "unbound_receipt":
        store.complete_task_step(context["task_id"], "worker-1", context["step_key"], {
            "run_id": str(uuid4()), "analysis_type": "dynamics", "design_version": 1, "status": "running",
        })
    events_before = store.task_events(project.id, context["task_id"])
    with pytest.raises(DesignError) as error:
        store.create_analysis_run(run, actor_id, context)
    assert error.value.code == code
    assert store.task_events(project.id, context["task_id"]) == events_before
    with store.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM analysis_runs").fetchone()[0] == 0


@pytest.mark.parametrize("revision", ["same_revision", "manual_revision"])
def test_analysis_pause_resume_preserves_only_current_version_checkpoint(tmp_path, revision):
    store, _, _, user, project, context, run = setup_submission(tmp_path)
    store.create_analysis_run(run, user["id"], context)
    # The task began at v1; an AI tool has committed v2 before this checkpoint.
    design_key = "0:design-before-wait"
    store.begin_task_step(context["task_id"], "worker-1", design_key, "update_design_spec", {})
    current = project.model_copy(update={"current_version": 2})
    store.save(current, 1, store.artifacts / "ai-v2", "AI design change",
               task_context=(context["task_id"], "worker-1", design_key, {"version": 2}))
    assert store.get_task(project.id, context["task_id"])["source_version"] == 1
    state = {"design_version": 2, "messages": [{"role": "user", "content": "analysis"}],
             "pending_calls": [{"id": "read-analysis", "function": {"name": "get_analysis_result",
                 "arguments": json.dumps({"analysis_type": "dynamics", "run_id": run["run_id"]})}}],
             "observed_analyses": {run["run_id"]: "dynamics"}, "turns": 7,
             "read_tools": ["get_capabilities"], "repair_pending": False, "repair_attempts": 0}
    assert store.control_task(project.id, context["task_id"], "pause")["status"] == "running"
    assert store.task_checkpoint(context["task_id"], "worker-1", stage="waiting_for_analysis",
                                 conversation=state) == "paused"
    if revision == "manual_revision":
        changed = current.model_copy(update={"current_version": 3, "ai_paused": True})
        store.save(changed, 2, store.artifacts / "manual-v3", "manual design change")
    resumed = store.control_task(project.id, context["task_id"], "resume")
    claimed = store.claim_task("worker-2")
    assert resumed["status"] == "queued"
    assert claimed["id"] == context["task_id"]
    assert claimed["source_version"] == (3 if revision == "manual_revision" else 2)
    assert claimed["conversation"] == ({} if revision == "manual_revision" else state)
    assert claimed["payload"]["attempt"] == (1 if revision == "manual_revision" else 0)
    with store.connect() as db:
        assert db.execute("SELECT id FROM analysis_runs").fetchall() == [(run["run_id"],)]
