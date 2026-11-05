import base64
import copy
import hashlib
import math

import cadquery as cq
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.cad import build_geometry
from app.domain import BrepDatumSource, BrepReference, Datum, Project, brep_reference_id
from app.dynamics import _rotate
from app.main import create_app
from app.service import DesignService
from app.store import DesignError
from auth_helpers import login
from test_datum_attachment import TILTED
from test_sketch_features import blank_block
from test_topology_references import change, saved_shape


def selected_vertex(project, coordinates, part_id="block"):
    part = next(item for item in project["geometry"]["parts"] if item["part_id"] == part_id)
    points = [item for item in part["topology_refs"] if item["kind"] == "vertex"
              and math.dist(item["point_mm"], coordinates) < 1e-5]
    assert len(points) == 1, points
    assert points[0]["selectable"] and points[0]["source_status"] == "unique"
    return part, points[0]


def point_datum(project, part, point, definition_id="block", datum_id="tracked-point", pose=None):
    return {"definition_id": definition_id, "datum": {
        "datum_id": datum_id, "name": "关联角点", "kind": "point",
        "pose": pose or {"translation_mm": point["point_mm"], "rotation_xyzw": [0, 0, 0, 1]},
        "topology_source": {"kind": "vertex", "part_id": part["part_id"],
            "reference_id": point["reference_id"], "fingerprint": point["fingerprint"],
            "design_version": project["current_version"]},
    }}


def artifact_bytes(store, project):
    directory = store.artifact_dir(project["id"], project["current_version"])
    return {str(path.relative_to(directory)): path.read_bytes() for path in directory.rglob("*") if path.is_file()}


@pytest.mark.parametrize("invalid", [
    {"normal": [0, 0, 1]}, {"area_mm2": 1}, {"length_mm": 1}, {"geometry_type": "POINT"},
])
def test_vertex_reference_has_only_a_real_point_descriptor(invalid):
    data = {"reference_id": "brep_" + "1" * 64, "fingerprint": "2" * 64,
            "design_version": 1, "kind": "vertex", "geometry_type": "VERTEX",
            "point_mm": [1, 2, 3], "selectable": True}
    BrepReference.model_validate(data)
    with pytest.raises(ValidationError):
        BrepReference.model_validate({**data, **invalid})


@pytest.mark.parametrize("point", [[1, 2], [1, 2, 3, 4], [1, float("nan"), 3]])
def test_point_attachment_rejects_invalid_local_coordinates(point):
    with pytest.raises(ValidationError):
        BrepDatumSource(part_id="block", reference_id="brep_" + "1" * 64,
                        fingerprint="2" * 64, design_version=1, kind="vertex", source_point_mm=point)


@pytest.mark.parametrize(("datum_kind", "source_kind"), [("point", "face"), ("plane", "vertex"), ("axis", "vertex")])
def test_datum_source_kind_cannot_be_reinterpreted(datum_kind, source_kind):
    with pytest.raises(ValidationError):
        Datum(datum_id="datum", name="Wrong kind", kind=datum_kind, topology_source={
            "kind": source_kind, "part_id": "block", "reference_id": "brep_" + "1" * 64,
            "fingerprint": "2" * 64, "design_version": 1})


