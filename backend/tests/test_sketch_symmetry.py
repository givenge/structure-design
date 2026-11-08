from sketch_fixtures import authored_arc
import copy
import math

import cadquery as cq
import numpy as np
import pytest
from pydantic import ValidationError

from app.domain import Sketch
from app.sketch_solver import preview_sketch, solve_sketch
from test_sketch_points_tangent import tangent_stadium


def center_points(fixed=("a", "c"), reverse=False):
    return {"sketch_id": "symmetry-points", "name": "两锚点中心对称", "entities": [
        {"entity_id": "b", "type": "point", "position": [7, 8]},
        {"entity_id": "c", "type": "point", "position": [1, 2]},
        {"entity_id": "a", "type": "point", "position": [4, 6]},
    ], "constraints": [*[{"constraint_id": f"fixed-{key}", "kind": "fixed", "entity_ids": [key]} for key in fixed],
                       {"constraint_id": "sym", "kind": "symmetry", "entity_ids": ["b", "a", "c"] if reverse else ["a", "b", "c"]}]}


def reflected(point, start, end):
    point, start, end = map(lambda p: np.asarray(p, dtype=float), (point, start, end))
    direction = end - start
    tangent = direction / np.linalg.norm(direction)
    return start + 2 * np.dot(point - start, tangent) * tangent - (point - start)


@pytest.mark.parametrize("fixed,degrees", [((), 4), (("c",), 2), (("a", "c"), 0)])
@pytest.mark.parametrize("reverse", [False, True])
def test_center_symmetry_keeps_the_actual_free_dofs_and_reference_order(fixed, degrees, reverse):
    sketch = center_points(fixed, reverse)
    result = preview_sketch({"source_version": 13, "sketch": sketch})
    report = result["report"]
    assert result["source_version"] == 13
    assert report["degrees_of_freedom"] == degrees and report["redundant_constraints"] == 0, report
    assert report["wire_count"] == report["closed_wire_count"] == 0
    assert report["status"] == ("underconstrained" if degrees else "fully_constrained")
    assert [e["entity_id"] for e in result["entities"]] == ["b", "c", "a"]
    points = {e["entity_id"]: np.array(e["position"]) for e in result["entities"]}
    assert (points["a"] - points["c"] + points["b"] - points["c"]) / 2 == pytest.approx([0, 0], abs=1e-6)
    if set(fixed) == {"a", "c"}:
        assert points["b"] == pytest.approx([-2, -2], abs=1e-6)


@pytest.mark.parametrize("translation", [0, 9000, -9000])
@pytest.mark.parametrize("scale", [1e-8, 1, 17])
@pytest.mark.parametrize("reverse", [False, True])
def test_axis_symmetry_uses_the_infinite_axis_even_when_short_or_far(translation, scale, reverse):
    start = [translation + 1, translation - 2]
    end = [start[0] + 4 * scale, start[1] + 3 * scale]
    a = [translation + 2, translation + 3]
    if reverse:
        start, end = end, start
    sketch = {"name": "无限支撑轴", "entities": [
        {"entity_id": "axis", "type": "line", "start": start, "end": end, "construction": True},
        {"entity_id": "b", "type": "point", "position": [translation + 7, translation + 8]},
        {"entity_id": "a", "type": "point", "position": a},
    ], "constraints": [{"kind": "fixed", "entity_ids": ["axis"]}, {"kind": "fixed", "entity_ids": ["a"]},
                       {"kind": "symmetry", "entity_ids": ["a", "b", "axis"]}]}
    result = preview_sketch({"source_version": 2, "sketch": sketch})
    report = result["report"]
    assert report["status"] == "fully_constrained" and report["degrees_of_freedom"] == 0, report
    assert report["redundant_constraints"] == report["wire_count"] == 0
    items = {e["entity_id"]: e for e in result["entities"]}
    assert items["axis"]["start"] == pytest.approx(start, abs=1e-10)
    assert items["axis"]["end"] == pytest.approx(end, abs=1e-10)
    assert items["b"]["position"] == pytest.approx(reflected(a, start, end), abs=2e-6)


