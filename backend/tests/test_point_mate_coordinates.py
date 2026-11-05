"""Mate coordinates must use the same native pivot and STEP hierarchy as real CAD."""

import copy
import math

import cadquery as cq
import pytest
from fastapi.testclient import TestClient
from scipy.spatial.transform import Rotation

from app.assembly_mates import solve_assembly_mates
from app.cad import build_geometry
from app.domain import Project
from app.main import create_app
from auth_helpers import login
from test_sketch_features import blank_block
from test_topology_references import change


PIVOT = [20, 30, 40]
Q = math.sqrt(0.5)


def _datum(project, part, reference, datum_id, kind, position, rotation, definition_id="block"):
    return {"tool": "create_datum", "arguments": {
        "definition_id": definition_id,
        "datum": {"datum_id": datum_id, "name": datum_id, "kind": kind,
                  "pose": {"translation_mm": position, "rotation_xyzw": rotation},
                  "topology_source": {"kind": reference["kind"], "part_id": part["part_id"],
                                      "reference_id": reference["reference_id"],
                                      "fingerprint": reference["fingerprint"],
                                      "design_version": project["current_version"]}},
    }}


def _create_mate(client, url, project, kind, parent_datum, child_datum, value=None,
                 parent="block", child="moving"):
    return change(client, url, project, "create_mate", {"mate": {
        "mate_id": "coordinate-mate", "name": "coordinate mate", "kind": kind, "value": value,
        "parent_instance_id": parent, "child_instance_id": child,
        "parent_datum_id": parent_datum, "child_datum_id": child_datum,
    }})


def _saved_step(client, project):
    directory = client.app.state.service.store.artifact_dir(project["id"], project["current_version"])
    path = directory / "model.step"
    restored = cq.importers.importStep(str(path)).val()
    assert restored.isValid() and len(restored.Solids()) == 2
    assert restored.Volume() == pytest.approx(project["geometry"]["exact"]["volume_mm3"], rel=1e-7)
    return path, restored


