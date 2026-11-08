from sketch_fixtures import authored_arc
import copy
import cadquery as cq
import pytest
from fastapi.testclient import TestClient

from app.cad import build_geometry
from app.main import create_app
from auth_helpers import login
from test_point_datum_references import artifact_bytes
from test_sketch_circular_relations_references import old_stadium_project
from test_sketch_points_tangent_references import blank_project, preview
from test_topology_references import change, saved_shape


AXES = ("horizontal_distance", "vertical_distance")


def axis_constraint(constraint_id, axis, pair, value, positions=None, reverse=False):
    result = {"constraint_id": constraint_id, "kind": AXES[axis], "entity_ids": list(pair), "value": value}
    if positions is not None:
        result["positions"] = list(positions)
    if reverse:
        result["entity_ids"].reverse()
        result["positions"] = list(reversed(positions if positions is not None else (1, 0)))
        result["value"] = -value
    return result


def actual_point(entity, position):
    if entity["type"] == "point":
        return entity["position"]
    start, end = cq.Vector(*entity["start"], 0), cq.Vector(*entity["end"], 0)
    edge = (cq.Edge.makeLine(start, end) if entity["type"] == "line" else
            cq.Edge.makeThreePointArc(start, cq.Vector(*entity["through"], 0), end))
    assert edge.isValid()
    point = edge.positionAt(position)
    return [point.x, point.y]


def assert_axis_values(result, constraints):
    entities = {entity["entity_id"]: entity for entity in result["entities"]}
    for constraint in constraints:
        if constraint["kind"] not in AXES:
            continue
        a, b = [entities[entity_id] for entity_id in constraint["entity_ids"]]
        pa, pb = constraint.get("positions", (1, 0))
        axis = AXES.index(constraint["kind"])
        assert actual_point(b, pb)[axis] - actual_point(a, pa)[axis] == pytest.approx(constraint["value"], abs=1e-6)


@pytest.mark.parametrize("axis", [0, 1])
@pytest.mark.parametrize("value", [-8, 0, 8])
def test_signed_point_axes_keep_one_dof_then_fix_both_without_material(tmp_path, axis, value):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        store = client.app.state.service.store
        snapshot, versions = store.load_raw(project["id"]), store.versions(project["id"])
        sketch = {"sketch_id": "points", "name": "两轴参考点", "plane": "XY", "entities": [
            {"entity_id": "b", "type": "point", "position": [9, 11], "construction": True},
            {"entity_id": "a", "type": "point", "position": [3, 7], "construction": True}],
            "constraints": [{"constraint_id": "fixed-a", "kind": "fixed", "entity_ids": ["a"]}]}
        free = preview(client, url, project, sketch)
        assert free["report"]["degrees_of_freedom"] == 2
        sketch["constraints"].append(axis_constraint("first-axis", axis, ("a", "b"), value, (0.7, 0.2)))
        partial = preview(client, url, project, sketch)
        assert partial["report"]["status"] == "underconstrained", partial["report"]
        assert partial["report"]["degrees_of_freedom"] == 1
        assert_axis_values(partial, sketch["constraints"])
        b = next(entity for entity in partial["entities"] if entity["entity_id"] == "b")
        assert b["position"][1 - axis] == pytest.approx([9, 11][1 - axis], abs=1e-6)
        sketch["constraints"].append(axis_constraint("second-axis", 1 - axis, ("a", "b"), -3))
        solved = preview(client, url, project, sketch)
        assert solved["report"]["status"] == "fully_constrained", solved["report"]
        assert solved["report"]["degrees_of_freedom"] == solved["report"]["redundant_constraints"] == 0
        assert_axis_values(solved, sketch["constraints"])
        for result in (free, partial, solved):
            assert result["source_version"] == project["current_version"]
            assert result["report"]["wire_count"] == result["report"]["closed_wire_count"] == 0
            assert result["report"]["entity_count"] == 2
            assert all(entity["construction"] for entity in result["entities"])
        redundant = copy.deepcopy(sketch)
        for constraint in sketch["constraints"][1:]:
            duplicate = copy.deepcopy(constraint)
            duplicate["constraint_id"] += "-duplicate"
            redundant["constraints"].append(duplicate)
        duplicated = preview(client, url, project, redundant)
        assert duplicated["report"]["status"] == "overconstrained", duplicated["report"]
        assert duplicated["report"]["degrees_of_freedom"] == 0
        assert duplicated["report"]["redundant_constraints"] == 2
        assert_axis_values(duplicated, redundant["constraints"])
        assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
        sketch["entities"] = solved["entities"]
        project = change(client, url, project, "create_sketch", {"sketch": sketch})
        assert project["geometry"] is None
        assert not (store.artifact_dir(project["id"], project["current_version"]) / "model.step").exists()