@pytest.mark.parametrize("kind", ["line", "upper", "lower"])
@pytest.mark.parametrize("position", [0, .25, 1])
@pytest.mark.parametrize("reverse", [False, True])
def test_symmetry_uses_actual_line_and_directed_arc_parameters(kind, position, reverse):
    entity = ({"entity_id": "curve", "type": "line", "start": [10, 4], "end": [2, 8]} if kind == "line" else
              authored_arc({"entity_id": "curve", "type": "arc", "start": [10, 0], "through": [15 if kind == "upper" else 5, 5], "end": [10, 10]}))
    edge = (cq.Edge.makeLine(cq.Vector(*entity["start"], 0), cq.Vector(*entity["end"], 0)) if kind == "line" else
            cq.Edge.makeThreePointArc(*[cq.Vector(*entity[key], 0) for key in ("start", "through", "end")]))
    ids, positions = (["p", "curve", "c"], [.91, position]) if reverse else (["curve", "p", "c"], [position, .91])
    sketch = {"name": "实际参数锚", "entities": [
        {**entity, "construction": True}, {"entity_id": "p", "type": "point", "position": [0, 0]},
        {"entity_id": "c", "type": "point", "position": [1, 2]},
    ], "constraints": [{"kind": "fixed", "entity_ids": ["curve"]}, {"kind": "fixed", "entity_ids": ["c"]},
                       {"kind": "symmetry", "entity_ids": ids, "positions": positions}]}
    result = preview_sketch({"source_version": 1, "sketch": sketch})
    assert result["report"]["status"] == "fully_constrained", result
    expected = 2 * np.array([1, 2]) - np.array(edge.positionAt(position).toTuple()[:2])
    assert result["entities"][1]["position"] == pytest.approx(expected, abs=1e-6)


@pytest.mark.parametrize("equal", [False, True])
@pytest.mark.parametrize("reverse", [False, True])
def test_circle_symmetry_explicitly_uses_center_and_keeps_radius_independent(equal, reverse):
    sketch = {"name": "圆心对称", "entities": [
        {"entity_id": "a", "type": "circle", "center": [4, 6], "radius": 3, "construction": True},
        {"entity_id": "b", "type": "circle", "center": [7, 8], "radius": 7, "construction": True},
        {"entity_id": "c", "type": "point", "position": [1, 2]},
    ], "constraints": [{"kind": "fixed", "entity_ids": ["a"]}, {"kind": "fixed", "entity_ids": ["c"]},
                       {"kind": "symmetry", "entity_ids": ["b", "a", "c"] if reverse else ["a", "b", "c"], "positions": [.2, .8]}]}
    if equal:
        sketch["constraints"].append({"kind": "equal", "entity_ids": ["a", "b"]})
    result = preview_sketch({"source_version": 1, "sketch": sketch})
    assert result["report"]["degrees_of_freedom"] == (0 if equal else 1), result
    assert result["report"]["redundant_constraints"] == result["report"]["wire_count"] == 0
    assert result["entities"][1]["center"] == pytest.approx([-2, -2], abs=1e-6)
    assert result["entities"][1]["radius"] == pytest.approx(3 if equal else 7, abs=1e-6)


