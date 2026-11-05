"""Shared sketch boundaries keep only real surviving face authors through the public API."""

import math
import shutil
import subprocess

import pytest
from fastapi.testclient import TestClient

from app import topology
from app.cad import build_geometry
from app.drawing import _step_dimension_annotations
from app.main import create_app
from auth_helpers import login
from test_coincident_sketch_topology import shared_arc_sketch
from test_flange_references import assert_atomic_rejection
from test_json_topology_origin import exported_document
from test_sketch_features import rectangle
from test_topology_references import change, face_annotation, face_datum, saved_shape


def feature(project, feature_id="shared"):
    return next(item for item in project["features"] if item["feature_id"] == feature_id)


def source_reference(project, *role):
    profile = next(item for item in project["sketches"] if item["sketch_id"] == "profile")
    key = topology.source_key("prism", "shared", "profile",
                              [feature(project)["created_at"], profile["created_at"]], *role)
    matches = [(part, item) for part in project["geometry"]["parts"] for item in part["topology_refs"]
               if item["kind"] == "face" and key in item["source_keys"]]
    assert len(matches) == 1 and matches[0][1]["source_status"] == "unique"
    assert matches[0][1]["selectable"] and matches[0][1]["source_keys"] == [key]
    return matches[0]


@pytest.fixture
def shared_project(tmp_path):
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        response = client.post("/api/v1/projects", json={"template_id": "blank"})
        assert response.status_code == 200, response.text
        project = response.json()
        url = f"/api/v1/projects/{project['id']}"
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "shared-arc-body", "changes": [
                {"tool": "create_sketch", "arguments": {"sketch": shared_arc_sketch()}},
                {"tool": "create_feature", "arguments": {"feature": {
                    "feature_id": "shared", "name": "共享圆弧拉伸体", "type": "extrude", "depends_on": [],
                    "parameters": {"sketch_id": "profile", "length": 8, "reverse": False},
                }}},
            ],
        })
        saved_shape(client, project)
        yield client, url, project


def bind_cap_hole(client, url, project):
    part, cap = source_reference(project, "cap", "end")
    assert cap["geometry_type"] == "PLANE" and cap["normal"] == [0, 0, 1]
    datum = face_datum(project, part, cap)
    datum["definition_id"] = "shared"
    project = change(client, url, project, "apply_design_changes", {
        "idempotency_key": "shared-cap-consumers", "changes": [
            {"tool": "create_datum", "arguments": datum},
            {"tool": "add_drawing_annotation", "arguments": {"annotation": face_annotation(project, part, cap)}},
            {"tool": "create_sketch", "arguments": {"sketch": {
                "sketch_id": "datum-hole", "name": "来源顶面浅孔", "plane": "XY", "origin": [0, 0, 0],
                "datum_definition_id": "shared", "datum_id": "tracked-plane",
                "entities": [{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": 0.3}],
                "constraints": [{"kind": "fixed", "entity_ids": ["circle"]}],
            }}},
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": "shallow-hole", "name": "基准面浅孔", "type": "hole", "depends_on": ["shared"],
                "parameters": {"sketch_id": "datum-hole", "length": 0.5, "reverse": True},
            }}},
        ],
    })
    return project, cap["source_keys"][0], cap["point_mm"][:2]


def datum(project):
    return next(item for definition in project["part_definitions"] for item in definition["datums"]
                if item["datum_id"] == "tracked-plane")


def assert_cap_hole(client, project, key, local_xy):
    _, shape = saved_shape(client, project)
    height = feature(project)["parameters"]["length"]
    profile = next(item for item in project["sketches"] if item["sketch_id"] == "profile")
    radius = next(item for item in profile["entities"] if item["entity_id"] == "outer-b")["through"][1]
    assert shape.Volume() == pytest.approx((math.pi * radius ** 2 / 3 - 9 * math.sqrt(3) / 4) * height
                                          - math.pi * 0.3 ** 2 * 0.5, rel=1e-7)
    tracked = datum(project)
    assert tracked["status"] == "valid", tracked["invalid_reason"]
    assert tracked["pose"]["translation_mm"] == pytest.approx([*local_xy, height], abs=1e-6)
    assert tracked["topology_source"]["source_key"] == key
    assert tracked["topology_source"]["design_version"] == project["current_version"]
    report = next(item for item in project["geometry"]["sketch_reports"] if item["sketch_id"] == "datum-hole")
    assert report["plane_frame"]["origin_mm"] == pytest.approx([*local_xy, height], abs=1e-6)
    cylinders = [item for item in shape.Faces() if item.geomType() == "CYLINDER"
                 and abs(item._geomAdaptor().Cylinder().Radius() - 0.3) < 1e-6]
    assert len(cylinders) == 1
    assert cylinders[0].Center().toTuple() == pytest.approx([*local_xy, height - 0.25], abs=1e-6)
    assert cylinders[0].BoundingBox().zmin == pytest.approx(height - 0.5, abs=1e-6)
    assert cylinders[0].BoundingBox().zmax == pytest.approx(height, abs=1e-6)
    _, cap = source_reference(project, "cap", "end")
    annotation = project["drawing_annotations"][0]
    assert annotation["brep_source_key"] == key
    assert annotation["brep_design_version"] == project["current_version"]
    pages, statuses = _step_dimension_annotations(project, shape)
    assert len(pages) == 1 and pages[0]["reference"] == cap
    assert "同版 STEP 唯一映射" in statuses[annotation["annotation_id"]]
    return cap


