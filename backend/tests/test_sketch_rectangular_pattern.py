from sketch_fixtures import authored_arc
import copy

import cadquery as cq
import numpy as np
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.cad import build_geometry
from app.domain import Sketch, SketchConstraint
from app.main import create_app
from app.service import TOOL_ARGUMENTS
from app.sketch_solver import _arc_dof, solve_sketch
from auth_helpers import login
from test_point_datum_references import artifact_bytes
from test_sketch_linear_pattern import assert_profile_preview, assert_profile_step
from test_sketch_offset import major_arc
from test_sketch_points_tangent_references import blank_project, preview
from test_sketch_symmetry_references import fixed
from test_topology_references import change


def rectangular_sketch(sources, columns=2, rows=2, step=(20, -17)):
    sources = [{**copy.deepcopy(entity), "entity_id": f"source-{slot}", "construction": entity.get("construction", False)}
               for slot, entity in enumerate(sources)]
    entities = []
    for row in range(rows):
        for column in range(columns):
            if row == column == 0:
                entities.extend(sources)
                continue
            for source in sources:
                entity = {**copy.deepcopy(source), "entity_id": f"copy-{row}-{column}-{source['entity_id']}"}
                for key in ("start", "through", "end", "center"):
                    if key in entity:
                        entity[key] = [entity[key][0] + column * step[0], entity[key][1] + row * step[1]]
                if entity["type"] == "arc":
                    entity["support_circle"]["center_mm"] = [entity["support_circle"]["center_mm"][0] + column * step[0],
                                                            entity["support_circle"]["center_mm"][1] + row * step[1]]
                entities.append(entity)
    return {"sketch_id": "rectangular-pattern", "name": "关联矩形阵列", "plane": "XY", "entities": entities,
            "constraints": [*[fixed(source["entity_id"]) for source in sources],
                            {"constraint_id": "pattern", "kind": "rectangular_pattern", "entity_ids": [entity["entity_id"] for entity in entities],
                             "pattern": {"source_count": len(sources), "column_count": columns, "step_mm": list(step)}}]}


