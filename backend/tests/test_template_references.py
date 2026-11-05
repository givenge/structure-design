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
from test_topology_references import change, face_annotation, face_datum, saved_shape


def template_root(client, kind, draft=0):
    response = client.post("/api/v1/projects", json={"template_id": "blank"})
    assert response.status_code == 200, response.text
    project = response.json()
    url = f"/api/v1/projects/{project['id']}"
    process = {"stock": "cnc", "sheet_blank": "sheet_metal", "shell": "injection_molding"}[kind]
    parameters = {"length": 40, "width": 30}
    if kind == "sheet_blank":
        parameters["thickness"] = 2
    else:
        parameters["height"] = 20
    if kind == "shell":
        parameters.update(wall_thickness=2, floor_thickness=2, corner_radius=4, draft_angle=draft)
    project = change(client, url, project, "apply_design_changes", {
        "idempotency_key": "template-root", "changes": [
            {"tool": "update_design_spec", "arguments": {"patch": {"process": process}}},
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": kind, "name": "模板根体", "type": kind,
                "parameters": parameters, "depends_on": [],
            }}},
        ],
    })
    return project, url


def horizontal_face(project, z):
    part = next(item for item in project["geometry"]["parts"] if item["kind"] == "manufactured")
    candidates = [item for item in part["topology_refs"] if item["kind"] == "face"
                  and item["geometry_type"] == "PLANE" and item["normal"] == [0, 0, 1]
                  and abs(item["point_mm"][2] - z) < 1e-6]
    assert len(candidates) == 1
    return part, candidates[0]


def definition_id(project, part):
    instance = next(item for item in project["instances"] if item["instance_id"] == part["part_id"])
    return instance["definition_id"]


def bind_face(client, url, project, part, face, hole=False):
    datum = face_datum(project, part, face)
    datum["definition_id"] = definition_id(project, part)
    changes = [
        {"tool": "create_datum", "arguments": datum},
        {"tool": "add_drawing_annotation", "arguments": {"annotation": face_annotation(project, part, face)}},
    ]
    if hole:
        changes.extend([
            {"tool": "create_sketch", "arguments": {"sketch": {
                "sketch_id": "floor-hole-profile", "name": "模板基准盲孔", "plane": "XY",
                "origin": [0, 0, 0], "datum_definition_id": datum["definition_id"], "datum_id": "tracked-plane",
                "entities": [{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": 2}],
                "constraints": [{"kind": "fixed", "entity_ids": ["circle"]}],
            }}},
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": "floor-hole", "name": "内底面盲孔", "type": "hole",
                "parameters": {"sketch_id": "floor-hole-profile", "length": 1, "reverse": True},
                "depends_on": ["shell"],
            }}},
        ])
    return change(client, url, project, "apply_design_changes", {
        "idempotency_key": "template-face-consumers", "changes": changes,
    })


def assert_face_consumers(client, project, z, key, hole=False):
    _, shape = saved_shape(client, project)
    datum = next(datum for definition in project["part_definitions"] for datum in definition["datums"]
                 if datum["datum_id"] == "tracked-plane")
    assert datum["status"] == "valid"
    assert datum["pose"]["translation_mm"][2] == pytest.approx(z, abs=1e-6)
    assert datum["topology_source"]["source_key"] == key
    assert datum["topology_source"]["design_version"] == project["current_version"]
    annotation = project["drawing_annotations"][0]
    assert annotation["brep_source_key"] == key
    assert annotation["brep_design_version"] == project["current_version"]
    pages, statuses = _step_dimension_annotations(project, shape)
    assert len(pages) == 1 and "同版 STEP 唯一映射" in statuses["top-face-position"]
    assert pages[0]["reference"]["point_mm"][2] == pytest.approx(z, abs=1e-6)
    if hole:
        cylinders = [item for item in shape.Faces() if item.geomType() == "CYLINDER"
                     and abs(item.Area() - 4 * math.pi) < 1e-5]
        assert len(cylinders) == 1
        bounds = cylinders[0].BoundingBox()
        assert bounds.zmin == pytest.approx(z - 1, abs=1e-6)
        assert bounds.zmax == pytest.approx(z, abs=1e-6)
    return shape


@pytest.mark.parametrize(("kind", "draft"), [("stock", 0), ("sheet_blank", 0), ("shell", 0), ("shell", 1)])
def test_template_face_datum_drawing_and_shell_hole_follow_dimensions_and_json(tmp_path, kind, draft):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = template_root(client, kind, draft)
        initial_z = 20 if kind == "stock" else 2
        part, face = horizontal_face(project, initial_z)
        assert face["source_status"] == "unique"
        key = face["source_keys"][0]
        hole = kind == "shell"
        project = bind_face(client, url, project, part, face, hole)
        assert_face_consumers(client, project, initial_z, key, hole)
        path, _ = saved_shape(client, project)
        step_bytes = path.read_bytes()
        old_version = project["current_version"]
        store = client.app.state.service.store
        snapshot = store.load_raw(project["id"], old_version)
        z_parameter = {"stock": "height", "sheet_blank": "thickness", "shell": "floor_thickness"}[kind]
        z = 25 if kind == "stock" else 3
        parameters = {"length": 45, "width": 35, z_parameter: z}
        if kind == "shell":
            parameters.update(height=25, corner_radius=5, draft_angle=1 if draft == 0 else 0)
        project = change(client, url, project, "update_feature_parameters", {
            "feature_id": kind, "parameters": parameters,
        })
        shape = assert_face_consumers(client, project, z, key, hole)
        assert shape.BoundingBox().xlen == pytest.approx(45, abs=1e-5)
        assert shape.BoundingBox().ylen == pytest.approx(35, abs=1e-5)
        document = exported_document(client, project)
        response = client.post("/api/v1/projects/imports/json", json=document)
        assert response.status_code == 200, response.text
        imported = response.json()
        assert_face_consumers(client, imported, z, key, hole)
        imported = change(client, f"/api/v1/projects/{imported['id']}", imported, "update_feature_parameters", {
            "feature_id": kind, "parameters": {z_parameter: z + 1},
        })
        assert_face_consumers(client, imported, z + 1, key, hole)
        assert path.read_bytes() == step_bytes
        assert store.load_raw(project["id"], old_version) == snapshot
        historical = client.get(f"{url}/versions/{old_version}").json()
        assert_face_consumers(client, historical, initial_z, key, hole)


