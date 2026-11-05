from hashlib import sha256
import math

import cadquery as cq
import pytest
from fastapi.testclient import TestClient

from app.cad import build_geometry
from app.drawing import _step_dimension_annotations
from app.main import create_app
from auth_helpers import login
from test_json_topology_origin import exported_document
from test_topology_references import change, face_annotation, face_datum


def lid_project(client):
    response = client.post("/api/v1/projects", json={"template_id": "blank"})
    assert response.status_code == 200, response.text
    project = response.json()
    url = f"/api/v1/projects/{project['id']}"
    project = change(client, url, project, "apply_design_changes", {
        "idempotency_key": "lid-and-shell", "changes": [
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": "shell", "name": "壳体", "type": "shell", "depends_on": [],
                "parameters": {"length": 150, "width": 100, "height": 40, "wall_thickness": 2,
                               "floor_thickness": 2, "corner_radius": 4, "draft_angle": 1},
            }}},
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": "lid", "name": "盖板", "type": "lid", "depends_on": ["shell"],
                "parameters": {"thickness": 2, "gap": 0.2, "hole_clearance": 0.4},
            }}},
        ],
    })
    return project, url


def lid_top(project):
    part = next(item for item in project["geometry"]["parts"] if item["part_id"] == "lid")
    top = max((item for item in part["topology_refs"] if item["kind"] == "face"
               and item["normal"] == [0, 0, 1]), key=lambda item: item["point_mm"][2])
    return part, top


def bind_lid(client, url, project):
    part, top = lid_top(project)
    assert top["source_status"] == "unique"
    key = top["source_keys"][0]
    datum = face_datum(project, part, top)
    datum["definition_id"] = next(item for item in project["instances"] if item["instance_id"] == "lid")["definition_id"]
    project = change(client, url, project, "apply_design_changes", {
        "idempotency_key": "lid-cap-consumers", "changes": [
            {"tool": "create_datum", "arguments": datum},
            {"tool": "add_drawing_annotation", "arguments": {"annotation": face_annotation(project, part, top)}},
        ],
    })
    return project, key


def lid_step(client, project):
    path = client.app.state.service.store.artifact_dir(project["id"], project["current_version"]) / "model.step"
    shape = cq.importers.importStep(str(path)).val()
    assert shape.isValid() and len(shape.Solids()) == 2
    assert shape.Volume() == pytest.approx(project["geometry"]["exact"]["volume_mm3"], rel=1e-7)
    return path, shape


def assert_lid_consumers(client, project, key, local_z, world_z=None):
    _, shape = lid_step(client, project)
    datum = next(item for definition in project["part_definitions"] for item in definition["datums"]
                 if item["datum_id"] == "tracked-plane")
    assert datum["status"] == "valid", datum["invalid_reason"]
    assert datum["pose"]["translation_mm"][2] == pytest.approx(local_z, abs=1e-6)
    assert datum["topology_source"]["source_key"] == key
    assert datum["topology_source"]["design_version"] == project["current_version"]
    annotation = project["drawing_annotations"][0]
    assert annotation["brep_source_key"] == key
    assert annotation["brep_design_version"] == project["current_version"]
    pages, statuses = _step_dimension_annotations(project, shape)
    assert len(pages) == 1 and "同版 STEP 唯一映射" in statuses["top-face-position"]
    assert pages[0]["reference"]["point_mm"][2] == pytest.approx(local_z if world_z is None else world_z, abs=1e-6)


