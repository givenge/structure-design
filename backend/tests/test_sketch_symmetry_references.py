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
from test_sketch_axis_distance_references import actual_point, axis_rectangle
from test_sketch_circular_relations_references import old_stadium_project
from test_sketch_points_tangent_references import blank_project, preview, stadium
from test_topology_references import change, saved_shape


def symmetry(constraint_id, references, positions=None, reverse=False):
    item = {"constraint_id": constraint_id, "kind": "symmetry", "entity_ids": list(references)}
    if positions is not None:
        item["positions"] = list(positions)
    if reverse:
        item["entity_ids"][:2] = reversed(item["entity_ids"][:2])
        item["positions"] = list(reversed(positions if positions is not None else (1, 0)))
    return item


def point(entity_id, position):
    return {"entity_id": entity_id, "type": "point", "position": list(position), "construction": True}


def fixed(entity_id):
    return {"constraint_id": f"fixed-{entity_id}", "kind": "fixed", "entity_ids": [entity_id]}


def anchor(entity, position):
    return entity["center"] if entity["type"] == "circle" else actual_point(entity, position)


def assert_symmetry(result, constraint):
    entities = {entity["entity_id"]: entity for entity in result["entities"]}
    a, b, basis = [entities[entity_id] for entity_id in constraint["entity_ids"]]
    pa, pb = constraint.get("positions", (1, 0))
    a, b = anchor(a, pa), anchor(b, pb)
    if basis["type"] == "point":
        expected = [2 * center - value for center, value in zip(basis["position"], a)]
    else:
        start, end = basis["start"], basis["end"]
        dx, dy = end[0] - start[0], end[1] - start[1]
        length = math.hypot(dx, dy)
        tx, ty = dx / length, dy / length
        projection = (a[0] - start[0]) * tx + (a[1] - start[1]) * ty
        expected = [2 * (start[0] + projection * tx) - a[0],
                    2 * (start[1] + projection * ty) - a[1]]
    assert b == pytest.approx(expected, abs=1e-6)


@pytest.mark.parametrize("basis_kind", ["point", "line"])
@pytest.mark.parametrize("fix_a", [False, True])
def test_point_symmetry_has_two_residuals_and_keeps_construction_out_of_material(tmp_path, basis_kind, fix_a):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        store = client.app.state.service.store
        snapshot, versions = store.load_raw(project["id"]), store.versions(project["id"])
        basis = (point("basis", (1, 2)) if basis_kind == "point" else
                 {"entity_id": "basis", "type": "line", "start": [1, -2], "end": [5, 1], "construction": True})
        a = (4, 6) if basis_kind == "point" else (2, 3)
        sketch = {"sketch_id": "point-symmetry", "name": "两点对称", "plane": "XY",
                  "entities": [point("b", (9, 11)), basis, point("a", a)],
                  "constraints": [fixed("basis")]}
        if fix_a:
            sketch["constraints"].append(fixed("a"))
        free = preview(client, url, project, sketch)
        assert free["report"]["degrees_of_freedom"] == (2 if fix_a else 4)
        constraint = symmetry("mirror", ("a", "b", "basis"), (0.7, 0.2))
        sketch["constraints"].append(constraint)
        solved = preview(client, url, project, sketch)
        assert solved["report"]["degrees_of_freedom"] == (0 if fix_a else 2), solved["report"]
        assert solved["report"]["redundant_constraints"] == 0
        assert solved["report"]["status"] == ("fully_constrained" if fix_a else "underconstrained")
        assert_symmetry(solved, constraint)
        if fix_a:
            actual = next(entity for entity in solved["entities"] if entity["entity_id"] == "b")
            assert actual["position"] == pytest.approx([-2, -2] if basis_kind == "point" else [6.08, -2.44], abs=1e-6)
        for result in (free, solved):
            assert result["source_version"] == project["current_version"]
            assert result["report"]["wire_count"] == result["report"]["closed_wire_count"] == 0
        sketch["entities"] = solved["entities"]
        duplicate = copy.deepcopy(sketch)
        duplicate["constraints"].append(symmetry("mirror-reversed", ("a", "b", "basis"), (0.7, 0.2), True))
        redundant = preview(client, url, project, duplicate)
        assert redundant["report"]["status"] == "overconstrained", redundant["report"]
        assert redundant["report"]["degrees_of_freedom"] == (0 if fix_a else 2)
        assert redundant["report"]["redundant_constraints"] == 2
        assert_symmetry(redundant, duplicate["constraints"][-1])
        assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
        project = change(client, url, project, "create_sketch", {"sketch": sketch})
        assert project["geometry"] is None
        assert not (store.artifact_dir(project["id"], project["current_version"]) / "model.step").exists()
        assert client.get(url).json()["sketches"][0]["constraints"] == project["sketches"][0]["constraints"]


