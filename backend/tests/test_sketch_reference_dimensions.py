from sketch_fixtures import authored_arc
import copy
import math

import cadquery as cq
import pytest
from pydantic import ValidationError

from app.domain import Sketch, SketchSolveReport
from app.sketch_solver import preview_sketch, solve_sketch
from test_sketch_axis_distance import axis_rectangle


DIMENSIONS = ["length", "radius", "diameter", "distance", "horizontal_distance",
              "vertical_distance", "angle", "orientation", "arc_angle"]


def reference(kind, ids, constraint_id="ref", **extra):
    return {"constraint_id": constraint_id, "kind": kind, "entity_ids": ids,
            "driving": False, "value": None, **extra}


def measured(result):
    return {row["constraint_id"]: row["value"] for row in result["report"]["reference_dimensions"]}


def sketch_with(entities, constraints=()):
    return {"sketch_id": "reference-dimensions", "name": "实测参考尺寸",
            "entities": entities, "constraints": list(constraints)}


def test_old_constraint_and_report_defaults_keep_driving_and_empty_measurements():
    sketch = Sketch.model_validate(sketch_with([
        {"entity_id": "a", "type": "line", "start": [0, 0], "end": [5, 0]}],
        [{"kind": "length", "entity_ids": ["a"], "value": 5}]))
    assert sketch.constraints[0].driving is True
    result = solve_sketch(sketch)
    assert result["reference_dimensions"] == []
    result.pop("reference_dimensions")
    assert SketchSolveReport.model_validate(result).reference_dimensions == []


@pytest.mark.parametrize("delta", [(0, 0), (-4, 6), (12, -9)])
@pytest.mark.parametrize("fixed", [False, True])
def test_point_references_measure_zero_signed_values_without_moving_or_constraining(delta, fixed):
    sketch = sketch_with([
        {"entity_id": "b", "type": "point", "position": [10 + delta[0], 8 + delta[1]]},
        {"entity_id": "a", "type": "point", "position": [10, 8]}],
        [{"constraint_id": "fixed-a", "kind": "fixed", "entity_ids": ["a"]}] if fixed else [])
    plain = preview_sketch({"sketch": sketch, "source_version": 7})
    sketch["constraints"].extend(reference(kind, ["a", "b"], kind, positions=[0.25, 0.75])
                                 for kind in ("distance", "horizontal_distance", "vertical_distance"))
    sketch["constraints"].append(reference("distance", ["a", "b"], "duplicate"))
    result = preview_sketch({"sketch": sketch, "source_version": 7})
    assert result["entities"] == plain["entities"]
    assert result["source_version"] == 7
    report = result["report"]
    assert report["degrees_of_freedom"] == (2 if fixed else 4)
    assert report["redundant_constraints"] == report["wire_count"] == 0
    assert report["constraint_count"] == len(sketch["constraints"])
    assert measured(result) == pytest.approx({"distance": math.hypot(*delta), "duplicate": math.hypot(*delta),
                                             "horizontal_distance": delta[0], "vertical_distance": delta[1]})


@pytest.mark.parametrize("kind", ["line", "arc-upper", "arc-lower", "circle"])
def test_reference_only_curve_keeps_the_original_solver_result_and_physical_dofs(kind):
    item = ({"entity_id": "a", "type": "line", "start": [0, 0], "end": [3, 4]}
            if kind == "line" else {"entity_id": "a", "type": "circle", "center": [2, 3], "radius": 5}
            if kind == "circle" else authored_arc({"entity_id": "a", "type": "arc", "start": [5, 0],
                                      "through": [0, 5 if kind == "arc-upper" else -5], "end": [-5, 0]}))
    sketch = sketch_with([item])
    plain, plain_wires, plain_shapes = solve_sketch(sketch, return_entity_edges=True)
    sketch["constraints"] = [reference("length", ["a"], "length")]
    if kind != "line":
        sketch["constraints"].append(reference("diameter", ["a"], "diameter"))
    report, wires, shapes = solve_sketch(sketch, return_entity_edges=True)
    assert report["status"] == plain["status"] == "underconstrained", report
    assert report["degrees_of_freedom"] == plain["degrees_of_freedom"] == (4 if kind == "line" else 3 if kind == "circle" else 5)
    assert report["redundant_constraints"] == 0
    assert len(wires) == len(plain_wires)
    assert shapes["a"].Length() == pytest.approx(plain_shapes["a"].Length(), abs=1e-8)
    values = {row["constraint_id"]: row["value"] for row in report["reference_dimensions"]}
    assert values["length"] == pytest.approx(5 if kind == "line" else 10 * math.pi if kind == "circle" else 5 * math.pi)
    if kind != "line":
        assert values["diameter"] == pytest.approx(10)