def test_lid_cap_datum_drawing_follow_shell_lid_pose_and_json_dimensions(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = lid_project(client)
        project, key = bind_lid(client, url, project)
        assert_lid_consumers(client, project, key, 42.2)
        store = client.app.state.service.store
        version = project["current_version"]
        snapshot = store.load_raw(project["id"], version)
        path, _ = lid_step(client, project)
        step_bytes = path.read_bytes()
        project = change(client, url, project, "update_feature_parameters", {
            "feature_id": "shell", "parameters": {"length": 160, "width": 110, "height": 45, "corner_radius": 5},
        })
        assert_lid_consumers(client, project, key, 47.2)
        project = change(client, url, project, "update_feature_parameters", {
            "feature_id": "lid", "parameters": {"thickness": 3, "gap": 0.5},
        })
        assert_lid_consumers(client, project, key, 48.5)
        project = change(client, url, project, "update_part_instance_pose", {
            "instance_id": "lid", "pose": {"translation_mm": [5, -3, 7], "rotation_xyzw": [0, 0, 0, 1]},
        })
        assert_lid_consumers(client, project, key, 48.5, 55.5)
        response = client.post("/api/v1/projects/imports/json", json=exported_document(client, project))
        assert response.status_code == 200, response.text
        imported = response.json()
        assert_lid_consumers(client, imported, key, 48.5, 55.5)
        imported = change(client, f"/api/v1/projects/{imported['id']}", imported, "update_feature_parameters", {
            "feature_id": "lid", "parameters": {"thickness": 4},
        })
        assert_lid_consumers(client, imported, key, 49.5, 56.5)
        assert path.read_bytes() == step_bytes
        assert store.load_raw(project["id"], version) == snapshot
        historical = client.get(f"{url}/versions/{version}").json()
        assert_lid_consumers(client, historical, key, 42.2)


def test_lid_top_source_survives_screw_hole_groove_locator_and_snap_fusion(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = lid_project(client)
        project, key = bind_lid(client, url, project)
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "lid-mating-details", "changes": [
                {"tool": "create_feature", "arguments": {"feature": {
                    "feature_id": "boss", "name": "孔柱", "type": "boss", "depends_on": ["shell"],
                    "parameters": {"x": 10, "y": 10, "height": 8, "outer_diameter": 8, "hole_diameter": 2},
                }}},
                {"tool": "update_feature_parameters", "arguments": {"feature_id": "lid", "parameters": {
                    "seal_groove_width": 1, "seal_groove_depth": 0.5, "seal_groove_inset": 15,
                }}},
                {"tool": "create_feature", "arguments": {"feature": {
                    "feature_id": "locator", "name": "定位销", "type": "locator", "depends_on": ["shell", "lid"],
                    "parameters": {"side": "front", "position": 50, "pin_diameter": 1, "pin_length": 3.5, "clearance": 0.2},
                }}},
                {"tool": "create_feature", "arguments": {"feature": {
                    "feature_id": "snap", "name": "卡扣", "type": "snap_fit", "depends_on": ["shell", "lid"],
                    "parameters": {"side": "back", "position": 75, "beam_width": 6, "beam_thickness": 0.8,
                                   "beam_length": 8, "hook_depth": 1, "hook_height": 1.5,
                                   "hook_overhang": 0.5, "clearance": 0.3},
                }}},
            ],
        })
        assert_lid_consumers(client, project, key, 42.2)
        part, top = lid_top(project)
        assert {"lid", "locator", "snap"} <= set(part["feature_ids"])
        assert top["source_keys"] == [key] and top["source_status"] == "unique"
        _, shape = lid_step(client, project)
        lid = max(shape.Solids(), key=lambda item: item.Center().z)
        assert len(lid.Faces()) > 10
        bore = cq.Solid.makeCylinder(1, 2, cq.Vector(10, 10, 40.2))
        assert lid.intersect(bore).Volume() < 1e-6
        project = change(client, url, project, "update_feature_parameters", {
            "feature_id": "lid", "parameters": {"thickness": 3, "seal_groove_depth": 0.7},
        })
        assert_lid_consumers(client, project, key, 43.2)


