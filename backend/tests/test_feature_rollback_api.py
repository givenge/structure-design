"""Persistent history cursors must rebuild real CAD and keep dormant author data."""
import copy
import asyncio
import json
import math

import cadquery as cq
import pytest
from fastapi.testclient import TestClient

from app.cad import build_geometry
from app.domain import Project
from app.main import create_app
from app.service import DesignService
from app.store import DesignError, Store
from auth_helpers import login
from test_auth import PASSWORD, create_account
from test_cad import _boolean_project
from test_feature_history_order import artifact_directory, circle, compare_material, order_project
from test_feature_history_order_api import seed, step
from test_feature_suppression_boundaries import assert_step
from test_named_parameters_api import change, cylinder_project, stored_files
from test_sketch_features import rectangle


def cursor(client, url, project, anchor):
    return change(client, url, project, "set_rollback_position", {"before_feature_id": anchor})


def preserved(store, project):
    return store.load_raw(project["id"]), store.versions(project["id"]), stored_files(store)


def assert_material(client, project, expected, tmp_path, name):
    directory = artifact_directory(tmp_path, name)
    (directory / "project.json").write_text(json.dumps(project, ensure_ascii=False, indent=2))
    compare_material(step(client, project, directory), expected, directory)


def test_cursor_step_insert_before_json_replay_and_history_restore(tmp_path):
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        project, url = seed(client)
        store = client.app.state.service.store
        original = copy.deepcopy(project)
        original_raw = store.load_raw(project["id"])
        original_files = stored_files(store)
        base = cq.Solid.makeBox(20, 20, 20)
        hole = cq.Solid.makeCylinder(2, 20, cq.Vector(10, 10, 0))
        finished = cq.Workplane("XY").newObject([base.cut(hole).clean()]).edges().chamfer(.5).val()
        assert_material(client, project, finished, tmp_path, "cursor-initial")

        project = cursor(client, url, project, "hole")
        root_version = project["current_version"]
        assert project["rollback_before_feature_id"] == "hole" and project["ai_paused"]
        assert_material(client, project, base, tmp_path, "cursor-root")
        assert project["geometry"]["exact"]["volume_mm3"] == pytest.approx(8000, abs=1e-7)
        assert [(item["feature_id"], item["suppressed"], item["status"]) for item in project["features"]] == [
            ("block", False, "valid"), ("hole", False, "dirty"), ("finish", False, "dirty")]
        assert project["instances"] == original["instances"]
        assert [item["created_at"] for item in project["features"]] == [item["created_at"] for item in original["features"]]
        document = client.get(f"{url}/export/json", params={"version": root_version})
        copied_response = client.post("/api/v1/projects/imports/json", content=document.content,
                                      headers={"Content-Type": "application/json"})
        assert copied_response.status_code == 200, copied_response.text
        copied = copied_response.json()
        copied_url = f"/api/v1/projects/{copied['id']}"
        assert copied["rollback_before_feature_id"] == "hole"
        assert [(item["feature_id"], item["created_at"], item["suppressed"]) for item in copied["features"]] == [
            (item["feature_id"], item["created_at"], item["suppressed"]) for item in original["features"]]
        assert_material(client, copied, base, tmp_path, "cursor-json-partial-copy")
        copied = cursor(client, copied_url, copied, None)
        assert_material(client, copied, finished, tmp_path, "cursor-json-copy-resumed")

        request = {"tool": "apply_design_changes", "expected_version": project["current_version"], "arguments": {
            "idempotency_key": "cursor-forward", "changes": [
                {"tool": "set_rollback_position", "arguments": {"before_feature_id": "finish"}}]}}
        result = client.post(f"{url}/tools", json=request)
        assert result.status_code == 200, result.text
        project = result.json()["project"]
        before = preserved(store, project)
        replay = client.post(f"{url}/tools", json=request)
        assert replay.status_code == 200 and replay.json()["result"]["replayed"]
        assert preserved(store, project) == before
        assert_material(client, project, base.cut(hole).clean(), tmp_path, "cursor-hole")
        assert project["geometry"]["exact"]["volume_mm3"] == pytest.approx(8000 - 80 * math.pi, abs=1e-7)

        profile = circle("second-hole-profile", 1)
        profile["entities"][0]["center"] = [4, 4]
        project = change(client, url, project, "apply_design_changes", {"idempotency_key": "cursor-insert", "changes": [
            {"tool": "create_sketch", "arguments": {"sketch": profile}},
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": "second-hole", "name": "第二孔", "type": "hole", "depends_on": ["block"],
                "parameters": {"sketch_id": "second-hole-profile", "length": 20}}}},
        ]})
        assert [item["feature_id"] for item in project["features"]] == ["block", "hole", "second-hole", "finish"]
        assert project["rollback_before_feature_id"] == "finish"
        second = cq.Solid.makeCylinder(1, 20, cq.Vector(4, 4, 0))
        assert_material(client, project, base.cut(hole).cut(second).clean(), tmp_path, "cursor-inserted")
        project = cursor(client, url, project, None)
        final = cq.Workplane("XY").newObject([base.cut(hole).cut(second).clean()]).edges().chamfer(.5).val()
        assert_material(client, project, final, tmp_path, "cursor-full")
        exported = client.get(f"{url}/export/json", params={"version": project["current_version"]})
        assert exported.status_code == 200, exported.text
        assert exported.json()["project"]["rollback_before_feature_id"] is None
        assert client.get(url).json() == project
        assert store.load_raw(project["id"], original["current_version"]) == original_raw
        assert all(stored_files(store)[name] == digest for name, digest in original_files.items())

        response = client.post(f"{url}/restore", json={"expected_version": project["current_version"], "version": root_version})
        assert response.status_code == 200, response.text
        project = response.json()
        assert project["rollback_before_feature_id"] == "hole"
        assert [item["feature_id"] for item in project["features"]] == ["block", "hole", "finish"]
        assert_material(client, project, base, tmp_path, "cursor-restored-history")


