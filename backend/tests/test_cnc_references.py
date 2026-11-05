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
from test_step_import import _upload
from test_template_references import definition_id, template_root
from test_topology_references import change, face_annotation, face_datum, saved_shape


def feature(project, feature_id="machining"):
    return next(item for item in project["features"] if item["feature_id"] == feature_id)


def cnc_project(client, tmp_path, kind="pocket", targeted=False):
    if targeted:
        source_path = tmp_path / "cnc-source.step"
        cq.exporters.export(cq.Solid.makeBox(40, 30, 20), str(source_path))
        source = source_path.read_bytes()
        response = _upload(client, source, "cnc-source.step")
        assert response.status_code == 200, response.text
        project = response.json()
        url = f"/api/v1/projects/{project['id']}"
        target = next(item for item in project["part_definitions"] if item["source_has_geometry"])
        material = next(item for item in client.get("/api/v1/catalog/materials").json()
                        if item["process"] == "cnc")
        project = change(client, url, project, "update_part_manufacturing", {
            "definition_id": target["definition_id"], "material_id": material["material_id"],
        })
        imported = project["step_imports"][0]
        assert imported["sha256"] == sha256(source).hexdigest() and imported["size"] == len(source)
        directory = client.app.state.service.store.artifact_dir(project["id"], project["current_version"])
        assert (directory / imported["file_name"]).read_bytes() == source
        context = {"depends_on": [], "target_definition_id": target["definition_id"]}
    else:
        project, url = template_root(client, "stock")
        context = {"depends_on": ["stock"]}
    parameters = ({"x": 8, "y": 8, "length": 16, "width": 12, "depth": 6,
                   "corner_radius": 2, "tool_diameter": 4, "tool_length": 20, "min_wall_thickness": 2}
                  if kind == "pocket" else
                  {"x": 20, "y": 15, "hole_diameter": 4, "depth": 12, "tool_length": 20,
                   "counterbore_diameter": 10, "counterbore_depth": 3, "min_edge_distance": 2})
    project = change(client, url, project, "create_feature", {"feature": {
        "feature_id": "machining", "name": "来源加工面", "type": kind, "parameters": parameters, **context,
    }})
    return project, url


def cnc_scope(project):
    item = feature(project)
    origin = [item[field] for field in ("feature_id", "type", "created_at")]
    if item["target_definition_id"]:
        target = next(part for part in project["part_definitions"]
                      if part["definition_id"] == item["target_definition_id"])
        imported = next(source for source in project["step_imports"] if source["import_id"] == target["import_id"])
        root = ["step", imported["sha256"], imported["import_id"], imported["assumed_unit"], target["source_node_id"]]
    else:
        root = [feature(project, "stock")[field] for field in ("feature_id", "type", "created_at")]
    return [origin, root] + (["counter"] if item["type"] == "counterbore" else [])


def cnc_face(project, role="Bottom", scope=None):
    key = topology.source_key("template", scope or cnc_scope(project), "face", role)
    part = next(item for item in project["geometry"]["parts"] if item["kind"] == "manufactured")
    faces = [item for item in part["topology_refs"] if item["kind"] == "face" and key in item["source_keys"]]
    assert len(faces) == 1 and faces[0]["source_status"] == "unique" and faces[0]["selectable"]
    return part, faces[0]


def cnc_datum(project):
    return next(item for definition in project["part_definitions"] for item in definition["datums"]
                if item["datum_id"] == "tracked-plane")


