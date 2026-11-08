from sketch_fixtures import authored_arc
import copy
import math

import cadquery as cq
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.cad import build_geometry
from app.domain import Sketch
from app.main import create_app
from app.sketch_solver import _arc_dof, solve_sketch
from auth_helpers import login
from test_point_datum_references import artifact_bytes
from test_sketch_points_tangent_references import blank_project, preview
from test_sketch_symmetry import reflected
from test_sketch_symmetry_references import fixed, symmetry
from test_topology_references import change, saved_shape


def mirror_sketch(source, axis=None):
    axis = axis or {"entity_id": "axis", "type": "line", "start": [-10, 0], "end": [10, 0], "construction": True}
    source = {**source, "entity_id": "source"}
    target = {**source, "entity_id": "mirror"}
    for key in ("start", "through", "end", "center"):
        if key in source:
            target[key] = reflected(source[key], axis["start"], axis["end"]).tolist()
    if source["type"] == "arc":
        target["support_circle"] = {"center_mm": reflected(source["support_circle"]["center_mm"], axis["start"], axis["end"]).tolist(),
                                    "radius_mm": source["support_circle"]["radius_mm"]}
    positions = (0, 0.5, 1) if source["type"] == "arc" else (0, 1) if source["type"] == "line" else (0,)
    constraints = [fixed("source"), fixed("axis"), *[
        symmetry(f"mirror-{index}", ("source", "mirror", "axis"), (position, position)) for index, position in enumerate(positions)]]
    if source["type"] == "circle":
        constraints.append({"constraint_id": "mirror-radius", "kind": "equal", "entity_ids": ["source", "mirror"]})
    return {"sketch_id": "mirror-sketch", "name": "关联镜像", "plane": "XY",
            "entities": [source, axis, target], "constraints": constraints}


def assert_mirror(sketch):
    report, wires, edges = solve_sketch(sketch, return_entity_edges=True)
    kind = sketch["entities"][0]["type"]
    redundant = int(kind == "arc")
    assert report["status"] == ("overconstrained" if redundant else "fully_constrained"), report
    assert report["degrees_of_freedom"] == 0 and report["redundant_constraints"] == redundant, report
    source, target, axis = (edges[key] for key in ("source", "mirror", "axis"))
    assert all(edge.isValid() for edge in (source, target, axis))
    start, end = axis.startPoint().toTuple()[:2], axis.endPoint().toTuple()[:2]
    assert start == pytest.approx(sketch["entities"][1]["start"], abs=1e-12)
    assert end == pytest.approx(sketch["entities"][1]["end"], abs=1e-12)
    if kind == "circle":
        assert target.arcCenter().toTuple()[:2] == pytest.approx(reflected(source.arcCenter().toTuple()[:2], start, end), abs=1e-6)
        assert target.radius() == pytest.approx(source.radius(), abs=1e-6)
    else:
        for position in (0, 0.2, 0.5, 0.8, 1):
            assert target.positionAt(position).toTuple()[:2] == pytest.approx(
                reflected(source.positionAt(position).toTuple()[:2], start, end), abs=1e-6)
        if kind == "arc":
            assert _arc_dof(target)[4] == pytest.approx(-_arc_dof(source)[4], abs=1e-6)
            assert target.radius() == pytest.approx(source.radius(), abs=1e-6)
    return report, wires, edges


def major_arc(direction):
    def point(degrees):
        angle = math.radians(degrees)
        return [2 + 5 * math.cos(angle), 3 + 5 * math.sin(angle)]
    return authored_arc({"type": "arc", "start": point(-30), "through": point(-30 + direction * 50),
            "end": point(-30 + direction * 270), "construction": True})


