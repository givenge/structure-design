from sketch_fixtures import authored_arc
import copy
import math

import cadquery as cq
import pytest
from pydantic import ValidationError

from app.domain import Sketch
from app.sketch_solver import preview_sketch, solve_sketch


def line_relation(kind, reverse=False):
    return {"sketch_id": "point-line", "name": "点与直线关系", "entities": [
        {"entity_id": "p", "type": "point", "position": [20, 30]},
        {"entity_id": "curve", "type": "line", "start": [-4, 2], "end": [8, 6], "construction": True},
    ], "constraints": [{"constraint_id": "fixed", "kind": "fixed", "entity_ids": ["curve"]},
                       {"constraint_id": "relation", "kind": kind,
                        "entity_ids": ["curve", "p"] if reverse else ["p", "curve"]}]}


@pytest.mark.parametrize("kind", ["midpoint", "point_on_line"])
@pytest.mark.parametrize("reverse", [False, True])
def test_point_line_relations_have_their_actual_rank_and_allow_either_order(kind, reverse):
    sketch = line_relation(kind, reverse)
    result = preview_sketch({"source_version": 7, "sketch": sketch})
    assert result["source_version"] == 7
    report = result["report"]
    assert report["degrees_of_freedom"] == (0 if kind == "midpoint" else 1), report
    assert report["status"] == ("fully_constrained" if kind == "midpoint" else "underconstrained")
    assert report["redundant_constraints"] == 0 and report["wire_count"] == 0
    point, line = result["entities"]
    assert point["construction"] is True
    assert line["start"] == pytest.approx([-4, 2], abs=1e-7)
    assert line["end"] == pytest.approx([8, 6], abs=1e-7)
    if kind == "midpoint":
        assert point["position"] == pytest.approx([2, 4], abs=1e-7)
    else:
        x, y = point["position"]
        assert 12 * (y - 2) - 4 * (x + 4) == pytest.approx(0, abs=1e-6)
        # The relation uses the supporting line, so it also accepts its extension.
        assert ((x + 4) * 12 + (y - 2) * 4) / 160 > 1
    _, wires, shapes = solve_sketch(sketch, return_entity_edges=True)
    assert not wires and shapes["p"].ShapeType() == "Vertex" and shapes["curve"].ShapeType() == "Edge"


@pytest.mark.parametrize("major", [False, True])
@pytest.mark.parametrize("mirrored", [False, True])
def test_arc_midpoint_is_the_actual_half_parameter_not_the_chord_midpoint(major, mirrored):
    arc = authored_arc({"entity_id": "curve", "type": "arc", "start": [5, 0],
           "through": [-5, 0] if major else [5 / math.sqrt(2), 5 / math.sqrt(2)],
           "end": [0, 5], "construction": True})
    if mirrored:
        for field in ("start", "through", "end"):
            arc[field][1] *= -1
        arc["support_circle"]["center_mm"][1] *= -1
    expected = cq.Edge.makeThreePointArc(*(cq.Vector(*arc[field], 0) for field in ("start", "through", "end")))
    sketch = line_relation("midpoint", mirrored)
    sketch["entities"][1] = arc
    for radius in (5, 8):
        scaled = copy.deepcopy(sketch)
        for field in ("start", "through", "end"):
            scaled["entities"][1][field] = [value * radius / 5 for value in arc[field]]
        scaled["entities"][1]["support_circle"] = {
            "center_mm": [value * radius / 5 for value in arc["support_circle"]["center_mm"]],
            "radius_mm": arc["support_circle"]["radius_mm"] * radius / 5,
        }
        result = preview_sketch({"source_version": 2, "sketch": scaled})
        assert result["report"]["status"] == "fully_constrained", result
        assert result["report"]["degrees_of_freedom"] == 0 and result["report"]["wire_count"] == 0
        target = [value * radius / 5 for value in expected.positionAt(0.5).toTuple()[:2]]
        assert result["entities"][0]["position"] == pytest.approx(target, abs=1e-7)
        chord_mid = [radius / 2, (-1 if mirrored else 1) * radius / 2]
        assert math.dist(result["entities"][0]["position"], chord_mid) > 1


@pytest.mark.parametrize("kind, expected", [("midpoint", 2), ("point_on_line", 1)])
def test_duplicate_point_relation_reports_real_scalar_redundancy(kind, expected):
    sketch = line_relation(kind)
    sketch["constraints"].append({"constraint_id": "duplicate", "kind": kind, "entity_ids": ["curve", "p"]})
    report = solve_sketch(sketch)
    assert report["status"] == "overconstrained", report
    assert report["redundant_constraints"] == expected
    assert report["degrees_of_freedom"] == (0 if kind == "midpoint" else 1)


@pytest.mark.parametrize("kind", ["midpoint", "point_on_line"])
def test_fixed_wrong_point_relation_is_rejected_with_no_preview_entities(kind):
    sketch = line_relation(kind)
    sketch["constraints"].append({"kind": "fixed", "entity_ids": ["p"]})
    result = preview_sketch({"source_version": 1, "sketch": sketch})
    assert result["report"]["status"] == "contradictory" and result["entities"] == []
    assert result["report"]["diagnostics"]