@pytest.mark.parametrize("basis_kind", ["point", "line"])
def test_free_symmetry_basis_is_not_implicitly_fixed(tmp_path, basis_kind):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        basis = (point("basis", (1, 2)) if basis_kind == "point" else
                 {"entity_id": "basis", "type": "line", "start": [1, -2], "end": [5, 1], "construction": True})
        constraint = symmetry("mirror", ("a", "b", "basis"))
        sketch = {"sketch_id": "free-basis", "name": "自由对称基准", "entities":
                  [point("b", (9, 11)), basis, point("a", (4, 6))], "constraints": [constraint]}
        solved = preview(client, url, project, sketch)
        assert solved["report"]["status"] == "underconstrained", solved["report"]
        assert solved["report"]["degrees_of_freedom"] == (4 if basis_kind == "point" else 6)
        assert solved["report"]["redundant_constraints"] == 0
        assert solved["source_version"] == project["current_version"]
        assert_symmetry(solved, constraint)


def test_coincident_fixed_anchors_only_constrain_one_coordinate_of_a_free_axis(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        constraint = symmetry("mirror", ("a", "b", "basis"))
        sketch = {"sketch_id": "coincident-anchors", "name": "重合锚点的实际秩", "entities": [
            point("a", (0, 0)), point("b", (0, 0)),
            {"entity_id": "basis", "type": "line", "start": [-3, 0], "end": [4, 0], "construction": True}],
            "constraints": [fixed("a"), fixed("b"), constraint]}
        solved = preview(client, url, project, sketch)
        assert solved["report"]["degrees_of_freedom"] == 3, solved["report"]
        assert solved["report"]["redundant_constraints"] == 1
        assert solved["report"]["status"] == "overconstrained"
        assert_symmetry(solved, constraint)


def test_infinite_axis_direction_length_and_large_translation_do_not_change_reflection(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        for origin, end, shift in [((1, -2), (5, 1), 0), ((5, 1), (1, -2), 0),
                                   ((-3, -5), (9, 4), 0), ((1, -2), (1 + 8e-9, -2 + 6e-9), 0),
                                   ((1, -2), (5, 1), 9000)]:
            constraint = symmetry("mirror", ("a", "b", "basis"))
            sketch = {"sketch_id": "infinite-axis", "name": "无限短轴与平移", "entities": [
                point("a", (2 + shift, 3 + shift)), point("b", (9 + shift, 11 + shift)),
                {"entity_id": "basis", "type": "line", "start": [origin[0] + shift, origin[1] + shift],
                 "end": [end[0] + shift, end[1] + shift], "construction": True}],
                "constraints": [fixed("a"), fixed("basis"), constraint]}
            solved = preview(client, url, project, sketch)
            assert solved["report"]["status"] == "fully_constrained", solved["report"]
            assert solved["report"]["degrees_of_freedom"] == solved["report"]["redundant_constraints"] == 0
            assert_symmetry(solved, constraint)
            b = next(entity for entity in solved["entities"] if entity["entity_id"] == "b")
            assert b["position"] == pytest.approx([6.08 + shift, -2.44 + shift], abs=1e-6)


@pytest.mark.parametrize("reverse", [False, True])
def test_mixed_anchors_use_actual_directed_parameters_and_circle_centers(tmp_path, reverse):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        store = client.app.state.service.store
        snapshot, versions = store.load_raw(project["id"]), store.versions(project["id"])
        shapes = [{"entity_id": "shape", "type": "line", "start": [2, -3], "end": [10, 5], "construction": True},
                  *[authored_arc({"entity_id": "shape", "type": "arc", "start": [9, 3], "through": [4, 3 + direction * 5],
                     "end": [-1, 3], "construction": True}) for direction in (1, -1)],
                  {"entity_id": "shape", "type": "circle", "center": [4, 3], "radius": 5, "construction": True}]
        for shape in shapes:
            for position in (0, 0.25, 0.5, 1):
                parameter_positions = None if position == 1 else (position, 0.8)
                constraint = symmetry("mirror", ("shape", "b", "basis"), parameter_positions, reverse)
                sketch = {"sketch_id": "mixed-anchors", "name": "参数锚点与圆心", "entities":
                          [point("b", (12, 9)), point("basis", (1, 2)), shape],
                          "constraints": [fixed("shape"), fixed("basis"), constraint]}
                solved = preview(client, url, project, sketch)
                assert solved["report"]["status"] == "fully_constrained", solved["report"]
                assert solved["report"]["degrees_of_freedom"] == solved["report"]["redundant_constraints"] == 0
                assert solved["report"]["wire_count"] == 0
                assert solved["source_version"] == project["current_version"]
                assert_symmetry(solved, constraint)
                a = anchor(shape, position)
                b = next(entity for entity in solved["entities"] if entity["entity_id"] == "b")
                assert b["position"] == pytest.approx([2 - a[0], 4 - a[1]], abs=1e-6)
                if shape["type"] == "circle":
                    actual = next(entity for entity in solved["entities"] if entity["entity_id"] == "shape")
                    assert actual["radius"] == pytest.approx(5)
        assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions


@pytest.mark.parametrize("reverse", [False, True])
def test_same_curve_two_distinct_parameters_keep_three_ordered_references_through_json(tmp_path, reverse):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        shapes = [{"entity_id": "curve", "type": "line", "start": [-5, 0], "end": [5, 0], "construction": True},
                  *[authored_arc({"entity_id": "curve", "type": "arc", "start": [5, 0], "through": [0, direction * 5],
                     "end": [-5, 0], "construction": True}) for direction in (1, -1)]]
        for shape in shapes:
            for positions in ((0, 1), (0.25, 0.75)):
                a, b = [actual_point(shape, parameter) for parameter in positions]
                basis = point("basis", [(a[i] + b[i]) / 2 for i in (0, 1)])
                constraint = symmetry("same-curve", ("curve", "curve", "basis"), positions, reverse)
                sketch = {"sketch_id": "same-curve", "name": "同曲线双参数", "entities": [basis, shape],
                          "constraints": [fixed("curve"), fixed("basis"), constraint]}
                solved = preview(client, url, project, sketch)
                assert solved["report"]["status"] == "overconstrained", solved["report"]
                assert solved["report"]["degrees_of_freedom"] == 0 and solved["report"]["redundant_constraints"] == 2
                assert_symmetry(solved, constraint)
        sketch["entities"] = solved["entities"]
        project = change(client, url, project, "create_sketch", {"sketch": sketch})
        saved = client.get(url).json()["sketches"][0]
        assert saved["constraints"][-1]["entity_ids"] == ["curve", "curve", "basis"]
        assert saved["constraints"][-1]["positions"] == constraint["positions"]
        exported = client.get(f"{url}/export/json?version={project['current_version']}")
        assert exported.status_code == 200, exported.text
        imported_response = client.post("/api/v1/projects/imports/json", json=exported.json())
        assert imported_response.status_code == 200, imported_response.text
        imported = imported_response.json()
        assert imported["id"] != project["id"] and imported["current_version"] == 1
        assert imported["sketches"][0] == saved and imported["geometry"] is None
        assert_symmetry(preview(client, f"/api/v1/projects/{imported['id']}", imported, saved), constraint)


def test_circle_center_symmetry_keeps_independent_radii_until_equal_is_requested(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        constraint = symmetry("circle-centers", ("a", "b", "basis"), (0.2, 0.8))
        sketch = {"sketch_id": "circle-centers", "name": "圆心对称不暗加等半径", "entities": [
            {"entity_id": "b", "type": "circle", "center": [11, 9], "radius": 5, "construction": True},
            point("basis", (1, 2)),
            {"entity_id": "a", "type": "circle", "center": [4, 6], "radius": 2, "construction": True}],
            "constraints": [fixed("a"), fixed("basis"), constraint]}
        solved = preview(client, url, project, sketch)
        assert solved["report"]["status"] == "underconstrained", solved["report"]
        assert solved["report"]["degrees_of_freedom"] == 1 and solved["report"]["redundant_constraints"] == 0
        b = next(entity for entity in solved["entities"] if entity["entity_id"] == "b")
        assert b["center"] == pytest.approx([-2, -2], abs=1e-6) and b["radius"] == pytest.approx(5)
        assert_symmetry(solved, constraint)
        sketch["entities"] = solved["entities"]
        sketch["constraints"].append({"constraint_id": "equal-radii", "kind": "equal", "entity_ids": ["a", "b"]})
        equal = preview(client, url, project, sketch)
        assert equal["report"]["status"] == "fully_constrained", equal["report"]
        assert equal["report"]["degrees_of_freedom"] == equal["report"]["redundant_constraints"] == 0
        assert next(entity for entity in equal["entities"] if entity["entity_id"] == "b")["radius"] == pytest.approx(2)
        assert_symmetry(equal, constraint)


def symmetric_profile(kind, length=20, size=10, center=(0, 0), reverse=False):
    if kind == "rectangle":
        sketch = axis_rectangle(length, size)
        offset = (-length / 2, -size / 2)
        sketch["constraints"] = [item for item in sketch["constraints"] if item["constraint_id"] != "origin"]
        pair = ("bottom", "top")
    else:
        sketch = stadium(length, size)
        offset = (10 - length / 2, 5 - size)
        sketch["entities"] = [entity for entity in sketch["entities"] if entity["type"] != "point"]
        sketch["constraints"] = [item for item in sketch["constraints"] if item["constraint_id"] not in ("fixed-anchor", "anchor-bottom")]
        pair = ("left", "right")
    sketch["sketch_id"] = f"symmetry-{kind}"
    sketch["name"] = "对称矩形" if kind == "rectangle" else "对称相切槽形"
    for entity in sketch["entities"]:
        for key in ("start", "through", "end"):
            if key in entity:
                entity[key] = [entity[key][i] + offset[i] + center[i] for i in (0, 1)]
        if entity["type"] == "arc":
            entity["support_circle"]["center_mm"] = [
                entity["support_circle"]["center_mm"][i] + offset[i] + center[i] for i in (0, 1)]
    sketch["entities"].append(point("center", center))
    sketch["constraints"].extend([fixed("center"), symmetry("profile-symmetry", (*pair, "center"), (0.5, 0.5), reverse)])
    return sketch


def assert_profile_preview(result, kind, length, size, center):
    report = result["report"]
    assert report["status"] == "fully_constrained", report
    assert report["degrees_of_freedom"] == report["redundant_constraints"] == 0
    assert report["entity_count"] == 5 and report["wire_count"] == report["closed_wire_count"] == 1
    expected = symmetric_profile(kind, length, size, center)["entities"]
    entities = {entity["entity_id"]: entity for entity in result["entities"]}
    for item in expected:
        actual = entities[item["entity_id"]]
        for key in ("start", "through", "end", "position"):
            if key in item:
                assert actual[key] == pytest.approx(item[key], abs=1e-6)
        assert actual["construction"] == (item["type"] == "point")
    edges = {}
    for item in result["entities"]:
        if item["type"] == "point":
            continue
        edges[item["entity_id"]] = (cq.Edge.makeLine(cq.Vector(*item["start"], 0), cq.Vector(*item["end"], 0)) if item["type"] == "line" else
                                     cq.Edge.makeThreePointArc(cq.Vector(*item["start"], 0), cq.Vector(*item["through"], 0), cq.Vector(*item["end"], 0)))
    for first, second in (("bottom", "right"), ("right", "top"), ("top", "left"), ("left", "bottom")):
        assert (edges[first].endPoint() - edges[second].startPoint()).Length < 1e-6
        if kind == "stadium":
            assert edges[first].tangentAt(1).normalized().dot(edges[second].tangentAt(0).normalized()) == pytest.approx(1, abs=1e-6)


def assert_profile_step(client, project, kind, length, size, center=(0, 0), height=4):
    path, shape = saved_shape(client, project)
    assert project["geometry"]["design_version"] == project["current_version"]
    if kind == "rectangle":
        origin = cq.Vector(center[0] - length / 2, center[1] - size / 2, 0)
        reference = cq.Solid.makeBox(length, size, height, origin)
        volume, half_x, half_y = length * size * height, length / 2, size / 2
    else:
        origin = cq.Vector(center[0] - length / 2, center[1] - size, 0)
        reference = cq.Solid.makeBox(length, 2 * size, height, origin)
        for side in (-1, 1):
            reference = reference.fuse(cq.Solid.makeCylinder(size, height, cq.Vector(center[0] + side * length / 2, center[1], 0)))
        reference = reference.clean()
        volume, half_x, half_y = (2 * size * length + math.pi * size ** 2) * height, length / 2 + size, size
    assert reference.isValid() and len(reference.Solids()) == 1
    assert shape.Volume() == pytest.approx(volume, abs=2e-4)
    bounds = shape.BoundingBox()
    assert [bounds.xmin, bounds.ymin, bounds.zmin, bounds.xmax, bounds.ymax, bounds.zmax] == pytest.approx(
        [center[0] - half_x, center[1] - half_y, 0, center[0] + half_x, center[1] + half_y, height], abs=1e-5)
    assert shape.cut(reference).Volume() < 1e-4 and reference.cut(shape).Volume() < 1e-4
    return path


@pytest.mark.parametrize("kind", ["rectangle", "stadium"])
@pytest.mark.parametrize("reverse", [False, True])
def test_symmetric_profiles_real_step_parameter_center_cas_json_history_and_atomic_versions(tmp_path, kind, reverse):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        store = client.app.state.service.store
        snapshot, versions = store.load_raw(project["id"]), store.versions(project["id"])
        size = 10 if kind == "rectangle" else 5
        sketch = symmetric_profile(kind, size=size, reverse=reverse)
        solved = preview(client, url, project, sketch)
        assert solved["source_version"] == project["current_version"]
        assert_profile_preview(solved, kind, 20, size, (0, 0))
        assert_symmetry(solved, sketch["constraints"][-1])
        assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
        sketch["entities"] = solved["entities"]
        initial_version = project["current_version"]
        project = change(client, url, project, "apply_design_changes", {"idempotency_key": f"symmetry-{kind}-{reverse}", "changes": [
            {"tool": "create_sketch", "arguments": {"sketch": sketch}},
            {"tool": "create_feature", "arguments": {"feature": {"feature_id": "symmetric-solid", "name": "对称轮廓拉伸", "type": "extrude", "depends_on": [],
                                                                       "parameters": {"sketch_id": sketch["sketch_id"], "length": 4}}}},
        ]})
        assert project["current_version"] == initial_version + 1
        old_path = assert_profile_step(client, project, kind, 20, size)
        old_version, old_sketch = project["current_version"], copy.deepcopy(project["sketches"][0])
        old_snapshot, old_files, old_step = store.load_raw(project["id"]), artifact_bytes(store, project), old_path.read_bytes()
        new_size, center = (14 if kind == "rectangle" else 6), (12, 11)
        edited = copy.deepcopy(old_sketch)
        for item in edited["constraints"]:
            if item["constraint_id"] in ("width", "height", "length", "radius"):
                item["value"] = (-(28 if item["constraint_id"] == "width" else new_size) if kind == "rectangle" else
                                 28 if item["constraint_id"] == "length" else new_size)
        next(entity for entity in edited["entities"] if entity["entity_id"] == "center")["position"] = list(center)
        solved = preview(client, url, project, edited)
        assert solved["source_version"] == old_version
        assert_profile_preview(solved, kind, 28, new_size, center)
        assert_symmetry(solved, edited["constraints"][-1])
        assert store.load_raw(project["id"]) == old_snapshot and artifact_bytes(store, project) == old_files
        edited["entities"] = solved["entities"]
        project = change(client, url, project, "update_sketch", {"sketch": edited})
        assert project["current_version"] == old_version + 1
        assert_profile_step(client, project, kind, 28, new_size, center)
        saved = client.get(url).json()["sketches"][0]
        assert saved["created_at"] == old_sketch["created_at"] and saved["constraints"] == edited["constraints"]
        for key, id_key in (("entities", "entity_id"), ("constraints", "constraint_id")):
            assert [item[id_key] for item in saved[key]] == [item[id_key] for item in old_sketch[key]]
        current_snapshot, current_versions, current_files = store.load_raw(project["id"]), store.versions(project["id"]), artifact_bytes(store, project)
        for tool in ("preview_sketch", "update_sketch"):
            response = client.post(url + "/tools", json={"tool": tool, "expected_version": old_version, "arguments": {"sketch": old_sketch}})
            assert response.status_code == 409 and response.json()["detail"]["code"] == "version_conflict", response.text
            assert store.load_raw(project["id"]) == current_snapshot and store.versions(project["id"]) == current_versions
            assert artifact_bytes(store, project) == current_files
        historical = client.get(f"{url}/versions/{old_version}").json()
        assert store.load_raw(project["id"], old_version) == old_snapshot
        assert artifact_bytes(store, historical) == old_files and old_path.read_bytes() == old_step
        assert_profile_step(client, historical, kind, 20, size)
        exported = client.get(f"{url}/export/json?version={project['current_version']}")
        assert exported.status_code == 200, exported.text
        imported_response = client.post("/api/v1/projects/imports/json", json=exported.json())
        assert imported_response.status_code == 200, imported_response.text
        imported = imported_response.json()
        assert imported["id"] != project["id"] and imported["current_version"] == 1
        assert imported["sketches"][0] == saved
        assert_profile_step(client, imported, kind, 28, new_size, center)
        assert_profile_preview(preview(client, f"/api/v1/projects/{imported['id']}", imported, saved), kind, 28, new_size, center)
        assert store.load_raw(project["id"], old_version) == old_snapshot and old_path.read_bytes() == old_step


def test_invalid_symmetry_roles_counts_values_parameters_and_old_uniqueness_preserve_real_step(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url, path = old_stadium_project(client)
        store = client.app.state.service.store
        snapshot, versions, files, step = store.load_raw(project["id"]), store.versions(project["id"]), artifact_bytes(store, project), path.read_bytes()
        invalids = [symmetry("bad", refs) for refs in (["bottom"], ["bottom", "top"], ["bottom", "top", "anchor", "left"],
            ["bottom", "top", "missing"], ["bottom", "top", "left"], ["bottom", "top", "circle"],
            ["bottom", "top", "bottom"], ["anchor", "anchor", "bottom"], ["circle", "circle", "anchor"])]
        invalids.append(symmetry("bad", ("bottom", "bottom", "anchor"), (0.5, 0.5)))
        for field, value in [("value", 0), ("value", 1), ("value", "NaN"), ("positions", [0, 1, 0]),
                             ("positions", [0]), ("positions", [-0.1, 1]), ("positions", [0, 1.1]),
                             ("positions", ["NaN", 0]), ("positions", [0, "Infinity"])]:
            item = symmetry("bad", ("bottom", "top", "anchor"))
            item[field] = value
            invalids.append(item)
        invalids.extend([{"kind": "distance", "entity_ids": ["bottom", "bottom"], "value": 1},
                         {"kind": "horizontal_distance", "entity_ids": ["bottom", "bottom"], "value": 0},
                         {"kind": "coincident", "entity_ids": ["bottom", "bottom"]}])
        for constraint in invalids:
            sketch = copy.deepcopy(project["sketches"][0])
            sketch["entities"].append({"entity_id": "circle", "type": "circle", "center": [50, 0], "radius": 2, "construction": True})
            sketch["constraints"].append(constraint)
            for tool in ("preview_sketch", "update_sketch"):
                response = client.post(url + "/tools", json={"tool": tool, "expected_version": project["current_version"], "arguments": {"sketch": sketch}})
                assert response.status_code == 422 and response.json()["detail"]["code"] == "invalid_parameters", response.text
                assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
                assert artifact_bytes(store, project) == files and path.read_bytes() == step


@pytest.mark.parametrize("basis_kind", ["point", "line"])
def test_fixed_wrong_symmetry_preview_and_batch_keep_the_whole_project_and_step(tmp_path, basis_kind):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url, path = old_stadium_project(client)
        store = client.app.state.service.store
        snapshot, versions, files, step = store.load_raw(project["id"]), store.versions(project["id"]), artifact_bytes(store, project), path.read_bytes()
        failed = copy.deepcopy(project["sketches"][0])
        basis = (point("basis", (1, 2)) if basis_kind == "point" else
                 {"entity_id": "basis", "type": "line", "start": [1, -2], "end": [5, 1], "construction": True})
        failed["entities"].extend([point("a", (4, 6)), point("b", (9, 11)), basis])
        failed["constraints"].extend([fixed(entity_id) for entity_id in ("a", "b", "basis")])
        failed["constraints"].append(symmetry("wrong-symmetry", ("a", "b", "basis")))
        rejected = preview(client, url, project, failed)
        assert rejected["report"]["status"] == "contradictory", rejected["report"]
        assert rejected["entities"] == [] and rejected["report"]["diagnostics"]
        assert rejected["source_version"] == project["current_version"]
        for tool, arguments in [("update_sketch", {"sketch": failed}), ("apply_design_changes", {"idempotency_key": f"failed-symmetry-{basis_kind}", "changes": [
            {"tool": "update_feature_parameters", "arguments": {"feature_id": "stadium-solid", "parameters": {"length": 8}}},
            {"tool": "update_sketch", "arguments": {"sketch": failed}},
        ]})]:
            response = client.post(url + "/tools", json={"tool": tool, "expected_version": project["current_version"], "arguments": arguments})
            assert response.status_code == 422 and response.json()["detail"]["code"] == "geometry_failure", response.text
            assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
            assert artifact_bytes(store, project) == files and path.read_bytes() == step
