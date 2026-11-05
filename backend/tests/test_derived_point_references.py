import copy
import math

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.cad import build_geometry
from app.domain import BrepReference, Project, brep_reference_id
from app.main import create_app
from app.service import DesignService
from app.store import DesignError
from auth_helpers import login
from test_datum_attachment import TILTED
from test_point_datum_references import artifact_bytes
from test_sketch_features import blank_block, rectangle
from test_topology_references import change, saved_shape


@pytest.mark.parametrize("status", ["unique", "ambiguous", "untracked"])
def test_edge_point_descriptor_has_at_most_two_endpoints(status):
    reference = {"reference_id": "brep_" + "0" * 64, "fingerprint": "0" * 64,
        "design_version": 1, "kind": "edge", "geometry_type": "CIRCLE", "point_mm": [0, 0, 0],
        "selectable": True, "source_status": "unique", "source_keys": ["topo_" + "1" * 64],
        "derived_points": [{"point_role": "endpoint", "point_mm": [index, 0, 0], "source_status": status,
                            "endpoint_source_key": "topo_" + str(index + 2) * 64 if status == "unique" else None}
                           for index in range(3)]}
    with pytest.raises(ValidationError, match="at most two"):
        BrepReference.model_validate(reference)
    reference["derived_points"].pop()
    reference["derived_points"].append({"point_role": "center", "point_mm": [0, 0, 0], "source_status": "unique"})
    assert len(BrepReference.model_validate(reference).derived_points) == 3


def derived_block(client, role):
    if role == "endpoint":
        project, url = blank_block(client)
        sketch = project["sketches"][0]
        sketch["origin"] = [4, -3, 7]
        return change(client, url, project, "update_sketch", {"sketch": sketch}), url
    response = client.post("/api/v1/projects", json={"template_id": "blank"})
    assert response.status_code == 200, response.text
    project = response.json()
    url = f"/api/v1/projects/{project['id']}"
    project = change(client, url, project, "apply_design_changes", {
        "idempotency_key": "derived-circle", "changes": [
            {"tool": "create_sketch", "arguments": {"sketch": {
                "sketch_id": "block-profile", "name": "圆截面", "plane": "XY", "origin": [6, -4, 9],
                "entities": [{"entity_id": "circle", "type": "circle", "center": [3, 2], "radius": 8}],
                "constraints": [{"kind": "fixed", "entity_ids": ["circle"]}],
            }}},
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": "block", "name": "圆柱", "type": "extrude",
                "parameters": {"sketch_id": "block-profile", "length": 20, "reverse": False}, "depends_on": [],
            }}},
        ],
    })
    return project, url


def selected_edge(project, role):
    part = project["geometry"]["parts"][0]
    candidates = []
    for edge in part["topology_refs"]:
        points = edge.get("derived_points", [])
        if edge["kind"] != "edge" or not points:
            continue
        if role == "endpoint" and len(points) == 2 and all(
                point["point_role"] == role and point["point_mm"][1:] == pytest.approx([17, 27]) for point in points):
            candidates.append(edge)
        if role == "center" and len(points) == 1 and points[0]["point_mm"] == pytest.approx([9, -2, 29]):
            candidates.append(edge)
    assert len(candidates) == 1, candidates
    edge = candidates[0]
    assert edge["source_status"] == "unique" and all(point["source_status"] == "unique" for point in edge["derived_points"])
    return part, edge


def edge_datum(project, part, edge, point, datum_id="derived", local_point=None):
    return {"definition_id": "block", "datum": {
        "datum_id": datum_id, "name": "派生点", "kind": "point",
        "pose": {"translation_mm": [value + offset for value, offset in zip(
            local_point or point["point_mm"], [2, 3, 3])], "rotation_xyzw": TILTED},
        "topology_source": {"kind": "edge", "part_id": part["part_id"],
            "reference_id": edge["reference_id"], "fingerprint": edge["fingerprint"],
            "design_version": project["current_version"], "point_role": point["point_role"],
            "endpoint_source_key": point.get("endpoint_source_key")},
    }}


