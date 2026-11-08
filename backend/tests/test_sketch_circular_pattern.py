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
from app.service import TOOL_ARGUMENTS
from app.sketch_solver import _arc_dof, _residuals, _rotation_jacobian, solve_sketch
from auth_helpers import login
from test_point_datum_references import artifact_bytes
from test_sketch_linear_pattern import assert_profile_preview, assert_profile_step
from test_sketch_offset import major_arc
from test_sketch_points_tangent_references import blank_project, preview
from test_sketch_symmetry_references import fixed
from test_topology_references import change


def circular_sketch(sources, count=3, center=(0, 0), step=120):
    sources = [{**copy.deepcopy(entity), "entity_id": f"source-{index}", "construction": entity.get("construction", False)}
               for index, entity in enumerate(sources)]
    entities = list(sources)
    for group in range(1, count):
        angle = math.radians(group * step)
        rotation = np.array([[math.cos(angle), -math.sin(angle)], [math.sin(angle), math.cos(angle)]])
        for source in sources:
            entity = {**copy.deepcopy(source), "entity_id": f"copy-{group}-{source['entity_id']}"}
            for key in ("start", "through", "end", "center"):
                if key in entity:
                    entity[key] = (rotation @ (np.array(entity[key]) - center) + center).tolist()
            if entity["type"] == "arc":
                entity["support_circle"]["center_mm"] = (rotation @ (np.array(entity["support_circle"]["center_mm"]) - center) + center).tolist()
            entities.append(entity)
    return {"sketch_id": "circular-pattern", "name": "关联圆周阵列", "plane": "XY", "entities": entities,
            "constraints": [*[fixed(source["entity_id"]) for source in sources],
                            {"constraint_id": "pattern", "kind": "circular_pattern", "entity_ids": [entity["entity_id"] for entity in entities],
                             "pattern": {"source_count": len(sources), "center_mm": list(center), "step_degrees": step}}]}


