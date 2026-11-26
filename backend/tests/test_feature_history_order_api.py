"""History edits share the versioned CAD transaction and retain author identities."""
import copy

import cadquery as cq
import pytest
from fastapi.testclient import TestClient

from app.cad import build_geometry
from app.main import create_app
from app.store import DesignError
from auth_helpers import login
from test_feature_history_order import artifact_directory, compare_material, order_project
from test_named_parameters_api import change, stored_files
from test_sketch_features import rectangle


def input_feature(raw):
    return {key: raw[key] for key in ("feature_id", "name", "type", "parameters", "depends_on")}


def seed(client, include_hole=True):
    response = client.post("/api/v1/projects", json={"template_id": "blank"})
    assert response.status_code == 200, response.text
    project = response.json()
    url = f"/api/v1/projects/{project['id']}"
    raw = order_project()
    changes = [{"tool": "update_design_spec", "arguments": {"patch": {"process": "fdm"}}}]
    changes.extend({"tool": "create_sketch", "arguments": {"sketch": sketch}} for sketch in raw["sketches"])
    changes.extend({"tool": "create_feature", "arguments": {"feature": input_feature(feature)}}
                   for feature in raw["features"] if include_hole or feature["feature_id"] != "hole")
    return change(client, url, project, "apply_design_changes", {"idempotency_key": "order-seed", "changes": changes}), url


def step(client, project, directory):
    version = project["current_version"]
    response = client.get(f"/api/v1/projects/{project['id']}/export/step", params={"version": version})
    assert response.status_code == 200, response.text
    path = directory / "model.step"
    path.write_bytes(response.content)
    stored = client.app.state.service.store.artifact_dir(project["id"], version) / "model.step"
    assert response.content == stored.read_bytes()
    return cq.importers.importStep(str(path)).val()


def expected(hole_first=True):
    base = cq.Workplane("XY").box(20, 20, 20, centered=(False, False, False)).val()
    cutter = cq.Solid.makeCylinder(2, 20, cq.Vector(10, 10, 0))
    finish = lambda shape: cq.Workplane("XY").newObject([shape]).edges().chamfer(.5).val()
    return finish(base.cut(cutter).clean()) if hole_first else finish(base).cut(cutter).clean()


def test_insert_reorder_replay_json_restore_preserves_sources_and_historical_files(tmp_path):
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        project, url = seed(client, include_hole=False)
        feature = input_feature(order_project()["features"][1])
        response = client.post(f"{url}/tools", json={"tool": "create_feature", "expected_version": project["current_version"],
            "arguments": {"feature": feature, "before_feature_id": "finish"}})
        assert response.status_code == 200, response.text
        project = response.json()["project"]
        assert response.json()["result"]["changed_feature_ids"] == ["finish", "hole"]
        assert [item["feature_id"] for item in project["features"]] == ["block", "hole", "finish"]
        project = change(client, url, project, "set_named_parameters", {
            "parameters": [{"name": "depth", "expression": "${feature:hole.length}", "unit": "mm"}],
            "bindings": [{"target": "feature", "target_id": "block", "field": "length", "expression": "depth"}]})
        initial = copy.deepcopy(project)
        directory = artifact_directory(tmp_path, "api-inserted")
        compare_material(step(client, project, directory), expected(), directory)
        store = client.app.state.service.store
        old_raw, old_files = store.load_raw(project["id"]), stored_files(store)
        old_step = (store.artifact_dir(project["id"], project["current_version"]) / "model.step").read_bytes()
        request = {"tool": "apply_design_changes", "expected_version": project["current_version"], "arguments": {
            "idempotency_key": "reorder-once", "changes": [{"tool": "set_feature_order", "arguments": {
                "feature_ids": ["block", "finish", "hole"]}}]}}
        response = client.post(f"{url}/tools", json=request)
        assert response.status_code == 200, response.text
        project = response.json()["project"]
        assert response.json()["result"]["changed_feature_ids"] == ["finish", "hole"]
        directory = artifact_directory(tmp_path, "api-reordered")
        compare_material(step(client, project, directory), expected(False), directory)
        reordered_raw, reordered_files = store.load_raw(project["id"]), stored_files(store)
        replay = client.post(f"{url}/tools", json=request)
        assert replay.status_code == 200 and replay.json()["result"]["replayed"]
        assert store.load_raw(project["id"]) == reordered_raw and stored_files(store) == reordered_files
        old = {item["feature_id"]: item for item in initial["features"]}
        for current in project["features"]:
            assert all(current[key] == old[current["feature_id"]][key] for key in
                       ("feature_id", "created_at", "parameters", "depends_on", "topology_origin", "suppressed"))
        root_keys = {key for reference in initial["geometry"]["parts"][0]["topology_refs"] for key in reference["source_keys"]}
        new_keys = {key for reference in project["geometry"]["parts"][0]["topology_refs"] for key in reference["source_keys"]}
        assert root_keys.intersection(new_keys)
        assert project["instances"] == initial["instances"]
        assert project["named_parameters"] == initial["named_parameters"]
        assert project["parameter_bindings"] == initial["parameter_bindings"]
        assert store.load_raw(project["id"], initial["current_version"]) == old_raw
        assert {key: stored_files(store)[key] for key in old_files} == old_files
        assert client.get(f"{url}/export/step", params={"version": initial["current_version"]}).content == old_step
        document = client.get(f"{url}/export/json", params={"version": project["current_version"]})
        imported = client.post("/api/v1/projects/imports/json", content=document.content,
                               headers={"Content-Type": "application/json"})
        assert imported.status_code == 200, imported.text
        copied = imported.json()
        assert [item["feature_id"] for item in copied["features"]] == ["block", "finish", "hole"]
        assert [item["created_at"] for item in copied["features"]] == [item["created_at"] for item in project["features"]]
        directory = artifact_directory(tmp_path, "api-json-copy")
        compare_material(step(client, copied, directory), expected(False), directory)
        restored = client.post(f"{url}/restore", json={"expected_version": project["current_version"],
                                                     "version": initial["current_version"]})
        assert restored.status_code == 200, restored.text
        restored_project = restored.json()
        assert [item["feature_id"] for item in restored_project["features"]] == ["block", "hole", "finish"]
        directory = artifact_directory(tmp_path, "api-restored")
        compare_material(step(client, restored_project, directory), expected(), directory)


