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
from test_sketch_points_tangent_references import assert_step_stadium, blank_project, preview, stadium
from test_topology_references import change


@pytest.mark.parametrize("reverse", [False, True])
def test_point_on_infinite_line_keeps_one_dof_and_midpoint_removes_it_in_either_order(tmp_path, reverse):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        store = client.app.state.service.store
        snapshot, versions = store.load_raw(project["id"]), store.versions(project["id"])
        sketch = {"sketch_id": "line-reference", "name": "延长线参考点", "plane": "XY", "entities": [
            {"entity_id": "line", "type": "line", "start": [2, 3], "end": [6, 6], "construction": True},
            {"entity_id": "p", "type": "point", "position": [18, 15], "construction": True}],
            "constraints": [{"constraint_id": "fixed-line", "kind": "fixed", "entity_ids": ["line"]}]}
        free = preview(client, url, project, sketch)
        assert free["report"]["status"] == "underconstrained"
        assert free["report"]["degrees_of_freedom"] == 2
        pair = ["line", "p"] if reverse else ["p", "line"]
        sketch["constraints"].append({"constraint_id": "relation", "kind": "point_on_line", "entity_ids": pair})
        on_line = preview(client, url, project, sketch)
        assert on_line["report"]["status"] == "underconstrained", on_line["report"]
        assert on_line["report"]["degrees_of_freedom"] == 1
        entities = {item["entity_id"]: item for item in on_line["entities"]}
        assert entities["line"]["start"] == pytest.approx([2, 3], abs=1e-6)
        assert entities["line"]["end"] == pytest.approx([6, 6], abs=1e-6)
        x, y = entities["p"]["position"]
        assert ((x - 2) * 3 - (y - 3) * 4) / 5 == pytest.approx(0, abs=1e-6)
        assert ((x - 2) * 4 + (y - 3) * 3) / 25 > 1
        sketch["constraints"][-1]["kind"] = "midpoint"
        middle = preview(client, url, project, sketch)
        assert middle["report"]["status"] == "fully_constrained", middle["report"]
        assert middle["report"]["degrees_of_freedom"] == middle["report"]["redundant_constraints"] == 0
        assert next(item for item in middle["entities"] if item["entity_id"] == "p")["position"] == pytest.approx([4, 4.5], abs=1e-6)
        for result in (free, on_line, middle):
            assert result["report"]["entity_count"] == 2
            assert result["report"]["wire_count"] == result["report"]["closed_wire_count"] == 0
        assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
        sketch["entities"] = middle["entities"]
        project = change(client, url, project, "create_sketch", {"sketch": sketch})
        assert project["geometry"] is None
        assert not (store.artifact_dir(project["id"], project["current_version"]) / "model.step").exists()


@pytest.mark.parametrize("direction,reverse", [(1, False), (-1, True)])
def test_arc_midpoint_uses_actual_directed_curve_parameter_not_chord_or_input_through(tmp_path, direction, reverse):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        sketch = {"sketch_id": "arc-reference", "name": "有向弧中点", "plane": "XY", "entities": [
            authored_arc({"entity_id": "arc", "type": "arc", "start": [5, 0],
             "through": [5 * math.sqrt(3) / 2, direction * 2.5], "end": [-5, 0], "construction": True}),
            {"entity_id": "p", "type": "point", "position": [1, direction], "construction": True}],
            "constraints": [{"kind": "fixed", "entity_ids": ["arc"]},
                {"kind": "midpoint", "entity_ids": ["arc", "p"] if reverse else ["p", "arc"]}]}
        solved = preview(client, url, project, sketch)
        assert solved["report"]["status"] == "fully_constrained", solved["report"]
        assert solved["report"]["degrees_of_freedom"] == solved["report"]["redundant_constraints"] == 0
        assert solved["report"]["wire_count"] == solved["report"]["closed_wire_count"] == 0
        entities = {item["entity_id"]: item for item in solved["entities"]}
        arc = entities["arc"]
        edge = cq.Edge.makeThreePointArc(cq.Vector(*arc["start"], 0), cq.Vector(*arc["through"], 0), cq.Vector(*arc["end"], 0))
        middle = edge.positionAt(0.5)
        assert edge.isValid() and edge.Length() == pytest.approx(5 * math.pi, abs=1e-5)
        assert entities["p"]["position"] == pytest.approx([middle.x, middle.y], abs=1e-6)
        assert entities["p"]["position"] == pytest.approx([0, direction * 5], abs=1e-6)
        chord_middle = [(arc["start"][axis] + arc["end"][axis]) / 2 for axis in range(2)]
        assert math.dist(entities["p"]["position"], chord_middle) == pytest.approx(5, abs=1e-6)
        assert math.dist(entities["p"]["position"], sketch["entities"][0]["through"]) > 1


