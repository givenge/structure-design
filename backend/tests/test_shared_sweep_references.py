"""Real shared-profile sweep sources drive consumers without geometric rebinding."""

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
from test_coincident_sketch_references import datum, feature
from test_coincident_sketch_topology import shared_arc_sketch
from test_flange_references import assert_atomic_rejection
from test_json_topology_origin import exported_document
from test_shared_wire_feature_topology import sweep_path
from test_sketch_features import rectangle
from test_topology_references import change, face_annotation, face_datum, saved_shape


def sweep_reference(project, *role):
    generation = [feature(project)["created_at"], *[
        next(item["created_at"] for item in project["sketches"] if item["sketch_id"] == sketch_id)
        for sketch_id in ("profile", "path")
    ]]
    key = topology.source_key("sweep", "shared", "profile", "path", generation, *role)
    matches = [(part, item) for part in project["geometry"]["parts"] for item in part["topology_refs"]
               if item["kind"] == "face" and key in item["source_keys"]]
    assert len(matches) == 1 and matches[0][1]["source_status"] == "unique"
    assert matches[0][1]["selectable"] and matches[0][1]["source_keys"] == [key]
    return matches[0]


@pytest.fixture
def shared_sweep(tmp_path):
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        response = client.post("/api/v1/projects", json={"template_id": "blank"})
        assert response.status_code == 200, response.text
        project = response.json()
        url = f"/api/v1/projects/{project['id']}"
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "shared-sweep-root", "changes": [
                {"tool": "create_sketch", "arguments": {"sketch": shared_arc_sketch()}},
                {"tool": "create_sketch", "arguments": {"sketch": sweep_path()}},
                {"tool": "create_feature", "arguments": {"feature": {
                    "feature_id": "shared", "name": "共享圆弧扫掠体", "type": "sweep", "depends_on": [],
                    "parameters": {"profile_sketch_id": "profile", "path_sketch_id": "path", "operation": "add"},
                }}},
            ],
        })
        saved_shape(client, project)
        yield client, url, project


def bind_sweep_hole(client, url, project):
    part, cap = sweep_reference(project, "cap", "end")
    assert cap["geometry_type"] == "PLANE" and cap["normal"] == [0, 0, 1]
    arguments = face_datum(project, part, cap)
    arguments["definition_id"] = "shared"
    project = change(client, url, project, "apply_design_changes", {
        "idempotency_key": "shared-sweep-cap-consumers", "changes": [
            {"tool": "create_datum", "arguments": arguments},
            {"tool": "add_drawing_annotation", "arguments": {"annotation": face_annotation(project, part, cap)}},
            {"tool": "create_sketch", "arguments": {"sketch": {
                "sketch_id": "sweep-hole", "name": "扫掠端面浅孔", "plane": "XY", "origin": [0, 0, 0],
                "datum_definition_id": "shared", "datum_id": "tracked-plane",
                "entities": [{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": 0.3}],
                "constraints": [{"kind": "fixed", "entity_ids": ["circle"]}],
            }}},
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": "cap-hole", "name": "来源端面孔", "type": "hole", "depends_on": ["shared"],
                "parameters": {"sketch_id": "sweep-hole", "length": 0.5, "reverse": True},
            }}},
        ],
    })
    return project, cap["source_keys"][0], cap["point_mm"][:2]


