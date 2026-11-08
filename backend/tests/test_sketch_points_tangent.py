from sketch_fixtures import authored_arc
import copy
import math

import cadquery as cq
import numpy as np
import pytest
from pydantic import ValidationError

from app.domain import Sketch
from app.sketch_solver import _direction, _arc_dof, preview_sketch, solve_sketch


def tangent_stadium():
    return {"sketch_id": "stadium", "name": "参考点锚定相切槽形", "plane": "XY", "entities": [
        {"entity_id": "bottom", "type": "line", "start": [-10, -5], "end": [10, -5]},
        authored_arc({"entity_id": "right", "type": "arc", "start": [10, -5], "through": [15, 0], "end": [10, 5]}),
        {"entity_id": "top", "type": "line", "start": [10, 5], "end": [-10, 5]},
        authored_arc({"entity_id": "left", "type": "arc", "start": [-10, 5], "through": [-15, 0], "end": [-10, -5]}),
        {"entity_id": "p", "type": "point", "position": [-10, -5], "construction": True},
    ], "constraints": [
        {"constraint_id": "anchor", "kind": "fixed", "entity_ids": ["p"]},
        {"constraint_id": "start", "kind": "coincident", "entity_ids": ["p", "bottom"]},
        *[{"constraint_id": f"g1-{index}", "kind": "tangent", "entity_ids": [first, second]}
          for index, (first, second) in enumerate((("bottom", "right"), ("right", "top"),
                                                 ("top", "left"), ("left", "bottom")))],
        {"constraint_id": "length", "kind": "length", "entity_ids": ["bottom"], "value": 20},
        {"constraint_id": "radius", "kind": "radius", "entity_ids": ["right"], "value": 5},
        {"constraint_id": "equal", "kind": "equal", "entity_ids": ["right", "left"]},
        {"constraint_id": "horizontal", "kind": "horizontal", "entity_ids": ["bottom"]},
    ]}


@pytest.mark.parametrize("invalid", [{"construction": False}, {"position": [10001, 0]},
                                     {"position": [0, math.inf]}, {"position": [0, 0, 0]}])
def test_reference_point_contract_rejects_invalid_geometry(invalid):
    point = {"entity_id": "p", "type": "point", "position": [1, 2], **invalid}
    with pytest.raises(ValidationError):
        Sketch.model_validate({"name": "参考点", "entities": [point]})


@pytest.mark.parametrize("entities", [["p", "right"], ["bottom", "top"], ["bottom", "circle"]])
def test_tangent_rejects_unsupported_entity_pairs(entities):
    sketch = tangent_stadium()
    sketch["entities"].append({"entity_id": "circle", "type": "circle", "center": [30, 0], "radius": 5})
    sketch["constraints"] = [{"kind": "tangent", "entity_ids": entities}]
    with pytest.raises(ValidationError, match="[Tt]angent|reference point"):
        Sketch.model_validate(sketch)


def test_full_circle_tangent_accepts_circle_circle_and_circle_arc_pairs():
    entities = [
        {"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": 5},
        authored_arc({"entity_id": "arc", "type": "arc", "start": [12, 2], "through": [10, 0], "end": [12, -2]}),
        {"entity_id": "other", "type": "circle", "center": [12, 0], "radius": 2},
    ]
    for pair in (("circle", "arc"), ("circle", "other")):
        Sketch.model_validate({"name": "整圆相切", "entities": entities,
                               "constraints": [{"kind": "tangent", "entity_ids": list(pair)}]})


@pytest.mark.parametrize("arguments", [{"value": 0}, {"positions": [1, 0]}, {"entity_ids": ["right", "right"]}])
def test_endpoint_tangent_rejects_extra_parameters_or_same_entity(arguments):
    sketch = tangent_stadium()
    sketch["constraints"] = [{"kind": "tangent", "entity_ids": ["bottom", "right"], **arguments}]
    with pytest.raises(ValidationError):
        Sketch.model_validate(sketch)


