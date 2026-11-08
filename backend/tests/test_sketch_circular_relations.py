import copy
import math

import cadquery as cq
import pytest
from pydantic import ValidationError

from app.domain import Sketch
from app.sketch_solver import preview_sketch, solve_sketch
from sketch_fixtures import authored_arc


def circular_entity(entity_id, kind, center, radius, clockwise=False):
    if kind == "circle":
        return {"entity_id": entity_id, "type": kind, "center": center, "radius": radius, "construction": True}
    x, y = center
    return authored_arc({"entity_id": entity_id, "type": kind, "start": [x + radius, y],
            "through": [x, y + (-radius if clockwise else radius)], "end": [x - radius, y], "construction": True})


def circular_relation(reference="circle", target="circle", reverse=False, clockwise=False):
    return {"sketch_id": "circular-relations", "name": "同心与直径", "entities": [
        circular_entity("reference", reference, [10, 8], 2, clockwise),
        circular_entity("target", target, [12, 11], 5, clockwise),
    ], "constraints": [{"constraint_id": "anchor", "kind": "fixed", "entity_ids": ["reference"]},
                       {"constraint_id": "centers", "kind": "concentric",
                        "entity_ids": ["target", "reference"] if reverse else ["reference", "target"]}]}


@pytest.mark.parametrize("kind", ["circle", "arc"])
def test_diameter_alone_uses_the_supporting_circle_and_keeps_position_free(kind):
    sketch = {"sketch_id": "diameter-only", "name": "直径", "entities": [
        circular_entity("target", kind, [12, 11], 5)],
        "constraints": [{"kind": "diameter", "entity_ids": ["target"], "value": 12}]}
    report, wires, shapes = solve_sketch(sketch, return_entity_edges=True)
    assert report["status"] == "underconstrained", report
    assert report["degrees_of_freedom"] == (2 if kind == "circle" else 4)
    assert report["redundant_constraints"] == 0 and not wires
    assert shapes["target"].radius() == pytest.approx(6, abs=1e-7)


@pytest.mark.parametrize("reference,target", [("circle", "circle"), ("circle", "arc"), ("arc", "circle"), ("arc", "arc")])
@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("clockwise", [False, True])
def test_concentric_has_two_center_residuals_without_equal_radii(reference, target, reverse, clockwise):
    sketch = circular_relation(reference, target, reverse, clockwise)
    report, wires, shapes = solve_sketch(sketch, return_entity_edges=True)
    assert report["status"] == "underconstrained", report
    assert report["degrees_of_freedom"] == (1 if target == "circle" else 3)
    assert report["redundant_constraints"] == 0 and not wires
    assert shapes["reference"].arcCenter().toTuple() == pytest.approx((10, 8, 0), abs=1e-7)
    assert shapes["target"].arcCenter().toTuple() == pytest.approx((10, 8, 0), abs=1e-7)
    assert shapes["reference"].radius() == pytest.approx(2)
    assert shapes["target"].radius() == pytest.approx(5)
    sketch["constraints"].append({"kind": "diameter", "entity_ids": ["target"], "value": 12})
    result = preview_sketch({"source_version": 8, "sketch": sketch})
    assert result["source_version"] == 8
    assert result["report"]["degrees_of_freedom"] == (0 if target == "circle" else 2), result
    assert result["report"]["redundant_constraints"] == 0
    _, _, shapes = solve_sketch(sketch, return_entity_edges=True)
    assert shapes["target"].radius() == pytest.approx(6, abs=1e-7)


@pytest.mark.parametrize("kind", ["circle", "arc"])
def test_radius_and_diameter_share_one_physical_dof_and_report_conflict(kind):
    sketch = circular_relation(target=kind)
    sketch["constraints"] += [{"kind": "radius", "entity_ids": ["target"], "value": 5},
                              {"kind": "diameter", "entity_ids": ["target"], "value": 10}]
    report = solve_sketch(sketch)
    assert report["status"] == "overconstrained", report
    assert report["redundant_constraints"] == 1
    assert report["degrees_of_freedom"] == (0 if kind == "circle" else 2)
    sketch["constraints"][-1]["value"] = 12
    result = preview_sketch({"source_version": 1, "sketch": sketch})
    assert result["report"]["status"] == "contradictory" and result["entities"] == []


