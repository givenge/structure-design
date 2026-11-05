import math

import cadquery as cq
import pytest
from fastapi.testclient import TestClient
from scipy.spatial.transform import Rotation

from app.cad import build_geometry
from app.domain import Project
from app.dynamics import DynamicsRequest, build_worker_input
from app.main import create_app
from auth_helpers import login
from test_point_mate_coordinates import PIVOT, _datum, _saved_step, native_pair
from test_topology_references import change


@pytest.fixture
def physical_pair(native_pair):
    client, url, project = native_pair
    material = next(item for item in client.get("/api/v1/catalog/materials").json() if item["process"] == "cnc")
    project = change(client, url, project, "update_part_manufacturing", {
        "definition_id": "block", "material_id": material["material_id"]})
    return client, url, project


def request(project, parent="block", child="moving", datum="corner"):
    return DynamicsRequest(expected_version=project["current_version"], duration_s=0.01, time_step_s=0.01,
        springs=[{"spring_id": "point-spring", "kind": "linear", "parent_instance_id": parent,
                  "child_instance_id": child, "parent_datum_id": datum, "child_datum_id": datum,
                  "stiffness_n_m": 100, "damping_n_s_m": 1, "rest_length_m": 0.01}])


def test_linked_native_spring_anchors_match_real_step_and_preserve_manual_coordinates(physical_pair):
    client, url, project = physical_pair
    project = change(client, url, project, "update_part_instance_pose", {
        "instance_id": "moving", "pose": {"translation_mm": [5, 6, 7], "rotation_xyzw": [0, 0, 0, 1]}})
    path, restored = _saved_step(client, project)
    expected = [PIVOT, [25, 36, 47]]
    for point in expected:
        assert any(math.dist(vertex.Center().toTuple(), point) < 1e-5 for vertex in restored.Vertices())
    old_step = path.read_bytes()
    model = Project.model_validate(project)
    original = model.model_dump(mode="json")
    payload, _ = build_worker_input(model, request(project), "native-point-spring")
    spring = payload["springs"][0]
    assert spring["parent_frame"]["position_m"] == pytest.approx([0.02, 0.03, 0.04], abs=1e-8)
    assert spring["child_frame"]["position_m"] == pytest.approx([0.025, 0.036, 0.047], abs=1e-8)
    assert Rotation.from_quat(spring["parent_frame"]["rotation_xyzw"]).as_euler("xyz", degrees=True) == pytest.approx([0, 0, 90])
    manual, _ = build_worker_input(model, request(project, datum="manual"), "manual-point-spring")
    assert manual["springs"][0]["parent_frame"]["position_m"] == pytest.approx([-0.03, 0.02, 0.04])
    assert manual["springs"][0]["child_frame"]["position_m"] == pytest.approx([0.025, 0.036, 0.047])
    assert model.model_dump(mode="json") == original
    assert path.read_bytes() == old_step


def test_linked_native_spring_preserves_authored_offset_and_rotation(physical_pair):
    client, url, project = physical_pair
    datum = next(item for item in project["part_definitions"][0]["datums"] if item["datum_id"] == "corner")
    rotation = Rotation.from_euler("xyz", [17, -12, 26], degrees=True)
    project = change(client, url, project, "update_datum", {
        "definition_id": "block", "datum": {**datum,
            "pose": {"translation_mm": [22, 33, 44], "rotation_xyzw": rotation.as_quat().tolist()}}})
    model = Project.model_validate(project)
    original = model.model_dump(mode="json")
    payload, _ = build_worker_input(model, request(project), "offset-point-spring")
    spring = payload["springs"][0]
    assert spring["parent_frame"]["position_m"] == pytest.approx([0.017, 0.032, 0.044])
    assert spring["child_frame"]["position_m"] == pytest.approx([0.022, 0.033, 0.044])
    expected = Rotation.from_euler("z", 90, degrees=True) * rotation
    actual = Rotation.from_quat(spring["parent_frame"]["rotation_xyzw"])
    assert (expected.inv() * actual).magnitude() == pytest.approx(0, abs=1e-8)
    assert model.model_dump(mode="json") == original


def test_linked_native_spring_rejects_real_coincident_anchors(physical_pair):
    _, _, project = physical_pair
    with pytest.raises(ValueError, match="anchors must not coincide"):
        build_worker_input(Project.model_validate(project), request(project), "coincident-point-spring")


