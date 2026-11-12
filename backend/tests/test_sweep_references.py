"""Real sweep consumers follow dimensions; disappearing caps never rebind."""

import math
from hashlib import sha256

import pytest
from fastapi.testclient import TestClient

from app.cad import build_geometry
from app.drawing import _step_dimension_annotations
from app.main import create_app
from auth_helpers import login
from test_json_topology_origin import exported_document
from test_sketch_features import block_face
from test_topology_references import change, face_annotation, face_datum, saved_shape


def swept_root(client):
    response = client.post("/api/v1/projects", json={"name": "来源扫掠", "template_id": "blank"})
    assert response.status_code == 200, response.text
    project = response.json()
    url = f"/api/v1/projects/{project['id']}"
    project = change(client, url, project, "apply_design_changes", {
        "idempotency_key": "sweep-root", "changes": [
            {"tool": "create_sketch", "arguments": {"sketch": {
                "sketch_id": "profile", "name": "截面", "plane": "XY", "origin": [0, 0, 0],
                "entities": [{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": 4}],
                "constraints": [{"kind": "fixed", "entity_ids": ["circle"]}],
            }}},
            {"tool": "create_sketch", "arguments": {"sketch": {
                "sketch_id": "path", "name": "路径", "plane": "XZ", "origin": [0, 0, 0],
                "entities": [{"entity_id": "rail", "type": "line", "start": [0, 0], "end": [0, 20]}],
                "constraints": [{"kind": "fixed", "entity_ids": ["rail"]}],
            }}},
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": "block", "name": "扫掠根体", "type": "sweep", "depends_on": [],
                "parameters": {"profile_sketch_id": "profile", "path_sketch_id": "path", "operation": "add"},
            }}},
        ],
    })
    return project, url


def update_path(client, url, project, height=30):
    sketch = next(item.copy() for item in project["sketches"] if item["sketch_id"] == "path")
    sketch.pop("created_at")
    sketch.pop("modified_at")
    sketch["entities"] = [{"entity_id": "rail", "type": "line", "start": [0, 0], "end": [0, height]}]
    return change(client, url, project, "update_sketch", {"sketch": sketch})


def assert_top_hole(project, shape, height, radius, key):
    datum = project["part_definitions"][0]["datums"][0]
    assert datum["status"] == "valid"
    assert datum["pose"]["translation_mm"] == pytest.approx([0, 0, height], abs=1e-6)
    assert datum["topology_source"]["source_key"] == key
    assert datum["topology_source"]["design_version"] == project["current_version"]
    assert shape.Volume() == pytest.approx(math.pi * radius ** 2 * height - math.pi * 0.125, rel=1e-7)
    holes = [face for face in shape.Faces() if face.geomType() == "CYLINDER"
             and face.BoundingBox().xlen == pytest.approx(1, abs=1e-6)]
    assert len(holes) == 1
    assert holes[0].BoundingBox().zmin == pytest.approx(height - 0.5, abs=1e-6)
    annotation = project["drawing_annotations"][0]
    assert annotation["brep_source_key"] == key
    assert annotation["brep_design_version"] == project["current_version"]
    pages, statuses = _step_dimension_annotations(project, shape)
    assert len(pages) == 1 and "同版 STEP 唯一映射" in statuses["top-face-position"]
    assert pages[0]["reference"]["point_mm"][2] == pytest.approx(height, abs=1e-6)


def test_sweep_cap_datum_hole_and_drawing_follow_path_profile_and_json(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = swept_root(client)
        part, cap = block_face(project)
        assert cap["source_status"] == "unique"
        key = cap["source_keys"][0]
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "sweep-consumers", "changes": [
                {"tool": "create_datum", "arguments": face_datum(project, part, cap)},
                {"tool": "add_drawing_annotation", "arguments": {"annotation": face_annotation(project, part, cap)}},
                {"tool": "create_sketch", "arguments": {"sketch": {
                    "sketch_id": "hole-profile", "name": "端面孔", "plane": "XY", "origin": [0, 0, 0],
                    "datum_definition_id": "block", "datum_id": "tracked-plane",
                    "entities": [{"entity_id": "hole", "type": "circle", "center": [0, 0], "radius": 0.5}],
                    "constraints": [{"kind": "fixed", "entity_ids": ["hole"]}],
                }}},
                {"tool": "create_feature", "arguments": {"feature": {
                    "feature_id": "cap-hole", "name": "端面盲孔", "type": "cut", "depends_on": ["block"],
                    "parameters": {"sketch_id": "hole-profile", "length": 0.5, "reverse": True},
                }}},
            ],
        })
        path, original = saved_shape(client, project)
        original_bytes = path.read_bytes()
        version = project["current_version"]
        store = client.app.state.service.store
        original_id = project["id"]
        snapshot = store.load_raw(project["id"])
        assert_top_hole(project, original, 20, 4, key)
        project = update_path(client, url, project)
        _, shape = saved_shape(client, project)
        assert_top_hole(project, shape, 30, 4, key)
        sketch = next(item.copy() for item in project["sketches"] if item["sketch_id"] == "profile")
        sketch["entities"][0] = {**sketch["entities"][0], "radius": 5}
        project = change(client, url, project, "update_sketch", {"sketch": sketch})
        _, shape = saved_shape(client, project)
        assert_top_hole(project, shape, 30, 5, key)
        imported = client.post("/api/v1/projects/imports/json", json=exported_document(client, project))
        assert imported.status_code == 200, imported.text
        project = imported.json()
        project = update_path(client, f"/api/v1/projects/{project['id']}", project, height=35)
        _, shape = saved_shape(client, project)
        assert_top_hole(project, shape, 35, 5, key)
        assert path.read_bytes() == original_bytes
        assert store.load_raw(original_id, version) == snapshot