def test_cursor_follow_identity_delete_anchor_and_invalid_insertion_are_atomic(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = seed(client)
        store = client.app.state.service.store
        project = cursor(client, url, project, "hole")
        before = preserved(store, project)
        for arguments, status, code in [({"before_feature_id": "missing"}, 404, "feature_not_found"),
                ({"before_feature_id": "unsafe/path"}, 422, None), ({"before_feature_id": True}, 422, None), ({}, 422, None)]:
            response = client.post(f"{url}/tools", json={"tool": "set_rollback_position",
                "expected_version": project["current_version"], "arguments": arguments})
            assert response.status_code == status, response.text
            assert code is None or code in response.text
            assert preserved(store, project) == before
        response = client.post(f"{url}/tools", json={"tool": "create_feature", "expected_version": project["current_version"],
            "arguments": {"before_feature_id": "finish", "feature": {
                "feature_id": "new-hole", "name": "新孔", "type": "hole", "depends_on": ["block"],
                "parameters": {"sketch_id": "hole-profile", "length": 20}}}})
        assert response.status_code == 422 and "invalid_rollback_position" in response.text, response.text
        assert preserved(store, project) == before
        project = change(client, url, project, "set_feature_order", {"feature_ids": ["block", "finish", "hole"]})
        assert project["rollback_before_feature_id"] == "hole"
        assert {item.feature_id for item in Project.model_validate(project).active_features} == {"block", "finish"}
        project = change(client, url, project, "set_feature_order", {"feature_ids": ["block", "hole", "finish"]})
        project = change(client, url, project, "delete_feature", {"feature_id": "hole", "confirm": True})
        assert project["rollback_before_feature_id"] == "finish"
        assert project["geometry"]["exact"]["volume_mm3"] == pytest.approx(8000, abs=1e-7)
        project = change(client, url, project, "delete_feature", {"feature_id": "finish", "confirm": True})
        assert project["rollback_before_feature_id"] is None and len(project["features"]) == 1


def test_cursor_before_root_preserves_suppression_without_false_geometry(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = seed(client)
        project = change(client, url, project, "set_feature_suppression", {"feature_id": "finish", "suppressed": True})
        original = copy.deepcopy(project)
        project = cursor(client, url, project, "block")
        assert project["geometry"] is None and project["checks"] == [] and project["assembly"] == []
        assert [(item["suppressed"], item["status"]) for item in project["features"]] == [
            (False, "dirty"), (False, "dirty"), (True, "suppressed")]
        assert project["part_definitions"] == original["part_definitions"] and project["instances"] == original["instances"]
        assert client.get(f"{url}/export/step", params={"version": project["current_version"]}).status_code >= 400
        project = cursor(client, url, project, None)
        assert [(item["suppressed"], item["status"]) for item in project["features"]] == [
            (False, "valid"), (False, "valid"), (True, "suppressed")]
        assert project["geometry"]["exact"]["volume_mm3"] == pytest.approx(8000 - 80 * math.pi, abs=1e-7)


def test_cursor_lock_cas_permission_and_idempotency_conflicts_keep_files(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = seed(client)
        project = change(client, url, project, "set_parameter_locks", {"feature_id": "block", "parameters": ["length"], "locked": True})
        service = client.app.state.service
        current = client.portal.call(service.resume_ai, project["id"], project["current_version"])
        project = current.model_dump()
        before = preserved(service.store, project)
        with pytest.raises(DesignError, match="锁定"):
            client.portal.call(lambda: service.tool(project["id"], "set_rollback_position", project["current_version"],
                {"before_feature_id": "hole"}, actor="ai"))
        assert preserved(service.store, project) == before
        response = client.post(f"{url}/tools", json={"tool": "set_rollback_position", "expected_version": 1,
            "arguments": {"before_feature_id": "hole"}})
        assert response.status_code == 409, response.text
        assert preserved(service.store, project) == before
        create_account(client, "cursor-viewer")
        assert client.put(f"{url}/members", json={"username": "cursor-viewer", "role": "viewer"}).status_code == 200
        token = client.post("/api/v1/auth/login", json={"username": "cursor-viewer", "password": PASSWORD}).json()["token"]
        client.headers["X-Session-Token"] = token
        response = client.post(f"{url}/tools", json={"tool": "set_rollback_position", "expected_version": project["current_version"],
            "arguments": {"before_feature_id": "hole"}})
        assert response.status_code == 403, response.text
        assert preserved(service.store, project) == before


def test_dormant_root_keeps_material_pose_and_rejects_new_references(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = cylinder_project(client)
        project = change(client, url, project, "create_datum", {"definition_id": "right", "datum": {
            "datum_id": "frame", "name": "坐标系", "kind": "frame"}})
        project = change(client, url, project, "update_part_instance_pose", {"instance_id": "right", "pose": {"translation_mm": [2, 3, 4]}})
        original = copy.deepcopy(project)
        project = cursor(client, url, project, "right")
        assert project["instances"] == original["instances"] and project["part_definitions"] == original["part_definitions"]
        assert {item["part_id"] for item in project["geometry"]["parts"]} == {"left"}
        assert {row["definition_id"] for row in client.get(f"{url}/bom", params={"version": project["current_version"]}).json()["rows"]} == {"left"}
        assert_step(client, project, cq.Solid.makeCylinder(5, 4), 1)
        before = preserved(client.app.state.service.store, project)
        response = client.post(f"{url}/tools", json={"tool": "create_datum", "expected_version": project["current_version"],
            "arguments": {"definition_id": "right", "datum": {"datum_id": "new", "name": "新基准", "kind": "plane"}}})
        assert response.status_code == 409 and "part_geometry_missing" in response.text, response.text
        assert preserved(client.app.state.service.store, project) == before
        project = cursor(client, url, project, None)
        assert project["instances"] == original["instances"] and project["part_definitions"] == original["part_definitions"]
        expected = cq.Compound.makeCompound([cq.Solid.makeCylinder(5, 4), cq.Solid.makeCylinder(5, 5, cq.Vector(32, 3, 4))])
        assert_step(client, project, expected, 2)


def test_split_deleted_instance_stays_deleted_across_cursor_transitions(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "blank"}).json()
        url = f"/api/v1/projects/{project['id']}"
        raw = _boolean_project("split")
        project = change(client, url, project, "apply_design_changes", {"idempotency_key": "split-seed", "changes": [
            *[{"tool": "create_sketch", "arguments": {"sketch": sketch}} for sketch in raw["sketches"]],
            *[{"tool": "create_feature", "arguments": {"feature": item}} for item in raw["features"]],
        ]})
        split_parts = project["geometry"]["parts"]
        assert len(split_parts) == 2
        removed, retained = split_parts[0]["part_id"], split_parts[1]["part_id"]
        original = copy.deepcopy(project)
        project = change(client, url, project, "delete_part_instance", {"instance_id": removed, "confirm": True})
        assert {part["part_id"] for part in project["geometry"]["parts"]} == {retained}
        deleted_configuration = copy.deepcopy(project)
        for anchor in ("operation", "tool", "operation", None):
            project = cursor(client, url, project, anchor)
            assert removed not in {item["instance_id"] for item in project["instances"]}
            assert project["instances"] == deleted_configuration["instances"]
            assert {item["definition_id"] for item in project["part_definitions"]} == {
                item["definition_id"] for item in original["part_definitions"]}
            if anchor == "tool":
                assert {part["part_id"] for part in project["geometry"]["parts"]} == {"target"}
            elif anchor == "operation":
                assert {part["part_id"] for part in project["geometry"]["parts"]} == {"target", "tool"}
            else:
                assert {part["part_id"] for part in project["geometry"]["parts"]} == {retained}
        expected = cq.Solid.makeCylinder(5, 10).cut(cq.Solid.makeBox(2, 20, 10, cq.Vector(-1, -10, 0)))
        retained_shape = min(expected.Solids(), key=lambda solid: abs(solid.Center().x - project["geometry"]["parts"][0]["bbox"]["min"][0]))
        actual = cq.importers.importStep(str(client.app.state.service.store.artifact_dir(
            project["id"], project["current_version"]) / "model.step")).val()
        assert len(actual.Solids()) == 1
        assert actual.Volume() == pytest.approx(retained_shape.Volume(), abs=1e-7)


def test_pocket_datum_sleeps_rejects_new_use_recovers_and_failed_resume_keeps_version(tmp_path):
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        project, url = seed(client, include_hole=False)
        project = change(client, url, project, "set_feature_suppression", {"feature_id": "finish", "suppressed": True})
        project = change(client, url, project, "apply_design_changes", {"idempotency_key": "cursor-pocket", "changes": [
            {"tool": "create_sketch", "arguments": {"sketch": rectangle("pocket-profile", "XY", [5, 5, 20], 10, 10)}},
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": "pocket", "name": "盲口袋", "type": "cut", "depends_on": ["block"],
                "parameters": {"sketch_id": "pocket-profile", "length": 2, "reverse": True}}}},
        ]})
        floor = next(item for item in project["geometry"]["parts"][0]["topology_refs"]
                     if item["kind"] == "face" and item["geometry_type"] == "PLANE" and item["selectable"]
                     and item["point_mm"][2] == 18 and item["area_mm2"] == 100)
        project = change(client, url, project, "create_datum", {"definition_id": "block", "datum": {
            "datum_id": "floor", "name": "口袋底面", "kind": "plane", "pose": {"translation_mm": floor["point_mm"]},
            "topology_source": {"part_id": "block", "reference_id": floor["reference_id"],
                "fingerprint": floor["fingerprint"], "design_version": project["current_version"]}}})
        project = change(client, url, project, "apply_design_changes", {"idempotency_key": "cursor-consumer", "changes": [
            {"tool": "create_sketch", "arguments": {"sketch": {
                "sketch_id": "floor-hole", "name": "底面孔", "plane": "XY", "origin": [0, 0, 0],
                "datum_definition_id": "block", "datum_id": "floor",
                "entities": [{"entity_id": "rim", "type": "circle", "center": [0, 0], "radius": .5}], "constraints": []}}},
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": "floor-consumer", "name": "底面盲孔", "type": "hole", "depends_on": ["block"],
                "parameters": {"sketch_id": "floor-hole", "length": 1, "reverse": True}}}},
        ]})
        original = copy.deepcopy(project)
        datum = original["part_definitions"][0]["datums"][0]
        pocket = cq.Solid.makeBox(10, 10, 2, cq.Vector(5, 5, 18))
        expected = cq.Solid.makeBox(20, 20, 20).cut(pocket).cut(cq.Solid.makeCylinder(.5, 1, cq.Vector(10, 10, 17))).clean()
        assert_material(client, project, expected, tmp_path, "cursor-datum-initial")
        project = cursor(client, url, project, "pocket")
        assert project["part_definitions"][0]["datums"][0] == datum
        assert "floor-hole" not in {item["sketch_id"] for item in project["geometry"]["sketch_reports"]}
        assert project["sketches"] == original["sketches"]
        assert_material(client, project, cq.Solid.makeBox(20, 20, 20), tmp_path, "cursor-datum-sleeping")
        document = client.get(f"{url}/export/json", params={"version": project["current_version"]})
        imported = client.post("/api/v1/projects/imports/json", content=document.content,
                               headers={"Content-Type": "application/json"})
        assert imported.status_code == 200, imported.text
        copied = imported.json()
        assert copied["rollback_before_feature_id"] == "pocket"
        assert copied["sketches"] == project["sketches"]
        copied_datum = copied["part_definitions"][0]["datums"][0]
        assert copied_datum["pose"] == datum["pose"] and copied_datum["status"] == "valid"
        assert copied_datum["topology_source"]["design_version"] == datum["topology_source"]["design_version"]
        assert copied_datum["topology_source"]["topology_origin"] == {
            "project_id": project["id"], "design_version": datum["topology_source"]["design_version"]}
        copied = cursor(client, f"/api/v1/projects/{copied['id']}", copied, None)
        assert copied["part_definitions"][0]["datums"][0]["topology_source"]["topology_origin"] is None
        assert copied["part_definitions"][0]["datums"][0]["pose"] == datum["pose"]
        assert_material(client, copied, expected, tmp_path, "cursor-datum-json-resumed")
        project = change(client, url, project, "update_design_brief", {"request_text": "回滚检查"})
        assert project["part_definitions"][0]["datums"][0] == datum
        store = client.app.state.service.store
        before = preserved(store, project)
        new_sketch = {**original["sketches"][-1], "sketch_id": "new-consumer-profile"}
        response = client.post(f"{url}/tools", json={"tool": "create_sketch", "expected_version": project["current_version"],
            "arguments": {"sketch": new_sketch}})
        assert response.status_code == 409 and "stale_sketch_datum" in response.text, response.text
        assert preserved(store, project) == before
        current_face = next(item for item in project["geometry"]["parts"][0]["topology_refs"]
                            if item["kind"] == "face" and item["geometry_type"] == "PLANE" and item["selectable"]
                            and item["point_mm"][2] == 20)
        response = client.post(f"{url}/tools", json={"tool": "add_drawing_annotation", "expected_version": project["current_version"],
            "arguments": {"annotation": {"annotation_id": "sleeping-datum", "kind": "geometric", "value": .1,
                "symbol": "parallelism", "datum_ids": ["floor"], "source_kind": "user_instruction", "source_reference": "基准引用检查",
                "brep_part_id": "block", "brep_reference_id": current_face["reference_id"],
                "brep_design_version": project["current_version"]}}})
        assert response.status_code == 409 and "stale_annotation_datum" in response.text, response.text
        assert preserved(store, project) == before
        project = cursor(client, url, project, None)
        recovered = project["part_definitions"][0]["datums"][0]
        assert recovered["status"] == "valid" and recovered["pose"] == datum["pose"]
        assert recovered["topology_source"]["source_key"] == datum["topology_source"]["source_key"]
        assert recovered["topology_source"]["design_version"] == project["current_version"]
        assert_material(client, project, expected, tmp_path, "cursor-datum-resumed")
        project = cursor(client, url, project, "pocket")
        project = change(client, url, project, "update_feature_parameters", {"feature_id": "pocket", "parameters": {"length": 30}})
        before = preserved(store, project)
        response = client.post(f"{url}/tools", json={"tool": "set_rollback_position", "expected_version": project["current_version"],
            "arguments": {"before_feature_id": None}})
        assert response.status_code == 422 and "geometry_failure" in response.text, response.text
        assert "datum" in response.text
        assert preserved(store, project) == before and client.get(url).json() == project
        project = change(client, url, project, "update_feature_parameters", {"feature_id": "pocket", "parameters": {"length": 2}})
        project = cursor(client, url, project, None)
        assert_material(client, project, expected, tmp_path, "cursor-datum-repaired")


