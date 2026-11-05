"""Real loft caps keep downstream attachments across section edits and imports."""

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


def lofted_root(client, ruled):
    response = client.post("/api/v1/projects", json={"name": "来源放样", "template_id": "blank"})
    assert response.status_code == 200, response.text
    project = response.json()
    url = f"/api/v1/projects/{project['id']}"
    changes = [{"tool": "create_sketch", "arguments": {"sketch": {
        "sketch_id": section, "name": section, "plane": "XY", "origin": [0, 0, height],
        "entities": [{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": 4}],
        "constraints": [{"kind": "fixed", "entity_ids": ["circle"]}],
    }}} for section, height in (("bottom", 0), ("top", 20))]
    changes.append({"tool": "create_feature", "arguments": {"feature": {
        "feature_id": "block", "name": "放样根体", "type": "loft", "depends_on": [],
        "parameters": {"section_sketch_ids": ["bottom", "top"], "ruled": ruled, "operation": "add"},
    }}})
    return change(client, url, project, "apply_design_changes", {
        "idempotency_key": "loft-root", "changes": changes,
    }), url


def update_top_section(client, url, project, height, radius):
    sketch = next(item.copy() for item in project["sketches"] if item["sketch_id"] == "top")
    created_at = sketch["created_at"]
    sketch["origin"] = [0, 0, height]
    sketch["entities"] = [{**sketch["entities"][0], "radius": radius}]
    project = change(client, url, project, "update_sketch", {"sketch": sketch})
    assert next(item for item in project["sketches"] if item["sketch_id"] == "top")["created_at"] == created_at
    return project


def cap_consumer_changes(project, part, cap):
    return [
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
    ]


def assert_cap_hole(project, shape, height, top_radius, key):
    datum = project["part_definitions"][0]["datums"][0]
    assert datum["status"] == "valid"
    assert datum["pose"]["translation_mm"] == pytest.approx([0, 0, height], abs=1e-6)
    assert datum["topology_source"]["source_key"] == key
    assert datum["topology_source"]["design_version"] == project["current_version"]
    assert shape.BoundingBox().zmin == pytest.approx(0, abs=1e-6)
    assert shape.BoundingBox().zmax == pytest.approx(height, abs=1e-6)
    volume = math.pi * height * (4 ** 2 + 4 * top_radius + top_radius ** 2) / 3 - math.pi * 0.125
    assert shape.Volume() == pytest.approx(volume, rel=1e-6)
    holes = [face for face in shape.Faces() if face.geomType() == "CYLINDER"
             and face.BoundingBox().xlen == pytest.approx(1, abs=1e-6)]
    assert len(holes) == 1
    assert holes[0].BoundingBox().zmin == pytest.approx(height - 0.5, abs=1e-6)
    assert holes[0].BoundingBox().zmax == pytest.approx(height, abs=1e-6)
    annotation = project["drawing_annotations"][0]
    assert annotation["brep_source_key"] == key
    assert annotation["brep_design_version"] == project["current_version"]
    pages, statuses = _step_dimension_annotations(project, shape)
    assert len(pages) == 1 and "同版 STEP 唯一映射" in statuses["top-face-position"]
    assert pages[0]["reference"]["point_mm"][2] == pytest.approx(height, abs=1e-6)


@pytest.mark.parametrize("ruled", [False, True])
def test_loft_cap_datum_hole_and_drawing_follow_sections_and_json(tmp_path, ruled):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = lofted_root(client, ruled)
        part, cap = block_face(project)
        assert cap["source_status"] == "unique"
        assert len(cap["source_keys"]) == 1
        key = cap["source_keys"][0]
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "loft-consumers", "changes": cap_consumer_changes(project, part, cap),
        })
        path, original = saved_shape(client, project)
        original_bytes = path.read_bytes()
        version = project["current_version"]
        store = client.app.state.service.store
        original_id = project["id"]
        snapshot = store.load_raw(original_id, version)
        assert_cap_hole(project, original, 20, 4, key)

        project = update_top_section(client, url, project, 30, 4)
        _, shape = saved_shape(client, project)
        assert_cap_hole(project, shape, 30, 4, key)
        project = update_top_section(client, url, project, 30, 5)
        _, shape = saved_shape(client, project)
        assert_cap_hole(project, shape, 30, 5, key)
        imported = client.post("/api/v1/projects/imports/json", json=exported_document(client, project))
        assert imported.status_code == 200, imported.text
        project = imported.json()
        assert project["id"] != original_id and project["current_version"] == 1
        _, shape = saved_shape(client, project)
        assert_cap_hole(project, shape, 30, 5, key)
        project = update_top_section(client, f"/api/v1/projects/{project['id']}", project, 35, 6)
        _, shape = saved_shape(client, project)
        assert_cap_hole(project, shape, 35, 6, key)

        assert path.read_bytes() == original_bytes
        assert store.load_raw(original_id, version) == snapshot
        downloaded = client.get(f"{url}/export/step?version={version}")
        assert downloaded.status_code == 200 and downloaded.content == original_bytes
        historical = client.get(f"{url}/versions/{version}")
        assert historical.status_code == 200, historical.text
        assert_cap_hole(historical.json(), original, 20, 4, key)


