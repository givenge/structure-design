from sketch_fixtures import authored_arc
import copy
import math

import cadquery as cq
import numpy as np
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.cad import build_geometry
from app.domain import Sketch, SketchConstraint
from app.main import create_app
from app.sketch_solver import _arc_dof, _residuals, _translation_jacobian, solve_sketch
from test_sketch_offset import major_arc
from test_sketch_symmetry_references import fixed
from auth_helpers import login
from test_point_datum_references import artifact_bytes
from test_sketch_points_tangent_references import blank_project, preview
from test_topology_references import change


def pattern_sketch(sources, count=3, step=(-25, 20)):
    sources = [{**copy.deepcopy(entity), "entity_id": f"source-{index}", "construction": entity.get("construction", False)}
               for index, entity in enumerate(sources)]
    entities = list(sources)
    for group in range(1, count):
        for source in sources:
            entity = {**copy.deepcopy(source), "entity_id": f"copy-{group}-{source['entity_id']}"}
            for key in ("start", "through", "end", "center"):
                if key in entity:
                    entity[key] = [value + group * shift for value, shift in zip(entity[key], step)]
            if entity["type"] == "arc":
                entity["support_circle"]["center_mm"] = [value + group * shift for value, shift in zip(entity["support_circle"]["center_mm"], step)]
            entities.append(entity)
    return {"sketch_id": "linear-pattern", "name": "关联线性阵列", "plane": "XY", "entities": entities,
            "constraints": [*[fixed(source["entity_id"]) for source in sources],
                            {"constraint_id": "pattern", "kind": "linear_pattern", "entity_ids": [entity["entity_id"] for entity in entities],
                             "pattern": {"source_count": len(sources), "step_mm": list(step)}}]}


