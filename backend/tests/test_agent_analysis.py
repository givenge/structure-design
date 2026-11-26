"""Controlled analysis tools with isolated Store/API boundaries and solver doubles."""
import asyncio
import copy
import hashlib
import json
from pathlib import Path
import time
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.agent import ConfigPatch, REQUIRED_READS, TaskInterrupted, run_agent, update_config
import app.agent as agent_module
from app.domain import now
from app.dynamics import DynamicsRequest, DynamicsWorkerResult, TrajectoryCheck
from app.main import create_app
from app.service import DesignService
from app.static_analysis import StaticAnalysisRequest, StaticAnalysisResult
from app.store import DesignError, Store
from auth_helpers import login
from test_domain_service import fake_geometry


def analysis_geometry(project, directory, *, mesh_instance_id=None):
    geometry = fake_geometry(project, directory)
    for part in geometry["parts"]:
        part["mass_properties"] = {"center_of_mass_mm": [.5, .5, .5],
                                   "inertia_tensor_mm5": [[1, 0, 0], [0, 1, 0], [0, 0, 1]]}
    if mesh_instance_id:
        source = Path(directory) / "static-part.step"
        source.write_bytes(b"isolated analysis test source; not a real STEP")
        geometry["mesh_source"] = {"design_version": project["current_version"],
                                   "instance_id": mesh_instance_id, "file_name": source.name,
                                   "size": source.stat().st_size,
                                   "sha256": hashlib.sha256(source.read_bytes()).hexdigest()}
    return geometry


def dynamics_arguments(version=1):
    return {"expected_version": version, "duration_s": 1, "time_step_s": .001}


def static_arguments(version=1):
    return {"expected_version": version, "instance_id": "shell", "target_element_size_mm": 1,
            "regions": [{"region_id": "support", "name": "固定端", "origin_mm": [0, 0, 0], "normal": [-1, 0, 0]},
                        {"region_id": "load", "name": "加载端", "origin_mm": [1, 0, 0], "normal": [1, 0, 0]}],
            "boundaries": [{"boundary_id": "fixed", "region_id": "support", "kind": "fixed"},
                           {"boundary_id": "force", "region_id": "load", "kind": "force", "force_n": [10, 0, 0]}]}


async def leave_analysis_running(*args, **kwargs):
    """Submission remains real; this test does not run a native solver."""


@pytest.fixture
def analysis_api(tmp_path, monkeypatch):
    monkeypatch.setattr(DesignService, "_execute_dynamics", leave_analysis_running)
    monkeypatch.setattr(DesignService, "_execute_static_analysis", leave_analysis_running)
    with TestClient(create_app(tmp_path, build=analysis_geometry)) as client:
        owner = login(client)
        project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
        yield client, client.app.state.service, owner, project


def call_tool(client, project, name, arguments, *, version=None):
    return client.post(f"/api/v1/projects/{project['id']}/tools", json={
        "tool": name, "expected_version": project["current_version"] if version is None else version,
        "arguments": arguments})


def assign_steel(client, project):
    response = call_tool(client, project, "update_part_manufacturing",
                         {"definition_id": "shell", "material_id": "cnc-45"})
    assert response.status_code == 200, response.text
    return response.json()["project"]


def finish_run(store, project_id, run_id, *, result=None, status="completed", stale=False,
               error_message="isolated solver failure"):
    run = store.get_analysis_run_for_id(run_id)
    return store.update_analysis_run(project_id, run_id, {
        "status": status, "analysis_type": run.get("analysis_type", "dynamics"),
        "input_sha256": run["input_sha256"] or "a" * 64,
        "material_revisions": run["material_revisions"], "result": result,
        "error": {"code": "chrono_failed", "message": error_message} if status == "failed" else None,
        "stale": stale, "updated_at": now()})


def dynamic_result(version=1):
    body = {"instance_id": "shell", "position_m": [0, 0, 0], "velocity_m_s": [0, 0, 0],
            "acceleration_m_s2": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1],
            "angular_velocity_rad_s": [0, 0, 0], "angular_acceleration_rad_s2": [0, 0, 0]}
    trajectory = TrajectoryCheck(status="clear", design_version=version, initial_time_s=0, final_time_s=1,
                                 last_checked_time_s=1, solver_sample_count=1001, checked_sample_count=1001,
                                 interpolated_sample_count=0, pair_count=0, pair_check_count=0,
                                 clearance_threshold_mm=1, requested_surface_motion_mm=1,
                                 maximum_surface_motion_mm=0, coverage_complete=True,
                                 initial_penetrations=[], collisions=[], near_pairs=[])
    return DynamicsWorkerResult(protocol_version="1", solver="PyChrono 10.0.0", design_version=version,
                                trajectory=trajectory,
                                samples=[{"time_s": index / 1000, "bodies": [body],
                                          "joint_reactions": [], "spring_reactions": []}
                                         for index in range(1001)]).model_dump(mode="json")