@pytest.mark.parametrize("consumer", [False, True])
def test_replacing_loft_section_author_reports_missing_or_rolls_back_consumer(tmp_path, consumer):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = lofted_root(client, False)
        part, cap = block_face(project)
        key = cap["source_keys"][0]
        changes = cap_consumer_changes(project, part, cap) if consumer else [
            {"tool": "add_drawing_annotation", "arguments": {"annotation": face_annotation(project, part, cap)}}]
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "replace-section-consumers", "changes": changes,
        })
        path, original = saved_shape(client, project)
        original_bytes = path.read_bytes()
        annotation = project["drawing_annotations"][0].copy()
        store = client.app.state.service.store
        snapshot = store.load_raw(project["id"])
        versions = store.versions(project["id"])
        files = {item: sha256(item.read_bytes()).hexdigest() for item in store.artifacts.rglob("*") if item.is_file()}
        sketch = {field: value for field, value in next(
            item for item in project["sketches"] if item["sketch_id"] == "top").items()
                  if field not in ("created_at", "modified_at")}
        sketch["sketch_id"] = "new-top"
        response = client.post(f"{url}/tools", json={
            "tool": "apply_design_changes", "expected_version": project["current_version"], "arguments": {
                "idempotency_key": "replace-section-author", "changes": [
                    {"tool": "create_sketch", "arguments": {"sketch": sketch}},
                    {"tool": "update_feature_parameters", "arguments": {
                        "feature_id": "block", "parameters": {"section_sketch_ids": ["bottom", "new-top"]},
                    }},
                ],
            },
        })
        if consumer:
            assert response.status_code == 422 and response.json()["detail"]["code"] == "geometry_failure", response.text
            assert "missing" in response.text and "cap-hole" in response.text
            assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
            assert {item: sha256(item.read_bytes()).hexdigest() for item in store.artifacts.rglob("*") if item.is_file()} == files
        else:
            assert response.status_code == 200, response.text
            changed = response.json()["project"]
            _, shape = saved_shape(client, changed)
            assert shape.Volume() == pytest.approx(original.Volume(), rel=1e-7)
            assert not any(key in reference["source_keys"] for reference in changed["geometry"]["parts"][0]["topology_refs"])
            assert changed["drawing_annotations"][0] == annotation
            assert "missing" in " ".join(changed["geometry"]["diagnostics"])
            pages, statuses = _step_dimension_annotations(changed, shape)
            assert pages == [] and "旧修订" in statuses["top-face-position"]
        assert path.read_bytes() == original_bytes
        assert store.load_raw(project["id"], project["current_version"]) == snapshot
        historical = client.get(f"{url}/versions/{project['current_version']}")
        assert historical.status_code == 200, historical.text
        pages, statuses = _step_dimension_annotations(historical.json(), original)
        assert len(pages) == 1 and "同版 STEP 唯一映射" in statuses["top-face-position"]


@pytest.mark.parametrize("ruled", [False, True])
def test_replacing_unrelated_bottom_author_keeps_top_cap_consumers_valid(tmp_path, ruled):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = lofted_root(client, ruled)
        part, cap = block_face(project)
        key = cap["source_keys"][0]
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "unrelated-section-consumers", "changes": cap_consumer_changes(project, part, cap),
        })
        path, original = saved_shape(client, project)
        original_bytes = path.read_bytes()
        version = project["current_version"]
        snapshot = client.app.state.service.store.load_raw(project["id"], version)
        top_created_at = next(item for item in project["sketches"] if item["sketch_id"] == "top")["created_at"]
        sketch = {field: value for field, value in next(
            item for item in project["sketches"] if item["sketch_id"] == "bottom").items()
                  if field not in ("created_at", "modified_at")}
        sketch["sketch_id"] = "new-bottom"
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "replace-unrelated-bottom-author", "changes": [
                {"tool": "create_sketch", "arguments": {"sketch": sketch}},
                {"tool": "update_feature_parameters", "arguments": {
                    "feature_id": "block", "parameters": {"section_sketch_ids": ["new-bottom", "top"]},
                }},
            ],
        })
        assert project["current_version"] == version + 1
        assert next(item for item in project["sketches"] if item["sketch_id"] == "top")["created_at"] == top_created_at
        _, shape = saved_shape(client, project)
        assert_cap_hole(project, shape, 20, 4, key)
        _, cap = block_face(project)
        assert cap["source_status"] == "unique" and cap["source_keys"] == [key]
        assert cap["design_version"] == project["current_version"]
        assert path.read_bytes() == original_bytes
        assert client.app.state.service.store.load_raw(project["id"], version) == snapshot
