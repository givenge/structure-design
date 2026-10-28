"""Portable design JSON rebuilt with real CAD, isolated stores and strict sources."""

import base64
import copy
import csv
import hashlib
import io
import json
from uuid import uuid4

import cadquery as cq
import pytest
from fastapi.testclient import TestClient

from app.cad import build_geometry
from app.domain import MAX_STEP_IMPORT_BYTES
from app.main import create_app
from auth_helpers import login
from test_auth import create_account
from test_step_import import _assembly_file, _tool, _upload


def _export(client, project, version=None):
    version = version or project["current_version"]
    response = client.get(f"/api/v1/projects/{project['id']}/export/json", params={"version": version})
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("application/json")
    assert f"project-v{version}.json" in response.headers["content-disposition"]
    document = response.json()
    assert set(document) == {"schema_version", "project", "step_files"}
    assert document["schema_version"] == "1.0"
    assert document["project"]["current_version"] == version
    assert document["project"]["geometry"] is None
    assert all(document["project"][key] == [] for key in ("assembly", "checks", "history"))
    return response.content


def _import(client, contents):
    return client.post("/api/v1/projects/imports/json", content=contents,
                       headers={"Content-Type": "application/json"})


def _state(store):
    with store.connect() as db:
        rows = {table: db.execute(f"SELECT * FROM {table} ORDER BY 1,2").fetchall()
                for table in ("projects", "versions", "operations", "project_members")}
    files = {str(path.relative_to(store.artifacts)): hashlib.sha256(path.read_bytes()).hexdigest()
             for path in store.artifacts.rglob("*") if path.is_file()}
    directories = sorted(str(path.relative_to(store.artifacts))
                         for path in store.artifacts.rglob("*") if path.is_dir())
    return rows, files, directories


def _assert_rebuilt(client, imported, source, contents):
    assert imported["id"] != source["id"]
    assert imported["current_version"] == imported["geometry"]["design_version"] == 1
    assert imported["ai_paused"] is True
    assert all(check["design_version"] == 1 for check in imported["checks"])
    assert len(imported["history"]) == 1
    assert imported["history"][0]["tool"] == "import_json"
    assert imported["history"][0]["source_project_id"] == source["id"]
    assert imported["history"][0]["source_design_version"] == source["current_version"]
    assert imported["history"][0]["source_document_sha256"] == hashlib.sha256(contents).hexdigest()
    for field in ("name", "template_id", "design_brief", "units", "spec", "rule_set", "features",
                  "sketches", "part_definitions", "instances", "joints", "drawing_annotations",
                  "locked_parameters"):
        assert imported[field] == source[field], field
    step = client.get(f"/api/v1/projects/{imported['id']}/export/step?version=1")
    assert step.status_code == 200, step.text
    path = client.app.state.service.store.artifact_dir(imported["id"], 1) / "model.step"
    assert path.read_bytes() == step.content
    shape = cq.importers.importStep(str(path)).val()
    assert shape.isValid()
    assert len(shape.Solids()) == imported["geometry"]["exact"]["solid_count"]
    assert shape.Volume() == pytest.approx(imported["geometry"]["exact"]["volume_mm3"], rel=1e-7)
    assert imported["geometry"]["exact"]["volume_mm3"] == pytest.approx(
        source["geometry"]["exact"]["volume_mm3"], rel=1e-7)
    for side in ("min", "max"):
        assert imported["geometry"]["bounding_box"][side] == pytest.approx(source["geometry"]["bounding_box"][side])
    versions = client.get(f"/api/v1/projects/{imported['id']}/versions").json()
    assert [item["version"] for item in versions] == [1]


