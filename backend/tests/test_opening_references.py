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
from test_json_topology_origin import exported_document
from test_template_references import definition_id, template_root
from test_topology_references import change, face_annotation, face_datum, saved_shape


def feature(project, feature_id):
    return next(item for item in project["features"] if item["feature_id"] == feature_id)


def opening_project(client, side="front"):
    project, url = template_root(client, "shell")
    project = change(client, url, project, "create_feature", {"feature": {
        "feature_id": "opening", "name": "侧壁开口", "type": "opening", "depends_on": ["shell"],
        "parameters": {"x": 12, "z": 8, "width": 10, "height": 6, "side": side},
    }})
    return project, url


def opening_face(project, role="Lower"):
    scope = [[feature(project, fid)[field] for field in ("feature_id", "type", "created_at")]
             for fid in ("opening", "shell")]
    key = topology.source_key("template", scope, "face", role)
    part = next(item for item in project["geometry"]["parts"] if item["kind"] == "manufactured")
    faces = [item for item in part["topology_refs"] if item["kind"] == "face" and key in item["source_keys"]]
    assert len(faces) == 1 and faces[0]["source_status"] == "unique"
    assert faces[0]["geometry_type"] == "PLANE"
    return part, faces[0]


def opening_datum(project):
    return next(item for definition in project["part_definitions"] for item in definition["datums"]
                if item["datum_id"] == "tracked-plane")


def bind_lower(client, url, project, hole=True):
    part, lower = opening_face(project)
    datum = face_datum(project, part, lower)
    datum["definition_id"] = definition_id(project, part)
    changes = [
        {"tool": "create_datum", "arguments": datum},
        {"tool": "add_drawing_annotation", "arguments": {"annotation": face_annotation(project, part, lower)}},
    ]
    if hole:
        changes.extend([
            {"tool": "create_sketch", "arguments": {"sketch": {
                "sketch_id": "opening-face-profile", "name": "开口下缘浅孔", "plane": "XY", "origin": [0, 0, 0],
                "datum_definition_id": datum["definition_id"], "datum_id": "tracked-plane",
                "entities": [{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": 0.3}],
                "constraints": [{"kind": "fixed", "entity_ids": ["circle"]}],
            }}},
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": "opening-face-hole", "name": "跟随开口下缘的浅孔", "type": "hole",
                "depends_on": ["shell"],
                "parameters": {"sketch_id": "opening-face-profile", "length": 0.5, "reverse": True},
            }}},
        ])
    project = change(client, url, project, "apply_design_changes", {
        "idempotency_key": "opening-lower-consumers", "changes": changes,
    })
    return project, lower["source_keys"][0], lower["point_mm"][:2]


def assert_lower_consumers(client, project, key, local_xy, rotated=False):
    _, shape = saved_shape(client, project)
    opening, shell = (feature(project, fid)["parameters"] for fid in ("opening", "shell"))
    z = opening["z"]
    datum = opening_datum(project)
    assert datum["status"] == "valid", datum["invalid_reason"]
    # source_plane follows normal distance and retains the user's in-plane coordinates.
    assert datum["pose"]["translation_mm"] == pytest.approx([*local_xy, z], abs=1e-6)
    assert datum["pose"]["rotation_xyzw"] == pytest.approx([0, 0, 0, 1], abs=1e-6)
    assert datum["topology_source"]["source_key"] == key
    assert datum["topology_source"]["design_version"] == project["current_version"]
    assert datum["topology_source"]["source_plane"]["offset_mm"] == pytest.approx(z, abs=1e-6)
    report = next(item for item in project["geometry"]["sketch_reports"] if item["sketch_id"] == "opening-face-profile")
    assert report["plane_frame"]["origin_mm"] == pytest.approx([*local_xy, z], abs=1e-6)
    world_xy = [5 - local_xy[1], -3 + local_xy[0]] if rotated else local_xy
    world_z = z + 7 if rotated else z
    walls = [face for face in shape.Faces() if face.geomType() == "CYLINDER"
             and abs(face.Area() - 0.3 * math.pi) < 1e-6]
    assert len(walls) == 1
    box = walls[0].BoundingBox()
    assert [box.xmin, box.ymin, box.zmin, box.xmax, box.ymax, box.zmax] == pytest.approx(
        [world_xy[0] - 0.3, world_xy[1] - 0.3, world_z - 0.5,
         world_xy[0] + 0.3, world_xy[1] + 0.3, world_z], abs=1e-6)
    assert shape.intersect(cq.Solid.makeCylinder(0.2, 0.4, cq.Vector(*world_xy, world_z - 0.45))).Volume() < 1e-7
    assert shape.isInside(cq.Vector(world_xy[0] + 0.6, world_xy[1], world_z - 0.25), 1e-7)
    draft = (shell["height"] - z) * math.tan(math.radians(shell["draft_angle"]))
    y0, y1 = ((draft, shell["wall_thickness"] + draft) if opening["side"] == "front"
              else (shell["width"] - shell["wall_thickness"] - draft, shell["width"] - draft))
    x0, x1 = opening["x"], opening["x"] + opening["width"]
    expected = [5 - y1, -3 + x0, 5 - y0, -3 + x1] if rotated else [x0, y0, x1, y1]
    lowers = [face for face in shape.Faces() if face.geomType() == "PLANE" and face.normalAt().z > 0.99
              and abs(face.Center().z - world_z) < 1e-6]
    assert len(lowers) == 1
    box = lowers[0].BoundingBox()
    assert [box.xmin, box.ymin, box.xmax, box.ymax] == pytest.approx(expected, abs=1e-6)
    _, followed = opening_face(project)
    assert followed["source_keys"] == [key]
    assert followed["point_mm"] == pytest.approx(lowers[0].Center().toTuple(), abs=1e-6)
    annotation = project["drawing_annotations"][0]
    assert annotation["brep_source_key"] == key and annotation["brep_design_version"] == project["current_version"]
    pages, statuses = _step_dimension_annotations(project, shape)
    assert len(pages) == 1 and "同版 STEP 唯一映射" in statuses["top-face-position"]
    assert pages[0]["reference"] == followed
    return shape


