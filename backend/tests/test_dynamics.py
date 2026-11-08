import asyncio
import os
import pytest
import time
from fastapi.testclient import TestClient

from app.domain import GeometryPart, MassProperties
from app.cad import build_geometry
from app.dynamics import DynamicsWorkerResult, body_in_si, run_chrono
from app.main import create_app
from app.materials import material_catalog
from auth_helpers import login


def test_exact_cad_mass_properties_convert_to_si_with_material_density():
    part = GeometryPart(
        part_id="part-a", feature_ids=["feature-a"], name="Block", kind="manufactured",
        bbox={"min": [0, 0, 0], "max": [10, 20, 30]},
        mesh={"vertices": [0, 0, 0, 1, 0, 0, 0, 1, 0], "triangles": [0, 1, 2]},
        volume_mm3=6_000, mass_properties=MassProperties(
            center_of_mass_mm=[5, 10, 15],
            inertia_tensor_mm5=[[650_000, 0, 0], [0, 500_000, 0], [0, 0, 250_000]],
        ),
    )
    material = next(item for item in material_catalog() if item.process == "injection_molding")
    result = body_in_si(part, material)
    density = material.density_g_cm3
    assert result["mass_kg"] == pytest.approx(6_000 * density / 1_000_000)
    assert result["center_of_mass_m"] == pytest.approx([0.005, 0.01, 0.015])
    assert result["inertia_tensor_kg_m2"][0][0] == pytest.approx(650_000 * density / 1e12)
    assert result["inertia_tensor_kg_m2"][2][2] == pytest.approx(250_000 * density / 1e12)
    assert result["material_revision"] == material.revision


def test_dynamics_rejects_unavailable_material_or_geometry_properties():
    material = next(item for item in material_catalog() if item.process == "injection_molding")
    properties = MassProperties(center_of_mass_mm=[0, 0, 0], inertia_tensor_mm5=[[1, 0, 0], [0, 1, 0], [0, 0, 1]])
    part = GeometryPart(
        part_id="part-a", feature_ids=["feature-a"], name="Block", kind="manufactured",
        bbox={"min": [0, 0, 0], "max": [1, 1, 1]},
        mesh={"vertices": [0, 0, 0, 1, 0, 0, 0, 1, 0], "triangles": [0, 1, 2]},
        volume_mm3=1, mass_properties=properties,
    )
    with pytest.raises(ValueError, match="material density"):
        body_in_si(part, material.model_copy(update={"density_g_cm3": None}))
    with pytest.raises(ValueError, match="mass properties"):
        body_in_si(part.model_copy(update={"mass_properties": None}), material)
    with pytest.raises(ValueError, match="positive volume"):
        body_in_si(part.model_copy(update={"volume_mm3": 0}), material)


def test_version_bound_analysis_api_persists_real_cad_inputs_and_results(tmp_path, monkeypatch):
    async def fake_chrono(directory, payload):
        bodies = [{
            "instance_id": body["instance_id"], "position_m": body["center_of_mass_m"],
            "velocity_m_s": [0, 0, 0], "acceleration_m_s2": payload["gravity_m_s2"],
            "rotation_xyzw": [0, 0, 0, 1],
            "angular_velocity_rad_s": [0, 0, 0], "angular_acceleration_rad_s2": [0, 0, 0],
        } for body in payload["bodies"]]
        return DynamicsWorkerResult(
            protocol_version="1", solver="PyChrono 10.0.0", design_version=payload["design_version"],
            samples=[{
                "time_s": 0,
                "bodies": bodies,
                "joint_reactions": [], "spring_reactions": [],
            }, {
                "time_s": payload["duration_s"],
                "bodies": bodies,
                "joint_reactions": [], "spring_reactions": [],
            }],
        )

    monkeypatch.setattr("app.service.run_chrono", fake_chrono)
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
        url = f"/api/v1/projects/{project['id']}/analyses/dynamics"
        response = client.post(url, json={"expected_version": 1, "duration_s": 0.01, "time_step_s": 0.01})
        assert response.status_code == 202, response.text
        run = response.json()
        # The exact CAD trajectory rebuild still runs when Chrono is mocked.
        deadline = time.monotonic() + 60
        while run["status"] == "running" and time.monotonic() < deadline:
            time.sleep(0.01)
            run = client.get(f"{url}/{run['run_id']}").json()
        assert run["status"] == "completed"
        assert run["design_version"] == run["result"]["design_version"] == 1
        assert run["result"]["trajectory"]["design_version"] == 1
        assert run["result"]["trajectory"]["status"] in ("clear", "near")
        assert run["result"]["trajectory"]["coverage_complete"]
        assert run["result"]["trajectory"]["solver_sample_count"] == 2
        assert len(run["input_sha256"]) == 64
        assert run["material_revisions"]
        assert len(run["result"]["samples"][0]["bodies"]) == 2
        assert client.get(url).json()[0]["run_id"] == run["run_id"]
        assert client.get(f"{url}/{run['run_id']}").json() == run
        assert client.get(f"/api/v1/projects/{project['id']}").json()["current_version"] == 1
        stale = client.post(url, json={"expected_version": 2, "duration_s": 0.01, "time_step_s": 0.01})
        assert stale.status_code == 409