@pytest.mark.parametrize("role", ["endpoint", "center"])
def test_derived_datums_follow_parameters_pose_json_and_creation_identity(tmp_path, role):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = derived_block(client, role)
        part, edge = selected_edge(project, role)
        key = edge["source_keys"][0]
        local_points = copy.deepcopy(edge["derived_points"])
        project = change(client, url, project, "update_part_instance_pose", {
            "instance_id": "block", "pose": {"translation_mm": [80, -20, 11], "rotation_xyzw": TILTED}})
        for index, original_point in enumerate(local_points):
            part = project["geometry"]["parts"][0]
            edge = next(item for item in part["topology_refs"] if item["kind"] == "edge" and key in item["source_keys"])
            point = next(item for item in edge["derived_points"]
                         if item.get("endpoint_source_key") == original_point.get("endpoint_source_key"))
            args = edge_datum(project, part, edge, point, f"derived-{index}", original_point["point_mm"])
            args["datum"]["topology_source"]["source_point_mm"] = [-9999, 0, 0]
            project = change(client, url, project, "create_datum", args)
            datum = project["part_definitions"][0]["datums"][index]
            assert datum["pose"] == args["datum"]["pose"]
            assert datum["topology_source"]["source_point_mm"] == pytest.approx(original_point["point_mm"], abs=1e-5)
            assert datum["topology_source"]["source_key"] == key
            args["datum"] = copy.deepcopy(datum)
            args["datum"]["topology_source"]["source_point_mm"] = [9999, 0, 0]
            project = change(client, url, project, "update_datum", args)
        project = change(client, url, project, "update_design_brief", {"request_text": "参数跟随派生点"})
        store = client.app.state.service.store
        version = project["current_version"]
        snapshot, files = store.load_raw(project["id"]), artifact_bytes(store, project)
        project = change(client, url, project, "update_feature_parameters", {
            "feature_id": "block", "parameters": {"length": 31}})
        for index, original_point in enumerate(local_points):
            datum = project["part_definitions"][0]["datums"][index]
            expected = [*original_point["point_mm"][:2], original_point["point_mm"][2] + 11]
            assert datum["status"] == "valid" and datum["topology_source"]["source_key"] == key
            assert datum["topology_source"]["endpoint_source_key"] == original_point.get("endpoint_source_key")
            assert datum["topology_source"]["source_point_mm"] == pytest.approx(expected, abs=1e-5)
            assert datum["pose"]["translation_mm"] == pytest.approx([a + b for a, b in zip(expected, [2, 3, 3])], abs=1e-5)
            assert datum["pose"]["rotation_xyzw"] == pytest.approx(TILTED)
        _, shape = saved_shape(client, project)
        assert shape.Volume() == pytest.approx((400 if role == "endpoint" else math.pi * 64) * 31, rel=1e-7)
        assert store.load_raw(project["id"], version) == snapshot
        assert artifact_bytes(store, client.get(f"{url}/versions/{version}").json()) == files
        exported = client.get(f"{url}/export/json?version={project['current_version']}")
        assert exported.status_code == 200, exported.text
        document = exported.json()
        for datum in document["project"]["part_definitions"][0]["datums"]:
            datum["topology_source"]["source_point_mm"] = [-9999, 8, 2]
        response = client.post("/api/v1/projects/imports/json", json=document)
        assert response.status_code == 200, response.text
        imported = response.json()
        assert [datum["pose"] for datum in imported["part_definitions"][0]["datums"]] == [
            datum["pose"] for datum in project["part_definitions"][0]["datums"]]
        assert all(datum["status"] == "valid" for datum in imported["part_definitions"][0]["datums"])
        imported_url = f"/api/v1/projects/{imported['id']}"
        sketch = imported["sketches"][0]
        if role == "endpoint":
            sketch["origin"] = [5, -2, 8]
            delta = [1, 1, 1]
        else:
            sketch["entities"][0].update(center=[5, 3], radius=10)
            delta = [2, 1, 0]
        imported = change(client, imported_url, imported, "update_sketch", {"sketch": sketch})
        for old, datum in zip(project["part_definitions"][0]["datums"], imported["part_definitions"][0]["datums"]):
            assert datum["pose"]["translation_mm"] == pytest.approx([
                a + b for a, b in zip(old["pose"]["translation_mm"], delta)], abs=1e-5)
            assert datum["topology_source"]["design_version"] == imported["current_version"]
        saved_shape(client, imported)
        recreated_document = copy.deepcopy(document)
        recreated_document["project"]["features"][0]["created_at"] = "2026-11-04T01:00:00Z"
        response = client.post("/api/v1/projects/imports/json", json=recreated_document)
        assert response.status_code == 200, response.text
        recreated = response.json()
        assert all(datum["status"] == "invalid" and "missing" in datum["invalid_reason"]
                   for datum in recreated["part_definitions"][0]["datums"])
        assert all(key not in item["source_keys"] for item in recreated["geometry"]["parts"][0]["topology_refs"])
        datum = imported["part_definitions"][0]["datums"][0]
        forged = {"definition_id": "block", "datum_id": datum["datum_id"], "source_key": key,
                  "status": "unique", "pose": datum["pose"], "source_point_mm": [0, 0, 0]}
        with pytest.raises(DesignError) as rejected:
            DesignService._rebind_topology_datums(Project.model_validate(imported), [forged])
        assert rejected.value.code == "invalid_geometry_protocol"