@pytest.fixture
def native_pair(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_block(client)
        project = change(client, url, project, "update_sketch", {
            "sketch": dict(project["sketches"][0], origin=PIVOT)})
        project = change(client, url, project, "create_part_instance", {
            "instance_id": "moving", "definition_id": "block", "name": "identity copy"})
        project = change(client, url, project, "update_part_instance_pose", {
            "instance_id": "block", "pose": {
                "translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, Q, Q]}})
        parts = {part["part_id"]: part for part in project["geometry"]["parts"]}
        corner = next(ref for ref in parts["block"]["topology_refs"]
                      if ref["kind"] == "vertex" and ref["source_status"] == "unique"
                      and ref["point_mm"] == PIVOT)
        side_x = next(ref for ref in parts["moving"]["topology_refs"]
                      if ref["kind"] == "face" and ref["source_status"] == "unique"
                      and ref["normal"] == [-1, 0, 0])
        side_y = next(ref for ref in parts["moving"]["topology_refs"]
                      if ref["kind"] == "face" and ref["source_status"] == "unique"
                      and ref["normal"] == [0, -1, 0])
        bottom = next(ref for ref in parts["moving"]["topology_refs"]
                      if ref["kind"] == "face" and ref["source_status"] == "unique"
                      and ref["normal"] == [0, 0, -1])
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "native-mate-coordinate-datums", "changes": [
                _datum(project, parts["block"], corner, "corner", "point", PIVOT, [0, 0, 0, 1]),
                _datum(project, parts["moving"], side_x, "side-x", "plane", [20, 40, 50], [0, -Q, 0, Q]),
                _datum(project, parts["moving"], side_y, "side-y", "plane", [30, 30, 50], [Q, 0, 0, Q]),
                _datum(project, parts["moving"], bottom, "bottom", "plane", [30, 40, 40], [1, 0, 0, 0]),
                {"tool": "create_datum", "arguments": {"definition_id": "block", "datum": {
                    "datum_id": "manual", "name": "manual", "kind": "point",
                    "pose": {"translation_mm": PIVOT, "rotation_xyzw": [0, 0, 0, 1]}}}},
            ]})
        yield client, url, project


def test_linked_native_point_and_angles_write_only_the_unique_pose_and_real_step(native_pair):
    client, url, project = native_pair
    project = change(client, url, project, "update_part_instance_pose", {
        "instance_id": "moving", "pose": {"translation_mm": [80, -15, 10],
            "rotation_xyzw": Rotation.from_euler("xyz", [7, -4, 9], degrees=True).as_quat().tolist()}})
    pairs = [("coincident", "corner", "corner", None),
             ("angle", "side-y", "side-y", 90),
             ("angle", "bottom", "side-x", 90),
             ("angle", "side-x", "bottom", 90)]
    project = change(client, url, project, "apply_design_changes", {
        "idempotency_key": "unique-native-coordinate-mates", "changes": [
            {"tool": "create_mate", "arguments": {"mate": {
                "mate_id": f"unique-{index}", "name": f"unique {index}", "kind": kind, "value": value,
                "parent_instance_id": "block", "child_instance_id": "moving",
                "parent_datum_id": parent, "child_datum_id": child}}}
            for index, (kind, parent, child, value) in enumerate(pairs)]})
    store = client.app.state.service.store
    source_version = project["current_version"]
    old_path, _ = _saved_step(client, project)
    old_step, old_snapshot = old_path.read_bytes(), store.load_raw(project["id"], source_version)
    locked_pose = next(item["pose"] for item in project["instances"] if item["instance_id"] == "block")
    response = client.post(f"{url}/tools", json={"tool": "solve_assembly_mates",
        "expected_version": source_version, "arguments": {"locked_instance_ids": ["block"]}})
    assert response.status_code == 200, response.text
    report, solved = response.json()["result"], response.json()["project"]
    assert report["status"] == "solved" and report["degrees_of_freedom"] == 0
    assert report["maximum_position_error_mm"] == pytest.approx(0, abs=1e-4)
    assert report["maximum_angle_error_degrees"] == pytest.approx(0, abs=1e-4)
    poses = {item["instance_id"]: item["pose"] for item in solved["instances"]}
    assert poses["block"] == locked_pose
    assert poses["moving"]["translation_mm"] == pytest.approx([0, 0, 0], abs=1e-4)
    assert Rotation.from_quat(poses["moving"]["rotation_xyzw"]).magnitude() == pytest.approx(0, abs=1e-6)
    assert solved["geometry"]["design_version"] == solved["mate_solution"]["design_version"] == source_version + 1
    _, restored = _saved_step(client, solved)
    for solid in restored.Solids():
        assert any(math.dist(vertex.Center().toTuple(), PIVOT) < 1e-5 for vertex in solid.Vertices())
    assert old_path.read_bytes() == old_step
    assert store.load_raw(project["id"], source_version) == old_snapshot


@pytest.mark.parametrize("kind,parent_datum,child_datum,value", [
    ("coincident", "corner", "corner", None),
    ("coincident", "side-x", "corner", None),
    ("coincident", "corner", "side-y", None),
    ("coincident", "side-x", "side-y", None),
    ("distance", "corner", "corner", math.sqrt(110)),
    ("angle", "side-x", "side-y", 0),
], ids=["point-point", "plane-point", "point-plane", "plane-plane", "distance", "angle"])
def test_linked_native_mate_frames_match_real_step_after_nonzero_pivot_rotation(
        native_pair, kind, parent_datum, child_datum, value):
    client, url, project = native_pair
    if kind == "distance":
        project = change(client, url, project, "update_part_instance_pose", {
            "instance_id": "moving", "pose": {
                "translation_mm": [5, 6, 7], "rotation_xyzw": [0, 0, 0, 1]}})
    project = _create_mate(client, url, project, kind, parent_datum, child_datum, value)
    original_poses = {item["instance_id"]: item["pose"] for item in project["instances"]}
    original_datums = copy.deepcopy(project["part_definitions"][0]["datums"])
    path, restored = _saved_step(client, project)
    original_step = path.read_bytes()
    solids = restored.Solids()
    if kind == "distance":
        for corner in (PIVOT, [25, 36, 47]):
            assert sum(any(math.dist(vertex.Center().toTuple(), corner) < 1e-5
                           for vertex in solid.Vertices()) for solid in solids) == 1
    else:
        for solid in solids:
            assert any(math.dist(vertex.Center().toTuple(), PIVOT) < 1e-5 for vertex in solid.Vertices())
    store = client.app.state.service.store
    original_snapshot = store.load_raw(project["id"], project["current_version"])
    source_version = project["current_version"]
    response = client.post(f"{url}/tools", json={"tool": "solve_assembly_mates",
        "expected_version": source_version, "arguments": {"locked_instance_ids": ["block", "moving"]}})
    assert response.status_code == 200, response.text
    report, solved = response.json()["result"], response.json()["project"]
    assert report["status"] == "overconstrained"
    assert report["maximum_position_error_mm"] == pytest.approx(0, abs=1e-4)
    assert report["maximum_angle_error_degrees"] == pytest.approx(0, abs=1e-4)
    assert report["degrees_of_freedom"] == 0
    assert {item["instance_id"]: item["pose"] for item in solved["instances"]} == original_poses
    for original, current in zip(original_datums, solved["part_definitions"][0]["datums"], strict=True):
        assert current["pose"] == original["pose"]
        if original["topology_source"] is not None:
            assert {**current["topology_source"],
                    "reference_id": original["topology_source"]["reference_id"],
                    "design_version": original["topology_source"]["design_version"]} == original["topology_source"]
            assert current["topology_source"]["design_version"] == source_version + 1
        else:
            assert current == original
    assert solved["mate_solution"]["design_version"] == solved["geometry"]["design_version"] == source_version + 1
    assert store.load_raw(project["id"], source_version) == original_snapshot
    assert path.read_bytes() == original_step


@pytest.mark.parametrize("parent_datum,child_datum,degrees", [
    ("corner", "corner", 3), ("side-x", "corner", 5), ("corner", "side-y", 5),
])
def test_linked_native_single_point_mates_preserve_dof_and_unlocked_pose(
        native_pair, parent_datum, child_datum, degrees):
    client, url, project = native_pair
    project = _create_mate(client, url, project, "coincident", parent_datum, child_datum)
    model = Project.model_validate(project)
    original_poses = {item.instance_id: item.pose.model_dump() for item in model.instances}
    solved = solve_assembly_mates(model, ["block"])
    assert solved["poses"] == {}
    assert solved["report"]["status"] == "underconstrained"
    assert solved["report"]["degrees_of_freedom"] == degrees
    assert solved["report"]["maximum_position_error_mm"] == pytest.approx(0, abs=1e-4)
    assert {item.instance_id: item.pose.model_dump() for item in model.instances} == original_poses


def test_manual_native_point_keeps_its_existing_instance_origin_convention(native_pair):
    client, url, project = native_pair
    project = _create_mate(client, url, project, "coincident", "manual", "manual")
    solved = solve_assembly_mates(Project.model_validate(project), ["block", "moving"])
    assert solved["poses"] == {}
    assert solved["report"]["status"] == "conflict"
    assert solved["report"]["maximum_position_error_mm"] == pytest.approx(math.sqrt(2600), abs=1e-4)


@pytest.mark.parametrize("missing", ["geometry", "local-bbox", "stale-version"])
def test_linked_native_mates_reject_missing_or_stale_cad_pivot(native_pair, missing):
    client, url, project = native_pair
    project = _create_mate(client, url, project, "coincident", "corner", "corner")
    invalid = Project.model_validate(project)
    if missing == "geometry":
        invalid.geometry = None
    elif missing == "local-bbox":
        invalid.geometry["parts"][0]["local_bbox"] = None
    else:
        invalid.geometry["design_version"] -= 1
    original = invalid.model_dump(mode="json")
    with pytest.raises(ValueError, match="current CAD geometry|local bounding box"):
        solve_assembly_mates(invalid, ["block", "moving"])
    assert invalid.model_dump(mode="json") == original


def test_linked_step_point_mates_keep_ancestor_transforms_and_ignore_native_pivot(tmp_path):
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
        assert root["pose"] == {"translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}
        project = change(client, url, project, "create_part_instance", {
            "instance_id": "step-copy", "definition_id": definition["definition_id"], "name": "root copy",
            "parent_instance_id": root["instance_id"],
            "pose": {"translation_mm": (world - local_point).tolist(), "rotation_xyzw": [0, 0, 0, 1]}})
        project = _create_mate(client, url, project, "coincident", "step-corner", "step-corner",
                               parent=instance["instance_id"], child="step-copy")
        _, restored = _saved_step(client, project)
        for solid in restored.Solids():
            assert any(math.dist(vertex.Center().toTuple(), world) < 1e-5 for vertex in solid.Vertices())
        solved = solve_assembly_mates(Project.model_validate(project), [instance["instance_id"], "step-copy"])
        assert solved["poses"] == {}
        assert solved["report"]["status"] == "overconstrained"
        assert solved["report"]["maximum_position_error_mm"] == pytest.approx(0, abs=1e-4)
