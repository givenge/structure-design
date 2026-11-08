from sketch_fixtures import authored_arc
import copy
import math

import cadquery as cq
import pytest
from pydantic import ValidationError

from app.domain import Sketch
from app.sketch_solver import preview_sketch, solve_sketch


AXES = [("horizontal_distance", 0), ("vertical_distance", 1)]


def point_axis(kind, value, reverse=False):
    return {"sketch_id": "axis-points", "name": "有符号轴距离", "entities": [
        {"entity_id": "b", "type": "point", "position": [20, 30]},
        {"entity_id": "a", "type": "point", "position": [10, 8]},
    ], "constraints": [{"constraint_id": "anchor", "kind": "fixed", "entity_ids": ["a"]},
                       {"constraint_id": "axis", "kind": kind, "value": -value if reverse else value,
                        "entity_ids": ["b", "a"] if reverse else ["a", "b"]}]}


@pytest.mark.parametrize("kind,axis", AXES)
@pytest.mark.parametrize("value", [-4, 0, 6])
@pytest.mark.parametrize("reverse", [False, True])
def test_signed_axis_distance_allows_zero_negative_and_preserves_one_free_coordinate(kind, axis, value, reverse):
    sketch = point_axis(kind, value, reverse)
    result = preview_sketch({"source_version": 9, "sketch": sketch})
    assert result["source_version"] == 9
    report = result["report"]
    assert report["status"] == "underconstrained" and report["degrees_of_freedom"] == 1, report
    assert report["redundant_constraints"] == report["wire_count"] == 0
    entities = {item["entity_id"]: item for item in result["entities"]}
    assert entities["a"]["position"] == pytest.approx([10, 8], abs=1e-7)
    assert entities["b"]["position"][axis] - entities["a"]["position"][axis] == pytest.approx(value, abs=1e-7)
    assert all(item["construction"] is True for item in entities.values())
    _, wires, shapes = solve_sketch(sketch, return_entity_edges=True)
    assert not wires and all(shape.ShapeType() == "Vertex" for shape in shapes.values())


@pytest.mark.parametrize("delta", [(0, 0), (-4, 6), (12, -9)])
def test_two_axes_fix_the_point_without_reordering_authored_entities(delta):
    sketch = point_axis("horizontal_distance", delta[0])
    sketch["constraints"].append({"kind": "vertical_distance", "entity_ids": ["a", "b"], "value": delta[1]})
    result = preview_sketch({"source_version": 1, "sketch": sketch})
    assert result["report"]["status"] == "fully_constrained", result
    assert result["report"]["degrees_of_freedom"] == result["report"]["redundant_constraints"] == 0
    assert [item["entity_id"] for item in result["entities"]] == ["b", "a"]
    assert result["entities"][0]["position"] == pytest.approx([10 + delta[0], 8 + delta[1]], abs=1e-7)


@pytest.mark.parametrize("curve_kind", ["line", "arc-cw", "arc-ccw"])
@pytest.mark.parametrize("kind,axis", AXES)
@pytest.mark.parametrize("reverse", [False, True])
def test_axis_distance_uses_actual_curve_parameters_and_swaps_both_parameters_with_reference_order(curve_kind, kind, axis, reverse):
    curve = ({"entity_id": "a", "type": "line", "start": [-2, 4], "end": [6, 12], "construction": True}
             if curve_kind == "line" else authored_arc({"entity_id": "a", "type": "arc", "start": [5, 0],
                                           "through": [0, -5 if curve_kind == "arc-cw" else 5], "end": [-5, 0], "construction": True}))
    expected = (cq.Edge.makeLine(cq.Vector(*curve["start"], 0), cq.Vector(*curve["end"], 0))
                if curve_kind == "line" else cq.Edge.makeThreePointArc(*(cq.Vector(*curve[field], 0) for field in ("start", "through", "end"))))
    sketch = point_axis(kind, -3, reverse)
    sketch["entities"][1] = curve
    sketch["constraints"][1]["positions"] = [0.75, 0.25] if reverse else [0.25, 0.75]
    result = preview_sketch({"source_version": 1, "sketch": sketch})
    assert result["report"]["degrees_of_freedom"] == 1 and result["report"]["redundant_constraints"] == 0, result
    anchor = expected.positionAt(0.25).toTuple()[axis]
    assert result["entities"][0]["position"][axis] == pytest.approx(anchor - 3, abs=1e-7)


@pytest.mark.parametrize("kind,axis", AXES)
def test_pure_line_axis_distance_uses_the_new_solver_branch_without_point_entities(kind, axis):
    sketch = {"sketch_id": "axis-lines", "name": "线间轴距", "entities": [
        {"entity_id": "a", "type": "line", "start": [2, 4], "end": [10, 8], "construction": True},
        {"entity_id": "b", "type": "line", "start": [12, 8], "end": [20, 18], "construction": True},
    ], "constraints": [{"kind": "fixed", "entity_ids": ["a"]},
                       {"kind": kind, "entity_ids": ["a", "b"], "positions": [0.25, 0.75], "value": -3}]}
    report, wires, shapes = solve_sketch(sketch, return_entity_edges=True)
    assert report["status"] == "underconstrained" and report["degrees_of_freedom"] == 3, report
    assert not wires and report["redundant_constraints"] == 0
    actual = shapes["b"].positionAt(0.75).toTuple()[axis] - shapes["a"].positionAt(0.25).toTuple()[axis]
    assert actual == pytest.approx(-3, abs=1e-7)


