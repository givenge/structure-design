from hashlib import sha256
import math
import shutil
import subprocess

import cadquery as cq
import pytest
from fastapi.testclient import TestClient

from app.cad import build_geometry
from app.drawing import _step_dimension_annotations
from app.main import create_app
from auth_helpers import login
from test_json_topology_origin import exported_document
from test_template_references import definition_id, template_root
from test_topology_references import change, face_annotation, face_datum, saved_shape


def boss_project(client, draft=0):
    project, url = template_root(client, "shell", draft)
    project = change(client, url, project, "create_feature", {"feature": {
        "feature_id": "boss", "name": "孔柱", "type": "boss", "depends_on": ["shell"],
        "parameters": {"x": 20, "y": 15, "height": 8, "outer_diameter": 8, "hole_diameter": 2},
    }})
    return project, url


def boss_top(project):
    part = next(item for item in project["geometry"]["parts"] if item["kind"] == "manufactured")
    boss = next(item["parameters"] for item in project["features"] if item["feature_id"] == "boss")
    shell = next(item["parameters"] for item in project["features"] if item["feature_id"] == "shell")
    candidates = [item for item in part["topology_refs"] if item["kind"] == "face"
                  and item["geometry_type"] == "PLANE" and item["normal"] == [0, 0, 1]
                  and abs(item["point_mm"][2] - shell["floor_thickness"] - boss["height"]) < 1e-6]
    assert len(candidates) == 1
    return part, candidates[0]


def bind_boss_top(client, url, project, hole=True):
    part, top = boss_top(project)
    assert top["source_status"] == "unique" and len(top["source_keys"]) == 1
    datum = face_datum(project, part, top)
    datum["definition_id"] = definition_id(project, part)
    changes = [
        {"tool": "create_datum", "arguments": datum},
        {"tool": "add_drawing_annotation", "arguments": {"annotation": face_annotation(project, part, top)}},
    ]
    if hole:
        changes.extend([
            {"tool": "create_sketch", "arguments": {"sketch": {
                "sketch_id": "boss-top-hole-profile", "name": "孔柱顶面浅孔", "plane": "XY", "origin": [0, 0, 0],
                "datum_definition_id": datum["definition_id"], "datum_id": "tracked-plane",
                "entities": [{"entity_id": "circle", "type": "circle", "center": [2.5, 0], "radius": 0.4}],
                "constraints": [{"kind": "fixed", "entity_ids": ["circle"]}],
            }}},
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": "boss-top-hole", "name": "跟随顶面浅孔", "type": "hole", "depends_on": ["shell"],
                "parameters": {"sketch_id": "boss-top-hole-profile", "length": 0.5, "reverse": True},
            }}},
        ])
    project = change(client, url, project, "apply_design_changes", {
        "idempotency_key": "boss-top-consumers", "changes": changes,
    })
    return project, top["source_keys"][0]