def assert_circular_pattern(sketch, fixed_source=True):
    original = copy.deepcopy(sketch)
    report, wires, edges = solve_sketch(sketch, return_entity_edges=True)
    assert sketch == original
    relation = next(item for item in sketch["constraints"] if item["kind"] == "circular_pattern")
    n = relation["pattern"]["source_count"]
    source_types = {entity["entity_id"]: entity["type"] for entity in sketch["entities"]}
    assert report["status"] == ("fully_constrained" if fixed_source else "underconstrained"), report
    expected_dof = 0 if fixed_source else sum({"line": 4, "arc": 5, "circle": 3}[source_types[key]] for key in relation["entity_ids"][:n])
    assert report["degrees_of_freedom"] == expected_dof and report["redundant_constraints"] == 0, report
    assert report["constraint_count"] == len(sketch["constraints"])
    center = (*relation["pattern"]["center_mm"], 0)
    for group in range(1, len(relation["entity_ids"]) // n):
        for slot in range(n):
            source_id, copy_id = relation["entity_ids"][slot], relation["entity_ids"][group * n + slot]
            source, target = edges[source_id], edges[copy_id]
            expected = source.rotate(center, (center[0], center[1], 1), group * relation["pattern"]["step_degrees"])
            assert target.Length() == pytest.approx(source.Length(), abs=1e-7)
            if source_types[source_id] in ("arc", "circle"):
                assert target.arcCenter().toTuple() == pytest.approx(expected.arcCenter().toTuple(), abs=1e-7)
                assert target.radius() == pytest.approx(expected.radius(), abs=1e-7)
            if source_types[source_id] == "arc":
                assert _arc_dof(target)[4] == pytest.approx(_arc_dof(source)[4], abs=1e-7)
            if source_types[source_id] in ("line", "arc"):
                assert target.startPoint().toTuple() == pytest.approx(expected.startPoint().toTuple(), abs=1e-7)
                assert target.endPoint().toTuple() == pytest.approx(expected.endPoint().toTuple(), abs=1e-7)
            if source_types[source_id] == "arc":
                for position in (0.2, 0.5, 0.8):
                    assert target.positionAt(position).toTuple() == pytest.approx(expected.positionAt(position).toTuple(), abs=1e-7)
    return report, wires, edges


@pytest.mark.parametrize("source", [
    {"type": "line", "start": [2, 3], "end": [8, 5], "construction": True},
    {"type": "line", "start": [8, 5], "end": [2, 3], "construction": True},
    major_arc(1), major_arc(-1),
    {"type": "circle", "center": [2, 3], "radius": 5, "construction": True},
], ids=["oblique", "reversed", "ccw-major", "cw-major", "circle"])
@pytest.mark.parametrize("step", [115, -145])
def test_circular_geometry_source_center_step_edits_follow_old_copies_and_free_physical_dofs(source, step):
    sketch = circular_sketch([source], center=(-4, 7), step=step)
    assert_circular_pattern(sketch)
    edited = copy.deepcopy(sketch)
    for key in ("start", "through", "end", "center"):
        if key in edited["entities"][0]:
            edited["entities"][0][key] = [value * 1.1 + shift for value, shift in zip(edited["entities"][0][key], (3, -2))]
    if source["type"] == "arc":
        circle = edited["entities"][0]["support_circle"]
        circle["center_mm"] = [value * 1.1 + shift for value, shift in zip(circle["center_mm"], (3, -2))]
        circle["radius_mm"] *= 1.1
    if source["type"] == "circle":
        edited["entities"][0]["radius"] *= 1.1
    edited["constraints"][-1]["pattern"].update(center_mm=[5, -3], step_degrees=-100)
    assert edited["entities"][1:] == sketch["entities"][1:]
    assert_circular_pattern(edited)
    free = copy.deepcopy(sketch)
    free["constraints"] = free["constraints"][1:]
    assert_circular_pattern(free, fixed_source=False)


@pytest.mark.parametrize("changes", [
    {"pattern": None}, {"pattern": {"source_count": 0, "center_mm": [0, 0], "step_degrees": 90}},
    {"pattern": {"source_count": True, "center_mm": [0, 0], "step_degrees": 90}},
    {"pattern": {"source_count": 1.0, "center_mm": [0, 0], "step_degrees": 90}},
    {"pattern": {"source_count": 33, "center_mm": [0, 0], "step_degrees": 90}},
    {"pattern": {"source_count": 2, "center_mm": [0, 0], "step_degrees": 90}},
    {"pattern": {"source_count": 1, "center_mm": [0], "step_degrees": 90}},
    {"pattern": {"source_count": 1, "center_mm": [10001, 0], "step_degrees": 90}},
    {"pattern": {"source_count": 1, "center_mm": [0, math.inf], "step_degrees": 90}},
    {"pattern": {"source_count": 1, "center_mm": [False, 0], "step_degrees": 90}},
    *[{"pattern": {"source_count": 1, "center_mm": [0, 0], "step_degrees": value}} for value in
      (0, 360, -360, 720, math.nan, math.inf, True, "90", 1e-10)],
    {"pattern": {"source_count": 1, "center_mm": [0, 0], "step_degrees": 90, "step_mm": [1, 0]}},
    {"pattern": {"source_count": 1, "step_mm": [1, 0]}},
    {"entity_ids": ["a"]}, {"entity_ids": ["a", "a", "c"]},
    {"entity_ids": [f"e-{index}" for index in range(65)]},
    {"positions": [0, 1]}, {"value": 90}, {"driving": False},
])
def test_circular_contract_rejects_strict_parameters_incomplete_duplicate_groups_mixed_parameters(changes):
    with pytest.raises(ValidationError):
        SketchConstraint.model_validate({"kind": "circular_pattern", "entity_ids": ["a", "b", "c"],
                                         "pattern": {"source_count": 1, "center_mm": [0, 0], "step_degrees": 90}, **changes})


def test_circular_contract_modulo_angle_uniqueness_unwrapped_span_limits_and_serialization():
    for count, step in ((3, 180), (4, 120), (6, -72), (64, 10), (3, 180 + 1e-11)):
        with pytest.raises(ValidationError, match="distinct rotation angles"):
            SketchConstraint(kind="circular_pattern", entity_ids=[f"e-{i}" for i in range(count)],
                             pattern={"source_count": 1, "center_mm": [0, 0], "step_degrees": step})
    for count, n, step in ((2, 1, 180), (64, 1, 360 / 64), (64, 1, 119), (2, 32, -359)):
        constraint = SketchConstraint(kind="circular_pattern", entity_ids=[f"e-{i}" for i in range(count * n)],
                                      pattern={"source_count": n, "center_mm": [-10000, 10000], "step_degrees": step})
        assert constraint.model_dump()["pattern"] == {"source_count": n, "center_mm": [-10000, 10000], "step_degrees": step}
        assert SketchConstraint.model_validate_json(constraint.model_dump_json()) == constraint
    params = {"source_count": 1, "center_mm": [0, 0], "step_degrees": 90}
    with pytest.raises(ValidationError, match="matching parameters"):
        SketchConstraint(kind="linear_pattern", entity_ids=["a", "b"], pattern=params)
    with pytest.raises(ValidationError, match="Only a linear pattern"):
        SketchConstraint(kind="fixed", entity_ids=["a"], pattern=params)
    assert "pattern" not in SketchConstraint(kind="fixed", entity_ids=["a"], pattern=None).model_dump()
    for tool in ("create_sketch", "update_sketch", "preview_sketch"):
        schema = TOOL_ARGUMENTS[tool].model_json_schema()
        definitions = schema["$defs"]
        assert "circular_pattern" in definitions["SketchConstraint"]["properties"]["kind"]["enum"]
        assert {item.get("$ref") for item in definitions["SketchConstraint"]["properties"]["pattern"]["anyOf"]} >= {
            "#/$defs/SketchLinearPattern", "#/$defs/SketchCircularPattern"}
        assert set(definitions["SketchCircularPattern"]["properties"]) == {"source_count", "center_mm", "step_degrees"}
        args = TOOL_ARGUMENTS[tool].model_validate({"sketch": circular_sketch([{"type": "circle", "center": [5, 0], "radius": 2}])})
        assert args.sketch.constraints[-1].pattern.step_degrees == 120


def test_circular_mixed_columns_missing_unsupported_and_degenerate_source_validation():
    sketch = circular_sketch([{"type": "line", "start": [0, 0], "end": [5, 0], "construction": True},
                              {"type": "circle", "center": [10, 0], "radius": 2, "construction": True}, major_arc(-1)])
    assert_circular_pattern(sketch)
    sketch["constraints"] = sketch["constraints"][3:]
    assert_circular_pattern(sketch, fixed_source=False)
    for kind in ("point", "ellipse", "spline", "wrong-column", "missing", "degenerate"):
        invalid = copy.deepcopy(sketch)
        if kind == "wrong-column":
            invalid["constraints"][-1]["entity_ids"][3:6] = invalid["constraints"][-1]["entity_ids"][3:6][::-1]
        elif kind == "missing":
            invalid["constraints"][-1]["entity_ids"][0] = "missing"
        elif kind == "degenerate":
            invalid["entities"][0]["end"] = [1e-9, 0]
        else:
            entities = {"point": {"type": "point", "position": [0, 0]},
                        "ellipse": {"type": "ellipse", "center": [0, 0], "major_radius": 5, "minor_radius": 2},
                        "spline": {"type": "spline", "control_points": [[0, 0], [5, 0], [5, 5], [0, 5]]}}
            invalid["entities"][0] = {"entity_id": "source-0", **entities[kind]}
        with pytest.raises(ValidationError):
            Sketch.model_validate(invalid)


@pytest.mark.parametrize("length", [1.01e-9, 1e-8, 1e-6])
@pytest.mark.parametrize("fixed_source", [True, False])
def test_circular_legal_short_sources_have_real_edges_and_exact_physical_rank(length, fixed_source):
    sketch = circular_sketch([{"type": "line", "start": [0, 0], "end": [length, 0], "construction": True}], step=90)
    if not fixed_source:
        sketch["constraints"] = sketch["constraints"][1:]
    _, _, edges = assert_circular_pattern(sketch, fixed_source=fixed_source)
    for edge in edges.values():
        assert edge.Length() == pytest.approx(length, rel=1e-6)


@pytest.mark.parametrize("geom,width", [("LINE", 4), ("CIRCLE", 5), ("FULL_CIRCLE", 3)])
def test_circular_analytic_rotation_jacobian_matches_numeric_without_circle_seam_dofs(geom, width):
    angle, center = 1.1, np.array([-4, 7])
    rotation = np.array([[math.cos(angle), -math.sin(angle)], [math.sin(angle), math.cos(angle)]])
    source = np.array([1., 2., 6., 7.]) if geom == "LINE" else np.array([1., 2., 5., 0.2, -1.5 * math.pi])
    target = source.copy()
    if geom == "LINE":
        target = ((source.reshape(2, 2) - center) @ rotation.T + center).reshape(-1)
    else:
        target[:2] = rotation @ (source[:2] - center) + center
        target[3] -= angle
    entities, geoms = [source, target], [geom, geom]
    flat, value = np.concatenate(entities), (center, rotation, angle)
    rows = _rotation_jacobian(entities, geoms, (0, 1), value, [0, len(source)])
    assert rows.shape == (width, len(flat))
    numeric = np.empty_like(rows)
    for column in range(len(flat)):
        plus, minus = flat.copy(), flat.copy()
        plus[column] += 1e-6
        minus[column] -= 1e-6
        numeric[:, column] = (_residuals(plus, entities, geoms, [((0, 1), "Rotation", value)], entities)
                              - _residuals(minus, entities, geoms, [((0, 1), "Rotation", value)], entities)) / 2e-6
    np.testing.assert_allclose(rows, numeric, atol=1e-8)


def test_circular_dimension_driven_source_conflicts_and_redundant_rows_keep_original_draft():
    sketch = circular_sketch([{"type": "line", "start": [1, 2], "end": [11, 2], "construction": True}], step=-115)
    sketch["constraints"] = [{"constraint_id": "start", "kind": "fixed_point", "entity_ids": ["source-0"], "value": 0},
                             {"constraint_id": "length", "kind": "length", "entity_ids": ["source-0"], "value": 14},
                             {"constraint_id": "orientation", "kind": "orientation", "entity_ids": ["source-0"], "value": 130},
                             sketch["constraints"][-1]]
    _, _, edges = assert_circular_pattern(sketch)
    assert edges["source-0"].Length() == pytest.approx(14, abs=1e-7)
    circle = circular_sketch([{"type": "circle", "center": [5, 0], "radius": 2, "construction": True}])
    duplicate = {**copy.deepcopy(circle["constraints"][-1]), "constraint_id": "redundant"}
    circle["constraints"].append(duplicate)
    report, _, _ = solve_sketch(circle, return_entity_edges=True)
    assert report["status"] == "overconstrained" and report["degrees_of_freedom"] == 0 and report["redundant_constraints"] == 6
    circle["constraints"].pop()
    circle["entities"][1]["center"] = [99, 99]
    circle["constraints"].append(fixed(circle["entities"][1]["entity_id"]))
    original = copy.deepcopy(circle)
    report, wires, edges = solve_sketch(circle, return_entity_edges=True)
    assert report["status"] == "contradictory" and report["reference_dimensions"] == []
    assert wires == [] and edges == {} and circle == original


@pytest.mark.parametrize("kind", ["circular_pattern", "linear_pattern"])
@pytest.mark.parametrize("start", [(0, 0), (22, 3)])
def test_pattern_dimension_shrink_cannot_accept_a_solved_source_below_the_length_gate(kind, start):
    sketch = circular_sketch([{"type": "line", "start": list(start), "end": [start[0] + 1, start[1]], "construction": True}], count=2, step=90)
    relation = sketch["constraints"][-1]
    if kind == "linear_pattern":
        relation.update(kind=kind, pattern={"source_count": 1, "step_mm": [2, 0]})
        sketch["entities"][1].update(start=[start[0] + 2, start[1]], end=[start[0] + 3, start[1]])
    sketch["constraints"] = [{"constraint_id": "start", "kind": "fixed_point", "entity_ids": ["source-0"], "value": 0},
                             {"constraint_id": "length", "kind": "length", "entity_ids": ["source-0"], "value": 5e-10},
                             {"constraint_id": "orientation", "kind": "orientation", "entity_ids": ["source-0"], "value": 0},
                             relation]
    original = copy.deepcopy(sketch)
    report, wires, edges = solve_sketch(sketch, return_entity_edges=True)
    assert report["status"] == "invalid_geometry" and report["reference_dimensions"] == []
    assert wires == [] and edges == {} and sketch == original


@pytest.mark.parametrize("kind", ["circular_pattern", "linear_pattern"])
def test_pattern_copy_length_target_below_source_gate_is_rejected_despite_small_absolute_residual(kind):
    sketch = circular_sketch([{"type": "line", "start": [0, 0], "end": [1e-8, 0], "construction": True}], count=2, step=90)
    if kind == "linear_pattern":
        sketch["constraints"][-1].update(kind=kind, pattern={"source_count": 1, "step_mm": [2, 0]})
        sketch["entities"][1].update(start=[2, 0], end=[2 + 1e-8, 0])
    sketch["constraints"].append({"constraint_id": "copy-length", "kind": "length", "entity_ids": ["copy-1-source-0"], "value": 5e-10})
    original = copy.deepcopy(sketch)
    report, wires, edges = solve_sketch(sketch, return_entity_edges=True)
    assert report["status"] == "invalid_geometry" and report["reference_dimensions"] == []
    assert wires == [] and edges == {} and sketch == original


@pytest.mark.parametrize("kind", ["circular_pattern", "linear_pattern"])
def test_pattern_fixed_copy_below_length_gate_cannot_pass_by_absolute_residual_tolerance(kind):
    sketch = circular_sketch([{"type": "line", "start": [0, 0], "end": [1.01e-9, 0], "construction": True}], count=2, step=90)
    if kind == "linear_pattern":
        sketch["constraints"][-1].update(kind=kind, pattern={"source_count": 1, "step_mm": [2, 0]})
        sketch["entities"][1].update(start=[2, 0], end=[2 + 0.9e-9, 0])
    else:
        sketch["entities"][1].update(start=[0, 0], end=[0, 0.9e-9])
    sketch["constraints"].append(fixed("copy-1-source-0"))
    original = copy.deepcopy(sketch)
    report, wires, edges = solve_sketch(sketch, return_entity_edges=True)
    assert report["status"] == "invalid_geometry" and report["reference_dimensions"] == []
    assert wires == [] and edges == {} and sketch == original


def disjoint_circular_profile(kind, plane="XY", reverse=False, edited=False, count=3):
    z = -4 if reverse else 0
    center, step = ((3, -4), -100) if edited else ((0, 0), 100)
    if kind == "rectangles":
        x, y, width, height = (22, 3, 8, 5) if edited else (18, -2, 6, 4)
        corners = [[x, y], [x + width, y], [x + width, y + height], [x, y + height]]
        sources = [{"type": "line", "start": start, "end": end} for start, end in zip(corners, corners[1:] + corners[:1])]
        shape = cq.Solid.makeBox(width, height, 4, cq.Vector(x, y, z))
        solids = [shape.rotate((*center, 0), (*center, 1), group * step) for group in range(count)]
    else:
        x, y, radius, circle_radius = (20, 2, 4, 3) if edited else (18, 0, 3, 2)
        sources = [authored_arc({"type": "arc", "start": [x - radius, y], "through": [x, y + radius], "end": [x + radius, y], "construction": True}),
                   {"type": "line", "start": [x + radius, y], "end": [x - radius, y], "construction": True},
                   {"type": "circle", "center": [x + 10, y - 4], "radius": circle_radius, "construction": True}]
        half = cq.Solid.makeCylinder(radius, 4, cq.Vector(x, y, z)).intersect(
            cq.Solid.makeBox(2 * radius, radius, 4, cq.Vector(x - radius, y, z)))
        circle = cq.Solid.makeCylinder(circle_radius, 4, cq.Vector(x + 10, y - 4, z))
        solids = [shape.rotate((*center, 0), (*center, 1), group * step) for group in range(1, count) for shape in (half, circle)]
    sketch = circular_sketch(sources, count=count, center=center, step=step)
    if kind != "rectangles":
        for entity in sketch["entities"][len(sources):]:
            entity["construction"] = False
    sketch.update(plane=plane, origin=[7, -11, 13])
    return sketch, cq.Compound.makeCompound(solids).moved(cq.Plane.named(plane, origin=sketch["origin"]).location)


@pytest.mark.parametrize("kind,plane,reverse", [("rectangles", "XY", False), ("mixed", "XY", False),
                                               ("rectangles", "XZ", True), ("mixed", "YZ", True)])
def test_circular_real_api_batch_old_copies_center_step_edit_step_json_history_cas_atomic_failures(tmp_path, kind, plane, reverse):
    sketch, reference = disjoint_circular_profile(kind, plane, reverse)
    solids = 3 if kind == "rectangles" else 4
    n = sketch["constraints"][-1]["pattern"]["source_count"]
    with TestClient(create_app(tmp_path / "store", build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        store = client.app.state.service.store
        solved = preview(client, url, project, sketch)
        assert solved["source_version"] == project["current_version"]
        assert_profile_preview(solved, sketch, solids)
        project = change(client, url, project, "apply_design_changes", {"idempotency_key": "circular-solid", "changes": [
            {"tool": "create_sketch", "arguments": {"sketch": sketch}},
            {"tool": "create_feature", "arguments": {"feature": {"feature_id": "pattern-solid", "name": "圆周阵列拉伸", "type": "extrude",
                "parameters": {"sketch_id": sketch["sketch_id"], "length": 4, "reverse": reverse}, "depends_on": []}}},
        ]})
        assert project["current_version"] == 2
        old_path = assert_profile_step(client, project, reference, tmp_path / "initial.step")
        old_snapshot, old_files, old_version = store.load_raw(project["id"]), artifact_bytes(store, project), project["current_version"]
        expected, new_reference = disjoint_circular_profile(kind, plane, reverse, edited=True)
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
        imported = client.post("/api/v1/projects/imports/json", json=exported.json())
        assert exported.status_code == imported.status_code == 200, imported.text
        assert imported.json()["sketches"][0]["constraints"] == project["sketches"][0]["constraints"]
        assert_profile_step(client, imported.json(), new_reference, tmp_path / "imported.step")
        snapshot, versions, files = store.load_raw(project["id"]), store.versions(project["id"]), artifact_bytes(store, project)
        invalid = copy.deepcopy(edited)
        invalid["constraints"][-1]["pattern"]["step_degrees"] = 180
        mixed_parameters = copy.deepcopy(edited)
        mixed_parameters["constraints"][-1]["pattern"] = {"source_count": n, "step_mm": [20, 0]}
        incomplete = copy.deepcopy(edited)
        incomplete["constraints"][-1]["entity_ids"] = incomplete["constraints"][-1]["entity_ids"][:n]
        contradictory = copy.deepcopy(edited)
        contradictory["constraints"].append(fixed(edited["entities"][n]["entity_id"]))
        assert preview(client, url, project, contradictory)["report"]["status"] == "contradictory"
        overflow = copy.deepcopy(edited)
        overflow["constraints"][-1]["pattern"]["center_mm"] = [10000, 10000]
        assert preview(client, url, project, overflow)["report"]["status"] == "invalid_geometry"
        overlap = copy.deepcopy(edited)
        overlap["constraints"][-1]["pattern"]["step_degrees"] = 1
        shrink = copy.deepcopy(edited)
        shrink_id = "source-0" if kind == "rectangles" else "source-1"
        shrink["constraints"] = [constraint for constraint in shrink["constraints"] if constraint["entity_ids"] != [shrink_id]]
        shrink["constraints"].extend((
            {"constraint_id": "shrink-start", "kind": "fixed_point", "entity_ids": [shrink_id], "value": 0},
            {"constraint_id": "shrink-length", "kind": "length", "entity_ids": [shrink_id], "value": 5e-10},
        ))
        shrink_preview = preview(client, url, project, shrink)
        assert shrink_preview["report"]["status"] == "invalid_geometry" and shrink_preview["entities"] == []
        assert any("阵列源直线" in item for item in shrink_preview["report"]["diagnostics"])
        for draft, version, status in ((invalid, project["current_version"], 422), (mixed_parameters, project["current_version"], 422),
                                       (incomplete, project["current_version"], 422), (contradictory, project["current_version"], 422),
                                       (overflow, project["current_version"], 422), (overlap, project["current_version"], 422),
                                       (shrink, project["current_version"], 422), (edited, old_version, 409)):
            rejected = client.post(url + "/tools", json={"tool": "update_sketch", "expected_version": version, "arguments": {"sketch": draft}})
            assert rejected.status_code == status, rejected.text
            if status == 409:
                assert rejected.json()["detail"]["code"] == "version_conflict"
            assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
            assert artifact_bytes(store, project) == files and old_path.read_bytes() == old_files["model.step"]
        batch = client.post(url + "/tools", json={"tool": "apply_design_changes", "expected_version": project["current_version"],
                                                  "arguments": {"idempotency_key": "invalid-circular-batch", "changes": [
            {"tool": "update_sketch", "arguments": {"sketch": overlap}},
            {"tool": "update_feature", "arguments": {"feature_id": "pattern-solid", "parameters": {"length": 99}}},
        ]}})
        assert batch.status_code == 422, batch.text
        assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
        assert artifact_bytes(store, project) == files


def test_circular_real_api_quantity_expansion_reduction_keep_surviving_ids_and_linked_constraints(tmp_path):
    sketch, reference = disjoint_circular_profile("rectangles")
    with TestClient(create_app(tmp_path / "store", build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        project = change(client, url, project, "apply_design_changes", {"idempotency_key": "circular-quantity", "changes": [
            {"tool": "create_sketch", "arguments": {"sketch": sketch}},
            {"tool": "create_feature", "arguments": {"feature": {"feature_id": "pattern-solid", "name": "数量变更拉伸", "type": "extrude",
                "parameters": {"sketch_id": sketch["sketch_id"], "length": 4, "reverse": False}, "depends_on": []}}},
        ]})
        assert_profile_step(client, project, reference, tmp_path / "three.step")
        expanded, four_reference = disjoint_circular_profile("rectangles", count=4)
        assert expanded["entities"][:12] == sketch["entities"]
        expanded["constraints"].append(fixed(expanded["entities"][12]["entity_id"]))
        solved = preview(client, url, project, expanded)
        assert solved["report"]["closed_wire_count"] == 4 and solved["report"]["degrees_of_freedom"] == 0
        project = change(client, url, project, "update_sketch", {"sketch": expanded})
        assert_profile_step(client, project, four_reference, tmp_path / "four.step")
        reduced = copy.deepcopy(expanded)
        removed = {entity["entity_id"] for entity in reduced["entities"][12:]}
        reduced["entities"] = reduced["entities"][:12]
        reduced["constraints"][-2]["entity_ids"] = reduced["constraints"][-2]["entity_ids"][:12]
        reduced["constraints"] = [constraint for constraint in reduced["constraints"] if not removed.intersection(constraint["entity_ids"])]
        assert reduced["entities"] == sketch["entities"]
        project = change(client, url, project, "update_sketch", {"sketch": reduced})
        assert_profile_step(client, project, reference, tmp_path / "reduced.step")
        assert project["sketches"][0]["constraints"] == Sketch.model_validate(reduced).model_dump()["constraints"]