@pytest.mark.parametrize("curve_type", ["line", "arc"])
@pytest.mark.parametrize("positions", [(0, 1), (.25, .75)])
@pytest.mark.parametrize("basis_type", ["point", "line"])
def test_two_anchors_on_one_curve_share_physical_dofs(curve_type, positions, basis_type):
    if curve_type == "line":
        entity = {"entity_id": "curve", "type": "line", "start": [-5, 0], "end": [5, 0], "construction": True}
        center = [0, 0]
    else:
        entity = authored_arc({"entity_id": "curve", "type": "arc", "start": [-5, 0], "through": [0, 5], "end": [5, 0], "construction": True})
        center = [0, 0 if positions == (0, 1) else 5 / math.sqrt(2)]
    basis = ({"entity_id": "basis", "type": "point", "position": center} if basis_type == "point" else
             {"entity_id": "basis", "type": "line", "start": [0, -2], "end": [0, 8], "construction": True})
    sketch = {"name": "同曲线两参数锚", "entities": [entity, basis], "constraints": [
        {"kind": "fixed", "entity_ids": ["basis"]},
        {"kind": "symmetry", "entity_ids": ["curve", "curve", "basis"], "positions": list(positions)},
    ]}
    report, _, edges = solve_sketch(sketch, return_entity_edges=True)
    assert report["status"] == "underconstrained" and report["degrees_of_freedom"] == (2 if curve_type == "line" else 3), report
    assert report["redundant_constraints"] == report["wire_count"] == 0
    a, b = (np.array(edges["curve"].positionAt(t).toTuple()[:2]) for t in positions)
    if basis_type == "point":
        assert (a + b) / 2 == pytest.approx(center, abs=1e-6)
    else:
        assert (a[0] + b[0]) / 2 == pytest.approx(0, abs=1e-6)
        assert b[1] - a[1] == pytest.approx(0, abs=1e-6)


def test_omitted_positions_are_one_zero_and_reversal_exchanges_both_slots():
    sketch = {"name": "默认参数", "entities": [
        {"entity_id": "a", "type": "line", "start": [0, 0], "end": [4, 6], "construction": True},
        {"entity_id": "b", "type": "line", "start": [-2, -2], "end": [5, -2], "construction": True},
        {"entity_id": "c", "type": "point", "position": [1, 2]},
    ], "constraints": [{"kind": "fixed", "entity_ids": [key]} for key in ("a", "b", "c")] +
                      [{"kind": "symmetry", "entity_ids": ["a", "b", "c"]}]}
    assert solve_sketch(sketch)["status"] == "overconstrained"
    sketch["constraints"][-1].update(entity_ids=["b", "a", "c"], positions=[0, 1])
    assert solve_sketch(sketch)["status"] == "overconstrained"
    sketch["constraints"][-1].pop("positions")
    assert solve_sketch(sketch)["status"] == "contradictory"


def test_duplicate_center_relation_is_two_redundant_scalars_and_fixed_conflict_has_no_entities():
    sketch = center_points()
    sketch["constraints"].append({"kind": "symmetry", "entity_ids": ["b", "a", "c"]})
    result = preview_sketch({"source_version": 1, "sketch": sketch})
    assert result["report"]["status"] == "overconstrained" and result["report"]["redundant_constraints"] == 2, result
    assert result["report"]["degrees_of_freedom"] == 0
    sketch["constraints"].append({"kind": "fixed", "entity_ids": ["b"]})
    result = preview_sketch({"source_version": 1, "sketch": sketch})
    assert result["report"]["status"] == "contradictory" and result["entities"] == [], result


def test_coincident_distinct_anchors_do_not_force_two_rank_rows_on_a_free_axis():
    sketch = {"name": "实际退化秩", "entities": [
        {"entity_id": "a", "type": "point", "position": [0, 0]},
        {"entity_id": "b", "type": "point", "position": [0, 0]},
        {"entity_id": "axis", "type": "line", "start": [0, 1], "end": [0, 3], "construction": True},
    ], "constraints": [{"kind": "fixed", "entity_ids": [key]} for key in ("a", "b")] +
                      [{"kind": "symmetry", "entity_ids": ["a", "b", "axis"]}]}
    report = solve_sketch(sketch)
    assert report["status"] == "overconstrained" and report["degrees_of_freedom"] == 3, report
    assert report["redundant_constraints"] == 1


