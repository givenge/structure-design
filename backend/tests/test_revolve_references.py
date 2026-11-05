"""Real revolved faces retain identity for datums, dependent cuts, and drawings."""

import math
from hashlib import sha256

import cadquery as cq
import pytest
from fastapi.testclient import TestClient
from OCP.gp import gp_Quaternion

from app.cad import build_geometry
from app.drawing import _step_dimension_annotations
from app.main import create_app
from auth_helpers import login
from test_json_topology_origin import exported_document
from test_sketch_features import rectangle
from test_topology_references import change, face_annotation, face_datum, saved_shape


def turning_profile(height=7):
    profile = rectangle("turn-profile", plane="XY", origin=[0, 0, 0], width=4, height=height)
    for entity in profile["entities"]:
        for endpoint in ("start", "end"):
            entity[endpoint][0] += 5
    return profile


def sleeve(client, angle=360):
    created = client.post("/api/v1/projects", json={"template_id": "blank"})
    assert created.status_code == 200, created.text
    project = created.json()
    url = f"/api/v1/projects/{project['id']}"
    project = change(client, url, project, "apply_design_changes", {
        "idempotency_key": "revolved-sleeve", "changes": [
            {"tool": "create_sketch", "arguments": {"sketch": turning_profile()}},
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": "block", "name": "旋转衬套", "type": "revolve",
                "parameters": {"sketch_id": "turn-profile", "angle_degrees": angle,
                               "axis": "y", "axis_position": 0},
                "depends_on": [],
            }}},
        ],
    })
    _, shape = saved_shape(client, project)
    assert shape.Volume() == pytest.approx(math.pi * 56 * 7 * angle / 360, rel=1e-7)
    return project, url


def planar_face(project, normal):
    part = project["geometry"]["parts"][0]
    matches = [reference for reference in part["topology_refs"]
               if reference["kind"] == "face" and reference["geometry_type"] == "PLANE"
               and math.dist(reference["normal"], normal) < 1e-6]
    assert len(matches) == 1
    face = matches[0]
    assert face["selectable"] and face["source_status"] == "unique"
    assert len(face["source_keys"]) == 1
    return part, face


def add_face_cut(client, url, project, part, face, *, ring=False):
    rotation = gp_Quaternion(cq.Vector(0, 0, 1).wrapped, cq.Vector(*face["normal"]).wrapped)
    arguments = face_datum(project, part, face, [rotation.X(), rotation.Y(), rotation.Z(), rotation.W()])
    if ring:
        # An annular face's center of mass lies in its bore; offset onto the middle of its wall.
        arguments["datum"]["pose"]["translation_mm"] = [7, face["point_mm"][1], 0]
    return change(client, url, project, "apply_design_changes", {
        "idempotency_key": "revolved-face-cut", "changes": [
            {"tool": "create_datum", "arguments": arguments},
            {"tool": "create_sketch", "arguments": {"sketch": {
                "sketch_id": "face-hole-profile", "name": "旋转面上的盲孔", "plane": "XY",
                "origin": [0, 0, 0], "datum_definition_id": "block", "datum_id": "tracked-plane",
                "entities": [{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": 0.5}],
                "constraints": [{"kind": "fixed", "entity_ids": ["circle"]}],
            }}},
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": "face-hole", "name": "旋转面来源盲孔", "type": "cut",
                "parameters": {"sketch_id": "face-hole-profile", "length": 2, "reverse": True},
                "depends_on": ["block"],
            }}},
        ],
    })


def assert_ring_hole(project, shape, height, source_key):
    datum = project["part_definitions"][0]["datums"][0]
    assert datum["status"] == "valid"
    assert datum["pose"]["translation_mm"] == pytest.approx([7, height, 0], abs=1e-6)
    source = datum["topology_source"]
    assert source["source_key"] == source_key
    assert source["design_version"] == project["current_version"]
    assert source["source_plane"]["normal"] == pytest.approx([0, 1, 0], abs=1e-6)
    assert source["source_plane"]["offset_mm"] == pytest.approx(height, abs=1e-6)
    report = next(item for item in project["geometry"]["sketch_reports"]
                  if item["sketch_id"] == "face-hole-profile")
    assert report["plane_frame"]["origin_mm"] == pytest.approx([7, height, 0], abs=1e-6)
    assert report["plane_frame"]["normal"] == pytest.approx([0, 1, 0], abs=1e-6)
    hole_faces = [face for face in shape.Faces() if face.geomType() == "CYLINDER"
                  and face.Area() == pytest.approx(2 * math.pi, abs=1e-6)]
    assert len(hole_faces) == 1
    bounds = hole_faces[0].BoundingBox()
    assert [bounds.xmin, bounds.ymin, bounds.zmin, bounds.xmax, bounds.ymax, bounds.zmax] == pytest.approx(
        [6.5, height - 2, -0.5, 7.5, height, 0.5], abs=1e-6)
    assert shape.Volume() == pytest.approx(math.pi * 56 * height - math.pi * 0.5, rel=1e-7)