@pytest.mark.parametrize("reverse", [False, True])
def test_signed_point_line_parameters_and_reference_order_follow_actual_anchors(tmp_path, reverse):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        store = client.app.state.service.store
        snapshot, versions = store.load_raw(project["id"]), store.versions(project["id"])
        for position in (0, 0.25, 1):
            sketch = {"sketch_id": "point-line", "name": "实际参数点轴距", "plane": "XY", "entities": [
                {"entity_id": "point", "type": "point", "position": [12, 9], "construction": True},
                {"entity_id": "line", "type": "line", "start": [2, -3], "end": [10, 5], "construction": True}],
                "constraints": [{"constraint_id": "fixed-line", "kind": "fixed", "entity_ids": ["line"]},
                    axis_constraint("x", 0, ("line", "point"), -6, (position, 0.9), reverse),
                    axis_constraint("y", 1, ("line", "point"), 0, (position, 0.4), reverse)]}
            solved = preview(client, url, project, sketch)
            assert solved["report"]["status"] == "fully_constrained", solved["report"]
            assert solved["report"]["degrees_of_freedom"] == solved["report"]["redundant_constraints"] == 0
            assert solved["report"]["wire_count"] == 0
            assert_axis_values(solved, sketch["constraints"])
            anchor = actual_point(sketch["entities"][1], position)
            point = next(entity for entity in solved["entities"] if entity["entity_id"] == "point")
            assert point["position"] == pytest.approx([anchor[0] - 6, anchor[1]], abs=1e-6)
        assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions


@pytest.mark.parametrize("direction,reverse", [(1, False), (1, True), (-1, False), (-1, True)])
def test_line_arc_signed_endpoints_and_directed_internal_parameters(tmp_path, direction, reverse):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        store = client.app.state.service.store
        snapshot, versions = store.load_raw(project["id"]), store.versions(project["id"])
        for positions in ((0.25, 0.5), (1, 0), (0, 1)):
            entities = [authored_arc({"entity_id": "arc", "type": "arc", "start": [9, 3],
                         "through": [4, 3 + direction * 5], "end": [-1, 3], "construction": True}),
                        {"entity_id": "line", "type": "line", "start": [2, -3], "end": [10, 5], "construction": True}]
            a, b = actual_point(entities[1], positions[0]), actual_point(entities[0], positions[1])
            if positions == (0.25, 0.5):
                assert b == pytest.approx([4, 3 + direction * 5], abs=1e-6)
            sketch = {"sketch_id": "line-arc", "name": "有向弧实际锚点", "plane": "XY", "entities": entities,
                "constraints": [{"constraint_id": f"fixed-{entity['entity_id']}", "kind": "fixed", "entity_ids": [entity["entity_id"]]} for entity in entities]}
            parameter_positions = None if positions == (1, 0) else positions
            sketch["constraints"].extend(axis_constraint(AXES[axis], axis, ("line", "arc"), b[axis] - a[axis], parameter_positions, reverse) for axis in (0, 1))
            solved = preview(client, url, project, sketch)
            assert solved["report"]["status"] == "overconstrained", solved["report"]
            assert solved["report"]["degrees_of_freedom"] == 0
            assert solved["report"]["redundant_constraints"] == 2
            assert solved["report"]["wire_count"] == 0
            assert_axis_values(solved, sketch["constraints"])
        assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions


def axis_rectangle(length=20, width=10, reverse=False):
    corners = [(0, 0), (length, 0), (length, width), (0, width)]
    names = ("bottom", "right", "top", "left")
    return {"sketch_id": "axis-rectangle", "name": "有符号轴距矩形", "plane": "XY", "origin": [0, 0, 0],
        "entities": [{"entity_id": name, "type": "line", "start": list(corners[i]), "end": list(corners[(i + 1) % 4])} for i, name in enumerate(names)],
        "constraints": [
            {"constraint_id": "origin", "kind": "fixed_point", "entity_ids": ["bottom"], "value": 0},
            *[{"constraint_id": f"join-{name}", "kind": "coincident", "entity_ids": [name, names[(i + 1) % 4]]} for i, name in enumerate(names)],
            *[{"constraint_id": f"direction-{name}", "kind": "horizontal" if i % 2 == 0 else "vertical", "entity_ids": [name]} for i, name in enumerate(names)],
            axis_constraint("width", 0, ("right", "left"), -length, (1, 0), reverse),
            axis_constraint("height", 1, ("top", "bottom"), -width, (0, 0), reverse),
        ]}