@pytest.mark.parametrize("translation", [0, 9000])
def test_short_free_axis_has_two_position_and_direction_dofs(translation):
    sketch = {"name": "短自由轴真实秩", "entities": [
        {"entity_id": "a", "type": "point", "position": [translation - 1, translation]},
        {"entity_id": "b", "type": "point", "position": [translation + 1, translation]},
        {"entity_id": "axis", "type": "line", "start": [translation, translation - 1],
         "end": [translation, translation - 1 + 1e-8], "construction": True},
    ], "constraints": [{"kind": "fixed", "entity_ids": [key]} for key in ("a", "b")] +
                      [{"kind": "symmetry", "entity_ids": ["a", "b", "axis"]}]}
    report = solve_sketch(sketch)
    assert report["status"] == "underconstrained" and report["degrees_of_freedom"] == 2, report
    assert report["redundant_constraints"] == 0


@pytest.mark.parametrize("translation", [0, 9000])
def test_short_axis_retains_real_brep_curve_endpoints(translation):
    start, end = [translation, translation], [translation, translation + 1e-8]
    sketch = {"name": "短轴真实B-rep", "entities": [
        {"entity_id": "a", "type": "point", "position": [translation - 1, translation]},
        {"entity_id": "b", "type": "point", "position": [translation + 1, translation]},
        {"entity_id": "axis", "type": "line", "start": start, "end": end, "construction": True},
    ], "constraints": [{"kind": "fixed", "entity_ids": [key]} for key in ("a", "b", "axis")] +
                      [{"kind": "symmetry", "entity_ids": ["a", "b", "axis"]}]}
    report, _, edges = solve_sketch(sketch, return_entity_edges=True)
    assert report["status"] == "overconstrained" and report["redundant_constraints"] == 2, report
    edge = edges["axis"]
    assert edge.isValid() and edge.geomType() == "LINE"
    assert edge.startPoint().toTuple()[:2] == pytest.approx(start, abs=1e-12)
    assert edge.endPoint().toTuple()[:2] == pytest.approx(end, abs=1e-12)
    assert edge.Length() == pytest.approx(math.dist(start, end), rel=1e-6)
    curve = edge._geomAdaptor()
    assert edge.positionAt(curve.LastParameter(), mode="parameter").toTuple()[:2] == pytest.approx(end, abs=1e-12)


@pytest.mark.parametrize("translation", [0, 9000])
def test_short_free_axis_can_move_to_the_actual_mirror_relation(translation):
    sketch = {"name": "移动短自由轴", "entities": [
        {"entity_id": "a", "type": "point", "position": [translation - 1, translation]},
        {"entity_id": "b", "type": "point", "position": [translation + 1, translation]},
        {"entity_id": "axis", "type": "line", "start": [translation + .2, translation - 1],
         "end": [translation + .2, translation - 1 + 1e-8], "construction": True},
    ], "constraints": [{"kind": "fixed", "entity_ids": [key]} for key in ("a", "b")] +
                      [{"kind": "symmetry", "entity_ids": ["a", "b", "axis"]}]}
    result = preview_sketch({"source_version": 1, "sketch": sketch})
    assert result["report"]["status"] == "underconstrained" and result["report"]["degrees_of_freedom"] == 2, result
    axis = result["entities"][-1]
    assert reflected(sketch["entities"][0]["position"], axis["start"], axis["end"]) == pytest.approx(
        sketch["entities"][1]["position"], abs=1e-6)