def assert_top_consumers(client, project, key, z, rotated=False):
    _, shape = saved_shape(client, project)
    datum = next(item for definition in project["part_definitions"] for item in definition["datums"]
                 if item["datum_id"] == "tracked-plane")
    assert datum["status"] == "valid", datum["invalid_reason"]
    # Plane attachment preserves the user's in-plane coordinates as its source moves in X/Y.
    assert datum["pose"]["translation_mm"] == pytest.approx([20, 15, z], abs=1e-6)
    assert datum["topology_source"]["source_key"] == key
    assert datum["topology_source"]["design_version"] == project["current_version"]
    world_z = z + 7 if rotated else z
    world_hole = [-10, 19.5] if rotated else [22.5, 15]
    report = next(item for item in project["geometry"]["sketch_reports"] if item["sketch_id"] == "boss-top-hole-profile")
    assert report["plane_frame"]["origin_mm"] == pytest.approx([20, 15, z], abs=1e-6)
    walls = [face for face in shape.Faces() if face.geomType() == "CYLINDER"
             and abs(face.Area() - 0.4 * math.pi) < 1e-6]
    assert len(walls) == 1
    bounds = walls[0].BoundingBox()
    assert [bounds.xmin, bounds.ymin, bounds.zmin, bounds.xmax, bounds.ymax, bounds.zmax] == pytest.approx(
        [world_hole[0] - 0.4, world_hole[1] - 0.4, world_z - 0.5,
         world_hole[0] + 0.4, world_hole[1] + 0.4, world_z], abs=1e-6)
    assert shape.intersect(cq.Solid.makeCylinder(0.3, 0.4, cq.Vector(*world_hole, world_z - 0.45))).Volume() < 1e-7
    part = next(item for item in project["geometry"]["parts"] if item["kind"] == "manufactured")
    followed = [item for item in part["topology_refs"] if item["kind"] == "face" and key in item["source_keys"]]
    assert len(followed) == 1 and followed[0]["source_status"] == "unique"
    boss = next(item["parameters"] for item in project["features"] if item["feature_id"] == "boss")
    center = [5 - boss["y"], -3 + boss["x"]] if rotated else [boss["x"], boss["y"]]
    tops = [face for face in shape.Faces() if face.geomType() == "PLANE" and face.normalAt().z > 0.99
            and abs(face.Center().z - world_z) < 1e-6]
    assert len(tops) == 1
    bounds = tops[0].BoundingBox()
    assert [(bounds.xmin + bounds.xmax) / 2, (bounds.ymin + bounds.ymax) / 2] == pytest.approx(center, abs=1e-6)
    assert followed[0]["point_mm"] == pytest.approx(tops[0].Center().toTuple(), abs=1e-6)
    shell = next(item["parameters"] for item in project["features"] if item["feature_id"] == "shell")
    taper = boss["height"] * math.tan(math.radians(shell["draft_angle"]))
    assert sorted(edge.radius() for edge in tops[0].Edges() if edge.geomType() == "CIRCLE") == pytest.approx(
        [0.4, boss["hole_diameter"] / 2 + taper, boss["outer_diameter"] / 2 - taper], abs=1e-7)
    assert followed[0]["point_mm"][2] == pytest.approx(world_z, abs=1e-6)
    annotation = project["drawing_annotations"][0]
    assert annotation["brep_source_key"] == key
    assert annotation["brep_design_version"] == project["current_version"]
    pages, statuses = _step_dimension_annotations(project, shape)
    assert len(pages) == 1 and "同版 STEP 唯一映射" in statuses["top-face-position"]
    assert pages[0]["reference"] == followed[0]


