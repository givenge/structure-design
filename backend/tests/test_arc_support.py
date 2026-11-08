"""The persisted circle is the actual geometry, including after solving and reload."""
import copy
import json
import math
import struct
from fractions import Fraction
from pathlib import Path

import cadquery as cq
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.arc_geometry import arc_parameters, create_arc_support, validate_arc_support
from app.cad import build_geometry
from app.domain import SketchArc
from app.drawing import _merge_cocircular_arc_edges
from app.main import create_app
from app.sketch_solver import _arc_dof, circular_arc_edge, preview_sketch, solve_sketch
import app.sketch_solver as sketch_solver
from test_sketch_arc_boundaries import assert_step_material, independent_sector
from test_sketch_chamfer import artifact_bytes, blank_project, login, preview
from test_topology_references import change

ROOT = Path(__file__).resolve().parents[2]
CREATION_CASES = json.loads((ROOT / "fixtures/arc-support-creation.json").read_text())["cases"]


def polar(degrees, radius=10, center=(0, 0)):
    angle = math.radians(degrees)
    return [center[0] + radius * math.cos(angle), center[1] + radius * math.sin(angle)]


def authored_arc(start=0, sweep=-90, through_fraction=.3, *, center=(0, 0), radius=10, entity_id="arc"):
    points = [polar(start + sweep * fraction, radius, center) for fraction in (0, through_fraction, 1)]
    return {"entity_id": entity_id, "type": "arc", "start": points[0], "through": points[1], "end": points[2],
            "construction": False, "support_circle": create_arc_support(*points)}


def fixed(entity_id):
    return {"constraint_id": "fix-" + entity_id, "kind": "fixed", "entity_ids": [entity_id]}


def sketch(entities, constraints=(), plane="XY", origin=(0, 0, 0)):
    return {"sketch_id": "persistent-arc", "name": "持久圆弧", "plane": plane, "origin": list(origin),
            "entities": entities, "constraints": list(constraints)}


@pytest.mark.parametrize("case", CREATION_CASES, ids=lambda case: case["name"])
def test_exact_creator_matches_shared_binary64_fixture(case):
    points = [case[key] for key in ("start", "through", "end")]
    if case["support_circle"] is None:
        with pytest.raises(ValueError):
            create_arc_support(*points)
        return
    support = create_arc_support(*points)
    assert support == case["support_circle"]
    assert [struct.pack(">d", value).hex() for value in (*support["center_mm"], support["radius_mm"])] == case["bits"]
    assert validate_arc_support(*points, support)


def test_domain_uses_the_same_exact_binary64_area_budget_as_creation():
    points = [[0, 0], [1, 0], [0, 1e-9]]
    assert Fraction(points[2][1]) > Fraction(1, 1_000_000_000)
    data = {"entity_id": "arc", "type": "arc", "start": points[0], "through": points[1], "end": points[2],
            "support_circle": create_arc_support(*points)}
    assert validate_arc_support(*points, data["support_circle"])
    assert SketchArc.model_validate(data).support_circle.model_dump() == data["support_circle"]
    below = copy.deepcopy(data)
    below["end"][1] = math.nextafter(1e-9, 0)
    with pytest.raises(ValueError):
        create_arc_support(below["start"], below["through"], below["end"])
    assert not validate_arc_support(below["start"], below["through"], below["end"], below["support_circle"])
    with pytest.raises(ValidationError):
        SketchArc.model_validate(below)


@pytest.mark.parametrize("case", [case for case in CREATION_CASES if case["support_circle"] is not None],
                         ids=lambda case: case["name"])
def test_every_mathematically_created_fixture_meets_actual_kernel_budget_or_explicitly_rejects(case, tmp_path):
    data = {"entity_id": "arc", "type": "arc", **{key: case[key] for key in ("start", "through", "end", "support_circle")}}
    original = copy.deepcopy(data)
    result = preview_sketch({"sketch": sketch([data], [fixed("arc")]), "source_version": 1})
    (tmp_path / "runtime.json").write_text(json.dumps({"case": case["name"], "input": data, "result": result}, indent=2))
    assert data == original
    if result["report"]["status"] == "invalid_geometry":
        assert result["entities"] == [] and result["report"]["diagnostics"]
        return
    assert result["report"]["status"] == "fully_constrained", result
    actual = result["entities"][0]
    assert actual["support_circle"] == data["support_circle"]
    assert validate_arc_support(actual["start"], actual["through"], actual["end"], actual["support_circle"])
    for key in ("start", "through", "end"):
        assert math.dist(actual[key], data[key]) <= 1e-9


