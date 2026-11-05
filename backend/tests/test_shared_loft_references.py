"""Public shared-loft sources drive real holes without geometric rebinding."""

import math
import shutil
import subprocess
from hashlib import sha256

import pytest
from fastapi.testclient import TestClient

from app import topology
from app.cad import build_geometry
from app.drawing import _step_dimension_annotations
from app.main import create_app
from auth_helpers import login
from test_coincident_sketch_references import feature
from test_coincident_sketch_topology import shared_arc_sketch
from test_flange_references import assert_atomic_rejection
from test_json_topology_origin import exported_document
from test_sketch_features import rectangle
from test_topology_references import change, face_annotation, face_datum, saved_shape


def section(section_id, height, radius=5):
    return {**shared_arc_sketch(radius), "sketch_id": section_id, "name": section_id,
            "plane": "XY", "origin": [0, 0, height]}


def shared_loft(client, count=2, ruled=False):
    response = client.post("/api/v1/projects", json={"template_id": "blank"})
    assert response.status_code == 200, response.text
    project = response.json()
    url = f"/api/v1/projects/{project['id']}"
    ids = [f"section{index}" for index in range(count)]
    project = change(client, url, project, "apply_design_changes", {
        "idempotency_key": "shared-loft-root", "changes": [
            *[{"tool": "create_sketch", "arguments": {"sketch": section(section_id, index * 8 / (count - 1))}}
              for index, section_id in enumerate(ids)],
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": "shared", "name": "共享圆弧放样体", "type": "loft", "depends_on": [],
                "parameters": {"section_sketch_ids": ids, "ruled": ruled, "operation": "add"},
            }}},
        ],
    })
    saved_shape(client, project)
    return project, url


def loft_reference(project, *role, section_id=None):
    root = feature(project)
    ids = root["parameters"]["section_sketch_ids"]
    sketches = {item["sketch_id"]: item for item in project["sketches"]}
    selected = [section_id] if section_id else ids
    generation = [root["created_at"], *[sketches[item]["created_at"] for item in selected]]
    key = topology.source_key("loft", "shared", section_id or ids, generation, *role)
    matches = [(part, item) for part in project["geometry"]["parts"] for item in part["topology_refs"]
               if item["kind"] == "face" and key in item["source_keys"]]
    assert len(matches) == 1 and matches[0][1]["source_status"] == "unique", (key, matches)
    assert matches[0][1]["selectable"] and matches[0][1]["source_keys"] == [key]
    return matches[0]


def cap_reference(project):
    return loft_reference(project, "cap", "end",
                          section_id=feature(project)["parameters"]["section_sketch_ids"][-1])


def bind_hole(client, url, project, part, face, name="cap", rotation=None):
    arguments = face_datum(project, part, face, rotation)
    arguments["definition_id"] = "shared"
    arguments["datum"]["datum_id"] = f"{name}-plane"
    annotation = face_annotation(project, part, face)
    annotation["annotation_id"] = f"{name}-position"
    project = change(client, url, project, "apply_design_changes", {
        "idempotency_key": f"shared-loft-{name}-consumers", "changes": [
            {"tool": "create_datum", "arguments": arguments},
            {"tool": "add_drawing_annotation", "arguments": {"annotation": annotation}},
            {"tool": "create_sketch", "arguments": {"sketch": {
                "sketch_id": f"{name}-profile", "name": "来源面浅孔", "plane": "XY", "origin": [0, 0, 0],
                "datum_definition_id": "shared", "datum_id": f"{name}-plane",
                "entities": [{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": 0.3}],
                "constraints": [{"kind": "fixed", "entity_ids": ["circle"]}],
            }}},
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": f"{name}-hole", "name": "来源面盲孔", "type": "hole", "depends_on": ["shared"],
                "parameters": {"sketch_id": f"{name}-profile", "length": 0.5, "reverse": True},
            }}},
        ],
    })
    return project, face["source_keys"][0], face["point_mm"]