@pytest.mark.parametrize("role", ["endpoint", "center"])
def test_derived_selection_rejects_forged_roles_keys_and_stale_versions_atomically(tmp_path, role):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = derived_block(client, role)
        part, edge = selected_edge(project, role)
        args = edge_datum(project, part, edge, edge["derived_points"][0])
        variants = []
        for field, value in (("source_key", "topo_" + "0" * 64),
                             ("endpoint_source_key", "topo_" + "0" * 64),
                             ("design_version", project["current_version"] - 1),
                             ("fingerprint", "0" * 64), ("kind", "vertex"), ("point_role", "midpoint")):
            invalid = copy.deepcopy(args)
            invalid["datum"]["topology_source"][field] = value
            variants.append(invalid)
        invalid = copy.deepcopy(args)
        invalid["datum"]["kind"] = "plane"
        variants.append(invalid)
        if role == "endpoint":
            invalid = copy.deepcopy(args)
            invalid["datum"]["topology_source"].update(point_role="center", endpoint_source_key=None)
            variants.append(invalid)
            other_vertex = next(item for item in part["topology_refs"] if item["kind"] == "vertex"
                                and item["source_status"] == "unique" and all(
                                    item["source_keys"][0] != point.get("endpoint_source_key") for point in edge["derived_points"]))
            invalid = copy.deepcopy(args)
            invalid["datum"]["topology_source"]["endpoint_source_key"] = other_vertex["source_keys"][0]
            variants.append(invalid)
        store = client.app.state.service.store
        snapshot, versions, files = store.load_raw(project["id"]), store.versions(project["id"]), artifact_bytes(store, project)
        for invalid in variants:
            response = client.post(f"{url}/tools", json={"tool": "create_datum", "expected_version": project["current_version"],
                                                       "arguments": invalid})
            assert response.status_code == 422, response.text
            assert store.load_raw(project["id"]) == snapshot
            assert store.versions(project["id"]) == versions and artifact_bytes(store, project) == files
        project = change(client, url, project, "create_datum", args)
        response = client.post(f"{url}/tools", json={"tool": "create_sketch", "expected_version": project["current_version"],
            "arguments": {"sketch": {"sketch_id": "not-a-plane", "name": "点不能作草图平面", "plane": "XY",
                "datum_definition_id": "block", "datum_id": "derived",
                "entities": [{"entity_id": "c", "type": "circle", "center": [0, 0], "radius": 1}],
                "constraints": [{"kind": "fixed", "entity_ids": ["c"]}]}}})
        assert response.status_code == 409 and response.json()["detail"]["code"] == "invalid_sketch_datum"


@pytest.mark.parametrize("role", ["endpoint", "center"])
def test_json_keyless_derived_attachment_stays_invalid_on_recompute(tmp_path, role):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = derived_block(client, role)
        part, edge = selected_edge(project, role)
        project = change(client, url, project, "create_datum", edge_datum(project, part, edge, edge["derived_points"][0]))
        exported = client.get(f"{url}/export/json?version={project['current_version']}")
        assert exported.status_code == 200, exported.text
        document = exported.json()
        old = copy.deepcopy(document["project"]["part_definitions"][0]["datums"][0])
        document["project"]["part_definitions"][0]["datums"][0]["topology_source"].pop("source_key")
        response = client.post("/api/v1/projects/imports/json", json=document)
        assert response.status_code == 200, response.text
        imported = response.json()
        datum = imported["part_definitions"][0]["datums"][0]
        assert datum["status"] == "invalid" and "untracked" in datum["invalid_reason"]
        assert datum["pose"] == old["pose"] and datum["topology_source"]["source_key"] is None
        imported = change(client, f"/api/v1/projects/{imported['id']}", imported, "update_feature_parameters", {
            "feature_id": "block", "parameters": {"length": 30}})
        datum = imported["part_definitions"][0]["datums"][0]
        assert datum["status"] == "invalid" and datum["pose"] == old["pose"]
        saved_shape(client, imported)