@pytest.mark.parametrize("kind,axis", AXES)
def test_duplicate_axis_reports_one_redundant_scalar_and_wrong_fixed_distance_is_contradictory(kind, axis):
    sketch = point_axis(kind, 0)
    sketch["constraints"].append({"kind": kind, "entity_ids": ["b", "a"], "value": 0})
    report = solve_sketch(sketch)
    assert report["status"] == "overconstrained" and report["redundant_constraints"] == 1, report
    assert report["degrees_of_freedom"] == 1
    sketch["constraints"][-1] = {"kind": "fixed", "entity_ids": ["b"]}
    result = preview_sketch({"source_version": 1, "sketch": sketch})
    assert result["report"]["status"] == "contradictory" and not result["entities"]


def test_zero_horizontal_component_and_positive_euclidean_distance_are_different_constraints():
    sketch = point_axis("horizontal_distance", 0)
    sketch["constraints"].append({"kind": "distance", "entity_ids": ["a", "b"], "value": 5})
    result = preview_sketch({"source_version": 1, "sketch": sketch})
    assert result["report"]["status"] == "fully_constrained", result
    a, b = result["entities"][1]["position"], result["entities"][0]["position"]
    assert b[0] == pytest.approx(a[0], abs=1e-7)
    assert abs(b[1] - a[1]) == pytest.approx(5, abs=1e-7)


def axis_rectangle(length=20, width=10):
    points = [[0, 0], [length, 0], [length, width], [0, width]]
    return {"sketch_id": "axis-rectangle", "name": "两轴矩形", "entities": [
        {"entity_id": f"e{i}", "type": "line", "start": points[i], "end": points[(i + 1) % 4]} for i in range(4)],
        "constraints": [
            *[{"kind": "coincident", "entity_ids": [f"e{i}", f"e{(i + 1) % 4}"]} for i in range(4)],
            *[{"kind": "horizontal" if i % 2 == 0 else "vertical", "entity_ids": [f"e{i}"]} for i in range(4)],
            {"kind": "fixed_point", "entity_ids": ["e0"], "value": 0},
            {"constraint_id": "length", "kind": "horizontal_distance", "entity_ids": ["e0", "e1"], "positions": [0, 1], "value": length},
            {"constraint_id": "width", "kind": "vertical_distance", "entity_ids": ["e0", "e1"], "positions": [0, 1], "value": width},
        ]}


@pytest.mark.parametrize("length,width", [(20, 10), (28, 14), (-20, 10), (20, -10)])
def test_two_signed_axes_drive_actual_closed_rectangle_material(length, width):
    sketch = axis_rectangle()
    sketch["constraints"][-2]["value"] = length
    sketch["constraints"][-1]["value"] = width
    report, wires, shapes = solve_sketch(sketch, return_entity_edges=True)
    assert report["status"] == "fully_constrained" and report["degrees_of_freedom"] == 0, report
    assert report["wire_count"] == report["closed_wire_count"] == 1
    assert shapes["e0"].startPoint().toTuple() == pytest.approx((0, 0, 0), abs=1e-7)
    assert shapes["e1"].endPoint().toTuple() == pytest.approx((length, width, 0), abs=1e-7)
    actual = cq.Solid.extrudeLinear(wires[0], [], cq.Vector(0, 0, 4))
    expected = cq.Solid.makeBox(abs(length), abs(width), 4, cq.Vector(min(0, length), min(0, width), 0))
    assert actual.isValid() and actual.Volume() == pytest.approx(abs(length * width) * 4, abs=1e-6)
    assert actual.cut(expected).Volume() < 1e-6
    assert expected.cut(actual).Volume() < 1e-6


@pytest.mark.parametrize("kind,ids,extra", [
    ("horizontal_distance", ["a"], {"value": 0}),
    ("vertical_distance", ["a", "a"], {"value": 0}),
    ("horizontal_distance", ["a", "missing"], {"value": 0}),
    ("vertical_distance", ["a", "circle"], {"value": 1}),
    ("horizontal_distance", ["a", "b"], {}),
    ("vertical_distance", ["a", "b"], {"value": math.nan}),
    ("horizontal_distance", ["a", "b"], {"value": math.inf}),
    ("vertical_distance", ["a", "b"], {"value": 0, "positions": [-0.1, 1]}),
    ("horizontal_distance", ["a", "b"], {"value": 0, "positions": [0, 1.1]}),
    ("distance", ["a", "b"], {"value": 0}),
    ("distance", ["a", "b"], {"value": -1}),
])
def test_axis_contract_rejects_invalid_arguments_without_relaxing_euclidean_distance(kind, ids, extra):
    sketch = point_axis("horizontal_distance", 0)
    sketch["entities"].append({"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": 3})
    sketch["constraints"] = [{"kind": kind, "entity_ids": ids, **extra}]
    with pytest.raises(ValidationError):
        Sketch.model_validate(copy.deepcopy(sketch))
