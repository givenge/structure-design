"""Full HTTP workflow with the real, isolated OCCT worker and persisted files."""
import csv
import io
import time

import cadquery as cq
import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from auth_helpers import login


def wait_for_task(client, url, task_id):
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        task = client.get(f"{url}/tasks/{task_id}").json()
        if task["status"] in ("completed", "failed", "paused", "cancelled"):
            return task
        time.sleep(0.05)
    raise AssertionError("agent task did not finish")


@pytest.mark.integration
def test_real_edit_check_rollback_export_restore_and_agent(tmp_path):
    data = tmp_path / "project-store"
    with TestClient(create_app(data)) as client:
        login(client)
        response = client.post("/api/v1/projects", json={"name": "工程闭环回归", "template_id": "enclosure"})
        assert response.status_code == 200, response.text
        project = response.json()
        project_id = project["id"]
        url = f"/api/v1/projects/{project_id}"
        original_volume = project["geometry"]["exact"]["volume_mm3"]

        def tool(name, arguments):
            nonlocal project
            response = client.post(f"{url}/tools", json={
                "tool": name, "expected_version": project["current_version"], "arguments": arguments,
            })
            assert response.status_code == 200, response.text
            payload = response.json()
            project = payload["project"]
            assert project["geometry"]["design_version"] == project["current_version"]
            assert all(check["design_version"] == project["current_version"] for check in project["checks"])
            return payload["result"]

        assert project["geometry"]["exact"]["valid"]
        assert project["status"] == "needs_review"
        assert not [c for c in project["checks"] if c["status"] == "fail"]
        assert any(c["status"] == "not_checked" for c in project["checks"])

        tool("create_feature", {"feature": {
            "feature_id": "connector", "name": "连接器包络", "type": "component",
            "parameters": {"x": 20, "y": 20, "z": 8, "length": 20, "width": 8, "height": 5},
            "depends_on": ["shell"],
        }})
        collisions = [c for c in project["checks"] if c["rule_id"] == "component.interference" and c["status"] == "fail"]
        assert collisions and any("connector" in c["feature_ids"] for c in collisions)

        tool("update_feature_parameters", {"feature_id": "connector", "parameters": {"x": 108, "y": 80}})
        assert not [c for c in project["checks"] if c["status"] == "fail"]
        assert project["geometry"]["recomputed_feature_ids"] == ["connector"]
        tool("update_feature_parameters", {"feature_id": "shell", "parameters": {"wall_thickness": 2.4}})
        assert project["geometry"]["exact"]["volume_mm3"] > original_volume

        version = project["current_version"]
        before = client.get(f"{url}/export/step", params={"version": version}).content
        invalid = client.post(f"{url}/tools", json={
            "tool": "update_feature_parameters", "expected_version": version,
            "arguments": {"feature_id": "shell", "parameters": {"wall_thickness": 100}},
        })
        assert invalid.status_code == 422
        assert client.get(url).json()["current_version"] == version
        assert client.get(f"{url}/export/step", params={"version": version}).content == before
        conflict = client.post(f"{url}/tools", json={
            "tool": "recompute_model", "expected_version": 1, "arguments": {},
        })
        assert conflict.status_code == 409

        step = tmp_path / "download.step"
        step.write_bytes(before)
        imported = cq.importers.importStep(str(step)).val()
        assert imported.isValid() and len(imported.Solids()) == 2
        assert imported.Volume() == pytest.approx(project["geometry"]["exact"]["volume_mm3"], rel=1e-7)
        assert imported.BoundingBox().xlen == pytest.approx(150, abs=1e-5)
        assert imported.BoundingBox().zlen == pytest.approx(42.2, abs=1e-5)
        exported = client.get(f"{url}/export/json", params={"version": version}).json()["project"]
        assert exported["current_version"] == version
        exported_feature_ids = {feature["feature_id"] for feature in exported["features"]}
        assert {"connector", "locator-front", "locator-back"} <= exported_feature_ids
        assert len(client.get(f"{url}/export/stl", params={"version": version}).content) > 84
        bom = client.get(f"{url}/export/bom", params={"version": version})
        rows = list(csv.DictReader(io.StringIO(bom.content.decode("utf-8-sig"))))
        assert sum(r["kind"] == "manufactured" for r in rows) == 2

        restored = client.post(f"{url}/restore", json={"expected_version": version, "version": 1})
        assert restored.status_code == 200, restored.text
        project = restored.json()
        assert project["current_version"] == version + 1
        restored_feature_ids = {feature["feature_id"] for feature in project["features"]}
        assert "connector" not in restored_feature_ids
        assert {"locator-front", "locator-back"} <= restored_feature_ids
        assert project["geometry"]["exact"]["volume_mm3"] == pytest.approx(original_volume)
        agent = client.post(f"{url}/agent", json={"expected_version": project["current_version"], "message": "壁厚改为 2.6 mm", "resume": True})
        assert agent.status_code == 202, agent.text
        task = wait_for_task(client, url, agent.json()["task_id"])
        assert task["status"] == "completed", task
        result = task["result"]
        project = result["project"]
        assert any(c["tool"] == "update_feature_parameters" for c in result["tool_calls"])
        assert next(f for f in project["features"] if f["feature_id"] == "shell")["parameters"]["wall_thickness"] == 2.6

        optimization = tool("generate_candidate", {"count": 12, "seed": 17})
        assert len(optimization["candidates"]) == 12
        assert optimization["seed"] == 17
        assert optimization["project_id"] == project_id
        assert optimization["count"] == 12
        assert len(optimization["source_project_sha256"]) == len(optimization["input_sha256"]) == 64
        assert optimization["constraints"] and optimization["objective_definitions"]
        assert any(c["feasible"] for c in optimization["candidates"])
        for candidate in optimization["candidates"]:
            assert "project" in candidate
            if candidate["feasible"]:
                assert candidate["score"] is not None
                assert not candidate["failures"]
                assert not any(c["status"] == "fail" and c["severity"] == "error" for c in candidate["checks"])
            else:
                assert candidate["score"] is None
                assert candidate["failures"]
        persisted_version = project["current_version"]
        source_version = project["current_version"]
        current_shell = next(feature for feature in project["features"] if feature["type"] == "shell")
        source_features = {feature["feature_id"]: feature for feature in project["features"]}
        selected = next(candidate for candidate in optimization["candidates"]
                        if candidate["feasible"] and candidate["parameters"] != current_shell["parameters"]
                        and any(source_features[path.rsplit(".", 1)[0]]["parameters"][path.rsplit(".", 1)[1]] != value
                                for path, value in candidate["variable_values"].items()
                                if path.rsplit(".", 1)[0] != "shell"))
        assert len(selected["candidate_sha256"]) == 64
        applied = tool("apply_candidate", {"run_id": optimization["run_id"],
                                            "candidate_id": selected["candidate_id"]})
        assert applied["candidate_run_id"] == optimization["run_id"]
        assert applied["candidate_id"] == selected["candidate_id"]
        assert applied["replayed"] is False
        assert project["current_version"] == source_version + 1
        assert any(path.rsplit(".", 1)[0] != "shell"
                   and source_features[path.rsplit(".", 1)[0]]["parameters"][path.rsplit(".", 1)[1]] != value
                   for path, value in selected["variable_values"].items())
        for path, value in selected["variable_values"].items():
            feature_id, parameter = path.rsplit(".", 1)
            applied_feature = next(feature for feature in project["features"]
                                   if feature["feature_id"] == feature_id)
            assert applied_feature["parameters"][parameter] == value
        applied_shell = next(feature for feature in project["features"] if feature["type"] == "shell")
        assert applied_shell["parameters"] == selected["parameters"]
        assert project["geometry"]["exact"]["valid"]
        assert project["geometry"]["design_version"] == project["current_version"]
        event = project["history"][-1]
        assert event["candidate_run_id"] == optimization["run_id"]
        assert event["candidate_id"] == selected["candidate_id"]
        assert event["candidate_run_sha256"]
        applied_step = tmp_path / "applied-candidate.step"
        applied_step.write_bytes(client.get(f"{url}/export/step", params={"version": project["current_version"]}).content)
        applied_shape = cq.importers.importStep(str(applied_step)).val()
        assert applied_shape.isValid() and applied_shape.Volume() == pytest.approx(
            project["geometry"]["exact"]["volume_mm3"], rel=1e-7)
        replay = client.post(f"{url}/tools", json={
            "tool": "apply_candidate", "expected_version": source_version,
            "arguments": {"run_id": optimization["run_id"], "candidate_id": selected["candidate_id"]},
        })
        assert replay.status_code == 200, replay.text
        assert replay.json()["result"]["replayed"] is True
        assert replay.json()["project"]["current_version"] == source_version + 1
        stale_apply = client.post(f"{url}/tools", json={
            "tool": "apply_candidate", "expected_version": source_version + 1,
            "arguments": {"run_id": optimization["run_id"], "candidate_id": selected["candidate_id"]},
        })
        assert stale_apply.status_code == 409
        assert stale_apply.json()["detail"]["code"] == "stale_candidates"
        persisted_version = project["current_version"]
        assert client.get(url).json()["current_version"] == persisted_version
        assert len(client.get(f"{url}/versions").json()) == persisted_version

    with TestClient(create_app(data)) as reopened:
        login(reopened)
        loaded = reopened.get(url).json()
        assert loaded["current_version"] == persisted_version
        assert loaded["geometry"]["design_version"] == persisted_version
        assert loaded["geometry"]["exact"]["valid"]