def assert_pattern(sketch, fixed_source=True):
    report, wires, edges = solve_sketch(sketch, return_entity_edges=True)
    relation = next(item for item in sketch["constraints"] if item["kind"] == "linear_pattern")
    n = relation["pattern"]["source_count"]
    source_types = {entity["entity_id"]: entity["type"] for entity in sketch["entities"]}
    assert report["status"] == ("fully_constrained" if fixed_source else "underconstrained"), report
    expected_dof = 0 if fixed_source else sum({"line": 4, "arc": 5, "circle": 3}[source_types[key]] for key in relation["entity_ids"][:n])
    assert report["degrees_of_freedom"] == expected_dof and report["redundant_constraints"] == 0, report
    assert report["constraint_count"] == len(sketch["constraints"])
    for group in range(1, len(relation["entity_ids"]) // n):
        shift = np.array([*relation["pattern"]["step_mm"], 0]) * group
        for slot in range(n):
            source_id, copy_id = relation["entity_ids"][slot], relation["entity_ids"][group * n + slot]
            source, target = edges[source_id], edges[copy_id]
            assert target.Length() == pytest.approx(source.Length(), abs=1e-7)
            if source_types[source_id] in ("arc", "circle"):
                assert target.arcCenter().toTuple() == pytest.approx(np.asarray(source.arcCenter().toTuple()) + shift, abs=1e-7)
                assert target.radius() == pytest.approx(source.radius(), abs=1e-7)
            if source_types[source_id] == "arc":
                assert _arc_dof(target)[4] == pytest.approx(_arc_dof(source)[4], abs=1e-7)
            if source_types[source_id] == "line":
                for a, b in ((source.startPoint(), target.startPoint()), (source.endPoint(), target.endPoint())):
                    assert b.toTuple() == pytest.approx(np.asarray(a.toTuple()) + shift, abs=1e-7)
            else:
                for position in (0, 0.2, 0.5, 0.8, 1):
                    assert target.positionAt(position).toTuple() == pytest.approx(np.asarray(source.positionAt(position).toTuple()) + shift, abs=1e-7)
    return report, wires, edges


@pytest.mark.parametrize("source", [
    {"type": "line", "start": [2, 3], "end": [8, 5], "construction": True},
    {"type": "line", "start": [8, 5], "end": [2, 3], "construction": True},
    {"type": "line", "start": [2, 3], "end": [2, -5], "construction": True},
    major_arc(1), major_arc(-1),
    {"type": "circle", "center": [2, 3], "radius": 5, "construction": True},
], ids=["oblique", "reversed", "vertical", "ccw-major", "cw-major", "circle"])
@pytest.mark.parametrize("step", [(20, -3), (-7, 9)])
def test_pattern_geometry_physical_dofs_source_and_step_edits_follow_old_copies(source, step):
    sketch = pattern_sketch([source], step=step)
    original = copy.deepcopy(sketch)
    assert_pattern(sketch)
    assert sketch == original
    edited = copy.deepcopy(sketch)
    for key in ("start", "through", "end", "center"):
        if key in edited["entities"][0]:
            x, y = edited["entities"][0][key]
            edited["entities"][0][key] = [1.1 * (0.6 * x - 0.8 * y) + 2, 1.1 * (0.8 * x + 0.6 * y) - 1]
    if source["type"] == "arc":
        circle = edited["entities"][0]["support_circle"]
        x, y = circle["center_mm"]
        circle["center_mm"] = [1.1 * (0.6 * x - 0.8 * y) + 2, 1.1 * (0.8 * x + 0.6 * y) - 1]
        circle["radius_mm"] *= 1.1
    if source["type"] == "circle":
        edited["entities"][0]["radius"] *= 1.1
    edited["constraints"][-1]["pattern"]["step_mm"] = [-11, 17]
    assert edited["entities"][1:] == original["entities"][1:]
    assert_pattern(edited)
    free = copy.deepcopy(sketch)
    free["constraints"] = free["constraints"][1:]
    assert_pattern(free, fixed_source=False)


@pytest.mark.parametrize("changes", [
    {"pattern": None}, {"pattern": {"source_count": 0, "step_mm": [1, 0]}},
    {"pattern": {"source_count": 33, "step_mm": [1, 0]}},
    {"pattern": {"source_count": "1", "step_mm": [1, 0]}},
    {"pattern": {"source_count": 1, "step_mm": [0, 0]}},
    {"pattern": {"source_count": 1, "step_mm": [1e-9, 0]}},
    {"pattern": {"source_count": 1, "step_mm": [10001, 0]}},
    {"pattern": {"source_count": 1, "step_mm": [0, -10001]}},
    {"pattern": {"source_count": 1, "step_mm": [float("nan"), 0]}},
    {"pattern": {"source_count": 1, "step_mm": [0, float("inf")]}},
    {"pattern": {"source_count": 1, "step_mm": ["1", 0]}},
    {"pattern": {"source_count": 1, "step_mm": [1]}},
    {"pattern": {"source_count": 1, "step_mm": [1, 0], "count": 3}},
    {"pattern": {"source_count": 2, "step_mm": [1, 0]}},
    {"entity_ids": ["a"]}, {"entity_ids": ["a", "a"]},
    {"entity_ids": [f"e-{index}" for index in range(65)]},
    {"value": 1}, {"positions": [0, 1]}, {"driving": False},
])
def test_pattern_contract_rejects_invalid_groups_steps_dimensions_and_reference_relation(changes):
    with pytest.raises(ValidationError):
        SketchConstraint.model_validate({"kind": "linear_pattern", "entity_ids": ["a", "b", "c"],
                                         "pattern": {"source_count": 1, "step_mm": [1, 0]}, **changes})


def test_pattern_contract_limits_and_optional_serialization_do_not_change_ordinary_constraints():
    ordinary = SketchConstraint(kind="fixed", entity_ids=["a"], pattern=None)
    assert ordinary.model_dump() == {"constraint_id": ordinary.constraint_id, "kind": "fixed", "entity_ids": ["a"],
                                     "value": None, "positions": None, "driving": True}
    assert "pattern" not in ordinary.model_dump_json()
    with pytest.raises(ValidationError, match="Only a linear pattern"):
        SketchConstraint(kind="fixed", entity_ids=["a"], pattern={"source_count": 1, "step_mm": [1, 0]})
    for count, n in ((2, 1), (64, 1), (2, 32)):
        relation = SketchConstraint(kind="linear_pattern", entity_ids=[f"e-{index}" for index in range(count * n)],
                                    pattern={"source_count": n, "step_mm": [-10000, 10000]})
        assert relation.model_dump()["pattern"] == {"source_count": n, "step_mm": [-10000, 10000]}
        assert relation.model_dump()["value"] is relation.model_dump()["positions"] is None


def test_pattern_mixed_columns_order_and_missing_source_or_unsupported_type_are_validated():
    sketch = pattern_sketch([{"type": "line", "start": [0, 0], "end": [5, 0], "construction": True},
                             {"type": "circle", "center": [10, 0], "radius": 2, "construction": True}, major_arc(-1)])
    assert_pattern(sketch)
    for column in (0, 1):
        invalid = copy.deepcopy(sketch)
        ids = invalid["constraints"][-1]["entity_ids"]
        ids[3 + column], ids[5] = ids[5], ids[3 + column]
        with pytest.raises(ValidationError, match="matching line, arc or circle"):
            Sketch.model_validate(invalid)
    missing = copy.deepcopy(sketch)
    missing["constraints"][-1]["entity_ids"][0] = "missing"
    with pytest.raises(ValidationError, match="missing entity"):
        Sketch.model_validate(missing)
    point = copy.deepcopy(sketch)
    point["entities"][0] = {"entity_id": "source-0", "type": "point", "position": [0, 0]}
    with pytest.raises(ValidationError, match="matching line, arc or circle"):
        Sketch.model_validate(point)


@pytest.mark.parametrize("length", [1.01e-9, 1e-8, 1e-6])
def test_pattern_legal_short_free_source_retains_four_physical_dofs_and_real_edges(length):
    sketch = pattern_sketch([{"type": "line", "start": [0, 0], "end": [length, 0], "construction": True}], step=(2, 3))
    sketch["constraints"] = sketch["constraints"][1:]
    _, _, edges = assert_pattern(sketch, fixed_source=False)
    assert edges["source-0"].Length() == pytest.approx(length, rel=1e-6)
    invalid = copy.deepcopy(sketch)
    invalid["entities"][0]["end"] = [1e-9, 0]
    with pytest.raises(ValidationError, match="source line cannot be degenerate"):
        Sketch.model_validate(invalid)


def test_pattern_follows_length_and_orientation_dimensions_without_copy_fixed_constraints():
    sketch = pattern_sketch([{"type": "line", "start": [1, 2], "end": [11, 2], "construction": True}], step=(-7, 9))
    sketch["constraints"] = [{"constraint_id": "start", "kind": "fixed_point", "entity_ids": ["source-0"], "value": 0},
                             {"constraint_id": "length", "kind": "length", "entity_ids": ["source-0"], "value": 14},
                             {"constraint_id": "orientation", "kind": "orientation", "entity_ids": ["source-0"], "value": 130},
                             sketch["constraints"][-1]]
    _, _, edges = assert_pattern(sketch)
    angle = math.radians(130)
    assert edges["source-0"].startPoint().toTuple()[:2] == pytest.approx([1, 2], abs=1e-7)
    assert edges["source-0"].endPoint().toTuple()[:2] == pytest.approx(np.array([1, 2]) + 14 * np.array([math.cos(angle), math.sin(angle)]), abs=1e-7)


@pytest.mark.parametrize("geom,width", [("LINE", 4), ("CIRCLE", 5), ("FULL_CIRCLE", 3)])
def test_pattern_analytic_translation_jacobian_matches_finite_difference_and_circle_has_no_seam_dofs(geom, width):
    source = np.array([1., 2., 6., 7.]) if geom == "LINE" else np.array([1., 2., 5., 0.2, -1.5 * math.pi])
    target = source.copy()
    target[:2] += [-7, 9]
    if geom == "LINE":
        target[2:] += [-7, 9]
    elif geom == "CIRCLE":
        target[3] += 2 * math.pi
    entities, geoms = [source, target], [geom, geom]
    flat = np.concatenate(entities)
    constraints = [((0, 1), "Translation", [-7, 9])]
    rows = _translation_jacobian(entities, geoms, (0, 1), [0, len(source)])
    assert rows.shape == (width, len(flat))
    numeric = np.empty_like(rows)
    for column in range(len(flat)):
        plus, minus = flat.copy(), flat.copy()
        plus[column] += 1e-6
        minus[column] -= 1e-6
        numeric[:, column] = (_residuals(plus, entities, geoms, constraints, entities)
                              - _residuals(minus, entities, geoms, constraints, entities)) / 2e-6
    np.testing.assert_allclose(rows, numeric, atol=1e-8)


def test_pattern_conflicting_copy_fixed_constraint_fails_without_mutating_source_or_draft():
    sketch = pattern_sketch([{"type": "circle", "center": [0, 0], "radius": 2, "construction": True}])
    sketch["entities"][1]["center"] = [99, 99]
    sketch["constraints"].append(fixed(sketch["entities"][1]["entity_id"]))
    original = copy.deepcopy(sketch)
    report, wires, edges = solve_sketch(sketch, return_entity_edges=True)
    assert report["status"] == "contradictory" and report["reference_dimensions"] == []
    assert wires == [] and edges == {} and sketch == original


def disjoint_profile(kind, plane="XY", reverse=False, edited=False, count=3):
    z = -4 if reverse else 0
    if kind == "rectangles":
        width, height, step = (12, 6, (24, -3)) if edited else (10, 6, (20, 0))
        corners = [[0, 0], [width, 0], [width, height], [0, height]]
        sources = [{"type": "line", "start": start, "end": end}
                   for start, end in zip(corners, corners[1:] + corners[:1])]
        solids = [cq.Solid.makeBox(width, height, 4, cq.Vector(group * step[0], group * step[1], z))
                  for group in range(count)]
    else:
        x, y, radius, circle_radius, step = (6, 1, 6, 4, (-25, 20)) if edited else (5, 0, 5, 3, (-20, 18))
        sources = [authored_arc({"type": "arc", "start": [x - radius, y], "through": [x, y + radius],
                    "end": [x + radius, y], "construction": True}),
                   {"type": "line", "start": [x + radius, y], "end": [x - radius, y], "construction": True},
                   {"type": "circle", "center": [x, -15], "radius": circle_radius, "construction": True}]
        solids = []
        for group in range(1, count):
            center_x, center_y = x + group * step[0], y + group * step[1]
            cylinder = cq.Solid.makeCylinder(radius, 4, cq.Vector(center_x, center_y, z))
            half = cq.Solid.makeBox(2 * radius, radius, 4, cq.Vector(center_x - radius, center_y, z))
            solids.extend((cylinder.intersect(half),
                           cq.Solid.makeCylinder(circle_radius, 4, cq.Vector(center_x, -15 + group * step[1], z))))
    sketch = pattern_sketch(sources, count=count, step=step)
    if kind != "rectangles":
        for entity in sketch["entities"][len(sources):]:
            entity["construction"] = False
    sketch.update(plane=plane, origin=[7, -11, 13])
    frame = cq.Plane.named(plane, origin=sketch["origin"])
    return sketch, cq.Compound.makeCompound(solids).moved(frame.location)


def assert_profile_preview(result, expected, solids):
    assert result["report"]["status"] == "fully_constrained", result
    assert result["report"]["wire_count"] == result["report"]["closed_wire_count"] == solids, result
    actual = {entity["entity_id"]: entity for entity in result["entities"]}
    assert set(actual) == {entity["entity_id"] for entity in expected["entities"]}
    for entity in expected["entities"]:
        assert actual[entity["entity_id"]]["type"] == entity["type"]
        assert actual[entity["entity_id"]]["construction"] == entity["construction"]
        for key in ("start", "through", "end", "center", "radius"):
            if key in entity:
                assert actual[entity["entity_id"]][key] == pytest.approx(entity[key], abs=1e-6)


def assert_profile_step(client, project, reference, download_path):
    version = project["current_version"]
    path = client.app.state.service.store.artifact_dir(project["id"], version) / "model.step"
    response = client.get(f"/api/v1/projects/{project['id']}/export/step?version={version}")
    assert response.status_code == 200 and response.content == path.read_bytes()
    download_path.write_bytes(response.content)
    shape = cq.importers.importStep(str(download_path)).val()
    assert shape.isValid() and len(shape.Solids()) == len(reference.Solids())
    assert project["geometry"]["design_version"] == version
    assert project["geometry"]["exact"]["solid_count"] == len(reference.Solids())
    assert shape.Volume() == pytest.approx(reference.Volume(), abs=1e-4)
    assert shape.Volume() == pytest.approx(project["geometry"]["exact"]["volume_mm3"], rel=1e-7)
    assert shape.cut(reference).Volume() < 1e-4 and reference.cut(shape).Volume() < 1e-4
    actual, expected = shape.BoundingBox(), reference.BoundingBox()
    assert [actual.xmin, actual.ymin, actual.zmin, actual.xmax, actual.ymax, actual.zmax] == pytest.approx(
        [expected.xmin, expected.ymin, expected.zmin, expected.xmax, expected.ymax, expected.zmax], abs=1e-5)
    references = [item for part in project["geometry"]["parts"] for item in part["topology_refs"]]
    assert all(item["source_status"] == "untracked" and item["source_keys"] == []
               and item["design_version"] == version for item in references)
    return path


@pytest.mark.parametrize("kind,plane,reverse", [("rectangles", "XY", False), ("mixed", "XY", False),
                                               ("rectangles", "XZ", True), ("mixed", "YZ", True)])
def test_pattern_real_api_batch_step_old_copy_edit_reopen_json_history_cas_and_atomic_failures(tmp_path, kind, plane, reverse):
    sketch, reference = disjoint_profile(kind, plane, reverse)
    solid_count = 3 if kind == "rectangles" else 4
    n = sketch["constraints"][-1]["pattern"]["source_count"]
    with TestClient(create_app(tmp_path / "store", build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        store = client.app.state.service.store
        solved = preview(client, url, project, sketch)
        assert solved["source_version"] == project["current_version"]
        assert_profile_preview(solved, sketch, solid_count)
        project = change(client, url, project, "apply_design_changes", {"idempotency_key": "pattern-solid", "changes": [
            {"tool": "create_sketch", "arguments": {"sketch": sketch}},
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": "pattern-solid", "name": "关联阵列拉伸", "type": "extrude",
                "parameters": {"sketch_id": sketch["sketch_id"], "length": 4, "reverse": reverse}, "depends_on": []}}},
        ]})
        assert project["current_version"] == 2
        old_path = assert_profile_step(client, project, reference, tmp_path / "initial.step")
        old_snapshot, old_files, old_version = store.load_raw(project["id"]), artifact_bytes(store, project), project["current_version"]
        expected, new_reference = disjoint_profile(kind, plane, reverse, edited=True)
        edited = copy.deepcopy(expected)
        edited["entities"][n:] = copy.deepcopy(sketch["entities"][n:])
        assert edited["constraints"][:n] == sketch["constraints"][:n]
        solved = preview(client, url, project, edited)
        assert_profile_preview(solved, expected, solid_count)
        assert store.load_raw(project["id"]) == old_snapshot and artifact_bytes(store, project) == old_files
        project = change(client, url, project, "update_sketch", {"sketch": edited})
        assert project["current_version"] == 3
        assert_profile_step(client, project, new_reference, tmp_path / "edited.step")
        assert client.get(url).json()["sketches"] == project["sketches"]
        assert project["sketches"][0]["constraints"] == Sketch.model_validate(edited).model_dump()["constraints"]
        assert store.load_raw(project["id"], old_version) == old_snapshot
        historical = client.get(f"{url}/export/step?version={old_version}")
        assert historical.status_code == 200 and historical.content == old_path.read_bytes() == old_files["model.step"]
        exported = client.get(f"{url}/export/json?version={project['current_version']}")
        assert exported.status_code == 200, exported.text
        imported = client.post("/api/v1/projects/imports/json", json=exported.json())
        assert imported.status_code == 200, imported.text
        assert imported.json()["sketches"][0]["constraints"] == project["sketches"][0]["constraints"]
        assert_profile_step(client, imported.json(), new_reference, tmp_path / "imported.step")
        snapshot, versions, files = store.load_raw(project["id"]), store.versions(project["id"]), artifact_bytes(store, project)
        invalid = copy.deepcopy(edited)
        invalid["constraints"][-1]["pattern"]["step_mm"] = [0, 0]
        incomplete = copy.deepcopy(edited)
        incomplete["constraints"][-1]["entity_ids"] = incomplete["constraints"][-1]["entity_ids"][:n]
        contradictory = copy.deepcopy(edited)
        contradictory["constraints"].append(fixed(edited["entities"][n]["entity_id"]))
        failed_preview = preview(client, url, project, contradictory)
        assert failed_preview["report"]["status"] == "contradictory" and failed_preview["entities"] == []
        overflow = copy.deepcopy(edited)
        overflow["constraints"][-1]["pattern"]["step_mm"] = [10000, 0]
        overflow_preview = preview(client, url, project, overflow)
        assert overflow_preview["report"]["status"] == "invalid_geometry" and overflow_preview["entities"] == []
        overlap = copy.deepcopy(edited)
        overlap["constraints"][-1]["pattern"]["step_mm"] = [1, 0]
        for draft, version, status in ((invalid, project["current_version"], 422), (incomplete, project["current_version"], 422),
                                       (contradictory, project["current_version"], 422), (overflow, project["current_version"], 422),
                                       (overlap, project["current_version"], 422), (edited, old_version, 409)):
            rejected = client.post(url + "/tools", json={"tool": "update_sketch", "expected_version": version, "arguments": {"sketch": draft}})
            assert rejected.status_code == status, rejected.text
            if status == 409:
                assert rejected.json()["detail"]["code"] == "version_conflict"
            assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
            assert artifact_bytes(store, project) == files and old_path.read_bytes() == old_files["model.step"]
        batch = client.post(url + "/tools", json={"tool": "apply_design_changes", "expected_version": project["current_version"],
                                                  "arguments": {"idempotency_key": "invalid-pattern-batch", "changes": [
            {"tool": "update_sketch", "arguments": {"sketch": overlap}},
            {"tool": "update_feature", "arguments": {"feature_id": "pattern-solid", "parameters": {"length": 99}}},
        ]}})
        assert batch.status_code == 422, batch.text
        assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
        assert artifact_bytes(store, project) == files