@pytest.mark.parametrize("role", ["endpoint", "center"])
def test_invalid_keyless_derived_datum_requires_explicit_current_source_to_restore(tmp_path, role):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = derived_block(client, role)
        part, edge = selected_edge(project, role)
        key = edge["source_keys"][0]
        project = change(client, url, project, "create_datum", edge_datum(project, part, edge, edge["derived_points"][0]))
        document = client.get(f"{url}/export/json?version={project['current_version']}").json()
        datum = document["project"]["part_definitions"][0]["datums"][0]
        datum["topology_source"].update(source_key=None, design_version=1,
            reference_id=brep_reference_id(1, part["part_id"], "edge", edge["fingerprint"]))
        response = client.post("/api/v1/projects/imports/json", json=document)
        assert response.status_code == 200, response.text
        imported = response.json()
        imported_url = f"/api/v1/projects/{imported['id']}"
        datum = copy.deepcopy(imported["part_definitions"][0]["datums"][0])
        assert datum["status"] == "invalid"
        datum.update(status="valid", invalid_reason=None)
        store = client.app.state.service.store
        snapshot, versions, files = store.load_raw(imported["id"]), store.versions(imported["id"]), artifact_bytes(store, imported)
        for omitted in (False, True):
            invalid = copy.deepcopy(datum)
            if omitted:
                invalid["topology_source"].pop("source_key")
            response = client.post(f"{imported_url}/tools", json={"tool": "update_datum",
                "expected_version": imported["current_version"], "arguments": {"definition_id": "block", "datum": invalid}})
            assert response.status_code == 422, response.text
            assert store.load_raw(imported["id"]) == snapshot
            assert store.versions(imported["id"]) == versions and artifact_bytes(store, imported) == files
        datum["topology_source"]["source_key"] = key
        imported = change(client, imported_url, imported, "update_datum", {"definition_id": "block", "datum": datum})
        restored = imported["part_definitions"][0]["datums"][0]
        assert restored["status"] == "valid" and restored["topology_source"]["source_key"] == key
        assert restored["pose"] == datum["pose"]
        saved_shape(client, imported)


def test_consumed_endpoint_invalidates_datum_without_retargeting_remaining_parent_edge(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = derived_block(client, "endpoint")
        part, edge = selected_edge(project, "endpoint")
        parent_key = edge["source_keys"][0]
        point = next(item for item in edge["derived_points"] if item["point_mm"][0] == pytest.approx(24))
        endpoint_key = point["endpoint_source_key"]
        project = change(client, url, project, "create_datum", edge_datum(project, part, edge, point))
        part = project["geometry"]["parts"][0]
        edge = next(item for item in part["topology_refs"] if item["kind"] == "edge" and parent_key in item["source_keys"])
        project = change(client, url, project, "add_drawing_annotation", {"annotation": {
            "annotation_id": "consumed-endpoint", "brep_part_id": part["part_id"],
            "brep_reference_id": edge["reference_id"], "brep_design_version": project["current_version"],
            "brep_point_role": "endpoint", "brep_endpoint_source_key": endpoint_key,
            "kind": "linear", "value": 0.1, "source_kind": "user_instruction", "source_reference": "右上端点位置",
        }})
        store = client.app.state.service.store
        version = project["current_version"]
        snapshot, files = store.load_raw(project["id"]), artifact_bytes(store, project)
        old_pose = copy.deepcopy(project["part_definitions"][0]["datums"][0]["pose"])
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "consume-endpoint", "changes": [
                {"tool": "create_sketch", "arguments": {"sketch": rectangle(
                    "corner-profile", plane="XY", origin=[22, 15, 27], width=4, height=4)}},
                {"tool": "create_feature", "arguments": {"feature": {
                    "feature_id": "corner-cut", "name": "移除端点", "type": "cut",
                    "parameters": {"sketch_id": "corner-profile", "length": 3, "reverse": True}, "depends_on": ["block"],
                }}},
            ],
        })
        datum = project["part_definitions"][0]["datums"][0]
        assert datum["status"] == "invalid" and "missing" in datum["invalid_reason"]
        assert datum["pose"] == old_pose and datum["topology_source"]["endpoint_source_key"] == endpoint_key
        part = project["geometry"]["parts"][0]
        remaining = [item for item in part["topology_refs"] if item["kind"] == "edge" and parent_key in item["source_keys"]]
        assert len(remaining) == 1 and remaining[0]["source_status"] == "unique"
        assert all(item.get("endpoint_source_key") != endpoint_key for item in remaining[0]["derived_points"])
        assert project["drawing_annotations"][0]["brep_design_version"] == version
        assert any("annotation:consumed-endpoint" in item for item in project["geometry"]["diagnostics"])
        assert store.load_raw(project["id"], version) == snapshot
        assert artifact_bytes(store, client.get(f"{url}/versions/{version}").json()) == files
        _, shape = saved_shape(client, project)
        assert shape.Volume() == pytest.approx(8000 - 12, rel=1e-7)
