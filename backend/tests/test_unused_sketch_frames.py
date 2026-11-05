"""Unused datum sketches follow real sources even when their ID matches a feature value."""

import pytest
from fastapi.testclient import TestClient

from app.cad import build_geometry
from app.main import create_app
from auth_helpers import login
from test_flange_references import (
    assert_atomic_rejection, assert_tip, bind_flange, feature, flange_datum, flange_face, flange_project,
)
from test_json_topology_origin import exported_document
from test_topology_references import change, saved_shape


@pytest.fixture
def front_flange(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = flange_project(client)
        project, key, point = bind_flange(client, url, project)
        project = change(client, url, project, "create_sketch", {"sketch": {
            "sketch_id": "front", "name": "未消费的法兰检查轮廓", "plane": "XY", "origin": [1, -2, 0.5],
            "datum_definition_id": "sheet_blank", "datum_id": "tracked-plane",
            "entities": [{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": 0.3}],
            "constraints": [{"kind": "fixed", "entity_ids": ["circle"]}],
        }})
        assert feature(project, "flange")["parameters"]["side"] == "front"
        assert all(item["parameters"].get("sketch_id") != "front" for item in project["features"])
        yield client, project, url, key, point


def test_unused_sketch_id_matching_flange_side_follows_final_datum_and_json(front_flange):
    client, project, url, key, point = front_flange
    old_frame = project["geometry"]["sketch_reports"][0]["plane_frame"]
    assert old_frame["origin_mm"] == pytest.approx([point[0] + 1, point[1] - 2, 14.5], abs=1e-6)
    project = change(client, url, project, "update_feature_parameters", {
        "feature_id": "flange", "parameters": {"height": 13},
    })
    assert_tip(client, project, key, point[:2])
    report = project["geometry"]["sketch_reports"][0]
    assert report["sketch_id"] == "front"
    assert report["plane_frame"]["origin_mm"] == pytest.approx([point[0] + 1, point[1] - 2, 17.5], abs=1e-6)
    assert report["plane_frame"]["x_dir"] == pytest.approx([1, 0, 0], abs=1e-6)
    assert report["plane_frame"]["normal"] == pytest.approx([0, 0, 1], abs=1e-6)

    response = client.post("/api/v1/projects/imports/json", json=exported_document(client, project))
    assert response.status_code == 200, response.text
    imported = response.json()
    assert imported["geometry"]["sketch_reports"][0]["plane_frame"] == report["plane_frame"]
    imported = change(client, f"/api/v1/projects/{imported['id']}", imported, "update_feature_parameters", {
        "feature_id": "flange", "parameters": {"height": 15},
    })
    assert_tip(client, imported, key, point[:2])
    assert imported["geometry"]["sketch_reports"][0]["plane_frame"]["origin_mm"] == pytest.approx(
        [point[0] + 1, point[1] - 2, 19.5], abs=1e-6)
    assert old_frame["origin_mm"] == pytest.approx([point[0] + 1, point[1] - 2, 14.5], abs=1e-6)


def test_unused_sketch_id_matching_flange_side_stays_frozen_after_author_loss(front_flange):
    client, project, url, key, _ = front_flange
    frozen = project["geometry"]["sketch_reports"][0]["plane_frame"]
    original_path, _ = saved_shape(client, project)
    original_bytes = original_path.read_bytes()
    recipe = {field: feature(project, "flange")[field]
              for field in ("feature_id", "name", "type", "parameters", "depends_on")}
    recipe["parameters"] = {**recipe["parameters"], "height": 17}
    project = change(client, url, project, "delete_feature", {"feature_id": "flange", "confirm": True})
    assert flange_datum(project)["status"] == "invalid"
    assert "missing" in flange_datum(project)["invalid_reason"]
    assert "sketch:front" in flange_datum(project)["invalid_reason"]
    assert project["geometry"]["sketch_reports"][0]["plane_frame"] == frozen

    project = change(client, url, project, "create_feature", {"feature": recipe})
    _, shape = saved_shape(client, project)
    _, face = flange_face(project)
    assert face["source_keys"] != [key] and face["point_mm"][2] == pytest.approx(21, abs=1e-6)
    assert shape.BoundingBox().zmax == pytest.approx(21, abs=1e-6)
    assert flange_datum(project)["status"] == "invalid"
    assert project["geometry"]["sketch_reports"][0]["plane_frame"] == frozen
    assert_atomic_rejection(client, url, project, "update_sketch", {"sketch": project["sketches"][0]},
                            409, "invalid_sketch_datum")
    assert original_path.read_bytes() == original_bytes