def assert_rectangle_preview(result, length, width, constraints):
    assert result["report"]["status"] == "fully_constrained", result["report"]
    assert result["report"]["degrees_of_freedom"] == result["report"]["redundant_constraints"] == 0
    assert result["report"]["entity_count"] == 4
    assert result["report"]["wire_count"] == result["report"]["closed_wire_count"] == 1
    expected = axis_rectangle(length, width)["entities"]
    actual = {entity["entity_id"]: entity for entity in result["entities"]}
    for entity in expected:
        for key in ("start", "end"):
            assert actual[entity["entity_id"]][key] == pytest.approx(entity[key], abs=1e-6)
        assert actual[entity["entity_id"]]["construction"] is False
    assert_axis_values(result, constraints)


def assert_rectangle_step(client, project, length, width, height=4):
    path, shape = saved_shape(client, project)
    assert project["geometry"]["design_version"] == project["current_version"]
    assert shape.Volume() == pytest.approx(length * width * height, abs=1e-4)
    bounds = shape.BoundingBox()
    assert [bounds.xmin, bounds.ymin, bounds.zmin, bounds.xmax, bounds.ymax, bounds.zmax] == pytest.approx([0, 0, 0, length, width, height], abs=1e-5)
    reference = cq.Solid.makeBox(length, width, height)
    assert shape.cut(reference).Volume() < 1e-4
    assert reference.cut(shape).Volume() < 1e-4
    return path


@pytest.mark.parametrize("reverse", [False, True])
def test_axis_rectangle_real_step_batch_parameter_version_cas_json_and_history(tmp_path, reverse):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        store = client.app.state.service.store
        snapshot, versions = store.load_raw(project["id"]), store.versions(project["id"])
        sketch = axis_rectangle(reverse=reverse)
        solved = preview(client, url, project, sketch)
        assert solved["source_version"] == project["current_version"]
        assert_rectangle_preview(solved, 20, 10, sketch["constraints"])
        assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
        sketch["entities"] = solved["entities"]
        initial_version = project["current_version"]
        project = change(client, url, project, "apply_design_changes", {"idempotency_key": f"axis-rectangle-{reverse}", "changes": [
            {"tool": "create_sketch", "arguments": {"sketch": sketch}},
            {"tool": "create_feature", "arguments": {"feature": {"feature_id": "axis-solid", "name": "两轴矩形拉伸", "type": "extrude", "depends_on": [], "parameters": {"sketch_id": "axis-rectangle", "length": 4}}}},
        ]})
        assert project["current_version"] == initial_version + 1
        old_path = assert_rectangle_step(client, project, 20, 10)
        old_version = project["current_version"]
        old_snapshot, old_files, old_step = store.load_raw(project["id"]), artifact_bytes(store, project), old_path.read_bytes()
        old_sketch = copy.deepcopy(project["sketches"][0])
        edited = copy.deepcopy(old_sketch)
        for constraint in edited["constraints"]:
            if constraint["constraint_id"] in ("width", "height"):
                constraint["value"] = (1 if reverse else -1) * (28 if constraint["constraint_id"] == "width" else 14)
        solved = preview(client, url, project, edited)
        assert solved["source_version"] == old_version
        assert_rectangle_preview(solved, 28, 14, edited["constraints"])
        assert store.load_raw(project["id"]) == old_snapshot and artifact_bytes(store, project) == old_files
        edited["entities"] = solved["entities"]
        project = change(client, url, project, "update_sketch", {"sketch": edited})
        assert project["current_version"] == old_version + 1
        assert_rectangle_step(client, project, 28, 14)
        saved = client.get(url).json()["sketches"][0]
        assert saved["created_at"] == old_sketch["created_at"]
        assert saved["constraints"] == edited["constraints"]
        for key, id_key in (("entities", "entity_id"), ("constraints", "constraint_id")):
            assert [item[id_key] for item in saved[key]] == [item[id_key] for item in old_sketch[key]]
        assert_rectangle_preview(preview(client, url, project, saved), 28, 14, saved["constraints"])
        current_snapshot, current_versions, current_files = store.load_raw(project["id"]), store.versions(project["id"]), artifact_bytes(store, project)
        for tool in ("preview_sketch", "update_sketch"):
            response = client.post(url + "/tools", json={"tool": tool, "expected_version": old_version, "arguments": {"sketch": old_sketch}})
            assert response.status_code == 409 and response.json()["detail"]["code"] == "version_conflict", response.text
            assert store.load_raw(project["id"]) == current_snapshot and store.versions(project["id"]) == current_versions
            assert artifact_bytes(store, project) == current_files
        historical = client.get(f"{url}/versions/{old_version}").json()
        assert store.load_raw(project["id"], old_version) == old_snapshot
        assert artifact_bytes(store, historical) == old_files and old_path.read_bytes() == old_step
        assert_rectangle_step(client, historical, 20, 10)
        exported = client.get(f"{url}/export/json?version={project['current_version']}")
        assert exported.status_code == 200, exported.text
        imported_response = client.post("/api/v1/projects/imports/json", json=exported.json())
        assert imported_response.status_code == 200, imported_response.text
        imported = imported_response.json()
        assert imported["id"] != project["id"] and imported["current_version"] == 1
        assert imported["sketches"][0] == saved
        assert_rectangle_step(client, imported, 28, 14)
        assert_rectangle_preview(preview(client, f"/api/v1/projects/{imported['id']}", imported, saved), 28, 14, saved["constraints"])
        assert store.load_raw(project["id"], old_version) == old_snapshot and old_path.read_bytes() == old_step