@pytest.mark.parametrize("side", ["front", "back"])
def test_opening_lower_datum_hole_drawing_follow_dimensions_pose_and_json(tmp_path, side):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = opening_project(client, side)
        project, key, local_xy = bind_lower(client, url, project)
        assert_lower_consumers(client, project, key, local_xy)
        path, _ = saved_shape(client, project)
        original_bytes, version = path.read_bytes(), project["current_version"]
        store = client.app.state.service.store
        snapshot = store.load_raw(project["id"], version)
        project = change(client, url, project, "update_feature_parameters", {
            "feature_id": "opening", "parameters": {"x": 13, "z": 9, "width": 12, "height": 7},
        })
        assert_lower_consumers(client, project, key, local_xy)
        project = change(client, url, project, "update_feature_parameters", {
            "feature_id": "shell", "parameters": {"wall_thickness": 2.4, "draft_angle": 1},
        })
        assert_lower_consumers(client, project, key, local_xy)
        project = change(client, url, project, "update_part_instance_pose", {
            "instance_id": "shell", "pose": {"translation_mm": [5, -3, 7],
                                               "rotation_xyzw": [0, 0, math.sqrt(0.5), math.sqrt(0.5)]},
        })
        assert_lower_consumers(client, project, key, local_xy, rotated=True)
        response = client.post("/api/v1/projects/imports/json", json=exported_document(client, project))
        assert response.status_code == 200, response.text
        imported = response.json()
        assert_lower_consumers(client, imported, key, local_xy, rotated=True)
        imported = change(client, f"/api/v1/projects/{imported['id']}", imported, "apply_design_changes", {
            "idempotency_key": "imported-opening-edit", "changes": [
                {"tool": "update_feature_parameters", "arguments": {"feature_id": "opening", "parameters": {"z": 10}}},
                {"tool": "update_feature_parameters", "arguments": {"feature_id": "shell", "parameters": {"draft_angle": 0}}},
            ],
        })
        assert_lower_consumers(client, imported, key, local_xy, rotated=True)
        if side == "front":
            response = client.get(f"/api/v1/projects/{imported['id']}/export/pdf?version={imported['current_version']}")
            assert response.status_code == 200, response.text
            assert response.content.startswith(b"%PDF-")
            assert response.headers["X-Drawing-Content-SHA256"] == sha256(response.content).hexdigest()
            pdf_path = tmp_path / "opening-lower-following.pdf"
            pdf_path.write_bytes(response.content)
            pdftotext = shutil.which("pdftotext")
            assert pdftotext, "opening PDF acceptance requires pdftotext"
            pdf_text = subprocess.run([pdftotext, "-layout", str(pdf_path), "-"],
                                      check=True, capture_output=True, text=True, timeout=30).stdout
            annotation = imported["drawing_annotations"][0]
            _, reference = opening_face(imported)
            assert "目标参考坐标" in pdf_text and annotation["brep_reference_id"] in pdf_text
            assert annotation["source_reference"] in pdf_text
            assert all(f"{name} {value:.3f}" in pdf_text for name, value in zip("XYZ", reference["point_mm"]))
        assert path.read_bytes() == original_bytes
        assert store.load_raw(project["id"], version) == snapshot
        historical = client.get(f"{url}/versions/{version}").json()
        assert_lower_consumers(client, historical, key, local_xy)