@pytest.mark.parametrize("length,width", [(20, 10), (28, 14), (-20, 10), (20, -10)])
def test_driven_rectangle_reference_values_follow_actual_solution_and_preserve_material(tmp_path, length, width):
    sketch = axis_rectangle()
    sketch["constraints"][-2]["value"], sketch["constraints"][-1]["value"] = length, width
    plain, plain_wires, _ = solve_sketch(sketch, return_entity_edges=True)
    sketch["constraints"].extend([
        reference("length", ["e0"], "edge-length"),
        reference("distance", ["e0", "e1"], "diagonal", positions=[0, 1]),
        reference("horizontal_distance", ["e1", "e0"], "reverse-x", positions=[1, 0]),
        reference("vertical_distance", ["e0", "e1"], "y", positions=[0, 1]),
        reference("orientation", ["e0"], "orientation"),
        reference("angle", ["e0", "e1"], "angle"),
    ])
    result = preview_sketch({"sketch": sketch, "source_version": 4})
    report, wires, _ = solve_sketch(sketch, return_entity_edges=True)
    assert report["status"] == plain["status"] == "fully_constrained", report
    assert report["degrees_of_freedom"] == plain["degrees_of_freedom"] == 0
    assert report["redundant_constraints"] == plain["redundant_constraints"]
    assert report["constraint_count"] == len(sketch["constraints"])
    assert measured(result) == pytest.approx({"edge-length": abs(length), "diagonal": math.hypot(length, width),
        "reverse-x": -length, "y": width, "orientation": 0 if length > 0 else -180,
        "angle": -90 if length * width > 0 else 90}, abs=1e-6)
    body = cq.Solid.extrudeLinear(wires[0], [], cq.Vector(0, 0, 4))
    original = cq.Solid.extrudeLinear(plain_wires[0], [], cq.Vector(0, 0, 4))
    expected = cq.Solid.makeBox(abs(length), abs(width), 4, cq.Vector(min(0, length), min(0, width), 0))
    path = tmp_path / "reference-rectangle.step"
    cq.exporters.export(body, str(path))
    restored = cq.importers.importStep(str(path)).val()
    assert restored.isValid() and len(restored.Solids()) == 1
    for other in (original, expected):
        assert restored.cut(other).Volume() < 1e-6 and other.cut(restored).Volume() < 1e-6


@pytest.mark.parametrize("upper", [False, True])
def test_arc_references_measure_actual_supporting_circle_length_and_cq_sweep_after_driven_change(upper):
    sketch = sketch_with([authored_arc({"entity_id": "arc", "type": "arc", "start": [5, 0],
        "through": [0, 5 if upper else -5], "end": [-5, 0], "construction": True})], [
        {"kind": "fixed_point", "entity_ids": ["arc"], "value": 0},
        {"kind": "radius", "entity_ids": ["arc"], "value": 7},
        {"kind": "arc_angle", "entity_ids": ["arc"], "value": -120 if upper else 120},
        *[reference(kind, ["arc"], kind) for kind in ("length", "radius", "diameter", "arc_angle")]])
    result = preview_sketch({"sketch": sketch, "source_version": 3})
    assert result["report"]["status"] == "underconstrained", result
    assert result["report"]["degrees_of_freedom"] == 1
    assert measured(result) == pytest.approx({"length": 7 * 2 * math.pi / 3, "radius": 7, "diameter": 14,
                                             "arc_angle": -120 if upper else 120}, abs=1e-6)
    _, _, edges = solve_sketch(sketch, return_entity_edges=True)
    assert edges["arc"].radius() == pytest.approx(7, abs=1e-7)
    assert edges["arc"].Length() == pytest.approx(measured(result)["length"], abs=1e-7)