def static_result(project):
    material = next(part for part in project.part_definitions if part.definition_id == "shell").manufacturing.material
    mesh = {"gmsh_version": "4.15.2", "element_type": "C3D10", "node_count": 4, "element_count": 1,
            "estimated_element_count": 24, "minimum_scaled_jacobian": .5, "target_element_size_m": .001,
            "elements_through_thickness": 3, "thickness_projection_span_m": None,
            "maximum_element_projection_m": None,
            "regions": {name: {"surface_count": 1, "area_m2": 1e-6} for name in ("support", "load")}}
    field = {"file_name": "field.bin", "size": 136, "sha256": "f" * 64, "vertex_count": 4,
             "triangle_count": 1, "minimum_von_mises_pa": 50, "maximum_von_mises_pa": 80,
             "maximum_displacement_m": 1e-5}
    return StaticAnalysisResult(protocol_version="1", solver="CalculiX 2.23", design_version=project.current_version,
                                instance_id="shell", material_id=material.material_id, material_revision=material.revision,
                                material_source=material.source, data_scope=material.data_scope,
                                test_conditions=material.test_conditions, mesh=mesh, converged=True, increments=1,
                                maximum_displacement_m=1e-5, maximum_von_mises_pa=100,
                                allowable_stress_pa=None, allowable_source=None, safety_factor=None,
                                reactions=[{"region_id": "support", "force_n": [-10, 0, 0], "moment_nm": [0, 0, 0]}],
                                force_balance_relative_error=0, moment_balance_relative_error=0,
                                field_file=field, diagnostics=[]).model_dump(mode="json")


def save_fixture_revision(store, project, mutate):
    previous = project.current_version
    mutate(project)
    project.current_version += 1
    project.checks = []
    directory = store.artifacts / f"fixture-{uuid4()}"
    directory.mkdir()
    project.geometry = analysis_geometry(project.model_dump(), directory)
    store.save(project, previous, directory, "isolated fixture revision")
    return store.load(project.id)


@pytest.mark.parametrize("kind,tool,arguments", [
    ("dynamics", "run_dynamics", dynamics_arguments), ("static", "run_static_analysis", static_arguments)])
def test_analysis_tools_reuse_service_submission_and_preserve_version(analysis_api, monkeypatch, kind, tool, arguments):
    client, service, owner, project = analysis_api
    if kind == "static":
        project = assign_steel(client, project)
    submitted = []
    original = getattr(service, tool)

    async def submit(*args, **kwargs):
        submitted.append((args, kwargs))
        return await original(*args, **kwargs)

    monkeypatch.setattr(service, tool, submit)
    response = call_tool(client, project, tool, arguments(project["current_version"]))
    assert response.status_code == 200, response.text
    started = response.json()["result"]
    assert started == {"run_id": started["run_id"], "analysis_type": kind,
                       "design_version": project["current_version"], "status": "running"}
    assert len(submitted) == 1
    persisted = service.store.get_analysis_run(project["id"], started["run_id"], kind)
    assert persisted["user_id"] == owner["id"]
    assert persisted["request"]["expected_version"] == project["current_version"]
    assert persisted["material_revisions"]
    assert service.store.load(project["id"]).current_version == project["current_version"]
    assert len(service.store.list_analysis_runs(project["id"], analysis_type=kind)) == 1
    mismatch = call_tool(client, project, tool, arguments(project["current_version"] + 1))
    assert mismatch.status_code == 409, mismatch.text
    obsolete = call_tool(client, project, tool, arguments(project["current_version"]), version=project["current_version"] + 1)
    assert obsolete.status_code == 409, obsolete.text
    assert len(submitted) == 1


