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
from app.sketch_solver import _arc_dof, solve_sketch
from auth_helpers import login
from test_point_datum_references import artifact_bytes
from test_sketch_points_tangent_references import blank_project, preview
from test_sketch_symmetry_references import fixed
from test_topology_references import change, saved_shape


def offset_sketch(source, distance=2):
    source = {**source, "entity_id": "source"}
    target = {**copy.deepcopy(source), "entity_id": "offset-copy"}
    if source["type"] == "line":
        direction = np.asarray(source["end"]) - source["start"]
        displacement = distance * np.array([-direction[1], direction[0]]) / np.linalg.norm(direction)
        for key in ("start", "end"):
            target[key] = (np.asarray(source[key]) + displacement).tolist()
    elif source["type"] == "circle":
        target["radius"] += distance
    else:
        circle = source["support_circle"]
        center, radius = np.asarray(circle["center_mm"]), circle["radius_mm"]
        target["support_circle"] = {"center_mm": list(circle["center_mm"]), "radius_mm": radius + distance}
        for key in ("start", "through", "end"):
            target[key] = (center + (np.asarray(source[key]) - center) * (radius + distance) / radius).tolist()
    return {"sketch_id": "offset-sketch", "name": "关联偏移", "plane": "XY", "entities": [source, target],
            "constraints": [fixed("source"), {"constraint_id": "offset-relation", "kind": "offset",
                                             "entity_ids": ["source", "offset-copy"], "value": distance}]}


def assert_offset(sketch, fixed_source=True):
    report, wires, edges = solve_sketch(sketch, return_entity_edges=True)
    kind = sketch["entities"][0]["type"]
    assert report["status"] == ("fully_constrained" if fixed_source else "underconstrained"), report
    assert report["degrees_of_freedom"] == (0 if fixed_source else {"line": 4, "arc": 5, "circle": 3}[kind]), report
    assert report["redundant_constraints"] == 0, report
    source, target = edges["source"], edges["offset-copy"]
    if fixed_source:
        original = sketch["entities"][0]
        if kind == "circle":
            assert source.arcCenter().toTuple()[:2] == pytest.approx(original["center"], abs=1e-12)
            assert source.radius() == pytest.approx(original["radius"], abs=1e-12)
        else:
            assert source.startPoint().toTuple()[:2] == pytest.approx(original["start"], abs=1e-12)
            assert source.endPoint().toTuple()[:2] == pytest.approx(original["end"], abs=1e-12)
    distance = next(item["value"] for item in sketch["constraints"] if item["kind"] == "offset")
    if kind == "line":
        direction = np.asarray((source.endPoint() - source.startPoint()).toTuple()[:2])
        displacement = distance * np.array([-direction[1], direction[0]]) / np.linalg.norm(direction)
        for source_point, target_point in ((source.startPoint(), target.startPoint()), (source.endPoint(), target.endPoint())):
            assert target_point.toTuple()[:2] == pytest.approx(np.asarray(source_point.toTuple()[:2]) + displacement, abs=1e-7)
        assert target.Length() == pytest.approx(source.Length(), abs=1e-8)
    else:
        assert target.arcCenter().toTuple() == pytest.approx(source.arcCenter().toTuple(), abs=1e-7)
        assert target.radius() == pytest.approx(source.radius() + distance, abs=1e-7)
        if kind == "arc":
            assert _arc_dof(target)[4] == pytest.approx(_arc_dof(source)[4], abs=1e-7)
            center = np.asarray(source.arcCenter().toTuple())
            for position in (0, 0.2, 0.5, 0.8, 1):
                assert target.positionAt(position).toTuple() == pytest.approx(
                    center + (np.asarray(source.positionAt(position).toTuple()) - center)
                    * target.radius() / source.radius(), abs=1e-7)
    return report, wires, edges