@pytest.mark.parametrize("mutation", ["missing", "stale-center", "stale-radius", "nan-center", "infinite-radius", "bad-point"])
def test_arc_contract_rejects_missing_stale_or_nonfinite_actual_support(mutation):
    data = authored_arc()
    if mutation == "missing":
        del data["support_circle"]
    elif mutation == "stale-center":
        data["support_circle"]["center_mm"][0] += .001
    elif mutation == "stale-radius":
        data["support_circle"]["radius_mm"] += .001
    elif mutation == "nan-center":
        data["support_circle"]["center_mm"][0] = float("nan")
    elif mutation == "infinite-radius":
        data["support_circle"]["radius_mm"] = float("inf")
    else:
        data["through"][1] += .001
    with pytest.raises(ValidationError):
        SketchArc.model_validate(data)


@pytest.mark.parametrize("sweep", [90, -90, 180, -180, 270, -270])
def test_real_explicit_arc_and_five_fixed_preview_json_roundtrips_preserve_circle_and_through_role(sweep):
    data = authored_arc(17, sweep, .27)
    original = copy.deepcopy(data)
    support = copy.deepcopy(data["support_circle"])
    geometry = arc_parameters(data["start"], data["through"], data["end"], support)
    edge = circular_arc_edge(geometry["center"], geometry["radius"], geometry["start"], geometry["sweep"])
    assert edge.isValid() and edge.radius() == support["radius_mm"]
    assert edge.arcCenter().toTuple()[:2] == tuple(support["center_mm"])
    assert _arc_dof(edge)[4] == pytest.approx(-math.radians(sweep), abs=1e-12)
    draft = sketch([data], [fixed("arc")])
    for _ in range(5):
        result = preview_sketch({"sketch": draft, "source_version": 7})
        assert result["source_version"] == 7 and result["report"]["degrees_of_freedom"] == 0
        solved = result["entities"][0]
        assert solved["support_circle"] == support
        assert solved["entity_id"] == "arc" and solved["construction"] is False
        for key in ("start", "through", "end"):
            assert math.dist(solved[key], original[key]) <= 1e-9
        assert math.dist(solved["through"], edge.positionAt(.5).toTuple()[:2]) > 1
        draft = json.loads(json.dumps({**draft, "entities": result["entities"]}))
    assert data == original


@pytest.mark.parametrize("kind,target", [("radius", 12), ("diameter", 24)])
def test_dimension_changes_actual_circle_without_increasing_five_physical_dofs(kind, target):
    data = authored_arc()
    free = preview_sketch({"sketch": sketch([data]), "source_version": 1})
    assert free["report"]["degrees_of_freedom"] == 5
    constrained = sketch([data], [{"constraint_id": "dimension", "kind": kind, "entity_ids": ["arc"], "value": target}])
    result = preview_sketch({"sketch": constrained, "source_version": 1})
    assert result["report"]["degrees_of_freedom"] == 4
    assert result["entities"][0]["support_circle"]["radius_mm"] == pytest.approx(12, abs=1e-9)
    report, _, edges = solve_sketch({**constrained, "entities": result["entities"]}, return_entity_edges=True)
    assert report["degrees_of_freedom"] == 4 and edges["arc"].radius() == pytest.approx(12, abs=1e-9)


@pytest.mark.parametrize("kind", ["offset", "linear_pattern", "circular_pattern"])
def test_solved_relations_return_actual_center_radius_and_direction(kind):
    source = authored_arc(entity_id="source")
    target = authored_arc(45, -70, .27, center=(4, 3), radius=7, entity_id="target")
    relation = {"constraint_id": "relation", "kind": kind, "entity_ids": ["source", "target"], "value": None}
    if kind == "offset":
        relation["value"] = 2
        expected_center, expected_radius, expected_start = (0, 0), 12, 0
    elif kind == "linear_pattern":
        relation["pattern"] = {"source_count": 1, "step_mm": [22, -3]}
        expected_center, expected_radius, expected_start = (22, -3), 10, 0
    else:
        relation["pattern"] = {"source_count": 1, "center_mm": [3, -5], "step_degrees": 90}
        expected_center, expected_radius, expected_start = (-2, -8), 10, math.pi / 2
    draft = sketch([source, target], [fixed("source"), relation])
    result = preview_sketch({"sketch": draft, "source_version": 1})
    assert result["report"]["status"] in ("fully_constrained", "overconstrained"), result
    assert result["report"]["degrees_of_freedom"] == 0
    actual = result["entities"][1]
    assert actual["support_circle"]["center_mm"] == pytest.approx(expected_center, abs=1e-8)
    assert actual["support_circle"]["radius_mm"] == pytest.approx(expected_radius, abs=1e-8)
    geometry = arc_parameters(actual["start"], actual["through"], actual["end"], actual["support_circle"])
    assert geometry["start"] == pytest.approx(expected_start, abs=1e-8)
    assert geometry["sweep"] == pytest.approx(-math.pi / 2, abs=1e-8)
    assert result["entities"][0]["support_circle"] == source["support_circle"]


