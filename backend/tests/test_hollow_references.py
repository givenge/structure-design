"""Hollowing preserves real downstream references and saved revisions."""

import math
from hashlib import sha256

import pytest
from fastapi.testclient import TestClient

from app.cad import build_geometry
from app.drawing import _step_dimension_annotations
from app.main import create_app
from auth_helpers import login
from test_json_topology_origin import exported_document, selected_feature
from test_sketch_features import blank_block, block_face, face_target
from test_topology_references import change, face_annotation, face_datum, saved_shape


def hollow_feature(client, selected):
    if selected:
        return selected_feature(client, "hollow")
    project, url = blank_block(client)
    return change(client, url, project, "create_feature", {"feature": {
        "feature_id": "detail", "name": "自动顶面抽壳", "type": "hollow", "depends_on": ["block"],
        "parameters": {"target_feature_id": "block", "thickness": 1, "direction": "inward"},
    }}), url


def floor_face(project, thickness):
    part = project["geometry"]["parts"][0]
    faces = [item for item in part["topology_refs"] if item["kind"] == "face"
             and item["normal"] == pytest.approx([0, 0, 1], abs=1e-6)
             and item["point_mm"][2] == pytest.approx(thickness, abs=1e-6)]
    assert len(faces) == 1
    face = faces[0]
    assert face["selectable"] and face["source_status"] == "unique"
    assert len(face["source_keys"]) == 1
    return part, face


def assert_floor_hole(project, shape, thickness, key, height=20):
    datum = project["part_definitions"][0]["datums"][0]
    assert datum["status"] == "valid"
    assert datum["pose"]["translation_mm"] == pytest.approx([10, 10, thickness], abs=1e-6)
    source = datum["topology_source"]
    assert source["source_key"] == key
    assert source["design_version"] == project["current_version"]
    assert source["source_plane"]["offset_mm"] == pytest.approx(thickness, abs=1e-6)
    holes = [face for face in shape.Faces() if face.geomType() == "CYLINDER"]
    assert len(holes) == 1
    box = holes[0].BoundingBox()
    assert [box.xmin, box.ymin, box.zmin, box.xmax, box.ymax, box.zmax] == pytest.approx(
        [9.5, 9.5, thickness - 0.5, 10.5, 10.5, thickness], abs=1e-6)
    assert shape.Volume() == pytest.approx(
        400 * height - (20 - 2 * thickness) ** 2 * (height - thickness) - math.pi * 0.125, rel=1e-7)
    annotation = project["drawing_annotations"][0]
    assert annotation["brep_source_key"] == key
    assert annotation["brep_design_version"] == project["current_version"]
    pages, statuses = _step_dimension_annotations(project, shape)
    assert len(pages) == 1 and "同版 STEP 唯一映射" in statuses["top-face-position"]
    assert pages[0]["reference"]["point_mm"][2] == pytest.approx(thickness, abs=1e-6)


@pytest.mark.parametrize("selected", [False, True])
def test_hollow_inner_floor_datum_hole_and_drawing_follow_thickness_and_json(tmp_path, selected):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = hollow_feature(client, selected)
        part, face = floor_face(project, 1)
        key = face["source_keys"][0]
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "hollow-floor-consumers", "changes": [
                {"tool": "create_datum", "arguments": face_datum(project, part, face)},
                {"tool": "add_drawing_annotation", "arguments": {
                    "annotation": face_annotation(project, part, face)}},
                {"tool": "create_sketch", "arguments": {"sketch": {
                    "sketch_id": "floor-hole-profile", "name": "抽壳内底面孔", "plane": "XY",
                    "origin": [0, 0, 0], "datum_definition_id": "block", "datum_id": "tracked-plane",
                    "entities": [{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": 0.5}],
                    "constraints": [{"kind": "fixed", "entity_ids": ["circle"]}],
                }}},
                {"tool": "create_feature", "arguments": {"feature": {
                    "feature_id": "floor-hole", "name": "抽壳底面盲孔", "type": "cut",
                    "parameters": {"sketch_id": "floor-hole-profile", "length": 0.5, "reverse": True},
                    "depends_on": ["block", "detail"],
                }}},
            ],
        })
        path, original_shape = saved_shape(client, project)
        assert_floor_hole(project, original_shape, 1, key)
        original_version = project["current_version"]
        original_bytes = path.read_bytes()
        store = client.app.state.service.store
        original_snapshot = store.load_raw(project["id"])

        project = change(client, url, project, "update_feature_parameters", {
            "feature_id": "detail", "parameters": {"thickness": 2},
        })
        _, shape = saved_shape(client, project)
        assert_floor_hole(project, shape, 2, key)
        project = change(client, url, project, "update_feature_parameters", {
            "feature_id": "block", "parameters": {"length": 25},
        })
        _, shape = saved_shape(client, project)
        assert_floor_hole(project, shape, 2, key, height=25)
        document = exported_document(client, project)
        response = client.post("/api/v1/projects/imports/json", json=document)
        assert response.status_code == 200, response.text
        imported = response.json()
        _, shape = saved_shape(client, imported)
        assert_floor_hole(imported, shape, 2, key, height=25)
        imported = change(client, f"/api/v1/projects/{imported['id']}", imported, "update_feature_parameters", {
            "feature_id": "detail", "parameters": {"thickness": 3},
        })
        _, shape = saved_shape(client, imported)
        assert_floor_hole(imported, shape, 3, key, height=25)
        assert path.read_bytes() == original_bytes
        assert store.load_raw(project["id"], original_version) == original_snapshot
        historical = client.get(f"{url}/versions/{original_version}").json()
        assert_floor_hole(historical, original_shape, 1, key)