def update_sections(client, url, project, height, radius):
    ids = feature(project)["parameters"]["section_sketch_ids"]
    identities = {item["sketch_id"]: item["created_at"] for item in project["sketches"] if item["sketch_id"] in ids}
    project = change(client, url, project, "apply_design_changes", {
        "idempotency_key": f"shared-loft-dimensions-{height}-{radius}", "changes": [
            {"tool": "update_sketch", "arguments": {"sketch": section(section_id, index * height / (len(ids) - 1), radius)}}
            for index, section_id in enumerate(ids)
        ],
    })
    assert {item["sketch_id"]: item["created_at"] for item in project["sketches"] if item["sketch_id"] in ids} == identities
    return project


def assert_holes(client, project, bindings):
    _, shape = saved_shape(client, project)
    ids = feature(project)["parameters"]["section_sketch_ids"]
    sketches = {item["sketch_id"]: item for item in project["sketches"]}
    height = sketches[ids[-1]]["origin"][2]
    radius = next(item for item in sketches[ids[-1]]["entities"] if item["entity_id"] == "outer-b")["through"][1]
    assert shape.BoundingBox().zmin == pytest.approx(0, abs=1e-6)
    assert shape.BoundingBox().zmax == pytest.approx(height, abs=1e-6)
    assert shape.Volume() == pytest.approx((math.pi * radius ** 2 / 3 - 9 * math.sqrt(3) / 4) * height
                                          - len(bindings) * math.pi * 0.3 ** 2 * 0.5, rel=1e-7)
    holes = [face for face in shape.Faces() if face.geomType() == "CYLINDER"
             and abs(face._geomAdaptor().Cylinder().Radius() - 0.3) < 1e-6]
    assert len(holes) == len(bindings)
    pages, statuses = _step_dimension_annotations(project, shape)
    for name, key, initial_point in bindings:
        normal = [0, 0, 1] if name == "cap" else [0, -1, 0]
        point = [*initial_point[:2], height] if name == "cap" else initial_point
        tracked = next(item for definition in project["part_definitions"] for item in definition["datums"]
                       if item["datum_id"] == f"{name}-plane")
        assert tracked["status"] == "valid", tracked["invalid_reason"]
        assert tracked["pose"]["translation_mm"] == pytest.approx(point, abs=1e-6)
        assert tracked["topology_source"]["source_key"] == key
        assert tracked["topology_source"]["design_version"] == project["current_version"]
        report = next(item for item in project["geometry"]["sketch_reports"] if item["sketch_id"] == f"{name}-profile")
        assert report["plane_frame"]["origin_mm"] == pytest.approx(point, abs=1e-6)
        assert report["plane_frame"]["normal"] == pytest.approx(normal, abs=1e-6)
        center = [value - 0.25 * direction for value, direction in zip(point, normal)]
        matches = [face for face in holes if face.Center().toTuple() == pytest.approx(center, abs=1e-6)]
        assert len(matches) == 1
        bounds = matches[0].BoundingBox()
        axis = "z" if name == "cap" else "y"
        assert getattr(bounds, f"{axis}min") == pytest.approx(height - 0.5 if name == "cap" else point[1], abs=1e-6)
        assert getattr(bounds, f"{axis}max") == pytest.approx(height if name == "cap" else point[1] + 0.5, abs=1e-6)
        annotation = next(item for item in project["drawing_annotations"] if item["annotation_id"] == f"{name}-position")
        assert annotation["brep_source_key"] == key and annotation["brep_design_version"] == project["current_version"]
        selected = [page for page in pages if key in page["reference"]["source_keys"]]
        assert len(selected) == 1 and selected[0]["reference"]["source_status"] == "unique", (name, statuses, pages)
        assert "同版 STEP 唯一映射" in statuses[f"{name}-position"]
    return shape