def test_shell_consumed_corner_keeps_drawing_at_historical_revision(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = template_root(client, "shell")
        part = project["geometry"]["parts"][0]
        corner = next(item for item in part["topology_refs"] if item["kind"] == "face"
                      and item["geometry_type"] == "CYLINDER" and item["source_status"] == "unique")
        key = corner["source_keys"][0]
        project = change(client, url, project, "add_drawing_annotation", {
            "annotation": face_annotation(project, part, corner),
        })
        annotation = project["drawing_annotations"][0].copy()
        path, original = saved_shape(client, project)
        step_bytes = path.read_bytes()
        version = project["current_version"]
        project = change(client, url, project, "update_feature_parameters", {
            "feature_id": "shell", "parameters": {"corner_radius": 0},
        })
        _, shape = saved_shape(client, project)
        assert not any(key in item["source_keys"] for item in project["geometry"]["parts"][0]["topology_refs"])
        assert project["drawing_annotations"][0] == annotation
        assert "missing" in " ".join(project["geometry"]["diagnostics"])
        pages, statuses = _step_dimension_annotations(project, shape)
        assert pages == [] and f"旧修订 v{version}" in statuses["top-face-position"]
        historical = client.get(f"{url}/versions/{version}").json()
        pages, _ = _step_dimension_annotations(historical, original)
        assert len(pages) == 1
        assert path.read_bytes() == step_bytes


def test_failed_shell_dimensions_preserve_history_and_artifacts(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = template_root(client, "shell", 1)
        part, face = horizontal_face(project, 2)
        assert face["source_status"] == "unique"
        project = bind_face(client, url, project, part, face, hole=True)
        store = client.app.state.service.store
        snapshot = store.load_raw(project["id"])
        versions = store.versions(project["id"])
        files = {path: sha256(path.read_bytes()).hexdigest() for path in store.artifacts.rglob("*") if path.is_file()}
        response = client.post(f"{url}/tools", json={
            "tool": "update_feature_parameters", "expected_version": project["current_version"],
            "arguments": {"feature_id": "shell", "parameters": {"height": 100, "draft_angle": 10}},
        })
        assert response.status_code == 422, response.text
        assert response.json()["detail"]["code"] == "geometry_failure"
        assert store.load_raw(project["id"]) == snapshot
        assert store.versions(project["id"]) == versions
        assert {path: sha256(path.read_bytes()).hexdigest() for path in store.artifacts.rglob("*") if path.is_file()} == files


def test_default_enclosure_shell_source_survives_template_attachments_and_dimension_edit(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        response = client.post("/api/v1/projects", json={"template_id": "enclosure"})
        assert response.status_code == 200, response.text
        project = response.json()
        url = f"/api/v1/projects/{project['id']}"
        shell = next(item for item in project["features"] if item["type"] == "shell")
        part = next(item for item in project["geometry"]["parts"] if shell["feature_id"] in item["feature_ids"]
                    and item["kind"] == "manufactured")
        bottom = next(item for item in part["topology_refs"] if item["kind"] == "face"
                      and item["normal"] == [0, 0, -1] and abs(item["point_mm"][2]) < 1e-6)
        assert bottom["source_status"] == "unique"
        key = bottom["source_keys"][0]
        project = change(client, url, project, "add_drawing_annotation", {
            "annotation": face_annotation(project, part, bottom),
        })
        store = client.app.state.service.store
        version = project["current_version"]
        snapshot = store.load_raw(project["id"])
        path = store.artifact_dir(project["id"], version) / "model.step"
        step_bytes = path.read_bytes()
        project = change(client, url, project, "update_feature_parameters", {
            "feature_id": shell["feature_id"], "parameters": {
                "length": shell["parameters"]["length"] + 10,
                "width": shell["parameters"]["width"] + 5,
                "height": shell["parameters"]["height"] + 4,
            },
        })
        shape = cq.importers.importStep(str(store.artifact_dir(project["id"], project["current_version"]) / "model.step")).val()
        assert shape.isValid() and len(shape.Solids()) == project["geometry"]["exact"]["solid_count"]
        assert shape.Volume() == pytest.approx(project["geometry"]["exact"]["volume_mm3"], rel=1e-7)
        annotation = project["drawing_annotations"][0]
        assert annotation["brep_source_key"] == key
        assert annotation["brep_design_version"] == project["current_version"]
        pages, statuses = _step_dimension_annotations(project, shape)
        assert len(pages) == 1 and "同版 STEP 唯一映射" in statuses["top-face-position"]
        assert pages[0]["reference"]["point_mm"][2] == pytest.approx(0, abs=1e-6)
        assert path.read_bytes() == step_bytes
        assert store.load_raw(project["id"], version) == snapshot