def major_arc(direction):
    def point(degrees):
        angle = math.radians(degrees)
        return [2 + 5 * math.cos(angle), 3 + 5 * math.sin(angle)]
    return authored_arc({"type": "arc", "start": point(-30), "through": point(-30 + direction * 50),
            "end": point(-30 + direction * 270), "construction": True})


@pytest.mark.parametrize("source", [
    {"type": "line", "start": [2, 3], "end": [8, 5], "construction": True},
    {"type": "line", "start": [8, 5], "end": [2, 3], "construction": True},
    {"type": "line", "start": [2, 3], "end": [2, -5], "construction": True},
    major_arc(1), major_arc(-1),
    {"type": "circle", "center": [2, 3], "radius": 5, "construction": True},
], ids=["oblique", "reversed", "vertical", "ccw-major", "cw-major", "circle"])
@pytest.mark.parametrize("distance", [2, -2])
def test_offset_signed_geometry_dof_and_source_edit_follows_old_copy(source, distance):
    sketch = offset_sketch(source, distance)
    before = copy.deepcopy(sketch)
    _, _, edges = assert_offset(sketch)
    assert sketch == before
    if source["type"] == "arc":
        assert abs(_arc_dof(edges["source"])[4]) == pytest.approx(1.5 * math.pi)
        assert edges["source"].positionAt(0.5).toTuple()[:2] != pytest.approx(source["through"], abs=1e-4)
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
    assert edited["entities"][1] == sketch["entities"][1]
    assert_offset(edited)
    free = copy.deepcopy(sketch)
    free["constraints"] = free["constraints"][1:]
    assert_offset(free, fixed_source=False)


@pytest.mark.parametrize("changes", [
    {"value": 0}, {"value": 10001}, {"value": -10001}, {"value": None},
    {"value": float("nan")}, {"value": float("inf")}, {"value": "2"},
    {"driving": False}, {"driving": False, "value": None}, {"positions": [0, 1]},
    {"entity_ids": ["a"]}, {"entity_ids": ["a", "a"]}, {"entity_ids": ["a", "b", "c"]},
])
def test_offset_contract_rejects_invalid_values_anchors_and_reference_dimensions(changes):
    with pytest.raises(ValidationError):
        SketchConstraint.model_validate({"kind": "offset", "entity_ids": ["a", "b"], "value": 2, **changes})


@pytest.mark.parametrize("distance", [-10000, 10000])
def test_offset_contract_accepts_signed_limit(distance):
    assert SketchConstraint(kind="offset", entity_ids=["a", "b"], value=distance).value == distance


def test_offset_rejects_mixed_curve_types_missing_sources_and_degenerate_source_lines():
    sketch = offset_sketch({"type": "line", "start": [0, 0], "end": [1, 0]})
    for entity in ({"entity_id": "offset-copy", "type": "circle", "center": [0, 0], "radius": 5},
                   {"entity_id": "offset-copy", "type": "point", "position": [0, 0]},
                   {"entity_id": "offset-copy", "type": "ellipse", "center": [0, 0], "major_radius": 5, "minor_radius": 3}):
        invalid = copy.deepcopy(sketch)
        invalid["entities"][1] = entity
        with pytest.raises(ValidationError):
            Sketch.model_validate(invalid)
    missing = copy.deepcopy(sketch)
    missing["constraints"][1]["entity_ids"][0] = "absent"
    with pytest.raises(ValidationError, match="missing entity"):
        Sketch.model_validate(missing)
    for length in (1e-9, 5e-10):
        invalid = copy.deepcopy(sketch)
        invalid["entities"][0]["end"] = [length, 0]
        with pytest.raises(ValidationError, match="Offset source line cannot be degenerate"):
            Sketch.model_validate(invalid)
    tiny = offset_sketch({"type": "line", "start": [1, -2], "end": [1 + 8e-9, -2 + 6e-9], "construction": True})
    _, _, edges = assert_offset(tiny)
    assert edges["source"].Length() == pytest.approx(1e-8, rel=1e-7)