def test_durable_rollback_step_cad_audit_and_replay_commit_once(tmp_path):
    store = Store(tmp_path / "data")
    owner = store.create_initial_admin("admin", "test-hash")
    service = DesignService(store, build=build_geometry)
    try:
        project = asyncio.run(service.create(owner_id=owner["id"], template_id="blank"))
        raw = order_project()
        project, _ = asyncio.run(service.tool(project.id, "apply_design_changes", project.current_version, {
            "idempotency_key": "task-cursor-seed", "changes": [
                {"tool": "update_design_spec", "arguments": {"patch": {"process": "fdm"}}},
                *[{"tool": "create_sketch", "arguments": {"sketch": item}} for item in raw["sketches"]],
                *[{"tool": "create_feature", "arguments": {"feature": {key: item[key] for key in (
                    "feature_id", "name", "type", "parameters", "depends_on")}}} for item in raw["features"]],
            ]}, actor_user_id=owner["id"]))
        project = asyncio.run(service.resume_ai(project.id, project.current_version, owner["id"]))
        source_version = project.current_version
        task = store.create_task(project.id, owner["id"], source_version, {"message": "回滚到孔之前", "attempt": 0})
        assert store.claim_task("cursor-worker-1")["id"] == task["id"]
        arguments = {"before_feature_id": "hole"}
        key = "0:rollback-call"
        begun = store.begin_task_step(task["id"], "cursor-worker-1", key, "set_rollback_position", arguments)
        assert begun == {"status": "running", "source_version": source_version, "result": None}
        project, result = asyncio.run(service.tool(project.id, "set_rollback_position", source_version, arguments,
            actor="ai", actor_user_id=owner["id"], task_context={
                "task_id": task["id"], "worker_id": "cursor-worker-1", "step_key": key}))
        assert project.current_version == source_version + 1 and project.rollback_before_feature_id == "hole"
        directory = artifact_directory(tmp_path, "cursor-durable-task")
        actual_path = store.artifact_dir(project.id, project.current_version) / "model.step"
        actual = cq.importers.importStep(str(actual_path)).val()
        compare_material(actual, cq.Solid.makeBox(20, 20, 20), directory)
        with store.connect() as db:
            assert db.execute("SELECT COUNT(*) FROM operations WHERE tool='set_rollback_position' AND version=?",
                              (project.current_version,)).fetchone()[0] == 1
            status, saved_result = db.execute("SELECT status,result_json FROM task_steps WHERE task_id=? AND step_key=?",
                                             (task["id"], key)).fetchone()
            assert status == "completed" and json.loads(saved_result) == result
        before = store.load_raw(project.id), stored_files(store), store.versions(project.id)
        store.release_worker_tasks("cursor-worker-1")
        assert store.claim_task("cursor-worker-2")["id"] == task["id"]
        replay = store.begin_task_step(task["id"], "cursor-worker-2", key, "set_rollback_position", arguments)
        assert replay == {"status": "completed", "source_version": source_version, "result": result}
        assert (store.load_raw(project.id), stored_files(store), store.versions(project.id)) == before
        assert store.finish_task(task["id"], "cursor-worker-2", "completed", result=result)
        events = store.task_events(project.id, task["id"])
        assert [event["sequence"] for event in events] == list(range(1, len(events) + 1))
        assert sum(event["event"] == "step_completed" for event in events) == 1
        (directory / "task-receipt.json").write_text(json.dumps({"task": store.get_task(project.id, task["id"]),
            "step": replay, "events": events, "project": project.model_dump()}, ensure_ascii=False, indent=2))
    finally:
        asyncio.run(service.close())
