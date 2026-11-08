from sketch_fixtures import authored_arc
import json
import math

import cadquery as cq
import pytest

from app.sketch_solver import _arc_dof, solve_sketch


@pytest.mark.parametrize("mirrored", [False, True])
def test_cyclic_concentric_major_arc_keeps_free_center_and_actual_scalar_rank(mirrored):
    sign = -1 if mirrored else 1
    arc = authored_arc({"entity_id": "arc", "type": "arc", "construction": True,
           "start": [-5, -5], "through": [-15, -5], "end": [-10, -5 + sign * 5]})
    original = cq.Edge.makeThreePointArc(*(cq.Vector(*arc[field], 0) for field in ("start", "through", "end")))
    radial = original.startPoint() - original.arcCenter()
    sweep = math.copysign(original.Length() / original.radius(), radial.cross(original.tangentAt(0)).z)
    assert abs(sweep) == pytest.approx(3 * math.pi / 2)
    sketch = {"sketch_id": "cyclic-circular-review", "name": "无锚点同心循环", "entities": [
        {"entity_id": "first", "type": "circle", "construction": True, "center": [0, 0], "radius": 2},
        {"entity_id": "second", "type": "circle", "construction": True, "center": [20, 30], "radius": 4},
        arc,
    ], "constraints": [
        {"kind": "concentric", "entity_ids": ["first", "second"]},
        {"kind": "concentric", "entity_ids": ["second", "arc"]},
        {"kind": "concentric", "entity_ids": ["arc", "first"]},
        {"kind": "diameter", "entity_ids": ["first"], "value": 6},
        {"kind": "diameter", "entity_ids": ["second"], "value": 10},
        {"kind": "diameter", "entity_ids": ["arc"], "value": 14},
    ]}
    report, wires, shapes = solve_sketch(sketch, return_entity_edges=True)
    assert report["status"] == "overconstrained", report
    assert report["degrees_of_freedom"] == 4 and report["redundant_constraints"] == 2
    assert not wires and report["closed_wire_count"] == 0
    center = shapes["first"].arcCenter().toTuple()
    for entity_id, radius in (("first", 3), ("second", 5), ("arc", 7)):
        edge = shapes[entity_id]
        assert edge.isValid()
        assert edge.arcCenter().toTuple() == pytest.approx(center, abs=1e-7)
        assert edge.radius() == pytest.approx(radius, abs=1e-7)
    edge = shapes["arc"]
    assert edge.Length() == pytest.approx(7 * 3 * math.pi / 2, abs=1e-7)
    solved_sweep = math.copysign(edge.Length() / edge.radius(),
                               (edge.startPoint() - edge.arcCenter()).cross(edge.tangentAt(0)).z)
    assert solved_sweep == pytest.approx(sweep, abs=1e-7)
    print(json.dumps({"mirrored": mirrored, "request": sketch, "report": report,
                      "original_dof": _arc_dof(original), "solved_dof": _arc_dof(edge),
                      "original_points": [original.positionAt(p).toTuple() for p in (0, 0.5, 1)],
                      "solved_points": [edge.positionAt(p).toTuple() for p in (0, 0.5, 1)]}, ensure_ascii=False))