def test_dynamics_analysis_can_be_cancelled_and_is_persisted(tmp_path, monkeypatch):
    async def slow_chrono(directory, payload):
        import asyncio
        await asyncio.sleep(30)

    monkeypatch.setattr("app.service.run_chrono", slow_chrono)
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
        url = f"/api/v1/projects/{project['id']}/analyses/dynamics"
        submitted = client.post(url, json={"expected_version": 1, "duration_s": 0.1, "time_step_s": 0.01})
        assert submitted.status_code == 202, submitted.text
        run = submitted.json()
        cancelled = client.post(f"{url}/{run['run_id']}/cancel")
        assert cancelled.status_code == 200, cancelled.text
        assert cancelled.json()["status"] == "cancelled"
        assert cancelled.json()["error"]["code"] == "cancelled"
        assert client.get(f"{url}/{run['run_id']}").json() == cancelled.json()


def test_two_dynamics_analyses_use_both_compute_slots(tmp_path, monkeypatch):
    active = maximum_active = 0

    async def fake_chrono(directory, payload):
        nonlocal active, maximum_active
        active += 1
        maximum_active = max(maximum_active, active)
        try:
            await asyncio.sleep(0.05)
            bodies = [{
                "instance_id": body["instance_id"], "position_m": body["center_of_mass_m"],
                "velocity_m_s": [0, 0, 0], "acceleration_m_s2": payload["gravity_m_s2"],
                "rotation_xyzw": [0, 0, 0, 1],
                "angular_velocity_rad_s": [0, 0, 0], "angular_acceleration_rad_s2": [0, 0, 0],
            } for body in payload["bodies"]]
            return DynamicsWorkerResult(
                protocol_version="1", solver="PyChrono 10.0.0", design_version=payload["design_version"],
                samples=[{"time_s": time_s, "bodies": bodies,
                          "joint_reactions": [], "spring_reactions": []}
                         for time_s in (0, payload["duration_s"])],
            )
        finally:
            active -= 1

    async def clear_trajectory(self, project, version, run_id, samples, options):
        from app.dynamics import TrajectoryCheck
        end = samples[-1].time_s
        return TrajectoryCheck(
            status="clear", design_version=version, initial_time_s=0, final_time_s=end,
            last_checked_time_s=end, solver_sample_count=len(samples), checked_sample_count=len(samples),
            interpolated_sample_count=0, pair_count=0, pair_check_count=0,
            clearance_threshold_mm=0.5, requested_surface_motion_mm=1,
            maximum_surface_motion_mm=1, coverage_complete=True,
            initial_penetrations=[], collisions=[], near_pairs=[],
        )

    monkeypatch.setattr("app.service.run_chrono", fake_chrono)
    monkeypatch.setattr("app.service.DesignService._check_dynamics_trajectory", clear_trajectory)
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        projects = [client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
                    for _ in range(2)]
        submitted = [client.post(f"/api/v1/projects/{project['id']}/analyses/dynamics", json={
            "expected_version": 1, "duration_s": 0.01, "time_step_s": 0.01,
        }).json() for project in projects]
        deadline = time.monotonic() + 5
        while any(run["status"] == "running" for run in submitted) and time.monotonic() < deadline:
            time.sleep(0.01)
            submitted = [client.get(f"/api/v1/projects/{project['id']}/analyses/dynamics/{run['run_id']}").json()
                         for project, run in zip(projects, submitted)]
        assert [run["status"] for run in submitted] == ["completed", "completed"]
        assert maximum_active == 2