def test_reference_point_preview_keeps_two_dofs_and_never_creates_an_edge():
    sketch = {"sketch_id": "points", "name": "参考点", "entities": [
        {"entity_id": "p", "type": "point", "position": [3, 4]}]}
    report, wires, shapes = solve_sketch(sketch, return_entity_edges=True)
    assert report["status"] == "underconstrained" and report["degrees_of_freedom"] == 2
    assert not wires and shapes["p"].ShapeType() == "Vertex"
    preview = preview_sketch({"source_version": 4, "sketch": sketch})
    assert preview["entities"][0]["position"] == [3, 4]
    assert preview["entities"][0]["construction"] is True
    sketch["constraints"] = [{"kind": "fixed", "entity_ids": ["p"]}]
    preview = preview_sketch({"source_version": 4, "sketch": sketch})
    assert preview["report"]["status"] == "fully_constrained"
    assert preview["report"]["degrees_of_freedom"] == 0 and preview["report"]["wire_count"] == 0


@pytest.mark.parametrize("order, expected", [(["p", "line"], [0, 0]), (["line", "p"], [10, 0])])
def test_point_curve_coincidence_preserves_explicit_endpoint_order(order, expected):
    sketch = {"name": "点和线重合", "entities": [
        {"entity_id": "p", "type": "point", "position": [3, 4]},
        {"entity_id": "line", "type": "line", "start": [0, 0], "end": [10, 0]},
    ], "constraints": [{"kind": "fixed", "entity_ids": ["line"]}, {"kind": "coincident", "entity_ids": order}]}
    result = preview_sketch({"source_version": 1, "sketch": sketch})
    assert result["report"]["status"] == "fully_constrained", result["report"]
    assert result["entities"][0]["position"] == pytest.approx(expected, abs=1e-6)


def test_point_distance_does_not_invent_a_direction_or_wire():
    sketch = {"name": "点间距离", "entities": [
        {"entity_id": "a", "type": "point", "position": [0, 0]},
        {"entity_id": "b", "type": "point", "position": [3, 4]},
    ], "constraints": [{"kind": "fixed", "entity_ids": ["a"]},
                       {"kind": "distance", "entity_ids": ["a", "b"], "value": 10}]}
    result = preview_sketch({"source_version": 1, "sketch": sketch})
    assert result["report"]["status"] == "underconstrained" and result["report"]["degrees_of_freedom"] == 1
    assert result["report"]["wire_count"] == 0
    assert math.dist(result["entities"][0]["position"], result["entities"][1]["position"]) == pytest.approx(10, abs=1e-6)
    invalid = copy.deepcopy(sketch)
    invalid["constraints"] = [{"kind": "fixed_point", "entity_ids": ["a"], "value": 0}]
    with pytest.raises(ValidationError, match="reference point"):
        Sketch.model_validate(invalid)


