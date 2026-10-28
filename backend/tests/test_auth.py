import hashlib
import json
import sqlite3
import time
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from app.agent import ConfigPatch, update_config
from app.main import create_app
from app.store import Store
from auth_helpers import login
from test_domain_service import fake_geometry


PASSWORD = "CorrectHorseBatteryStaple42!"


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path, build=fake_geometry)) as client:
        yield client


def create_account(client, username, password=PASSWORD):
    response = client.post("/api/v1/admin/users", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return response.json()


def test_first_admin_setup_password_hash_session_and_logout(client):
    assert client.get("/api/v1/auth/status").json() == {"setup_required": True}
    assert client.get("/api/v1/projects").status_code == 401
    created = client.post("/api/v1/auth/setup", json={"username": "Admin", "password": PASSWORD})
    assert created.status_code == 200, created.text
    assert created.json()["user"] == {"id": created.json()["user"]["id"], "username": "admin", "is_admin": True, "created_at": created.json()["user"]["created_at"]}
    assert client.get("/api/v1/auth/status").json() == {"setup_required": False}
    assert client.post("/api/v1/auth/setup", json={"username": "other", "password": PASSWORD}).status_code == 409
    with closing(sqlite3.connect(client.app.state.service.store.database)) as db:
        stored_hash = db.execute("SELECT password_hash FROM users WHERE username='admin'").fetchone()[0]
        session_hash = db.execute("SELECT token_hash FROM sessions").fetchone()[0]
    assert stored_hash != PASSWORD and created.json()["token"] != stored_hash
    assert session_hash != created.json()["token"]
    client.headers["X-Session-Token"] = created.json()["token"]
    assert client.get("/api/v1/auth/me").json()["username"] == "admin"
    assert client.post("/api/v1/auth/login", json={"username": "admin", "password": "incorrect"}).status_code == 401
    assert client.post("/api/v1/auth/logout").status_code == 200
    assert client.get("/api/v1/auth/me").status_code == 401


def test_expired_session_is_deleted_and_rejected(client):
    user = login(client)
    token = client.headers["X-Session-Token"]
    digest = hashlib.sha256(token.encode()).hexdigest()
    with client.app.state.service.store.connect() as db:
        db.execute("UPDATE sessions SET expires_at=0 WHERE token_hash=?", (digest,))
    response = client.get("/api/v1/auth/me")
    assert response.status_code == 401
    with client.app.state.service.store.connect() as db:
        assert db.execute("SELECT 1 FROM sessions WHERE token_hash=?", (digest,)).fetchone() is None


def test_projects_roles_apply_to_current_project_resources(client):
    admin = login(client)
    project = client.post("/api/v1/projects", json={"name": "权限测试工程", "template_id": "enclosure"}).json()
    project_url = f"/api/v1/projects/{project['id']}"
    editor = create_account(client, "editor")
    viewer = create_account(client, "viewer")
    outsider = create_account(client, "outsider")

    assert client.put(f"{project_url}/members", json={"username": "editor", "role": "editor"}).status_code == 200
    assert client.put(f"{project_url}/members", json={"username": "viewer", "role": "viewer"}).status_code == 200
    assert [member["role"] for member in client.get(f"{project_url}/members").json()] == ["owner", "editor", "viewer"]

    editor_login = client.post("/api/v1/auth/login", json={"username": "EDITOR", "password": PASSWORD}).json()
    client.headers["X-Session-Token"] = editor_login["token"]
    assert [item["id"] for item in client.get("/api/v1/projects").json()] == [project["id"]]
    assert client.get(project_url).status_code == 200
    edit = client.post(f"{project_url}/tools", json={
        "tool": "update_feature_parameters", "expected_version": 1,
        "arguments": {"feature_id": "shell", "parameters": {"wall_thickness": 2.3}},
    })
    assert edit.status_code == 200, edit.text
    assert client.put(f"{project_url}/members", json={"username": "outsider", "role": "viewer"}).status_code == 403

    viewer_login = client.post("/api/v1/auth/login", json={"username": "viewer", "password": PASSWORD}).json()
    client.headers["X-Session-Token"] = viewer_login["token"]
    assert client.get(project_url).status_code == 200
    assert client.get(f"{project_url}/versions").status_code == 200
    assert client.get(f"{project_url}/operations").status_code == 200
    assert client.get(f"{project_url}/jobs").status_code == 200
    assert client.get(f"{project_url}/tasks").status_code == 200
    assert client.get(f"{project_url}/export/step?version=2").status_code == 200
    assert client.post(f"{project_url}/restore", json={"expected_version": 2, "version": 1}).status_code == 403
    assert client.post(f"{project_url}/agent", json={"expected_version": 2, "message": "检查"}).status_code == 403
    assert client.get(f"{project_url}/members").status_code == 403

    outsider_login = client.post("/api/v1/auth/login", json={"username": "outsider", "password": PASSWORD}).json()
    client.headers["X-Session-Token"] = outsider_login["token"]
    assert client.get("/api/v1/projects").json() == []
    for path in (
        project_url,
        f"{project_url}/versions",
        f"{project_url}/operations",
        f"{project_url}/jobs",
        f"{project_url}/tasks",
        f"{project_url}/export/step?version=1",
    ):
        assert client.get(path).status_code == 404, path


def test_admin_can_create_accounts_and_project_owner_controls_roles(client):
    admin = login(client)
    project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
    project_url = f"/api/v1/projects/{project['id']}"
    assert client.get("/api/v1/admin/users").status_code == 200
    response = client.post("/api/v1/admin/users", json={"username": "new-user", "password": PASSWORD})
    assert response.status_code == 200 and "password_hash" not in response.json()
    assert client.put(f"{project_url}/members", json={"username": "new-user", "role": "viewer"}).status_code == 200
    assert client.delete(f"{project_url}/members/new-user").json() == {"removed": True}
    assert client.delete(f"{project_url}/members/admin").status_code == 409

    user_login = client.post("/api/v1/auth/login", json={"username": "new-user", "password": PASSWORD}).json()
    client.headers["X-Session-Token"] = user_login["token"]
    assert client.get("/api/v1/admin/users").status_code == 403
    assert client.get("/api/v1/agent/config").status_code == 403
    assert client.put("/api/v1/agent/config", json={"temperature": 0.3}).status_code == 403


def test_all_project_and_account_data_routes_require_a_session(client):
    project_id = "not-found"
    paths = (
        "/api/v1/projects", f"/api/v1/projects/{project_id}", f"/api/v1/projects/{project_id}/versions",
        f"/api/v1/projects/{project_id}/operations", f"/api/v1/projects/{project_id}/jobs",
        f"/api/v1/projects/{project_id}/tasks",
        f"/api/v1/projects/{project_id}/export/step?version=1", f"/api/v1/projects/{project_id}/members",
        f"/api/v1/projects/{project_id}/bom?version=1", "/api/v1/catalog/materials",
        "/api/v1/catalog/processes", "/api/v1/admin/users", "/api/v1/agent/config",
    )
    for path in paths:
        assert client.get(path).status_code == 401, path
    assert client.get("/api/v2/health").status_code == 404


def test_revoked_editor_cannot_commit_an_inflight_agent_write(client, monkeypatch):
    login(client)
    project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
    project_url = f"/api/v1/projects/{project['id']}"
    create_account(client, "running-editor")
    assert client.put(f"{project_url}/members", json={"username": "running-editor", "role": "editor"}).status_code == 200
    editor = client.post("/api/v1/auth/login", json={"username": "running-editor", "password": PASSWORD}).json()
    client.headers["X-Session-Token"] = editor["token"]
    update_config(client.app.state.service.store.directory,
                  ConfigPatch(mode="openai_compatible", model="test-model", base_url="https://model.example/v1"))

    class Reply:
        def __init__(self, message):
            self.message = message
        def raise_for_status(self):
            pass
        def json(self):
            return {"choices": [{"message": self.message}]}

    class Client:
        def __init__(self, **kwargs):
            self.calls = 0
        async def __aenter__(self):
            return self
        async def __aexit__(self, *args):
            pass
        async def post(self, *args, **kwargs):
            self.calls += 1
            if self.calls == 1:
                names = ("get_capabilities", "get_design_brief", "get_design_spec", "list_features", "inspect_geometry", "run_manufacturing_checks")
                calls = [{"id": f"read-{name}", "type": "function", "function": {"name": name, "arguments": "{}"}} for name in names]
                return Reply({"role": "assistant", "content": None, "tool_calls": calls})
            client.app.state.service.store.remove_project_member(project["id"], "running-editor")
            return Reply({"role": "assistant", "content": None, "tool_calls": [{
                "id": "call-1", "type": "function", "function": {"name": "update_feature_parameters", "arguments": json.dumps({"feature_id": "shell", "parameters": {"wall_thickness": 2.4}})},
            }]})

    monkeypatch.setattr("app.agent.httpx.AsyncClient", Client)
    response = client.post(f"{project_url}/agent", json={"expected_version": 1, "message": "调壁厚"})
    assert response.status_code == 202
    task_id = response.json()["task_id"]
    store = client.app.state.service.store
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        task = store.get_task(project["id"], task_id)
        if task["status"] in ("completed", "failed", "paused", "cancelled"):
            break
        time.sleep(0.01)
    assert task["status"] == "failed"
    assert task["error"]["code"] == "permission_revoked"
    current = client.app.state.service.store.load(project["id"])
    assert current.current_version == 1
    assert current.features[0].parameters["wall_thickness"] == 2