def test_native_point_datum_keeps_offset_rotation_source_and_json_parameter_following(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_block(client)
        sketch = project["sketches"][0]
        sketch["origin"] = [4, -3, 7]
        project = change(client, url, project, "update_sketch", {"sketch": sketch})
        part, point = selected_vertex(project, [24, 17, 27])
        key = point["source_keys"][0]
        project = change(client, url, project, "update_part_instance_pose", {
            "instance_id": "block", "pose": {"translation_mm": [80, -20, 11], "rotation_xyzw": TILTED}})
        part = project["geometry"]["parts"][0]
        point = next(item for item in part["topology_refs"] if item["kind"] == "vertex" and key in item["source_keys"])
        pose = {"translation_mm": [26, 20, 30], "rotation_xyzw": TILTED}
        arguments = point_datum(project, part, point, pose=pose)
        arguments["datum"]["topology_source"]["source_point_mm"] = [-9999, 0, 0]
        project = change(client, url, project, "create_datum", arguments)
        datum = project["part_definitions"][0]["datums"][0]
        assert datum["topology_source"]["source_key"] == key
        assert datum["topology_source"]["source_point_mm"] == pytest.approx([24, 17, 27], abs=1e-5)
        assert datum["pose"] == pose
        arguments["datum"] = copy.deepcopy(datum)
        arguments["datum"]["topology_source"]["source_point_mm"] = [9999, 0, 0]
        project = change(client, url, project, "update_datum", arguments)
        project = change(client, url, project, "update_design_brief", {"request_text": "关联角点"})
        datum = project["part_definitions"][0]["datums"][0]
        assert datum["topology_source"]["source_point_mm"] == pytest.approx([24, 17, 27], abs=1e-5)
        assert datum["topology_source"]["design_version"] == project["current_version"]
        assert datum["pose"] == pose
        store = client.app.state.service.store
        original_version = project["current_version"]
        original_snapshot = store.load_raw(project["id"])
        original_files = artifact_bytes(store, project)

        project = change(client, url, project, "update_feature_parameters", {
            "feature_id": "block", "parameters": {"length": 31}})
        datum = project["part_definitions"][0]["datums"][0]
        assert datum["status"] == "valid"
        assert datum["topology_source"]["source_key"] == key
        assert datum["topology_source"]["source_point_mm"] == pytest.approx([24, 17, 38], abs=1e-5)
        assert datum["pose"]["translation_mm"] == pytest.approx([26, 20, 41], abs=1e-5)
        assert datum["pose"]["rotation_xyzw"] == pytest.approx(TILTED)
        _, shape = saved_shape(client, project)
        assert shape.Volume() == pytest.approx(400 * 31, rel=1e-7)
        assert store.load_raw(project["id"], original_version) == original_snapshot
        historical = client.get(f"{url}/versions/{original_version}").json()
        assert artifact_bytes(store, historical) == original_files

        exported = client.get(f"{url}/export/json?version={project['current_version']}")
        assert exported.status_code == 200, exported.text
        document = exported.json()
        document["project"]["part_definitions"][0]["datums"][0]["topology_source"]["source_point_mm"] = [-9999, 8, 2]
        imported_response = client.post("/api/v1/projects/imports/json", json=document)
        assert imported_response.status_code == 200, imported_response.text
        imported = imported_response.json()
        imported_datum = imported["part_definitions"][0]["datums"][0]
        assert imported_datum["status"] == "valid"
        assert imported_datum["pose"]["translation_mm"] == pytest.approx([26, 20, 41], abs=1e-5)
        assert imported_datum["pose"]["rotation_xyzw"] == pytest.approx(TILTED)
        assert imported_datum["topology_source"]["source_point_mm"] == pytest.approx([24, 17, 38], abs=1e-5)
        assert "_source_point_recovery_base" not in imported_datum
        recreated_document = copy.deepcopy(document)
        recreated_document["project"]["features"][0]["created_at"] = "2026-11-04T01:00:00Z"
        recreated_response = client.post("/api/v1/projects/imports/json", json=recreated_document)
        assert recreated_response.status_code == 200, recreated_response.text
        recreated = recreated_response.json()
        recreated_datum = recreated["part_definitions"][0]["datums"][0]
        assert recreated_datum["status"] == "invalid" and "missing" in recreated_datum["invalid_reason"]
        assert recreated_datum["pose"]["translation_mm"] == pytest.approx([26, 20, 41], abs=1e-5)
        assert all(key not in item["source_keys"] for item in recreated["geometry"]["parts"][0]["topology_refs"])
        imported = change(client, f"/api/v1/projects/{imported['id']}", imported, "update_feature_parameters", {
            "feature_id": "block", "parameters": {"length": 36}})
        imported_datum = imported["part_definitions"][0]["datums"][0]
        assert imported_datum["pose"]["translation_mm"] == pytest.approx([26, 20, 46], abs=1e-5)
        assert imported_datum["pose"]["rotation_xyzw"] == pytest.approx(TILTED)
        _, imported_shape = saved_shape(client, imported)
        assert imported_shape.Volume() == pytest.approx(400 * 36, rel=1e-7)
        forged = {"definition_id": "block", "datum_id": imported_datum["datum_id"], "source_key": key,
                  "status": "unique", "pose": imported_datum["pose"], "source_point_mm": [0, 0, 0]}
        with pytest.raises(DesignError) as rejected:
            DesignService._rebind_topology_datums(Project.model_validate(imported), [forged])
        assert rejected.value.code == "invalid_geometry_protocol"


def test_point_selection_rejects_forgery_stale_revision_and_unsupported_consumers_atomically(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_block(client)
        part, point = selected_vertex(project, [20, 20, 20])
        datum = point_datum(project, part, point)
        forged = copy.deepcopy(datum)
        forged["datum"]["topology_source"]["source_key"] = "topo_" + "0" * 64
        stale = copy.deepcopy(datum)
        stale["datum"]["topology_source"]["design_version"] -= 1
        wrong_fingerprint = copy.deepcopy(datum)
        wrong_fingerprint["datum"]["topology_source"]["fingerprint"] = "0" * 64
        annotation = {"annotation_id": "point-angle", "brep_part_id": part["part_id"],
                      "brep_reference_id": point["reference_id"], "brep_design_version": project["current_version"],
                      "kind": "angular", "value": 0.1, "symbol": None, "datum_ids": [],
                      "source_kind": "user_instruction", "source_reference": "无方向的顶点"}
        store = client.app.state.service.store
        snapshot, versions, files = store.load_raw(project["id"]), store.versions(project["id"]), artifact_bytes(store, project)
        for tool, arguments in (("create_datum", forged), ("create_datum", stale),
                                ("create_datum", wrong_fingerprint), ("add_drawing_annotation", {"annotation": annotation})):
            response = client.post(f"{url}/tools", json={"tool": tool, "expected_version": project["current_version"],
                                                       "arguments": arguments})
            assert response.status_code == 422, response.text
            assert store.load_raw(project["id"]) == snapshot
            assert store.versions(project["id"]) == versions and artifact_bytes(store, project) == files
        project = change(client, url, project, "create_datum", datum)
        response = client.post(f"{url}/tools", json={"tool": "create_sketch", "expected_version": project["current_version"],
            "arguments": {"sketch": {"sketch_id": "point-sketch", "name": "不能把点当平面", "plane": "XY",
                "datum_definition_id": "block", "datum_id": "tracked-point",
                "entities": [{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": 1}],
                "constraints": [{"kind": "fixed", "entity_ids": ["circle"]}]}}})
        assert response.status_code == 409, response.text
        assert response.json()["detail"]["code"] == "invalid_sketch_datum"


def test_untracked_cylinder_seam_cannot_create_or_rebind_a_point_datum(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        response = client.post("/api/v1/projects", json={"template_id": "blank"})
        assert response.status_code == 200, response.text
        project = response.json()
        url = f"/api/v1/projects/{project['id']}"
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "cylinder-root", "changes": [
                {"tool": "create_sketch", "arguments": {"sketch": {
                    "sketch_id": "circle", "name": "完整圆", "plane": "XY",
                    "entities": [{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": 5}],
                    "constraints": [{"kind": "fixed", "entity_ids": ["circle"]}]}}},
                {"tool": "create_feature", "arguments": {"feature": {
                    "feature_id": "cylinder", "name": "圆柱", "type": "extrude", "depends_on": [],
                    "parameters": {"sketch_id": "circle", "length": 20}}}},
            ]})
        part = project["geometry"]["parts"][0]
        seam = next(item for item in part["topology_refs"] if item["kind"] == "vertex")
        assert seam["selectable"] and seam["source_status"] == "untracked" and seam["source_keys"] == []
        _, shape = saved_shape(client, project)
        assert shape.Volume() == pytest.approx(math.pi * 5 ** 2 * 20, rel=1e-7)
        assert any(math.dist(vertex.toTuple(), seam["point_mm"]) < 1e-5 for vertex in shape.Vertices())
        project = change(client, url, project, "create_datum", {"definition_id": "cylinder", "datum": {
            "datum_id": "manual-point", "name": "手工点", "kind": "point",
            "pose": {"translation_mm": [1, 2, 3], "rotation_xyzw": TILTED}}})
        part = project["geometry"]["parts"][0]
        seam = next(item for item in part["topology_refs"] if item["kind"] == "vertex")
        store = client.app.state.service.store
        snapshot, versions, files = store.load_raw(project["id"]), store.versions(project["id"]), artifact_bytes(store, project)
        for tool, datum_id in (("create_datum", "seam-point"), ("update_datum", "manual-point")):
            response = client.post(f"{url}/tools", json={"tool": tool, "expected_version": project["current_version"],
                "arguments": point_datum(project, part, seam, "cylinder", datum_id)})
            assert response.status_code == 422, response.text
            assert response.json()["detail"]["code"] == "untracked_brep_source"
            assert store.load_raw(project["id"]) == snapshot
            assert store.versions(project["id"]) == versions and artifact_bytes(store, project) == files


def test_json_point_attachment_without_source_identity_stays_invalid(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_block(client)
        part, point = selected_vertex(project, [20, 20, 20])
        project = change(client, url, project, "create_datum", point_datum(project, part, point))
        exported = client.get(f"{url}/export/json?version={project['current_version']}")
        assert exported.status_code == 200, exported.text
        document = exported.json()
        old_datum = copy.deepcopy(document["project"]["part_definitions"][0]["datums"][0])
        document["project"]["part_definitions"][0]["datums"][0]["topology_source"].pop("source_key")
        response = client.post("/api/v1/projects/imports/json", json=document)
        assert response.status_code == 200, response.text
        imported = response.json()
        datum = imported["part_definitions"][0]["datums"][0]
        assert datum["status"] == "invalid" and "untracked" in datum["invalid_reason"]
        assert datum["pose"] == old_datum["pose"]
        assert datum["topology_source"]["source_key"] is None
        assert any(item["fingerprint"] == datum["topology_source"]["fingerprint"]
                   for item in imported["geometry"]["parts"][0]["topology_refs"] if item["kind"] == "vertex")
        imported = change(client, f"/api/v1/projects/{imported['id']}", imported, "update_feature_parameters", {
            "feature_id": "block", "parameters": {"length": 30}})
        datum = imported["part_definitions"][0]["datums"][0]
        assert datum["status"] == "invalid" and "untracked" in datum["invalid_reason"]
        assert datum["pose"] == old_datum["pose"] and datum["topology_source"]["source_key"] is None
        _, shape = saved_shape(client, imported)
        assert shape.Volume() == pytest.approx(400 * 30, rel=1e-7)


def test_json_invalid_keyless_seam_cannot_be_revived_by_editing_the_same_binding(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_block(client)
        sketch = copy.deepcopy(project["sketches"][0])
        sketch["entities"] = [{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": 5}]
        sketch["constraints"] = [{"kind": "fixed", "entity_ids": ["circle"]}]
        project = change(client, url, project, "update_sketch", {"sketch": sketch})
        part = project["geometry"]["parts"][0]
        seam = next(item for item in part["topology_refs"] if item["kind"] == "vertex")
        assert seam["selectable"] and seam["source_status"] == "untracked" and seam["source_keys"] == []
        _, shape = saved_shape(client, project)
        assert shape.Volume() == pytest.approx(math.pi * 5 ** 2 * 20, rel=1e-7)
        exported = client.get(f"{url}/export/json?version={project['current_version']}")
        assert exported.status_code == 200, exported.text
        document = exported.json()
        datum = point_datum(project, part, seam)["datum"]
        datum["status"], datum["invalid_reason"] = "invalid", "untracked：圆缝没有来源身份"
        datum["topology_source"]["design_version"] = 1
        datum["topology_source"]["reference_id"] = brep_reference_id(1, part["part_id"], "vertex", seam["fingerprint"])
        document["project"]["part_definitions"][0]["datums"] = [datum]
        response = client.post("/api/v1/projects/imports/json", json=document)
        assert response.status_code == 200, response.text
        imported = response.json()
        assert imported["current_version"] == 1
        imported_datum = imported["part_definitions"][0]["datums"][0]
        assert imported_datum["status"] == "invalid" and imported_datum["topology_source"]["source_key"] is None
        assert any(item["reference_id"] == imported_datum["topology_source"]["reference_id"]
                   and item["source_status"] == "untracked" for item in imported["geometry"]["parts"][0]["topology_refs"])
        update = copy.deepcopy(imported_datum)
        update["status"], update["invalid_reason"] = "valid", None
        store = client.app.state.service.store
        snapshot, versions, files = store.load_raw(imported["id"]), store.versions(imported["id"]), artifact_bytes(store, imported)
        response = client.post(f"/api/v1/projects/{imported['id']}/tools", json={
            "tool": "update_datum", "expected_version": imported["current_version"],
            "arguments": {"definition_id": "block", "datum": update}})
        assert response.status_code == 422, response.text
        assert response.json()["detail"]["code"] == "untracked_brep_source"
        assert store.load_raw(imported["id"]) == snapshot
        assert store.versions(imported["id"]) == versions and artifact_bytes(store, imported) == files


@pytest.mark.parametrize(("mate_kind", "child_kind", "degrees"), [
    ("coincident", "point", 3), ("coincident", "plane", 5), ("distance", "point", 5),
])
def test_linked_point_mates_keep_dof_and_invalidate_old_solution_when_corner_is_consumed(
        tmp_path, mate_kind, child_kind, degrees):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_block(client)
        project = change(client, url, project, "create_part_instance", {
            "instance_id": "moving", "definition_id": "block", "name": "运动实例",
            "pose": {"translation_mm": [60, 40, 9], "rotation_xyzw": TILTED}})
        part, point = selected_vertex(project, [20, 20, 20])
        project = change(client, url, project, "create_datum", point_datum(project, part, point))
        project = change(client, url, project, "create_datum", {"definition_id": "block", "datum": {
            "datum_id": "child-datum", "name": "另一基准", "kind": child_kind,
            "pose": {"translation_mm": [20, 20, 20], "rotation_xyzw": [0, 0, 0, 1]}}})
        project = change(client, url, project, "create_mate", {"mate": {
            "mate_id": "corner-mate", "name": "点配合", "kind": mate_kind,
            "parent_instance_id": "block", "child_instance_id": "moving",
            "parent_datum_id": "tracked-point", "child_datum_id": "child-datum",
            "value": 15 if mate_kind == "distance" else None}})
        poses = copy.deepcopy(project["instances"])
        response = client.post(f"{url}/tools", json={"tool": "solve_assembly_mates",
            "expected_version": project["current_version"], "arguments": {"locked_instance_ids": ["block"]}})
        assert response.status_code == 200, response.text
        report = response.json()["result"]
        assert report["status"] == "underconstrained" and report["degrees_of_freedom"] == degrees
        assert report["maximum_position_error_mm"] < 1e-4
        project = response.json()["project"]
        assert project["instances"] == poses
        solved_version = project["current_version"]
        store = client.app.state.service.store
        original_solution = copy.deepcopy(project["mate_solution"])
        original_snapshot = store.load_raw(project["id"], solved_version)
        project = change(client, url, project, "update_feature_parameters", {
            "feature_id": "block", "parameters": {"length": 30}})
        assert project["mate_solution"] is None and project["mates"][0]["status"] == "valid"
        datum = next(item for item in project["part_definitions"][0]["datums"] if item["datum_id"] == "tracked-point")
        assert datum["pose"]["translation_mm"] == pytest.approx([20, 20, 30])
        part = next(item for item in project["geometry"]["parts"] if item["part_id"] == "block")
        edge = next(item for item in part["topology_refs"] if item["kind"] == "edge"
                    and item["point_mm"] == [20, 20, 15])
        project = change(client, url, project, "create_feature", {"feature": {
            "feature_id": "round-corner", "name": "消耗来源角点", "type": "fillet", "depends_on": ["block"],
            "parameters": {"target_feature_id": "block", "size": 1, "edge_set": "selected",
                "edge_reference_id": edge["reference_id"], "edge_fingerprint": edge["fingerprint"],
                "edge_part_id": "block", "topology_design_version": project["current_version"]}}})
        datum = next(item for item in project["part_definitions"][0]["datums"] if item["datum_id"] == "tracked-point")
        assert datum["status"] == "invalid" and "missing" in datum["invalid_reason"]
        assert "corner-mate" in datum["invalid_reason"]
        assert project["mates"][0]["status"] == "invalid" and project["mate_solution"] is None
        assert project["instances"] == poses
        assert store.load_raw(project["id"], solved_version) == original_snapshot
        assert client.get(f"{url}/versions/{solved_version}").json()["mate_solution"] == original_solution
        directory = store.artifact_dir(project["id"], project["current_version"])
        restored = cq.importers.importStep(str(directory / "model.step")).val()
        assert restored.isValid() and len(restored.Solids()) == 2
        response = client.post(f"{url}/tools", json={"tool": "solve_assembly_mates",
            "expected_version": project["current_version"], "arguments": {"locked_instance_ids": ["block"]}})
        assert response.status_code == 200, response.text
        assert response.json()["result"]["status"] == "invalid"


def test_nested_step_point_datum_uses_definition_coordinates_and_checksum_identity(tmp_path):
    child = cq.Assembly(name="Group")
    child.add(cq.Workplane("XY").box(10, 16, 20, centered=False), name="Block",
              loc=cq.Location(cq.Vector(5, -2, 3), cq.Vector(1, 0, 0), 26))
    assembly = cq.Assembly(name="Root")
    assembly.add(child, name="Group", loc=cq.Location(cq.Vector(40, 25, -10), cq.Vector(0, 0, 1), 31))
    path = tmp_path / "nested.step"
    assembly.export(str(path), exportType="STEP", unit="MM")
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        uploaded = client.post("/api/v1/projects/imports/step", params={"filename": "nested.step", "unit": "MM"},
                               content=path.read_bytes(), headers={"Content-Type": "application/step"})
        assert uploaded.status_code == 200, uploaded.text
        project = uploaded.json()
        url = f"/api/v1/projects/{project['id']}"
        definition = next(item for item in project["part_definitions"] if item["name"] == "Block")
        instance = next(item for item in project["instances"] if item["definition_id"] == definition["definition_id"])
        local_point = [10, 16, 20]
        world = _rotate([math.sin(math.radians(13)), 0, 0, math.cos(math.radians(13))], local_point)
        world = [value + offset for value, offset in zip(world, [5, -2, 3])]
        world = _rotate([0, 0, math.sin(math.radians(15.5)), math.cos(math.radians(15.5))], world)
        world = [value + offset for value, offset in zip(world, [40, 25, -10])]
        part, point = selected_vertex(project, world, instance["instance_id"])
        key = point["source_keys"][0]
        pose = {"translation_mm": [12, 19, 23], "rotation_xyzw": TILTED}
        project = change(client, url, project, "create_datum",
                         point_datum(project, part, point, definition["definition_id"], pose=pose))
        definition = next(item for item in project["part_definitions"] if item["name"] == "Block")
        datum = definition["datums"][0]
        assert datum["topology_source"]["source_point_mm"] == pytest.approx(local_point, abs=1e-5)
        assert datum["pose"] == pose
        project = change(client, url, project, "update_part_instance_pose", {
            "instance_id": instance["instance_id"], "pose": {
                "translation_mm": [12, -8, 9], "rotation_xyzw": [0, math.sin(math.pi / 9), 0, math.cos(math.pi / 9)]}})
        datum = next(item for item in project["part_definitions"] if item["name"] == "Block")["datums"][0]
        assert datum["status"] == "valid"
        assert datum["pose"]["translation_mm"] == pytest.approx(pose["translation_mm"], abs=1e-5)
        assert datum["pose"]["rotation_xyzw"] == pose["rotation_xyzw"]
        assert datum["topology_source"]["source_key"] == key
        assert datum["topology_source"]["source_point_mm"] == pytest.approx(local_point, abs=1e-5)
        _, shape = saved_shape(client, project)
        assert shape.Volume() == pytest.approx(3200, rel=1e-7)
        store = client.app.state.service.store
        original_snapshot, original_files = store.load_raw(project["id"]), artifact_bytes(store, project)
        exported = client.get(f"{url}/export/json?version={project['current_version']}")
        assert exported.status_code == 200, exported.text
        document = exported.json()
        contents = base64.b64decode(document["step_files"][0]["content_base64"])
        replacement = contents.replace(b"ISO-10303-21;", b"ISO-10303-21;\n/* new source identity */", 1)
        assert replacement != contents
        record = document["project"]["step_imports"][0]
        record["size"], record["sha256"] = len(replacement), hashlib.sha256(replacement).hexdigest()
        document["step_files"][0]["content_base64"] = base64.b64encode(replacement).decode("ascii")
        imported = client.post("/api/v1/projects/imports/json", json=document)
        assert imported.status_code == 200, imported.text
        replacement_project = imported.json()
        replacement_datum = next(item for item in replacement_project["part_definitions"] if item["name"] == "Block")["datums"][0]
        assert replacement_datum["status"] == "invalid" and "missing" in replacement_datum["invalid_reason"]
        assert replacement_datum["pose"] == datum["pose"]
        replacement_part = next(item for item in replacement_project["geometry"]["parts"]
                                if item["part_id"] == instance["instance_id"])
        assert all(key not in item["source_keys"] for item in replacement_part["topology_refs"])
        assert store.load_raw(project["id"]) == original_snapshot
        assert artifact_bytes(store, project) == original_files
