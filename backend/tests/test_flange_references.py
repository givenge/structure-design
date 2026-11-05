"""Real HTTP/STEP acceptance for authored bent-sheet face references."""

import math
import shutil
import subprocess
from hashlib import sha256

import cadquery as cq
import pytest
from fastapi.testclient import TestClient

from app import topology
from app.cad import build_geometry
from app.drawing import _step_dimension_annotations
from app.main import create_app
from auth_helpers import login
from test_json_topology_origin import exported_document
from test_step_import import _assembly_file, _upload
from test_template_references import definition_id, template_root
from test_topology_references import change, face_annotation, face_datum, saved_shape


def feature(project, fid):
    return next(item for item in project["features"] if item["feature_id"] == fid)


def flange_project(client, side="front", direction="up"):
    project, url = template_root(client, "sheet_blank")
    project = change(client, url, project, "create_feature", {"feature": {
        "feature_id": "flange", "name": "折弯法兰", "type": "flange", "depends_on": ["sheet_blank"],
        "parameters": {"side": side, "direction": direction, "position": 8, "length": 12,
                       "height": 10, "inside_radius": 2, "corner_relief": 5},
    }})
    return project, url


def flange_face(project, role="Tip", flange_id="flange", blank_id="sheet_blank"):
    scope = [[feature(project, fid)[field] for field in ("feature_id", "type", "created_at")]
             for fid in (flange_id, blank_id)]
    key = topology.source_key("template", scope, "face", role)
    matches = [(part, face) for part in project["geometry"]["parts"] for face in part["topology_refs"]
               if face["kind"] == "face" and key in face["source_keys"]]
    assert len(matches) == 1 and matches[0][1]["source_status"] == "unique"
    return matches[0]


def flange_datum(project):
    return next(datum for definition in project["part_definitions"] for datum in definition["datums"]
                if datum["datum_id"] == "tracked-plane")


