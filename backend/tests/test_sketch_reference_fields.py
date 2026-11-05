"""Only sketch-reference fields may bind a feature to a datum's owning part."""

import cadquery as cq
import pytest
from fastapi.testclient import TestClient

from app.cad import build_geometry
from app.main import create_app
from auth_helpers import login
from test_step_import import _assembly_file, _upload
from test_topology_references import change


def attached_sketch(sketch_id, definition_id):
    return {
        "sketch_id": sketch_id, "name": "另一零件的检查草图", "plane": "XY", "origin": [0, 0, 0],
        "datum_definition_id": definition_id, "datum_id": "inspection-plane",
        "entities": [{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": 0.3}],
        "constraints": [{"kind": "fixed", "entity_ids": ["circle"]}],
    }


@pytest.fixture
def imported_pair(tmp_path):
    source = _assembly_file(tmp_path / "two-parts.step")
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        response = _upload(client, source, "two-parts.step")
        assert response.status_code == 200, response.text
        project = response.json()
        url = f"/api/v1/projects/{project['id']}"
        physical = [item["definition_id"] for item in project["part_definitions"] if item["source_has_geometry"]]
        assert len(physical) == 2
        project = change(client, url, project, "create_datum", {
            "definition_id": physical[1], "datum": {
                "datum_id": "inspection-plane", "name": "独立检查平面", "kind": "plane",
                "pose": {"translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]},
            },
        })
        yield client, url, project, *physical


@pytest.mark.parametrize("shape", ["slot", "hole"])
def test_sheet_cutout_shape_does_not_consume_another_parts_unused_sketch(imported_pair, shape):
    client, url, project, target, datum_owner = imported_pair
    project = change(client, url, project, "apply_design_changes", {
        "idempotency_key": "sheet-cutout-with-unrelated-datum", "changes": [
            {"tool": "update_part_manufacturing", "arguments": {
                "definition_id": target, "material_id": "sheet_metal-spcc",
            }},
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": "blank", "name": "显式平板", "type": "sheet_blank",
                "parameters": {"length": 100, "width": 60, "thickness": 2},
                "depends_on": [], "target_definition_id": target,
            }}},
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": "cutout", "name": "板体切孔", "type": "sheet_cutout",
                "parameters": {"shape": shape, "x": 20, "y": 20, "length": 12 if shape == "slot" else 6,
                               "width": 6, "corner_radius": 1 if shape == "slot" else 0, "min_edge_distance": 2},
                "depends_on": ["blank"], "target_definition_id": target,
            }}},
        ],
    })
    store = client.app.state.service.store
    step_path = store.artifact_dir(project["id"], project["current_version"]) / "model.step"
    step_bytes = step_path.read_bytes()
    volume = project["geometry"]["exact"]["volume_mm3"]
    project = change(client, url, project, "create_sketch", {
        "sketch": attached_sketch(shape, datum_owner),
    })
    assert project["sketches"][0]["datum_definition_id"] == datum_owner != target
    assert project["geometry"]["sketch_reports"][0]["sketch_id"] == shape
    assert project["geometry"]["exact"]["valid"]
    assert project["geometry"]["exact"]["volume_mm3"] == pytest.approx(volume)
    current_step_path = store.artifact_dir(project["id"], project["current_version"]) / "model.step"
    shape_from_step = cq.importers.importStep(str(current_step_path)).val()
    assert shape_from_step.isValid() and len(shape_from_step.Solids()) == 2
    assert shape_from_step.Volume() == pytest.approx(volume, rel=1e-7)
    assert step_path.read_bytes() == step_bytes


def test_real_sketch_reference_still_rejects_a_datum_on_another_part(imported_pair):
    client, url, project, target, datum_owner = imported_pair
    material = next(item for item in client.get("/api/v1/catalog/materials").json() if item["process"] == "cnc")
    project = change(client, url, project, "update_part_manufacturing", {
        "definition_id": target, "material_id": material["material_id"],
    })
    project = change(client, url, project, "create_sketch", {
        "sketch": attached_sketch("actual-hole-profile", datum_owner),
    })
    store = client.app.state.service.store
    snapshot = store.load_raw(project["id"])
    versions = store.versions(project["id"])
    step_path = store.artifact_dir(project["id"], project["current_version"]) / "model.step"
    step_bytes = step_path.read_bytes()
    rejected = client.post(f"{url}/tools", json={
        "tool": "create_feature", "expected_version": project["current_version"], "arguments": {"feature": {
            "feature_id": "wrong-owner-hole", "name": "错误零件孔", "type": "hole",
            "parameters": {"sketch_id": "actual-hole-profile", "length": 1, "reverse": False},
            "depends_on": [], "target_definition_id": target,
        }},
    })
    assert rejected.status_code == 422, rejected.text
    assert rejected.json()["detail"]["code"] == "sketch_datum_target_mismatch"
    assert store.load_raw(project["id"]) == snapshot
    assert store.versions(project["id"]) == versions
    assert step_path.read_bytes() == step_bytes