def _assert_bom(client, source_bom, imported):
    response = client.get(f"/api/v1/projects/{imported['id']}/bom?version=1")
    assert response.status_code == 200, response.text
    bom = response.json()
    assert bom["project_id"] == imported["id"] and bom["design_version"] == 1
    assert len(bom["rows"]) == len(source_bom["rows"])
    for row, expected in zip(bom["rows"], source_bom["rows"]):
        for field in ("definition_id", "name", "kind", "instance_ids", "quantity", "process", "material", "warnings"):
            assert row[field] == expected[field], field
        for field in ("unit_volume_mm3", "unit_mass_g", "total_mass_g"):
            if expected[field] is None:
                assert row[field] is None
            else:
                assert row[field] == pytest.approx(expected[field])
    assert bom["known_mass_g"] == pytest.approx(source_bom["known_mass_g"])
    assert bom["mass_complete"] == source_bom["mass_complete"]
    if source_bom["total_mass_g"] is None:
        assert bom["total_mass_g"] is None
    else:
        assert bom["total_mass_g"] == pytest.approx(source_bom["total_mass_g"])
    csv_export = client.get(f"/api/v1/projects/{imported['id']}/export/bom?version=1")
    assert csv_export.status_code == 200, csv_export.text
    rows = list(csv.DictReader(io.StringIO(csv_export.content.decode("utf-8-sig"))))
    assert len(rows) == len(imported["geometry"]["parts"])
    assert all(row["design_version"] == "1" and row["quantity"] == "1" for row in rows)
    return bom


@pytest.mark.parametrize("version", [1, 2], ids=["historical", "current"])
def test_parametric_json_roundtrip_rebuilds_selected_revision_without_changing_source(tmp_path, version):
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        created = client.post("/api/v1/projects", json={"name": "JSON 参数项目", "template_id": "enclosure"})
        assert created.status_code == 200, created.text
        original = created.json()
        changed = _tool(client, original["id"], "update_feature_parameters", 1,
                        {"feature_id": "shell", "parameters": {"wall_thickness": 2.4}})
        assert changed.status_code == 200, changed.text
        project = changed.json()["project"]
        source = client.app.state.service.store.load(project["id"], version).model_dump(mode="json")
        contents = _export(client, project, version)
        assert json.loads(contents)["step_files"] == []
        assert json.loads(contents)["project"]["id"] == source["id"]
        source_bom = client.get(f"/api/v1/projects/{source['id']}/bom?version={version}").json()
        store = client.app.state.service.store
        source_snapshots = [store.load(project["id"], item).model_dump_json() for item in (1, 2)]
        source_steps = [client.get(f"/api/v1/projects/{source['id']}/export/step?version={item}").content
                        for item in (1, 2)]
        imported = _import(client, contents)
        assert imported.status_code == 200, imported.text
        _assert_rebuilt(client, imported.json(), source, contents)
        _assert_bom(client, source_bom, imported.json())
        assert [store.load(project["id"], item).model_dump_json() for item in (1, 2)] == source_snapshots
        assert [client.get(f"/api/v1/projects/{source['id']}/export/step?version={item}").content
                for item in (1, 2)] == source_steps
        assert store.load(project["id"]).current_version == 2


