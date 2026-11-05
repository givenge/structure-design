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
from test_template_references import definition_id, horizontal_face, template_root
from test_topology_references import change, face_annotation, face_datum, saved_shape


def rib_project(client, axis="x", draft=0):
    project, url = template_root(client, "shell", draft)
    project = change(client, url, project, "create_feature", {"feature": {
        "feature_id": "rib", "name": "加强筋", "type": "rib", "depends_on": ["shell"],
        "parameters": {"x": 12, "y": 10, "length": 12, "thickness": 3, "height": 8, "axis": axis},
    }})
    return project, url


def rib_datum(project):
    return next(item for definition in project["part_definitions"] for item in definition["datums"]
                if item["datum_id"] == "tracked-plane")


def bind_rib_face(client, url, project, part, face, hole=True, rotation=None):
    assert face["source_status"] == "unique" and len(face["source_keys"]) == 1
    datum = face_datum(project, part, face, rotation)
    datum["definition_id"] = definition_id(project, part)
    changes = [
        {"tool": "create_datum", "arguments": datum},
        {"tool": "add_drawing_annotation", "arguments": {"annotation": face_annotation(project, part, face)}},
    ]
    if hole:
        changes.extend([
            {"tool": "create_sketch", "arguments": {"sketch": {
                "sketch_id": "rib-top-hole-profile", "name": "加强筋顶面浅孔", "plane": "XY", "origin": [0, 0, 0],
                "datum_definition_id": datum["definition_id"], "datum_id": "tracked-plane",
                "entities": [{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": 0.3}],
                "constraints": [{"kind": "fixed", "entity_ids": ["circle"]}],
            }}},
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": "rib-top-hole", "name": "跟随筋顶面的浅孔", "type": "hole", "depends_on": ["shell"],
                "parameters": {"sketch_id": "rib-top-hole-profile", "length": 0.5, "reverse": True},
            }}},
        ])
    project = change(client, url, project, "apply_design_changes", {
        "idempotency_key": "rib-face-consumers", "changes": changes,
    })
    return project, face["source_keys"][0]


def assert_rib_top_consumers(client, project, key, local_xy, rotated=False):
    _, shape = saved_shape(client, project)
    rib = next(item["parameters"] for item in project["features"] if item["feature_id"] == "rib")
    shell = next(item["parameters"] for item in project["features"] if item["feature_id"] == "shell")
    z = shell["floor_thickness"] + rib["height"]
    datum = rib_datum(project)
    assert datum["status"] == "valid", datum["invalid_reason"]
    # A plane source follows normal distance; the user's in-plane coordinates stay fixed.
    assert datum["pose"]["translation_mm"] == pytest.approx([*local_xy, z], abs=1e-6)
    assert datum["pose"]["rotation_xyzw"] == pytest.approx([0, 0, 0, 1], abs=1e-6)
    source = datum["topology_source"]
    assert source["source_key"] == key and source["design_version"] == project["current_version"]
    assert source["source_plane"]["normal"] == pytest.approx([0, 0, 1], abs=1e-6)
    assert source["source_plane"]["offset_mm"] == pytest.approx(z, abs=1e-6)
    report = next(item for item in project["geometry"]["sketch_reports"] if item["sketch_id"] == "rib-top-hole-profile")
    assert report["plane_frame"]["origin_mm"] == pytest.approx([*local_xy, z], abs=1e-6)
    world_xy = [5 - local_xy[1], -3 + local_xy[0]] if rotated else local_xy
    world_z = z + 7 if rotated else z
    walls = [face for face in shape.Faces() if face.geomType() == "CYLINDER"
             and abs(face.Area() - 0.3 * math.pi) < 1e-6]
    assert len(walls) == 1
    bounds = walls[0].BoundingBox()
    assert [bounds.xmin, bounds.ymin, bounds.zmin, bounds.xmax, bounds.ymax, bounds.zmax] == pytest.approx(
        [world_xy[0] - 0.3, world_xy[1] - 0.3, world_z - 0.5,
         world_xy[0] + 0.3, world_xy[1] + 0.3, world_z], abs=1e-6)
    assert shape.intersect(cq.Solid.makeCylinder(0.2, 0.4, cq.Vector(*world_xy, world_z - 0.45))).Volume() < 1e-7
    assert shape.isInside(cq.Vector(world_xy[0] + 0.6, world_xy[1], world_z - 0.25), 1e-7)
    dx, dy = (rib["length"], rib["thickness"]) if rib["axis"] == "x" else (rib["thickness"], rib["length"])
    taper = rib["height"] * math.tan(math.radians(shell["draft_angle"]))
    local_bounds = [rib["x"] + taper, rib["y"] + taper,
                    rib["x"] + dx - taper, rib["y"] + dy - taper]
    expected = ([5 - local_bounds[3], -3 + local_bounds[0],
                 5 - local_bounds[1], -3 + local_bounds[2]] if rotated else local_bounds)
    tops = [face for face in shape.Faces() if face.geomType() == "PLANE" and face.normalAt().z > 0.99
            and abs(face.Center().z - world_z) < 1e-6]
    assert len(tops) == 1
    bounds = tops[0].BoundingBox()
    assert [bounds.xmin, bounds.ymin, bounds.xmax, bounds.ymax] == pytest.approx(expected, abs=1e-6)
    part = next(item for item in project["geometry"]["parts"] if item["kind"] == "manufactured")
    followed = [item for item in part["topology_refs"] if item["kind"] == "face" and key in item["source_keys"]]
    assert len(followed) == 1 and followed[0]["source_status"] == "unique"
    assert followed[0]["point_mm"] == pytest.approx(tops[0].Center().toTuple(), abs=1e-6)
    annotation = project["drawing_annotations"][0]
    assert annotation["brep_source_key"] == key and annotation["brep_design_version"] == project["current_version"]
    pages, statuses = _step_dimension_annotations(project, shape)
    assert len(pages) == 1 and "同版 STEP 唯一映射" in statuses["top-face-position"]
    assert pages[0]["reference"] == followed[0]


