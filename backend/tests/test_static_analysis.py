"""P6.1 current-version material, boundary and mesh input contract."""
import asyncio
import copy
import hashlib
import importlib.util
import math
import os
from pathlib import Path
import struct
import time

import pytest
from pydantic import ValidationError
from fastapi.testclient import TestClient

from app.domain import (Datum, Feature, GeometryPart, Joint, MassProperties, PartDefinition, PartInstance,
                        Pose, PreviewMesh, Project, default_project)
from app.dynamics import (AnalysisRun, BodyState, DynamicsRequest, DynamicsSample, DynamicsWorkerResult,
                          JointReaction, PreparedDynamics, SpringReaction, TrajectoryCheck, prepare_dynamics)
from app.materials import ManufacturingSettings, material_catalog
from app.main import create_app
from app.static_analysis import (StaticAnalysisRequest, StaticAnalysisResult, StaticBoundary, StaticLoadRegion,
                                 StaticDynamicBinding, StaticDynamicsSnapshot, prepare_static_input, run_static)
from app.static_loads import prepare_dynamic_static_loads
from auth_helpers import login
from test_domain_service import fake_geometry


WORKER_PATH = Path(__file__).parents[2] / "scripts" / "solvers" / "static_mesh_worker.py"
_spec = importlib.util.spec_from_file_location("static_mesh_worker", WORKER_PATH)
worker = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(worker)


def request(kind="force", *, thickness=True, confirmed=False):
    load = {"pressure_pa": -1000} if kind == "pressure" else (
        {"force_n": [0, 0, 10]} if kind == "force" else (
            {"moment_nm": [0, 0, 2]} if kind == "moment" else
            {"displacement_mm": [0.1, None, None]}))
    regions = [
        {"region_id": "support", "name": "固定端", "origin_mm": [0, 0, 0], "normal": [-1, 0, 0]},
        {"region_id": "load", "name": "加载端", "origin_mm": [100, 0, 0], "normal": [1, 0, 0]},
    ]
    boundaries = [{"boundary_id": "fixed", "region_id": "support", "kind": "fixed"}]
    if kind == "displacement":
        regions.append({"region_id": "prescribed", "name": "指定位移", "origin_mm": [0, 0, 0],
                        "normal": [0, -1, 0]})
        boundaries.extend([{"boundary_id": "prescribed", "region_id": "prescribed", "kind": kind, **load},
                           {"boundary_id": "applied", "region_id": "load", "kind": "force", "force_n": [0, 0, 10]}])
    else:
        boundaries.append({"boundary_id": "applied", "region_id": "load", "kind": kind, **load})
    return StaticAnalysisRequest(
        expected_version=1, instance_id="shell", regions=regions, boundaries=boundaries,
        target_element_size_mm=2,
        minimum_thickness_mm=0.6 if thickness else None,
        thickness_axis=[0, 0, 1] if thickness else None,
        elements_through_thickness=3,
        isotropic_assumption_confirmed=confirmed,
    )


def project(material=None):
    value = material or next(item for item in material_catalog()
                             if item.material_id == "cnc-45")
    result = default_project()
    result.part_definitions = [PartDefinition(
        definition_id="shell", name="测试零件", kind="manufactured",
        source_part_id="shell", source_feature_ids=["shell"],
        manufacturing=ManufacturingSettings(process=value.process, material=value),
    )]
    result.instances = [PartInstance(instance_id="shell", definition_id="shell", name="测试零件")]
    part = GeometryPart(
        part_id="shell", feature_ids=["shell"], name="测试零件", kind="manufactured",
        bbox={"min": [0, 0, 0], "max": [100, 20, 2]}, mesh={
            "vertices": [0, 0, 0, 1, 0, 0, 0, 1, 0], "triangles": [0, 1, 2]}, volume_mm3=1,
    )
    result.geometry = {"design_version": 1, "status": "success", "exact": {"valid": True},
                       "parts": [part.model_dump()]}
    return result