def assert_http_pdf(client, url, project, pdf_path):
    response = client.get(f"{url}/export/pdf?version={project['current_version']}")
    assert response.status_code == 200 and response.content.startswith(b"%PDF-"), response.text
    pdf_path.write_bytes(response.content)
    pdftotext = shutil.which("pdftotext")
    assert pdftotext, "PDF position verification requires pdftotext"
    text = subprocess.run([pdftotext, "-layout", str(pdf_path), "-"],
                          check=True, capture_output=True, text=True, timeout=30).stdout
    assert "目标参考坐标" in text
    for annotation in project["drawing_annotations"]:
        refs = [item for part in project["geometry"]["parts"] for item in part["topology_refs"]
                if item["reference_id"] == annotation["brep_reference_id"]]
        assert len(refs) == 1 and annotation["brep_reference_id"] in text
        assert all(f"{axis} {value:.3f}" in text for axis, value in zip("XYZ", refs[0]["point_mm"]))


@pytest.mark.parametrize("count,ruled", [(2, False), (2, True), (3, False), (3, True)])
def test_shared_loft_cap_hole_follows_sections_json_and_http_pdf(tmp_path, count, ruled):
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        project, url = shared_loft(client, count, ruled)
        part, cap = cap_reference(project)
        assert cap["geometry_type"] == "PLANE" and cap["normal"] == [0, 0, 1]
        project, key, point = bind_hole(client, url, project, part, cap)
        bindings = [("cap", key, point)]
        assert_holes(client, project, bindings)
        path, _ = saved_shape(client, project)
        original_id, version = project["id"], project["current_version"]
        step_bytes = path.read_bytes()
        digest = sha256(step_bytes).hexdigest()
        store = client.app.state.service.store
        snapshot = store.load_raw(original_id, version)
        project = update_sections(client, url, project, 10, 5)
        assert_holes(client, project, bindings)
        project = update_sections(client, url, project, 10, 6)
        assert_holes(client, project, bindings)
        response = client.post("/api/v1/projects/imports/json", json=exported_document(client, project))
        assert response.status_code == 200, response.text
        imported = response.json()
        assert imported["id"] != original_id and imported["current_version"] == 1
        assert_holes(client, imported, bindings)
        imported_url = f"/api/v1/projects/{imported['id']}"
        imported = update_sections(client, imported_url, imported, 12, 6)
        assert_holes(client, imported, bindings)
        assert_http_pdf(client, imported_url, imported, tmp_path / "shared-loft.pdf")
        assert sha256(path.read_bytes()).hexdigest() == digest and store.load_raw(original_id, version) == snapshot
        downloaded = client.get(f"{url}/export/step?version={version}")
        assert downloaded.status_code == 200 and downloaded.content == step_bytes
        historical = client.get(f"{url}/versions/{version}")
        assert historical.status_code == 200, historical.text
        assert_holes(client, historical.json(), bindings)