def test_revolved_ring_face_and_dependent_hole_follow_profile_height_and_two_json_imports(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = sleeve(client)
        part, top = planar_face(project, [0, 1, 0])
        source_key = top["source_keys"][0]
        project = add_face_cut(client, url, project, part, top, ring=True)
        old_path, old_shape = saved_shape(client, project)
        assert_ring_hole(project, old_shape, 7, source_key)
        old_version = project["current_version"]
        old_step = old_path.read_bytes()
        store = client.app.state.service.store
        old_snapshot = store.load_raw(project["id"])

        project = change(client, url, project, "update_sketch", {"sketch": turning_profile(height=11)})
        _, shape = saved_shape(client, project)
        assert_ring_hole(project, shape, 11, source_key)
        assert old_path.read_bytes() == old_step
        assert store.load_raw(project["id"], old_version) == old_snapshot
        historical = client.get(f"{url}/versions/{old_version}").json()
        assert_ring_hole(historical, old_shape, 7, source_key)
        downloaded = client.get(f"{url}/export/step?version={old_version}")
        assert downloaded.status_code == 200 and downloaded.content == old_step

        original_snapshot = store.load_raw(project["id"])
        imported = project
        for _ in range(2):
            response = client.post("/api/v1/projects/imports/json", json=exported_document(client, imported))
            assert response.status_code == 200, response.text
            imported = response.json()
            assert imported["current_version"] == 1 and imported["id"] != project["id"]
            _, restored = saved_shape(client, imported)
            assert_ring_hole(imported, restored, 11, source_key)
            assert restored.cut(shape).Volume() == pytest.approx(0, abs=1e-6)
            assert shape.cut(restored).Volume() == pytest.approx(0, abs=1e-6)
        imported = change(client, f"/api/v1/projects/{imported['id']}", imported,
                          "update_sketch", {"sketch": turning_profile(height=13)})
        _, restored = saved_shape(client, imported)
        assert_ring_hole(imported, restored, 13, source_key)
        assert store.load_raw(project["id"]) == original_snapshot
        assert store.load_raw(project["id"], old_version) == old_snapshot
        assert old_path.read_bytes() == old_step


def test_closing_partial_revolution_rejects_disappeared_end_face_with_dependent_hole_atomically(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = sleeve(client, angle=120)
        part, end = planar_face(project, [-math.sin(math.radians(120)), 0, -math.cos(math.radians(120))])
        project = add_face_cut(client, url, project, part, end)
        old_path, old_shape = saved_shape(client, project)
        assert old_shape.Volume() == pytest.approx(math.pi * 56 * 7 / 3 - math.pi * 0.5, rel=1e-7)
        store = client.app.state.service.store
        old_snapshot = store.load_raw(project["id"])
        old_versions = store.versions(project["id"])
        old_directories = set(store.artifacts.iterdir())
        old_files = {path: sha256(path.read_bytes()).hexdigest()
                     for path in store.artifacts.rglob("*") if path.is_file()}
        old_step = old_path.read_bytes()

        response = client.post(f"{url}/tools", json={
            "tool": "update_feature_parameters", "expected_version": project["current_version"],
            "arguments": {"feature_id": "block", "parameters": {"angle_degrees": 360}},
        })
        assert response.status_code == 422, response.text
        detail = response.json()["detail"]
        assert detail["code"] == "geometry_failure"
        diagnostics = " ".join(detail["diagnostics"])
        for expected in ("missing", "tracked-plane", "face-hole-profile", "face-hole"):
            assert expected in diagnostics
        assert store.load_raw(project["id"]) == old_snapshot
        assert store.versions(project["id"]) == old_versions
        assert set(store.artifacts.iterdir()) == old_directories
        assert {path: sha256(path.read_bytes()).hexdigest()
                for path in store.artifacts.rglob("*") if path.is_file()} == old_files
        downloaded = client.get(f"{url}/export/step?version={project['current_version']}")
        assert downloaded.status_code == 200 and downloaded.content == old_step


def test_closing_partial_revolution_keeps_drawing_at_missing_end_faces_original_revision(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = sleeve(client, angle=120)
        part, end = planar_face(project, [-math.sin(math.radians(120)), 0, -math.cos(math.radians(120))])
        source_key = end["source_keys"][0]
        project = change(client, url, project, "add_drawing_annotation", {
            "annotation": face_annotation(project, part, end),
        })
        old_version = project["current_version"]
        old_annotation = project["drawing_annotations"][0].copy()
        assert old_annotation["brep_source_key"] == source_key
        old_path, old_shape = saved_shape(client, project)
        old_step = old_path.read_bytes()
        store = client.app.state.service.store
        old_snapshot = store.load_raw(project["id"])
        pages, statuses = _step_dimension_annotations(project, old_shape)
        assert len(pages) == 1 and "同版 STEP 唯一映射" in statuses["top-face-position"]

        project = change(client, url, project, "update_feature_parameters", {
            "feature_id": "block", "parameters": {"angle_degrees": 360},
        })
        _, shape = saved_shape(client, project)
        assert shape.Volume() == pytest.approx(math.pi * 56 * 7, rel=1e-7)
        assert project["drawing_annotations"][0] == old_annotation
        assert not any(source_key in reference["source_keys"] for reference in project["geometry"]["parts"][0]["topology_refs"])
        diagnostics = " ".join(project["geometry"]["diagnostics"])
        assert "missing" in diagnostics and "top-face-position" in diagnostics
        pages, statuses = _step_dimension_annotations(project, shape)
        assert pages == []
        assert f"旧修订 v{old_version}" in statuses["top-face-position"] and "需重新选择" in statuses["top-face-position"]
        assert store.load_raw(project["id"], old_version) == old_snapshot
        assert old_path.read_bytes() == old_step
        historical = client.get(f"{url}/versions/{old_version}").json()
        historical_pages, _ = _step_dimension_annotations(historical, old_shape)
        assert len(historical_pages) == 1
        downloaded = client.get(f"{url}/export/step?version={old_version}")
        assert downloaded.status_code == 200 and downloaded.content == old_step
