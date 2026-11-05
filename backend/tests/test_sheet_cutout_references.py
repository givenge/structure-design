from hashlib import sha256
import math
import shutil
import subprocess

import cadquery as cq
import pytest
from fastapi.testclient import TestClient

from app import topology
from app.cad import build_geometry
from app.drawing import _step_dimension_annotations
from app.main import create_app
from auth_helpers import login
from test_flange_references import assert_atomic_rejection
from test_json_topology_origin import exported_document
from test_step_import import _upload
from test_template_references import template_root
from test_topology_references import change, face_annotation, face_datum, saved_shape


def feature(project, fid):
    return next(item for item in project["features"] if item["feature_id"] == fid)


def cutout_project(client, shape="slot", targeted=False, tmp_path=None):
    if targeted:
        source_path = tmp_path / "source.step"
        cq.exporters.export(cq.Solid.makeBox(40, 30, 2), str(source_path))
        source = source_path.read_bytes()
        response = _upload(client, source, "source.step")
        assert response.status_code == 200, response.text
        project = response.json()
        assert project["step_imports"][0]["sha256"] == sha256(source).hexdigest()
        url = f"/api/v1/projects/{project['id']}"
        target = next(item["definition_id"] for item in project["part_definitions"] if item["source_has_geometry"])
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "actual-sheet-blank", "changes": [
                {"tool": "update_part_manufacturing", "arguments": {
                    "definition_id": target, "material_id": "sheet_metal-spcc",
                }},
                {"tool": "create_feature", "arguments": {"feature": {
                    "feature_id": "sheet_blank", "name": "实际替代板", "type": "sheet_blank",
                    "depends_on": [], "target_definition_id": target,
                    "parameters": {"length": 40, "width": 30, "thickness": 2},
                }}},
            ],
        })
    else:
        project, url = template_root(client, "sheet_blank")
        target = None
    project = change(client, url, project, "create_feature", {"feature": {
        "feature_id": "cutout", "name": "板体切孔", "type": "sheet_cutout", "depends_on": ["sheet_blank"],
        "target_definition_id": target,
        "parameters": {"shape": shape, "x": 8, "y": 8, "length": 12 if shape == "slot" else 6,
                       "width": 8 if shape == "slot" else 6, "corner_radius": 1 if shape == "slot" else 0,
                       "min_edge_distance": 2},
    }})
    return project, url


def cutout_key(project, kind, role, cutout_id="cutout", blank_id="sheet_blank"):
    scope = [[feature(project, fid)[field] for field in ("feature_id", "type", "created_at")]
             for fid in (cutout_id, blank_id)]
    scope.append(feature(project, cutout_id)["parameters"]["shape"])
    return topology.source_key("template", scope, kind, role)


def cutout_reference(project, kind="face", role="Front", cutout_id="cutout", blank_id="sheet_blank"):
    key = cutout_key(project, kind, role, cutout_id, blank_id)
    matches = [(part, item) for part in project["geometry"]["parts"] for item in part["topology_refs"]
               if item["kind"] == kind and key in item["source_keys"]]
    assert len(matches) == 1 and matches[0][1]["source_status"] == "unique"
    return matches[0]


