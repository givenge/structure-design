"""Real saved CAD preparation and retained-output validation for P8.5."""
import asyncio
import hashlib
import json
import math
import os
from pathlib import Path
import shutil

import cadquery as cq
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps
import pytest

from app.cad import build_geometry
from app.domain import GeometryPart
from app.dynamics import DynamicsRequest, DynamicsWorkerResult, body_in_si, prepare_dynamics
from app.service import DesignService
from app.store import Store


ROOT = Path(__file__).resolve().parents[2]
ANGLE = math.radians(3)
LENGTH_M, RADIUS_M, DENSITY_KG_M3 = 0.5, 0.005, 7800.0


def _json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2) + "\n")


def _digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _analytic_rod():
    volume = math.pi * RADIUS_M**2 * LENGTH_M
    mass = DENSITY_KG_M3 * volume
    direction = [math.sin(ANGLE), -math.cos(ANGLE), 0.0]
    transverse = mass * (LENGTH_M**2 / 12 + RADIUS_M**2 / 4)
    axial = mass * RADIUS_M**2 / 2
    tensor = [[(transverse if i == j else 0.0) + (axial - transverse) * direction[i] * direction[j]
               for j in range(3)] for i in range(3)]
    return {"volume_mm3": volume * 1e9, "mass_kg": mass,
            "center_of_mass_m": [LENGTH_M / 2 * value for value in direction],
            "inertia_tensor_kg_m2": tensor,
            "pivot_z_inertia_kg_m2": transverse + mass * (LENGTH_M / 2)**2}


def _step_properties(shape):
    properties = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape.wrapped, properties)
    matrix = properties.MatrixOfInertia()
    center = properties.CentreOfMass()
    return {"volume_mm3": properties.Mass(),
            "mass_kg": properties.Mass() * DENSITY_KG_M3 * 1e-9,
            "center_of_mass_m": [center.X() / 1000, center.Y() / 1000, center.Z() / 1000],
            "inertia_tensor_kg_m2": [[matrix.Value(i + 1, j + 1) * DENSITY_KG_M3 * 1e-15
                                      for j in range(3)] for i in range(3)]}


def _assert_rod_properties(actual, expected):
    assert actual["volume_mm3"] == pytest.approx(expected["volume_mm3"], rel=1e-7)
    assert actual["mass_kg"] == pytest.approx(expected["mass_kg"], rel=1e-7)
    assert actual["center_of_mass_m"] == pytest.approx(expected["center_of_mass_m"], abs=1e-9)
    for row, target in zip(actual["inertia_tensor_kg_m2"], expected["inertia_tensor_kg_m2"]):
        assert row == pytest.approx(target, rel=1e-7, abs=1e-10)
    assert actual["inertia_tensor_kg_m2"][0][1] > 0
    center = actual["center_of_mass_m"]
    pivot_inertia = actual["inertia_tensor_kg_m2"][2][2] + actual["mass_kg"] * (center[0]**2 + center[1]**2)
    assert pivot_inertia == pytest.approx(expected["pivot_z_inertia_kg_m2"], rel=1e-7)


