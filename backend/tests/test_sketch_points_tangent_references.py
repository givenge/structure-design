from sketch_fixtures import authored_arc
import copy
import math

import cadquery as cq
import pytest
from fastapi.testclient import TestClient

from app.cad import build_geometry
from app.main import create_app
from auth_helpers import login
from test_point_datum_references import artifact_bytes
from test_topology_references import change


def stadium(length=20, radius=5):
    left, bottom = -10, -5
    right, center = left + length, bottom + radius
    return {"sketch_id": "stadium", "name": "端点相切槽形", "plane": "XY", "origin": [0, 0, 0],
        "entities": [
            {"entity_id": "bottom", "type": "line", "start": [left, bottom], "end": [right, bottom]},
            authored_arc({"entity_id": "right", "type": "arc", "start": [right, bottom],
             "through": [right + radius, center], "end": [right, bottom + 2 * radius]}),
            {"entity_id": "top", "type": "line", "start": [right, bottom + 2 * radius], "end": [left, bottom + 2 * radius]},
            authored_arc({"entity_id": "left", "type": "arc", "start": [left, bottom + 2 * radius],
             "through": [left - radius, center], "end": [left, bottom]}),
            {"entity_id": "anchor", "type": "point", "position": [left, bottom], "construction": True},
        ], "constraints": [
            {"constraint_id": "fixed-anchor", "kind": "fixed", "entity_ids": ["anchor"]},
            {"constraint_id": "anchor-bottom", "kind": "coincident", "entity_ids": ["anchor", "bottom"]},
            *[{"constraint_id": f"tangent-{first}", "kind": "tangent", "entity_ids": [first, second]}
              for first, second in (("bottom", "right"), ("right", "top"), ("top", "left"), ("left", "bottom"))],
            {"constraint_id": "length", "kind": "length", "entity_ids": ["bottom"], "value": length},
            {"constraint_id": "radius", "kind": "radius", "entity_ids": ["right"], "value": radius},
            {"constraint_id": "equal-radius", "kind": "equal", "entity_ids": ["right", "left"]},
            {"constraint_id": "horizontal", "kind": "horizontal", "entity_ids": ["bottom"]},
        ]}


def blank_project(client):
    response = client.post("/api/v1/projects", json={"template_id": "blank"})
    assert response.status_code == 200, response.text
    project = response.json()
    return project, f"/api/v1/projects/{project['id']}"


def preview(client, url, project, sketch):
    response = client.post(url + "/tools", json={"tool": "preview_sketch", "expected_version": project["current_version"],
                                                "arguments": {"sketch": sketch}})
    assert response.status_code == 200, response.text
    return response.json()["result"]


def assert_preview_stadium(result, length, radius):
    report = result["report"]
    assert report["status"] == "fully_constrained", report
    assert report["degrees_of_freedom"] == 0 and report["redundant_constraints"] == 0
    assert report["entity_count"] == 5 and report["wire_count"] == report["closed_wire_count"] == 1
    entities = {item["entity_id"]: item for item in result["entities"]}
    assert set(entities) == {"bottom", "right", "top", "left", "anchor"}
    assert entities["anchor"]["type"] == "point" and entities["anchor"]["construction"] is True
    assert entities["anchor"]["position"] == pytest.approx([-10, -5], abs=1e-6)
    edges = {}
    for key in ("bottom", "right", "top", "left"):
        item = entities[key]
        assert item["construction"] is False
        start, end = cq.Vector(*item["start"], 0), cq.Vector(*item["end"], 0)
        edges[key] = (cq.Edge.makeLine(start, end) if item["type"] == "line" else
                      cq.Edge.makeThreePointArc(start, cq.Vector(*item["through"], 0), end))
        assert edges[key].isValid() and edges[key].Length() > 1e-6
    for first, second in (("bottom", "right"), ("right", "top"), ("top", "left"), ("left", "bottom")):
        assert (edges[first].endPoint() - edges[second].startPoint()).Length < 1e-6
        assert edges[first].tangentAt(1).normalized().dot(edges[second].tangentAt(0).normalized()) == pytest.approx(1, abs=1e-6)
    assert edges["bottom"].Length() == pytest.approx(length, abs=1e-5)
    assert edges["right"].radius() == pytest.approx(radius, abs=1e-5)
    assert edges["left"].radius() == pytest.approx(radius, abs=1e-5)