@pytest.mark.parametrize("unit", ["MM", "INCH"])
def test_nested_step_material_repeats_datums_and_joints_survive_independent_store(tmp_path, unit):
    source_bytes = _assembly_file(tmp_path / "assembly.step", unit=unit,
                                  names=("总装", "传动组件", "齿轮", "轴"))
    with TestClient(create_app(tmp_path / "source", build=build_geometry)) as client:
        login(client)
        created = client.post("/api/v1/projects", json={"name": "JSON 嵌套装配", "template_id": "blank"})
        assert created.status_code == 200, created.text
        uploaded = client.post(f"/api/v1/projects/{created.json()['id']}/imports/step",
                               params={"expected_version": 1, "filename": "原始总装.step", "unit": "FT"},
                               content=source_bytes, headers={"Content-Type": "application/step"})
        assert uploaded.status_code == 200, uploaded.text
        source = uploaded.json()["project"]
        gear = next(item for item in source["part_definitions"] if item["name"] == "齿轮")
        gear_instance = next(item for item in source["instances"] if item["name"] == "齿轮")
        material = next(item for item in client.get("/api/v1/catalog/materials").json() if item["process"] == "cnc")
        assigned = _tool(client, source["id"], "update_part_manufacturing", source["current_version"],
                         {"definition_id": gear["definition_id"], "material_id": material["material_id"]})
        assert assigned.status_code == 200, assigned.text
        source = assigned.json()["project"]
        changed = _tool(client, source["id"], "apply_design_changes", source["current_version"], {
            "idempotency_key": "json-nested-instance",
            "changes": [
                {"tool": "create_part_instance", "arguments": {
                    "instance_id": "gear-copy", "definition_id": gear["definition_id"], "name": "第二齿轮",
                    "parent_instance_id": gear_instance["parent_instance_id"],
                    "pose": {"translation_mm": [1000, 3, 4], "rotation_xyzw": [0, 0, 1, 0]},
                }},
                {"tool": "create_datum", "arguments": {
                    "definition_id": gear["definition_id"],
                    "datum": {"datum_id": "gear-axis", "name": "齿轮轴", "kind": "axis",
                              "pose": {"translation_mm": [1, 2, 3]}},
                }},
                {"tool": "create_joint", "arguments": {"joint": {
                    "joint_id": "gear-hinge", "name": "齿轮转轴", "kind": "revolute",
                    "parent_instance_id": gear_instance["instance_id"], "child_instance_id": "gear-copy",
                    "parent_datum_id": "gear-axis", "child_datum_id": "gear-axis",
                    "limits": {"lower": -90, "upper": 90}, "drive": {"mode": "position", "value": 30},
                }}},
            ],
        })
        assert changed.status_code == 200, changed.text
        source = changed.json()["project"]
        contents = _export(client, source)
        document = json.loads(contents)
        record = document["project"]["step_imports"][0]
        assert base64.b64decode(document["step_files"][0]["content_base64"], validate=True) == source_bytes
        assert record["size"] == len(source_bytes)
        assert record["sha256"] == hashlib.sha256(source_bytes).hexdigest()
        assert record["source_version"] == 2 and source["current_version"] == 4
        assert record["assumed_unit"] == "FT" and record["unit_assumed"] is False
        assert record["source_units"] == (["millimetre"] if unit == "MM" else ["INCH"])
        source_bom = client.get(f"/api/v1/projects/{source['id']}/bom?version=4").json()
        source_store = client.app.state.service.store
        source_state = _state(source_store)

    with TestClient(create_app(tmp_path / "target", build=build_geometry)) as client:
        owner = login(client, username="new-store-owner")
        assert client.get("/api/v1/projects").json() == []
        imported = _import(client, contents)
        assert imported.status_code == 200, imported.text
        project = imported.json()
        _assert_rebuilt(client, project, source, contents)
        bom = _assert_bom(client, source_bom, project)
        manufactured = next(row for row in bom["rows"] if row["kind"] == "manufactured")
        assert manufactured["quantity"] == 2 and manufactured["process"] == "cnc"
        assert manufactured["material"] == material
        assert manufactured["unit_mass_g"] > 0
        purchased = next(row for row in bom["rows"] if row["kind"] == "purchased")
        assert purchased["quantity"] == 1 and purchased["unit_mass_g"] is None
        assert purchased["total_mass_g"] is None and purchased["material"] is None
        assert bom["mass_complete"] is False and bom["total_mass_g"] is None
        imported_record = project["step_imports"][0]
        assert imported_record == {**record, "source_version": 1}
        original = client.get(f"/api/v1/projects/{project['id']}/imports/{record['import_id']}?version=1")
        assert original.status_code == 200 and original.content == source_bytes
        assert client.get(f"/api/v1/projects/{source['id']}").status_code == 404
        members = client.get(f"/api/v1/projects/{project['id']}/members").json()
        assert [(member["id"], member["role"]) for member in members] == [(owner["id"], "owner")]
        assert _state(source_store) == source_state


@pytest.fixture(scope="module")
def imported_source(tmp_path_factory):
    directory = tmp_path_factory.mktemp("json-source")
    source = _assembly_file(directory / "assembly.step")
    with TestClient(create_app(directory / "data", build=build_geometry), raise_server_exceptions=False) as client:
        login(client)
        uploaded = _upload(client, source)
        assert uploaded.status_code == 200, uploaded.text
        yield client, uploaded.json(), json.loads(_export(client, uploaded.json()))