def test_fixed_different_centers_cannot_be_made_concentric():
    sketch = circular_relation()
    sketch["constraints"].append({"kind": "fixed", "entity_ids": ["target"]})
    result = preview_sketch({"source_version": 1, "sketch": sketch})
    assert result["report"]["status"] == "contradictory" and not result["entities"]


@pytest.mark.parametrize("diameter", [10, 12])
@pytest.mark.parametrize("clockwise", [False, True])
def test_concentric_diameter_arc_and_chord_create_the_actual_half_cylinder(diameter, clockwise):
    sketch = circular_relation(target="arc", clockwise=clockwise)
    arc = sketch["entities"][1]
    arc["construction"] = False
    sketch["entities"].append({"entity_id": "chord", "type": "line", "start": arc["end"], "end": arc["start"]})
    sketch["constraints"] += [
        {"kind": "diameter", "entity_ids": ["target"], "value": diameter},
        {"kind": "arc_angle", "entity_ids": ["target"], "value": 180 if clockwise else -180},
        {"kind": "horizontal", "entity_ids": ["chord"]},
        {"kind": "coincident", "entity_ids": ["target", "chord"]},
        {"kind": "coincident", "entity_ids": ["chord", "target"]},
    ]
    report, wires, shapes = solve_sketch(sketch, return_entity_edges=True)
    assert report["status"] == "fully_constrained" and report["degrees_of_freedom"] == 0, report
    assert report["wire_count"] == report["closed_wire_count"] == 1
    radius = diameter / 2
    assert shapes["target"].arcCenter().toTuple() == pytest.approx((10, 8, 0), abs=1e-7)
    assert shapes["target"].radius() == pytest.approx(radius, abs=1e-7)
    assert shapes["target"].Length() == pytest.approx(math.pi * radius, abs=1e-7)
    assert shapes["target"].startPoint().toTuple() == pytest.approx((10 + radius, 8, 0), abs=1e-6)
    assert shapes["target"].endPoint().toTuple() == pytest.approx((10 - radius, 8, 0), abs=1e-6)
    assert shapes["target"].positionAt(0.5).toTuple() == pytest.approx((10, 8 + (-radius if clockwise else radius), 0), abs=1e-6)
    actual = cq.Solid.extrudeLinear(wires[0], [], cq.Vector(0, 0, 4))
    cylinder = cq.Solid.makeCylinder(radius, 4, cq.Vector(10, 8, 0))
    halfspace = cq.Solid.makeBox(2 * radius + 2, radius + 1, 4,
                               cq.Vector(9 - radius, 7 - radius if clockwise else 8, 0))
    expected = cylinder.intersect(halfspace)
    assert actual.isValid() and len(actual.Solids()) == 1
    assert actual.Volume() == pytest.approx(math.pi * radius ** 2 * 2, abs=1e-6)
    assert actual.cut(expected).Volume() < 1e-6
    assert expected.cut(actual).Volume() < 1e-6


@pytest.mark.parametrize("kind,ids,extra", [
    ("concentric", ["reference"], {}), ("concentric", ["reference", "reference"], {}),
    ("concentric", ["reference", "line"], {}), ("concentric", ["reference", "point"], {}),
    ("concentric", ["reference", "missing"], {}), ("concentric", ["reference", "target"], {"value": 1}),
    ("concentric", ["reference", "target"], {"positions": [0, 1]}),
    ("diameter", ["reference", "target"], {"value": 10}), ("diameter", ["line"], {"value": 10}),
    ("diameter", ["point"], {"value": 10}), ("diameter", ["target"], {}),
    ("diameter", ["target"], {"value": 0}), ("diameter", ["target"], {"value": -1}),
    ("diameter", ["target"], {"value": math.nan}), ("diameter", ["target"], {"value": math.inf}),
    ("diameter", ["target"], {"value": 10, "positions": [0, 1]}),
])
def test_circular_relation_contract_rejects_invalid_entities_and_arguments(kind, ids, extra):
    sketch = circular_relation()
    sketch["entities"] += [{"entity_id": "line", "type": "line", "start": [0, 0], "end": [1, 0]},
                           {"entity_id": "point", "type": "point", "position": [0, 0]}]
    sketch["constraints"] = [{"kind": kind, "entity_ids": ids, **extra}]
    with pytest.raises(ValidationError):
        Sketch.model_validate(copy.deepcopy(sketch))