def source():
    return {"design_version": 1, "instance_id": "shell", "file_name": "static-part.step",
            "size": 123, "sha256": "a" * 64}


def test_static_request_requires_two_complete_separate_named_regions():
    with pytest.raises(ValidationError, match="support and an applied or dynamic load"):
        StaticAnalysisRequest.model_validate({
            "expected_version": 1, "instance_id": "shell",
            "regions": [{"region_id": "one", "name": "面", "origin_mm": [0, 0, 0], "normal": [1, 0, 0]},
                        {"region_id": "two", "name": "面2", "origin_mm": [1, 0, 0], "normal": [1, 0, 0]}],
            "boundaries": [{"boundary_id": "a", "region_id": "one", "kind": "fixed"},
                           {"boundary_id": "b", "region_id": "two", "kind": "fixed"}],
            "target_element_size_mm": 1,
        })
    with pytest.raises(ValidationError, match="unit vector"):
        StaticLoadRegion(region_id="bad", name="非单位法向", origin_mm=[0, 0, 0], normal=[2, 0, 0])
    with pytest.raises(ValidationError, match="nonzero"):
        StaticBoundary(boundary_id="bad", region_id="load", kind="force", force_n=[0, 0, 0])


def test_prepare_static_input_freezes_material_regions_and_si_units():
    value = prepare_static_input(project(), request("displacement"), source())
    assert value["geometry_version"] == value["design_version"] == 1
    assert value["material"]["young_modulus_pa"] == pytest.approx(
        next(item.young_modulus_mpa for item in material_catalog()
             if item.material_id == "cnc-45") * 1e6)
    assert value["material"]["source"]["sha256"]
    assert value["material"]["allowable_stress_pa"] is None
    assert value["regions"][1]["origin_m"] == [0.1, 0, 0]
    assert "origin_mm" not in value["regions"][1]
    assert value["boundaries"][1]["displacement_m"] == [0.0001, None, None]
    assert "displacement_mm" not in value["boundaries"][1]
    assert value["mesh"]["element_type"] == "C3D10"
    assert value["mesh"]["target_element_size_m"] == pytest.approx(0.0001)
    worker.validate_input(value)


@pytest.mark.parametrize("kind", ["pressure", "force", "moment"])
def test_static_worker_accepts_each_current_surface_load(kind):
    worker.validate_input(prepare_static_input(project(), request(kind), source()))


def test_static_input_rejects_stale_cad_missing_material_and_unconfirmed_printed_data():
    stale = request().model_copy(update={"expected_version": 2})
    with pytest.raises(ValueError, match="current requested design version"):
        prepare_static_input(project(), stale, source())
    base = next(item for item in material_catalog() if item.material_id == "cnc-45")
    missing = base.model_copy(
        update={"young_modulus_mpa": None, "poisson_ratio": None})
    with pytest.raises(ValueError, match="sourced Young"):
        prepare_static_input(project(missing), request(), source())
    printed = base.model_copy(update={"process": "fdm", "data_scope": "printed"})
    with pytest.raises(ValueError, match="isotropic assumption"):
        prepare_static_input(project(printed), request(), source())
    assert prepare_static_input(project(printed), request(confirmed=True), source())["material"][
        "isotropic_assumption_confirmed"] is True