def test_lid_bottom_cap_split_by_groove_invalidates_datum_and_keeps_old_drawing(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = lid_project(client)
        part, _ = lid_top(project)
        bottom = next(item for item in part["topology_refs"] if item["kind"] == "face"
                      and item["normal"] == [0, 0, -1] and abs(item["point_mm"][2] - 40.2) < 1e-6)
        assert bottom["source_status"] == "unique"
        key = bottom["source_keys"][0]
        datum = face_datum(project, part, bottom, [1, 0, 0, 0])
        datum["definition_id"] = next(item for item in project["instances"] if item["instance_id"] == "lid")["definition_id"]
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "bottom-cap-consumers", "changes": [
                {"tool": "create_datum", "arguments": datum},
                {"tool": "add_drawing_annotation", "arguments": {"annotation": face_annotation(project, part, bottom)}},
            ],
        })
        annotation = project["drawing_annotations"][0].copy()
        version = project["current_version"]
        store = client.app.state.service.store
        snapshot = store.load_raw(project["id"], version)
        path, original = lid_step(client, project)
        step_bytes = path.read_bytes()
        project = change(client, url, project, "update_feature_parameters", {
            "feature_id": "lid", "parameters": {"seal_groove_width": 1, "seal_groove_depth": 0.5, "seal_groove_inset": 15},
        })
        part, _ = lid_top(project)
        fragments = [item for item in part["topology_refs"] if key in item["source_keys"]]
        assert len(fragments) == 2
        assert all(item["source_status"] == "ambiguous" for item in fragments)
        saved_datum = next(item for definition in project["part_definitions"] for item in definition["datums"]
                           if item["datum_id"] == "tracked-plane")
        assert saved_datum["status"] == "invalid"
        assert project["drawing_annotations"][0] == annotation
        assert "ambiguous" in " ".join(project["geometry"]["diagnostics"])
        _, shape = lid_step(client, project)
        pages, statuses = _step_dimension_annotations(project, shape)
        assert pages == [] and f"旧修订 v{version}" in statuses["top-face-position"]
        historical = client.get(f"{url}/versions/{version}").json()
        pages, statuses = _step_dimension_annotations(historical, original)
        assert len(pages) == 1 and "同版 STEP 唯一映射" in statuses["top-face-position"]
        assert path.read_bytes() == step_bytes
        assert store.load_raw(project["id"], version) == snapshot


def test_lid_groove_bottom_datum_and_drawing_follow_depth(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = lid_project(client)
        project = change(client, url, project, "update_feature_parameters", {
            "feature_id": "lid", "parameters": {
                "seal_groove_width": 1, "seal_groove_depth": 0.5, "seal_groove_inset": 15,
            },
        })
        part, _ = lid_top(project)
        bottoms = [item for item in part["topology_refs"] if item["kind"] == "face"
                   and item["normal"] == [0, 0, -1] and abs(item["point_mm"][2] - 40.7) < 1e-6]
        assert len(bottoms) == 1 and bottoms[0]["source_status"] == "unique"
        bottom = bottoms[0]
        key = bottom["source_keys"][0]
        datum = face_datum(project, part, bottom, [1, 0, 0, 0])
        datum["definition_id"] = next(item for item in project["instances"] if item["instance_id"] == "lid")["definition_id"]
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "groove-bottom-consumers", "changes": [
                {"tool": "create_datum", "arguments": datum},
                {"tool": "add_drawing_annotation", "arguments": {"annotation": face_annotation(project, part, bottom)}},
            ],
        })
        assert_lid_consumers(client, project, key, 40.7)
        project = change(client, url, project, "update_feature_parameters", {
            "feature_id": "lid", "parameters": {"seal_groove_depth": 0.8},
        })
        assert_lid_consumers(client, project, key, 41)
        part, _ = lid_top(project)
        followed = [item for item in part["topology_refs"] if item["kind"] == "face" and key in item["source_keys"]]
        assert len(followed) == 1 and followed[0]["source_status"] == "unique"
        assert followed[0]["area_mm2"] == pytest.approx(bottom["area_mm2"], abs=1e-6)
        assert followed[0]["normal"] == [0, 0, -1]