@pytest.mark.parametrize("operation", ["delete", "recreate", "merge"])
@pytest.mark.parametrize("consumer", [False, True])
def test_opening_author_disappearance_recreation_or_merge_invalidates_or_rolls_back(tmp_path, operation, consumer):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = opening_project(client)
        project, key, _ = bind_lower(client, url, project, hole=consumer)
        path, original = saved_shape(client, project)
        original_bytes = path.read_bytes()
        annotation = project["drawing_annotations"][0].copy()
        store = client.app.state.service.store
        snapshot, versions = store.load_raw(project["id"]), store.versions(project["id"])
        files = {item: sha256(item.read_bytes()).hexdigest() for item in store.artifacts.rglob("*") if item.is_file()}
        if operation == "merge":
            changes = [{"tool": "create_feature", "arguments": {"feature": {
                "feature_id": "adjacent-opening", "name": "相邻开口", "type": "opening", "depends_on": ["shell"],
                "parameters": {"x": 22, "z": 8, "width": 8, "height": 6, "side": "front"},
            }}}]
        else:
            changes = [{"tool": "delete_feature", "arguments": {"feature_id": "opening", "confirm": True}}]
            if operation == "recreate":
                opening = feature(project, "opening")
                changes.append({"tool": "create_feature", "arguments": {"feature": {
                    field: opening[field] for field in ("feature_id", "name", "type", "parameters", "depends_on")
                }}})
        response = client.post(f"{url}/tools", json={
            "tool": "apply_design_changes", "expected_version": project["current_version"], "arguments": {
                "idempotency_key": "replace-opening-author", "changes": changes,
            },
        })
        reason = "ambiguous" if operation == "merge" else "missing"
        if consumer:
            assert response.status_code == 422 and response.json()["detail"]["code"] == "geometry_failure", response.text
            assert reason in response.text and "opening-face-hole" in response.text
            assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
            assert {item: sha256(item.read_bytes()).hexdigest() for item in store.artifacts.rglob("*") if item.is_file()} == files
        else:
            assert response.status_code == 200, response.text
            changed = response.json()["project"]
            _, shape = saved_shape(client, changed)
            followed = [item for part in changed["geometry"]["parts"] for item in part["topology_refs"]
                        if item["kind"] == "face" and key in item["source_keys"]]
            if operation == "merge":
                assert len(followed) == 1 and followed[0]["source_status"] == "ambiguous"
                assert len(followed[0]["source_keys"]) == 2
            else:
                assert followed == []
            assert opening_datum(changed)["status"] == "invalid"
            assert reason in " ".join(changed["geometry"]["diagnostics"])
            assert changed["drawing_annotations"][0] == annotation
            pages, statuses = _step_dimension_annotations(changed, shape)
            assert pages == [] and f"旧修订 v{project['current_version']}" in statuses["top-face-position"]
            if operation == "recreate":
                assert shape.Volume() == pytest.approx(original.Volume(), rel=1e-7)
                assert opening_face(changed)[1]["source_keys"] != [key]
        assert path.read_bytes() == original_bytes
        assert store.load_raw(project["id"], project["current_version"]) == snapshot
        historical = client.get(f"{url}/versions/{project['current_version']}").json()
        pages, statuses = _step_dimension_annotations(historical, original)
        assert len(pages) == 1 and "同版 STEP 唯一映射" in statuses["top-face-position"]