def test_invalid_permutation_anchor_dependency_and_version_leave_data_unchanged(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = seed(client)
        store = client.app.state.service.store
        before = store.load_raw(project["id"]), store.versions(project["id"]), stored_files(store)
        for ids in (["block", "hole"], ["block", "hole", "hole"], ["block", "hole", "missing"],
                    ["hole", "block", "finish"]):
            response = client.post(f"{url}/tools", json={"tool": "set_feature_order",
                "expected_version": project["current_version"], "arguments": {"feature_ids": ids}})
            assert response.status_code == 422, response.text
            assert (store.load_raw(project["id"]), store.versions(project["id"]), stored_files(store)) == before
        extra = input_feature(order_project()["features"][1])
        extra["feature_id"] = "extra"
        for anchor in ("missing", "block"):
            response = client.post(f"{url}/tools", json={"tool": "create_feature",
                "expected_version": project["current_version"], "arguments": {"feature": extra, "before_feature_id": anchor}})
            assert response.status_code in (404, 422), response.text
            assert (store.load_raw(project["id"]), store.versions(project["id"]), stored_files(store)) == before
        response = client.post(f"{url}/tools", json={"tool": "set_feature_order", "expected_version": 1,
            "arguments": {"feature_ids": ["block", "finish", "hole"]}})
        assert response.status_code == 409
        assert (store.load_raw(project["id"]), store.versions(project["id"]), stored_files(store)) == before
        parent = input_feature(order_project()["features"][0])
        parent["feature_id"] = "later-root"
        extra["depends_on"] = ["later-root"]
        response = client.post(f"{url}/tools", json={"tool": "apply_design_changes",
            "expected_version": project["current_version"], "arguments": {"idempotency_key": "invalid-final-order", "changes": [
                {"tool": "create_feature", "arguments": {"feature": extra, "before_feature_id": "finish"}},
                {"tool": "create_feature", "arguments": {"feature": parent}},
            ]}})
        assert response.status_code == 422 and "invalid_feature_order" in response.text, response.text
        assert (store.load_raw(project["id"]), store.versions(project["id"]), stored_files(store)) == before


def test_reorder_suppressed_features_retains_configuration_and_ai_locks(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = seed(client)
        project = change(client, url, project, "set_feature_suppression", {"feature_id": "finish", "suppressed": True})
        saved = {item["feature_id"]: copy.deepcopy(item) for item in project["features"]}
        project = change(client, url, project, "set_feature_order", {"feature_ids": ["block", "finish", "hole"]})
        assert next(item for item in project["features"] if item["feature_id"] == "finish") == saved["finish"]
        project = change(client, url, project, "set_parameter_locks", {"feature_id": "hole", "parameters": ["length"], "locked": True})
        service = client.app.state.service
        project = client.portal.call(service.resume_ai, project["id"], project["current_version"]).model_dump()
        before = service.store.load_raw(project["id"]), stored_files(service.store)
        with pytest.raises(DesignError, match="锁定"):
            client.portal.call(lambda: service.tool(project["id"], "set_feature_order", project["current_version"],
                {"feature_ids": ["block", "hole", "finish"]}, actor="ai"))
        assert (service.store.load_raw(project["id"]), stored_files(service.store)) == before


def test_reorder_missing_selected_source_fails_before_commit(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = seed(client, include_hole=False)
        project = change(client, url, project, "set_feature_suppression", {"feature_id": "finish", "suppressed": True})
        project = change(client, url, project, "create_feature", {"feature": input_feature(order_project()["features"][1])})
        edge = next(item for item in project["geometry"]["parts"][0]["topology_refs"] if item["kind"] == "edge"
                    and item["geometry_type"] == "CIRCLE" and item["selectable"] and item["point_mm"][2] == 20)
        project = change(client, url, project, "create_feature", {"feature": {
            "feature_id": "rim-finish", "name": "孔口倒角", "type": "chamfer", "depends_on": ["block"],
            "parameters": {"target_feature_id": "block", "size": .5, "edge_set": "selected",
                "edge_reference_id": edge["reference_id"], "edge_fingerprint": edge["fingerprint"],
                "edge_part_id": "block", "topology_design_version": project["current_version"]}}})
        store = client.app.state.service.store
        before = store.load_raw(project["id"]), store.versions(project["id"]), stored_files(store)
        response = client.post(f"{url}/tools", json={"tool": "set_feature_order", "expected_version": project["current_version"],
            "arguments": {"feature_ids": ["block", "finish", "rim-finish", "hole"]}})
        assert response.status_code == 422 and "geometry_failure" in response.text, response.text
        assert (store.load_raw(project["id"]), store.versions(project["id"]), stored_files(store)) == before


def test_pocket_floor_datum_reorder_proves_current_stage_or_preserves_frame_and_step(tmp_path):
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        project, url = seed(client, include_hole=False)
        project = change(client, url, project, "set_feature_suppression", {"feature_id": "finish", "suppressed": True})
        project = change(client, url, project, "apply_design_changes", {"idempotency_key": "pocket-floor", "changes": [
            {"tool": "create_sketch", "arguments": {"sketch": rectangle("pocket-profile", "XY", [5, 5, 20], 10, 10)}},
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": "pocket", "name": "盲口袋", "type": "cut", "depends_on": ["block"],
                "parameters": {"sketch_id": "pocket-profile", "length": 2, "reverse": True}}}},
        ]})
        part = project["geometry"]["parts"][0]
        floor = next(item for item in part["topology_refs"] if item["kind"] == "face" and item["geometry_type"] == "PLANE"
                     and item["selectable"] and item["point_mm"][2] == 18 and item["area_mm2"] == 100)
        assert floor["source_status"] == "unique" and len(floor["source_keys"]) == 1
        source_key = floor["source_keys"][0]
        project = change(client, url, project, "create_datum", {"definition_id": "block", "datum": {
            "datum_id": "floor", "name": "口袋底面", "kind": "plane", "pose": {"translation_mm": floor["point_mm"]},
            "topology_source": {"part_id": "block", "reference_id": floor["reference_id"],
                "fingerprint": floor["fingerprint"], "design_version": project["current_version"]}}})
        project = change(client, url, project, "apply_design_changes", {"idempotency_key": "floor-consumer", "changes": [
            {"tool": "create_sketch", "arguments": {"sketch": {
                "sketch_id": "floor-hole", "name": "底面孔", "plane": "XY", "origin": [0, 0, 0],
                "datum_definition_id": "block", "datum_id": "floor",
                "entities": [{"entity_id": "rim", "type": "circle", "center": [0, 0], "radius": .5}],
                "constraints": []}}},
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": "floor-consumer", "name": "底面盲孔", "type": "hole", "depends_on": ["block"],
                "parameters": {"sketch_id": "floor-hole", "length": 1, "reverse": True}}}},
        ]})
        store = client.app.state.service.store
        previous_frame = copy.deepcopy(project["part_definitions"][0]["datums"][0]["pose"])
        expected_shape = cq.Solid.makeBox(20, 20, 20).cut(cq.Solid.makeBox(10, 10, 2, cq.Vector(5, 5, 18))).cut(
            cq.Solid.makeCylinder(.5, 1, cq.Vector(10, 10, 17))).clean()
        directory = artifact_directory(tmp_path, "datum-before-order")
        compare_material(step(client, project, directory), expected_shape, directory)
        old_version = project["current_version"]
        old_raw, old_step = store.load_raw(project["id"]), (directory / "model.step").read_bytes()
        project = change(client, url, project, "set_feature_order", {"feature_ids": ["block", "pocket", "floor-consumer", "finish"]})
        datum = project["part_definitions"][0]["datums"][0]
        assert datum["topology_source"]["source_key"] == source_key and datum["pose"] == previous_frame
        assert datum["status"] == "valid" and datum["topology_source"]["design_version"] == project["current_version"]
        directory = artifact_directory(tmp_path, "datum-valid-order")
        compare_material(step(client, project, directory), expected_shape, directory)
        before = store.load_raw(project["id"]), store.versions(project["id"]), stored_files(store)
        response = client.post(f"{url}/tools", json={"tool": "set_feature_order", "expected_version": project["current_version"],
            "arguments": {"feature_ids": ["block", "floor-consumer", "pocket", "finish"]}})
        assert response.status_code == 422 and "missing_sketch_datum" in response.text, response.text
        assert (store.load_raw(project["id"]), store.versions(project["id"]), stored_files(store)) == before
        assert client.get(url).json() == project
        assert store.load_raw(project["id"], old_version) == old_raw
        assert client.get(f"{url}/export/step", params={"version": old_version}).content == old_step