@pytest.mark.parametrize("mode", ["cancel", "timeout"])
def test_static_worker_process_group_is_terminated(tmp_path, monkeypatch, mode):
    pid_file = tmp_path / f"{mode}.pid"
    runner = tmp_path / "static-runner"
    runner.write_text('''#!/bin/sh
printf '%s\\n' "$$" > "$STATIC_TEST_PID_FILE"
exec sleep 30
''')
    runner.chmod(0o700)
    monkeypatch.setenv("STRUCTURE_STATIC_PYTHON", str(runner))
    monkeypatch.setenv("STRUCTURE_CALCULIX_CCX", "/bin/true")
    monkeypatch.setenv("STATIC_TEST_PID_FILE", str(pid_file))
    monkeypatch.setattr("app.static_analysis.platform.system", lambda: "Linux")
    if mode == "timeout":
        monkeypatch.setattr("app.static_analysis.STATIC_WORKER_TIMEOUT_S", 0.25)

    async def exercise():
        workdir = tmp_path / mode
        workdir.mkdir(mode=0o700)
        task = asyncio.create_task(run_static(workdir, {}))
        deadline = time.monotonic() + 5
        while not pid_file.exists() and time.monotonic() < deadline:
            await asyncio.sleep(0.01)
        assert pid_file.is_file()
        pid = int(pid_file.read_text())
        if mode == "cancel":
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        else:
            with pytest.raises(TimeoutError, match="155 second limit"):
                await task
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)

    asyncio.run(exercise())


def test_static_worker_rechecks_source_versions_loads_and_mesh_refinement():
    assert worker.estimate_bbox_elements((0, 0, 0, 0.1, 0.01, 0.01), 0.01 / 6) == 51_840
    assert worker.estimate_bbox_elements((0, 0, 0, 10, 10, 10), 0.001) > worker.MAX_ELEMENTS
    valid = prepare_static_input(project(), request(), source())
    for patch in (
        {"geometry_version": 2},
        {"mesh_source": {**valid["mesh_source"], "design_version": 2}},
    ):
        invalid = copy.deepcopy(valid)
        invalid.update(patch)
        with pytest.raises(ValueError, match="current design instance"):
            worker.validate_input(invalid)
    invalid = copy.deepcopy(valid)
    invalid["boundaries"][1]["force_n"] = [True, 0, 10]
    with pytest.raises(ValueError, match="finite vector"):
        worker.validate_input(invalid)
    invalid = copy.deepcopy(valid)
    invalid["mesh"]["target_element_size_m"] = 0.0003
    with pytest.raises(ValueError, match="through-thickness"):
        worker.validate_input(invalid)
    invalid = copy.deepcopy(valid)
    invalid["boundaries"][1]["region_id"] = "support"
    with pytest.raises(ValueError, match="unique IDs and current named regions"):
        worker.validate_input(invalid)


def _analysis_build(project_data, directory, *, mesh_instance_id=None):
    result = fake_geometry(project_data, directory)
    if mesh_instance_id:
        step = Path(directory) / "static-part.step"
        step.write_bytes(b"test-only frozen selected part")
        result["mesh_source"] = {"design_version": project_data["current_version"],
                                 "instance_id": mesh_instance_id, "file_name": step.name,
                                 "size": step.stat().st_size,
                                 "sha256": hashlib.sha256(step.read_bytes()).hexdigest()}
    return result