@pytest.mark.parametrize("geom", ["LINE", "CIRCLE", "FULL_CIRCLE"])
@pytest.mark.parametrize("axis_geom", ["POINT", "LINE"])
def test_symmetry_analytic_rows_match_independent_finite_differences(geom, axis_geom):
    from app.sketch_solver import _residuals, _symmetry_jacobian

    values = [1., 2., 5., 6.] if geom == "LINE" else [1., 2., 4., .3, -2.]
    basis = [2., 3.] if axis_geom == "POINT" else [1., -2., 5., 1.]
    current = [np.array(values), np.array([7., -2.]), np.array(basis)]
    geoms, indices, positions = [geom, "POINT", axis_geom], (0, 1, 2), (.25, .8)
    offsets = np.cumsum([0, *map(len, current)])
    flat = np.concatenate(current)
    rows = _symmetry_jacobian(current, geoms, indices, positions, offsets)
    constraint = [(indices, "Symmetry", positions)]
    numeric = np.empty_like(rows)
    for column in range(len(flat)):
        plus, minus = flat.copy(), flat.copy()
        plus[column] += 1e-6
        minus[column] -= 1e-6
        numeric[:, column] = (_residuals(plus, current, geoms, constraint, current)
                              - _residuals(minus, current, geoms, constraint, current)) / 2e-6
    assert rows == pytest.approx(numeric, abs=1e-6)


def test_midpoint_and_same_line_symmetry_keep_the_implied_relation_redundant():
    sketch = {"name": "同线中点蕴含", "entities": [
        {"entity_id": "line", "type": "line", "start": [-4, 2], "end": [8, 2], "construction": True},
        {"entity_id": "c", "type": "point", "position": [2, 2]},
    ], "constraints": [{"kind": "fixed", "entity_ids": ["c"]},
                       {"kind": "midpoint", "entity_ids": ["c", "line"]},
                       {"kind": "symmetry", "entity_ids": ["line", "line", "c"], "positions": [.25, .75]}]}
    report = solve_sketch(sketch)
    assert report["status"] == "overconstrained" and report["degrees_of_freedom"] == 2, report
    assert report["redundant_constraints"] == 2


@pytest.mark.parametrize("arguments", [
    {"entity_ids": ["a"]}, {"entity_ids": ["a", "b"]}, {"entity_ids": ["a", "b", "c", "a"]},
    {"entity_ids": ["a", "b", "a"]}, {"entity_ids": ["a", "a", "c"]},
    {"entity_ids": ["a", "b", "missing"]}, {"value": 0}, {"value": math.nan},
    {"positions": [0, 0, 0]}, {"positions": [-.01, 1]}, {"positions": [0, 1.01]},
    {"positions": [math.nan, 0]}, {"positions": [0, math.inf]},
])
def test_symmetry_rejects_illegal_roles_values_and_parameter_payloads(arguments):
    sketch = center_points()
    sketch["constraints"][-1].update(arguments)
    with pytest.raises(ValidationError):
        Sketch.model_validate(sketch)


@pytest.mark.parametrize("kind", ["arc", "circle"])
def test_third_symmetry_role_cannot_be_a_circular_entity(kind):
    sketch = center_points()
    sketch["entities"][1] = ({"entity_id": "c", "type": "circle", "center": [1, 2], "radius": 5} if kind == "circle" else
                              authored_arc({"entity_id": "c", "type": "arc", "start": [1, 0], "through": [6, 5], "end": [1, 10]}))
    with pytest.raises(ValidationError):
        Sketch.model_validate(sketch)


@pytest.mark.parametrize("positions", [(0, 0), (.5, .5)])
def test_same_curve_same_parameter_is_rejected_without_loosening_old_unique_references(positions):
    sketch = {"name": "锚点身份", "entities": [
        {"entity_id": "line", "type": "line", "start": [0, 0], "end": [10, 0]},
        {"entity_id": "c", "type": "point", "position": [5, 0]},
    ], "constraints": [{"kind": "symmetry", "entity_ids": ["line", "line", "c"], "positions": positions}]}
    with pytest.raises(ValidationError):
        Sketch.model_validate(sketch)
    sketch["constraints"] = [{"kind": "distance", "entity_ids": ["line", "line"], "value": 5, "positions": [0, 1]}]
    with pytest.raises(ValidationError):
        Sketch.model_validate(sketch)