@pytest.mark.parametrize("axis", ["x", "y"])
def test_rib_top_has_unique_author_source(tmp_path, axis):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = rib_project(client, axis)
        part, top = horizontal_face(project, 10)
        assert top["source_status"] == "unique"
        assert len(top["source_keys"]) == 1
        local_xy = top["point_mm"][:2]
        project, key = bind_rib_face(client, url, project, part, top)
        assert_rib_top_consumers(client, project, key, local_xy)
        path, _ = saved_shape(client, project)
        step_bytes = path.read_bytes()
        version = project["current_version"]
        store = client.app.state.service.store
        snapshot = store.load_raw(project["id"], version)
        project = change(client, url, project, "update_feature_parameters", {
            "feature_id": "rib", "parameters": {"x": 12.3, "y": 10.2, "length": 14, "thickness": 3.5, "height": 9},
        })
        assert_rib_top_consumers(client, project, key, local_xy)
        project = change(client, url, project, "update_feature_parameters", {
            "feature_id": "shell", "parameters": {"floor_thickness": 3, "draft_angle": 1},
        })
        assert_rib_top_consumers(client, project, key, local_xy)
        project = change(client, url, project, "update_part_instance_pose", {
            "instance_id": "shell", "pose": {"translation_mm": [5, -3, 7],
                                               "rotation_xyzw": [0, 0, math.sqrt(0.5), math.sqrt(0.5)]},
        })
        assert_rib_top_consumers(client, project, key, local_xy, rotated=True)
        response = client.post("/api/v1/projects/imports/json", json=exported_document(client, project))
        assert response.status_code == 200, response.text
        imported = response.json()
        assert_rib_top_consumers(client, imported, key, local_xy, rotated=True)
        imported = change(client, f"/api/v1/projects/{imported['id']}", imported, "apply_design_changes", {
            "idempotency_key": "imported-rib-edit", "changes": [
                {"tool": "update_feature_parameters", "arguments": {"feature_id": "rib", "parameters": {"height": 10}}},
                {"tool": "update_feature_parameters", "arguments": {"feature_id": "shell", "parameters": {"draft_angle": 0}}},
            ],
        })
        assert_rib_top_consumers(client, imported, key, local_xy, rotated=True)
        if axis == "x":
            response = client.get(f"/api/v1/projects/{imported['id']}/export/pdf?version={imported['current_version']}")
            assert response.status_code == 200, response.text
            assert response.content.startswith(b"%PDF-")
            pdf_path = tmp_path / "rib-top-following.pdf"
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
                assert all(f"{name} {value:.3f}" in pdf_text for name, value in zip("XYZ", reference["point_mm"]))
        assert path.read_bytes() == step_bytes
        assert store.load_raw(project["id"], version) == snapshot
        historical = client.get(f"{url}/versions/{version}").json()
        assert_rib_top_consumers(client, historical, key, local_xy)


