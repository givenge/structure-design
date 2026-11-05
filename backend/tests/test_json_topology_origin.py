"""Imported feature selections keep their original intermediate B-rep context."""

import copy

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.cad import build_geometry
from app.domain import Project, brep_reference_id
from app.main import create_app
from app.service import FeatureInput
from auth_helpers import login
from test_sketch_features import add_datum, blank_block, block_face, face_target
from test_topology_references import change, face_datum, saved_shape


def selected_feature(client, kind):
    project, url = blank_block(client)
    if kind == "draft":
        project = add_datum(client, project, url, "pull-axis", "axis", [0, 0, 0])
        project = add_datum(client, project, url, "neutral-plane", "plane", [0, 0, 0])
    parameters = {"target_feature_id": "block"}
    if kind in ("fillet", "chamfer"):
        edge = next(item for item in project["geometry"]["parts"][0]["topology_refs"]
                    if item["kind"] == "edge" and item["selectable"]
                    and item["source_status"] == "unique")
        parameters.update(size=1, edge_set="selected", edge_reference_id=edge["reference_id"],
                          edge_fingerprint=edge["fingerprint"], edge_part_id="block",
                          topology_design_version=project["current_version"])
    else:
        part, face = block_face(project, axis="x" if kind == "draft" else "z")
        parameters.update(face_target(project, part, face))
        parameters.update({"angle_degrees": 2, "axis_datum_id": "pull-axis",
                           "neutral_plane_datum_id": "neutral-plane"} if kind == "draft" else
                          {"thickness": 1, "direction": "inward"})
    return change(client, url, project, "create_feature", {"feature": {
        "feature_id": "detail", "name": kind, "type": kind, "parameters": parameters,
        "depends_on": ["block"],
    }}), url


def exported_document(client, project):
    response = client.get(f"/api/v1/projects/{project['id']}/export/json?version={project['current_version']}")
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("kind", ["fillet", "chamfer", "draft", "hollow"])
def test_json_selected_features_keep_origin_across_two_imports_and_dimension_edits(tmp_path, kind):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        original, _ = selected_feature(client, kind)
        original_path, original_shape = saved_shape(client, original)
        original_step = original_path.read_bytes()
        original_snapshot = client.app.state.service.store.load_raw(original["id"])
        expected_origin = {"project_id": original["id"], "design_version": original["current_version"]}
        parameters = original["features"][-1]["parameters"]
        version_field = "topology_design_version" if kind in ("fillet", "chamfer") else "face_topology_design_version"
        assert parameters[version_field] > 1
        current = original
        for _ in range(2):
            response = client.post("/api/v1/projects/imports/json", json=exported_document(client, current))
            assert response.status_code == 200, response.text
            imported = response.json()
            assert imported["id"] != current["id"] and imported["current_version"] == 1
            assert imported["features"][-1]["topology_origin"] == expected_origin
            assert imported["features"][-1]["parameters"] == parameters
            _, shape = saved_shape(client, imported)
            assert shape.Volume() == pytest.approx(original_shape.Volume(), rel=1e-7)
            current = imported
        url = f"/api/v1/projects/{current['id']}"
        resized = change(client, url, current, "update_feature_parameters", {
            "feature_id": "block", "parameters": {"length": 25},
        })
        _, shape = saved_shape(client, resized)
        assert shape.BoundingBox().zlen == pytest.approx(25)
        assert resized["features"][-1]["topology_origin"] == expected_origin
        parameter_patch = {"size": 0.8} if kind in ("fillet", "chamfer") else (
            {"angle_degrees": 3} if kind == "draft" else {"thickness": 0.8})
        resized = change(client, url, resized, "update_feature_parameters", {
            "feature_id": "detail", "parameters": parameter_patch,
        })
        saved_shape(client, resized)
        assert resized["features"][-1]["topology_origin"] == expected_origin
        assert original_path.read_bytes() == original_step
        assert client.app.state.service.store.load_raw(original["id"]) == original_snapshot