def assert_rectangular_pattern(sketch, fixed_source=True):
    original = copy.deepcopy(sketch)
    report, wires, edges = solve_sketch(sketch, return_entity_edges=True)
    assert sketch == original
    relation = next(item for item in sketch["constraints"] if item["kind"] == "rectangular_pattern")
    n, columns = relation["pattern"]["source_count"], relation["pattern"]["column_count"]
    types = {entity["entity_id"]: entity["type"] for entity in sketch["entities"]}
    assert report["status"] == ("fully_constrained" if fixed_source else "underconstrained"), report
    expected_dof = 0 if fixed_source else sum({"line": 4, "arc": 5, "circle": 3}[types[key]] for key in relation["entity_ids"][:n])
    assert report["degrees_of_freedom"] == expected_dof and report["redundant_constraints"] == 0, report
    assert report["constraint_count"] == len(sketch["constraints"])
    for group in range(1, len(relation["entity_ids"]) // n):
        row, column = divmod(group, columns)
        shift = np.array([column * relation["pattern"]["step_mm"][0], row * relation["pattern"]["step_mm"][1], 0])
        for slot in range(n):
            source_id, copy_id = relation["entity_ids"][slot], relation["entity_ids"][group * n + slot]
            source, target = edges[source_id], edges[copy_id]
            assert target.Length() == pytest.approx(source.Length(), abs=1e-7)
            if types[source_id] in ("arc", "circle"):
                assert target.arcCenter().toTuple() == pytest.approx(np.asarray(source.arcCenter().toTuple()) + shift, abs=1e-7)
                assert target.radius() == pytest.approx(source.radius(), abs=1e-7)
            if types[source_id] == "arc":
                assert _arc_dof(target)[4] == pytest.approx(_arc_dof(source)[4], abs=1e-7)
            if types[source_id] == "line":
                for first, second in ((source.startPoint(), target.startPoint()), (source.endPoint(), target.endPoint())):
                    assert second.toTuple() == pytest.approx(np.asarray(first.toTuple()) + shift, abs=1e-7)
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
@pytest.mark.parametrize("columns,rows,step", [(3, 2, (20, -17)), (1, 3, (0, -17)), (3, 1, (-20, 0))])
def test_rectangular_geometry_single_axes_directed_arcs_old_copy_edits_and_free_physical_dofs(source, columns, rows, step):
    sketch = rectangular_sketch([source], columns, rows, step)
    assert_rectangular_pattern(sketch)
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
    edited["constraints"][-1]["pattern"]["step_mm"] = [-23 if columns > 1 else 0, 19 if rows > 1 else 0]
    assert edited["entities"][1:] == sketch["entities"][1:]
    assert_rectangular_pattern(edited)
    free = copy.deepcopy(sketch)
    free["constraints"] = free["constraints"][1:]
    assert_rectangular_pattern(free, fixed_source=False)


@pytest.mark.parametrize("changes", [
    {"pattern": {"source_count": 0, "column_count": 2, "step_mm": [2, 3]}},
    {"pattern": {"source_count": 33, "column_count": 2, "step_mm": [2, 3]}},
    {"pattern": {"source_count": 1.5, "column_count": 2, "step_mm": [2, 3]}},
    {"pattern": {"source_count": True, "column_count": 2, "step_mm": [2, 3]}},
    {"pattern": {"source_count": "1", "column_count": 2, "step_mm": [2, 3]}},
    {"pattern": {"source_count": 1, "column_count": 0, "step_mm": [2, 3]}},
    {"pattern": {"source_count": 1, "column_count": 65, "step_mm": [2, 3]}},
    {"pattern": {"source_count": 1, "column_count": 2.5, "step_mm": [2, 3]}},
    {"pattern": {"source_count": 1, "column_count": True, "step_mm": [2, 3]}},
    {"pattern": {"source_count": 1, "column_count": "2", "step_mm": [2, 3]}},
    {"pattern": {"source_count": 1, "step_mm": [2, 3]}},
    {"pattern": {"source_count": 1, "column_count": 2, "row_count": 2, "step_mm": [2, 3]}},
    {"pattern": {"source_count": 1, "column_count": 2, "center_mm": [0, 0], "step_degrees": 90}},
    {"pattern": {"source_count": 1, "column_count": 2, "step_mm": [float("nan"), 3]}},
    {"pattern": {"source_count": 1, "column_count": 2, "step_mm": [2, float("inf")]}},
    {"pattern": {"source_count": 1, "column_count": 2, "step_mm": [10000.01, 3]}},
    {"pattern": {"source_count": 1, "column_count": 2, "step_mm": [2, -10000.01]}},
    {"pattern": {"source_count": 1, "column_count": 2, "step_mm": [0, 3]}},
    {"pattern": {"source_count": 1, "column_count": 2, "step_mm": [2, 0]}},
    {"pattern": {"source_count": 1, "column_count": 2, "step_mm": [1e-9, 3]}},
    {"pattern": {"source_count": 1, "column_count": 2, "step_mm": [2, -1e-9]}},
    {"pattern": {"source_count": 1, "column_count": 2, "step_mm": [2, 3, 4]}},
    {"pattern": None}, {"value": 1}, {"positions": [0, 1]}, {"driving": False},
    {"entity_ids": ["a"]}, {"entity_ids": ["a", "a", "c", "d"]}, {"entity_ids": ["a", "b", "c"]},
    {"entity_ids": [f"e-{i}" for i in range(65)]},
    {"pattern": {"source_count": 2, "column_count": 2, "step_mm": [2, 3]}, "entity_ids": ["a", "b", "c", "d", "e", "f"]},
])
def test_rectangular_contract_rejects_strict_parameters_incomplete_rows_duplicate_ids_and_dimensions(changes):
    with pytest.raises(ValidationError):
        SketchConstraint.model_validate({"kind": "rectangular_pattern", "entity_ids": ["a", "b", "c", "d"],
                                         "pattern": {"source_count": 1, "column_count": 2, "step_mm": [2, 3]}, **changes})


def test_rectangular_contract_limits_unused_zero_axes_serialization_and_kind_specific_tool_schemas():
    for groups, n, columns, step in ((64, 1, 64, [-10000, 0]), (64, 1, 1, [0, 10000]),
                                    (64, 1, 8, [-10000, 10000]), (2, 32, 2, [1.01e-9, 0])):
        pattern = {"source_count": n, "column_count": columns, "step_mm": step}
        constraint = SketchConstraint(kind="rectangular_pattern", entity_ids=[f"e-{i}" for i in range(groups * n)], pattern=pattern)
        assert constraint.model_dump()["pattern"] == pattern
        assert SketchConstraint.model_validate_json(constraint.model_dump_json()) == constraint
        assert "row_count" not in constraint.model_dump_json()
    for columns, groups, step in ((1, 4, [0, 2]), (4, 4, [2, 0])):
        relation = SketchConstraint(kind="rectangular_pattern", entity_ids=[f"e-{i}" for i in range(groups)],
                                    pattern={"source_count": 1, "column_count": columns, "step_mm": step})
        invalid = relation.model_dump()
        invalid["pattern"]["column_count"] = 2
        with pytest.raises(ValidationError, match="active axis"):
            SketchConstraint.model_validate(invalid)
    params = {"source_count": 1, "column_count": 2, "step_mm": [2, 3]}
    for kind in ("linear_pattern", "circular_pattern"):
        with pytest.raises(ValidationError, match="matching parameters"):
            SketchConstraint(kind=kind, entity_ids=["a", "b", "c", "d"], pattern=params)
    with pytest.raises(ValidationError, match="Only a linear pattern"):
        SketchConstraint(kind="fixed", entity_ids=["a"], pattern=params)
    assert "pattern" not in SketchConstraint(kind="fixed", entity_ids=["a"], pattern=None).model_dump()
    for tool in ("create_sketch", "update_sketch", "preview_sketch"):
        definitions = TOOL_ARGUMENTS[tool].model_json_schema()["$defs"]
        assert "rectangular_pattern" in definitions["SketchConstraint"]["properties"]["kind"]["enum"]
        assert set(definitions["SketchRectangularPattern"]["properties"]) == {"source_count", "column_count", "step_mm"}
        assert {item.get("$ref") for item in definitions["SketchConstraint"]["properties"]["pattern"]["anyOf"]} >= {
            "#/$defs/SketchLinearPattern", "#/$defs/SketchCircularPattern", "#/$defs/SketchRectangularPattern"}
        arguments = TOOL_ARGUMENTS[tool].model_validate({"sketch": rectangular_sketch([{"type": "circle", "center": [5, 0], "radius": 2}])})
        assert arguments.sketch.constraints[-1].pattern.column_count == 2


def test_rectangular_mixed_source_slots_missing_unsupported_degenerate_and_full_entity_budget():
    sketch = rectangular_sketch([{"type": "line", "start": [0, 0], "end": [5, 0], "construction": True},
                                {"type": "circle", "center": [10, 0], "radius": 2, "construction": True}, major_arc(-1)])
    assert_rectangular_pattern(sketch)
    for kind in ("wrong-column", "missing", "point", "ellipse", "spline", "degenerate"):
        invalid = copy.deepcopy(sketch)
        if kind == "wrong-column":
            ids = invalid["constraints"][-1]["entity_ids"]
            ids[3], ids[4] = ids[4], ids[3]
        elif kind == "missing":
            invalid["constraints"][-1]["entity_ids"][0] = "missing"
        elif kind == "degenerate":
            invalid["entities"][0]["end"] = [5e-10, 0]
        else:
            invalid["entities"][0] = ({"entity_id": "source-0", "type": "point", "position": [0, 0]} if kind == "point" else
                                      {"entity_id": "source-0", "type": "ellipse", "center": [0, 0], "major_radius": 3, "minor_radius": 2} if kind == "ellipse" else
                                      {"entity_id": "source-0", "type": "spline", "control_points": [[0, 0], [1, 0], [1, 1], [0, 1]], "periodic": True})
        with pytest.raises(ValidationError):
            Sketch.model_validate(invalid)
    sources = [{"type": "circle", "center": [4 * i, 0], "radius": 1, "construction": True} for i in range(32)]
    maximum = rectangular_sketch(sources, columns=2, rows=1, step=(200, 0))
    assert len(Sketch.model_validate(maximum).entities) == 64


@pytest.mark.parametrize("length", [1.01e-9, 1e-8, 1e-6])
@pytest.mark.parametrize("fixed_source", [True, False])
def test_rectangular_legal_short_lines_keep_real_edges_and_physical_rank(length, fixed_source):
    sketch = rectangular_sketch([{"type": "line", "start": [0, 0], "end": [length, 0], "construction": True}], step=(2, 3))
    if not fixed_source:
        sketch["constraints"] = sketch["constraints"][1:]
    _, _, edges = assert_rectangular_pattern(sketch, fixed_source=fixed_source)
    for edge in edges.values():
        assert edge.Length() > 1e-9 and edge.Length() == pytest.approx(length, rel=1e-5)


def test_rectangular_dimension_driven_source_redundant_rank_and_conflict_keep_draft():
    sketch = rectangular_sketch([{"type": "line", "start": [1, 2], "end": [11, 2], "construction": True}])
    sketch["constraints"] = [{"constraint_id": "start", "kind": "fixed_point", "entity_ids": ["source-0"], "value": 0},
                             {"constraint_id": "length", "kind": "length", "entity_ids": ["source-0"], "value": 14},
                             {"constraint_id": "orientation", "kind": "orientation", "entity_ids": ["source-0"], "value": 130},
                             sketch["constraints"][-1]]
    _, _, edges = assert_rectangular_pattern(sketch)
    assert edges["source-0"].Length() == pytest.approx(14, abs=1e-7)
    circle = rectangular_sketch([{"type": "circle", "center": [5, 0], "radius": 2, "construction": True}])
    circle["constraints"].append({**copy.deepcopy(circle["constraints"][-1]), "constraint_id": "redundant"})
    report, _, _ = solve_sketch(circle, return_entity_edges=True)
    assert report["status"] == "overconstrained" and report["degrees_of_freedom"] == 0 and report["redundant_constraints"] == 9
    circle["constraints"].pop()
    circle["entities"][1]["center"] = [99, 99]
    circle["constraints"].append(fixed(circle["entities"][1]["entity_id"]))
    original = copy.deepcopy(circle)
    report, wires, edges = solve_sketch(circle, return_entity_edges=True)
    assert report["status"] == "contradictory" and report["reference_dimensions"] == []
    assert wires == [] and edges == {} and circle == original


@pytest.mark.parametrize("start", [(0, 0), (22, 3)])
@pytest.mark.parametrize("failure", ["source-dimension", "copy-dimension", "fixed-copy"])
def test_rectangular_source_copy_actual_and_length_target_gates_reject_without_draft_mutation(start, failure):
    length = 1 if failure == "source-dimension" else 1e-8
    sketch = rectangular_sketch([{"type": "line", "start": list(start), "end": [start[0] + length, start[1]], "construction": True}], step=(2, 3))
    source_id, copy_id = sketch["entities"][0]["entity_id"], sketch["entities"][1]["entity_id"]
    if failure == "source-dimension":
        sketch["constraints"] = [constraint for constraint in sketch["constraints"] if constraint["entity_ids"] != [source_id]]
        sketch["constraints"].extend((
            {"constraint_id": "source-start", "kind": "fixed_point", "entity_ids": [source_id], "value": 0},
            {"constraint_id": "source-length", "kind": "length", "entity_ids": [source_id], "value": 5e-10},
        ))
    elif failure == "copy-dimension":
        sketch["constraints"].append({"constraint_id": "copy-length", "kind": "length", "entity_ids": [copy_id], "value": 5e-10})
    else:
        target = sketch["entities"][1]
        target["end"] = [target["start"][0] + 5e-10, target["start"][1]]
        sketch["constraints"].append(fixed(copy_id))
    original = copy.deepcopy(sketch)
    report, wires, edges = solve_sketch(sketch, return_entity_edges=True)
    assert report["status"] == "invalid_geometry" and report["reference_dimensions"] == [], report
    assert any("阵列源直线" in item for item in report["diagnostics"])
    assert wires == [] and edges == {} and sketch == original


def disjoint_rectangular_profile(kind, plane="XY", reverse=False, edited=False, columns=2, rows=2):
    z = -4 if reverse else 0
    if kind == "rectangles":
        x, y, width, height, step = (-2, 7, 8, 5, (24, -21)) if edited else (2, 3, 6, 4, (20, -15))
        corners = [[x, y], [x + width, y], [x + width, y + height], [x, y + height]]
        sources = [{"type": "line", "start": first, "end": second} for first, second in zip(corners, corners[1:] + corners[:1])]
        shapes = [cq.Solid.makeBox(width, height, 4, cq.Vector(x, y, z))]
    else:
        x, y, radius, circle_radius, step = (4, 2, 4, 3, (-40, 30)) if edited else (2, 0, 3, 2, (-30, 25))
        sources = [authored_arc({"type": "arc", "start": [x - radius, y], "through": [x, y + radius], "end": [x + radius, y], "construction": True}),
                   {"type": "line", "start": [x + radius, y], "end": [x - radius, y], "construction": True},
                   {"type": "circle", "center": [x + 13, y - 8], "radius": circle_radius, "construction": True}]
        half = cq.Solid.makeCylinder(radius, 4, cq.Vector(x, y, z)).intersect(
            cq.Solid.makeBox(2 * radius, radius, 4, cq.Vector(x - radius, y, z)))
        shapes = [half, cq.Solid.makeCylinder(circle_radius, 4, cq.Vector(x + 13, y - 8, z))]
    solids = [shape.translate((column * step[0], row * step[1], 0))
              for row in range(rows) for column in range(columns)
              if kind == "rectangles" or row or column for shape in shapes]
    sketch = rectangular_sketch(sources, columns, rows, step)
    if kind != "rectangles":
        for entity in sketch["entities"][len(sources):]:
            entity["construction"] = False
    sketch.update(plane=plane, origin=[7, -11, 13])
    return sketch, cq.Compound.makeCompound(solids).moved(cq.Plane.named(plane, origin=sketch["origin"]).location)


@pytest.mark.parametrize("kind,plane,reverse", [("rectangles", "XY", False), ("mixed", "XY", False),
                                               ("rectangles", "XZ", True), ("mixed", "YZ", True)])
def test_rectangular_real_api_batch_source_steps_old_copies_step_json_history_cas_and_atomic_failures(tmp_path, kind, plane, reverse):
    sketch, reference = disjoint_rectangular_profile(kind, plane, reverse)
    solids = 4 if kind == "rectangles" else 6
    n = sketch["constraints"][-1]["pattern"]["source_count"]
    with TestClient(create_app(tmp_path / "store", build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        store = client.app.state.service.store
        result = preview(client, url, project, sketch)
        assert result["source_version"] == project["current_version"]
        assert_profile_preview(result, sketch, solids)
        project = change(client, url, project, "apply_design_changes", {"idempotency_key": "rectangular-solid", "changes": [
            {"tool": "create_sketch", "arguments": {"sketch": sketch}},
            {"tool": "create_feature", "arguments": {"feature": {"feature_id": "pattern-solid", "name": "矩形阵列拉伸", "type": "extrude",
                "parameters": {"sketch_id": sketch["sketch_id"], "length": 4, "reverse": reverse}, "depends_on": []}}},
        ]})
        assert project["current_version"] == 2
        old_path = assert_profile_step(client, project, reference, tmp_path / "initial.step")
        old_snapshot, old_files, old_version = store.load_raw(project["id"]), artifact_bytes(store, project), project["current_version"]
        expected, new_reference = disjoint_rectangular_profile(kind, plane, reverse, edited=True)
        edited = copy.deepcopy(expected)
        edited["entities"][n:] = copy.deepcopy(sketch["entities"][n:])
        assert edited["constraints"][:n] == sketch["constraints"][:n]
        assert_profile_preview(preview(client, url, project, edited), expected, solids)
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
        assert exported.status_code == 200
        imported = client.post("/api/v1/projects/imports/json", json=exported.json())
        assert imported.status_code == 200, imported.text
        assert imported.json()["sketches"][0]["constraints"] == project["sketches"][0]["constraints"]
        assert_profile_step(client, imported.json(), new_reference, tmp_path / "imported.step")
        snapshot, versions, files = store.load_raw(project["id"]), store.versions(project["id"]), artifact_bytes(store, project)
        invalid = copy.deepcopy(edited)
        invalid["constraints"][-1]["pattern"]["step_mm"][0] = 0
        incomplete = copy.deepcopy(edited)
        incomplete["constraints"][-1]["entity_ids"] = incomplete["constraints"][-1]["entity_ids"][:-n]
        mixed_parameters = copy.deepcopy(edited)
        mixed_parameters["constraints"][-1]["pattern"].pop("column_count")
        contradictory = copy.deepcopy(edited)
        contradictory["constraints"].append(fixed(edited["entities"][n]["entity_id"]))
        assert preview(client, url, project, contradictory)["report"]["status"] == "contradictory"
        overflow = copy.deepcopy(edited)
        overflow["constraints"][-1]["pattern"]["step_mm"] = [10000, 10000]
        assert preview(client, url, project, overflow)["report"]["status"] == "invalid_geometry"
        overlap = copy.deepcopy(edited)
        overlap["constraints"][-1]["pattern"]["step_mm"][0] = 1
        shrink = copy.deepcopy(edited)
        shrink_id = "source-0" if kind == "rectangles" else "source-1"
        shrink["constraints"] = [constraint for constraint in shrink["constraints"] if constraint["entity_ids"] != [shrink_id]]
        shrink["constraints"].extend((
            {"constraint_id": "shrink-start", "kind": "fixed_point", "entity_ids": [shrink_id], "value": 0},
            {"constraint_id": "shrink-length", "kind": "length", "entity_ids": [shrink_id], "value": 5e-10},
        ))
        shrink_result = preview(client, url, project, shrink)
        assert shrink_result["report"]["status"] == "invalid_geometry" and shrink_result["entities"] == []
        assert any("阵列源直线" in item for item in shrink_result["report"]["diagnostics"])
        for draft, version, status in ((invalid, project["current_version"], 422), (incomplete, project["current_version"], 422),
                                       (mixed_parameters, project["current_version"], 422), (contradictory, project["current_version"], 422),
                                       (overflow, project["current_version"], 422), (overlap, project["current_version"], 422),
                                       (shrink, project["current_version"], 422), (edited, old_version, 409)):
            rejected = client.post(url + "/tools", json={"tool": "update_sketch", "expected_version": version, "arguments": {"sketch": draft}})
            assert rejected.status_code == status, rejected.text
            if status == 409:
                assert rejected.json()["detail"]["code"] == "version_conflict"
            assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
            assert artifact_bytes(store, project) == files and old_path.read_bytes() == old_files["model.step"]
        batch = client.post(url + "/tools", json={"tool": "apply_design_changes", "expected_version": project["current_version"],
                                                  "arguments": {"idempotency_key": "invalid-rectangular-batch", "changes": [
            {"tool": "update_sketch", "arguments": {"sketch": overlap}},
            {"tool": "update_feature", "arguments": {"feature_id": "pattern-solid", "parameters": {"length": 99}}},
        ]}})
        assert batch.status_code == 422, batch.text
        assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
        assert artifact_bytes(store, project) == files


def test_rectangular_real_api_grid_resize_preserves_cell_ids_instead_of_flat_indices_and_linked_constraints(tmp_path):
    sketch, reference = disjoint_rectangular_profile("rectangles")
    with TestClient(create_app(tmp_path / "store", build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        project = change(client, url, project, "apply_design_changes", {"idempotency_key": "rectangular-grid", "changes": [
            {"tool": "create_sketch", "arguments": {"sketch": sketch}},
            {"tool": "create_feature", "arguments": {"feature": {"feature_id": "pattern-solid", "name": "网格变更拉伸", "type": "extrude",
                "parameters": {"sketch_id": sketch["sketch_id"], "length": 4, "reverse": False}, "depends_on": []}}},
        ]})
        assert_profile_step(client, project, reference, tmp_path / "two-by-two.step")
        expanded, expanded_reference = disjoint_rectangular_profile("rectangles", columns=3, rows=2)
        old_by_id = {entity["entity_id"]: entity for entity in sketch["entities"]}
        assert {entity["entity_id"]: entity for entity in expanded["entities"] if entity["entity_id"] in old_by_id} == old_by_id
        removed_id = "copy-0-2-source-0"
        retained_id = "copy-1-0-source-0"
        expanded["constraints"].extend((fixed(removed_id), fixed(retained_id)))
        solved = preview(client, url, project, expanded)
        assert solved["report"]["closed_wire_count"] == 6 and solved["report"]["degrees_of_freedom"] == 0
        assert solved["report"]["status"] == "overconstrained" and solved["report"]["redundant_constraints"] == 8
        project = change(client, url, project, "update_sketch", {"sketch": expanded})
        assert_profile_step(client, project, expanded_reference, tmp_path / "three-by-two.step")
        resized, resized_reference = disjoint_rectangular_profile("rectangles", columns=2, rows=3)
        expanded_by_id = {entity["entity_id"]: entity for entity in expanded["entities"]}
        for entity in resized["entities"]:
            if entity["entity_id"] in expanded_by_id:
                assert entity == expanded_by_id[entity["entity_id"]]
        surviving = {entity["entity_id"] for entity in resized["entities"]}
        resized["constraints"] = [constraint for constraint in expanded["constraints"]
                                  if constraint["kind"] != "rectangular_pattern" and set(constraint["entity_ids"]).issubset(surviving)] + [resized["constraints"][-1]]
        assert removed_id not in surviving and retained_id in surviving
        assert any(constraint["entity_ids"] == [retained_id] for constraint in resized["constraints"])
        assert all(removed_id not in constraint["entity_ids"] for constraint in resized["constraints"])
        relation = resized["constraints"][-1]
        assert relation["entity_ids"][8] == retained_id and expanded["constraints"][-3]["entity_ids"][12] == retained_id
        solved = preview(client, url, project, resized)
        assert solved["report"]["closed_wire_count"] == 6 and solved["report"]["degrees_of_freedom"] == 0
        assert solved["report"]["status"] == "overconstrained" and solved["report"]["redundant_constraints"] == 4
        project = change(client, url, project, "update_sketch", {"sketch": resized})
        assert_profile_step(client, project, resized_reference, tmp_path / "two-by-three.step")
        assert project["sketches"][0]["constraints"] == Sketch.model_validate(resized).model_dump()["constraints"]
