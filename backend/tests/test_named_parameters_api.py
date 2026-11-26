"""Named dimensions drive real shared CAD inputs without losing revision protection."""
import asyncio
import copy
import hashlib
import math

import cadquery as cq
import pytest
from fastapi.testclient import TestClient

from app.cad import build_geometry
from app.domain import Project, NamedParameter, ParameterBinding, FEATURE_PARAMETER_UNITS, default_project
from app.main import create_app
from app.store import DesignError
from auth_helpers import login
from test_auth import create_account
from test_domain_service import fake_geometry


def test_parameter_snapshot_consistency_and_identity_fields_are_not_drivable():
    project = default_project()
    project.named_parameters = [NamedParameter(name="width", expression="100 mm", unit="cm", value=999)]
    project.parameter_bindings = [ParameterBinding(target="feature", target_id="shell", field="width", expression="width")]
    project.resolve_parameters(apply=True)
    assert Project.model_validate(project.model_dump()).named_parameters[0].value == 10
    corrupted = project.model_dump()
    corrupted["features"][0]["parameters"]["width"] = 101
    with pytest.raises(ValueError, match="stale_parameter_value"):
        Project.model_validate(corrupted)
    assert FEATURE_PARAMETER_UNITS["pattern"]["count"] == "scalar"
    assert FEATURE_PARAMETER_UNITS["revolve"]["angle_degrees"] == "deg"
    assert "topology_design_version" not in FEATURE_PARAMETER_UNITS["fillet"]
    assert "face_topology_design_version" not in FEATURE_PARAMETER_UNITS["draft"]


def change(client, url, project, tool, arguments):
    response = client.post(f"{url}/tools", json={"tool": tool,
        "expected_version": project["current_version"], "arguments": arguments})
    assert response.status_code == 200, response.text
    return response.json()["project"]


def circle_profile(sketch_id, kind, x):
    return {"sketch_id": sketch_id, "name": sketch_id, "plane": "XY", "origin": [x, 0, 0],
        "entities": [
            {"entity_id": "anchor", "type": "circle", "center": [0, 0], "radius": 1, "construction": True},
            {"entity_id": "rim", "type": "circle", "center": [0, 0], "radius": 5},
        ], "constraints": [
            {"constraint_id": "fixed-anchor", "kind": "fixed", "entity_ids": ["anchor"]},
            {"constraint_id": "center", "kind": "concentric", "entity_ids": ["anchor", "rim"]},
            {"constraint_id": "size", "kind": kind, "entity_ids": ["rim"], "value": 5 if kind == "radius" else 10},
        ]}


def parameters(span="20 mm"):
    return {"parameters": [
        {"name": "half", "expression": "span / 2", "unit": "cm", "value": 999},
        {"name": "span", "expression": span, "unit": "mm"},
    ], "bindings": [
        {"target": "sketch_constraint", "target_id": "radius-profile", "field": "size", "expression": "span / 4"},
        {"target": "sketch_constraint", "target_id": "diameter-profile", "field": "size", "expression": "half"},
        {"target": "feature", "target_id": "left", "field": "length", "expression": "span / 5"},
        {"target": "feature", "target_id": "right", "field": "length", "expression": "span / 4"},
    ]}


def cylinder_project(client):
    response = client.post("/api/v1/projects", json={"template_id": "blank"})
    assert response.status_code == 200, response.text
    project = response.json()
    url = f"/api/v1/projects/{project['id']}"
    changes = []
    for feature_id, sketch_id, kind, x, length in (
            ("left", "radius-profile", "radius", 0, 4),
            ("right", "diameter-profile", "diameter", 30, 5)):
        changes.extend([
            {"tool": "create_sketch", "arguments": {"sketch": circle_profile(sketch_id, kind, x)}},
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": feature_id, "name": feature_id, "type": "extrude", "depends_on": [],
                "parameters": {"sketch_id": sketch_id, "length": length}}}},
        ])
    project = change(client, url, project, "apply_design_changes", {
        "idempotency_key": "two-cylinder-roots", "changes": changes})
    return change(client, url, project, "set_named_parameters", parameters()), url