def bind_machining_face(client, url, project, consumer=False):
    part, face = cnc_face(project)
    assert face["geometry_type"] == "PLANE" and face["normal"] == [0, 0, 1]
    datum = face_datum(project, part, face)
    datum["definition_id"] = definition_id(project, part)
    datum["datum"]["pose"]["translation_mm"] = face["point_mm"].copy()
    if feature(project)["type"] == "counterbore":
        # The centroid of the annulus lies in the drill opening; place the shallow hole on the ring.
        datum["datum"]["pose"]["translation_mm"][0] += 3.5
    local_xy = datum["datum"]["pose"]["translation_mm"][:2]
    changes = [
        {"tool": "create_datum", "arguments": datum},
        {"tool": "add_drawing_annotation", "arguments": {"annotation": face_annotation(project, part, face)}},
        {"tool": "create_sketch", "arguments": {"sketch": {
            "sketch_id": "machining-face-profile", "name": "加工面浅孔", "plane": "XY", "origin": [0, 0, 0],
            "datum_definition_id": datum["definition_id"], "datum_id": "tracked-plane",
            "entities": [{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": 0.3}],
            "constraints": [{"kind": "fixed", "entity_ids": ["circle"]}],
        }}},
    ]
    if consumer:
        changes.append({"tool": "create_feature", "arguments": {"feature": {
            "feature_id": "machining-face-hole", "name": "随加工面跟随的浅孔", "type": "hole",
            "target_definition_id": datum["definition_id"], "depends_on": [],
            "parameters": {"sketch_id": "machining-face-profile", "length": 0.5, "reverse": True},
        }}})
    project = change(client, url, project, "apply_design_changes", {
        "idempotency_key": "machining-face-consumers", "changes": changes,
    })
    return project, face["source_keys"][0], local_xy


def assert_machining_consumers(client, project, key, local_xy, consumer=False):
    path, shape = saved_shape(client, project)
    item = feature(project)
    p = item["parameters"]
    height = 20 if item["target_definition_id"] else feature(project, "stock")["parameters"]["height"]
    z = height - p["depth" if item["type"] == "pocket" else "counterbore_depth"]
    datum = cnc_datum(project)
    assert datum["status"] == "valid", datum["invalid_reason"]
    assert datum["pose"]["translation_mm"] == pytest.approx([*local_xy, z], abs=1e-6)
    assert datum["pose"]["rotation_xyzw"] == [0, 0, 0, 1]
    assert datum["topology_source"]["source_key"] == key
    assert datum["topology_source"]["design_version"] == project["current_version"]
    assert datum["topology_source"]["source_plane"]["offset_mm"] == pytest.approx(z, abs=1e-6)
    report = next(item for item in project["geometry"]["sketch_reports"] if item["sketch_id"] == "machining-face-profile")
    assert report["plane_frame"]["origin_mm"] == pytest.approx([*local_xy, z], abs=1e-6)
    _, followed = cnc_face(project)
    assert followed["source_keys"] == [key] and followed["point_mm"][2] == pytest.approx(z, abs=1e-6)
    annotation = project["drawing_annotations"][0]
    assert annotation["brep_source_key"] == key and annotation["brep_design_version"] == project["current_version"]
    pages, statuses = _step_dimension_annotations(project, shape)
    assert len(pages) == 1 and "同版 STEP 唯一映射" in statuses["top-face-position"]
    assert pages[0]["reference"] == followed
    if consumer:
        walls = [face for face in shape.Faces() if face.geomType() == "CYLINDER"
                 and abs(face.Area() - 0.3 * math.pi) < 1e-6]
        assert len(walls) == 1
        box = walls[0].BoundingBox()
        assert [box.xmin, box.ymin, box.zmin, box.xmax, box.ymax, box.zmax] == pytest.approx(
            [local_xy[0] - 0.3, local_xy[1] - 0.3, z - 0.5,
             local_xy[0] + 0.3, local_xy[1] + 0.3, z], abs=1e-6)
        assert shape.intersect(cq.Solid.makeCylinder(0.2, 0.4, cq.Vector(*local_xy, z - 0.45))).Volume() < 1e-7
        assert shape.isInside(cq.Vector(local_xy[0] + 0.6, local_xy[1], z - 0.25), 1e-7)
    if item["target_definition_id"]:
        exported = project["geometry"]["part_cnc_exports"]
        assert len(exported) == 1 and exported[0]["design_version"] == project["current_version"]
        assert exported[0]["definition_id"] == item["target_definition_id"]
        part_path = path.parent / exported[0]["file_name"]
        assert exported[0]["sha256"] == sha256(part_path.read_bytes()).hexdigest()
        part_shape = cq.importers.importStep(str(part_path)).val()
        assert part_shape.isValid() and part_shape.Volume() == pytest.approx(shape.Volume(), rel=1e-7)
        imported = project["step_imports"][0]
        assert sha256((path.parent / imported["file_name"]).read_bytes()).hexdigest() == imported["sha256"]
    assert project["geometry"]["design_version"] == project["current_version"]
    assert all(check["design_version"] == project["current_version"] for check in project["checks"])
    return shape


@pytest.mark.parametrize("kind", ["pocket", "counterbore"])
@pytest.mark.parametrize("targeted", [False, True])
def test_cnc_bottom_or_ring_datum_sketch_hole_drawing_follow_dimensions_and_json(tmp_path, kind, targeted):
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        project, url = cnc_project(client, tmp_path, kind, targeted)
        saved_shape(client, project)
        project, key, local_xy = bind_machining_face(client, url, project, consumer=targeted)
        assert_machining_consumers(client, project, key, local_xy, consumer=targeted)
        path, _ = saved_shape(client, project)
        original_bytes, version = path.read_bytes(), project["current_version"]
        store = client.app.state.service.store
        snapshot = store.load_raw(project["id"], version)
        parameters = ({"x": 8.3, "y": 8.2, "length": 17, "width": 13, "depth": 7, "corner_radius": 3}
                      if kind == "pocket" else
                      {"x": 20.2, "y": 15.3, "hole_diameter": 5, "depth": 14,
                       "counterbore_diameter": 12, "counterbore_depth": 4})
        project = change(client, url, project, "update_feature_parameters", {
            "feature_id": "machining", "parameters": parameters,
        })
        assert_machining_consumers(client, project, key, local_xy, consumer=targeted)
        if not targeted:
            project = change(client, url, project, "update_feature_parameters", {
                "feature_id": "stock", "parameters": {"length": 45, "width": 35, "height": 25},
            })
            assert_machining_consumers(client, project, key, local_xy)
        response = client.post("/api/v1/projects/imports/json", json=exported_document(client, project))
        assert response.status_code == 200, response.text
        imported = response.json()
        assert_machining_consumers(client, imported, key, local_xy, consumer=targeted)
        imported = change(client, f"/api/v1/projects/{imported['id']}", imported, "update_feature_parameters", {
            "feature_id": "machining", "parameters": {"depth": 8} if kind == "pocket" else {"counterbore_depth": 5},
        })
        assert_machining_consumers(client, imported, key, local_xy, consumer=targeted)
        if targeted:
            response = client.get(f"/api/v1/projects/{imported['id']}/export/pdf?version={imported['current_version']}")
            assert response.status_code == 200 and response.content.startswith(b"%PDF-"), response.text
            assert response.headers["X-Drawing-Content-SHA256"] == sha256(response.content).hexdigest()
            pdf_path = tmp_path / f"cnc-{kind}-following.pdf"
            pdf_path.write_bytes(response.content)
            pdftotext = shutil.which("pdftotext")
            assert pdftotext, "CNC PDF acceptance requires pdftotext"
            pdf_text = subprocess.run([pdftotext, "-layout", str(pdf_path), "-"],
                                      check=True, capture_output=True, text=True, timeout=30).stdout
            annotation = imported["drawing_annotations"][0]
            _, reference = cnc_face(imported)
            assert "目标参考坐标" in pdf_text and annotation["brep_reference_id"] in pdf_text
            assert annotation["source_reference"] in pdf_text
            assert all(f"{name} {value:.3f}" in pdf_text for name, value in zip("XYZ", reference["point_mm"]))
        assert path.read_bytes() == original_bytes and store.load_raw(project["id"], version) == snapshot
        historical = client.get(f"{url}/versions/{version}").json()
        assert_machining_consumers(client, historical, key, local_xy, consumer=targeted)


def artifact_hashes(store):
    return {item: sha256(item.read_bytes()).hexdigest() for item in store.artifacts.rglob("*") if item.is_file()}


def assert_rejected(client, url, project, tool, arguments, code="invalid_parameters"):
    store = client.app.state.service.store
    snapshot, versions, files = store.load_raw(project["id"]), store.versions(project["id"]), artifact_hashes(store)
    response = client.post(f"{url}/tools", json={
        "tool": tool, "expected_version": project["current_version"], "arguments": arguments,
    })
    assert response.status_code == 422 and response.json()["detail"]["code"] == code, response.text
    assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
    assert artifact_hashes(store) == files
    return response


@pytest.mark.parametrize("operation", ["delete", "recreate", "merge", "split"])
def test_targeted_cnc_pocket_source_loss_rolls_back_real_hole_and_every_artifact(tmp_path, operation):
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        project, url = cnc_project(client, tmp_path, targeted=True)
        project, key, local_xy = bind_machining_face(client, url, project, consumer=True)
        assert_machining_consumers(client, project, key, local_xy, consumer=True)
        if operation in ("merge", "split"):
            parameters = ({"x": 24, "y": 8, "length": 8, "width": 12, "depth": 6, "corner_radius": 2}
                          if operation == "merge" else
                          {"x": 15, "y": 6, "length": 2, "width": 16, "depth": 9, "corner_radius": 0})
            changes = [{"tool": "create_feature", "arguments": {"feature": {
                "feature_id": "second-pocket", "name": "合并或分裂来源底面", "type": "pocket",
                "depends_on": [], "target_definition_id": feature(project)["target_definition_id"],
                "parameters": {**feature(project)["parameters"], **parameters},
            }}}]
        else:
            changes = [{"tool": "delete_feature", "arguments": {"feature_id": "machining", "confirm": True}}]
            if operation == "recreate":
                changes.append({"tool": "create_feature", "arguments": {"feature": {
                    field: feature(project)[field]
                    for field in ("feature_id", "name", "type", "parameters", "depends_on", "target_definition_id")
                }}})
        response = assert_rejected(client, url, project, "apply_design_changes", {
            "idempotency_key": "lose-pocket-source", "changes": changes,
        }, "geometry_failure")
        assert ("ambiguous" if operation in ("merge", "split") else "missing") in response.text
        assert "machining-face-hole" in response.text


@pytest.mark.parametrize("operation", ["delete", "recreate"])
def test_native_cnc_source_loss_invalidates_datum_and_keeps_historical_drawing(tmp_path, operation):
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        project, url = cnc_project(client, tmp_path)
        project, key, _ = bind_machining_face(client, url, project)
        path, original = saved_shape(client, project)
        original_bytes = path.read_bytes()
        store = client.app.state.service.store
        snapshot = store.load_raw(project["id"])
        annotation = project["drawing_annotations"][0].copy()
        changes = [{"tool": "delete_feature", "arguments": {"feature_id": "machining", "confirm": True}}]
        if operation == "recreate":
            changes.append({"tool": "create_feature", "arguments": {"feature": {
                field: feature(project)[field] for field in ("feature_id", "name", "type", "parameters", "depends_on")
            }}})
        changed = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "replace-native-cnc-author", "changes": changes,
        })
        assert cnc_datum(changed)["status"] == "invalid"
        assert "missing" in " ".join(changed["geometry"]["diagnostics"])
        assert changed["drawing_annotations"][0] == annotation
        assert not any(key in item["source_keys"] for part in changed["geometry"]["parts"] for item in part["topology_refs"])
        _, shape = saved_shape(client, changed)
        pages, statuses = _step_dimension_annotations(changed, shape)
        assert pages == [] and f"旧修订 v{project['current_version']}" in statuses["top-face-position"]
        if operation == "recreate":
            assert shape.Volume() == pytest.approx(original.Volume(), rel=1e-7)
            assert cnc_face(changed)[1]["source_keys"] != [key]
        assert path.read_bytes() == original_bytes and store.load_raw(project["id"], project["current_version"]) == snapshot