@pytest.mark.integration
def test_static_analysis_api_persists_solver_result_and_protected_field(tmp_path, monkeypatch):
    fail_solve = [False]
    async def fake_calculix(workdir, payload):
        if fail_solve[0]:
            raise RuntimeError("singular matrix in test fixture")
        output = Path(workdir) / "output"
        output.mkdir()
        field_bytes = struct.pack("<4sII", b"SDF1", 4, 1) + bytes(124)
        (output / "field.bin").write_bytes(field_bytes)
        mesh = {"gmsh_version": "4.15.2", "element_type": "C3D10", "node_count": 4,
                "element_count": 1, "estimated_element_count": 24,
                "minimum_scaled_jacobian": 0.5, "target_element_size_m": 0.01,
                "elements_through_thickness": 3, "thickness_projection_span_m": None,
                "maximum_element_projection_m": None,
                "regions": {region["region_id"]: {"surface_count": 1, "area_m2": 1e-6}
                            for region in payload["regions"]}}
        field = {"file_name": "field.bin", "size": len(field_bytes),
                 "sha256": hashlib.sha256(field_bytes).hexdigest(), "vertex_count": 4,
                 "triangle_count": 1, "minimum_von_mises_pa": 50,
                 "maximum_von_mises_pa": 80, "maximum_displacement_m": 1e-5}
        return StaticAnalysisResult(
            protocol_version="1", solver="CalculiX 2.23", design_version=payload["design_version"],
            instance_id=payload["instance_id"], material_id=payload["material"]["material_id"],
            material_revision=payload["material"]["revision"], material_source=payload["material"]["source"],
            data_scope=payload["material"]["data_scope"], test_conditions=payload["material"]["test_conditions"],
            mesh=mesh, converged=True, increments=1, maximum_displacement_m=1e-5,
            maximum_von_mises_pa=100, allowable_stress_pa=None, allowable_source=None,
            safety_factor=None, reactions=[{"region_id": "support", "force_n": [-10, 0, 0],
                                             "moment_nm": [0, 0, 0]}],
            force_balance_relative_error=0, moment_balance_relative_error=0,
            dynamics_snapshot=payload.get("dynamic_snapshot"),
            field_file=field, diagnostics=["未设置设计允许应力；没有安全系数"],
        )

    monkeypatch.setattr("app.service.run_calculix", fake_calculix)
    with TestClient(create_app(tmp_path, build=_analysis_build)) as client:
        user = login(client)
        project_data = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
        definition = next(item for item in project_data["part_definitions"] if item["definition_id"] == "shell")
        material = next(item for item in material_catalog() if item.material_id == "cnc-45")
        assigned = client.post(f"/api/v1/projects/{project_data['id']}/tools", json={
            "tool": "update_part_manufacturing", "expected_version": project_data["current_version"],
            "arguments": {"definition_id": definition["definition_id"], "material_id": material.material_id},
        })
        assert assigned.status_code == 200, assigned.text
        project_data = assigned.json()["project"]
        base_url = f"/api/v1/projects/{project_data['id']}/analyses"
        body = {
            "expected_version": project_data["current_version"], "instance_id": "shell",
            "regions": [
                {"region_id": "support", "name": "固定端", "origin_mm": [0, 0, 0], "normal": [-1, 0, 0]},
                {"region_id": "load", "name": "加载端", "origin_mm": [1, 0, 0], "normal": [1, 0, 0]},
            ],
            "boundaries": [
                {"boundary_id": "fixed", "region_id": "support", "kind": "fixed"},
                {"boundary_id": "force", "region_id": "load", "kind": "force", "force_n": [10, 0, 0]},
            ],
            "target_element_size_mm": 1,
        }
        response = client.post(f"{base_url}/static", json=body)
        assert response.status_code == 202, response.text
        run = response.json()
        deadline = time.monotonic() + 5
        while run["status"] == "running" and time.monotonic() < deadline:
            time.sleep(0.01)
            run = client.get(f"{base_url}/static/{run['run_id']}").json()
        assert run["status"] == "completed", run
        assert run["analysis_type"] == "static" and run["design_version"] == project_data["current_version"]
        assert run["result"]["material_revision"] == material.revision
        assert run["result"]["safety_factor"] is None
        assert client.get(f"{base_url}/dynamics").json() == []
        assert client.get(f"{base_url}/static").json()[0]["run_id"] == run["run_id"]
        field = client.get(f"{base_url}/static/{run['run_id']}/field")
        assert field.status_code == 200 and field.content == struct.pack("<4sII", b"SDF1", 4, 1) + bytes(124)
        assert client.get(f"{base_url}/dynamics/{run['run_id']}").status_code == 404

        service = client.app.state.service
        current = service.store.load(project_data["id"])
        dynamics_run_id = "00000000-0000-0000-0000-000000000002"
        dynamics_request = DynamicsRequest(expected_version=current.current_version,
                                           duration_s=0.01, time_step_s=0.01)
        body_state = BodyState(instance_id="shell", position_m=[0, 0, 0], velocity_m_s=[0, 0, 0],
                               acceleration_m_s2=[0, 0, 0], rotation_xyzw=[0, 0, 0, 1],
                               angular_velocity_rad_s=[0, 0, 0], angular_acceleration_rad_s2=[0, 0, 0])
        trajectory = TrajectoryCheck(
            status="clear", design_version=current.current_version, initial_time_s=0, final_time_s=0.01,
            last_checked_time_s=0.01, solver_sample_count=2, checked_sample_count=2,
            interpolated_sample_count=0, pair_count=0, pair_check_count=0, clearance_threshold_mm=1,
            requested_surface_motion_mm=1, maximum_surface_motion_mm=0, coverage_complete=True,
            initial_penetrations=[], collisions=[], near_pairs=[],
        )
        dynamics_result = DynamicsWorkerResult(
            protocol_version="1", solver="PyChrono 10.0.0", design_version=current.current_version,
            samples=[DynamicsSample(time_s=0, bodies=[body_state], joint_reactions=[], spring_reactions=[]),
                     DynamicsSample(time_s=0.01, bodies=[body_state], joint_reactions=[], spring_reactions=[])],
            trajectory=trajectory,
        )
        source_material = next(item for item in current.part_definitions
                               if item.definition_id == "shell").manufacturing.material
        source_run = AnalysisRun(
            run_id=dynamics_run_id, project_id=current.id, user_id=user["id"],
            design_version=current.current_version, status="completed", request=dynamics_request,
            input_sha256="d" * 64, material_revisions={"shell": source_material.revision},
            result=dynamics_result, created_at="2026-10-21T00:00:00+00:00",
            updated_at="2026-10-21T00:00:01+00:00",
        )
        stored_source = source_run.model_dump(mode="json")
        stored_source["status"], stored_source["result"] = "running", None
        service.store.create_analysis_run(stored_source, user["id"])
        service.store.update_analysis_run(current.id, dynamics_run_id, {
            "status": "completed", "input_sha256": source_run.input_sha256,
            "material_revisions": source_run.material_revisions,
            "result": dynamics_result.model_dump(mode="json"), "error": None, "stale": False,
            "updated_at": source_run.updated_at, "analysis_type": "dynamics",
        })

        def frozen_dynamics_input(project, request, run_id):
            return PreparedDynamics({"design_version": project.current_version, "run_id": run_id},
                                    source_run.input_sha256, source_run.material_revisions, {})

        def frozen_static_snapshot(project, request, run, prepared):
            assert run.run_id == dynamics_run_id and prepared.input_sha256 == source_run.input_sha256
            return {"run_id": run.run_id, "design_version": run.design_version,
                    "sample_time_s": request.dynamics_snapshot.sample_time_s,
                    "target_instance_id": request.instance_id,
                    "dynamics_input_sha256": run.input_sha256, "center_of_mass_m": [0, 0, 0],
                    "body_force_n": [0, 0, -1], "body_moment_about_com_nm": [0, 0, 0],
                    "connections": [], "omitted_support_joint_ids": []}

        monkeypatch.setattr("app.service.prepare_dynamics", frozen_dynamics_input)
        monkeypatch.setattr("app.service.prepare_dynamic_static_loads", frozen_static_snapshot)
        dynamic_body = {
            "expected_version": current.current_version, "instance_id": "shell",
            "regions": [{"region_id": "support", "name": "固定端", "origin_mm": [0, 0, 0],
                         "normal": [-1, 0, 0]}],
            "boundaries": [{"boundary_id": "fixed", "region_id": "support", "kind": "fixed"}],
            "target_element_size_mm": 1,
            "dynamics_snapshot": {"run_id": dynamics_run_id, "sample_time_s": 0.01, "bindings": []},
        }
        dynamic_response = client.post(f"{base_url}/static", json=dynamic_body)
        assert dynamic_response.status_code == 202, dynamic_response.text
        dynamic_run = dynamic_response.json()
        deadline = time.monotonic() + 5
        while dynamic_run["status"] == "running" and time.monotonic() < deadline:
            time.sleep(0.01)
            dynamic_run = client.get(f"{base_url}/static/{dynamic_run['run_id']}").json()
        assert dynamic_run["status"] == "completed", dynamic_run
        assert dynamic_run["request"]["dynamics_snapshot"]["run_id"] == dynamics_run_id
        assert dynamic_run["result"]["dynamics_snapshot"]["dynamics_input_sha256"] == source_run.input_sha256

        fail_solve[0] = True
        failed = client.post(f"{base_url}/static", json=body)
        assert failed.status_code == 202, failed.text
        run = failed.json()
        deadline = time.monotonic() + 5
        while run["status"] == "running" and time.monotonic() < deadline:
            time.sleep(0.01)
            run = client.get(f"{base_url}/static/{run['run_id']}").json()
        assert run["status"] == "failed" and run["result"] is None
        assert "singular matrix" in run["error"]["message"]
        assert client.get(f"{base_url}/static/{run['run_id']}/field").status_code == 409