@pytest.mark.parametrize("kind", ["dynamics", "static"])
def test_immediate_analysis_cancel_persists_before_worker_start(analysis_api, monkeypatch, kind):
    client, service, owner, project = analysis_api
    if kind == "static":
        project = assign_steel(client, project)
    worker_started = []

    async def worker(*args, **kwargs):
        worker_started.append(True)
        raise AssertionError("A worker must not start before immediate cancellation")

    monkeypatch.setattr(service, "_execute_dynamics" if kind == "dynamics" else "_execute_static_analysis", worker)

    async def exercise():
        if kind == "dynamics":
            run = await service.run_dynamics(project["id"], DynamicsRequest(**dynamics_arguments(project["current_version"])), owner["id"])
            await service.cancel_dynamics(project["id"], run.run_id)
        else:
            run = await service.run_static_analysis(project["id"], StaticAnalysisRequest(**static_arguments(project["current_version"])), owner["id"])
            await service.cancel_static_analysis(project["id"], run.run_id)
        persisted = service.store.get_analysis_run(project["id"], run.run_id, kind)
        assert persisted["status"] == "cancelled" and persisted["result"] is None
        assert persisted["error"]["code"] == "cancelled"
        assert persisted["design_version"] == project["current_version"]
        assert len(service.store.list_analysis_runs(project["id"], analysis_type=kind)) == 1
        assert worker_started == []

    asyncio.run(exercise())


def test_analysis_tool_permissions_and_project_type_boundaries(analysis_api):
    client, service, _, project = analysis_api
    started = call_tool(client, project, "run_dynamics", dynamics_arguments()).json()["result"]
    arguments = {"analysis_type": "dynamics", "run_id": started["run_id"]}
    wrong_type = call_tool(client, project, "get_analysis_result", {**arguments, "analysis_type": "static"})
    assert wrong_type.status_code == 404, wrong_type.text
    other = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
    wrong_project = call_tool(client, other, "get_analysis_result", arguments)
    assert wrong_project.status_code == 404, wrong_project.text
    response = client.post("/api/v1/admin/users", json={"username": "viewer", "password": "SyntheticViewerPassword42!"})
    assert response.status_code == 200, response.text
    service.store.set_project_member(project["id"], "viewer", "viewer")
    viewer = login(client, "viewer", "SyntheticViewerPassword42!")
    denied = call_tool(client, project, "run_dynamics", dynamics_arguments())
    assert denied.status_code == 403, denied.text
    assert len(service.store.list_analysis_runs(project["id"])) == 1
    assert client.get(f"/api/v1/projects/{project['id']}/analyses/dynamics/{started['run_id']}").status_code == 200
    observed = service.get_analysis_result(project["id"], started["run_id"], "dynamics", viewer["id"])
    assert observed["analysis"]["status"] == "running"
    service.store.remove_project_member(project["id"], "viewer")
    with pytest.raises(DesignError) as error:
        service.get_analysis_result(project["id"], started["run_id"], "dynamics", viewer["id"])
    assert error.value.code == "permission_revoked"


def test_analysis_read_bounds_dynamic_samples_and_preserves_static_result(analysis_api):
    client, service, _, project = analysis_api
    started = call_tool(client, project, "run_dynamics", dynamics_arguments()).json()["result"]
    full = dynamic_result()
    finish_run(service.store, project["id"], started["run_id"], result=full)
    response = call_tool(client, project, "get_analysis_result",
                         {"analysis_type": "dynamics", "run_id": started["run_id"]})
    assert response.status_code == 200, response.text
    observed = response.json()["result"]["analysis"]
    assert observed["run_id"] == started["run_id"] and observed["analysis_type"] == "dynamics"
    assert observed["design_version"] == 1 and observed["status"] == "completed" and observed["stale"] is False
    assert observed["input_sha256"] and observed["material_revisions"] and observed["request"]
    assert "samples" not in observed["result"]
    assert observed["result"]["sample_count"] == 1001
    assert observed["result"]["time_range_s"] == [0, 1]
    assert observed["result"]["solver"] == full["solver"]
    assert observed["result"]["trajectory"]["coverage_complete"] is True
    assert service.store.get_analysis_run(project["id"], started["run_id"])["result"]["samples"] == full["samples"]
    project = assign_steel(client, project)
    static = call_tool(client, project, "run_static_analysis", static_arguments(project["current_version"])).json()["result"]
    retained = static_result(service.store.load(project["id"]))
    finish_run(service.store, project["id"], static["run_id"], result=retained)
    response = call_tool(client, project, "get_analysis_result", {"analysis_type": "static", "run_id": static["run_id"]})
    assert response.status_code == 200, response.text
    assert response.json()["result"]["analysis"]["result"] == retained
    old = call_tool(client, project, "get_analysis_result", {"analysis_type": "dynamics", "run_id": started["run_id"]})
    assert old.json()["result"]["analysis"]["stale"] is True