@pytest.mark.parametrize("length", [1.01e-9, 1e-8, 1e-6])
def test_offset_legal_short_free_source_has_four_physical_dofs(length):
    sketch = offset_sketch({"type": "line", "start": [0, 0], "end": [length, 0], "construction": True})
    sketch["constraints"] = sketch["constraints"][1:]
    assert_offset(sketch, fixed_source=False)


def test_offset_copy_follows_dimensional_line_length_and_orientation_edits():
    sketch = offset_sketch({"type": "line", "start": [1, 2], "end": [11, 2], "construction": True})
    sketch["constraints"] = [{"constraint_id": "start", "kind": "fixed_point", "entity_ids": ["source"], "value": 0},
                             {"constraint_id": "length", "kind": "length", "entity_ids": ["source"], "value": 14},
                             {"constraint_id": "orientation", "kind": "orientation", "entity_ids": ["source"], "value": 130},
                             sketch["constraints"][1]]
    original = copy.deepcopy(sketch)
    report, _, edges = solve_sketch(sketch, return_entity_edges=True)
    assert report["status"] == "fully_constrained" and report["degrees_of_freedom"] == report["redundant_constraints"] == 0, report
    angle = math.radians(130)
    end = np.array([1, 2]) + 14 * np.array([math.cos(angle), math.sin(angle)])
    displacement = 2 * np.array([-math.sin(angle), math.cos(angle)])
    assert edges["source"].startPoint().toTuple()[:2] == pytest.approx([1, 2], abs=1e-7)
    assert edges["source"].endPoint().toTuple()[:2] == pytest.approx(end, abs=1e-7)
    assert edges["offset-copy"].startPoint().toTuple()[:2] == pytest.approx(np.array([1, 2]) + displacement, abs=1e-7)
    assert edges["offset-copy"].endPoint().toTuple()[:2] == pytest.approx(end + displacement, abs=1e-7)
    assert sketch == original


@pytest.mark.parametrize("kind", ["circle", "arc"])
@pytest.mark.parametrize("distance", [-5, -5.0000000001, -6])
def test_offset_source_shrink_cannot_accept_zero_or_negative_radius(kind, distance):
    source = {"type": "circle", "center": [2, 3], "radius": 7, "construction": True} if kind == "circle" else major_arc(1)
    sketch = offset_sketch(source, -2)
    sketch["constraints"][1]["value"] = distance
    if kind == "circle":
        sketch["entities"][0]["radius"] = 5
    report, wires, edges = solve_sketch(sketch, return_entity_edges=True)
    assert report["status"] in ("contradictory", "invalid_geometry"), report
    assert report["reference_dimensions"] == [] and wires == [] and edges == {}


def closed_profile(kind, edited=False):
    if kind == "line":
        width, bottom, distance = (16, -3, 6) if edited else (12, 0, 4)
        sketch = offset_sketch({"type": "line", "start": [-width / 2, bottom], "end": [width / 2, bottom]}, distance)
        for name, x in (("left", -width / 2), ("right", width / 2)):
            sketch["entities"].append({"entity_id": name, "type": "line", "start": [x, bottom], "end": [x, bottom + distance]})
            sketch["constraints"].append(fixed(name))
        reference = cq.Solid.makeBox(width, distance, 3, cq.Vector(-width / 2, bottom, 0))
    else:
        radius, center = (6, [2, -1]) if edited else (5, [0, 0])
        source = {"type": "circle", "center": center, "radius": radius, "construction": True} if kind == "circle" else authored_arc({
            "type": "arc", "start": [center[0] - radius, center[1]], "through": [center[0], center[1] + radius],
            "end": [center[0] + radius, center[1]], "construction": True})
        sketch = offset_sketch(source)
        sketch["entities"][1]["construction"] = False
        reference = cq.Solid.makeCylinder(radius + 2, 3, cq.Vector(*center, 0))
        if kind == "arc":
            sketch["entities"].append({"entity_id": "chord", "type": "line", "start": [center[0] - radius - 2, center[1]],
                                       "end": [center[0] + radius + 2, center[1]]})
            sketch["constraints"].append(fixed("chord"))
            reference = reference.intersect(cq.Solid.makeBox(2 * (radius + 2), radius + 2, 3,
                                                           cq.Vector(center[0] - radius - 2, center[1], 0)))
    return sketch, reference