def _dynamic_snapshot_fixture(*, grounded=(), include_springs=True):
    material = next(item for item in material_catalog() if item.material_id == "cnc-45")
    base = default_project()
    manufacturing = ManufacturingSettings(process="cnc", material=material)
    definition = PartDefinition(
        definition_id="bar", name="拉杆", kind="manufactured", source_part_id="stock",
        source_feature_ids=["stock"], manufacturing=manufacturing,
        datums=[
            Datum(datum_id="axis", name="转轴", kind="axis"),
            Datum(datum_id="spring-a", name="弹簧端A", kind="point",
                  pose=Pose(translation_mm=[20, 0, 0], rotation_xyzw=[0, 0, 0, 1])),
            Datum(datum_id="spring-b", name="弹簧端B", kind="point",
                  pose=Pose(translation_mm=[80, 0, 0], rotation_xyzw=[0, 0, 0, 1])),
        ],
    )
    feature = Feature(feature_id="stock", name="拉杆毛坯", type="stock",
                      parameters={"length": 100, "width": 10, "height": 10}, depends_on=[], status="valid")
    volume = 1000.0
    inertia = [[16666.6666666667, 0, 0], [0, 841666.666666667, 0], [0, 0, 841666.666666667]]
    part_geometry = GeometryPart(
        part_id="placeholder", feature_ids=["stock"], name="拉杆", kind="manufactured",
        bbox={"min": [0, 0, 0], "max": [100, 10, 10]},
        mesh={"vertices": [0, 0, 0, 100, 0, 0, 0, 10, 0], "triangles": [0, 1, 2]},
        volume_mm3=volume, mass_properties=MassProperties(center_of_mass_mm=[50, 5, 5], inertia_tensor_mm5=inertia),
    )
    parts = [part_geometry.model_copy(update={"part_id": instance_id, "name": instance_id}).model_dump()
             for instance_id in ("a", "b")]
    joints = [Joint(joint_id="joint", name="转动连接", kind="revolute", parent_instance_id="a",
                    child_instance_id="b", parent_datum_id="axis", child_datum_id="axis")]
    payload = base.model_dump()
    payload.update({
        "template_id": "blank", "features": [feature.model_dump()],
        "spec": base.spec.model_copy(update={"process": "cnc"}).model_dump(),
        "rule_set": base.rule_set.model_copy(update={"process": "cnc", "material": material.grade}).model_dump(),
        "part_definitions": [definition.model_dump()],
        "instances": [PartInstance(instance_id=value, definition_id="bar", name=value).model_dump()
                      for value in ("a", "b")],
        "joints": [item.model_dump() for item in joints],
        "geometry": {"design_version": 1, "status": "success",
                     "exact": {"valid": True, "solid_count": 2, "volume_mm3": volume * 2},
                     "parts": parts},
    })
    project_value = Project.model_validate(payload)
    spring_inputs = ([
        {"spring_id": "linear", "kind": "linear", "parent_instance_id": "a", "child_instance_id": "b",
         "parent_datum_id": "spring-a", "child_datum_id": "spring-b", "stiffness_n_m": 10,
         "damping_n_s_m": 0, "rest_length_m": 0},
        {"spring_id": "rot", "kind": "rotational", "parent_instance_id": "a", "child_instance_id": "b",
         "parent_datum_id": "axis", "child_datum_id": "axis", "stiffness_n_m_rad": 2,
         "damping_n_m_s_rad": 0, "rest_angle_rad": 0},
    ] if include_springs else [])
    dynamics_request = DynamicsRequest(expected_version=1, duration_s=0.02, time_step_s=0.02,
                                       gravity_m_s2=[0, 0, 0], ground_instance_ids=list(grounded),
                                       springs=spring_inputs)
    run_id = "00000000-0000-0000-0000-000000000001"
    prepared = prepare_dynamics(project_value, dynamics_request, run_id)
    initial_bodies, final_bodies = [], []
    for body in prepared.payload["bodies"]:
        rotation = [0, 0, 0, 1]
        angular_velocity = [0, 0, 0]
        angular_acceleration = [0, 0, 0]
        if body["instance_id"] == "b":
            rotation = [0, 0, math.sqrt(0.5), math.sqrt(0.5)]
            angular_velocity, angular_acceleration = [1, 2, 0], [0, 0, 3]
        position = body["center_of_mass_m"]
        common = {"instance_id": body["instance_id"], "position_m": position,
                  "velocity_m_s": [0, 0, 0], "rotation_xyzw": rotation,
                  "angular_velocity_rad_s": angular_velocity,
                  "angular_acceleration_rad_s2": angular_acceleration}
        initial_bodies.append(BodyState(**{**common, "rotation_xyzw": [0, 0, 0, 1],
                                           "angular_velocity_rad_s": [0, 0, 0],
                                           "angular_acceleration_rad_s2": [0, 0, 0],
                                           "acceleration_m_s2": [0, 0, 0]}))
        final_bodies.append(BodyState(**{**common, "acceleration_m_s2": [0, 0, 0]}))
    initial = DynamicsSample(time_s=0, bodies=initial_bodies,
                             joint_reactions=[JointReaction(joint_id="joint", force_n=None, torque_nm=None)],
                             spring_reactions=[SpringReaction(spring_id=item["spring_id"])
                                               for item in spring_inputs])
    final = DynamicsSample(
        time_s=0.02, bodies=final_bodies,
        joint_reactions=[JointReaction(joint_id="joint", force_n=[1, 0, 0], torque_nm=[0, 0, 2])],
        spring_reactions=[SpringReaction(spring_id="linear", force_n=5),
                          SpringReaction(spring_id="rot", torque_nm=3)] if include_springs else [],
    )
    trajectory = TrajectoryCheck(
        status="clear", design_version=1, initial_time_s=0, final_time_s=0.02, last_checked_time_s=0.02,
        solver_sample_count=2, checked_sample_count=2, interpolated_sample_count=0, pair_count=1,
        pair_check_count=2, clearance_threshold_mm=1, requested_surface_motion_mm=1,
        maximum_surface_motion_mm=0.5, coverage_complete=True, initial_penetrations=[], collisions=[], near_pairs=[],
    )
    result = DynamicsWorkerResult(protocol_version="1", solver="PyChrono 10.0.0", design_version=1,
                                  samples=[initial, final], trajectory=trajectory)
    timestamp = "2026-10-21T00:00:00+00:00"
    source_run = AnalysisRun(
        run_id=run_id, project_id=project_value.id, user_id="user", design_version=1, status="completed",
        request=dynamics_request, input_sha256=prepared.input_sha256,
        material_revisions=prepared.material_revisions, result=result,
        created_at=timestamp, updated_at=timestamp,
    )
    connection_region = StaticLoadRegion(region_id="connection", name="连接面", origin_mm=[100, 5, 5],
                                         normal=[1, 0, 0])
    support_region = StaticLoadRegion(region_id="support", name="支承面", origin_mm=[0, 5, 5],
                                      normal=[-1, 0, 0])
    bindings = [StaticDynamicBinding(source_type="joint_reaction", source_id="joint",
                                     region_id="support" if "a" in grounded else "connection")]
    if include_springs:
        bindings.extend([StaticDynamicBinding(source_type="spring", source_id=value, region_id="connection")
                         for value in ("linear", "rot")])
    boundaries = [StaticBoundary(boundary_id="support", region_id="support", kind="fixed")]
    regions = [support_region]
    if "a" not in grounded or include_springs:
        regions.append(connection_region)
        boundaries.append(StaticBoundary(boundary_id="dynamic", region_id="connection", kind="dynamic_wrench"))
    static_request = StaticAnalysisRequest(
        expected_version=1, instance_id="b", regions=regions, boundaries=boundaries,
        target_element_size_mm=5,
        dynamics_snapshot=StaticDynamicsSnapshot(run_id=run_id, sample_time_s=0.02, bindings=bindings),
    )
    return project_value, static_request, source_run, prepared