def test_analysis_tool_refuses_summary_over_size_limit(analysis_api):
    client, service, _, project = analysis_api
    started = call_tool(client, project, "run_dynamics", dynamics_arguments()).json()["result"]
    finish_run(service.store, project["id"], started["run_id"], status="failed", error_message="x" * (70 * 1024))
    response = call_tool(client, project, "get_analysis_result",
                         {"analysis_type": "dynamics", "run_id": started["run_id"]})
    assert response.status_code == 422, response.text
    assert "analysis_summary_too_large" in response.text
    assert len(response.content) < 1024


@pytest.mark.parametrize("kind", ["dynamics", "static"])
def test_analysis_reader_rejects_stored_result_identity_mismatch(analysis_api, kind):
    client, service, owner, project = analysis_api
    if kind == "dynamics":
        started = call_tool(client, project, "run_dynamics", dynamics_arguments()).json()["result"]
        corrupted = dynamic_result(version=2)
    else:
        project = assign_steel(client, project)
        started = call_tool(client, project, "run_static_analysis", static_arguments(project["current_version"])).json()["result"]
        corrupted = static_result(service.store.load(project["id"]))
        corrupted["instance_id"] = "lid"
    finish_run(service.store, project["id"], started["run_id"], result=corrupted)
    stored = service.store.get_analysis_run(project["id"], started["run_id"], kind)
    assert stored["status"] == "completed" and stored["stale"] is False
    assert stored["result"] == corrupted
    with pytest.raises(DesignError) as error:
        service.get_analysis_result(project["id"], started["run_id"], kind, owner["id"])
    assert error.value.code == "invalid_analysis_result" and error.value.status == 500
    response = call_tool(client, project, "get_analysis_result", {"analysis_type": kind, "run_id": started["run_id"]})
    assert response.status_code == 500, response.text
    assert "invalid_analysis_result" in response.text


def test_static_tool_rejects_missing_physics_and_unavailable_snapshot(analysis_api):
    client, service, _, project = analysis_api
    def remove_material(current):
        next(part for part in current.part_definitions if part.definition_id == "shell").manufacturing = None
    current = save_fixture_revision(service.store, service.store.load(project["id"]), remove_material)
    project = current.model_dump(mode="json")
    missing = call_tool(client, project, "run_static_analysis", static_arguments(project["current_version"]))
    assert missing.status_code == 422, missing.text
    assert not service.store.list_analysis_runs(project["id"], analysis_type="static")
    project = assign_steel(client, project)
    arguments = static_arguments(project["current_version"])
    arguments["dynamics_snapshot"] = {"run_id": str(uuid4()), "sample_time_s": .5, "bindings": []}
    snapshot = call_tool(client, project, "run_static_analysis", arguments)
    assert snapshot.status_code == 422, snapshot.text
    assert not service.store.list_analysis_runs(project["id"], analysis_type="static")


def model_call(name, arguments, identifier):
    return {"id": identifier, "type": "function", "function": {"name": name, "arguments": json.dumps(arguments)}}


def model_client(monkeypatch, replies):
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
            requests.append(copy.deepcopy(kwargs["json"]))
            return Reply(replies.pop(0) if replies else {"role": "assistant", "content": "分析已完成。"})

    monkeypatch.setattr("app.agent.httpx.AsyncClient", Client)
    return requests


@pytest.fixture
def analysis_agent(tmp_path, monkeypatch):
    store = Store(tmp_path)
    owner = store.create_initial_admin("admin", "isolated-test-hash")
    service = DesignService(store, build=analysis_geometry)
    project = asyncio.run(service.create(owner_id=owner["id"]))
    update_config(tmp_path, ConfigPatch(mode="openai_compatible", model="test-model", base_url="https://model.example/v1"))
    monkeypatch.setattr(DesignService, "_execute_dynamics", leave_analysis_running)
    try:
        yield store, service, owner, project
    finally:
        asyncio.run(service.close())