def test_sheet_slot_front_source_is_proven_on_real_step(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, _ = cutout_project(client)
        _, shape = saved_shape(client, project)
        walls = [face for face in shape.Faces() if face.geomType() == "PLANE"
                 and abs(face.Center().y - 8) < 1e-6 and face.normalAt().y > 0.99]
        assert len(walls) == 1 and walls[0].Center().toTuple() == pytest.approx([14, 8, 1])
        _, reference = cutout_reference(project)
        assert reference["point_mm"] == pytest.approx(walls[0].Center().toTuple(), abs=1e-6)


def bind_slot(client, project, url, role="Front"):
    part, wall = cutout_reference(project, role=role)
    rotation = [-math.sqrt(.5), 0, 0, math.sqrt(.5)] if role == "Front" else [0, -math.sqrt(.5), 0, math.sqrt(.5)]
    arguments = face_datum(project, part, wall, rotation)
    arguments["definition_id"] = next(item["definition_id"] for item in project["instances"]
                                       if item["instance_id"] == part["part_id"])
    project = change(client, url, project, "apply_design_changes", {
        "idempotency_key": "slot-wall-attachments", "changes": [
            {"tool": "create_datum", "arguments": arguments},
            {"tool": "add_drawing_annotation", "arguments": {"annotation": face_annotation(project, part, wall)}},
            {"tool": "create_sketch", "arguments": {"sketch": {
                "sketch_id": "wall-profile", "name": "槽壁附着草图", "plane": "XY", "origin": [0, 0, 0],
                "datum_definition_id": arguments["definition_id"], "datum_id": "tracked-plane",
                "entities": [{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": .3}],
                "constraints": [{"kind": "fixed", "entity_ids": ["circle"]}],
            }}},
        ],
    })
    return project, wall["source_keys"][0], list(arguments["datum"]["pose"]["translation_mm"])


def slot_datum(project):
    return next(datum for definition in project["part_definitions"] for datum in definition["datums"]
                if datum["datum_id"] == "tracked-plane")


def assert_slot(client, project, key, original_pose, role="Front"):
    _, shape = saved_shape(client, project)
    p = feature(project, "cutout")["parameters"]
    thickness = feature(project, "sheet_blank")["parameters"]["thickness"]
    _, wall = cutout_reference(project, role=role)
    center = ([p["x"] + p["length"] / 2, p["y"], thickness / 2] if role == "Front" else
              [p["x"] + p["length"], p["y"] + p["width"] / 2, thickness / 2])
    actual = [face for face in shape.Faces() if face.geomType() == "PLANE"
              and face.Center().toTuple() == pytest.approx(center, abs=1e-6)]
    assert len(actual) == 1 and wall["point_mm"] == pytest.approx(center, abs=1e-6)
    assert actual[0].Area() == pytest.approx(
        (p["length"] if role == "Front" else p["width"]) * thickness - 2 * p["corner_radius"] * thickness,
        abs=1e-6)
    pose = list(original_pose)
    pose[1 if role == "Front" else 0] = p["y"] if role == "Front" else p["x"] + p["length"]
    datum = slot_datum(project)
    assert datum["status"] == "valid" and datum["pose"]["translation_mm"] == pytest.approx(pose, abs=1e-6)
    assert datum["topology_source"]["source_key"] == key and wall["source_keys"] == [key]
    assert datum["topology_source"]["design_version"] == project["current_version"]
    frame = project["geometry"]["sketch_reports"][0]["plane_frame"]
    assert frame["origin_mm"] == pytest.approx(pose, abs=1e-6)
    assert frame["normal"] == pytest.approx(wall["normal"], abs=1e-6)
    annotation = project["drawing_annotations"][0]
    assert annotation["brep_source_key"] == key and annotation["brep_design_version"] == project["current_version"]
    pages, statuses = _step_dimension_annotations(project, shape)
    assert len(pages) == 1 and pages[0]["reference"] == wall
    assert "同版 STEP 唯一映射" in statuses["top-face-position"]
    if feature(project, "cutout")["target_definition_id"]:
        source = project["step_imports"][0]
        directory = client.app.state.service.store.artifact_dir(project["id"], project["current_version"])
        assert sha256((directory / source["file_name"]).read_bytes()).hexdigest() == source["sha256"]
    return wall


@pytest.mark.parametrize("targeted", [False, True])
@pytest.mark.parametrize("role", ["Front", "Right"])
def test_slot_datum_sketch_drawing_follow_dimensions_thickness_and_json(tmp_path, targeted, role):
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        project, url = cutout_project(client, targeted=targeted, tmp_path=tmp_path)
        project, key, pose = bind_slot(client, project, url, role)
        assert_slot(client, project, key, pose, role)
        path, _ = saved_shape(client, project)
        old_bytes, version = path.read_bytes(), project["current_version"]
        store = client.app.state.service.store
        snapshot = store.load_raw(project["id"], version)
        project = change(client, url, project, "update_feature_parameters", {
            "feature_id": "cutout", "parameters": {"x": 9, "y": 9, "length": 14, "width": 9, "corner_radius": 2},
        })
        assert_slot(client, project, key, pose, role)
        project = change(client, url, project, "update_feature_parameters", {
            "feature_id": "sheet_blank", "parameters": {"length": 45, "width": 35, "thickness": 3},
        })
        assert_slot(client, project, key, pose, role)
        response = client.post("/api/v1/projects/imports/json", json=exported_document(client, project))
        assert response.status_code == 200, response.text
        imported = response.json()
        assert_slot(client, imported, key, pose, role)
        imported = change(client, f"/api/v1/projects/{imported['id']}", imported, "update_feature_parameters", {
            "feature_id": "cutout", "parameters": {"y": 10} if role == "Front" else {"length": 15},
        })
        wall = assert_slot(client, imported, key, pose, role)
        if role == "Front":
            response = client.get(f"/api/v1/projects/{imported['id']}/export/pdf?version={imported['current_version']}")
            assert response.status_code == 200 and response.content.startswith(b"%PDF-"), response.text
            pdf = tmp_path / "slot-wall.pdf"
            pdf.write_bytes(response.content)
            pdftotext = shutil.which("pdftotext")
            assert pdftotext is not None
            text = subprocess.run([pdftotext, "-layout", str(pdf), "-"], check=True,
                                  capture_output=True, text=True, timeout=30).stdout
            assert imported["drawing_annotations"][0]["brep_reference_id"] in text
            assert all(f"{axis} {value:.3f}" in text for axis, value in zip("XYZ", wall["point_mm"]))
        assert path.read_bytes() == old_bytes and store.load_raw(project["id"], version) == snapshot


@pytest.mark.parametrize("operation", ["delete", "recreate", "merge", "split", "shape"])
def test_slot_source_loss_invalidates_unused_sketch_and_preserves_history(tmp_path, operation):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = cutout_project(client)
        project, key, _ = bind_slot(client, project, url)
        path, _ = saved_shape(client, project)
        old_bytes, frame = path.read_bytes(), project["geometry"]["sketch_reports"][0]["plane_frame"]
        if operation in ("delete", "recreate"):
            recipe = {field: feature(project, "cutout")[field]
                      for field in ("feature_id", "name", "type", "parameters", "depends_on")}
            changes = [{"tool": "delete_feature", "arguments": {"feature_id": "cutout", "confirm": True}}]
            if operation == "recreate":
                changes.append({"tool": "create_feature", "arguments": {"feature": recipe}})
        elif operation == "shape":
            changes = [{"tool": "update_feature_parameters", "arguments": {
                "feature_id": "cutout", "parameters": {"shape": "hole", "length": 6, "width": 6, "corner_radius": 0},
            }}]
        else:
            parameters = ({"x": 18, "y": 8, "length": 8, "width": 8, "corner_radius": 0}
                          if operation == "merge" else
                          {"x": 13, "y": 6, "length": 4, "width": 4, "corner_radius": 0})
            changes = [{"tool": "create_feature", "arguments": {"feature": {
                "feature_id": "second-cutout", "name": "合并或分裂槽壁", "type": "sheet_cutout",
                "depends_on": ["sheet_blank"], "parameters": {**feature(project, "cutout")["parameters"], **parameters},
            }}}]
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "lose-slot-source", "changes": changes,
        })
        datum = slot_datum(project)
        assert datum["status"] == "invalid" and ("ambiguous" if operation in ("merge", "split") else "missing") in datum["invalid_reason"]
        assert project["geometry"]["sketch_reports"][0]["plane_frame"] == frame
        assert "wall-profile" in str(project["geometry"]["diagnostics"])
        assert project["drawing_annotations"][0]["brep_source_key"] == key
        assert_atomic_rejection(client, url, project, "update_sketch", {"sketch": project["sketches"][0]}, 409, "invalid_sketch_datum")
        assert path.read_bytes() == old_bytes


@pytest.mark.parametrize("targeted", [False, True])
def test_hole_curve_datum_and_sheet_hole_feature_rejections_are_atomic(tmp_path, targeted):
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        project, url = cutout_project(client, "hole", targeted, tmp_path)
        part, wall = cutout_reference(project, role="Side")
        assert wall["geometry_type"] == "CYLINDER"
        definition = next(item["definition_id"] for item in project["instances"] if item["instance_id"] == part["part_id"])
        datum = face_datum(project, part, wall)
        datum["definition_id"] = definition
        assert_atomic_rejection(client, url, project, "create_datum", datum, 422, "invalid_datum_reference")
        project = change(client, url, project, "create_sketch", {"sketch": {
            "sketch_id": "unsupported-profile", "name": "未支持板孔", "plane": "XY", "origin": [8, 8, 2],
            "entities": [{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": .3}],
            "constraints": [{"kind": "fixed", "entity_ids": ["circle"]}],
        }})
        assert_atomic_rejection(client, url, project, "create_feature", {"feature": {
            "feature_id": "unsupported-hole", "name": "未支持的草图板孔", "type": "hole",
            "depends_on": ["sheet_blank"], "target_definition_id": feature(project, "cutout")["target_definition_id"],
            "parameters": {"sketch_id": "unsupported-profile", "length": .5, "reverse": True},
        }}, 422, "invalid_parameters")
        assert_atomic_rejection(client, url, project, "update_feature_parameters", {
            "feature_id": "cutout", "parameters": {"length": 0},
        }, 422, "invalid_parameters")


@pytest.mark.parametrize("shape_name", ["hole", "slot"])
def test_hole_wall_and_unique_slot_edge_drawings_follow_geometry_and_json(tmp_path, shape_name):
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        project, url = cutout_project(client, shape_name)
        part = project["geometry"]["parts"][0]
        rim = next(item for item in part["topology_refs"]
                   if item["kind"] == "edge" and item["source_status"] == "ambiguous")
        assert rim["selectable"]
        annotation = face_annotation(project, part, rim)
        annotation["annotation_id"] = "ambiguous-rim"
        assert_atomic_rejection(client, url, project, "add_drawing_annotation", {
            "annotation": annotation,
        }, 422, "ambiguous_brep_source")
        kind = "face" if shape_name == "hole" else "edge"
        role = "Side" if kind == "face" else sorted(cutout_key(project, "face", name) for name in ("Front", "FrontRight"))
        part, reference = cutout_reference(project, kind, role)
        key = reference["source_keys"][0]
        project = change(client, url, project, "add_drawing_annotation", {
            "annotation": face_annotation(project, part, reference),
        })
        parameters = ({"x": 9, "y": 10, "length": 8, "width": 8} if shape_name == "hole" else
                      {"x": 9, "y": 10, "length": 14, "width": 9, "corner_radius": 2})
        project = change(client, url, project, "update_feature_parameters", {
            "feature_id": "cutout", "parameters": parameters,
        })
        project = change(client, url, project, "update_feature_parameters", {
            "feature_id": "sheet_blank", "parameters": {"thickness": 3},
        })
        response = client.post("/api/v1/projects/imports/json", json=exported_document(client, project))
        assert response.status_code == 200, response.text
        for current in (project, response.json()):
            _, step = saved_shape(client, current)
            _, reference = cutout_reference(current, kind, role)
            assert reference["source_keys"] == [key]
            p = feature(current, "cutout")["parameters"]
            expected = ([p["x"], p["y"], 1.5] if kind == "face" else
                        [p["x"] + p["length"] - p["corner_radius"], p["y"], 1.5])
            assert reference["point_mm"] == pytest.approx(expected, abs=1e-6)
            if kind == "face":
                walls = [face for face in step.Faces() if face.geomType() == "CYLINDER"]
                assert len(walls) == 1 and walls[0].Area() == pytest.approx(math.pi * p["length"] * 3, abs=1e-6)
                assert walls[0]._geomAdaptor().Cylinder().Radius() == pytest.approx(p["length"] / 2, abs=1e-6)
            else:
                edges = [edge for edge in step.Edges() if edge.geomType() == "LINE"
                         and edge.positionAt(.5, mode="length").toTuple() == pytest.approx(expected, abs=1e-6)]
                assert len(edges) == 1 and edges[0].Length() == pytest.approx(3, abs=1e-6)
            pages, statuses = _step_dimension_annotations(current, step)
            assert len(pages) == 1 and pages[0]["reference"] == reference
            assert "同版 STEP 唯一映射" in statuses["top-face-position"]
            assert current["drawing_annotations"][0]["brep_design_version"] == current["current_version"]