def reference_stadium():
    sketch = stadium()
    sketch["entities"].extend([
        {"entity_id": "line-middle", "type": "point", "position": [0, -5], "construction": True},
        {"entity_id": "arc-middle", "type": "point", "position": [15, 0], "construction": True},
        {"entity_id": "extension", "type": "point", "position": [40, -5], "construction": True},
    ])
    sketch["constraints"].extend([
        {"constraint_id": "line-middle", "kind": "midpoint", "entity_ids": ["line-middle", "bottom"]},
        {"constraint_id": "arc-middle", "kind": "midpoint", "entity_ids": ["right", "arc-middle"]},
        {"constraint_id": "extension-line", "kind": "point_on_line", "entity_ids": ["bottom", "extension"]},
        {"constraint_id": "extension-distance", "kind": "distance", "entity_ids": ["anchor", "extension"], "value": 50},
    ])
    return sketch


def assert_stadium_relations(result, length, radius, extension_distance):
    report = result["report"]
    assert report["status"] == "fully_constrained", report
    assert report["degrees_of_freedom"] == report["redundant_constraints"] == 0
    assert report["entity_count"] == 8 and report["wire_count"] == report["closed_wire_count"] == 1
    entities = {item["entity_id"]: item for item in result["entities"]}
    points = [item for item in entities.values() if item["type"] == "point"]
    assert len(points) == 4 and all(item["construction"] is True for item in points)
    line, arc = entities["bottom"], entities["right"]
    line_edge = cq.Edge.makeLine(cq.Vector(*line["start"], 0), cq.Vector(*line["end"], 0))
    arc_edge = cq.Edge.makeThreePointArc(cq.Vector(*arc["start"], 0), cq.Vector(*arc["through"], 0), cq.Vector(*arc["end"], 0))
    assert line_edge.Length() == pytest.approx(length, abs=1e-5)
    assert arc_edge.radius() == pytest.approx(radius, abs=1e-5)
    for key, edge in (("line-middle", line_edge), ("arc-middle", arc_edge)):
        middle = edge.positionAt(0.5)
        assert entities[key]["position"] == pytest.approx([middle.x, middle.y], abs=1e-6)
    assert entities["line-middle"]["position"] == pytest.approx([-10 + length / 2, -5], abs=1e-6)
    assert entities["arc-middle"]["position"] == pytest.approx([-10 + length + radius, -5 + radius], abs=1e-6)
    assert entities["extension"]["position"] == pytest.approx([-10 + extension_distance, -5], abs=1e-6)
    assert entities["extension"]["position"][0] > line["end"][0]


