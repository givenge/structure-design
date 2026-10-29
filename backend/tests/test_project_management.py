from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.attachments import create_attachment_bundle
from app.main import create_app
from app.store import Store
from app.domain import now
from auth_helpers import login
from test_domain_service import fake_geometry


def make_project(client):
    response = client.post("/api/v1/projects", json={"template_id": "enclosure"})
    assert response.status_code == 200, response.text
    return response.json()


def add_running_analysis(store, project, user):
    run_id = str(uuid4())
    store.create_analysis_run({
        "run_id": run_id, "project_id": project["id"], "user_id": user["id"],
        "design_version": project["current_version"], "status": "running",
        "request": {"expected_version": project["current_version"]}, "input_sha256": None,
        "material_revisions": {}, "created_at": now(), "updated_at": now(),
    }, user["id"])
    return run_id


@pytest.mark.parametrize("activity", ["task", "analysis"])
def test_active_project_work_blocks_archive_and_delete(tmp_path, activity):
    with TestClient(create_app(tmp_path, build=fake_geometry)) as client:
        user = login(client)
        project = make_project(client)
        store: Store = client.app.state.service.store
        if activity == "task":
            store.create_task(project["id"], user["id"], project["current_version"],
                              {"message": "待处理任务", "attempt": 0})
        else:
            add_running_analysis(store, project, user)

        archive = client.patch(f"/api/v1/projects/{project['id']}/archive", json={"archived": True})
        assert archive.status_code == 409
        assert archive.json()["detail"]["code"] == "project_busy"
        deleted = client.delete(f"/api/v1/projects/{project['id']}")
        assert deleted.status_code == 409
        assert deleted.json()["detail"]["code"] == "project_busy"
        assert client.get(f"/api/v1/projects/{project['id']}").status_code == 200


def test_archived_project_is_hidden_and_rejects_all_writes_until_restored(tmp_path):
    with TestClient(create_app(tmp_path, build=fake_geometry)) as client:
        login(client)
        project = make_project(client)
        project_id = project["id"]

        archived = client.patch(f"/api/v1/projects/{project_id}/archive", json={"archived": True})
        assert archived.status_code == 200 and archived.json()["archived"] is True
        assert project_id not in {item["id"] for item in client.get("/api/v1/projects").json()}
        write = client.post(f"/api/v1/projects/{project_id}/tools", json={
            "tool": "update_design_spec", "expected_version": project["current_version"],
            "arguments": {"patch": {"min_clearance": 0.75}},
        })
        assert write.status_code == 409
        assert write.json()["detail"]["code"] == "project_archived"
        assert client.app.state.service.store.load(project_id).current_version == project["current_version"]

        restored = client.patch(f"/api/v1/projects/{project_id}/archive", json={"archived": False})
        assert restored.status_code == 200 and restored.json()["archived"] is False
        assert project_id in {item["id"] for item in client.get("/api/v1/projects").json()}
        write = client.post(f"/api/v1/projects/{project_id}/tools", json={
            "tool": "update_design_spec", "expected_version": project["current_version"],
            "arguments": {"patch": {"min_clearance": 0.75}},
        })
        assert write.status_code == 200, write.text


def test_project_delete_cleans_design_analysis_and_attachment_artifacts(tmp_path):
    with TestClient(create_app(tmp_path, build=fake_geometry)) as client:
        user = login(client)
        project = make_project(client)
        store: Store = client.app.state.service.store
        project_id = project["id"]
        project_artifact = store.artifact_dir(project_id, project["current_version"])

        bundle_id, _ = create_attachment_bundle(tmp_path, [("dimensions.csv", b"length,100 mm\n")])
        task = store.create_task(project_id, user["id"], project["current_version"],
                                 {"message": "已完成的附带文件任务", "attempt": 0,
                                  "attachment_bundle_id": bundle_id})
        with store.connect() as db:
            db.execute("UPDATE design_tasks SET status='completed' WHERE id=?", (task["id"],))

        run_id = str(uuid4())
        store.create_analysis_run({
            "run_id": run_id, "project_id": project_id, "user_id": user["id"],
            "design_version": project["current_version"], "status": "failed",
            "request": {"expected_version": project["current_version"]}, "input_sha256": None,
            "material_revisions": {}, "created_at": now(), "updated_at": now(),
        }, user["id"])
        analysis_artifact = store.analysis_artifact_dir(run_id)
        analysis_artifact.mkdir(mode=0o700)
        (analysis_artifact / "worker.log").write_text("test result")
        attachment_artifact = tmp_path / "agent-attachments" / bundle_id
        assert project_artifact.is_dir() and analysis_artifact.is_dir() and attachment_artifact.is_dir()

        deleted = client.delete(f"/api/v1/projects/{project_id}")
        assert deleted.status_code == 200, deleted.text
        assert deleted.json() == {"deleted": True, "artifact_cleanup_pending": False}
        assert not project_artifact.exists() and not analysis_artifact.exists() and not attachment_artifact.exists()
        with store.connect() as db:
            assert db.execute("SELECT COUNT(*) FROM projects WHERE id=?", (project_id,)).fetchone()[0] == 0
            for table in ("versions", "operations", "design_tasks", "analysis_runs", "project_members", "project_archives"):
                assert db.execute(f"SELECT COUNT(*) FROM {table} WHERE project_id=?", (project_id,)).fetchone()[0] == 0
            for table in ("task_events", "task_steps"):
                assert db.execute(f"SELECT COUNT(*) FROM {table} WHERE task_id=?", (task["id"],)).fetchone()[0] == 0