def test_json_selected_key_and_legacy_fingerprint_fail_closed_and_new_selection_clears_origin(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, _ = selected_feature(client, "fillet")
        document = exported_document(client, project)
        forged = copy.deepcopy(document)
        forged["project"]["features"][-1]["parameters"]["edge_source_key"] = "topo_" + "f" * 64
        response = client.post("/api/v1/projects/imports/json", json=forged)
        assert response.status_code == 422 and response.json()["detail"]["code"] == "geometry_failure"
        assert "missing_edge_reference" in response.text
        legacy = copy.deepcopy(document)
        parameters = legacy["project"]["features"][-1]["parameters"]
        parameters.pop("edge_source_key")
        response = client.post("/api/v1/projects/imports/json", json=legacy)
        assert response.status_code == 200, response.text
        imported = response.json()
        assert imported["features"][-1]["parameters"]["edge_source_key"] == ""
        _, original_shape = saved_shape(client, project)
        _, imported_shape = saved_shape(client, imported)
        assert imported_shape.Volume() == pytest.approx(original_shape.Volume(), rel=1e-7)
        parameters["edge_fingerprint"] = "0" * 64
        parameters["edge_reference_id"] = brep_reference_id(
            parameters["topology_design_version"], parameters["edge_part_id"], "edge", parameters["edge_fingerprint"])
        response = client.post("/api/v1/projects/imports/json", json=legacy)
        assert response.status_code == 422 and response.json()["detail"]["code"] == "geometry_failure"
        assert "stale_edge_reference" in response.text

        url = f"/api/v1/projects/{imported['id']}"
        detail = imported["features"][-1]
        original_keys = {key for item in client.get(
            f"/api/v1/projects/{project['id']}/versions/2").json()["geometry"]["parts"][0]["topology_refs"]
                         if item["kind"] == "edge" for key in item["source_keys"]}
        edge = next(item for item in imported["geometry"]["parts"][0]["topology_refs"]
                    if item["kind"] == "edge" and item["selectable"] and item["source_status"] == "unique"
                    and item["source_keys"][0] in original_keys)
        changed = change(client, url, imported, "update_feature_parameters", {
            "feature_id": "detail", "parameters": {
                "edge_reference_id": edge["reference_id"], "edge_fingerprint": edge["fingerprint"],
                "topology_design_version": imported["current_version"],
            },
        })
        assert changed["features"][-1]["topology_origin"] is None
        saved_shape(client, changed)
        with pytest.raises(ValidationError):
            FeatureInput.model_validate({key: detail[key] for key in (
                "feature_id", "name", "type", "parameters", "depends_on", "topology_origin")})
        for patch in ({"project_id": imported["id"], "design_version": 10},
                      {"project_id": project["id"], "design_version": 1}):
            invalid = copy.deepcopy(imported)
            invalid["features"][-1]["topology_origin"] = patch
            with pytest.raises(ValidationError):
                Project.model_validate(invalid)
            assert build_geometry(invalid, tmp_path / "bad-origin")["status"] == "geometry_failure"


@pytest.mark.parametrize("batch", [False, True])
def test_update_sketch_preserves_creation_identity_and_dependent_datum_without_timestamps(tmp_path, batch):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_block(client)
        part, face = block_face(project)
        project = change(client, url, project, "create_datum", face_datum(project, part, face))
        original_created_at = project["sketches"][0]["created_at"]
        source_key = project["part_definitions"][0]["datums"][0]["topology_source"]["source_key"]
        sketch = {key: value for key, value in project["sketches"][0].items()
                  if key not in ("created_at", "modified_at")}
        sketch["origin"] = [0, 0, 5]
        tool, arguments = "update_sketch", {"sketch": sketch}
        if batch:
            tool, arguments = "apply_design_changes", {"idempotency_key": "sketch-without-timestamps", "changes": [
                {"tool": tool, "arguments": arguments}]}
        changed = change(client, url, project, tool, arguments)
        assert changed["sketches"][0]["created_at"] == original_created_at
        datum = changed["part_definitions"][0]["datums"][0]
        assert datum["status"] == "valid" and datum["pose"]["translation_mm"][2] == pytest.approx(25)
        assert datum["topology_source"]["source_key"] == source_key
        _, shape = saved_shape(client, changed)
        assert shape.BoundingBox().zmin == pytest.approx(5)
        assert shape.Volume() == pytest.approx(8000)