def test_pattern_real_api_quantity_expansion_and_reduction_keep_surviving_ids_and_remove_linked_constraint(tmp_path):
    sketch, reference = disjoint_profile("rectangles")
    with TestClient(create_app(tmp_path / "store", build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        project = change(client, url, project, "apply_design_changes", {"idempotency_key": "pattern-quantity", "changes": [
            {"tool": "create_sketch", "arguments": {"sketch": sketch}},
            {"tool": "create_feature", "arguments": {"feature": {"feature_id": "pattern-solid", "name": "数量变更拉伸", "type": "extrude",
                "parameters": {"sketch_id": sketch["sketch_id"], "length": 4, "reverse": False}, "depends_on": []}}},
        ]})
        assert_profile_step(client, project, reference, tmp_path / "three.step")
        expanded, four_reference = disjoint_profile("rectangles", count=4)
        assert expanded["entities"][:12] == sketch["entities"]
        expanded["constraints"].append(fixed(expanded["entities"][12]["entity_id"]))
        solved = preview(client, url, project, expanded)
        assert solved["report"]["closed_wire_count"] == 4 and solved["report"]["degrees_of_freedom"] == 0
        project = change(client, url, project, "update_sketch", {"sketch": expanded})
        assert_profile_step(client, project, four_reference, tmp_path / "four.step")
        reduced = copy.deepcopy(expanded)
        removed = {entity["entity_id"] for entity in reduced["entities"][12:]}
        reduced["entities"] = reduced["entities"][:12]
        reduced["constraints"] = [constraint for constraint in reduced["constraints"]
                                  if constraint["kind"] == "linear_pattern" or not removed.intersection(constraint["entity_ids"])]
        reduced["constraints"][-1]["entity_ids"] = reduced["constraints"][-1]["entity_ids"][:12]
        assert reduced == sketch
        project = change(client, url, project, "update_sketch", {"sketch": reduced})
        assert_profile_step(client, project, reference, tmp_path / "reduced.step")
        assert project["sketches"][0]["constraints"] == Sketch.model_validate(sketch).model_dump()["constraints"]