@pytest.mark.parametrize("mirrored", [False, True])
def test_tangent_stadium_has_real_closed_g1_wire_and_follows_dimensions(mirrored):
    sketch = tangent_stadium()
    if mirrored:
        for entity in sketch["entities"]:
            for field in ("start", "through", "end", "position"):
                if field in entity:
                    entity[field][1] *= -1
            if entity["type"] == "arc":
                entity["support_circle"]["center_mm"][1] *= -1
    for length, radius in ((20, 5), (28, 6)):
        next(c for c in sketch["constraints"] if c["constraint_id"] == "length")["value"] = length
        next(c for c in sketch["constraints"] if c["constraint_id"] == "radius")["value"] = radius
        report, wires, shapes = solve_sketch(sketch, return_entity_edges=True)
        assert report["status"] == "fully_constrained", report
        assert report["degrees_of_freedom"] == 0 and len(wires) == 1 and wires[0].IsClosed()
        assert len(wires[0].Edges()) == 4 and shapes["p"].ShapeType() == "Vertex"
        assert cq.Face.makeFromWires(wires[0]).Area() == pytest.approx(2 * radius * length + math.pi * radius ** 2, abs=1e-5)
        for first, second in (("bottom", "right"), ("right", "top"), ("top", "left"), ("left", "bottom")):
            a, b = shapes[first], shapes[second]
            assert (a.endPoint() - b.startPoint()).Length < 1e-6
            av = np.array((*a.startPoint().toTuple()[:2], *a.endPoint().toTuple()[:2])) if a.geomType() == "LINE" else np.array(_arc_dof(a))
            bv = np.array((*b.startPoint().toTuple()[:2], *b.endPoint().toTuple()[:2])) if b.geomType() == "LINE" else np.array(_arc_dof(b))
            da, db = _direction(av, a.geomType(), True), _direction(bv, b.geomType())
            assert float(np.dot(da, db) / np.linalg.norm(da) / np.linalg.norm(db)) == pytest.approx(1, abs=1e-6)
        preview = preview_sketch({"source_version": 1, "sketch": sketch})
        assert [item["entity_id"] for item in preview["entities"]] == [item["entity_id"] for item in sketch["entities"]]
        assert preview["entities"][-1]["position"] == pytest.approx(sketch["entities"][-1]["position"], abs=1e-8)


@pytest.mark.parametrize("arc", [
    {"start": [11, 0], "through": [16, 5], "end": [11, 10]},
    {"start": [10, 0], "through": [5, 5], "end": [10, 10]},
])
def test_fixed_separated_or_opposite_tangents_cannot_be_silently_satisfied(arc):
    sketch = {"name": "冲突相切", "entities": [
        {"entity_id": "line", "type": "line", "start": [0, 0], "end": [10, 0]},
        authored_arc({"entity_id": "arc", "type": "arc", **arc}),
    ], "constraints": [{"kind": "fixed", "entity_ids": ["line"]}, {"kind": "fixed", "entity_ids": ["arc"]},
                       {"kind": "tangent", "entity_ids": ["line", "arc"]}]}
    result = preview_sketch({"source_version": 1, "sketch": sketch})
    assert result["report"]["status"] == "contradictory" and result["entities"] == []
    assert result["report"]["diagnostics"]


def test_coincidence_added_to_endpoint_tangent_reports_real_redundancy():
    sketch = tangent_stadium()
    sketch["constraints"].append({"kind": "coincident", "entity_ids": ["bottom", "right"]})
    report = solve_sketch(sketch)
    assert report["status"] == "overconstrained" and report["redundant_constraints"] == 2
    assert report["degrees_of_freedom"] == 0 and report["closed_wire_count"] == 1


@pytest.mark.parametrize(("center", "target"), [((7.8, 0.5), 7), ((3.5, 0.3), 3)])
def test_full_circle_tangent_solves_external_and_internal_branches(center, target):
    sketch = {"name": "整圆相切", "entities": [
        {"entity_id": "fixed", "type": "circle", "center": [0, 0], "radius": 5, "construction": True},
        {"entity_id": "moving", "type": "circle", "center": list(center), "radius": 2, "construction": True},
    ], "constraints": [
        {"kind": "fixed", "entity_ids": ["fixed"]},
        {"kind": "radius", "entity_ids": ["moving"], "value": 2},
        {"kind": "tangent", "entity_ids": ["fixed", "moving"]},
    ]}
    report, _, shapes = solve_sketch(sketch, return_entity_edges=True)
    assert report["status"] == "underconstrained", report
    first, second = shapes["fixed"], shapes["moving"]
    assert (first.arcCenter() - second.arcCenter()).Length == pytest.approx(target, abs=1e-6)
    assert first.radius() == pytest.approx(5, abs=1e-8)
    assert second.radius() == pytest.approx(2, abs=1e-8)