def task_state(*calls, repair_pending=False, repair_attempts=0):
    return {"messages": [{"role": "system", "content": "isolated frozen test instructions"},
                         {"role": "user", "content": "分析当前设计"}],
            "pending_calls": list(calls), "turns": 1, "read_tools": sorted(REQUIRED_READS | {"list_assembly"}),
            "repair_pending": repair_pending, "repair_attempts": repair_attempts}


def claim_analysis_task(store, owner, project, state):
    task = store.create_task(project.id, owner["id"], project.current_version, {"message": "分析当前设计", "attempt": 0})
    store.claim_task("worker-1")
    store.task_checkpoint(task["id"], "worker-1", conversation=state)
    return store.get_task(project.id, task["id"])


def execute_agent(service, owner, project, task, worker="worker-1"):
    return asyncio.run(run_agent(service, project.id, project.current_version, task["payload"]["message"],
                                 user_id=owner["id"], task_id=task["id"], worker_id=worker,
                                 conversation_state=task["conversation"]))


def test_agent_requires_design_and_assembly_reads_before_analysis(analysis_agent, monkeypatch):
    store, service, owner, project = analysis_agent
    replies = [{"role": "assistant", "content": None, "tool_calls": [model_call("run_dynamics", dynamics_arguments(), "early")]},
               {"role": "assistant", "content": None, "tool_calls": [model_call(name, {}, f"read-{name}") for name in sorted(REQUIRED_READS)]},
               {"role": "assistant", "content": None, "tool_calls": [model_call("run_dynamics", dynamics_arguments(), "no-assembly")]},
               {"role": "assistant", "content": None, "tool_calls": [model_call("list_assembly", {}, "assembly"),
                                                                       model_call("run_dynamics", dynamics_arguments(), "allowed")]}]
    requests = model_client(monkeypatch, replies)
    result = asyncio.run(run_agent(service, project.id, 1, "分析当前设计", user_id=owner["id"]))
    failures = [call for call in result["tool_calls"] if call.get("error") == "planning_required"]
    assert len(failures) == 2
    assert len(store.list_analysis_runs(project.id)) == 1
    schemas = {item["function"]["name"] for item in requests[0]["tools"]}
    assert {"run_dynamics", "run_static_analysis", "get_analysis_result"} <= schemas
    assert any("running" in message or "运行中" in message for message in result["messages"])


def test_running_analysis_preserves_cad_repair_and_trusted_task_context(analysis_agent, monkeypatch):
    store, service, owner, project = analysis_agent
    state = task_state(model_call("run_dynamics", dynamics_arguments(), "start"), repair_pending=True, repair_attempts=1)
    task = claim_analysis_task(store, owner, project, state)
    model_client(monkeypatch, [])
    contexts = []
    original = service.tool

    async def tool(*args, **kwargs):
        if args[1] == "run_dynamics":
            contexts.append(copy.deepcopy(kwargs.get("task_context")))
        return await original(*args, **kwargs)

    monkeypatch.setattr(service, "tool", tool)
    result = execute_agent(service, owner, project, task)
    persisted = store.get_task(project.id, task["id"])["conversation"]
    assert persisted["repair_pending"] is True and persisted["repair_attempts"] == 1
    assert contexts == [{"task_id": task["id"], "worker_id": "worker-1", "step_key": "0:start",
                         "tool": "run_dynamics", "arguments": dynamics_arguments()}]
    assert len(store.list_analysis_runs(project.id)) == 1
    assert any("running" in message or "运行中" in message for message in result["messages"])


@pytest.mark.parametrize("action,status", [("pause", "paused"), ("cancel", "cancelled")])
def test_analysis_wait_checkpoints_honor_pause_and_cancel(analysis_agent, monkeypatch, action, status):
    store, service, owner, project = analysis_agent
    started = asyncio.run(service.run_dynamics(project.id, DynamicsRequest(**dynamics_arguments()), owner["id"]))
    state = task_state(model_call("get_analysis_result", {"analysis_type": "dynamics", "run_id": started.run_id}, "read"))
    task = claim_analysis_task(store, owner, project, state)
    model_client(monkeypatch, [])
    original = store.task_checkpoint
    observed = []

    def checkpoint(task_id, worker_id, **kwargs):
        if kwargs.get("stage") == "waiting_for_analysis":
            observed.append(kwargs["conversation"])
            store.control_task(project.id, task_id, action)
        return original(task_id, worker_id, **kwargs)

    monkeypatch.setattr(store, "task_checkpoint", checkpoint)
    with pytest.raises(TaskInterrupted) as error:
        execute_agent(service, owner, project, task)
    assert error.value.status == status
    assert observed and store.get_task(project.id, task["id"])["status"] == status
    assert store.get_analysis_run(project.id, started.run_id)["status"] == "running"
    assert len(store.list_analysis_runs(project.id)) == 1