def bind_flange(client, url, project, role="Tip", sketch=False):
    part, face = flange_face(project, role)
    rotation = ([0, math.sqrt(0.5), 0, math.sqrt(0.5)] if role == "Top"
                else [0, 0, 0, 1] if face["normal"] == [0, 0, 1] else [1, 0, 0, 0])
    datum = face_datum(project, part, face, rotation)
    datum["definition_id"] = definition_id(project, part)
    changes = [
        {"tool": "create_datum", "arguments": datum},
        {"tool": "add_drawing_annotation", "arguments": {"annotation": face_annotation(project, part, face)}},
    ]
    if sketch:
        changes.append({"tool": "create_sketch", "arguments": {"sketch": {
            "sketch_id": "flange-profile", "name": "法兰基准浅孔轮廓", "plane": "XY", "origin": [0, 0, 0],
            "datum_definition_id": datum["definition_id"], "datum_id": "tracked-plane",
            "entities": [{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": 0.3}],
            "constraints": [{"kind": "fixed", "entity_ids": ["circle"]}],
        }}})
    project = change(client, url, project, "apply_design_changes", {
        "idempotency_key": "flange-face-consumers", "changes": changes,
    })
    return project, face["source_keys"][0], face["point_mm"]


def assert_drawing(project, shape, face, key):
    annotation = project["drawing_annotations"][0]
    assert annotation["brep_source_key"] == key
    assert annotation["brep_design_version"] == project["current_version"]
    assert annotation["brep_reference_id"] == face["reference_id"]
    pages, statuses = _step_dimension_annotations(project, shape)
    assert len(pages) == 1 and "同版 STEP 唯一映射" in statuses["top-face-position"]
    assert pages[0]["reference"] == face


def assert_tip(client, project, key, local_xy, rotated=False):
    p, blank = (feature(project, fid)["parameters"] for fid in ("flange", "sheet_blank"))
    z = (p["inside_radius"] + blank["thickness"] + p["height"] if p["direction"] == "up"
         else -p["inside_radius"] - p["height"])
    normal = [0, 0, 1 if p["direction"] == "up" else -1]
    datum = flange_datum(project)
    assert datum["status"] == "valid", datum["invalid_reason"]
    # source_plane changes normal distance and keeps the user's in-plane coordinates.
    assert datum["pose"]["translation_mm"] == pytest.approx([*local_xy, z], abs=1e-6)
    source = datum["topology_source"]
    assert source["source_key"] == key and source["design_version"] == project["current_version"]
    assert source["source_plane"]["normal"] == pytest.approx(normal)
    assert source["source_plane"]["offset_mm"] == pytest.approx(normal[2] * z, abs=1e-6)
    center = ([p["position"] + p["length"] / 2, -p["inside_radius"] - blank["thickness"] / 2, z]
              if p["side"] == "front" else
              [blank["length"] + p["inside_radius"] + blank["thickness"] / 2,
               p["position"] + p["length"] / 2, z])
    part, face = flange_face(project)
    if rotated:
        pivot = part["local_bbox"]["min"]
        delta = [value - pivot[axis] for axis, value in enumerate(center)]
        center = [pivot[0] + 5 - delta[1], pivot[1] - 3 + delta[0], center[2] + 7]
    _, shape = saved_shape(client, project)
    tips = [item for item in shape.Faces() if item.geomType() == "PLANE"
            and abs(item.Center().z - center[2]) < 1e-6 and abs(item.normalAt().z - normal[2]) < 1e-6]
    assert len(tips) == 1
    assert tips[0].Area() == pytest.approx(p["length"] * blank["thickness"], rel=1e-7)
    assert tips[0].Center().toTuple() == pytest.approx(center, abs=1e-6)
    assert face["point_mm"] == pytest.approx(center, abs=1e-6)
    assert face["source_keys"] == [key]
    assert_drawing(project, shape, face, key)
    return shape


@pytest.mark.parametrize(("side", "direction"), [("front", "up"), ("right", "down")])
def test_flange_tip_datum_drawing_follow_parameters_blank_pose_and_json(tmp_path, side, direction):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = flange_project(client, side, direction)
        project, key, point = bind_flange(client, url, project, sketch=True)
        assert_tip(client, project, key, point[:2])
        path, _ = saved_shape(client, project)
        step_bytes, version = path.read_bytes(), project["current_version"]
        store = client.app.state.service.store
        snapshot = store.load_raw(project["id"], version)
        project = change(client, url, project, "update_feature_parameters", {
            "feature_id": "flange", "parameters": {
                "height": 13, "inside_radius": 3, "length": 14, "position": 9, "corner_relief": 6},
        })
        assert_tip(client, project, key, point[:2])
        project = change(client, url, project, "update_feature_parameters", {
            "feature_id": "sheet_blank", "parameters": {"length": 45, "width": 35, "thickness": 3},
        })
        assert_tip(client, project, key, point[:2])
        project = change(client, url, project, "update_part_instance_pose", {
            "instance_id": "sheet_blank", "pose": {"translation_mm": [5, -3, 7],
                "rotation_xyzw": [0, 0, math.sqrt(0.5), math.sqrt(0.5)]},
        })
        assert_tip(client, project, key, point[:2], rotated=True)
        response = client.post("/api/v1/projects/imports/json", json=exported_document(client, project))
        assert response.status_code == 200, response.text
        imported = response.json()
        assert_tip(client, imported, key, point[:2], rotated=True)
        imported = change(client, f"/api/v1/projects/{imported['id']}", imported, "update_feature_parameters", {
            "feature_id": "flange", "parameters": {"height": 14},
        })
        assert_tip(client, imported, key, point[:2], rotated=True)
        if side == "front":
            response = client.get(f"/api/v1/projects/{imported['id']}/export/pdf?version={imported['current_version']}")
            assert response.status_code == 200 and response.content.startswith(b"%PDF-"), response.text
            assert response.headers["X-Drawing-Content-SHA256"] == sha256(response.content).hexdigest()
            pdf_path = tmp_path / "flange-tip-following.pdf"
            pdf_path.write_bytes(response.content)
            pdftotext = shutil.which("pdftotext")
            assert pdftotext, "flange PDF acceptance requires pdftotext"
            pdf_text = subprocess.run([pdftotext, "-layout", str(pdf_path), "-"],
                                      check=True, capture_output=True, text=True, timeout=30).stdout
            annotation = imported["drawing_annotations"][0]
            _, face = flange_face(imported)
            assert "目标参考坐标" in pdf_text and annotation["brep_reference_id"] in pdf_text
            assert annotation["source_reference"] in pdf_text
            assert all(f"{name} {value:.3f}" in pdf_text for name, value in zip("XYZ", face["point_mm"]))
        assert path.read_bytes() == step_bytes and store.load_raw(project["id"], version) == snapshot
        historical = client.get(f"{url}/versions/{version}").json()
        assert_tip(client, historical, key, point[:2])


def test_flange_length_end_datum_follows_position_and_length_normal(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = flange_project(client)
        project, key, point = bind_flange(client, url, project, "Top", sketch=True)
        for patch in ({}, {"position": 9}, {"length": 14}):
            if patch:
                project = change(client, url, project, "update_feature_parameters", {
                    "feature_id": "flange", "parameters": patch,
                })
            p = feature(project, "flange")["parameters"]
            x = p["position"] + p["length"]
            datum = flange_datum(project)
            assert datum["status"] == "valid", datum["invalid_reason"]
            assert datum["pose"]["translation_mm"] == pytest.approx([x, *point[1:]], abs=1e-6)
            assert datum["topology_source"]["source_key"] == key
            assert datum["topology_source"]["design_version"] == project["current_version"]
            assert datum["topology_source"]["source_plane"]["normal"] == [1, 0, 0]
            assert datum["topology_source"]["source_plane"]["offset_mm"] == pytest.approx(x, abs=1e-6)
            _, shape = saved_shape(client, project)
            _, face = flange_face(project, "Top")
            assert face["normal"] == [1, 0, 0] and face["point_mm"][0] == pytest.approx(x)
            ends = [item for item in shape.Faces() if item.geomType() == "PLANE"
                    and abs(item.Center().x - x) < 1e-6 and abs(item.normalAt().x - 1) < 1e-6]
            assert len(ends) == 1
            assert ends[0].Center().toTuple() == pytest.approx(face["point_mm"], abs=1e-6)
            assert_drawing(project, shape, face, key)


def test_switching_flange_side_and_direction_uses_source_plane_attachment_policy(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = flange_project(client)
        project, key, point = bind_flange(client, url, project)
        project = change(client, url, project, "update_feature_parameters", {
            "feature_id": "flange", "parameters": {"side": "back", "height": 11},
        })
        datum = flange_datum(project)
        assert datum["status"] == "valid"
        assert datum["pose"]["translation_mm"] == pytest.approx([*point[:2], 15], abs=1e-6)
        assert datum["pose"]["rotation_xyzw"] == [0, 0, 0, 1]
        _, face = flange_face(project)
        assert face["point_mm"] == pytest.approx([14, 33, 15], abs=1e-6)
        _, shape = saved_shape(client, project)
        assert_drawing(project, shape, face, key)
        project = change(client, url, project, "update_feature_parameters", {
            "feature_id": "flange", "parameters": {"direction": "down"},
        })
        datum = flange_datum(project)
        assert datum["status"] == "valid"
        # OCCT rotates the original plane attachment around Y when its normal flips from +Z to -Z.
        assert datum["pose"]["translation_mm"] == pytest.approx([-point[0], point[1], -13], abs=1e-6)
        assert [abs(value) for value in datum["pose"]["rotation_xyzw"]] == pytest.approx([0, 1, 0, 0], abs=1e-6)
        assert datum["topology_source"]["source_key"] == key
        assert datum["topology_source"]["source_plane"]["normal"] == [0, 0, -1]
        _, face = flange_face(project)
        assert face["point_mm"] == pytest.approx([14, 33, -13], abs=1e-6)
        _, shape = saved_shape(client, project)
        assert_drawing(project, shape, face, key)


@pytest.mark.parametrize("operation", ["delete", "recreate", "merge"])
@pytest.mark.parametrize("sketch", [False, True])
def test_flange_author_loss_or_coplanar_merge_invalidates_datum_and_sketch(tmp_path, operation, sketch):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = flange_project(client)
        project, key, _ = bind_flange(client, url, project, sketch=sketch)
        path, original = saved_shape(client, project)
        step_bytes, version = path.read_bytes(), project["current_version"]
        annotation = project["drawing_annotations"][0].copy()
        store = client.app.state.service.store
        snapshot = store.load_raw(project["id"])
        if operation == "merge":
            changes = [{"tool": "create_feature", "arguments": {"feature": {
                "feature_id": "adjacent-flange", "name": "相邻法兰", "type": "flange", "depends_on": ["sheet_blank"],
                "parameters": {**feature(project, "flange")["parameters"], "position": 20, "length": 10},
            }}}]
        else:
            changes = [{"tool": "delete_feature", "arguments": {"feature_id": "flange", "confirm": True}}]
            if operation == "recreate":
                changes.append({"tool": "create_feature", "arguments": {"feature": {
                    field: feature(project, "flange")[field]
                    for field in ("feature_id", "name", "type", "parameters", "depends_on")
                }}})
        changed = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "replace-flange-author", "changes": changes,
        })
        _, shape = saved_shape(client, changed)
        reason = "ambiguous" if operation == "merge" else "missing"
        followed = [face for part in changed["geometry"]["parts"] for face in part["topology_refs"]
                    if face["kind"] == "face" and key in face["source_keys"]]
        if operation == "merge":
            assert len(followed) == 1 and followed[0]["source_status"] == "ambiguous"
            assert len(followed[0]["source_keys"]) == 2
        else:
            assert followed == []
        assert flange_datum(changed)["status"] == "invalid"
        assert reason in " ".join(changed["geometry"]["diagnostics"])
        assert changed["drawing_annotations"][0] == annotation
        pages, statuses = _step_dimension_annotations(changed, shape)
        assert pages == [] and f"旧修订 v{version}" in statuses["top-face-position"]
        if operation == "recreate":
            assert shape.Volume() == pytest.approx(original.Volume(), rel=1e-7)
            assert flange_face(changed)[1]["source_keys"] != [key]
        if sketch:
            assert "sketch:flange-profile" in flange_datum(changed)["invalid_reason"]
            assert_atomic_rejection(client, url, changed, "update_sketch", {"sketch": changed["sketches"][0]},
                                    409, "invalid_sketch_datum")
        assert path.read_bytes() == step_bytes and store.load_raw(project["id"], version) == snapshot
        historical = client.get(f"{url}/versions/{version}").json()
        assert_drawing(historical, original, flange_face(historical)[1], key)


def assert_atomic_rejection(client, url, project, tool, arguments, status, code):
    store = client.app.state.service.store
    snapshot, versions = store.load_raw(project["id"]), store.versions(project["id"])
    files = {path: sha256(path.read_bytes()).hexdigest() for path in store.artifacts.rglob("*") if path.is_file()}
    response = client.post(f"{url}/tools", json={
        "tool": tool, "expected_version": project["current_version"], "arguments": arguments,
    })
    assert response.status_code == status and response.json()["detail"]["code"] == code, response.text
    assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
    assert {path: sha256(path.read_bytes()).hexdigest() for path in store.artifacts.rglob("*") if path.is_file()} == files
    return response


def test_flange_curved_plane_hole_and_illegal_relief_rejections_are_atomic(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = flange_project(client)
        part, bend = flange_face(project, "OuterBend")
        assert bend["geometry_type"] == "CYLINDER"
        datum = face_datum(project, part, bend)
        datum["definition_id"] = definition_id(project, part)
        assert_atomic_rejection(client, url, project, "create_datum", datum, 422, "invalid_datum_reference")
        project, _, _ = bind_flange(client, url, project, sketch=True)
        # Public sheet models accept flange/cutout only; shallow generic holes need product-scope work.
        response = assert_atomic_rejection(client, url, project, "create_feature", {"feature": {
            "feature_id": "flange-hole", "name": "法兰浅孔", "type": "hole", "depends_on": ["sheet_blank"],
            "parameters": {"sketch_id": "flange-profile", "length": 0.5, "reverse": True},
        }}, 422, "invalid_parameters")
        assert "flange and cutout features only" in response.text
        for parameters, code in [({"inside_radius": 0}, "invalid_parameters"),
                                 ({"corner_relief": 3}, "geometry_failure"),
                                 ({"position": 4}, "geometry_failure"),
                                 ({"length": 28}, "geometry_failure")]:
            assert_atomic_rejection(client, url, project, "update_feature_parameters", {
                "feature_id": "flange", "parameters": parameters,
            }, 422, code)


def test_imported_sheet_flange_drawing_uses_actual_blank_identity_and_keeps_hole_unsupported(tmp_path):
    source = _assembly_file(tmp_path / "sheet-flange-source.step")
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        response = _upload(client, source, "sheet-flange-source.step")
        assert response.status_code == 200, response.text
        project = response.json()
        url = f"/api/v1/projects/{project['id']}"
        definition = next(item for item in project["part_definitions"] if item["source_has_geometry"])
        project = change(client, url, project, "update_part_manufacturing", {
            "definition_id": definition["definition_id"], "material_id": "sheet_metal-spcc",
        })
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "imported-sheet-flange", "changes": [
                {"tool": "create_feature", "arguments": {"feature": {
                    "feature_id": "part-blank", "name": "目标板体", "type": "sheet_blank", "depends_on": [],
                    "target_definition_id": definition["definition_id"],
                    "parameters": {"length": 40, "width": 30, "thickness": 2},
                }}},
                {"tool": "create_feature", "arguments": {"feature": {
                    "feature_id": "part-flange", "name": "目标法兰", "type": "flange", "depends_on": ["part-blank"],
                    "target_definition_id": definition["definition_id"],
                    "parameters": {"side": "right", "direction": "down", "position": 8, "length": 12,
                                   "height": 10, "inside_radius": 2, "corner_relief": 5},
                }}},
            ],
        })
        part, face = flange_face(project, flange_id="part-flange", blank_id="part-blank")
        key = face["source_keys"][0]
        project = change(client, url, project, "add_drawing_annotation", {
            "annotation": face_annotation(project, part, face),
        })
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "imported-sheet-dimensions", "changes": [
                {"tool": "update_feature_parameters", "arguments": {"feature_id": "part-flange", "parameters": {
                    "height": 13, "inside_radius": 3, "position": 9, "length": 14, "corner_relief": 6}}},
                {"tool": "update_feature_parameters", "arguments": {"feature_id": "part-blank", "parameters": {
                    "length": 45, "width": 35, "thickness": 3}}},
            ],
        })
        _, face = flange_face(project, flange_id="part-flange", blank_id="part-blank")
        assert face["source_keys"] == [key]
        store = client.app.state.service.store
        shape = cq.importers.importStep(str(store.artifact_dir(project["id"], project["current_version"]) / "model.step")).val()
        assert shape.isValid() and len(shape.Solids()) == project["geometry"]["exact"]["solid_count"] == 2
        assert shape.Volume() == pytest.approx(project["geometry"]["exact"]["volume_mm3"], rel=1e-7)
        assert_drawing(project, shape, face, key)
        project = change(client, url, project, "create_sketch", {"sketch": {
            "sketch_id": "target-hole-profile", "name": "目标板孔轮廓", "plane": "XY", "origin": [0, 0, 0],
            "entities": [{"entity_id": "circle", "type": "circle", "center": [12, 12], "radius": 0.3}],
            "constraints": [{"kind": "fixed", "entity_ids": ["circle"]}],
        }})
        response = assert_atomic_rejection(client, url, project, "create_feature", {"feature": {
            "feature_id": "target-hole", "name": "目标板通用孔", "type": "hole", "depends_on": ["part-blank"],
            "target_definition_id": definition["definition_id"],
            "parameters": {"sketch_id": "target-hole-profile", "length": 0.5, "reverse": True},
        }}, 422, "invalid_parameters")
        assert "only sheet metal features" in response.text