def test_shared_loft_chord_hole_and_source_loss_keep_artifacts_atomic(tmp_path):
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        project, url = shared_loft(client)
        ids = feature(project)["parameters"]["section_sketch_ids"]
        part, curved = loft_reference(project, "generated", "Face", [[item, "outer-b"] for item in ids])
        assert curved["geometry_type"] != "PLANE"
        arguments = face_datum(project, part, curved)
        arguments["definition_id"] = "shared"
        assert_atomic_rejection(client, url, project, "create_datum", arguments, 422, "invalid_datum_reference")
        part, chord = loft_reference(project, "generated", "Face", [[item, "chord-a"] for item in ids])
        assert chord["geometry_type"] == "PLANE" and chord["normal"] == [0, -1, 0]
        project, chord_key, chord_point = bind_hole(client, url, project, part, chord, "chord",
                                                  [math.sqrt(0.5), 0, 0, math.sqrt(0.5)])
        part, cap = cap_reference(project)
        project, cap_key, cap_point = bind_hole(client, url, project, part, cap)
        bindings = [("cap", cap_key, cap_point), ("chord", chord_key, chord_point)]
        assert_holes(client, project, bindings)
        path, _ = saved_shape(client, project)
        original_id, version = project["id"], project["current_version"]
        digest = sha256(path.read_bytes()).hexdigest()
        store = client.app.state.service.store
        snapshot = store.load_raw(original_id, version)
        project = update_sections(client, url, project, 10, 6)
        assert_holes(client, project, bindings)
        _, followed = loft_reference(project, "generated", "Face", [[item, "chord-a"] for item in ids])
        assert followed["area_mm2"] == pytest.approx(30 * math.sqrt(3) - math.pi * 0.3 ** 2, rel=1e-7)
        response = client.post("/api/v1/projects/imports/json", json=exported_document(client, project))
        assert response.status_code == 200, response.text
        imported = response.json()
        assert_holes(client, imported, bindings)
        imported_url = f"/api/v1/projects/{imported['id']}"
        assert_http_pdf(client, imported_url, imported, tmp_path / "shared-loft-chord.pdf")
        split = [
            {"tool": "create_sketch", "arguments": {"sketch": rectangle(
                "split-profile", plane="XY", origin=[-0.2, 1, 10], width=0.4, height=6)}},
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": "split", "name": "分裂放样端面", "type": "cut", "depends_on": ["shared"],
                "parameters": {"sketch_id": "split-profile", "length": 2, "reverse": True},
            }}},
        ]
        overlap = [{"tool": "create_feature", "arguments": {"feature": {
            "feature_id": "overlap", "name": "重合放样体", "type": "loft", "depends_on": ["shared"],
            "parameters": feature(imported)["parameters"],
        }}}]
        merge = [
            {"tool": "create_sketch", "arguments": {"sketch": rectangle(
                "extension-profile", plane="XY", origin=[2, 1.5, 0], width=2, height=1)}},
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": "extension", "name": "合并放样外壁", "type": "extrude", "depends_on": ["shared"],
                "parameters": {"sketch_id": "extension-profile", "length": 10, "reverse": False},
            }}},
        ]
        replacement = section(ids[-1], 10, 6)
        replacement["entities"] = [{**item, "entity_id": "replacement-chord"} if item["entity_id"] == "chord-a" else item
                                   for item in replacement["entities"]]
        replacement["constraints"] = [{"kind": "fixed", "entity_ids": [item["entity_id"]]} for item in replacement["entities"]]
        recreate = [
            *[{"tool": "delete_feature", "arguments": {"feature_id": fid, "confirm": True}}
              for fid in ("cap-hole", "chord-hole", "shared")],
            {"tool": "delete_sketch", "arguments": {"sketch_id": ids[-1]}},
            {"tool": "create_sketch", "arguments": {"sketch": section(ids[-1], 10, 6)}},
            *[{"tool": "create_feature", "arguments": {"feature": {
                field: feature(imported, fid)[field]
                for field in ("feature_id", "name", "type", "parameters", "depends_on")
            }}} for fid in ("shared", "chord-hole", "cap-hole")],
        ]
        cases = (("split", split, "ambiguous"), ("overlap", overlap, "ambiguous"),
                 ("merge", merge, "ambiguous"), ("recreate", recreate, "missing"))
        for name, changes, reason in cases:
            response = assert_atomic_rejection(client, imported_url, imported, "apply_design_changes", {
                "idempotency_key": f"shared-loft-{name}", "changes": changes,
            }, 422, "geometry_failure")
            assert reason in response.text and any(f"{name}-profile" in response.text for name in ("cap", "chord"))
        response = assert_atomic_rejection(client, imported_url, imported, "update_sketch", {"sketch": replacement},
                                          422, "geometry_failure")
        assert "missing" in response.text and "chord-profile" in response.text
        assert_holes(client, client.get(imported_url).json(), bindings)
        assert sha256(path.read_bytes()).hexdigest() == digest and store.load_raw(original_id, version) == snapshot
        historical = client.get(f"{url}/versions/{version}")
        assert historical.status_code == 200, historical.text
        assert_holes(client, historical.json(), bindings)