def assert_step_stadium(client, project, length, radius, height=4):
    path = client.app.state.service.store.artifact_dir(project["id"], project["current_version"]) / "model.step"
    shape = cq.importers.importStep(str(path)).val()
    assert shape.isValid() and len(shape.Solids()) == 1
    expected_volume = (2 * radius * length + math.pi * radius ** 2) * height
    assert shape.Volume() == pytest.approx(expected_volume, abs=2e-4)
    assert project["geometry"]["exact"]["volume_mm3"] == pytest.approx(expected_volume, abs=2e-4)
    assert project["geometry"]["design_version"] == project["current_version"]
    box = shape.BoundingBox()
    assert [box.xlen, box.ylen, box.zlen] == pytest.approx([length + 2 * radius, 2 * radius, height], abs=1e-5)
    reference = cq.Solid.makeBox(length, 2 * radius, height, cq.Vector(-10, -5, 0))
    for center_x in (-10, -10 + length):
        reference = reference.fuse(cq.Solid.makeCylinder(radius, height, cq.Vector(center_x, -5 + radius, 0)))
    reference = reference.clean()
    assert reference.isValid() and len(reference.Solids()) == 1
    assert shape.cut(reference).Volume() < 1e-4 and reference.cut(shape).Volume() < 1e-4
    return path