def test_point_relations_follow_real_profile_parameters_step_json_and_preserve_history(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        sketch = reference_stadium()
        solved = preview(client, url, project, sketch)
        assert_stadium_relations(solved, 20, 5, 50)
        sketch["entities"] = solved["entities"]
        project = change(client, url, project, "create_sketch", {"sketch": sketch})
        project = change(client, url, project, "create_feature", {"feature": {
            "feature_id": "stadium-solid", "name": "中点参考槽形", "type": "extrude",
            "parameters": {"sketch_id": "stadium", "length": 4}, "depends_on": [],
        }})
        old_path = assert_step_stadium(client, project, 20, 5)
        store = client.app.state.service.store
        old_version = project["current_version"]
        old_snapshot, old_files = store.load_raw(project["id"]), artifact_bytes(store, project)
        old_step = old_path.read_bytes()
        old_sketch = copy.deepcopy(project["sketches"][0])
        edited = copy.deepcopy(old_sketch)
        values = {"length": 28, "radius": 6, "extension-distance": 58}
        for constraint in edited["constraints"]:
            if constraint["constraint_id"] in values:
                constraint["value"] = values[constraint["constraint_id"]]
        solved = preview(client, url, project, edited)
        assert_stadium_relations(solved, 28, 6, 58)
        assert store.load_raw(project["id"]) == old_snapshot and artifact_bytes(store, project) == old_files
        edited["entities"] = solved["entities"]
        project = change(client, url, project, "update_sketch", {"sketch": edited})
        assert_step_stadium(client, project, 28, 6)
        saved = client.get(url).json()["sketches"][0]
        assert saved["created_at"] == old_sketch["created_at"]
        for key in ("entities", "constraints"):
            id_key = "entity_id" if key == "entities" else "constraint_id"
            assert [item[id_key] for item in saved[key]] == [item[id_key] for item in old_sketch[key]]
        assert_stadium_relations(preview(client, url, project, saved), 28, 6, 58)
        assert store.load_raw(project["id"], old_version) == old_snapshot
        historical = client.get(f"{url}/versions/{old_version}").json()
        assert artifact_bytes(store, historical) == old_files and old_path.read_bytes() == old_step
        assert_step_stadium(client, historical, 20, 5)
        exported = client.get(f"{url}/export/json?version={project['current_version']}")
        assert exported.status_code == 200, exported.text
        response = client.post("/api/v1/projects/imports/json", json=exported.json())
        assert response.status_code == 200, response.text
        imported = response.json()
        assert imported["id"] != project["id"] and imported["current_version"] == 1
        assert imported["sketches"][0] == saved
        assert_step_stadium(client, imported, 28, 6)
        assert_stadium_relations(preview(client, f"/api/v1/projects/{imported['id']}", imported, imported["sketches"][0]), 28, 6, 58)


def test_point_relation_invalid_pairs_values_and_construction_policy_preserve_existing_step(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        project = change(client, url, project, "create_sketch", {"sketch": stadium()})
        project = change(client, url, project, "create_feature", {"feature": {
            "feature_id": "stadium-solid", "name": "有效旧实体", "type": "extrude",
            "parameters": {"sketch_id": "stadium", "length": 4}, "depends_on": [],
        }})
        path = assert_step_stadium(client, project, 20, 5)
        store = client.app.state.service.store
        snapshot, versions, files = store.load_raw(project["id"]), store.versions(project["id"]), artifact_bytes(store, project)
        previous_step = path.read_bytes()
        invalids = []
        pairs = {
            "midpoint": [("anchor", "other-point"), ("anchor", "anchor"), ("bottom", "top"), ("right", "left"), ("anchor", "circle"), ("anchor", "missing"), ("anchor",), ("anchor", "bottom", "right")],
            "point_on_line": [("anchor", "other-point"), ("anchor", "anchor"), ("bottom", "top"), ("anchor", "right"), ("anchor", "circle"), ("anchor", "missing"), ("anchor",)],
        }
        for kind, entity_pairs in pairs.items():
            for pair in entity_pairs:
                sketch = stadium()
                sketch["entities"].append({"entity_id": "circle", "type": "circle", "center": [50, 0], "radius": 2, "construction": True})
                sketch["entities"].append({"entity_id": "other-point", "type": "point", "position": [50, 0], "construction": True})
                sketch["constraints"].append({"kind": kind, "entity_ids": list(pair)})
                invalids.append(sketch)
            for field, value in (("value", 1), ("positions", [0, 1])):
                sketch = stadium()
                sketch["constraints"].append({"kind": kind, "entity_ids": ["anchor", "bottom"], field: value})
                invalids.append(sketch)
            sketch = stadium()
            sketch["entities"][-1]["construction"] = False
            sketch["constraints"].append({"kind": kind, "entity_ids": ["anchor", "bottom"]})
            invalids.append(sketch)
        for sketch in invalids:
            for tool in ("preview_sketch", "update_sketch"):
                response = client.post(url + "/tools", json={"tool": tool, "expected_version": project["current_version"], "arguments": {"sketch": sketch}})
                assert response.status_code == 422, response.text
                assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
                assert artifact_bytes(store, project) == files and path.read_bytes() == previous_step


@pytest.mark.parametrize("kind", ["midpoint", "point_on_line"])
def test_fixed_displaced_point_relation_is_contradictory_and_cannot_replace_real_step(tmp_path, kind):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        project = change(client, url, project, "create_sketch", {"sketch": stadium()})
        project = change(client, url, project, "create_feature", {"feature": {
            "feature_id": "stadium-solid", "name": "有效旧实体", "type": "extrude",
            "parameters": {"sketch_id": "stadium", "length": 4}, "depends_on": [],
        }})
        path = assert_step_stadium(client, project, 20, 5)
        store = client.app.state.service.store
        snapshot, versions, files = store.load_raw(project["id"]), store.versions(project["id"]), artifact_bytes(store, project)
        previous_step = path.read_bytes()
        failed = copy.deepcopy(project["sketches"][0])
        failed["entities"].append({"entity_id": "wrong", "type": "point", "position": [3, 4], "construction": True})
        failed["constraints"].extend([{"kind": "fixed", "entity_ids": ["wrong"]}, {"kind": kind, "entity_ids": ["bottom", "wrong"]}])
        rejected = preview(client, url, project, failed)
        assert rejected["report"]["status"] == "contradictory", rejected["report"]
        assert rejected["entities"] == [] and rejected["report"]["diagnostics"]
        response = client.post(url + "/tools", json={"tool": "update_sketch", "expected_version": project["current_version"], "arguments": {"sketch": failed}})
        assert response.status_code == 422 and response.json()["detail"]["code"] == "geometry_failure", response.text
        assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
        assert artifact_bytes(store, project) == files and path.read_bytes() == previous_step
        assert_step_stadium(client, project, 20, 5)