def test_circle_references_follow_driving_radius_without_changing_the_solver_or_adding_redundancy():
    sketch = sketch_with([{"entity_id": "circle", "type": "circle", "center": [2, 3], "radius": 5}],
                         [{"kind": "radius", "entity_ids": ["circle"], "value": 7}])
    plain = preview_sketch({"sketch": sketch, "source_version": 8})
    sketch["constraints"].extend(reference(kind, ["circle"], kind) for kind in ("length", "radius", "diameter"))
    result = preview_sketch({"sketch": sketch, "source_version": 8})
    assert result["entities"] == plain["entities"]
    assert result["report"]["degrees_of_freedom"] == plain["report"]["degrees_of_freedom"] == 2
    assert result["report"]["redundant_constraints"] == plain["report"]["redundant_constraints"] == 0
    assert measured(result) == pytest.approx({"length": 14 * math.pi, "radius": 7, "diameter": 14})


@pytest.mark.parametrize("degrees", [0, 45, -45, 180, 179.999, -179.999])
def test_reference_orientation_has_a_signed_principal_value(degrees):
    angle = math.radians(degrees)
    sketch = sketch_with([{"entity_id": "a", "type": "line", "start": [2, 3],
                           "end": [2 + 5 * math.cos(angle), 3 + 5 * math.sin(angle)], "construction": True}],
                         [{"kind": "fixed", "entity_ids": ["a"]}, reference("orientation", ["a"])])
    result = preview_sketch({"sketch": sketch, "source_version": 2})
    assert result["report"]["degrees_of_freedom"] == 0
    assert measured(result)["ref"] == pytest.approx((degrees + 180) % 360 - 180, abs=1e-7)


@pytest.mark.parametrize("end_y,sweep", [(5, 270), (-5, -270)])
def test_reference_arc_angle_preserves_major_arc_instead_of_the_short_arc(end_y, sweep):
    sketch = sketch_with([authored_arc({"entity_id": "a", "type": "arc", "start": [5, 0], "through": [-5, 0],
                           "end": [0, end_y], "construction": True})],
                         [{"kind": "fixed", "entity_ids": ["a"]}, reference("arc_angle", ["a"], "sweep"),
                          reference("length", ["a"], "length")])
    result = preview_sketch({"sketch": sketch, "source_version": 2})
    assert result["report"]["degrees_of_freedom"] == 0
    assert measured(result) == pytest.approx({"sweep": sweep, "length": 5 * 3 * math.pi / 2}, abs=1e-7)