@pytest.mark.parametrize("selected", [False, True])
def test_failed_hollow_thickness_keeps_project_history_and_artifacts(tmp_path, selected):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = hollow_feature(client, selected)
        part, face = floor_face(project, 1)
        project = change(client, url, project, "create_datum", face_datum(project, part, face))
        store = client.app.state.service.store
        snapshot = store.load_raw(project["id"])
        versions = store.versions(project["id"])
        directories = set(store.artifacts.iterdir())
        files = {path: sha256(path.read_bytes()).hexdigest()
                 for path in store.artifacts.rglob("*") if path.is_file()}
        response = client.post(f"{url}/tools", json={
            "tool": "update_feature_parameters", "expected_version": project["current_version"],
            "arguments": {"feature_id": "detail", "parameters": {"thickness": 25}},
        })
        assert response.status_code == 422, response.text
        assert response.json()["detail"]["code"] == "geometry_failure"
        assert store.load_raw(project["id"]) == snapshot
        assert store.versions(project["id"]) == versions
        assert set(store.artifacts.iterdir()) == directories
        assert {path: sha256(path.read_bytes()).hexdigest()
                for path in store.artifacts.rglob("*") if path.is_file()} == files


@pytest.mark.parametrize("selected", [False, True])
def test_hollow_opening_does_not_rebind_old_face_annotation_to_rim(tmp_path, selected):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_block(client)
        part, top = block_face(project)
        key = top["source_keys"][0]
        project = change(client, url, project, "add_drawing_annotation", {
            "annotation": face_annotation(project, part, top),
        })
        annotation = project["drawing_annotations"][0].copy()
        version = project["current_version"]
        path, original_shape = saved_shape(client, project)
        step_bytes = path.read_bytes()
        part, top = block_face(project)
        project = change(client, url, project, "create_feature", {"feature": {
            "feature_id": "detail", "name": "顶面抽壳", "type": "hollow", "depends_on": ["block"],
            "parameters": {"target_feature_id": "block", "thickness": 1, "direction": "inward",
                           **(face_target(project, part, top) if selected else {})},
        }})
        _, shape = saved_shape(client, project)
        assert shape.Volume() == pytest.approx(1844, abs=1e-6)
        assert not any(key in item["source_keys"] for item in project["geometry"]["parts"][0]["topology_refs"])
        assert project["drawing_annotations"][0] == annotation
        diagnostics = " ".join(project["geometry"]["diagnostics"])
        assert "missing" in diagnostics and "top-face-position" in diagnostics
        pages, statuses = _step_dimension_annotations(project, shape)
        assert pages == [] and f"旧修订 v{version}" in statuses["top-face-position"]
        historical = client.get(f"{url}/versions/{version}").json()
        pages, _ = _step_dimension_annotations(historical, original_shape)
        assert len(pages) == 1
        assert path.read_bytes() == step_bytes


def test_automatic_hollow_keeps_previous_added_feature_and_its_face_source(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_block(client)
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "rim-boss", "changes": [
                {"tool": "create_sketch", "arguments": {"sketch": {
                    "sketch_id": "boss-profile", "name": "顶边凸台", "plane": "XY", "origin": [0, 0, 20],
                    "entities": [{"entity_id": "circle", "type": "circle", "center": [0.5, 10], "radius": 0.4}],
                    "constraints": [{"kind": "fixed", "entity_ids": ["circle"]}],
                }}},
                {"tool": "create_feature", "arguments": {"feature": {
                    "feature_id": "boss", "name": "顶边凸台", "type": "extrude", "depends_on": ["block"],
                    "parameters": {"sketch_id": "boss-profile", "length": 5, "reverse": False},
                }}},
            ],
        })
        part, top = block_face(project)
        assert top["point_mm"][2] == pytest.approx(25)
        assert top["source_status"] == "unique"
        key = top["source_keys"][0]
        project = change(client, url, project, "add_drawing_annotation", {
            "annotation": face_annotation(project, part, top),
        })
        path, _ = saved_shape(client, project)
        original_bytes = path.read_bytes()
        project = change(client, url, project, "create_feature", {"feature": {
            "feature_id": "detail", "name": "自动顶面抽壳", "type": "hollow", "depends_on": ["block", "boss"],
            "parameters": {"target_feature_id": "block", "thickness": 1, "direction": "inward"},
        }})
        for thickness in (1, 2):
            if thickness == 2:
                project = change(client, url, project, "update_feature_parameters", {
                    "feature_id": "detail", "parameters": {"thickness": thickness},
                })
            _, shape = saved_shape(client, project)
            assert shape.BoundingBox().zmax == pytest.approx(25)
            assert shape.Volume() == pytest.approx(
                8000 - (20 - 2 * thickness) ** 2 * (20 - thickness) + math.pi * 0.8, rel=1e-7)
            floor_face(project, thickness)
            part, top = block_face(project)
            assert top["source_status"] == "unique" and top["source_keys"] == [key]
            annotation = project["drawing_annotations"][0]
            assert annotation["brep_source_key"] == key
            assert annotation["brep_design_version"] == project["current_version"]
            pages, _ = _step_dimension_annotations(project, shape)
            assert len(pages) == 1 and pages[0]["reference"]["point_mm"][2] == pytest.approx(25)
        assert path.read_bytes() == original_bytes