def assert_sweep_hole(client, project, key, local_xy):
    _, shape = saved_shape(client, project)
    sketches = {item["sketch_id"]: item for item in project["sketches"]}
    height = sketches["path"]["entities"][0]["end"][1]
    radius = next(item for item in sketches["profile"]["entities"] if item["entity_id"] == "outer-b")["through"][1]
    assert shape.Volume() == pytest.approx((math.pi * radius ** 2 / 3 - 9 * math.sqrt(3) / 4) * height
                                          - math.pi * 0.3 ** 2 * 0.5, rel=1e-7)
    tracked = datum(project)
    assert tracked["status"] == "valid", tracked["invalid_reason"]
    assert tracked["pose"]["translation_mm"] == pytest.approx([*local_xy, height], abs=1e-6)
    assert tracked["topology_source"]["source_key"] == key
    assert tracked["topology_source"]["design_version"] == project["current_version"]
    report = next(item for item in project["geometry"]["sketch_reports"] if item["sketch_id"] == "sweep-hole")
    assert report["plane_frame"]["origin_mm"] == pytest.approx([*local_xy, height], abs=1e-6)
    assert report["plane_frame"]["normal"] == [0, 0, 1]
    holes = [item for item in shape.Faces() if item.geomType() == "CYLINDER"
             and abs(item._geomAdaptor().Cylinder().Radius() - 0.3) < 1e-6]
    assert len(holes) == 1
    assert holes[0].Center().toTuple() == pytest.approx([*local_xy, height - 0.25], abs=1e-6)
    assert holes[0].BoundingBox().zmin == pytest.approx(height - 0.5, abs=1e-6)
    assert holes[0].BoundingBox().zmax == pytest.approx(height, abs=1e-6)
    _, cap = sweep_reference(project, "cap", "end")
    annotation = next(item for item in project["drawing_annotations"] if item["annotation_id"] == "top-face-position")
    assert annotation["brep_source_key"] == key and annotation["brep_design_version"] == project["current_version"]
    pages, statuses = _step_dimension_annotations(project, shape)
    assert len([page for page in pages if page["reference"] == cap]) == 1
    assert "同版 STEP 唯一映射" in statuses[annotation["annotation_id"]]
    return cap


def test_shared_sweep_hole_follows_path_profile_json_and_http_pdf(shared_sweep, tmp_path):
    client, url, project = shared_sweep
    project, key, local_xy = bind_sweep_hole(client, url, project)
    assert_sweep_hole(client, project, key, local_xy)
    path, _ = saved_shape(client, project)
    old_bytes, version = path.read_bytes(), project["current_version"]
    store = client.app.state.service.store
    snapshot = store.load_raw(project["id"], version)
    project = change(client, url, project, "update_sketch", {"sketch": sweep_path(length=10)})
    assert_sweep_hole(client, project, key, local_xy)
    project = change(client, url, project, "update_sketch", {"sketch": shared_arc_sketch(radius=6)})
    assert_sweep_hole(client, project, key, local_xy)
    response = client.post("/api/v1/projects/imports/json", json=exported_document(client, project))
    assert response.status_code == 200, response.text
    imported = response.json()
    assert_sweep_hole(client, imported, key, local_xy)
    imported_url = f"/api/v1/projects/{imported['id']}"
    imported = change(client, imported_url, imported, "update_sketch", {"sketch": sweep_path(length=12)})
    cap = assert_sweep_hole(client, imported, key, local_xy)
    response = client.get(f"{imported_url}/export/pdf?version={imported['current_version']}")
    assert response.status_code == 200 and response.content.startswith(b"%PDF-"), response.text
    pdf_path = tmp_path / "shared-sweep.pdf"
    pdf_path.write_bytes(response.content)
    pdftotext = shutil.which("pdftotext")
    assert pdftotext, "PDF position verification requires pdftotext"
    text = subprocess.run([pdftotext, "-layout", str(pdf_path), "-"],
                          check=True, capture_output=True, text=True, timeout=30).stdout
    assert "目标参考坐标" in text and imported["drawing_annotations"][0]["brep_reference_id"] in text
    assert all(f"{axis} {value:.3f}" in text for axis, value in zip("XYZ", cap["point_mm"]))
    assert path.read_bytes() == old_bytes and store.load_raw(project["id"], version) == snapshot
    assert_sweep_hole(client, client.get(f"{url}/versions/{version}").json(), key, local_xy)