def stored_files(store):
    return {str(path.relative_to(store.artifacts)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in store.artifacts.rglob("*") if path.is_file()}


def assert_cylinders(client, project, span):
    downloaded = client.get(f"/api/v1/projects/{project['id']}/export/step", params={"version": project["current_version"]})
    assert downloaded.status_code == 200, downloaded.text
    path = client.app.state.service.store.artifact_dir(project["id"], project["current_version"]) / "model.step"
    assert downloaded.content == path.read_bytes()
    shape = cq.importers.importStep(str(path)).val()
    reference = cq.Compound.makeCompound([
        cq.Solid.makeCylinder(span / 4, span / 5),
        cq.Solid.makeCylinder(span / 4, span / 4, cq.Vector(30, 0, 0)),
    ])
    assert shape.isValid() and len(shape.Solids()) == 2
    assert shape.Volume() == pytest.approx(math.pi * (span / 4) ** 2 * (span / 5 + span / 4), abs=1e-7)
    assert shape.cut(reference).Volume() <= 1e-7
    assert reference.cut(shape).Volume() <= 1e-7
    assert project["geometry"]["design_version"] == project["current_version"]
    assert all(check["design_version"] == project["current_version"] for check in project["checks"])
    return shape


def test_named_parameter_drives_two_sketches_features_step_json_and_history(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = cylinder_project(client)
        assert {item["name"]: item["value"] for item in project["named_parameters"]} == {"span": 20, "half": 1}
        assert_cylinders(client, project, 20)
        store = client.app.state.service.store
        old_version = project["current_version"]
        old_raw = store.load_raw(project["id"], old_version)
        old_files = stored_files(store)
        batch = {"tool": "apply_design_changes", "expected_version": old_version, "arguments": {
            "idempotency_key": "resize-shared-span", "changes": [
                {"tool": "set_named_parameters", "arguments": parameters("24 mm")},
            ]}}
        response = client.post(f"{url}/tools", json=batch)
        assert response.status_code == 200, response.text
        result = response.json()
        project = result["project"]
        assert result["result"]["changed_feature_ids"] == ["left", "right"]
        assert set(project["geometry"]["recomputed_feature_ids"]) == {"left", "right"}
        assert project["current_version"] == old_version + 1
        assert {item["name"]: item["value"] for item in project["named_parameters"]} == {"span": 24, "half": 1.2}
        assert_cylinders(client, project, 24)
        assert store.load_raw(project["id"], old_version) == old_raw
        assert all(stored_files(store)[name] == digest for name, digest in old_files.items())
        replay = client.post(f"{url}/tools", json=batch)
        assert replay.status_code == 200 and replay.json()["result"]["replayed"] is True
        assert replay.json()["project"]["current_version"] == project["current_version"]
        loaded = client.get(url).json()
        assert loaded["named_parameters"] == project["named_parameters"]
        assert loaded["parameter_bindings"] == project["parameter_bindings"]
        document = client.get(f"{url}/export/json", params={"version": project["current_version"]})
        assert document.status_code == 200, document.text
        imported_response = client.post("/api/v1/projects/imports/json", content=document.content,
            headers={"Content-Type": "application/json"})
        assert imported_response.status_code == 200, imported_response.text
        imported = imported_response.json()
        assert imported["named_parameters"] == project["named_parameters"]
        assert imported["parameter_bindings"] == project["parameter_bindings"]
        assert_cylinders(client, imported, 24)
        imported_url = f"/api/v1/projects/{imported['id']}"
        imported = change(client, imported_url, imported, "set_named_parameters", parameters("28 mm"))
        assert_cylinders(client, imported, 28)
        restored = client.post(f"{url}/restore", json={"expected_version": project["current_version"], "version": old_version})
        assert restored.status_code == 200, restored.text
        restored_project = restored.json()
        assert {item["name"]: item["value"] for item in restored_project["named_parameters"]} == {"span": 20, "half": 1}
        assert_cylinders(client, restored_project, 20)


def test_bound_dimensions_reject_direct_edits_missing_targets_and_indirect_ai_locks(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = cylinder_project(client)
        store = client.app.state.service.store
        before = stored_files(store)
        sketch = copy.deepcopy(next(item for item in project["sketches"] if item["sketch_id"] == "radius-profile"))
        next(item for item in sketch["constraints"] if item["constraint_id"] == "size")["value"] = 9
        for tool, arguments in (
                ("update_feature_parameters", {"feature_id": "left", "parameters": {"length": 9}}),
                ("update_sketch", {"sketch": sketch}),
                ("delete_feature", {"feature_id": "left", "confirm": True}),
                ("delete_sketch", {"sketch_id": "radius-profile"})):
            rejected = client.post(f"{url}/tools", json={"tool": tool,
                "expected_version": project["current_version"], "arguments": arguments})
            assert rejected.status_code in (409, 422), rejected.text
            assert rejected.json()["detail"]["message"]
            assert client.get(url).json()["current_version"] == project["current_version"]
            assert stored_files(store) == before
        project = change(client, url, project, "set_parameter_locks", {
            "feature_id": "left", "parameters": ["length"], "locked": True})
        service = client.app.state.service
        resumed = client.portal.call(service.resume_ai, project["id"], project["current_version"])
        before = stored_files(store)
        for args in (parameters("24 mm"), {**parameters(), "bindings": [
                {**binding, "expression": "span / 3"} if binding["target"] == "sketch_constraint" and binding["target_id"] == "radius-profile" else binding
                for binding in parameters()["bindings"]]}):
            with pytest.raises(DesignError, match="锁定"):
                client.portal.call(lambda: service.tool(project["id"], "set_named_parameters", resumed.current_version,
                    args, actor="ai"))
            assert store.load(project["id"]).current_version == resumed.current_version
            assert stored_files(store) == before
        # Removing a binding explicitly leaves its resolved value as the independent dimension.
        released = {**parameters(), "bindings": [item for item in parameters()["bindings"]
                    if not (item["target"] == "feature" and item["target_id"] == "left")]}
        project = change(client, url, resumed.model_dump(mode="json"), "set_named_parameters", released)
        project = change(client, url, project, "update_feature_parameters", {"feature_id": "left", "parameters": {"length": 6}})
        assert next(item for item in project["features"] if item["feature_id"] == "left")["parameters"]["length"] == 6


def test_expression_input_failures_and_permission_version_guards_keep_saved_state(tmp_path):
    with TestClient(create_app(tmp_path, build=fake_geometry)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
        url = f"/api/v1/projects/{project['id']}"
        valid = {"parameters": [{"name": "width", "expression": "100 mm", "unit": "mm"}],
            "bindings": [{"target": "feature", "target_id": "shell", "field": "width", "expression": "width"}]}
        project = change(client, url, project, "set_named_parameters", valid)
        optimized = client.post(f"{url}/tools", json={"tool": "generate_candidate", "expected_version": project["current_version"],
            "arguments": {"seed": 42, "count": 2}})
        assert optimized.status_code == 200, optimized.text
        run = optimized.json()["result"]
        assert "shell.width" not in run["variables"]
        assert all(next(feature for feature in candidate["project"]["features"] if feature["feature_id"] == "shell")["parameters"]["width"] == 100
                   for candidate in run["candidates"])
        store = client.app.state.service.store
        before = stored_files(store)
        bad_inputs = [
            {**valid, "parameters": [{"name": "width", "expression": "width + 1 mm", "unit": "mm"}]},
            {**valid, "parameters": [{"name": "width", "expression": "100 mm / 0", "unit": "mm"}]},
            {**valid, "parameters": [{"name": "width", "expression": "missing", "unit": "mm"}]},
            {**valid, "parameters": [{"name": "width", "expression": "90 deg", "unit": "mm"}]},
            {**valid, "bindings": [{**valid["bindings"][0], "expression": "2"}]},
            {**valid, "bindings": [{**valid["bindings"][0], "field": "missing"}]},
            {**valid, "bindings": [{**valid["bindings"][0], "target_id": "missing"}]},
            {**valid, "bindings": valid["bindings"] * 2},
            {**valid, "parameters": []},
            {**valid, "parameters": [{"name": "width", "expression": "149 mm", "unit": "mm"}],
                "bindings": [{**valid["bindings"][0], "field": "length"}]},
        ]
        for arguments in bad_inputs:
            rejected = client.post(f"{url}/tools", json={"tool": "set_named_parameters",
                "expected_version": project["current_version"], "arguments": arguments})
            assert rejected.status_code == 422, rejected.text
            assert rejected.json()["detail"]["message"]
            assert client.get(url).json()["current_version"] == project["current_version"]
            assert stored_files(store) == before
        stale = client.post(f"{url}/tools", json={"tool": "set_named_parameters",
            "expected_version": 1, "arguments": valid})
        assert stale.status_code == 409 and stale.json()["detail"]["code"] == "version_conflict"
        create_account(client, "parameter-viewer")
        assert client.put(f"{url}/members", json={"username": "parameter-viewer", "role": "viewer"}).status_code == 200
        login(client, "parameter-viewer")
        forbidden = client.post(f"{url}/tools", json={"tool": "set_named_parameters",
            "expected_version": project["current_version"], "arguments": valid})
        assert forbidden.status_code == 403 and forbidden.json()["detail"]["code"] == "read_only"
        assert client.get(url).json()["current_version"] == project["current_version"]
        assert stored_files(store) == before


def cross_dimension_parameters():
    return {"parameters": [{"name": "span", "expression": "${feature:left.length} * 5", "unit": "cm"}],
        "bindings": [
            {"target": "feature", "target_id": "right", "field": "length", "expression": "${sketch:diameter-profile.size} / 2"},
            {"target": "sketch_constraint", "target_id": "diameter-profile", "field": "size", "expression": "${sketch:radius-profile.size} * 2"},
            {"target": "sketch_constraint", "target_id": "radius-profile", "field": "size", "expression": "span / 4"},
        ]}


def test_cross_dimension_candidate_search_keeps_reference_sources_independent(tmp_path):
    with TestClient(create_app(tmp_path, build=fake_geometry)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
        url = f"/api/v1/projects/{project['id']}"
        project = change(client, url, project, "set_named_parameters", {
            "parameters": [{"name": "width", "expression": "${feature:shell.width}", "unit": "mm"}],
            "bindings": [{"target": "feature", "target_id": "shell", "field": "length", "expression": "width * 1.5"}]})
        response = client.post(f"{url}/tools", json={"tool": "generate_candidate", "expected_version": project["current_version"],
            "arguments": {"seed": 42, "count": 2}})
        assert response.status_code == 200, response.text
        run = response.json()["result"]
        assert not {"shell.width", "shell.length"} & set(run["variables"])
        for candidate in run["candidates"]:
            snapshot = Project.model_validate(candidate["project"])
            shell = next(item for item in snapshot.features if item.feature_id == "shell")
            assert shell.parameters["width"] == 100 and shell.parameters["length"] == 150


def test_cross_dimension_chain_drives_real_cad_json_and_history(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = cylinder_project(client)
        project = change(client, url, project, "set_named_parameters", cross_dimension_parameters())
        assert project["named_parameters"][0]["value"] == 2
        assert all(not feature["depends_on"] for feature in project["features"])
        assert_cylinders(client, project, 20)
        store = client.app.state.service.store
        old_version = project["current_version"]
        old_raw, old_files = store.load_raw(project["id"], old_version), stored_files(store)
        response = client.post(f"{url}/tools", json={"tool": "apply_design_changes", "expected_version": old_version,
            "arguments": {"idempotency_key": "resize-cross-dimension-source", "changes": [
                {"tool": "update_feature_parameters", "arguments": {"feature_id": "left", "parameters": {"length": 4.8}}},
            ]}})
        assert response.status_code == 200, response.text
        project = response.json()["project"]
        assert response.json()["result"]["changed_feature_ids"] == ["left", "right"]
        assert set(project["geometry"]["recomputed_feature_ids"]) == {"left", "right"}
        assert project["current_version"] == old_version + 1
        assert project["named_parameters"][0]["value"] == 2.4
        assert_cylinders(client, project, 24)
        assert store.load_raw(project["id"], old_version) == old_raw
        assert all(stored_files(store)[name] == digest for name, digest in old_files.items())
        assert client.get(url).json()["parameter_bindings"] == project["parameter_bindings"]
        document = client.get(f"{url}/export/json", params={"version": project["current_version"]})
        assert document.status_code == 200, document.text
        imported_response = client.post("/api/v1/projects/imports/json", content=document.content,
            headers={"Content-Type": "application/json"})
        assert imported_response.status_code == 200, imported_response.text
        imported = imported_response.json()
        assert imported["named_parameters"] == project["named_parameters"]
        assert imported["parameter_bindings"] == project["parameter_bindings"]
        assert_cylinders(client, imported, 24)
        imported = change(client, f"/api/v1/projects/{imported['id']}", imported, "update_feature_parameters",
            {"feature_id": "left", "parameters": {"length": 5.6}})
        assert imported["named_parameters"][0]["value"] == 2.8
        assert_cylinders(client, imported, 28)
        restored = client.post(f"{url}/restore", json={"expected_version": project["current_version"], "version": old_version})
        assert restored.status_code == 200, restored.text
        restored_project = restored.json()
        assert restored_project["parameter_bindings"] == cross_dimension_parameters()["bindings"]
        assert restored_project["named_parameters"][0]["value"] == 2
        assert_cylinders(client, restored_project, 20)


def test_cross_dimension_failures_and_indirect_locks_keep_saved_geometry(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = cylinder_project(client)
        project = change(client, url, project, "set_named_parameters", cross_dimension_parameters())
        sketch = copy.deepcopy(next(item for item in project["sketches"] if item["sketch_id"] == "radius-profile"))
        sketch["constraints"].append({"constraint_id": "measured", "kind": "radius", "entity_ids": ["rim"], "driving": False})
        project = change(client, url, project, "update_sketch", {"sketch": sketch})
        store = client.app.state.service.store
        before_raw, before_files = store.load_raw(project["id"]), stored_files(store)
        for expression, diagnostic in (
                ("${feature:missing.length}", "unknown"),
                ("${feature:left.missing}", "unknown"),
                ("${feature:left.sketch_id}", "unknown"),
                ("${sketch:radius-profile.fixed-anchor}", "unknown"),
                ("${sketch:radius-profile.measured}", "unknown"),
                ("${feature:left.length} / 1 mm", "unit_mismatch"),
                ("${feature:left.length} / 0", "division_by_zero"),
                ("${feature:right.length} * 4", "cycle")):
            arguments = cross_dimension_parameters()
            arguments["parameters"][0]["expression"] = expression
            rejected = client.post(f"{url}/tools", json={"tool": "set_named_parameters",
                "expected_version": project["current_version"], "arguments": arguments})
            assert rejected.status_code == 422, rejected.text
            assert diagnostic in rejected.json()["detail"]["message"]
            assert store.load_raw(project["id"]) == before_raw
            assert stored_files(store) == before_files
        cyclic = cross_dimension_parameters()
        cyclic["bindings"][-1]["expression"] = "${sketch:diameter-profile.size} / 2"
        rejected = client.post(f"{url}/tools", json={"tool": "set_named_parameters",
            "expected_version": project["current_version"], "arguments": cyclic})
        assert rejected.status_code == 422 and "cycle" in rejected.json()["detail"]["message"]
        assert store.load_raw(project["id"]) == before_raw
        assert stored_files(store) == before_files
        rejected = client.post(f"{url}/tools", json={"tool": "delete_feature", "expected_version": project["current_version"],
            "arguments": {"feature_id": "left", "confirm": True}})
        assert rejected.status_code == 422 and "unknown" in rejected.json()["detail"]["message"]
        assert store.load_raw(project["id"]) == before_raw
        assert stored_files(store) == before_files
        project = change(client, url, project, "set_parameter_locks", {
            "feature_id": "right", "parameters": ["length"], "locked": True})
        service = client.app.state.service
        resumed = client.portal.call(service.resume_ai, project["id"], project["current_version"])
        before_raw, before_files = store.load_raw(project["id"]), stored_files(store)
        with pytest.raises(DesignError, match="锁定"):
            client.portal.call(lambda: service.tool(project["id"], "update_feature_parameters", resumed.current_version,
                {"feature_id": "left", "parameters": {"length": 4.8}}, actor="ai"))
        assert store.load_raw(project["id"]) == before_raw
        assert stored_files(store) == before_files
        assert_cylinders(client, resumed.model_dump(mode="json"), 20)


def test_cross_dimension_single_sketch_source_edit_rebuilds_and_checks_indirect_locks(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = cylinder_project(client)
        arguments = cross_dimension_parameters()
        arguments["parameters"][0]["expression"] = "${sketch:radius-profile.size} * 4"
        arguments["bindings"][-1] = {"target": "feature", "target_id": "left", "field": "length", "expression": "span / 5"}
        project = change(client, url, project, "set_named_parameters", arguments)
        sketch = copy.deepcopy(next(item for item in project["sketches"] if item["sketch_id"] == "radius-profile"))
        next(item for item in sketch["constraints"] if item["constraint_id"] == "size")["value"] = 6
        project = change(client, url, project, "update_sketch", {"sketch": sketch})
        assert project["named_parameters"][0]["value"] == 2.4
        assert set(project["geometry"]["recomputed_feature_ids"]) == {"left", "right"}
        assert_cylinders(client, project, 24)
        project = change(client, url, project, "set_parameter_locks", {"feature_id": "right", "parameters": ["length"], "locked": True})
        service = client.app.state.service
        resumed = client.portal.call(service.resume_ai, project["id"], project["current_version"])
        before_raw, before_files = service.store.load_raw(project["id"]), stored_files(service.store)
        sketch = next(item.model_dump() for item in resumed.sketches if item.sketch_id == "radius-profile")
        next(item for item in sketch["constraints"] if item["constraint_id"] == "size")["value"] = 7
        with pytest.raises(DesignError, match="锁定"):
            client.portal.call(lambda: service.tool(project["id"], "update_sketch", resumed.current_version,
                {"sketch": sketch}, actor="ai"))
        assert service.store.load_raw(project["id"]) == before_raw
        assert stored_files(service.store) == before_files