@pytest.mark.parametrize("source", [
    {"type": "line", "start": [2, 3], "end": [8, 5], "construction": True},
    major_arc(1), major_arc(-1),
    {"type": "circle", "center": [2, 3], "radius": 5, "construction": True},
], ids=["line", "ccw-major", "cw-major", "circle"])
def test_mirror_follows_source_and_axis_edits_using_old_copy_coordinates(source):
    sketch = mirror_sketch(source)
    _, _, original_edges = assert_mirror(sketch)
    if source["type"] == "arc":
        assert abs(_arc_dof(original_edges["source"])[4]) == pytest.approx(1.5 * math.pi)
        assert original_edges["source"].positionAt(0.5).toTuple()[:2] != pytest.approx(source["through"], abs=1e-4)
    original_copy = copy.deepcopy(sketch["entities"][2])
    edited = copy.deepcopy(sketch)
    for key in ("start", "through", "end", "center"):
        if key in edited["entities"][0]:
            edited["entities"][0][key] = [value * 1.1 + offset for value, offset in zip(edited["entities"][0][key], (2, -1))]
    if source["type"] == "arc":
        circle = edited["entities"][0]["support_circle"]
        circle["center_mm"] = [value * 1.1 + offset for value, offset in zip(circle["center_mm"], (2, -1))]
        circle["radius_mm"] *= 1.1
    if source["type"] == "circle":
        edited["entities"][0]["radius"] *= 1.1
    edited["entities"][1].update(start=[-3, 1], end=[7, 4])
    assert edited["entities"][2] == original_copy
    assert_mirror(edited)
    free = copy.deepcopy(sketch)
    free["constraints"] = [item for item in free["constraints"] if item["constraint_id"] != "fixed-source"]
    report = solve_sketch(free)
    assert report["degrees_of_freedom"] == {"line": 4, "arc": 5, "circle": 3}[source["type"]], report


def test_mirror_keeps_a_legal_short_axis_exact_and_rejects_degenerate_axes():
    axis = {"entity_id": "axis", "type": "line", "start": [1, -2], "end": [1 + 8e-9, -2 + 6e-9], "construction": True}
    sketch = mirror_sketch({"type": "line", "start": [2, 3], "end": [4, 4], "construction": True}, axis)
    _, _, edges = assert_mirror(sketch)
    assert edges["axis"].Length() == pytest.approx(math.dist(axis["start"], axis["end"]), rel=1e-7)
    for length in (1e-9, 5e-10):
        invalid = copy.deepcopy(sketch)
        invalid["entities"][1].update(start=[0, 0], end=[length, 0])
        with pytest.raises(ValidationError, match="Symmetry line axis cannot be degenerate"):
            Sketch.model_validate(invalid)


def mirrored_profile(kind, edited=False):
    if kind == "rectangle":
        width, bottom, center = (16, -3, 1) if edited else (12, -2, 0)
        source = {"type": "line", "start": [-width / 2, bottom], "end": [width / 2, bottom], "construction": False}
        axis = {"entity_id": "axis", "type": "line", "start": [-20, center], "end": [20, center], "construction": True}
        sketch = mirror_sketch(source, axis)
        for side, x in (("left", -width / 2), ("right", width / 2)):
            sketch["entities"].append({"entity_id": side, "type": "line", "start": [x, bottom],
                                       "end": [x, 2 * center - bottom], "construction": False})
            sketch["constraints"].append(fixed(side))
        reference = cq.Solid.makeBox(width, 2 * (center - bottom), 3, cq.Vector(-width / 2, bottom, 0))
    else:
        radius, center = (6, 1) if edited else (5, 0)
        source = authored_arc({"type": "arc", "start": [-radius, center], "through": [0, center + radius],
                  "end": [radius, center], "construction": False})
        axis = {"entity_id": "axis", "type": "line", "start": [-radius, center], "end": [radius, center], "construction": True}
        sketch = mirror_sketch(source, axis)
        reference = cq.Solid.makeCylinder(radius, 3, cq.Vector(0, center, 0))
    return sketch, reference


def assert_profile_step(client, project, reference):
    path, shape = saved_shape(client, project)
    assert project["geometry"]["design_version"] == project["current_version"]
    assert shape.Volume() == pytest.approx(reference.Volume(), abs=1e-4)
    assert shape.cut(reference).Volume() < 1e-4 and reference.cut(shape).Volume() < 1e-4
    return path