@pytest.mark.parametrize("upper", [False, True])
@pytest.mark.parametrize("reverse", [False, True])
def test_arc_parameter_distance_and_ordered_tangent_angle_use_actual_edges(upper, reverse):
    ids = ["line", "arc"] if reverse else ["arc", "line"]
    sketch = sketch_with([
        authored_arc({"entity_id": "arc", "type": "arc", "start": [5, 0], "through": [0, 5 if upper else -5], "end": [-5, 0], "construction": True}),
        {"entity_id": "line", "type": "line", "start": [2, 3], "end": [6, 7], "construction": True}], [
        {"kind": "fixed", "entity_ids": ["arc"]}, {"kind": "fixed", "entity_ids": ["line"]},
        reference("distance", ids, "distance", positions=[0.75, 0.25] if reverse else [0.25, 0.75]),
        reference("angle", ids, "angle")])
    result = preview_sketch({"sketch": sketch, "source_version": 2})
    assert result["report"]["status"] == "fully_constrained", result
    arc = cq.Edge.makeThreePointArc(*(cq.Vector(*sketch["entities"][0][field], 0) for field in ("start", "through", "end")))
    assert measured(result)["distance"] == pytest.approx((arc.positionAt(0.25) - cq.Vector(5, 6, 0)).Length, abs=1e-7)
    first = cq.Vector(1, 1, 0) if reverse else arc.tangentAt(1)
    second = arc.tangentAt(0) if reverse else cq.Vector(1, 1, 0)
    expected = math.degrees(math.atan2(second.x * first.y - second.y * first.x, second.dot(first)))
    expected = (expected + 180) % 360 - 180
    assert measured(result)["angle"] == pytest.approx(expected, abs=1e-7)


def test_contradictory_or_invalid_geometry_never_returns_reference_values():
    sketch = sketch_with([{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": 5}], [
        {"kind": "radius", "entity_ids": ["circle"], "value": 5},
        {"kind": "diameter", "entity_ids": ["circle"], "value": 12}, reference("length", ["circle"])])
    result = preview_sketch({"sketch": sketch, "source_version": 5})
    assert result["report"]["status"] == "contradictory" and not result["entities"]
    assert result["report"]["reference_dimensions"] == []
    sketch = sketch_with([{"entity_id": "a", "type": "line", "start": [0, 0], "end": [5, 0], "construction": True}],
                         [{"kind": "fixed_point", "entity_ids": ["a"], "value": 0},
                          {"kind": "length", "entity_ids": ["a"], "value": 1e-12}, reference("length", ["a"])])
    result = preview_sketch({"sketch": sketch, "source_version": 5})
    assert result["report"]["status"] == "invalid_geometry" and result["report"]["reference_dimensions"] == []


@pytest.mark.parametrize("constraint", [
    reference("length", ["a"], value=0), reference("length", ["a"], value=4),
    reference("fixed", ["a"]), reference("fixed_point", ["a"]), reference("symmetry", ["a", "b", "p"]),
    reference("length", ["a"], driving="false"), reference("length", ["a"], driving=0),
    reference("length", ["a"], measured_value=5), reference("radius", ["a"]),
    reference("distance", ["a", "a"]), reference("distance", ["a", "missing"]),
    reference("distance", ["a", "b"], positions=[0, math.inf]), reference("distance", ["a", "b"], positions=[0, 1.1]),
    reference("orientation", ["p"]), reference("arc_angle", ["a"]),
    {"kind": "distance", "entity_ids": ["a", "b"], "value": 0},
])
def test_reference_contract_preserves_original_trust_boundary(constraint):
    with pytest.raises(ValidationError):
        Sketch.model_validate(sketch_with([
            {"entity_id": "a", "type": "line", "start": [0, 0], "end": [5, 0]},
            {"entity_id": "b", "type": "line", "start": [0, 3], "end": [5, 3]},
            {"entity_id": "p", "type": "point", "position": [0, 0]}], [copy.deepcopy(constraint)]))


@pytest.mark.parametrize("mutation", ["duplicate", "nonfinite", "failure"])
def test_report_rejects_duplicate_nonfinite_and_failed_measurements(mutation):
    report = solve_sketch(sketch_with([{"entity_id": "a", "type": "line", "start": [0, 0], "end": [5, 0]}]))
    report["reference_dimensions"] = [{"constraint_id": "ref", "kind": "length", "value": 5}]
    if mutation == "duplicate":
        report["reference_dimensions"] *= 2
    elif mutation == "nonfinite":
        report["reference_dimensions"][0]["value"] = math.nan
    else:
        report["status"] = "contradictory"
    with pytest.raises(ValidationError):
        SketchSolveReport.model_validate(report)