@pytest.mark.parametrize("axis", ["x", "y"])
@pytest.mark.parametrize("consumer", [False, True])
def test_rib_side_datum_follows_plane_distance_and_rejects_bspline_draft(tmp_path, axis, consumer):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = rib_project(client, axis)
        part = project["geometry"]["parts"][0]
        narrow = 1 if axis == "x" else 0
        side = next(item for item in part["topology_refs"] if item["kind"] == "face"
                    and item["geometry_type"] == "PLANE" and item["normal"][narrow] < -0.99
                    and 2 < item["point_mm"][2] < 10 and 10 <= item["point_mm"][narrow] <= 12)
        rotation = [math.sqrt(0.5), 0, 0, math.sqrt(0.5)] if axis == "x" else [0, -math.sqrt(0.5), 0, math.sqrt(0.5)]
        original_origin = side["point_mm"]
        project, key = bind_rib_face(client, url, project, part, side, hole=consumer, rotation=rotation)
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "rib-side-dimensions", "changes": [
                {"tool": "update_feature_parameters", "arguments": {"feature_id": "rib", "parameters": {
                    "x": 13, "y": 11, "height": 9, "length": 14, "thickness": 3.5}}},
                {"tool": "update_feature_parameters", "arguments": {"feature_id": "shell", "parameters": {
                    "floor_thickness": 3}}},
            ],
        })
        path, original = saved_shape(client, project)
        datum = rib_datum(project)
        assert datum["status"] == "valid", datum["invalid_reason"]
        expected = original_origin.copy()
        expected[narrow] = 11 if axis == "x" else 13
        assert datum["pose"]["translation_mm"] == pytest.approx(expected, abs=1e-6)
        assert datum["pose"]["rotation_xyzw"] == pytest.approx(rotation, abs=1e-6)
        source = datum["topology_source"]
        assert source["source_key"] == key and source["design_version"] == project["current_version"]
        followed = next(item for part in project["geometry"]["parts"] for item in part["topology_refs"]
                        if item["kind"] == "face" and item["source_keys"] == [key])
        plane = source["source_plane"]
        assert followed["geometry_type"] == "PLANE" and followed["source_status"] == "unique"
        assert plane["normal"] == pytest.approx(followed["normal"], abs=1e-6)
        assert plane["offset_mm"] == pytest.approx(sum(a * b for a, b in zip(followed["normal"], followed["point_mm"])), abs=1e-6)
        assert sum(a * b for a, b in zip(plane["normal"], datum["pose"]["translation_mm"])) == pytest.approx(plane["offset_mm"], abs=1e-6)
        if consumer:
            normal = cq.Vector(*plane["normal"])
            check = cq.Solid.makeCylinder(0.2, 0.4, cq.Vector(*expected) - normal * 0.45, normal)
            assert original.intersect(check).Volume() < 1e-7
            assert len([face for face in original.Faces() if face.geomType() == "CYLINDER"
                        and abs(face.Area() - 0.3 * math.pi) < 1e-6]) == 1
        store = client.app.state.service.store
        version = project["current_version"]
        snapshot, versions = store.load_raw(project["id"]), store.versions(project["id"])
        original_bytes = path.read_bytes()
        files = {item: sha256(item.read_bytes()).hexdigest() for item in store.artifacts.rglob("*") if item.is_file()}
        response = client.post(f"{url}/tools", json={
            "tool": "update_feature_parameters", "expected_version": version,
            "arguments": {"feature_id": "shell", "parameters": {"draft_angle": 1}},
        })
        if consumer:
            assert response.status_code == 422 and response.json()["detail"]["code"] == "geometry_failure", response.text
            assert "rib-top-hole" in response.text and "不再是平面" in response.text
            assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
            assert {item: sha256(item.read_bytes()).hexdigest() for item in store.artifacts.rglob("*") if item.is_file()} == files
        else:
            assert response.status_code == 200, response.text
            project = response.json()["project"]
            _, shape = saved_shape(client, project)
            followed = next(item for part in project["geometry"]["parts"] for item in part["topology_refs"]
                            if item["kind"] == "face" and item["source_keys"] == [key])
            assert followed["geometry_type"] == "BSPLINE" and followed["source_status"] == "unique"
            assert rib_datum(project)["status"] == "invalid"
            assert "无法唯一恢复" in rib_datum(project)["invalid_reason"]
            assert "missing" in rib_datum(project)["invalid_reason"]
            assert "不再是平面" in rib_datum(project)["invalid_reason"]
            assert "ambiguous" not in rib_datum(project)["invalid_reason"]
            assert rib_datum(project)["pose"] == datum["pose"]
            pages, statuses = _step_dimension_annotations(project, shape)
            assert len(pages) == 1 and pages[0]["reference"] == followed
            assert "同版 STEP 唯一映射" in statuses["top-face-position"]
            new_datum = face_datum(project, project["geometry"]["parts"][0], followed, rotation)
            new_datum["definition_id"] = definition_id(project, project["geometry"]["parts"][0])
            new_datum["datum"]["datum_id"] = "drafted-side"
            rejected = client.post(f"{url}/tools", json={
                "tool": "create_datum", "expected_version": project["current_version"], "arguments": new_datum,
            })
            assert rejected.status_code == 422 and rejected.json()["detail"]["code"] == "invalid_datum_reference", rejected.text
            project = change(client, url, project, "update_feature_parameters", {
                "feature_id": "shell", "parameters": {"draft_angle": 0},
            })
            part = project["geometry"]["parts"][0]
            side = next(item for item in part["topology_refs"] if item["kind"] == "face" and item["source_keys"] == [key])
            assert side["geometry_type"] == "PLANE" and side["source_status"] == "unique"
            # Invalid datums require explicit reselection even when their old role becomes planar again.
            assert rib_datum(project)["status"] == "invalid"
            reselection = face_datum(project, part, side, rotation)
            reselection["definition_id"] = definition_id(project, part)
            reselection["datum"]["pose"] = datum["pose"]
            project = change(client, url, project, "update_datum", reselection)
            assert rib_datum(project)["status"] == "valid"
            assert rib_datum(project)["pose"] == datum["pose"]
            assert rib_datum(project)["topology_source"]["source_key"] == key
        assert path.read_bytes() == original_bytes and store.load_raw(project["id"], version) == snapshot
        historical = client.get(f"{url}/versions/{version}").json()
        pages, statuses = _step_dimension_annotations(historical, original)
        assert len(pages) == 1 and "同版 STEP 唯一映射" in statuses["top-face-position"]