@pytest.mark.parametrize("kind", ["rectangle", "mirrored-semicircle"])
def test_associative_mirror_closed_profile_step_edit_history_json_and_atomic_failure(tmp_path, kind):
    sketch, reference = mirrored_profile(kind)
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        solved = preview(client, url, project, sketch)
        assert solved["report"]["closed_wire_count"] == solved["report"]["wire_count"] == 1
        assert_mirror(sketch)
        project = change(client, url, project, "create_sketch", {"sketch": sketch})
        project = change(client, url, project, "create_feature", {"feature": {
            "feature_id": "mirror-solid", "name": "镜像轮廓拉伸", "type": "extrude",
            "parameters": {"sketch_id": sketch["sketch_id"], "length": 3, "reverse": False}, "depends_on": []}})
        old_path = assert_profile_step(client, project, reference)
        store = client.app.state.service.store
        old_version, old_snapshot, old_files = project["current_version"], store.load_raw(project["id"]), artifact_bytes(store, project)
        edited, new_reference = mirrored_profile(kind, edited=True)
        edited["entities"][2] = copy.deepcopy(sketch["entities"][2])
        assert_mirror(edited)
        solved = preview(client, url, project, edited)
        assert solved["report"]["closed_wire_count"] == solved["report"]["wire_count"] == 1
        project = change(client, url, project, "update_sketch", {"sketch": edited})
        assert client.get(url).json()["sketches"] == project["sketches"]
        assert_profile_step(client, project, new_reference)
        assert store.load_raw(project["id"], old_version) == old_snapshot
        assert old_path.read_bytes() == old_files["model.step"]
        historical = client.get(f"{url}/export/step?version={old_version}")
        assert historical.status_code == 200 and historical.content == old_files["model.step"]
        exported = client.get(f"{url}/export/json?version={project['current_version']}")
        assert exported.status_code == 200, exported.text
        imported = client.post("/api/v1/projects/imports/json", json=exported.json())
        assert imported.status_code == 200, imported.text
        assert_profile_step(client, imported.json(), new_reference)
        assert imported.json()["sketches"][0]["constraints"] == project["sketches"][0]["constraints"]

        snapshot, versions, files = store.load_raw(project["id"]), store.versions(project["id"]), artifact_bytes(store, project)
        invalid = copy.deepcopy(edited)
        invalid["entities"][1].update(start=[0, 0], end=[1e-10, 0])
        contradictory = copy.deepcopy(edited)
        contradictory["constraints"].append(fixed("mirror"))
        failed_preview = preview(client, url, project, contradictory)
        assert failed_preview["report"]["status"] == "contradictory" and failed_preview["entities"] == []
        for draft, version, status in ((invalid, project["current_version"], 422),
                                       (contradictory, project["current_version"], 422),
                                       (edited, old_version, 409)):
            rejected = client.post(url + "/tools", json={"tool": "update_sketch", "expected_version": version, "arguments": {"sketch": draft}})
            assert rejected.status_code == status, rejected.text
            assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
            assert artifact_bytes(store, project) == files and old_path.read_bytes() == old_files["model.step"]


def disjoint_mirrored_profile(kind, plane="XY", reverse=False, edited=False):
    axis_y = 1 if edited else 0
    axis = {"entity_id": "axis", "type": "line", "start": [-20, axis_y], "end": [20, axis_y], "construction": True}
    z = -3 if reverse else 0
    if kind == "rectangles":
        left, bottom, width, height = (3, 4, 6, 3) if edited else (2, 3, 4, 2)
        corners = [[left, bottom], [left + width, bottom], [left + width, bottom + height], [left, bottom + height]]
        sources = [{"type": "line", "start": start, "end": end, "construction": False}
                   for start, end in zip(corners, corners[1:] + corners[:1])]
        solids = [cq.Solid.makeBox(width, height, 3, cq.Vector(left, y, z))
                  for y in (bottom, 2 * axis_y - bottom - height)]
    else:
        x, y, radius, circle_x, circle_y, circle_radius = (5, 6, 3, 15, 7, 2) if edited else (4, 5, 2, 12, 5, 1.5)
        sources = [authored_arc({"type": "arc", "start": [x - radius, y], "through": [x, y + radius],
                    "end": [x + radius, y], "construction": False}),
                   {"type": "line", "start": [x + radius, y], "end": [x - radius, y], "construction": False},
                   {"type": "circle", "center": [circle_x, circle_y], "radius": circle_radius, "construction": False}]
        solids = []
        for center_y, upper in ((y, True), (2 * axis_y - y, False)):
            cylinder = cq.Solid.makeCylinder(radius, 3, cq.Vector(x, center_y, z))
            half = cq.Solid.makeBox(2 * radius, radius, 3,
                                   cq.Vector(x - radius, center_y if upper else center_y - radius, z))
            solids.append(cylinder.intersect(half))
        solids.extend(cq.Solid.makeCylinder(circle_radius, 3, cq.Vector(circle_x, center_y, z))
                      for center_y in (circle_y, 2 * axis_y - circle_y))
    sketch = {"sketch_id": "mirror-sketch", "name": "分离镜像轮廓", "plane": plane, "origin": [7, -11, 13],
              "entities": [axis], "constraints": [fixed("axis")]}
    for index, source in enumerate(sources):
        pair = mirror_sketch(source, axis)
        ids = {"source": f"source-{index}", "mirror": f"mirror-{index}", "axis": "axis"}
        for entity in (pair["entities"][0], pair["entities"][2]):
            entity["entity_id"] = ids[entity["entity_id"]]
            sketch["entities"].append(entity)
        for constraint in pair["constraints"]:
            if constraint["constraint_id"] == "fixed-axis":
                continue
            constraint["constraint_id"] += f"-{index}"
            constraint["entity_ids"] = [ids[entity_id] for entity_id in constraint["entity_ids"]]
            sketch["constraints"].append(constraint)
    frame = cq.Plane.named(plane, origin=sketch["origin"])
    return sketch, cq.Compound.makeCompound(solids).moved(frame.location)