def test_boss_top_datum_hole_and_drawing_follow_dimensions_and_json(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = boss_project(client)
        part, top = boss_top(project)
        assert top["source_status"] == "unique"
        assert len(top["source_keys"]) == 1
        project, key = bind_boss_top(client, url, project)
        assert_top_consumers(client, project, key, 10)
        path, _ = saved_shape(client, project)
        step_bytes = path.read_bytes()
        version = project["current_version"]
        store = client.app.state.service.store
        snapshot = store.load_raw(project["id"], version)
        project = change(client, url, project, "update_feature_parameters", {
            "feature_id": "boss", "parameters": {"x": 20.4, "y": 15.3, "height": 10,
                                                    "outer_diameter": 9, "hole_diameter": 2.5},
        })
        assert_top_consumers(client, project, key, 12)
        project = change(client, url, project, "update_feature_parameters", {
            "feature_id": "shell", "parameters": {"floor_thickness": 3, "draft_angle": 1},
        })
        assert_top_consumers(client, project, key, 13)
        project = change(client, url, project, "update_part_instance_pose", {
            "instance_id": "shell", "pose": {"translation_mm": [5, -3, 7],
                                               "rotation_xyzw": [0, 0, math.sqrt(0.5), math.sqrt(0.5)]},
        })
        assert_top_consumers(client, project, key, 13, rotated=True)
        response = client.post("/api/v1/projects/imports/json", json=exported_document(client, project))
        assert response.status_code == 200, response.text
        imported = response.json()
        assert_top_consumers(client, imported, key, 13, rotated=True)
        imported = change(client, f"/api/v1/projects/{imported['id']}", imported, "update_feature_parameters", {
            "feature_id": "boss", "parameters": {"height": 11},
        })
        assert_top_consumers(client, imported, key, 14, rotated=True)
        response = client.get(f"/api/v1/projects/{imported['id']}/export/pdf?version={imported['current_version']}")
        assert response.status_code == 200, response.text
        assert response.content.startswith(b"%PDF-")
        pdf_path = tmp_path / "boss-top-following.pdf"
        pdf_path.write_bytes(response.content)
        pdftotext = shutil.which("pdftotext")
        if pdftotext:
            pdf_text = subprocess.run([pdftotext, "-layout", str(pdf_path), "-"],
                                      check=True, capture_output=True, text=True, timeout=30).stdout
            annotation = imported["drawing_annotations"][0]
            reference = next(item for part in imported["geometry"]["parts"] for item in part["topology_refs"]
                             if item["reference_id"] == annotation["brep_reference_id"])
            assert "目标参考坐标" in pdf_text and annotation["brep_reference_id"] in pdf_text
            assert annotation["source_reference"] in pdf_text
            assert all(f"{axis} {value:.3f}" in pdf_text for axis, value in zip("XYZ", reference["point_mm"]))
        assert path.read_bytes() == step_bytes
        assert store.load_raw(project["id"], version) == snapshot
        historical = client.get(f"{url}/versions/{version}").json()
        assert_top_consumers(client, historical, key, 10)


def boss_bore(project):
    part = next(item for item in project["geometry"]["parts"] if item["kind"] == "manufactured")
    boss = next(item["parameters"] for item in project["features"] if item["feature_id"] == "boss")
    walls = [item for item in part["topology_refs"] if item["kind"] == "face"
             and item["geometry_type"] in ("CYLINDER", "CONE")
             and math.dist(item["point_mm"][:2], [boss["x"], boss["y"]]) < 1e-6]
    assert len(walls) == 2
    return part, min(walls, key=lambda item: item["area_mm2"])


def assert_bore_drawing(client, project, key):
    part, bore = boss_bore(project)
    assert bore["source_status"] == "unique" and bore["source_keys"] == [key]
    _, shape = saved_shape(client, project)
    annotation = project["drawing_annotations"][0]
    assert annotation["brep_source_key"] == key
    assert annotation["brep_design_version"] == project["current_version"]
    pages, statuses = _step_dimension_annotations(project, shape)
    assert len(pages) == 1 and "同版 STEP 唯一映射" in statuses["top-face-position"]
    assert pages[0]["reference"] == bore
    boss = next(item["parameters"] for item in project["features"] if item["feature_id"] == "boss")
    shell = next(item["parameters"] for item in project["features"] if item["feature_id"] == "shell")
    taper = boss["height"] * math.tan(math.radians(shell["draft_angle"]))
    geometry_type = "CONE" if taper else "CYLINDER"
    assert bore["geometry_type"] == geometry_type
    inner_bottom, inner_top = boss["hole_diameter"] / 2, boss["hole_diameter"] / 2 + taper
    step_walls = [face for face in shape.Faces() if face.geomType() == geometry_type
                  and math.dist(face.Center().toTuple()[:2], [boss["x"], boss["y"]]) < 1e-6]
    inner = min(step_walls, key=lambda face: face.BoundingBox().xlen)
    assert sorted(edge.radius() for edge in inner.Edges() if edge.geomType() == "CIRCLE") == pytest.approx(
        [inner_bottom, inner_top], abs=1e-7)
    assert inner.BoundingBox().zmin == pytest.approx(shell["floor_thickness"], abs=1e-6)
    assert inner.BoundingBox().zmax == pytest.approx(shell["floor_thickness"] + boss["height"], abs=1e-6)
    assert inner.Area() == pytest.approx(math.pi * (inner_bottom + inner_top) * math.hypot(boss["height"], taper), rel=1e-7)
    bore_check = cq.Solid.makeCylinder(inner_bottom * 0.8, boss["height"] * 0.8,
                                      cq.Vector(boss["x"], boss["y"], shell["floor_thickness"] + 0.1))
    assert shape.intersect(bore_check).Volume() < 1e-7
    assert shape.isInside(cq.Vector(boss["x"], boss["y"], shell["floor_thickness"] - 0.1), 1e-7)


@pytest.mark.parametrize("draft", [0, 1])
def test_boss_inner_wall_drawing_follows_dimensions_and_rejects_plane_datum(tmp_path, draft):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = boss_project(client, draft)
        part, bore = boss_bore(project)
        assert bore["source_status"] == "unique" and len(bore["source_keys"]) == 1
        key = bore["source_keys"][0]
        datum = face_datum(project, part, bore)
        datum["definition_id"] = definition_id(project, part)
        store = client.app.state.service.store
        snapshot, versions = store.load_raw(project["id"]), store.versions(project["id"])
        response = client.post(f"{url}/tools", json={
            "tool": "create_datum", "expected_version": project["current_version"], "arguments": datum,
        })
        assert response.status_code == 422 and response.json()["detail"]["code"] == "invalid_datum_reference", response.text
        assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
        project = change(client, url, project, "add_drawing_annotation", {
            "annotation": face_annotation(project, part, bore),
        })
        assert_bore_drawing(client, project, key)
        path, _ = saved_shape(client, project)
        step_bytes = path.read_bytes()
        version = project["current_version"]
        snapshot = store.load_raw(project["id"], version)
        project = change(client, url, project, "update_feature_parameters", {
            "feature_id": "boss", "parameters": {"x": 21, "y": 16, "height": 9,
                                                    "outer_diameter": 9, "hole_diameter": 2.4},
        })
        assert_bore_drawing(client, project, key)
        project = change(client, url, project, "update_feature_parameters", {
            "feature_id": "shell", "parameters": {"floor_thickness": 3, "draft_angle": 1 - draft},
        })
        assert_bore_drawing(client, project, key)
        response = client.post("/api/v1/projects/imports/json", json=exported_document(client, project))
        assert response.status_code == 200, response.text
        imported = response.json()
        assert_bore_drawing(client, imported, key)
        imported = change(client, f"/api/v1/projects/{imported['id']}", imported, "update_feature_parameters", {
            "feature_id": "boss", "parameters": {"hole_diameter": 3},
        })
        assert_bore_drawing(client, imported, key)
        assert path.read_bytes() == step_bytes
        assert store.load_raw(project["id"], version) == snapshot


@pytest.mark.parametrize("recreate", [False, True])
@pytest.mark.parametrize("consumer", [False, True])
def test_boss_author_disappearance_or_recreation_invalidates_or_rolls_back(tmp_path, recreate, consumer):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = boss_project(client)
        project, key = bind_boss_top(client, url, project, hole=consumer)
        path, original = saved_shape(client, project)
        original_bytes = path.read_bytes()
        annotation = project["drawing_annotations"][0].copy()
        store = client.app.state.service.store
        snapshot, versions = store.load_raw(project["id"]), store.versions(project["id"])
        files = {item: sha256(item.read_bytes()).hexdigest() for item in store.artifacts.rglob("*") if item.is_file()}
        changes = [{"tool": "delete_feature", "arguments": {"feature_id": "boss", "confirm": True}}]
        if recreate:
            boss = next(item for item in project["features"] if item["feature_id"] == "boss")
            changes.append({"tool": "create_feature", "arguments": {"feature": {
                field: boss[field] for field in ("feature_id", "name", "type", "parameters", "depends_on")
            }}})
        response = client.post(f"{url}/tools", json={
            "tool": "apply_design_changes", "expected_version": project["current_version"], "arguments": {
                "idempotency_key": "replace-boss-author", "changes": changes,
            },
        })
        if consumer:
            assert response.status_code == 422 and response.json()["detail"]["code"] == "geometry_failure", response.text
            assert "missing" in response.text and "boss-top-hole" in response.text
            assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
            assert {item: sha256(item.read_bytes()).hexdigest() for item in store.artifacts.rglob("*") if item.is_file()} == files
        else:
            assert response.status_code == 200, response.text
            changed = response.json()["project"]
            _, shape = saved_shape(client, changed)
            assert not any(key in item["source_keys"] for part in changed["geometry"]["parts"] for item in part["topology_refs"])
            datum = next(item for definition in changed["part_definitions"] for item in definition["datums"]
                         if item["datum_id"] == "tracked-plane")
            assert datum["status"] == "invalid"
            assert changed["drawing_annotations"][0] == annotation
            assert "missing" in " ".join(changed["geometry"]["diagnostics"])
            pages, statuses = _step_dimension_annotations(changed, shape)
            assert pages == [] and f"旧修订 v{project['current_version']}" in statuses["top-face-position"]
            if recreate:
                assert shape.Volume() == pytest.approx(original.Volume(), rel=1e-7)
                assert boss_top(changed)[1]["source_status"] == "unique"
        assert path.read_bytes() == original_bytes
        assert store.load_raw(project["id"], project["current_version"]) == snapshot
        historical = client.get(f"{url}/versions/{project['current_version']}").json()
        pages, statuses = _step_dimension_annotations(historical, original)
        assert len(pages) == 1 and "同版 STEP 唯一映射" in statuses["top-face-position"]