def test_same_version_pause_resume_continues_original_analysis_read(analysis_agent, monkeypatch):
    store, service, owner, project = analysis_agent
    submissions = []
    original_submit = service.run_dynamics

    async def submit(*args, **kwargs):
        submissions.append(args)
        return await original_submit(*args, **kwargs)

    monkeypatch.setattr(service, "run_dynamics", submit)
    started = asyncio.run(service.run_dynamics(project.id, DynamicsRequest(**dynamics_arguments()), owner["id"]))
    arguments = {"analysis_type": "dynamics", "run_id": started.run_id}
    state = task_state(model_call("get_analysis_result", arguments, "read"))
    task = claim_analysis_task(store, owner, project, state)
    requests = model_client(monkeypatch, [])
    original_checkpoint = store.task_checkpoint

    def checkpoint(task_id, worker_id, **kwargs):
        if kwargs.get("stage") == "waiting_for_analysis":
            store.control_task(project.id, task_id, "pause")
        return original_checkpoint(task_id, worker_id, **kwargs)

    monkeypatch.setattr(store, "task_checkpoint", checkpoint)
    with pytest.raises(TaskInterrupted) as error:
        execute_agent(service, owner, project, task)
    assert error.value.status == "paused"
    paused = store.get_task(project.id, task["id"])
    assert paused["conversation"]["design_version"] == project.current_version
    assert paused["conversation"]["pending_calls"] == state["pending_calls"]
    resumed = store.control_task(project.id, task["id"], "resume")
    assert resumed["status"] == "queued"
    assert resumed["payload"]["attempt"] == paused["payload"]["attempt"] == 0
    assert resumed["conversation"] == paused["conversation"]
    monkeypatch.setattr(store, "task_checkpoint", original_checkpoint)
    finish_run(store, project.id, started.run_id, result=dynamic_result())
    recovered = store.claim_task("worker-2")
    result = execute_agent(service, owner, project, recovered, "worker-2")
    persisted = store.get_task(project.id, task["id"])["conversation"]
    receipts = [item for item in persisted["messages"] if item.get("role") == "tool"]
    assert len(receipts) == 1 and receipts[0]["tool_call_id"] == "read"
    observed = json.loads(receipts[0]["content"])["analysis"]
    assert observed["run_id"] == started.run_id and observed["status"] == "completed"
    assert observed["result"]["sample_count"] == 1001
    assert len(submissions) == len(store.list_analysis_runs(project.id)) == len(requests) == 1
    assert sum(call["tool"] == "get_analysis_result" for call in result["tool_calls"]) == 1


def test_analysis_deadline_returns_pending_with_one_get_budget_and_audit(analysis_agent, monkeypatch):
    store, service, owner, project = analysis_agent
    assert agent_module.ANALYSIS_WAIT_TIMEOUT_S == 30
    monkeypatch.setattr(agent_module, "ANALYSIS_WAIT_TIMEOUT_S", .3)
    started = asyncio.run(service.run_dynamics(project.id, DynamicsRequest(**dynamics_arguments()), owner["id"]))
    arguments = {"analysis_type": "dynamics", "run_id": started.run_id}
    task = claim_analysis_task(store, owner, project, task_state(model_call("get_analysis_result", arguments, "read")))
    model_client(monkeypatch, [])
    poll_reads = []
    original_read = service.get_analysis_result

    def read(*args, **kwargs):
        if store.get_task(project.id, task["id"])["stage"] == "waiting_for_analysis":
            poll_reads.append(args[1])
        return original_read(*args, **kwargs)

    monkeypatch.setattr(service, "get_analysis_result", read)
    began = time.monotonic()
    result = execute_agent(service, owner, project, task)
    assert time.monotonic() - began < 2
    assert poll_reads and set(poll_reads) == {started.run_id}
    persisted = store.get_task(project.id, task["id"])["conversation"]
    receipts = [item for item in persisted["messages"] if item.get("role") == "tool"]
    assert len(receipts) == 1
    observed = json.loads(receipts[0]["content"])["analysis"]
    assert observed["run_id"] == started.run_id and observed["status"] == "running"
    assert observed["result"] is None and observed["stale"] is False
    assert sum(call["tool"] == "get_analysis_result" for call in result["tool_calls"]) == 1
    with store.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM operations WHERE project_id=? AND tool='get_analysis_result'",
                          (project.id,)).fetchone()[0] == 1
    assert any(started.run_id in message and ("running" in message or "运行中" in message)
               for message in result["messages"])