def assert_disjoint_mirror_preview(result, expected, solid_count):
    report = result["report"]
    assert report["wire_count"] == report["closed_wire_count"] == solid_count, report
    assert report["degrees_of_freedom"] == 0, report
    actual = {entity["entity_id"]: entity for entity in result["entities"]}
    assert set(actual) == {entity["entity_id"] for entity in expected["entities"]}
    for entity in expected["entities"]:
        for key in ("start", "through", "end", "center", "radius"):
            if key in entity:
                assert actual[entity["entity_id"]][key] == pytest.approx(entity[key], abs=1e-6)


def assert_disjoint_mirror_step(client, project, reference):
    path = client.app.state.service.store.artifact_dir(project["id"], project["current_version"]) / "model.step"
    shape = cq.importers.importStep(str(path)).val()
    assert shape.isValid() and len(shape.Solids()) == len(reference.Solids())
    assert project["geometry"]["design_version"] == project["current_version"]
    assert project["geometry"]["exact"]["solid_count"] == len(reference.Solids())
    assert shape.Volume() == pytest.approx(reference.Volume(), abs=1e-4)
    assert shape.Volume() == pytest.approx(project["geometry"]["exact"]["volume_mm3"], rel=1e-7)
    assert shape.cut(reference).Volume() < 1e-4 and reference.cut(shape).Volume() < 1e-4
    references = [item for part in project["geometry"]["parts"] for item in part["topology_refs"]]
    assert {item["kind"] for item in references} == {"face", "edge", "vertex"}
    assert all(item["source_status"] == "untracked" and item["source_keys"] == []
               and item["design_version"] == project["current_version"] for item in references)
    return path


@pytest.mark.parametrize("kind,plane,reverse", [("rectangles", "XY", False), ("arc-circle", "XY", False),
                                               ("rectangles", "XZ", True), ("arc-circle", "YZ", True)])