def test_targeted_counterbore_ring_disappearance_rolls_back_real_hole(tmp_path):
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        project, url = cnc_project(client, tmp_path, "counterbore", targeted=True)
        project, key, local_xy = bind_machining_face(client, url, project, consumer=True)
        assert_machining_consumers(client, project, key, local_xy, consumer=True)
        response = assert_rejected(client, url, project, "update_feature_parameters", {
            "feature_id": "machining", "parameters": {"counterbore_diameter": 0, "counterbore_depth": 0},
        }, "geometry_failure")
        assert "missing" in response.text and "machining-face-hole" in response.text


@pytest.mark.parametrize("targeted", [False, True])
def test_cnc_tool_fail_reports_and_invalid_inputs_preserve_existing_artifacts(tmp_path, targeted):
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        project, url = cnc_project(client, tmp_path, targeted=targeted)
        project, key, local_xy = bind_machining_face(client, url, project, consumer=targeted)
        for parameters in ({"tool_diameter": 0}, {"tool_length": 0}, {"min_wall_thickness": 0}):
            assert_rejected(client, url, project, "update_feature_parameters", {
                "feature_id": "machining", "parameters": parameters,
            })
        if not targeted:
            response = assert_rejected(client, url, project, "create_feature", {"feature": {
                "feature_id": "unsupported-hole", "name": "原生毛坯通用孔", "type": "hole", "depends_on": ["stock"],
                "parameters": {"sketch_id": "machining-face-profile", "length": 0.5, "reverse": True},
            }})
            assert "only dependent pocket and counterbore" in response.text
        _, original = saved_shape(client, project)
        project = change(client, url, project, "update_feature_parameters", {
            "feature_id": "machining", "parameters": {"tool_diameter": 20, "tool_length": 1},
        })
        shape = assert_machining_consumers(client, project, key, local_xy, consumer=targeted)
        assert shape.Volume() == pytest.approx(original.Volume(), rel=1e-7)
        prefix = "cnc.part_pocket_" if targeted else "cnc.pocket_"
        for suffix in ("tool_reach", "internal_corner"):
            assert next(check for check in project["checks"]
                        if check["rule_id"] == prefix + suffix and "machining" in check["feature_ids"])["status"] == "fail"


def test_counterbore_curved_wall_cannot_be_a_plane_datum(tmp_path):
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        project, url = cnc_project(client, tmp_path, "counterbore", targeted=True)
        scope = cnc_scope(project)
        for suffix in ("drill", "counter"):
            part, wall = cnc_face(project, "Side", [*scope[:2], suffix])
            assert wall["geometry_type"] == "CYLINDER"
            datum = face_datum(project, part, wall)
            datum["definition_id"] = definition_id(project, part)
            response = assert_rejected(client, url, project, "create_datum", datum, "invalid_datum_reference")
            assert "平面" in response.text