def test_reclaimed_analysis_read_refreshes_same_run_without_duplicate_tool_budget(analysis_agent, monkeypatch):
    store, service, owner, project = analysis_agent
    started = asyncio.run(service.run_dynamics(project.id, DynamicsRequest(**dynamics_arguments()), owner["id"]))
    arguments = {"analysis_type": "dynamics", "run_id": started.run_id}
    state = task_state(model_call("get_analysis_result", arguments, "read"), repair_pending=True, repair_attempts=1)
    task = claim_analysis_task(store, owner, project, state)
    store.begin_task_step(task["id"], "worker-1", "0:read", "get_analysis_result", arguments)
    _, old = asyncio.run(service.tool(project.id, "get_analysis_result", 1, arguments, actor="ai", actor_user_id=owner["id"]))
    store.complete_task_step(task["id"], "worker-1", "0:read", old)
    store.release_worker_tasks("worker-1")
    recovered = store.claim_task("worker-2")
    finish_run(store, project.id, started.run_id, status="failed", stale=True)
    requests = model_client(monkeypatch, [])

    class NoSolverSlot:
        async def __aenter__(self):
            raise AssertionError("analysis reads must not acquire a solver slot")
        async def __aexit__(self, *args):
            pass

    monkeypatch.setattr(service, "analysis_slot", NoSolverSlot())
    result = execute_agent(service, owner, project, recovered, "worker-2")
    persisted = store.get_task(project.id, task["id"])["conversation"]
    receipts = [item for item in persisted["messages"] if item.get("tool_call_id") == "read"]
    assert len(receipts) == 1
    observed = json.loads(receipts[0]["content"])["analysis"]
    assert observed["run_id"] == started.run_id and observed["status"] == "failed" and observed["stale"] is True
    assert observed["error"]["code"] == "chrono_failed"
    assert persisted["repair_pending"] is True and persisted["repair_attempts"] == 1
    assert len(store.list_analysis_runs(project.id)) == 1
    assert len(requests) == 1
    assert any("failed" in message or "失败" in message for message in result["messages"])
    assert any("stale" in message or "过期" in message for message in result["messages"])


def test_analysis_wait_detects_manual_new_revision_without_overwriting_it(analysis_agent, monkeypatch):
    store, service, owner, project = analysis_agent
    started = asyncio.run(service.run_dynamics(project.id, DynamicsRequest(**dynamics_arguments()), owner["id"]))
    state = task_state(model_call("get_analysis_result", {"analysis_type": "dynamics", "run_id": started.run_id}, "read"))
    task = claim_analysis_task(store, owner, project, state)
    model_client(monkeypatch, [])

    async def exercise():
        agent = asyncio.create_task(run_agent(service, project.id, 1, task["payload"]["message"],
                                             user_id=owner["id"], task_id=task["id"], worker_id="worker-1",
                                             conversation_state=task["conversation"]))
        try:
            for _ in range(100):
                if store.get_task(project.id, task["id"])["stage"] == "waiting_for_analysis":
                    break
                await asyncio.sleep(.01)
            assert store.get_task(project.id, task["id"])["stage"] == "waiting_for_analysis"
            store.control_task(project.id, task["id"], "pause")
            assert store.task_checkpoint(task["id"], "worker-1") == "paused"
            latest = save_fixture_revision(store, store.load(project.id), lambda current: None)
            with pytest.raises(DesignError) as error:
                await agent
            assert error.value.code == "version_conflict"
            assert store.load(project.id).current_version == latest.current_version == 2
            assert store.get_analysis_run(project.id, started.run_id)["design_version"] == 1
            assert len(store.list_analysis_runs(project.id)) == 1
        finally:
            if not agent.done():
                agent.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await agent

    asyncio.run(exercise())