def assert_step(client, project, reference):
    path, shape = saved_shape(client, project)
    assert project["geometry"]["design_version"] == project["current_version"]
    assert shape.Volume() == pytest.approx(reference.Volume(), abs=1e-4)
    assert shape.cut(reference).Volume() < 1e-4 and reference.cut(shape).Volume() < 1e-4
    return path


@pytest.mark.parametrize("kind", ["line", "arc", "circle"])
def test_offset_closed_profile_cad_step_old_copy_edit_json_history_cas_and_atomic_failure(tmp_path, kind):
    sketch, reference = closed_profile(kind)
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        solved = preview(client, url, project, sketch)
        assert solved["report"]["closed_wire_count"] == solved["report"]["wire_count"] == 1
        assert_offset(sketch)
        project = change(client, url, project, "create_sketch", {"sketch": sketch})
        project = change(client, url, project, "create_feature", {"feature": {
            "feature_id": "offset-solid", "name": "偏移轮廓拉伸", "type": "extrude",
            "parameters": {"sketch_id": sketch["sketch_id"], "length": 3, "reverse": False}, "depends_on": []}})
        old_path = assert_step(client, project, reference)
        store = client.app.state.service.store
        old_version, old_snapshot, old_files = project["current_version"], store.load_raw(project["id"]), artifact_bytes(store, project)
        edited, new_reference = closed_profile(kind, edited=True)
        edited["entities"][1] = copy.deepcopy(sketch["entities"][1])
        solved = preview(client, url, project, edited)
        assert solved["source_version"] == project["current_version"]
        assert solved["report"]["closed_wire_count"] == solved["report"]["wire_count"] == 1
        assert store.load_raw(project["id"]) == old_snapshot and artifact_bytes(store, project) == old_files
        project = change(client, url, project, "update_sketch", {"sketch": edited})
        assert_step(client, project, new_reference)
        assert client.get(url).json()["sketches"] == project["sketches"]
        assert store.load_raw(project["id"], old_version) == old_snapshot
        historical = client.get(f"{url}/export/step?version={old_version}")
        assert historical.status_code == 200 and historical.content == old_path.read_bytes() == old_files["model.step"]
        exported = client.get(f"{url}/export/json?version={project['current_version']}")
        assert exported.status_code == 200, exported.text
        imported = client.post("/api/v1/projects/imports/json", json=exported.json())
        assert imported.status_code == 200, imported.text
        assert imported.json()["sketches"][0]["constraints"] == project["sketches"][0]["constraints"]
        assert_step(client, imported.json(), new_reference)
        snapshot, versions, files = store.load_raw(project["id"]), store.versions(project["id"]), artifact_bytes(store, project)
        invalid = copy.deepcopy(edited)
        invalid["constraints"][1]["value"] = 0
        contradictory = copy.deepcopy(edited)
        contradictory["constraints"].append(fixed("offset-copy"))
        failed_preview = preview(client, url, project, contradictory)
        assert failed_preview["report"]["status"] == "contradictory" and failed_preview["entities"] == []
        radius_failure = copy.deepcopy(edited)
        radius_failure["constraints"][1]["value"] = -10
        drafts = [(invalid, project["current_version"], 422), (contradictory, project["current_version"], 422),
                  (edited, old_version, 409)]
        if kind != "line":
            drafts.append((radius_failure, project["current_version"], 422))
        for draft, version, status in drafts:
            rejected = client.post(url + "/tools", json={"tool": "update_sketch", "expected_version": version, "arguments": {"sketch": draft}})
            assert rejected.status_code == status, rejected.text
            assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
            assert artifact_bytes(store, project) == files and old_path.read_bytes() == old_files["model.step"]