def test_chrono_workers_are_process_isolated_and_timeout_is_enforced(tmp_path, monkeypatch):
    pid_file = tmp_path / "worker.pid"
    runner = tmp_path / "chrono-runner"
    runner.write_text('''#!/bin/sh
input=
while [ "$#" -gt 0 ]; do
  if [ "$1" = "--input" ]; then input=$2; break; fi
  shift
done
case "$(cat "$input")" in *crash-run*) exit 23;; esac
printf '%s\\n' "$$" > "$CHRONO_TEST_PID_FILE"
exec sleep 30
''')
    runner.chmod(0o700)
    monkeypatch.setenv("STRUCTURE_CHRONO_PYTHON", str(runner))
    monkeypatch.setenv("CHRONO_TEST_PID_FILE", str(pid_file))

    async def exercise():
        sibling = asyncio.create_task(run_chrono(tmp_path, {"run_id": "sibling-run"}))
        crashed = asyncio.create_task(run_chrono(tmp_path, {"run_id": "crash-run"}))
        with pytest.raises(RuntimeError, match="status 23"):
            await crashed
        deadline = time.monotonic() + 5
        while not pid_file.exists() and time.monotonic() < deadline:
            await asyncio.sleep(0.01)
        assert pid_file.is_file()
        pid = int(pid_file.read_text())
        os.kill(pid, 0)
        sibling.cancel()
        with pytest.raises(asyncio.CancelledError):
            await sibling
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)

        timeout_pid = tmp_path / "timeout.pid"
        monkeypatch.setenv("CHRONO_TEST_PID_FILE", str(timeout_pid))
        monkeypatch.setattr("app.dynamics.CHRONO_WORKER_TIMEOUT_S", 0.25)
        timed = asyncio.create_task(run_chrono(tmp_path, {"run_id": "timeout-run"}))
        deadline = time.monotonic() + 5
        while not timeout_pid.exists() and time.monotonic() < deadline:
            await asyncio.sleep(0.01)
        assert timeout_pid.is_file()
        pid = int(timeout_pid.read_text())
        with pytest.raises(TimeoutError, match="155 second limit"):
            await timed
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)

    asyncio.run(exercise())


def test_dynamics_rejects_coincident_linear_spring_anchors(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
        url = f"/api/v1/projects/{project['id']}"
        for definition, datum_id in (("shell", "shell-point"), ("lid", "lid-point")):
            response = client.post(url + "/tools", json={
                "tool": "create_datum", "expected_version": project["current_version"],
                "arguments": {"definition_id": definition, "datum": {
                    "datum_id": datum_id, "name": datum_id, "kind": "point",
                    "pose": {"translation_mm": [10, 0, 0], "rotation_xyzw": [0, 0, 0, 1]},
                }},
            })
            assert response.status_code == 200, response.text
            project = response.json()["project"]
        endpoint = f"{url}/analyses/dynamics"
        response = client.post(endpoint, json={
            "expected_version": project["current_version"], "duration_s": 0.01, "time_step_s": 0.01,
            "springs": [{"spring_id": "linear", "kind": "linear",
                         "parent_instance_id": "shell", "child_instance_id": "lid",
                         "parent_datum_id": "shell-point", "child_datum_id": "lid-point",
                         "stiffness_n_m": 1, "damping_n_s_m": 0, "rest_length_m": 0}],
        })
        assert response.status_code == 422
        assert response.json()["detail"]["code"] == "invalid_dynamics_input"
        assert client.get(endpoint).json() == []


@pytest.mark.parametrize(("failure", "status", "code"), [
    (RuntimeError("synthetic Chrono failure"), "failed", "chrono_failed"),
    (TimeoutError("synthetic Chrono timeout"), "timed_out", "timed_out"),
])
def test_dynamics_solver_failure_and_timeout_are_saved(tmp_path, monkeypatch, failure, status, code):
    async def fail_chrono(directory, payload):
        raise failure

    monkeypatch.setattr("app.service.run_chrono", fail_chrono)
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
        url = f"/api/v1/projects/{project['id']}/analyses/dynamics"
        submitted = client.post(url, json={"expected_version": 1, "duration_s": 0.01, "time_step_s": 0.01})
        assert submitted.status_code == 202, submitted.text
        run = submitted.json()
        deadline = time.monotonic() + 5
        while run["status"] == "running" and time.monotonic() < deadline:
            time.sleep(0.01)
            run = client.get(f"{url}/{run['run_id']}").json()
        assert run["status"] == status
        assert run["error"]["code"] == code
        assert run["result"] is None