def test_shared_cap_datum_real_hole_dimensions_json_and_http_pdf(shared_project, tmp_path):
    client, url, project = shared_project
    project, key, local_xy = bind_cap_hole(client, url, project)
    assert_cap_hole(client, project, key, local_xy)
    path, _ = saved_shape(client, project)
    old_bytes, version = path.read_bytes(), project["current_version"]
    store = client.app.state.service.store
    snapshot = store.load_raw(project["id"], version)
    project = change(client, url, project, "update_feature_parameters", {
        "feature_id": "shared", "parameters": {"length": 10},
    })
    assert_cap_hole(client, project, key, local_xy)
    project = change(client, url, project, "update_sketch", {"sketch": shared_arc_sketch(radius=6)})
    assert_cap_hole(client, project, key, local_xy)
    response = client.post("/api/v1/projects/imports/json", json=exported_document(client, project))
    assert response.status_code == 200, response.text
    imported = response.json()
    assert_cap_hole(client, imported, key, local_xy)
    imported_url = f"/api/v1/projects/{imported['id']}"
    imported = change(client, imported_url, imported, "update_feature_parameters", {
        "feature_id": "shared", "parameters": {"length": 12},
    })
    cap = assert_cap_hole(client, imported, key, local_xy)
    response = client.get(f"{imported_url}/export/pdf?version={imported['current_version']}")
    assert response.status_code == 200 and response.content.startswith(b"%PDF-"), response.text
    pdf_path = tmp_path / "shared-cap.pdf"
    pdf_path.write_bytes(response.content)
    pdftotext = shutil.which("pdftotext")
    assert pdftotext, "PDF position verification requires pdftotext"
    text = subprocess.run([pdftotext, "-layout", str(pdf_path), "-"],
                          check=True, capture_output=True, text=True, timeout=30).stdout
    annotation = imported["drawing_annotations"][0]
    assert "目标参考坐标" in text and annotation["brep_reference_id"] in text
    assert all(f"{axis} {value:.3f}" in text for axis, value in zip("XYZ", cap["point_mm"]))
    assert path.read_bytes() == old_bytes and store.load_raw(project["id"], version) == snapshot
    assert_cap_hole(client, client.get(f"{url}/versions/{version}").json(), key, local_xy)