@pytest.mark.parametrize("kind, ids, extra", [
    ("midpoint", ["curve", "curve"], {}), ("midpoint", ["p"], {}),
    ("midpoint", ["p", "circle"], {}), ("point_on_line", ["p", "arc"], {}),
    ("point_on_line", ["curve", "other-line"], {}), ("midpoint", ["p", "curve"], {"value": 0.5}),
    ("point_on_line", ["p", "curve"], {"positions": [0, 1]}),
])
def test_point_relation_contract_rejects_unsupported_pairs_or_extra_parameters(kind, ids, extra):
    sketch = line_relation(kind)
    sketch["entities"] += [
        {"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": 5},
        authored_arc({"entity_id": "arc", "type": "arc", "start": [5, 0], "through": [0, 5], "end": [-5, 0]}),
        {"entity_id": "other-line", "type": "line", "start": [0, 0], "end": [1, 0]},
    ]
    sketch["constraints"] = [{"kind": kind, "entity_ids": ids, **extra}]
    with pytest.raises(ValidationError):
        Sketch.model_validate(sketch)


def test_point_on_line_accepts_a_short_valid_line_and_rejects_a_zero_length_line():
    sketch = line_relation("point_on_line")
    sketch["entities"][0]["position"] = [0.003, 0.005]
    sketch["entities"][1].update(start=[0, 0], end=[0.001, 0])
    result = preview_sketch({"source_version": 1, "sketch": sketch})
    assert result["report"]["status"] == "underconstrained" and result["report"]["degrees_of_freedom"] == 1
    assert result["entities"][0]["position"][1] == pytest.approx(0, abs=1e-8)
    sketch["entities"][1]["end"] = [0, 0]
    with pytest.raises(ValidationError):
        Sketch.model_validate(sketch)


@pytest.mark.parametrize("length", [0.01, 2e-6, 1e-6])
def test_short_fixed_line_with_far_point_keeps_one_sliding_dof(length):
    sketch = line_relation("point_on_line")
    sketch["entities"][0]["position"] = [30, 0]
    sketch["entities"][1].update(start=[0, 0], end=[length, 0])
    result = preview_sketch({"source_version": 1, "sketch": sketch})
    assert result["report"]["status"] == "underconstrained", result
    assert result["report"]["degrees_of_freedom"] == 1 and result["report"]["redundant_constraints"] == 0
    assert result["entities"][0]["position"] == pytest.approx([30, 0], abs=1e-8)


@pytest.mark.parametrize("length", [20, 1e-6])
def test_unfixed_line_midpoint_implies_point_on_line_without_losing_a_dof(length):
    sketch = line_relation("midpoint")
    sketch["entities"][0]["position"] = [length / 2, 0]
    sketch["entities"][1].update(start=[0, 0], end=[length, 0])
    sketch["constraints"] = [sketch["constraints"][1], {"kind": "point_on_line", "entity_ids": ["curve", "p"]}]
    result = preview_sketch({"source_version": 1, "sketch": sketch})
    assert result["report"]["status"] == "overconstrained", result
    assert result["report"]["degrees_of_freedom"] == 4 and result["report"]["redundant_constraints"] == 1


@pytest.mark.parametrize("anchor", ["endpoint", "dimensions"])
def test_tiny_line_point_relation_does_not_discard_independent_unit_constraints(anchor):
    sketch = line_relation("point_on_line")
    sketch["entities"][0]["position"] = [30, 0]
    sketch["entities"][1].update(start=[0, 0], end=[1e-6, 0])
    sketch["constraints"] = sketch["constraints"][1:]
    sketch["constraints"] += ([{"kind": "fixed_point", "entity_ids": ["curve"], "value": 0}]
                              if anchor == "endpoint" else [
                                  {"kind": "length", "entity_ids": ["curve"], "value": 1e-6},
                                  {"kind": "orientation", "entity_ids": ["curve"], "value": 0}])
    result = preview_sketch({"source_version": 1, "sketch": sketch})
    assert result["report"]["status"] == "underconstrained", result
    assert result["report"]["degrees_of_freedom"] == 3 and result["report"]["redundant_constraints"] == 0


@pytest.mark.parametrize("length, angle", [(1e-6, 31), (2e-7, 0)])
def test_large_coordinate_tiny_line_midpoint_still_implies_point_on_line(length, angle):
    start = [9900, 9000]
    direction = [math.cos(math.radians(angle)), math.sin(math.radians(angle))]
    end = [a + length * d for a, d in zip(start, direction)]
    middle = [a + (b - a) / 2 for a, b in zip(start, end)]
    edge = cq.Edge.makeLine(cq.Vector(*start, 0), cq.Vector(*end, 0))
    assert edge.isValid() and edge.Length() > 1e-7
    sketch = line_relation("midpoint")
    sketch["entities"][0]["position"] = middle
    sketch["entities"][1].update(start=start, end=end)
    sketch["constraints"] = [sketch["constraints"][1], {"kind": "point_on_line", "entity_ids": ["curve", "p"]}]
    result = preview_sketch({"source_version": 1, "sketch": sketch})
    assert result["report"]["status"] == "overconstrained", result
    assert result["report"]["degrees_of_freedom"] == 4 and result["report"]["redundant_constraints"] == 1