def test_full_circle_tangent_accepts_arc_contact_and_rejects_contact_outside_arc():
    entities = [
        {"entity_id": "fixed", "type": "circle", "center": [0, 0], "radius": 5, "construction": True},
        authored_arc({"entity_id": "arc", "type": "arc", "start": [8, 2.5], "through": [6, 0.5], "end": [8, -1.5], "construction": True}),
    ]
    constraints = [
        {"kind": "fixed", "entity_ids": ["fixed"]},
        {"kind": "radius", "entity_ids": ["arc"], "value": 2},
        {"kind": "tangent", "entity_ids": ["fixed", "arc"]},
    ]
    report, _, shapes = solve_sketch({"name": "整圆圆弧相切", "entities": entities, "constraints": constraints},
                                     return_entity_edges=True)
    assert report["status"] == "underconstrained", report
    circle, arc = shapes["fixed"], shapes["arc"]
    direction = (arc.arcCenter() - circle.arcCenter()).normalized()
    assert (circle.arcCenter() + direction * circle.radius() - (arc.arcCenter() - direction * arc.radius())).Length < 1e-6

    entities[1] = authored_arc({"entity_id": "arc", "type": "arc", "start": [8, -1.5], "through": [10, 0.5],
                   "end": [8, 2.5], "construction": True})
    rejected = preview_sketch({"source_version": 1, "sketch": {"name": "接触点不在弧段", "entities": entities,
                                                                "constraints": constraints}})
    assert rejected["report"]["status"] == "contradictory", rejected
    assert rejected["entities"] == []
    assert "不包含整圆相切点" in rejected["report"]["diagnostics"][0]


def test_full_circle_internal_tangent_accepts_contact_on_arc():
    sketch = {"name": "整圆内切", "entities": [
        {"entity_id": "fixed", "type": "circle", "center": [0, 0], "radius": 5, "construction": True},
        authored_arc({"entity_id": "arc", "type": "arc", "start": [3.8, -1.7], "through": [5.8, 0.3],
         "end": [3.8, 2.3], "construction": True}),
    ], "constraints": [
        {"kind": "fixed", "entity_ids": ["fixed"]},
        {"kind": "radius", "entity_ids": ["arc"], "value": 2},
        {"kind": "tangent", "entity_ids": ["fixed", "arc"]},
    ]}
    report, _, shapes = solve_sketch(sketch, return_entity_edges=True)
    assert report["status"] == "underconstrained", report
    circle, arc = shapes["fixed"], shapes["arc"]
    direction = (arc.arcCenter() - circle.arcCenter()).normalized()
    assert (circle.arcCenter() + direction * circle.radius() - (arc.arcCenter() + direction * arc.radius())).Length < 1e-6
    assert (arc.arcCenter() - circle.arcCenter()).Length == pytest.approx(3, abs=1e-6)


@pytest.mark.parametrize("with_tangent", [False, True])
def test_solver_cannot_replace_a_multi_turn_arc_with_a_different_three_point_arc(with_tangent):
    sketch = {"name": "三点弧不能多周", "entities": [
        authored_arc({"entity_id": "arc", "type": "arc", "start": [10, 0], "through": [15, 5], "end": [10, 10]}),
    ], "constraints": [{"kind": "radius", "entity_ids": ["arc"], "value": 5},
                       {"kind": "length", "entity_ids": ["arc"], "value": 15 * math.pi}]}
    if with_tangent:
        sketch["entities"].append({"entity_id": "line", "type": "line", "start": [0, 0], "end": [10, 0]})
        sketch["constraints"] += [{"kind": "fixed", "entity_ids": ["line"]},
                                   {"kind": "tangent", "entity_ids": ["line", "arc"]}]
    result = preview_sketch({"source_version": 1, "sketch": sketch})
    assert result["report"]["status"] in ("contradictory", "invalid_geometry"), result
    assert result["entities"] == []
