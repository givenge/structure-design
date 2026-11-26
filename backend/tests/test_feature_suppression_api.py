"""Suppression changes real material while retaining editable configuration and identity."""
import copy
import math

import cadquery as cq
import pytest
from fastapi.testclient import TestClient

from app.cad import build_geometry
from app.domain import Project
from app.dynamics import DynamicsRequest, build_worker_input
from app.main import create_app
from app.store import DesignError
from auth_helpers import login
from test_named_parameters_api import change, stored_files, cylinder_project
from test_sketch_features import rectangle


def suppression(feature_id, value):
    return {"tool": "set_feature_suppression", "arguments": {"feature_id": feature_id, "suppressed": value}}


def seed(client):
    project = client.post("/api/v1/projects", json={"template_id": "blank"}).json()
    url = f"/api/v1/projects/{project['id']}"
    circle = {"sketch_id": "hole-profile", "name": "圆孔", "plane": "XY", "origin": [0, 0, 0],
        "entities": [{"entity_id": "rim", "type": "circle", "center": [10, 10], "radius": 2}],
        "constraints": [{"kind": "fixed", "entity_ids": ["rim"]}]}
    project = change(client, url, project, "apply_design_changes", {"idempotency_key": "block-hole", "changes": [
        {"tool": "create_sketch", "arguments": {"sketch": rectangle("profile", "XY", [0, 0, 0], 20, 20)}},
        {"tool": "create_feature", "arguments": {"feature": {"feature_id": "block", "name": "块体", "type": "extrude",
            "parameters": {"sketch_id": "profile", "length": 20}, "depends_on": []}}},
        {"tool": "create_sketch", "arguments": {"sketch": circle}},
        {"tool": "create_feature", "arguments": {"feature": {"feature_id": "hole", "name": "圆孔", "type": "hole",
            "parameters": {"sketch_id": "hole-profile", "length": 20}, "depends_on": ["block"]}}},
    ]})
    return project, url


def check_step(client, project, hole=True):
    path = client.app.state.service.store.artifact_dir(project["id"], project["current_version"]) / "model.step"
    response = client.get(f"/api/v1/projects/{project['id']}/export/step", params={"version": project["current_version"]})
    assert response.status_code == 200 and response.content == path.read_bytes()
    actual = cq.importers.importStep(str(path)).val()
    expected = cq.Solid.makeBox(20, 20, 20)
    if hole:
        expected = expected.cut(cq.Solid.makeCylinder(2, 20, cq.Vector(10, 10, 0)))
    assert actual.isValid() and len(actual.Solids()) == 1
    assert actual.Volume() == pytest.approx(8000 - (80 * math.pi if hole else 0), abs=1e-7)
    assert actual.cut(expected).Volume() <= 1e-7 and expected.cut(actual).Volume() <= 1e-7