def test_disjoint_mirror_extrusion_step_stale_copy_edit_history_json_and_cas(tmp_path, kind, plane, reverse):
    sketch, reference = disjoint_mirrored_profile(kind, plane, reverse)
    solid_count = 2 if kind == "rectangles" else 4
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        store = client.app.state.service.store
        solved = preview(client, url, project, sketch)
        assert solved["source_version"] == project["current_version"]
        assert_disjoint_mirror_preview(solved, sketch, solid_count)
        project = change(client, url, project, "create_sketch", {"sketch": sketch})
        project = change(client, url, project, "create_feature", {"feature": {
            "feature_id": "mirror-solid", "name": "分离镜像拉伸", "type": "extrude",
            "parameters": {"sketch_id": sketch["sketch_id"], "length": 3, "reverse": reverse}, "depends_on": []}})
        old_path = assert_disjoint_mirror_step(client, project, reference)
        old_version, old_snapshot, old_files = project["current_version"], store.load_raw(project["id"]), artifact_bytes(store, project)
        expected, new_reference = disjoint_mirrored_profile(kind, plane, reverse, edited=True)
        edited = copy.deepcopy(expected)
        old_copies = {entity["entity_id"]: entity for entity in sketch["entities"] if entity["entity_id"].startswith("mirror-")}
        edited["entities"] = [copy.deepcopy(old_copies.get(entity["entity_id"], entity)) for entity in edited["entities"]]
        assert all(entity == old_copies[entity["entity_id"]] for entity in edited["entities"] if entity["entity_id"] in old_copies)
        solved = preview(client, url, project, edited)
        assert_disjoint_mirror_preview(solved, expected, solid_count)
        assert store.load_raw(project["id"]) == old_snapshot and artifact_bytes(store, project) == old_files
        project = change(client, url, project, "update_sketch", {"sketch": edited})
        assert_disjoint_mirror_step(client, project, new_reference)
        assert client.get(url).json()["sketches"] == project["sketches"]
        assert store.load_raw(project["id"], old_version) == old_snapshot
        historical = client.get(f"{url}/export/step?version={old_version}")
        assert historical.status_code == 200 and historical.content == old_path.read_bytes() == old_files["model.step"]
        exported = client.get(f"{url}/export/json?version={project['current_version']}")
        assert exported.status_code == 200, exported.text
        imported = client.post("/api/v1/projects/imports/json", json=exported.json())
        assert imported.status_code == 200, imported.text
        assert imported.json()["sketches"][0]["constraints"] == project["sketches"][0]["constraints"]
        assert_disjoint_mirror_step(client, imported.json(), new_reference)
        snapshot, versions, files = store.load_raw(project["id"]), store.versions(project["id"]), artifact_bytes(store, project)
        stale = client.post(url + "/tools", json={"tool": "update_sketch", "expected_version": old_version,
                                                  "arguments": {"sketch": edited}})
        assert stale.status_code == 409 and stale.json()["detail"]["code"] == "version_conflict"
        assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
        assert artifact_bytes(store, project) == files and old_path.read_bytes() == old_files["model.step"]


@pytest.mark.parametrize("invalid_kind", ["nested", "overlap", "open", "ellipse", "spline"])
def test_multiwire_mirror_extrusion_rejects_invalid_profiles_without_changing_version_or_files(tmp_path, invalid_kind):
    sketch, reference = disjoint_mirrored_profile("rectangles")
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        project = change(client, url, project, "create_sketch", {"sketch": sketch})
        project = change(client, url, project, "create_feature", {"feature": {
            "feature_id": "mirror-solid", "name": "分离镜像拉伸", "type": "extrude",
            "parameters": {"sketch_id": sketch["sketch_id"], "length": 3, "reverse": False}, "depends_on": []}})
        assert_disjoint_mirror_step(client, project, reference)
        store = client.app.state.service.store
        snapshot, versions, files = store.load_raw(project["id"]), store.versions(project["id"]), artifact_bytes(store, project)
        invalid = copy.deepcopy(sketch)
        invalid["entities"] = [{"entity_id": "outer", "type": "circle", "center": [0, 0], "radius": 3, "construction": False},
                               {"entity_id": "inner", "type": "circle", "center": [10, 0], "radius": 1, "construction": False}]
        if invalid_kind in ("nested", "overlap"):
            invalid["entities"][1].update(center=[0, 0] if invalid_kind == "nested" else [4, 0],
                                          radius=1 if invalid_kind == "nested" else 3)
        else:
            extra = ({"type": "line", "start": [15, 0], "end": [18, 0]} if invalid_kind == "open" else
                     {"type": "ellipse", "center": [16, 0], "major_radius": 2, "minor_radius": 1, "rotation_degrees": 20}
                     if invalid_kind == "ellipse" else
                     {"type": "spline", "control_points": [[15, 0], [18, 0], [18, 3], [15, 3]]})
            invalid["entities"].append({"entity_id": "extra", "construction": False, **extra})
        invalid["constraints"] = [fixed(entity["entity_id"]) for entity in invalid["entities"]]
        solved = preview(client, url, project, invalid)
        assert solved["report"]["wire_count"] > 1 and solved["report"]["status"] == "fully_constrained", solved
        rejected = client.post(url + "/tools", json={"tool": "update_sketch", "expected_version": project["current_version"],
                                                    "arguments": {"sketch": invalid}})
        assert rejected.status_code == 422 and rejected.json()["detail"]["code"] == "geometry_failure", rejected.text
        assert "invalid_profile" in rejected.text
        assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
        assert artifact_bytes(store, project) == files