def test_p85_pendulum_saved_cad_step_and_production_inputs(tmp_path):
    evidence = Path(os.environ.get("P85_EVIDENCE_DIR", tmp_path / "evidence"))
    evidence.mkdir(parents=True, exist_ok=True)
    assert not any((evidence / name).exists() for name in ("project.json", "assembly.step", "rod.step", "cad-preparation.json")), "Use a fresh evidence directory"

    async def prepare():
        store = Store(tmp_path / "store")
        service = DesignService(store, build=build_geometry)
        try:
            project = await service.create("P8.5 圆杆物理摆", template_id="blank", request_text="500 mm 圆杆，半径5 mm，45钢，固定端转轴+Z；初偏转3°。")
            ground_points = [[-10, -10], [10, -10], [10, 10], [-10, 10]]
            ground_sketch = {"sketch_id": "ground-profile", "name": "固定体", "plane": "XY", "origin": [0, 0, 10],
                             "entities": [{"entity_id": f"edge-{i}", "type": "line", "start": point,
                                           "end": ground_points[(i + 1) % 4]} for i, point in enumerate(ground_points)]}
            rod_sketch = {"sketch_id": "rod-profile", "name": "圆杆", "plane": "XY", "origin": [0, 0, 0],
                          "entities": [{"entity_id": "rim", "type": "circle", "center": [5, 5], "radius": 5}]}
            project, _ = await service.tool(project.id, "apply_design_changes", project.current_version, {
                "idempotency_key": "p85-rod-and-ground", "changes": [
                    {"tool": "update_design_spec", "arguments": {"patch": {
                        "material": {"name": "45钢", "density_g_cm3": 7.8},
                        "max_dimensions": {"length": 1000, "width": 1000, "height": 1000}}}},
                    {"tool": "create_sketch", "arguments": {"sketch": rod_sketch}},
                    {"tool": "create_feature", "arguments": {"feature": {"feature_id": "rod", "name": "均匀圆杆", "type": "extrude",
                        "parameters": {"sketch_id": "rod-profile", "length": 500}, "depends_on": []}}},
                    {"tool": "create_sketch", "arguments": {"sketch": ground_sketch}},
                    {"tool": "create_feature", "arguments": {"feature": {"feature_id": "ground", "name": "固定体", "type": "extrude",
                        "parameters": {"sketch_id": "ground-profile", "length": 10}, "depends_on": []}}},
                ]})

            # The circle's source bbox minimum is (0,0,0). Rotate +Z onto
            # (sin3,-cos3,0), then translate the source endpoint (5,5,0) to zero.
            cosine, sine = math.cos(ANGLE), math.sin(ANGLE)
            half = math.sqrt(0.5)
            rotation = [cosine * half, sine * half, 0.0, half]
            translation = [-5 * cosine * (cosine + sine), -5 * sine * (cosine + sine), -5 * (cosine - sine)]
            project, _ = await service.tool(project.id, "apply_design_changes", project.current_version, {
                "idempotency_key": "p85-initial-placement-and-pivot", "changes": [
                    {"tool": "update_part_manufacturing", "arguments": {"definition_id": "rod", "material_id": "cnc-45"}},
                    {"tool": "update_part_manufacturing", "arguments": {"definition_id": "ground", "material_id": "cnc-45"}},
                    {"tool": "update_part_instance_pose", "arguments": {"instance_id": "rod",
                        "pose": {"translation_mm": translation, "rotation_xyzw": rotation}}},
                    {"tool": "create_datum", "arguments": {"definition_id": "ground",
                        "datum": {"datum_id": "pivot", "name": "固定转轴", "kind": "axis"}}},
                    {"tool": "create_datum", "arguments": {"definition_id": "rod",
                        "datum": {"datum_id": "pivot", "name": "杆端转轴", "kind": "axis", "pose": {
                            "translation_mm": [5, 5, 0], "rotation_xyzw": [-rotation[0], -rotation[1], 0, rotation[3]]}}}},
                    {"tool": "create_joint", "arguments": {"joint": {"joint_id": "pivot", "name": "无驱动转动副",
                        "kind": "revolute", "parent_instance_id": "ground", "child_instance_id": "rod",
                        "parent_datum_id": "pivot", "child_datum_id": "pivot"}}},
                ]})
            saved = store.load(project.id)
            assert saved.model_dump() == project.model_dump()
            assert saved.geometry["design_version"] == saved.current_version
            assert saved.geometry["exact"]["valid"] and saved.geometry["exact"]["solid_count"] == 2
            directory = store.artifact_dir(saved.id, saved.current_version)
            rod_export = next(item for item in saved.geometry["part_cnc_exports"] if item["instance_id"] == "rod")
            assert rod_export["design_version"] == saved.current_version
            assert _digest(directory / rod_export["file_name"]) == rod_export["sha256"]
            shutil.copyfile(directory / "model.step", evidence / "assembly.step")
            shutil.copyfile(directory / rod_export["file_name"], evidence / "rod.step")
            _json(evidence / "project.json", saved.model_dump(mode="json"))
            payloads, prepared_hashes = [], []
            for label, step in (("coarse", 0.001), ("fine", 0.0005)):
                request = DynamicsRequest(expected_version=saved.current_version, duration_s=1.0, time_step_s=step,
                                          gravity_m_s2=[0, -9.80665, 0], ground_instance_ids=["ground"], springs=[])
                prepared = prepare_dynamics(saved, request, "p85-pendulum")
                (evidence / label).mkdir()
                _json(evidence / label / "input.json", prepared.payload)
                payloads.append(prepared.payload)
                prepared_hashes.append(prepared.input_sha256)
            definitions = {item.definition_id: item for item in saved.part_definitions}
            rod_part = GeometryPart.model_validate(next(item for item in saved.geometry["parts"] if item["part_id"] == "rod"))
            rod_body = body_in_si(rod_part, definitions["rod"].manufacturing.material)
            rod_body["volume_mm3"] = rod_part.volume_mm3
            return saved, payloads, prepared_hashes, rod_body, rod_export
        finally:
            await service.close()

    project, payloads, prepared_hashes, rod_body, rod_export = asyncio.run(prepare())
    expected = _analytic_rod()
    assembly = cq.importers.importStep(str(evidence / "assembly.step")).val()
    rod = cq.importers.importStep(str(evidence / "rod.step")).val()
    assert assembly.isValid() and len(assembly.Solids()) == 2
    assert rod.isValid() and len(rod.Solids()) == 1
    rod_solids = [item for item in assembly.Solids() if math.isclose(item.Volume(), expected["volume_mm3"], rel_tol=1e-7)]
    assert len(rod_solids) == 1
    step_properties = _step_properties(rod)
    assembly_rod_properties = _step_properties(rod_solids[0])
    _assert_rod_properties(rod_body, expected)
    _assert_rod_properties(step_properties, expected)
    _assert_rod_properties(assembly_rod_properties, expected)
    assert _digest(evidence / "rod.step") == rod_export["sha256"]
    assert assembly.Volume() == pytest.approx(expected["volume_mm3"] + 4000, rel=1e-7)
    ground = next(item for item in assembly.Solids() if math.isclose(item.Volume(), 4000, rel_tol=1e-7))
    assert ground.isValid() and rod.BoundingBox().zmax < ground.BoundingBox().zmin

    coarse, fine = payloads
    assert {key: value for key, value in coarse.items() if key != "time_step_s"} == {key: value for key, value in fine.items() if key != "time_step_s"}
    assert [coarse["time_step_s"], fine["time_step_s"]] == [0.001, 0.0005]
    assert coarse["design_version"] == fine["design_version"] == project.current_version
    assert coarse["duration_s"] == 1 and coarse["gravity_m_s2"] == [0, -9.80665, 0] and not coarse["springs"]
    bodies = {item["instance_id"]: item for item in coarse["bodies"]}
    assert set(bodies) == {"ground", "rod"} and len(coarse["bodies"]) == 2
    assert bodies["ground"]["grounded"] and not bodies["rod"]["grounded"]
    assert bodies["ground"]["mass_kg"] == pytest.approx(0.0312)
    assert all(bodies["ground"]["inertia_tensor_kg_m2"][i][i] > 0 for i in range(3))
    assert len(coarse["joints"]) == 1
    joint = coarse["joints"][0]
    assert joint["kind"] == "revolute" and joint["drive"] is None and joint["limits"] is None
    for frame in (joint["parent_frame"], joint["child_frame"]):
        assert frame["position_m"] == pytest.approx([0, 0, 0], abs=1e-12)
        assert frame["rotation_xyzw"] == pytest.approx([0, 0, 0, 1], abs=1e-12)
    _json(evidence / "cad-preparation.json", {
        "status": "cad_and_inputs_prepared_solver_not_run", "project_id": project.id,
        "design_version": project.current_version, "analytic": expected,
        "cad_body_in_si": rod_body, "rod_step": step_properties, "assembly_rod_step": assembly_rod_properties,
        "production_prepared_input_sha256": dict(zip(("coarse", "fine"), prepared_hashes)),
        "artifacts": {str(path.relative_to(evidence)): _digest(path) for path in
                      (evidence / "project.json", evidence / "assembly.step", evidence / "rod.step",
                       evidence / "coarse/input.json", evidence / "fine/input.json")},
        "source_sha256": {str(path.relative_to(ROOT)): _digest(path) for path in
                          (Path(__file__), ROOT / "backend/app/cad.py", ROOT / "backend/app/domain.py", ROOT / "backend/app/service.py",
                           ROOT / "backend/app/store.py", ROOT / "backend/app/dynamics.py")},
    })