def test_hole_suppression_restores_material_sources_json_and_history(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = seed(client)
        check_step(client, project)
        initial = copy.deepcopy(project)
        keys = {key for ref in project["geometry"]["parts"][0]["topology_refs"] for key in ref["source_keys"]}
        store = client.app.state.service.store
        old_raw, old_files = store.load_raw(project["id"]), stored_files(store)
        project = change(client, url, project, "set_feature_suppression", {"feature_id": "hole", "suppressed": True})
        check_step(client, project, False)
        feature = next(item for item in project["features"] if item["feature_id"] == "hole")
        assert feature["suppressed"] and feature["status"] == "suppressed"
        assert "hole" not in project["geometry"]["parts"][0]["feature_ids"]
        assert store.load_raw(project["id"], initial["current_version"]) == old_raw
        assert all(stored_files(store)[key] == value for key, value in old_files.items())
        document = client.get(f"{url}/export/json", params={"version": project["current_version"]})
        imported = client.post("/api/v1/projects/imports/json", content=document.content, headers={"Content-Type": "application/json"})
        assert imported.status_code == 200, imported.text
        copy_project = imported.json()
        copy_project = change(client, f"/api/v1/projects/{copy_project['id']}", copy_project, "set_feature_suppression", {"feature_id": "hole", "suppressed": False})
        check_step(client, copy_project)
        project = change(client, url, project, "set_feature_suppression", {"feature_id": "hole", "suppressed": False})
        check_step(client, project)
        assert keys == {key for ref in project["geometry"]["parts"][0]["topology_refs"] for key in ref["source_keys"]}
        for before, after in zip(initial["features"], project["features"]):
            assert all(before[key] == after[key] for key in ("feature_id", "created_at", "parameters"))
        assert project["instances"] == initial["instances"]
        restored = client.post(f"{url}/restore", json={"expected_version": project["current_version"], "version": initial["current_version"]})
        assert restored.status_code == 200, restored.text
        check_step(client, restored.json())


def test_suppressed_roots_keep_configuration_without_stale_step_and_restore_failure_rolls_back(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = seed(client)
        initial = copy.deepcopy(project)
        project = change(client, url, project, "apply_design_changes", {"idempotency_key": "suppress-all", "changes": [suppression("block", True), suppression("hole", True)]})
        assert project["geometry"] is None and project["assembly"] == [] and project["checks"] == []
        assert project["part_definitions"] == initial["part_definitions"] and project["instances"] == initial["instances"]
        assert client.get(f"{url}/export/step", params={"version": project["current_version"]}).status_code == 409
        assert client.get(f"{url}/bom", params={"version": project["current_version"]}).json()["rows"] == []
        project = change(client, url, project, "update_feature_parameters", {"feature_id": "hole", "parameters": {"length": 10}})
        assert project["geometry"] is None
        project = change(client, url, project, "apply_design_changes", {"idempotency_key": "restore-all", "changes": [suppression("block", False), suppression("hole", False)]})
        assert project["geometry"]["exact"]["volume_mm3"] == pytest.approx(8000 - 40 * math.pi, abs=1e-7)
        assert project["instances"] == initial["instances"]
        project = change(client, url, project, "set_feature_suppression", {"feature_id": "hole", "suppressed": True})
        sketch = copy.deepcopy(next(item for item in project["sketches"] if item["sketch_id"] == "hole-profile"))
        sketch["entities"][0]["center"] = [100, 100]
        project = change(client, url, project, "update_sketch", {"sketch": sketch})
        store = client.app.state.service.store
        before_raw, before_files = store.load_raw(project["id"]), stored_files(store)
        response = client.post(f"{url}/tools", json={"tool": "set_feature_suppression", "expected_version": project["current_version"],
            "arguments": {"feature_id": "hole", "suppressed": False}})
        assert response.status_code == 422 and response.json()["detail"]["code"] == "geometry_failure"
        assert store.load_raw(project["id"]) == before_raw and stored_files(store) == before_files
        check_step(client, project, False)


def test_active_consumers_reference_sources_locks_and_cas_reject_suppression(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = seed(client)
        store = client.app.state.service.store
        before_raw, before_files = store.load_raw(project["id"]), stored_files(store)
        response = client.post(f"{url}/tools", json={"tool": "set_feature_suppression", "expected_version": project["current_version"], "arguments": {"feature_id": "block", "suppressed": True}})
        assert response.status_code == 422 and "suppressed_dependency" in response.text
        assert store.load_raw(project["id"]) == before_raw and stored_files(store) == before_files
        project = change(client, url, project, "set_named_parameters", {"parameters": [{"name": "depth", "expression": "${feature:hole.length}", "unit": "mm"}], "bindings": []})
        response = client.post(f"{url}/tools", json={"tool": "set_feature_suppression", "expected_version": project["current_version"], "arguments": {"feature_id": "hole", "suppressed": True}})
        assert response.status_code == 422 and "suppressed_parameter_source" in response.text
        project = change(client, url, project, "set_named_parameters", {"parameters": [], "bindings": []})
        project = change(client, url, project, "set_parameter_locks", {"feature_id": "block", "parameters": ["length"], "locked": True})
        service = client.app.state.service
        project_model = client.portal.call(service.resume_ai, project["id"], project["current_version"])
        before_raw, before_files = store.load_raw(project["id"]), stored_files(store)
        with pytest.raises(DesignError, match="锁定"):
            client.portal.call(lambda: service.tool(project["id"], "set_feature_suppression", project_model.current_version,
                {"feature_id": "hole", "suppressed": True}, actor="ai"))
        assert store.load_raw(project["id"]) == before_raw and stored_files(store) == before_files
        response = client.post(f"{url}/tools", json={"tool": "set_feature_suppression", "expected_version": 1, "arguments": {"feature_id": "hole", "suppressed": True}})
        assert response.status_code == 409


def test_one_of_two_roots_is_omitted_from_geometry_bom_and_keeps_instance_identity(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = cylinder_project(client)
        material = next(item for item in client.get("/api/v1/catalog/materials").json()
                        if item["process"] == "injection_molding" and item["density_g_cm3"] is not None)
        project = change(client, url, project, "update_part_manufacturing", {
            "definition_id": "right", "material_id": material["material_id"]})
        initial = copy.deepcopy(project)
        project = change(client, url, project, "set_feature_suppression", {"feature_id": "left", "suppressed": True})
        assert project["geometry"]["exact"]["solid_count"] == 1
        assert {item["part_id"] for item in project["geometry"]["parts"]} == {"right"}
        assert project["instances"] == initial["instances"]
        assert {row["definition_id"] for row in client.get(f"{url}/bom", params={"version": project["current_version"]}).json()["rows"]} == {"right"}
        assert Project.model_validate(project).suppressed_definition_ids == {"left"}
        model = Project.model_validate(project)
        request = DynamicsRequest(expected_version=model.current_version, duration_s=1, time_step_s=0.01,
                                  ground_instance_ids=["right"])
        payload, revisions = build_worker_input(model, request, "suppression-analysis")
        assert [item["instance_id"] for item in payload["bodies"]] == ["right"] and set(revisions) == {"right"}
        with pytest.raises(ValueError, match="Ground instances"):
            build_worker_input(model, request.model_copy(update={"ground_instance_ids": ["left"]}), "invalid-ground")