@pytest.mark.parametrize("missing", ["geometry", "local-bbox", "stale-version"])
def test_linked_native_spring_rejects_missing_or_stale_cad_pivot(physical_pair, missing):
    _, _, project = physical_pair
    invalid = Project.model_validate(project).model_copy(deep=True)
    if missing == "geometry":
        invalid.geometry = None
    elif missing == "local-bbox":
        next(part for part in invalid.geometry["parts"] if part["part_id"] == "block")["local_bbox"] = None
    else:
        invalid.geometry["design_version"] -= 1
    original = invalid.model_dump(mode="json")
    with pytest.raises(ValueError, match="CAD geometry|local bounding box"):
        build_worker_input(invalid, request(project), "missing-point-spring")
    assert invalid.model_dump(mode="json") == original


def test_linked_step_spring_anchors_use_full_hierarchy_and_definition_origin(tmp_path):
    group = cq.Assembly(name="Group")
    group.add(cq.Workplane("XY").box(10, 16, 20), name="Block",
              loc=cq.Location(cq.Vector(5, -2, 3), cq.Vector(1, 0, 0), 26))
    assembly = cq.Assembly(name="Root")
    assembly.add(group, name="Group", loc=cq.Location(cq.Vector(40, 25, -10), cq.Vector(0, 0, 1), 31))
    path = tmp_path / "nested.step"
    assembly.export(str(path), exportType="STEP", unit="MM")
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        response = client.post("/api/v1/projects/imports/step", params={"filename": "nested.step", "unit": "MM"},
                               content=path.read_bytes(), headers={"Content-Type": "application/step"})
        assert response.status_code == 200, response.text
        project = response.json()
        url = f"/api/v1/projects/{project['id']}"
        definition = next(item for item in project["part_definitions"] if item["name"] == "Block")
        material = next(item for item in client.get("/api/v1/catalog/materials").json() if item["process"] == "cnc")
        project = change(client, url, project, "update_part_manufacturing", {
            "definition_id": definition["definition_id"], "material_id": material["material_id"]})
        instance = next(item for item in project["instances"] if item["definition_id"] == definition["definition_id"])
        local_point = [5, 8, 10]
        world = Rotation.from_euler("x", 26, degrees=True).apply(local_point) + [5, -2, 3]
        world = Rotation.from_euler("z", 31, degrees=True).apply(world) + [40, 25, -10]
        part = next(item for item in project["geometry"]["parts"] if item["part_id"] == instance["instance_id"])
        assert part["local_bbox"]["min"] == pytest.approx([-5, -8, -10], abs=1e-5)
        reference = next(item for item in part["topology_refs"] if item["kind"] == "vertex"
                         and item["source_status"] == "unique" and math.dist(item["point_mm"], world) < 1e-5)
        datum_change = _datum(project, part, reference, "step-corner", "point", local_point,
                              [0, 0, 0, 1], definition["definition_id"])
        project = change(client, url, project, "create_datum", datum_change["arguments"])
        root = next(item for item in project["instances"] if item["parent_instance_id"] is None)
        project = change(client, url, project, "create_part_instance", {
            "instance_id": "step-copy", "definition_id": definition["definition_id"], "name": "root copy",
            "parent_instance_id": root["instance_id"],
            "pose": {"translation_mm": [90, 30, 20], "rotation_xyzw": [0, 0, 0, 1]}})
        step_path, restored = _saved_step(client, project)
        for point in (world, [95, 38, 30]):
            assert any(math.dist(vertex.Center().toTuple(), point) < 1e-5 for vertex in restored.Vertices())
        original_step = step_path.read_bytes()
        model = Project.model_validate(project)
        original = model.model_dump(mode="json")
        payload, _ = build_worker_input(model, request(project, instance["instance_id"], "step-copy", "step-corner"),
                                         "nested-step-point-spring")
        spring = payload["springs"][0]
        assert spring["parent_frame"]["position_m"] == pytest.approx(world / 1000, abs=1e-8)
        assert spring["child_frame"]["position_m"] == pytest.approx([0.095, 0.038, 0.03], abs=1e-8)
        expected = Rotation.from_euler("z", 31, degrees=True) * Rotation.from_euler("x", 26, degrees=True)
        assert (expected.inv() * Rotation.from_quat(spring["parent_frame"]["rotation_xyzw"])).magnitude() == pytest.approx(0, abs=1e-8)
        assert model.model_dump(mode="json") == original
        assert step_path.read_bytes() == original_step
        for parent_id in ("absent", instance["instance_id"]):
            invalid = model.model_copy(deep=True)
            next(item for item in invalid.instances if item.instance_id == instance["instance_id"]).parent_instance_id = parent_id
            with pytest.raises(ValueError, match="hierarchy"):
                build_worker_input(invalid, request(project, instance["instance_id"], "step-copy", "step-corner"),
                                   "invalid-step-point-spring")