@pytest.mark.parametrize("consumer", [False, True])
def test_closing_sweep_path_reports_missing_caps_or_rolls_back_the_consumer(tmp_path, consumer):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = swept_root(client)
        part, cap = block_face(project)
        key = cap["source_keys"][0]
        changes = [{"tool": "add_drawing_annotation", "arguments": {"annotation": face_annotation(project, part, cap)}}]
        if consumer:
            changes += [
                {"tool": "create_datum", "arguments": face_datum(project, part, cap)},
                {"tool": "create_sketch", "arguments": {"sketch": {
                    "sketch_id": "on-cap", "name": "端面草图", "plane": "XY", "origin": [0, 0, 0],
                    "datum_definition_id": "block", "datum_id": "tracked-plane",
                    "entities": [{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": 0.5}],
                    "constraints": [{"kind": "fixed", "entity_ids": ["circle"]}],
                }}},
                {"tool": "create_feature", "arguments": {"feature": {
                    "feature_id": "cap-hole", "name": "端面孔", "type": "cut", "depends_on": ["block"],
                    "parameters": {"sketch_id": "on-cap", "length": 0.5, "reverse": True},
                }}},
            ]
        project = change(client, url, project, "apply_design_changes", {"idempotency_key": "closing-consumers", "changes": changes})
        annotation = project["drawing_annotations"][0].copy()
        path, original = saved_shape(client, project)
        original_bytes = path.read_bytes()
        store = client.app.state.service.store
        snapshot = store.load_raw(project["id"])
        versions = store.versions(project["id"])
        files = {path: sha256(path.read_bytes()).hexdigest() for path in store.artifacts.rglob("*") if path.is_file()}
        sketch = next(item.copy() for item in project["sketches"] if item["sketch_id"] == "path")
        sketch["entities"] = [{"entity_id": "rail", "type": "circle", "center": [20, 0], "radius": 20}]
        response = client.post(f"{url}/tools", json={"tool": "update_sketch", "expected_version": project["current_version"],
                                                 "arguments": {"sketch": sketch}})
        if consumer:
            assert response.status_code == 422 and response.json()["detail"]["code"] == "geometry_failure", response.text
            assert "missing" in response.text and "cap-hole" in response.text
            assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
            assert {path: sha256(path.read_bytes()).hexdigest() for path in store.artifacts.rglob("*") if path.is_file()} == files
        else:
            assert response.status_code == 200, response.text
            changed = response.json()["project"]
            _, shape = saved_shape(client, changed)
            assert shape.Volume() == pytest.approx(math.pi * 4 ** 2 * 40 * math.pi, rel=1e-6)
            assert not any(key in ref["source_keys"] for ref in changed["geometry"]["parts"][0]["topology_refs"])
            assert changed["drawing_annotations"][0] == annotation
            pages, statuses = _step_dimension_annotations(changed, shape)
            assert pages == [] and "旧修订" in statuses["top-face-position"]
            assert "missing" in " ".join(changed["geometry"]["diagnostics"])
        assert path.read_bytes() == original_bytes
        historical = client.get(f"{url}/versions/{project['current_version']}").json()
        pages, _ = _step_dimension_annotations(historical, original)
        assert len(pages) == 1


@pytest.mark.parametrize("target", ["profile", "path"])
def test_solver_tolerance_welded_edges_preserve_material_and_supported_sources(tmp_path, target):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = swept_root(client)
        path, _ = saved_shape(client, project)
        original_bytes = path.read_bytes()
        sketch = next(item.copy() for item in project["sketches"] if item["sketch_id"] == target)
        if target == "profile":
            sketch["entities"] = [
                {"entity_id": "bottom", "type": "line", "start": [-2, -2], "end": [2, -2]},
                {"entity_id": "right", "type": "line", "start": [2 + 5e-7, -2], "end": [2, 2]},
                {"entity_id": "top", "type": "line", "start": [2, 2], "end": [-2, 2]},
                {"entity_id": "left", "type": "line", "start": [-2, 2], "end": [-2, -2]},
            ]
        else:
            sketch["entities"] = [
                {"entity_id": "first", "type": "line", "start": [0, 0], "end": [0, 10]},
                {"entity_id": "second", "type": "line", "start": [5e-7, 10], "end": [0, 20]},
            ]
        sketch["constraints"] = [{"kind": "fixed", "entity_ids": [item["entity_id"]]} for item in sketch["entities"]]
        changed = change(client, url, project, "update_sketch", {"sketch": sketch})
        _, shape = saved_shape(client, changed)
        area = 16 if target == "profile" else math.pi * 4 ** 2
        assert shape.Volume() == pytest.approx(area * 20, rel=1e-6)
        references = changed["geometry"]["parts"][0]["topology_refs"]
        if target == "profile":
            assert all(ref["source_status"] == "untracked" and ref["source_keys"] == [] for ref in references)
        else:
            assert len([ref for ref in references if ref["kind"] == "face" and ref["source_status"] == "unique"]) == 4
            assert len([ref for ref in references if ref["kind"] == "edge" and ref["source_status"] == "ambiguous"]) == 1
            assert all(ref["source_status"] == "untracked" and ref["source_keys"] == []
                       for ref in references if ref["kind"] == "vertex")
        assert path.read_bytes() == original_bytes