def symmetric_rectangle():
    corners = [[-10, -5], [10, -5], [10, 5], [-10, 5]]
    ids = ["bottom", "right", "top", "left"]
    return {"sketch_id": "symmetry-rectangle", "name": "中心驱动矩形", "entities": [
        *[{"entity_id": key, "type": "line", "start": corners[i], "end": corners[(i + 1) % 4]} for i, key in enumerate(ids)],
        {"entity_id": "c", "type": "point", "position": [0, 0]},
    ], "constraints": [
        {"constraint_id": "fixed-c", "kind": "fixed", "entity_ids": ["c"]},
        *[{"constraint_id": f"join-{i}", "kind": "coincident", "entity_ids": [key, ids[(i + 1) % 4]]} for i, key in enumerate(ids)],
        *[{"constraint_id": f"direction-{key}", "kind": "horizontal" if key in ("bottom", "top") else "vertical", "entity_ids": [key]} for key in ids],
        {"constraint_id": "width", "kind": "horizontal_distance", "entity_ids": ["bottom", "top"], "positions": [0, 0], "value": 20},
        {"constraint_id": "height", "kind": "vertical_distance", "entity_ids": ["bottom", "top"], "positions": [0, 0], "value": 10},
        {"constraint_id": "sym", "kind": "symmetry", "entity_ids": ["bottom", "top", "c"], "positions": [.5, .5]},
    ]}


def symmetric_stadium():
    sketch = tangent_stadium()
    sketch["name"] = "中心驱动相切槽形"
    sketch["entities"][-1]["position"] = [0, 0]
    sketch["constraints"] = [c for c in sketch["constraints"] if c["constraint_id"] != "start"]
    sketch["constraints"].append({"constraint_id": "sym", "kind": "symmetry", "entity_ids": ["left", "right", "p"], "positions": [.5, .5]})
    return sketch


@pytest.mark.parametrize("stadium", [False, True])
def test_symmetry_drives_real_centered_material_and_step_after_dimension_change(stadium, tmp_path):
    sketch = symmetric_stadium() if stadium else symmetric_rectangle()
    for length, width, center in ((20, 10, [0, 0]), (28, 12 if stadium else 14, [12, 11])):
        for c in sketch["constraints"]:
            if c["constraint_id"] in ("length", "width"):
                c["value"] = length
            elif c["constraint_id"] in ("radius", "height"):
                c["value"] = width / 2 if stadium else width
        sketch["entities"][-1]["position"] = center
        report, wires, edges = solve_sketch(sketch, return_entity_edges=True)
        assert report["status"] == "fully_constrained" and report["degrees_of_freedom"] == 0, report
        assert report["redundant_constraints"] == 0 and len(wires) == 1 and wires[0].IsClosed()
        solid = cq.Workplane().add(cq.Face.makeFromWires(wires[0])).extrude(4).val()
        origin = cq.Vector(center[0] - length / 2, center[1] - width / 2, 0)
        reference = cq.Solid.makeBox(length, width, 4, origin)
        if stadium:
            for x in (center[0] - length / 2, center[0] + length / 2):
                reference = reference.fuse(cq.Solid.makeCylinder(width / 2, 4, cq.Vector(x, center[1], 0)))
            for key, x in (("left", center[0] - length / 2), ("right", center[0] + length / 2)):
                edge = edges[key]
                assert edge.radius() == pytest.approx(width / 2, abs=1e-6)
                assert edge.arcCenter().toTuple()[:2] == pytest.approx([x, center[1]], abs=1e-6)
                assert abs(edge.positionAt(.5).x - center[0]) == pytest.approx(length / 2 + width / 2, abs=1e-6)
        path = tmp_path / f"symmetry-{length}.step"
        cq.exporters.export(solid, str(path))
        actual = cq.importers.importStep(str(path)).val()
        assert actual.isValid() and len(actual.Solids()) == 1
        assert actual.Volume() == pytest.approx(reference.Volume(), abs=1e-4)
        assert actual.cut(reference).Volume() < 1e-4 and reference.cut(actual).Volume() < 1e-4