def test_p85_pendulum_worker_results():
    location = os.environ.get("P85_EVIDENCE_DIR")
    if not location:
        pytest.skip("P85_EVIDENCE_DIR must name retained real Chrono inputs and outputs")
    evidence = Path(location)
    inputs = [json.loads((evidence / label / "input.json").read_text()) for label in ("coarse", "fine")]
    assert {key: value for key, value in inputs[0].items() if key != "time_step_s"} == {key: value for key, value in inputs[1].items() if key != "time_step_s"}
    assert [item["time_step_s"] for item in inputs] == [0.001, 0.0005]
    receipts = {}
    for label, source in zip(("coarse", "fine"), inputs):
        path = evidence / label / "output.json"
        result = DynamicsWorkerResult.model_validate_json(path.read_text())
        assert result.design_version == source["design_version"]
        count = math.ceil(source["duration_s"] / source["time_step_s"])
        assert len(result.samples) == count + 1
        expected_bodies = {item["instance_id"] for item in source["bodies"]}
        expected_joints = {item["joint_id"] for item in source["joints"]}
        expected_springs = {item["spring_id"] for item in source["springs"]}
        assert expected_bodies == {"rod", "ground"} and expected_joints == {"pivot"} and not expected_springs
        assert result.samples[0].time_s == 0
        assert result.samples[-1].time_s == pytest.approx(source["duration_s"], abs=1e-9)
        for index, sample in enumerate(result.samples):
            assert sample.time_s == pytest.approx(min(index * source["time_step_s"], source["duration_s"]), abs=1e-9)
            assert {item.instance_id for item in sample.bodies} == expected_bodies and len(sample.bodies) == len(expected_bodies)
            assert {item.joint_id for item in sample.joint_reactions} == expected_joints and len(sample.joint_reactions) == len(expected_joints)
            assert {item.spring_id for item in sample.spring_reactions} == expected_springs and len(sample.spring_reactions) == len(expected_springs)
            for body in sample.bodies:
                assert sum(value**2 for value in body.rotation_xyzw) == pytest.approx(1, abs=1e-8)
        initial = {body.instance_id: body for body in result.samples[0].bodies}
        for body in source["bodies"]:
            state = initial[body["instance_id"]]
            assert state.position_m == pytest.approx(body["center_of_mass_m"], abs=1e-12)
            assert state.rotation_xyzw == pytest.approx([0, 0, 0, 1], abs=1e-12)
            assert state.velocity_m_s == pytest.approx([0, 0, 0], abs=1e-12)
            assert state.angular_velocity_rad_s == pytest.approx([0, 0, 0], abs=1e-12)
        receipts[label] = {"design_version": result.design_version, "sample_count": len(result.samples),
                           "body_roster": sorted(expected_bodies), "joint_roster": sorted(expected_joints),
                           "spring_roster": sorted(expected_springs), "input_sha256": _digest(evidence / label / "input.json"),
                           "output_sha256": _digest(path), "end_time_s": result.samples[-1].time_s}
    _json(evidence / "worker-output-validation.json", {"status": "production_output_schema_and_rosters_passed", "runs": receipts})