def test_axis_invalid_pairs_missing_nonfinite_values_and_positions_preserve_real_step(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url, path = old_stadium_project(client)
        store = client.app.state.service.store
        snapshot, versions, files, step = store.load_raw(project["id"]), store.versions(project["id"]), artifact_bytes(store, project), path.read_bytes()
        for kind in AXES:
            invalids = [{"kind": kind, "entity_ids": pair, "value": 1} for pair in (["bottom"], ["bottom", "bottom"], ["bottom", "missing"], ["bottom", "circle"], ["bottom", "top", "left"])]
            invalids.extend({"kind": kind, "entity_ids": ["anchor", "bottom"], "value": value} for value in (None, "bad", "NaN", "Infinity", "-Infinity"))
            invalids.extend({"kind": kind, "entity_ids": ["anchor", "bottom"], "value": 0, "positions": positions} for positions in ([-0.1, 0], [0, 1.1], [0], [0, 1, 0], ["NaN", 0]))
            for constraint in invalids:
                sketch = copy.deepcopy(project["sketches"][0])
                sketch["entities"].append({"entity_id": "circle", "type": "circle", "center": [50, 0], "radius": 2, "construction": True})
                sketch["constraints"].append(constraint)
                for tool in ("preview_sketch", "update_sketch"):
                    response = client.post(url + "/tools", json={"tool": tool, "expected_version": project["current_version"], "arguments": {"sketch": sketch}})
                    assert response.status_code == 422, response.text
                    assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
                    assert artifact_bytes(store, project) == files and path.read_bytes() == step


@pytest.mark.parametrize("axis", [0, 1])
def test_fixed_axis_conflict_rejects_preview_and_batch_without_replacing_previous_step(tmp_path, axis):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url, path = old_stadium_project(client)
        store = client.app.state.service.store
        snapshot, versions, files, step = store.load_raw(project["id"]), store.versions(project["id"]), artifact_bytes(store, project), path.read_bytes()
        failed = copy.deepcopy(project["sketches"][0])
        failed["entities"].extend([{"entity_id": name, "type": "point", "position": position, "construction": True} for name, position in (("a", [0, 0]), ("b", [3, 4]))])
        failed["constraints"].extend([{"kind": "fixed", "entity_ids": [name]} for name in ("a", "b")])
        failed["constraints"].append(axis_constraint("wrong-axis", axis, ("a", "b"), 0))
        rejected = preview(client, url, project, failed)
        assert rejected["report"]["status"] == "contradictory", rejected["report"]
        assert rejected["entities"] == [] and rejected["report"]["diagnostics"]
        for tool, arguments in [("update_sketch", {"sketch": failed}), ("apply_design_changes", {"idempotency_key": f"failed-axis-{axis}", "changes": [
            {"tool": "update_feature_parameters", "arguments": {"feature_id": "stadium-solid", "parameters": {"length": 8}}},
            {"tool": "update_sketch", "arguments": {"sketch": failed}},
        ]})]:
            response = client.post(url + "/tools", json={"tool": tool, "expected_version": project["current_version"], "arguments": arguments})
            assert response.status_code == 422 and response.json()["detail"]["code"] == "geometry_failure", response.text
            assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
            assert artifact_bytes(store, project) == files and path.read_bytes() == step