def test_switching_opening_wall_keeps_datum_in_plane_coordinates_and_moves_only_drawing_target(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = opening_project(client)
        project, key, local_xy = bind_lower(client, url, project, hole=False)
        project = change(client, url, project, "update_feature_parameters", {
            "feature_id": "opening", "parameters": {"side": "back", "z": 9},
        })
        datum = opening_datum(project)
        assert datum["status"] == "valid"
        assert datum["pose"]["translation_mm"] == pytest.approx([*local_xy, 9])
        assert datum["topology_source"]["source_key"] == key
        _, reference = opening_face(project)
        assert reference["source_keys"] == [key]
        assert reference["point_mm"] == pytest.approx([17, 29, 9])
        _, shape = saved_shape(client, project)
        pages, statuses = _step_dimension_annotations(project, shape)
        assert len(pages) == 1 and "同版 STEP 唯一映射" in statuses["top-face-position"]
        assert pages[0]["reference"] == reference


def test_illegal_opening_ranges_preserve_versions_and_all_artifacts(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = opening_project(client)
        project, _, _ = bind_lower(client, url, project)
        store = client.app.state.service.store
        snapshot, versions = store.load_raw(project["id"]), store.versions(project["id"])
        files = {item: sha256(item.read_bytes()).hexdigest() for item in store.artifacts.rglob("*") if item.is_file()}
        for parameters, code in [({"x": -1}, "invalid_parameters"), ({"z": 1}, "geometry_failure"),
                                 ({"width": 35}, "geometry_failure"), ({"height": 15}, "geometry_failure")]:
            response = client.post(f"{url}/tools", json={
                "tool": "update_feature_parameters", "expected_version": project["current_version"],
                "arguments": {"feature_id": "opening", "parameters": parameters},
            })
            assert response.status_code == 422 and response.json()["detail"]["code"] == code, response.text
            assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
            assert {item: sha256(item.read_bytes()).hexdigest() for item in store.artifacts.rglob("*") if item.is_file()} == files


def test_opening_x_end_datum_and_real_hole_follow_x_and_width(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = opening_project(client)
        part, face = opening_face(project, "Top")
        key = face["source_keys"][0]
        assert face["normal"] == [-1, 0, 0]
        local_yz = face["point_mm"][1:]
        datum = face_datum(project, part, face, [0, -math.sqrt(0.5), 0, math.sqrt(0.5)])
        datum["definition_id"] = definition_id(project, part)
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "opening-x-end-consumers", "changes": [
                {"tool": "create_datum", "arguments": datum},
                {"tool": "add_drawing_annotation", "arguments": {"annotation": face_annotation(project, part, face)}},
                {"tool": "create_sketch", "arguments": {"sketch": {
                    "sketch_id": "opening-x-end-profile", "name": "开口端面浅孔", "plane": "XY", "origin": [0, 0, 0],
                    "datum_definition_id": datum["definition_id"], "datum_id": "tracked-plane",
                    "entities": [{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": 0.3}],
                    "constraints": [{"kind": "fixed", "entity_ids": ["circle"]}],
                }}},
                {"tool": "create_feature", "arguments": {"feature": {
                    "feature_id": "opening-x-end-hole", "name": "跟随开口端面的浅孔", "type": "hole",
                    "depends_on": ["shell"],
                    "parameters": {"sketch_id": "opening-x-end-profile", "length": 0.5, "reverse": True},
                }}},
            ],
        })
        for parameters in ({}, {"x": 13}, {"width": 12}):
            if parameters:
                project = change(client, url, project, "update_feature_parameters", {
                    "feature_id": "opening", "parameters": parameters,
                })
            opening = feature(project, "opening")["parameters"]
            x = opening["x"] + opening["width"]
            datum = opening_datum(project)
            assert datum["status"] == "valid", datum["invalid_reason"]
            assert datum["pose"]["translation_mm"] == pytest.approx([x, *local_yz], abs=1e-6)
            assert datum["topology_source"]["source_key"] == key
            assert datum["topology_source"]["design_version"] == project["current_version"]
            assert datum["topology_source"]["source_plane"]["normal"] == [-1, 0, 0]
            assert datum["topology_source"]["source_plane"]["offset_mm"] == pytest.approx(-x, abs=1e-6)
            _, shape = saved_shape(client, project)
            walls = [face for face in shape.Faces() if face.geomType() == "CYLINDER"
                     and abs(face.Area() - 0.3 * math.pi) < 1e-6]
            assert len(walls) == 1
            box = walls[0].BoundingBox()
            y, z = local_yz
            assert [box.xmin, box.ymin, box.zmin, box.xmax, box.ymax, box.zmax] == pytest.approx(
                [x, y - 0.3, z - 0.3, x + 0.5, y + 0.3, z + 0.3], abs=1e-6)
            assert shape.intersect(cq.Solid.makeCylinder(
                0.2, 0.4, cq.Vector(x + 0.05, y, z), cq.Vector(1, 0, 0))).Volume() < 1e-7
            assert shape.isInside(cq.Vector(x + 0.25, y, z + 0.6), 1e-7)
            _, reference = opening_face(project, "Top")
            assert reference["source_keys"] == [key]
            assert reference["point_mm"][0] == pytest.approx(x, abs=1e-6)
            annotation = project["drawing_annotations"][0]
            assert annotation["brep_source_key"] == key
            assert annotation["brep_design_version"] == project["current_version"]
            pages, statuses = _step_dimension_annotations(project, shape)
            assert len(pages) == 1 and "同版 STEP 唯一映射" in statuses["top-face-position"]
            assert pages[0]["reference"] == reference