def test_lid_bore_side_drawing_follows_boss_position_and_hole_clearance(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = lid_project(client)
        project = change(client, url, project, "create_feature", {"feature": {
            "feature_id": "boss", "name": "孔柱", "type": "boss", "depends_on": ["shell"],
            "parameters": {"x": 10, "y": 10, "height": 8, "outer_diameter": 8, "hole_diameter": 2},
        }})
        part, _ = lid_top(project)
        sides = [item for item in part["topology_refs"] if item["kind"] == "face"
                 and item["geometry_type"] == "CONE" and item["point_mm"][:2] == [10, 10]]
        assert len(sides) == 1 and sides[0]["source_status"] == "unique"
        key = sides[0]["source_keys"][0]
        project = change(client, url, project, "add_drawing_annotation", {
            "annotation": face_annotation(project, part, sides[0]),
        })
        for tool, arguments, position, radius in [
            (None, None, [10, 10], 1.45),
            ("update_feature_parameters", {"feature_id": "boss", "parameters": {"x": 12, "y": 11}}, [12, 11], 1.45),
            ("update_feature_parameters", {"feature_id": "lid", "parameters": {"hole_clearance": 0.8}}, [12, 11], 1.65),
        ]:
            if tool:
                project = change(client, url, project, tool, arguments)
            part, _ = lid_top(project)
            followed = [item for item in part["topology_refs"] if item["kind"] == "face" and key in item["source_keys"]]
            assert len(followed) == 1 and followed[0]["source_status"] == "unique"
            assert followed[0]["point_mm"][:2] == pytest.approx(position, abs=1e-6)
            annotation = project["drawing_annotations"][0]
            assert annotation["brep_source_key"] == key
            assert annotation["brep_design_version"] == project["current_version"]
            _, shape = lid_step(client, project)
            pages, statuses = _step_dimension_annotations(project, shape)
            assert len(pages) == 1 and "同版 STEP 唯一映射" in statuses["top-face-position"]
            assert pages[0]["reference"] == followed[0]
            lid = max(shape.Solids(), key=lambda item: item.Center().z)
            step_sides = [face for face in lid.Faces() if face.geomType() == "CONE"
                          and math.dist(face.Center().toTuple()[:2], position) < 1e-6]
            assert len(step_sides) == 1
            radii = sorted(edge.radius() for edge in step_sides[0].Edges() if edge.geomType() == "CIRCLE")
            assert radii == pytest.approx([radius - 2 * math.tan(math.radians(1)), radius], abs=1e-7)


def test_failed_lid_snap_geometry_keeps_project_history_and_artifacts(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = lid_project(client)
        project, key = bind_lid(client, url, project)
        store = client.app.state.service.store
        snapshot = store.load_raw(project["id"])
        versions = store.versions(project["id"])
        files = {path: sha256(path.read_bytes()).hexdigest() for path in store.artifacts.rglob("*") if path.is_file()}
        response = client.post(f"{url}/tools", json={
            "tool": "create_feature", "expected_version": project["current_version"], "arguments": {"feature": {
                "feature_id": "bad-snap", "name": "过长卡扣", "type": "snap_fit", "depends_on": ["shell", "lid"],
                "parameters": {"side": "front", "position": 75, "beam_width": 6, "beam_thickness": 0.8,
                               "beam_length": 100, "hook_depth": 1, "hook_height": 1.5,
                               "hook_overhang": 0.5, "clearance": 0.3},
            }},
        })
        assert response.status_code == 422, response.text
        assert response.json()["detail"]["code"] == "geometry_failure"
        assert store.load_raw(project["id"]) == snapshot
        assert store.versions(project["id"]) == versions
        assert {path: sha256(path.read_bytes()).hexdigest() for path in store.artifacts.rglob("*") if path.is_file()} == files
        assert_lid_consumers(client, project, key, 42.2)