def test_shared_sweep_chord_curve_boundary_and_cap_source_loss_are_atomic(shared_sweep):
    client, url, project = shared_sweep
    part, curved = sweep_reference(project, "entity", "outer-b", "path", "trajectory", "side")
    assert curved["geometry_type"] == "CYLINDER"
    arguments = face_datum(project, part, curved)
    arguments["definition_id"] = "shared"
    assert_atomic_rejection(client, url, project, "create_datum", arguments, 422, "invalid_datum_reference")
    part, chord = sweep_reference(project, "entity", "chord-a", "path", "trajectory", "side")
    assert chord["geometry_type"] == "PLANE" and chord["normal"] == [0, -1, 0]
    chord_key = chord["source_keys"][0]
    arguments = face_datum(project, part, chord, [math.sqrt(0.5), 0, 0, math.sqrt(0.5)])
    arguments["definition_id"] = "shared"
    arguments["datum"]["datum_id"] = "chord-plane"
    annotation = face_annotation(project, part, chord)
    annotation["annotation_id"] = "chord-position"
    project = change(client, url, project, "apply_design_changes", {
        "idempotency_key": "sweep-chord-plane", "changes": [
            {"tool": "create_datum", "arguments": arguments},
            {"tool": "add_drawing_annotation", "arguments": {"annotation": annotation}},
        ],
    })
    project, key, local_xy = bind_sweep_hole(client, url, project)
    project = change(client, url, project, "update_sketch", {"sketch": sweep_path(length=10)})
    assert_sweep_hole(client, project, key, local_xy)
    _, followed = sweep_reference(project, "entity", "chord-a", "path", "trajectory", "side")
    assert followed["source_keys"] == [chord_key] and followed["area_mm2"] == pytest.approx(30 * math.sqrt(3), rel=1e-7)
    tracked = next(item for definition in project["part_definitions"] for item in definition["datums"]
                   if item["datum_id"] == "chord-plane")
    assert tracked["status"] == "valid" and tracked["topology_source"]["source_key"] == chord_key
    assert tracked["pose"]["translation_mm"] == pytest.approx(chord["point_mm"], abs=1e-6)
    _, shape = saved_shape(client, project)
    pages, statuses = _step_dimension_annotations(project, shape)
    assert len([page for page in pages if page["reference"] == followed]) == 1
    assert "同版 STEP 唯一映射" in statuses["chord-position"]
    split = [
        {"tool": "create_sketch", "arguments": {"sketch": rectangle(
            "split-profile", plane="XY", origin=[-0.2, 1, 10], width=0.4, height=5)}},
        {"tool": "create_feature", "arguments": {"feature": {
            "feature_id": "split", "name": "分裂扫掠端面", "type": "cut", "depends_on": ["shared"],
            "parameters": {"sketch_id": "split-profile", "length": 2, "reverse": True},
        }}},
    ]
    overlap = [{"tool": "create_feature", "arguments": {"feature": {
        "feature_id": "overlap", "name": "重合扫掠体", "type": "sweep", "depends_on": ["shared"],
        "parameters": {"profile_sketch_id": "profile", "path_sketch_id": "path", "operation": "add"},
    }}}]
    recreate = [
        {"tool": "delete_feature", "arguments": {"feature_id": "cap-hole", "confirm": True}},
        {"tool": "delete_feature", "arguments": {"feature_id": "shared", "confirm": True}},
        {"tool": "delete_sketch", "arguments": {"sketch_id": "path"}},
        {"tool": "create_sketch", "arguments": {"sketch": sweep_path(length=10)}},
        *[{"tool": "create_feature", "arguments": {"feature": {
            field: feature(project, fid)[field]
            for field in ("feature_id", "name", "type", "parameters", "depends_on")
        }}} for fid in ("shared", "cap-hole")],
    ]
    for name, changes, reason in (("split", split, "ambiguous"), ("overlap", overlap, "ambiguous"),
                                  ("recreate", recreate, "missing")):
        response = assert_atomic_rejection(client, url, project, "apply_design_changes", {
            "idempotency_key": f"shared-sweep-{name}", "changes": changes,
        }, 422, "geometry_failure")
        assert reason in response.text and "sweep-hole" in response.text
    assert_sweep_hole(client, client.get(url).json(), key, local_xy)
