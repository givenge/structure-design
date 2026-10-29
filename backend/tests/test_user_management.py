from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.attachments import create_attachment_bundle
from app.main import create_app
from app.store import Store
from app.domain import now
from auth_helpers import login
from test_domain_service import fake_geometry


PASSWORD = "UserPassword-2026!"


def create_user(client, username):
    response = client.post("/api/v1/admin/users", json={"username": username, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return response.json()


def add_analysis(store, project, user, *, status):
    run_id = str(uuid4())
    store.create_analysis_run({
        "run_id": run_id, "project_id": project["id"], "user_id": user["id"],
        "design_version": project["current_version"], "status": status,
        "request": {"expected_version": project["current_version"]}, "input_sha256": None,
        "material_revisions": {}, "created_at": now(), "updated_at": now(),
    }, user["id"])
    return run_id


@pytest.mark.parametrize("activity", ["task", "analysis"])
def test_user_delete_is_blocked_by_running_task_or_analysis(tmp_path, activity):
    with TestClient(create_app(tmp_path, build=fake_geometry)) as client:
        admin = login(client)
        member = create_user(client, f"member-{activity}")
        project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
        store: Store = client.app.state.service.store
        store.set_project_member(project["id"], member["username"], "editor")
        if activity == "task":
            store.create_task(project["id"], member["id"], project["current_version"],
                              {"message": "执行中的任务", "attempt": 0})
        else:
            add_analysis(store, project, member, status="running")

        response = client.delete(f"/api/v1/admin/users/{member['id']}")
        assert response.status_code == 409
        assert response.json()["detail"]["code"] == "user_busy"
        assert store.user_by_id(member["id"]) is not None
        assert admin["is_admin"] is True


def test_admin_and_project_owner_accounts_are_protected(tmp_path):
    with TestClient(create_app(tmp_path, build=fake_geometry)) as client:
        admin = login(client)
        admin_token = client.headers["X-Session-Token"]
        response = client.delete(f"/api/v1/admin/users/{admin['id']}")
        assert response.status_code == 409
        assert response.json()["detail"]["code"] == "admin_account_protected"

        owner = create_user(client, "project-owner")
        logged_in = login(client, owner["username"], PASSWORD)
        project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
        client.headers["X-Session-Token"] = admin_token
        response = client.delete(f"/api/v1/admin/users/{owner['id']}")
        assert response.status_code == 409
        assert response.json()["detail"]["code"] == "user_owns_projects"
        assert client.get(f"/api/v1/projects/{project['id']}").status_code == 200
        assert client.app.state.service.store.user_by_id(logged_in["id"]) is not None


def test_password_reset_revokes_target_sessions_but_keeps_admin_session(tmp_path):
    with TestClient(create_app(tmp_path, build=fake_geometry)) as client:
        admin = login(client)
        admin_token = client.headers["X-Session-Token"]
        member = create_user(client, "reset-member")
        login(client, member["username"], PASSWORD)
        old_token = client.headers["X-Session-Token"]
        client.headers["X-Session-Token"] = admin_token

        response = client.put(f"/api/v1/admin/users/{member['id']}/password",
                              json={"password": "NewPassword-2026!"})
        assert response.status_code == 200
        assert client.get("/api/v1/admin/users").status_code == 200
        revoked = client.get("/api/v1/projects", headers={"X-Session-Token": old_token})
        assert revoked.status_code == 401
        new_session = login(client, member["username"], "NewPassword-2026!")
        assert new_session["id"] == member["id"]
        assert admin["is_admin"] is True


def test_user_delete_cleans_account_tasks_analyses_and_files_but_keeps_project_audit(tmp_path):
    with TestClient(create_app(tmp_path, build=fake_geometry)) as client:
        admin = login(client)
        admin_token = client.headers["X-Session-Token"]
        member = create_user(client, "project-editor")
        project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
        store: Store = client.app.state.service.store
        store.set_project_member(project["id"], member["username"], "editor")
        bundle_id, _ = create_attachment_bundle(tmp_path, [("part.csv", b"diameter,16 mm\n")])
        task = store.create_task(project["id"], member["id"], project["current_version"], {
            "message": "已完成的资料任务", "attempt": 0, "attachment_bundle_id": bundle_id,
        })
        with store.connect() as db:
            db.execute("UPDATE design_tasks SET status='completed' WHERE id=?", (task["id"],))
        run_id = add_analysis(store, project, member, status="failed")
        analysis_artifact = store.analysis_artifact_dir(run_id)
        analysis_artifact.mkdir(mode=0o700)
        (analysis_artifact / "result.json").write_text("{}")
        attachment_artifact = tmp_path / "agent-attachments" / bundle_id
        with store.connect() as db:
            operations_before = db.execute("SELECT COUNT(*) FROM operations WHERE project_id=?", (project["id"],)).fetchone()[0]

        login(client, member["username"], PASSWORD)
        client.headers["X-Session-Token"] = admin_token
        response = client.delete(f"/api/v1/admin/users/{member['id']}")
        assert response.status_code == 200, response.text
        assert response.json() == {"deleted": True, "artifact_cleanup_pending": False}
        assert store.user_by_id(member["id"]) is None
        assert not analysis_artifact.exists() and not attachment_artifact.exists()
        assert store.load(project["id"]).current_version == project["current_version"]
        with store.connect() as db:
            assert db.execute("SELECT COUNT(*) FROM sessions WHERE user_id=?", (member["id"],)).fetchone()[0] == 0
            assert db.execute("SELECT COUNT(*) FROM project_members WHERE user_id=?", (member["id"],)).fetchone()[0] == 0
            assert db.execute("SELECT COUNT(*) FROM design_tasks WHERE user_id=?", (member["id"],)).fetchone()[0] == 0
            assert db.execute("SELECT COUNT(*) FROM analysis_runs WHERE user_id=?", (member["id"],)).fetchone()[0] == 0
            for table in ("task_events", "task_steps"):
                assert db.execute(f"SELECT COUNT(*) FROM {table} WHERE task_id=?", (task["id"],)).fetchone()[0] == 0
            assert db.execute("SELECT COUNT(*) FROM operations WHERE project_id=?", (project["id"],)).fetchone()[0] == operations_before