def test_stadium_reference_point_and_tangencies_survive_preview_cad_step_parameters_and_json(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        store = client.app.state.service.store
        snapshot, versions = store.load_raw(project["id"]), store.versions(project["id"])
        sketch = stadium()
        solved = preview(client, url, project, sketch)
        assert_preview_stadium(solved, 20, 5)
        assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
        sketch["entities"] = solved["entities"]
        project = change(client, url, project, "create_sketch", {"sketch": sketch})
        project = change(client, url, project, "create_feature", {"feature": {
            "feature_id": "stadium-solid", "name": "相切槽形拉伸", "type": "extrude",
            "parameters": {"sketch_id": "stadium", "length": 4, "reverse": False}, "depends_on": [],
        }})
        assert_step_stadium(client, project, 20, 5)
        old_version = project["current_version"]
        old_snapshot, old_files = store.load_raw(project["id"]), artifact_bytes(store, project)
        original_created_at = project["sketches"][0]["created_at"]
        original_entity_ids = [item["entity_id"] for item in project["sketches"][0]["entities"]]
        original_constraint_ids = [item["constraint_id"] for item in project["sketches"][0]["constraints"]]
        edited = copy.deepcopy(project["sketches"][0])
        for constraint in edited["constraints"]:
            if constraint["constraint_id"] in ("length", "radius"):
                constraint["value"] = 28 if constraint["constraint_id"] == "length" else 6
        solved = preview(client, url, project, edited)
        assert_preview_stadium(solved, 28, 6)
        assert store.load_raw(project["id"]) == old_snapshot
        edited["entities"] = solved["entities"]
        project = change(client, url, project, "update_sketch", {"sketch": edited})
        assert_step_stadium(client, project, 28, 6)
        saved = client.get(url).json()["sketches"][0]
        assert saved["created_at"] == original_created_at
        assert [item["entity_id"] for item in saved["entities"]] == original_entity_ids
        assert [item["constraint_id"] for item in saved["constraints"]] == original_constraint_ids
        assert next(item for item in saved["entities"] if item["type"] == "point")["position"] == pytest.approx([-10, -5])
        assert store.load_raw(project["id"], old_version) == old_snapshot
        assert artifact_bytes(store, client.get(f"{url}/versions/{old_version}").json()) == old_files
        exported = client.get(f"{url}/export/json?version={project['current_version']}")
        assert exported.status_code == 200, exported.text
        response = client.post("/api/v1/projects/imports/json", json=exported.json())
        assert response.status_code == 200, response.text
        imported = response.json()
        assert imported["id"] != project["id"] and imported["current_version"] == 1
        assert_step_stadium(client, imported, 28, 6)
        imported_sketch = imported["sketches"][0]
        assert [item["entity_id"] for item in imported_sketch["entities"]] == original_entity_ids
        assert [item["constraint_id"] for item in imported_sketch["constraints"]] == original_constraint_ids
        assert imported_sketch["created_at"] == original_created_at


def test_reference_points_have_physical_dofs_constraints_and_never_form_a_profile(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        sketch = {"sketch_id": "points", "name": "参考点", "plane": "XY", "entities": [
            {"entity_id": "a", "type": "point", "position": [0, 0], "construction": True}], "constraints": []}
        free = preview(client, url, project, sketch)
        assert free["report"]["status"] == "underconstrained" and free["report"]["degrees_of_freedom"] == 2
        assert free["report"]["wire_count"] == free["report"]["closed_wire_count"] == 0
        assert len(free["entities"]) == 1 and free["entities"][0]["position"] == pytest.approx([0, 0])
        sketch["entities"].append({"entity_id": "b", "type": "point", "position": [3, 4], "construction": True})
        sketch["constraints"] = [{"kind": "fixed", "entity_ids": ["a"]},
                                  {"kind": "distance", "entity_ids": ["a", "b"], "value": 10}]
        solved = preview(client, url, project, sketch)
        assert solved["report"]["status"] == "underconstrained" and solved["report"]["degrees_of_freedom"] == 1
        positions = {item["entity_id"]: item["position"] for item in solved["entities"]}
        assert positions["a"] == pytest.approx([0, 0], abs=1e-6)
        assert math.dist(positions["a"], positions["b"]) == pytest.approx(10, abs=1e-6)
        sketch["entities"] = solved["entities"]
        project = change(client, url, project, "create_sketch", {"sketch": sketch})
        assert project["geometry"] is None
        assert not (client.app.state.service.store.artifact_dir(project["id"], project["current_version"]) / "model.step").exists()
        reloaded = client.get(url).json()["sketches"][0]
        assert [(item["entity_id"], item["type"], item["construction"]) for item in reloaded["entities"]] == [
            ("a", "point", True), ("b", "point", True)]
        point_line = {"sketch_id": "point-line", "name": "参考点与线起点", "entities": [
            {"entity_id": "p", "type": "point", "position": [-3, 4], "construction": True},
            {"entity_id": "line", "type": "line", "start": [10, 2], "end": [15, 2], "construction": True}],
            "constraints": [{"kind": "fixed", "entity_ids": ["line"]}, {"kind": "coincident", "entity_ids": ["p", "line"]}]}
        coincident = preview(client, url, project, point_line)
        assert coincident["report"]["status"] == "fully_constrained" and coincident["report"]["wire_count"] == 0
        assert coincident["entities"][0]["position"] == pytest.approx([10, 2], abs=1e-6)


def test_tangent_invalid_types_parameters_and_reference_point_policy_are_rejected_atomically(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        store = client.app.state.service.store
        snapshot, versions, files = store.load_raw(project["id"]), store.versions(project["id"]), artifact_bytes(store, project)
        invalids = []
        for entity_ids in (("anchor", "bottom"), ("bottom", "top"), ("bottom", "bottom"), ("missing", "right")):
            sketch = stadium()
            sketch["constraints"] = [{"kind": "tangent", "entity_ids": list(entity_ids)}]
            invalids.append(sketch)
        for field, value in (("value", 1), ("positions", [1, 0])):
            sketch = stadium()
            sketch["constraints"][2][field] = value
            invalids.append(sketch)
        for kind, value in (("fixed_point", 0), ("length", 1)):
            sketch = stadium()
            sketch["constraints"] = [{"kind": kind, "entity_ids": ["anchor"], "value": value}]
            invalids.append(sketch)
        sketch = stadium()
        sketch["entities"][-1]["construction"] = False
        invalids.append(sketch)
        sketch = stadium()
        sketch["entities"].append({"entity_id": "circle", "type": "circle", "center": [50, 0], "radius": 2})
        sketch["constraints"] = [{"kind": "tangent", "entity_ids": ["circle", "bottom"]}]
        invalids.append(sketch)
        for sketch in invalids:
            response = client.post(url + "/tools", json={"tool": "create_sketch", "expected_version": project["current_version"],
                                                        "arguments": {"sketch": sketch}})
            assert response.status_code == 422, response.text
            assert store.load_raw(project["id"]) == snapshot
            assert store.versions(project["id"]) == versions and artifact_bytes(store, project) == files


def test_fixed_displaced_tangency_is_contradictory_and_update_keeps_previous_step(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        project = change(client, url, project, "create_sketch", {"sketch": stadium()})
        project = change(client, url, project, "create_feature", {"feature": {
            "feature_id": "stadium-solid", "name": "相切槽形拉伸", "type": "extrude",
            "parameters": {"sketch_id": "stadium", "length": 4}, "depends_on": [],
        }})
        path = assert_step_stadium(client, project, 20, 5)
        store = client.app.state.service.store
        snapshot, versions, files = store.load_raw(project["id"]), store.versions(project["id"]), artifact_bytes(store, project)
        previous_step = path.read_bytes()
        failed = {"sketch_id": "stadium", "name": "固定错开的相切端点", "plane": "XY", "entities": [
            {"entity_id": "line", "type": "line", "start": [0, 0], "end": [2, 0]},
            authored_arc({"entity_id": "arc", "type": "arc", "start": [3, 0], "through": [4, 1], "end": [3, 2]})],
            "constraints": [{"kind": "fixed", "entity_ids": ["line"]}, {"kind": "fixed", "entity_ids": ["arc"]},
                            {"kind": "tangent", "entity_ids": ["line", "arc"]}]}
        rejected_preview = preview(client, url, project, failed)
        assert rejected_preview["report"]["status"] == "contradictory", rejected_preview["report"]
        assert rejected_preview["entities"] == [] and rejected_preview["report"]["diagnostics"]
        response = client.post(url + "/tools", json={"tool": "update_sketch", "expected_version": project["current_version"],
                                                    "arguments": {"sketch": failed}})
        assert response.status_code == 422 and response.json()["detail"]["code"] == "geometry_failure"
        assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
        assert artifact_bytes(store, project) == files and path.read_bytes() == previous_step
        assert_step_stadium(client, project, 20, 5)


def test_multi_turn_arc_length_is_not_saved_as_a_different_half_circle(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        project = change(client, url, project, "create_sketch", {"sketch": stadium()})
        project = change(client, url, project, "create_feature", {"feature": {
            "feature_id": "stadium-solid", "name": "相切槽形拉伸", "type": "extrude",
            "parameters": {"sketch_id": "stadium", "length": 4}, "depends_on": [],
        }})
        arc_sketch = {"sketch_id": "arc-length", "name": "相切半圆弧长", "plane": "XY", "entities": [
            {"entity_id": "line", "type": "line", "start": [-10, -5], "end": [0, -5]},
            authored_arc({"entity_id": "arc", "type": "arc", "start": [0, -5], "through": [5, 0], "end": [0, 5]})],
            "constraints": [{"kind": "fixed", "entity_ids": ["line"]},
                            {"kind": "tangent", "entity_ids": ["line", "arc"]},
                            {"kind": "radius", "entity_ids": ["arc"], "value": 5},
                            {"constraint_id": "arc-length", "kind": "length", "entity_ids": ["arc"], "value": 5 * math.pi}]}
        valid = preview(client, url, project, arc_sketch)
        assert valid["report"]["status"] == "fully_constrained", valid["report"]
        arc = next(item for item in valid["entities"] if item["entity_id"] == "arc")
        actual = cq.Edge.makeThreePointArc(cq.Vector(*arc["start"], 0), cq.Vector(*arc["through"], 0), cq.Vector(*arc["end"], 0))
        assert actual.Length() == pytest.approx(5 * math.pi, abs=1e-5)
        assert actual.tangentAt(0).normalized().dot(cq.Vector(1, 0, 0)) == pytest.approx(1, abs=1e-6)
        arc_sketch["entities"] = valid["entities"]
        project = change(client, url, project, "create_sketch", {"sketch": arc_sketch})
        path = assert_step_stadium(client, project, 20, 5)
        store = client.app.state.service.store
        snapshot, versions, files = store.load_raw(project["id"]), store.versions(project["id"]), artifact_bytes(store, project)
        previous_step = path.read_bytes()
        failed = copy.deepcopy(next(item for item in project["sketches"] if item["sketch_id"] == "arc-length"))
        next(item for item in failed["constraints"] if item["constraint_id"] == "arc-length")["value"] = 15 * math.pi
        invalid = preview(client, url, project, failed)
        assert invalid["report"]["status"] in ("contradictory", "invalid_geometry"), invalid["report"]
        assert invalid["entities"] == [] and invalid["report"]["diagnostics"]
        response = client.post(url + "/tools", json={"tool": "update_sketch", "expected_version": project["current_version"],
                                                    "arguments": {"sketch": failed}})
        assert response.status_code == 422 and response.json()["detail"]["code"] == "geometry_failure"
        assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
        assert artifact_bytes(store, project) == files and path.read_bytes() == previous_step
        assert_step_stadium(client, project, 20, 5)