def test_shared_chord_plane_follows_then_coplanar_merge_freezes_unused_sketch(shared_project):
    client, url, project = shared_project
    part, curved = source_reference(project, "entity", "outer-b", "side")
    arguments = face_datum(project, part, curved)
    arguments["definition_id"] = "shared"
    assert curved["geometry_type"] == "CYLINDER"
    assert_atomic_rejection(client, url, project, "create_datum", arguments, 422, "invalid_datum_reference")
    part, chord = source_reference(project, "entity", "chord-a", "side")
    assert chord["geometry_type"] == "PLANE" and chord["normal"] == [0, -1, 0]
    key = chord["source_keys"][0]
    arguments = face_datum(project, part, chord, [math.sqrt(0.5), 0, 0, math.sqrt(0.5)])
    arguments["definition_id"] = "shared"
    project = change(client, url, project, "apply_design_changes", {
        "idempotency_key": "shared-chord-consumers", "changes": [
            {"tool": "create_datum", "arguments": arguments},
            {"tool": "add_drawing_annotation", "arguments": {"annotation": face_annotation(project, part, chord)}},
            {"tool": "create_sketch", "arguments": {"sketch": {
                "sketch_id": "wall-profile", "name": "弦壁检查轮廓", "plane": "XY", "origin": [0, 0, 0],
                "datum_definition_id": "shared", "datum_id": "tracked-plane",
                "entities": [{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": 0.3}],
                "constraints": [{"kind": "fixed", "entity_ids": ["circle"]}],
            }}},
        ],
    })
    project = change(client, url, project, "update_feature_parameters", {
        "feature_id": "shared", "parameters": {"length": 10},
    })
    project = change(client, url, project, "update_sketch", {"sketch": shared_arc_sketch(radius=6)})
    _, shape = saved_shape(client, project)
    _, followed = source_reference(project, "entity", "chord-a", "side")
    assert followed["source_keys"] == [key] and followed["point_mm"][1] == pytest.approx(1.5)
    assert followed["area_mm2"] == pytest.approx(30 * math.sqrt(3), rel=1e-7)
    assert datum(project)["status"] == "valid"
    assert datum(project)["pose"]["translation_mm"] == pytest.approx(chord["point_mm"], abs=1e-6)
    pages, _ = _step_dimension_annotations(project, shape)
    assert len(pages) == 1 and pages[0]["reference"] == followed
    path, _ = saved_shape(client, project)
    old_bytes, version = path.read_bytes(), project["current_version"]
    store = client.app.state.service.store
    snapshot = store.load_raw(project["id"], version)
    annotation = project["drawing_annotations"][0].copy()
    report = next(item for item in project["geometry"]["sketch_reports"] if item["sketch_id"] == "wall-profile")
    frozen = report["plane_frame"]
    project = change(client, url, project, "apply_design_changes", {
        "idempotency_key": "merge-shared-chord", "changes": [
            {"tool": "create_sketch", "arguments": {"sketch": rectangle(
                "extension-profile", plane="XY", origin=[2.4, 1.5, 0], width=2, height=1)}},
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": "extension", "name": "共面弦壁延伸", "type": "extrude", "depends_on": ["shared"],
                "parameters": {"sketch_id": "extension-profile", "length": 10, "reverse": False},
            }}},
        ],
    })
    _, merged = saved_shape(client, project)
    matches = [item for part in project["geometry"]["parts"] for item in part["topology_refs"]
               if item["kind"] == "face" and key in item["source_keys"]]
    assert len(matches) == 1 and matches[0]["source_status"] == "ambiguous"
    assert datum(project)["status"] == "invalid" and "ambiguous" in datum(project)["invalid_reason"]
    assert project["drawing_annotations"][0] == annotation
    report = next(item for item in project["geometry"]["sketch_reports"] if item["sketch_id"] == "wall-profile")
    assert report["plane_frame"] == frozen
    pages, statuses = _step_dimension_annotations(project, merged)
    assert pages == [] and f"旧修订 v{version}" in statuses[annotation["annotation_id"]]
    sketch = next(item for item in project["sketches"] if item["sketch_id"] == "wall-profile")
    assert_atomic_rejection(client, url, project, "update_sketch", {"sketch": sketch}, 409, "invalid_sketch_datum")
    assert path.read_bytes() == old_bytes and store.load_raw(project["id"], version) == snapshot


def test_shared_cap_consumers_reject_split_overlap_and_same_id_author_recreation(shared_project):
    client, url, project = shared_project
    project, key, local_xy = bind_cap_hole(client, url, project)
    assert_cap_hole(client, project, key, local_xy)
    split = [
        {"tool": "create_sketch", "arguments": {"sketch": rectangle(
            "split-profile", plane="XY", origin=[-0.2, 1, 8], width=0.4, height=5)}},
        {"tool": "create_feature", "arguments": {"feature": {
            "feature_id": "split", "name": "分裂来源顶面", "type": "cut", "depends_on": ["shared"],
            "parameters": {"sketch_id": "split-profile", "length": 2, "reverse": True},
        }}},
    ]
    overlap = [{"tool": "create_feature", "arguments": {"feature": {
        "feature_id": "overlap", "name": "重合来源顶面", "type": "extrude", "depends_on": ["shared"],
        "parameters": {"sketch_id": "profile", "length": 8, "reverse": False},
    }}}]
    recreate = [
        {"tool": "delete_feature", "arguments": {"feature_id": "shallow-hole", "confirm": True}},
        {"tool": "delete_feature", "arguments": {"feature_id": "shared", "confirm": True}},
        {"tool": "delete_sketch", "arguments": {"sketch_id": "profile"}},
        {"tool": "create_sketch", "arguments": {"sketch": shared_arc_sketch()}},
        *[{"tool": "create_feature", "arguments": {"feature": {
            field: feature(project, fid)[field]
            for field in ("feature_id", "name", "type", "parameters", "depends_on")
        }}} for fid in ("shared", "shallow-hole")],
    ]
    for name, changes, reason in (("split", split, "ambiguous"), ("overlap", overlap, "ambiguous"),
                                  ("recreate", recreate, "missing")):
        response = assert_atomic_rejection(client, url, project, "apply_design_changes", {
            "idempotency_key": f"shared-source-{name}", "changes": changes,
        }, 422, "geometry_failure")
        assert reason in response.text and "datum-hole" in response.text
    assert_cap_hole(client, client.get(url).json(), key, local_xy)