@pytest.mark.parametrize("plane,reverse", [("XY", False), ("XY", True), ("XZ", False), ("XZ", True), ("YZ", False), ("YZ", True)])
def test_frozen_cw_support_survives_actual_api_five_reloads_json_cas_history_and_step(tmp_path, plane, reverse):
    origin = [7, -11, 13]
    # Original author doubles; no added nominal R10 author condition.
    arc = {"entity_id": "arc", "type": "arc", "start": [10, 0],
           "through": [7.0710678118654755, -7.071067811865475], "end": [0, -10], "construction": False}
    arc["support_circle"] = create_arc_support(arc["start"], arc["through"], arc["end"])
    assert arc["support_circle"] == {"center_mm": [0, 0], "radius_mm": 10}
    def assert_original_witnesses(actual):
        assert actual["support_circle"] == arc["support_circle"]
        for key in ("start", "through", "end"):
            assert math.dist(actual[key], arc[key]) <= 1e-9
    entities = [arc, {"entity_id": "end", "type": "line", "start": arc["end"], "end": [0, 0]},
                {"entity_id": "start", "type": "line", "start": [0, 0], "end": arc["start"]}]
    draft = sketch(entities, [fixed(item["entity_id"]) for item in entities], plane, origin)
    with TestClient(create_app(tmp_path / "store", build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        store = client.app.state.service.store
        for _ in range(5):
            solved = preview(client, url, project, draft)
            assert_original_witnesses(solved["entities"][0])
            assert solved["report"]["degrees_of_freedom"] == 0
            draft = json.loads(json.dumps({**draft, "entities": solved["entities"]}))
        project = change(client, url, project, "apply_design_changes", {"idempotency_key": "persistent-circle", "changes": [
            {"tool": "create_sketch", "arguments": {"sketch": draft}},
            {"tool": "create_feature", "arguments": {"feature": {"feature_id": "solid", "name": "实际圆扇形", "type": "extrude",
                "parameters": {"sketch_id": draft["sketch_id"], "length": 4, "reverse": reverse}, "depends_on": []}}},
        ]})
        assert project["current_version"] == 2
        reference = independent_sector(-90, plane, origin, reverse)
        assert_step_material(client, project, reference, tmp_path / "source.step")
        original_raw, original_files = store.load_raw(project["id"]), artifact_bytes(store, project)
        saved = copy.deepcopy(project["sketches"][0])
        for index in range(5):
            solved = preview(client, url, project, saved)
            saved["entities"] = json.loads(json.dumps(solved["entities"]))
            assert_original_witnesses(saved["entities"][0])
            project = change(client, url, project, "update_sketch", {"sketch": saved})
            saved = copy.deepcopy(project["sketches"][0])
            assert_original_witnesses(saved["entities"][0])
            assert_step_material(client, project, reference, tmp_path / f"cycle-{index}.step")
        assert store.load_raw(project["id"], 2) == original_raw
        assert artifact_bytes(store, {"id": project["id"], "current_version": 2}) == original_files
        exported = client.get(url + f"/export/json?version={project['current_version']}")
        assert exported.status_code == 200
        imported = client.post("/api/v1/projects/imports/json", json=exported.json())
        assert imported.status_code == 200, imported.text
        assert imported.json()["sketches"][0] == saved
        assert_step_material(client, imported.json(), reference, tmp_path / "imported.step")
        state = store.load_raw(project["id"]), store.versions(project["id"]), artifact_bytes(store, project)
        for stale_tool in ("preview_sketch", "update_sketch"):
            stale = client.post(url + "/tools", json={"tool": stale_tool, "expected_version": 2, "arguments": {"sketch": saved}})
            assert stale.status_code == 409 and stale.json()["detail"]["code"] == "version_conflict"
            assert (store.load_raw(project["id"]), store.versions(project["id"]), artifact_bytes(store, project)) == state
    with TestClient(create_app(tmp_path / "store", build=build_geometry)) as client:
        login(client)
        loaded = client.get(url)
        assert loaded.status_code == 200 and loaded.json()["sketches"][0] == saved
        assert_step_material(client, loaded.json(), reference, tmp_path / "reopened.step")


@pytest.mark.parametrize("points", [
    [[-1, 0], [0, 1e-5], [1, 0]],
    [polar(31, .001, (37.125, -997.5)), polar(63, .001, (37.125, -997.5)), polar(137, .001, (37.125, -997.5))],
    [polar(31, 5000), polar(63, 5000), polar(137, 5000)],
    [polar(137, 5000), polar(63, 5000), polar(31, 5000)],
])
def test_created_circle_actual_ocp_endpoint_and_nonmidpoint_through_evaluation_meets_absolute_budget(points):
    data = {"entity_id": "arc", "type": "arc", "start": points[0], "through": points[1], "end": points[2],
            "support_circle": create_arc_support(*points)}
    result = preview_sketch({"sketch": sketch([data], [fixed("arc")]), "source_version": 1})
    assert result["report"]["status"] == "fully_constrained", result
    actual = result["entities"][0]
    assert actual["support_circle"] == data["support_circle"]
    for key, point in zip(("start", "through", "end"), points):
        assert math.dist(actual[key], point) <= 1e-9


def test_positive_tiny_through_angle_survives_real_kernel_and_fixed_preview():
    case = next(case for case in CREATION_CASES if case["name"] == "near_start_positive_1e-16")
    data = {"entity_id": "arc", "type": "arc", **{key: case[key] for key in ("start", "through", "end", "support_circle")}}
    result = preview_sketch({"sketch": sketch([data], [fixed("arc")]), "source_version": 1})
    assert result["report"]["status"] == "fully_constrained", result
    actual = result["entities"][0]
    assert actual["through"] != actual["start"]
    assert actual["through"][1] > 0
    assert actual["support_circle"] == data["support_circle"]
    for key in ("start", "through", "end"):
        assert math.dist(actual[key], data[key]) <= 1e-9


def test_radially_valid_huge_support_rejects_unverifiable_real_kernel_witnesses():
    data = {"entity_id": "arc", "type": "arc", "start": [-1, 0], "through": [0, 8e-10], "end": [1, 0],
            "support_circle": {"center_mm": [0, -1e9], "radius_mm": 1e9}}
    assert SketchArc.model_validate(data)
    result = preview_sketch({"sketch": sketch([data], [fixed("arc")]), "source_version": 1})
    assert result["report"]["status"] == "invalid_geometry"
    assert result["entities"] == []
    assert "1e-9 mm" in result["report"]["diagnostics"][0]


def test_solved_kernel_circle_must_match_solved_dofs_not_only_its_own_radial_support(monkeypatch):
    original, calls = sketch_solver.circular_arc_edge, []
    def shifted_output(center, radius, start, sweep):
        calls.append(tuple(center))
        return original((center[0] + 2e-9, center[1]) if len(calls) == 2 else center, radius, start, sweep)
    monkeypatch.setattr(sketch_solver, "circular_arc_edge", shifted_output)
    result = preview_sketch({"sketch": sketch([authored_arc()], [fixed("arc")]), "source_version": 1})
    assert len(calls) == 2
    assert result["report"]["status"] == "invalid_geometry"
    assert result["entities"] == []
    assert "1e-9 mm" in result["report"]["diagnostics"][0]


@pytest.mark.parametrize("sense", [-1, 1])
def test_drawing_merge_uses_the_same_actual_circle_without_reconstructing_three_points(sense):
    first = circular_arc_edge((0, 0), 10, 0, sense * math.pi / 3)
    second = circular_arc_edge((0, 0), 10, sense * math.pi / 3, sense * math.pi / 6)
    merged = _merge_cocircular_arc_edges(first, second)
    assert merged.isValid() and merged.radius() == 10
    assert merged.arcCenter().toTuple() == (0, 0, 0)
    assert _arc_dof(merged)[4] == pytest.approx(-sense * math.pi / 2, abs=1e-12)
    assert math.dist(merged.startPoint().toTuple(), first.startPoint().toTuple()) <= 1e-9
    assert math.dist(merged.endPoint().toTuple(), second.endPoint().toTuple()) <= 1e-9