def test_dynamic_snapshot_rotates_connection_and_inertia_loads_to_part_reference_axes():
    project_value, request_value, source_run, prepared = _dynamic_snapshot_fixture()
    snapshot = prepare_dynamic_static_loads(project_value, request_value, source_run, prepared)
    joint = next(item for item in snapshot["connections"] if item["source_type"] == "joint_reaction")
    assert joint["force_n"] == pytest.approx([1, 0, 0])
    assert joint["moment_nm"] == pytest.approx([0, 0, 2])
    assert joint["point_m"] == pytest.approx([0, 0, 0])
    inertia = next(item for item in prepared.payload["bodies"] if item["instance_id"] == "b")[
        "inertia_tensor_kg_m2"][2][2]
    assert snapshot["body_force_n"] == pytest.approx([0, 0, 0])
    initial_tensor = next(item for item in prepared.payload["bodies"] if item["instance_id"] == "b")[
        "inertia_tensor_kg_m2"]
    expected_moment_z = -3 * inertia - (2 * initial_tensor[0][0] - 2 * initial_tensor[1][1])
    assert snapshot["body_moment_about_com_nm"] == pytest.approx([0, 0, expected_moment_z])
    linear = next(item for item in snapshot["connections"] if item["source_id"] == "linear")
    assert linear["force_n"][0] == pytest.approx(5 / math.sqrt(2))
    assert linear["force_n"][1] == pytest.approx(-5 / math.sqrt(2))
    rotational = next(item for item in snapshot["connections"] if item["source_id"] == "rot")
    assert rotational["moment_nm"] == pytest.approx([0, 0, 3])
    mesh_source = {"design_version": 1, "instance_id": "b", "file_name": "static-part.step",
                   "size": 123, "sha256": "a" * 64}
    payload = prepare_static_input(project_value, request_value, mesh_source, snapshot)
    worker.validate_input(payload)
    assert payload["dynamic_snapshot"]["dynamics_input_sha256"] == source_run.input_sha256


def test_dynamic_ground_reaction_is_omitted_for_the_static_support():
    project_value, request_value, source_run, prepared = _dynamic_snapshot_fixture(grounded=("a",),
                                                                                    include_springs=False)
    snapshot = prepare_dynamic_static_loads(project_value, request_value, source_run, prepared)
    assert snapshot["connections"] == []
    assert snapshot["omitted_support_joint_ids"] == ["joint"]
    assert any(snapshot["body_moment_about_com_nm"])