@pytest.mark.parametrize("location", [
    "credentials", "project.credentials", "project.spec.api_key", "project.features",
    "project.geometry", "project.assembly", "project.checks", "project.history",
    "step_files.server_path", "step_imports.access_token",
])
def test_credentials_and_server_results_are_rejected_without_echo_or_writes(imported_source, location):
    client, source, document = imported_source
    document = copy.deepcopy(document)
    secret = "synthetic-secret-must-not-appear-in-response"
    project = document["project"]
    if location == "credentials":
        document["credentials"] = {"api_key": secret}
    elif location == "project.credentials":
        project["credentials"] = {"api_key": secret}
    elif location == "project.spec.api_key":
        project["spec"]["api_key"] = secret
    elif location == "project.features":
        project["features"] = [{"credentials": secret}]
    elif location == "project.geometry":
        project["geometry"] = {"credentials": secret}
    elif location.startswith("project."):
        project[location.split(".")[1]] = [{"credentials": secret}]
    elif location == "step_files.server_path":
        document["step_files"][0]["server_path"] = secret
    else:
        project["step_imports"][0]["access_token"] = secret
    store = client.app.state.service.store
    before = _state(store)
    response = _import(client, json.dumps(document).encode())
    assert response.status_code == 422, response.text
    assert response.json()["detail"]["code"] == "invalid_project_document"
    assert secret not in response.text
    assert _state(store) == before


@pytest.mark.parametrize("case", [
    "absolute_path", "relative_path", "original_name_path", "missing_source", "duplicate_source", "extra_source",
    "missing_record", "duplicate_record", "missing_definition", "invalid_base64", "wrong_size", "wrong_sha", "non_step", "invalid_cad",
    "oversized_step", "total_step_limit", "unsupported_schema", "unsupported_project_schema", "invalid_id",
])
def test_invalid_sources_fail_atomically_and_preserve_existing_projects(imported_source, case):
    client, source, document = imported_source
    document = copy.deepcopy(document)
    project = document["project"]
    record = project["step_imports"][0]
    if case == "absolute_path":
        record["file_name"] = "/tmp/forbidden.step"
    elif case == "relative_path":
        record["file_name"] = "../../forbidden.step"
    elif case == "original_name_path":
        record["original_name"] = "../../forbidden.step"
    elif case == "missing_source":
        document["step_files"] = []
    elif case == "duplicate_source":
        document["step_files"].append(copy.deepcopy(document["step_files"][0]))
    elif case == "extra_source":
        document["step_files"].append({"import_id": "extra", "content_base64": "c3RlcA=="})
    elif case == "missing_record":
        project["step_imports"] = []
    elif case == "duplicate_record":
        project["step_imports"].append(copy.deepcopy(record))
    elif case == "missing_definition":
        definition = next(item for item in project["part_definitions"] if item["source_has_geometry"])
        project["part_definitions"].remove(definition)
        project["instances"] = [item for item in project["instances"] if item["definition_id"] != definition["definition_id"]]
    elif case == "invalid_base64":
        document["step_files"][0]["content_base64"] = "not valid base64!"
    elif case == "wrong_size":
        record["size"] += 1
    elif case == "wrong_sha":
        record["sha256"] = "0" * 64
    elif case == "non_step":
        contents = b"Valid bytes, but not a STEP document"
        record["size"], record["sha256"] = len(contents), hashlib.sha256(contents).hexdigest()
        document["step_files"][0]["content_base64"] = base64.b64encode(contents).decode()
    elif case == "invalid_cad":
        target = next(item for item in project["part_definitions"] if item["source_has_geometry"])
        project["sketches"] = [{"sketch_id": "outside", "name": "轮廓", "plane": "XY", "origin": [0, 0, -15],
                                 "entities": [{"entity_id": "circle", "type": "circle", "center": [10000, 10000],
                                               "radius": 1}], "constraints": []}]
        project["features"] = [{"feature_id": "empty-cut", "name": "切除空气", "type": "cut", "depends_on": [],
                                 "parameters": {"sketch_id": "outside", "length": 30, "reverse": False},
                                 "target_definition_id": target["definition_id"]}]
    elif case == "oversized_step":
        record["size"] = MAX_STEP_IMPORT_BYTES + 1
    elif case == "total_step_limit":
        record["size"] = MAX_STEP_IMPORT_BYTES
        for index in (1, 2):
            import_id = f"extra-{index}"
            project["step_imports"].append({**record, "import_id": import_id, "file_name": f"step-{import_id}.step"})
            document["step_files"].append({"import_id": import_id, "content_base64": "c3RlcA=="})
    elif case == "unsupported_schema":
        document["schema_version"] = "0.9"
    elif case == "unsupported_project_schema":
        project["schema_version"] = "2.0"
    else:
        project["id"] = "invalid-project-id"
    store = client.app.state.service.store
    before = _state(store)
    response = _import(client, json.dumps(document).encode())
    assert response.status_code == 422, response.text
    assert response.json()["detail"]["code"] == (
        "invalid_project_source" if case in ("invalid_base64", "wrong_size", "wrong_sha")
        else "geometry_failure" if case in ("non_step", "invalid_cad") else "invalid_project_document")
    assert _state(store) == before