@pytest.mark.parametrize("mutation", ["delete", "recreate", "merge"])
@pytest.mark.parametrize("consumer", [False, True])
def test_rib_author_loss_or_coplanar_merge_invalidates_or_rolls_back(tmp_path, mutation, consumer):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = rib_project(client)
        part, top = horizontal_face(project, 10)
        project, key = bind_rib_face(client, url, project, part, top, hole=consumer)
        path, original = saved_shape(client, project)
        original_bytes = path.read_bytes()
        annotation = project["drawing_annotations"][0].copy()
        store = client.app.state.service.store
        snapshot, versions = store.load_raw(project["id"]), store.versions(project["id"])
        files = {item: sha256(item.read_bytes()).hexdigest() for item in store.artifacts.rglob("*") if item.is_file()}
        rib = next(item for item in project["features"] if item["feature_id"] == "rib")
        authored = {field: rib[field] for field in ("feature_id", "name", "type", "parameters", "depends_on")}
        changes = []
        if mutation == "merge":
            authored.update(feature_id="adjacent-rib", parameters={**rib["parameters"], "x": 24})
            changes.append({"tool": "create_feature", "arguments": {"feature": authored}})
        else:
            changes.append({"tool": "delete_feature", "arguments": {"feature_id": "rib", "confirm": True}})
            if mutation == "recreate":
                changes.append({"tool": "create_feature", "arguments": {"feature": authored}})
        response = client.post(f"{url}/tools", json={
            "tool": "apply_design_changes", "expected_version": project["current_version"], "arguments": {
                "idempotency_key": f"rib-author-{mutation}", "changes": changes,
            },
        })
        reason = "ambiguous" if mutation == "merge" else "missing"
        if consumer:
            assert response.status_code == 422 and response.json()["detail"]["code"] == "geometry_failure", response.text
            assert reason in response.text and "rib-top-hole" in response.text
            assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
            assert {item: sha256(item.read_bytes()).hexdigest() for item in store.artifacts.rglob("*") if item.is_file()} == files
        else:
            assert response.status_code == 200, response.text
            changed = response.json()["project"]
            _, shape = saved_shape(client, changed)
            refs = [item for part in changed["geometry"]["parts"] for item in part["topology_refs"]
                    if item["kind"] == "face" and key in item["source_keys"]]
            if mutation == "merge":
                assert len(refs) == 1 and refs[0]["source_status"] == "ambiguous"
                assert shape.Volume() > original.Volume()
            else:
                assert refs == []
            assert rib_datum(changed)["status"] == "invalid"
            assert changed["drawing_annotations"][0] == annotation
            assert reason in " ".join(changed["geometry"]["diagnostics"])
            pages, statuses = _step_dimension_annotations(changed, shape)
            assert pages == [] and f"旧修订 v{project['current_version']}" in statuses["top-face-position"]
            if mutation == "recreate":
                assert shape.Volume() == pytest.approx(original.Volume(), rel=1e-7)
                assert horizontal_face(changed, 10)[1]["source_status"] == "unique"
        assert path.read_bytes() == original_bytes
        assert store.load_raw(project["id"], project["current_version"]) == snapshot
        historical = client.get(f"{url}/versions/{project['current_version']}").json()
        pages, statuses = _step_dimension_annotations(historical, original)
        assert len(pages) == 1 and "同版 STEP 唯一映射" in statuses["top-face-position"]