@pytest.mark.parametrize("contents", [b"", b"{", b"null", b"[]", b"\xff", b'{"schema_version":"1.0"}'])
def test_empty_or_malformed_json_cannot_create_a_project(imported_source, contents):
    client, _, _ = imported_source
    store = client.app.state.service.store
    before = _state(store)
    response = _import(client, contents)
    assert response.status_code == 422, response.text
    assert response.json()["detail"]["code"] == "invalid_project_document"
    assert _state(store) == before


def test_document_limits_and_save_failure_leave_no_partial_project(imported_source, monkeypatch):
    client, source, document = imported_source
    store = client.app.state.service.store
    before = _state(store)
    contents = json.dumps(document).encode()
    with monkeypatch.context() as patch:
        patch.setattr("app.service.MAX_PROJECT_DOCUMENT_BYTES", len(contents) - 1)
        response = _import(client, contents)
        assert response.status_code == 413
        assert response.json()["detail"]["code"] == "project_document_size_limit"
        assert _state(store) == before
    with monkeypatch.context() as patch:
        patch.setattr("app.project_document.MAX_PROJECT_DOCUMENT_BYTES", 1)
        response = client.get(f"/api/v1/projects/{source['id']}/export/json?version=1")
        assert response.status_code == 413
        assert response.json()["detail"]["code"] == "project_document_size_limit"
        assert _state(store) == before
    save = store.save

    def save_with_missing_owner(*args, **kwargs):
        kwargs["owner_id"] = str(uuid4())
        return save(*args, **kwargs)

    monkeypatch.setattr(store, "save", save_with_missing_owner)
    response = _import(client, contents)
    assert response.status_code == 500
    assert _state(store) == before


@pytest.mark.parametrize(("definition_id", "kind"), [("shell", "reference"), ("pcb", "manufactured")])
def test_generated_source_kind_cannot_change_physical_or_reference_semantics(tmp_path, definition_id, kind):
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        created = client.post("/api/v1/projects", json={"template_id": "enclosure"})
        assert created.status_code == 200, created.text
        source = created.json()
        document = json.loads(_export(client, source))
        definitions = {item["definition_id"]: item for item in document["project"]["part_definitions"]}
        material = copy.deepcopy(definitions["shell"]["manufacturing"])
        definitions[definition_id]["kind"] = kind
        definitions[definition_id]["manufacturing"] = material if kind == "manufactured" else None
        store = client.app.state.service.store
        before = _state(store)
        response = _import(client, json.dumps(document).encode())
        assert response.status_code == 422, response.text[:500]
        assert response.json()["detail"]["code"] == "invalid_project_document"
        assert _state(store) == before


def test_json_routes_require_session_and_import_assigns_only_callers_ownership(tmp_path):
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        assert _import(client, b"{}").status_code == 401
        assert client.get(f"/api/v1/projects/{uuid4()}/export/json?version=1").status_code == 401
        admin = login(client)
        create_account(client, "source-owner")
        importer = create_account(client, "import-owner")
        login(client, username="source-owner")
        response = client.post("/api/v1/projects", json={"template_id": "enclosure"})
        assert response.status_code == 200, response.text
        source = response.json()
        contents = _export(client, source)
        login(client, username="import-owner")
        assert client.get(f"/api/v1/projects/{source['id']}/export/json?version=1").status_code == 404
        response = _import(client, contents)
        assert response.status_code == 200, response.text
        project = response.json()
        members = client.get(f"/api/v1/projects/{project['id']}/members").json()
        assert [(member["id"], member["role"]) for member in members] == [(importer["id"], "owner")]
        assert [item["id"] for item in client.get("/api/v1/projects").json()] == [project["id"]]
        assert client.app.state.service.store.project_role(project["id"], admin["id"]) is None
        login(client, username="source-owner")
        assert client.get(f"/api/v1/projects/{project['id']}").status_code == 404
        assert client.get(f"/api/v1/projects/{project['id']}/export/json?version=1").status_code == 404
        assert [item["id"] for item in client.get("/api/v1/projects").json()] == [source["id"]]
