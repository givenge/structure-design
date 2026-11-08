"""Independent HTTP/root-stage/CAD/STEP acceptance for linked circles and finite arcs."""

import copy
import hashlib
import json
import math
import subprocess
import sys
from pathlib import Path

import cadquery as cq
import pytest
from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.BRepAlgoAPI import BRepAlgoAPI_Check
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.GeomAbs import GeomAbs_Circle

from app import topology
from app.domain import Sketch
from app.sketch_solver import solve_sketch
from test_sketch_circular_projection_sources import profile, reference_material, precise_bbox, rectangle_profile
from test_sketch_model_projection_references import (
    api as line_api, ROOT, PROFILE, TARGET, LINE, LINK, DATUM,
    raw_tool, snapshot, assert_rejected, root_stage, preview_saved, write_json,
)
from test_topology_references import change


@pytest.fixture
def api(tmp_path, monkeypatch):
    # Run the existing HTTP scaffold unchanged; the curve cases use a separate new project.
    generator = line_api.__wrapped__(tmp_path, monkeypatch)
    env = next(generator)
    try:
        yield env
    finally:
        next(generator, None)


def root_profile(kind, radius=8, sweep=math.pi):
    sketch = profile(kind, radius=radius, sweep=sweep, origin=[0, 0, 0], center=[0, 0])
    sketch["sketch_id"] = PROFILE
    return sketch


def curve_root(env, kind, sweep=math.pi, attached=False, quaternion=None):
    response = env["client"].post("/api/v1/projects", json={"template_id": "blank"})
    assert response.status_code == 200
    project = response.json()
    env = {**env, "url": f"/api/v1/projects/{project['id']}", "project": project}
    project = change(env["client"], env["url"], project, "apply_design_changes", {
        "idempotency_key": "curve-projection-root", "changes": [
            {"tool": "create_sketch", "arguments": {"sketch": root_profile(kind, sweep=sweep)}},
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": ROOT, "name": "曲线来源", "type": "extrude", "depends_on": [],
                "parameters": {"sketch_id": PROFILE, "length": 4, "reverse": False}}}}]})
    datum = {"datum_id": DATUM, "name": "投影平面", "kind": "plane",
             "pose": {"translation_mm": [0, 0, 4], "rotation_xyzw": quaternion or [0, 0, 0, 1]}}
    if attached:
        part = project["geometry"]["parts"][0]
        faces = [ref for ref in part["topology_refs"] if ref["kind"] == "face" and ref["normal"] == [0, 0, 1]]
        assert len(faces) == 1 and faces[0]["selectable"]
        face = faces[0]
        datum["topology_source"] = {"part_id": part["part_id"], "reference_id": face["reference_id"],
                                    "fingerprint": face["fingerprint"], "design_version": project["current_version"]}
    project = change(env["client"], env["url"], project, "create_datum", {"definition_id": ROOT, "datum": datum})
    return env, project


def target():
    return {"sketch_id": TARGET, "name": "关联曲线", "plane": "XY", "origin": [0, 0, 0],
            "datum_definition_id": ROOT, "datum_id": DATUM, "entities": [], "constraints": []}


def source_selection(env, project, label):
    stage = root_stage(env, project, label)
    height = next(feature for feature in project["features"] if feature["feature_id"] == ROOT)["parameters"]["length"]
    matches = []
    for edge in stage.Edges():
        curve = BRepAdaptor_Curve(edge.wrapped)
        if curve.GetType() == GeomAbs_Circle and math.dist(curve.Circle().Location().Coord(), (0, 0, height)) <= 1e-9:
            key = topology.describe(stage, edge)["source_keys"]
            assert len(key) == 1
            for part in project["geometry"]["parts"]:
                for ref in part["topology_refs"]:
                    if ref["kind"] == "edge" and key[0] in ref["source_keys"]:
                        matches.append((part, ref))
    assert len(matches) == 1
    assert matches[0][1]["selectable"] and matches[0][1]["source_status"] == "unique"
    return matches[0]


def proposal(env, project, selection=None, sketch=None):
    part, ref = selection or source_selection(env, project, "selection")
    response = raw_tool(env, project, "preview_sketch", {"sketch": sketch or target(), "projection": {
        "source_feature_id": ROOT, "part_id": part["part_id"], "reference_id": ref["reference_id"],
        "fingerprint": ref["fingerprint"], "design_version": project["current_version"],
        "entity_id": LINE, "constraint_id": LINK}})
    assert response.status_code == 200, response.text
    result = response.json()["result"]
    assert result["source_version"] == project["current_version"] and result["sketch"]["entities"] == result["entities"]
    entity = result["entities"][-1]
    link = next(row for row in result["sketch"]["constraints"] if row["constraint_id"] == LINK)
    root = next(row for row in project["features"] if row["feature_id"] == ROOT)
    assert entity["construction"] and link["kind"] == "model_projection" and link["entity_ids"] == [LINE]
    assert link["driving"] and all(link[field] is None for field in ("value", "positions", "pattern"))
    source = link["projection_source"]
    assert source["source_feature_id"] == ROOT and source["source_feature_created_at"] == root["created_at"]
    assert source["reference_id"] == ref["reference_id"] and source["fingerprint"] == ref["fingerprint"]
    assert source["design_version"] == project["current_version"]
    assert len(source["endpoint_source_keys"]) == (0 if entity["type"] == "circle" else 2)
    assert result["report"]["status"] == "fully_constrained" and result["report"]["degrees_of_freedom"] == 0
    return result


def physical_plane(project, result):
    datum = next(row for definition in project["part_definitions"] if definition["definition_id"] == ROOT
                 for row in definition["datums"] if row["datum_id"] == result["sketch"]["datum_id"])
    q = datum["pose"]["rotation_xyzw"]
    norm = math.sqrt(sum(value * value for value in q))
    x, y, z, w = [value / norm for value in q]
    u = (1 - 2 * (y * y + z * z), 2 * (x * y + z * w), 2 * (x * z - y * w))
    n = (2 * (x * z + y * w), 2 * (y * z - x * w), 1 - 2 * (x * x + y * y))
    origin = datum["pose"]["translation_mm"]
    frame = result["report"]["plane_frame"]
    assert math.dist(frame["origin_mm"], origin) <= 1e-9
    assert math.dist(frame["x_dir"], u) <= 1e-12 and math.dist(frame["normal"], n) <= 1e-12
    return cq.Plane(origin=origin, xDir=u, normal=n)


def assert_projection(env, project, result, label):
    entity = next(row for row in result["entities"] if row["entity_id"] == LINE)
    link = next(row for row in result["sketch"]["constraints"] if row["constraint_id"] == LINK)
    source = link["projection_source"]
    stage = root_stage(env, project, label)
    status, edge = topology.resolve(stage, "edge", source["source_key"])
    assert status == "unique" and edge is not None
    curve = BRepAdaptor_Curve(edge.wrapped)
    assert curve.GetType() == GeomAbs_Circle
    plane = physical_plane(project, result)
    circle = curve.Circle()
    center = circle.Location().Coord()
    local_center = plane.toLocalCoords(cq.Vector(*center))
    expected_center = [local_center.x, local_center.y]
    support = {"center_mm": entity["center"], "radius_mm": entity["radius"]} if entity["type"] == "circle" else entity["support_circle"]
    assert math.dist(support["center_mm"], expected_center) <= 1e-9 and abs(support["radius_mm"] - circle.Radius()) <= 1e-9
    # Solve a separate ordinary fixed geometry copy to measure the actual kernel placement of returned coordinates.
    physical = {"sketch_id": "physical-probe", "name": "物理量测", "plane": "XY", "origin": [0, 0, 0],
                "entities": [{**entity, "construction": False}],
                "constraints": [{"constraint_id": "probe-fixed", "kind": "fixed", "entity_ids": [LINE]}]}
    report, _, actual_edges = solve_sketch(Sketch.model_validate(physical), return_entity_edges=True)
    assert report["status"] == "fully_constrained"
    placed = actual_edges[LINE].moved(plane.location)
    actual = BRepAdaptor_Curve(placed.wrapped)
    first, last = curve.FirstParameter(), curve.LastParameter()
    errors = []
    if entity["type"] == "circle":
        assert source["endpoint_source_keys"] == [] and edge.IsClosed() and placed.IsClosed()
        assert abs(last - first - 2 * math.pi) * circle.Radius() <= 1e-9
        assert abs(actual.LastParameter() - actual.FirstParameter() - 2 * math.pi) * circle.Radius() <= 1e-9
        assert topology.describe(stage, edge.Vertices()[0])["source_status"] == "untracked"
        expected_foot = plane.toWorldCoords((*expected_center, 0)).toTuple()
        errors.append(math.dist(actual.Circle().Location().Coord(), expected_foot))
        errors.append(abs(actual.Circle().Radius() - circle.Radius()))
    else:
        assert not edge.IsClosed() and not placed.IsClosed() and len(edge.Vertices()) == 2
        keys = source["endpoint_source_keys"]
        assert len(keys) == len(set(keys)) == 2
        parameters, feet = [], []
        for field, key in zip(("start", "end"), keys):
            status, vertex = topology.resolve(stage, "vertex", key)
            assert status == "unique" and vertex in edge.Vertices()
            parameter = BRep_Tool.Parameter_s(vertex.wrapped, edge.wrapped)
            parameters.append(parameter)
            local = plane.toLocalCoords(vertex.Center())
            expected = [local.x, local.y]
            assert math.dist(entity[field], expected) <= 1e-9
            feet.append(plane.toWorldCoords((*expected, 0)).toTuple())
        midpoint = curve.Value((first + last) / 2).Coord()
        local = plane.toLocalCoords(cq.Vector(*midpoint))
        assert math.dist(entity["through"], [local.x, local.y]) <= 1e-9
        increasing = abs(parameters[0] - first) <= 1e-12
        actual_first = actual.FirstParameter()
        actual_last = actual.LastParameter()
        candidate_increasing = math.dist(actual.Value(actual_first).Coord(), feet[0]) <= 1e-9
        assert abs((actual_last - actual_first) - (last - first)) * circle.Radius() <= 1e-9
        for fraction in (0, .125, .5, .875, 1):
            original_fraction = fraction if increasing else 1 - fraction
            candidate_fraction = fraction if candidate_increasing else 1 - fraction
            point = curve.Value(first + (last - first) * original_fraction).Coord()
            local = plane.toLocalCoords(cq.Vector(*point))
            expected_foot = plane.toWorldCoords((local.x, local.y, 0)).toTuple()
            errors.append(math.dist(actual.Value(actual_first + (actual_last - actual_first) * candidate_fraction).Coord(), expected_foot))
    assert max(errors) <= 1e-9
    write_json(env["directory"] / f"{label}-projection.json", {
        "source_version": result["source_version"], "kind": entity["type"], "source": source,
        "actual_source_circle": {"center_mm": center, "radius_mm": circle.Radius(), "axis": circle.Axis().Direction().Coord()},
        "actual_source_range": [first, last], "physical_placement_errors_mm": errors,
        "returned_entity": entity, "report": result["report"]})
    return entity, link


def consumer(result):
    sketch = copy.deepcopy(result["sketch"])
    entity = sketch["entities"][0]
    if entity["type"] == "circle":
        sketch["entities"].append({"entity_id": "consumer-circle", "type": "circle", "center": entity["center"], "radius": entity["radius"]})
        sketch["constraints"].extend([
            {"constraint_id": "consumer-equal", "kind": "equal", "entity_ids": [LINE, "consumer-circle"]},
            {"constraint_id": "consumer-concentric", "kind": "concentric", "entity_ids": [LINE, "consumer-circle"]}])
    else:
        entity["construction"] = False
        sketch["entities"].append({"entity_id": "consumer-chord", "type": "line", "start": entity["end"], "end": entity["start"]})
        sketch["constraints"].extend([
            {"constraint_id": "consumer-join-arc", "kind": "coincident", "entity_ids": [LINE, "consumer-chord"]},
            {"constraint_id": "consumer-join-chord", "kind": "coincident", "entity_ids": ["consumer-chord", LINE]}])
    return sketch


def save_consumer(env, project, proposed):
    return change(env["client"], env["url"], project, "apply_design_changes", {
        "idempotency_key": "linked-curve-consumer", "changes": [
            {"tool": "create_sketch", "arguments": {"sketch": consumer(proposed)}},
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": "curve-consumer", "name": "关联曲线加料", "type": "extrude", "depends_on": [ROOT],
                "parameters": {"sketch_id": TARGET, "length": 2, "reverse": False}}}}]})


def resized(env, project, kind, radius, sweep):
    sketch = copy.deepcopy(next(row for row in project["sketches"] if row["sketch_id"] == PROFILE))
    sketch.update(root_profile(kind, radius, sweep))
    return change(env["client"], env["url"], project, "update_sketch", {"sketch": sketch})


def assert_material(env, project, kind, radius, height, sweep, label):
    expected = reference_material(root_profile(kind, radius, sweep), height, sweep=sweep)
    directory = env["client"].app.state.service.store.artifact_dir(project["id"], project["current_version"])
    response = env["client"].get(env["url"] + f"/export/step?version={project['current_version']}")
    assert response.status_code == 200 and response.content == (directory / "model.step").read_bytes()
    step = env["directory"] / f"{label}-downloaded.step"
    step.write_bytes(response.content)
    restored = cq.importers.importStep(str(step)).val()
    rows = []
    for name, actual in (("memory", env["memory"][str(directory)]), ("downloaded_STEP", restored)):
        assert BRepCheck_Analyzer(actual.wrapped).IsValid() and actual.isValid()
        assert BRepAlgoAPI_Check(actual.wrapped, False, True).IsValid() and len(actual.Solids()) == 1
        differences = [actual.cut(expected).Volume(), expected.cut(actual).Volume()]
        assert max(differences) <= 1e-8 and abs(actual.Volume() - expected.Volume()) <= 1e-8
        bbox_errors = [abs(a - b) for a, b in zip(precise_bbox(actual), precise_bbox(expected))]
        assert max(bbox_errors) <= 1e-9
        errors = []
        if kind == "arc":
            arc = root_profile(kind, radius, sweep)["entities"][0]
            for field in ("start", "end"):
                for z in (0, height):
                    point = (*arc[field], z)
                    errors.append(min(math.dist(point, vertex.Center().toTuple()) for vertex in actual.Vertices()))
            assert max(errors) <= 1e-9
        else:
            caps = []
            for edge in actual.Edges():
                curve = BRepAdaptor_Curve(edge.wrapped)
                if curve.GetType() == GeomAbs_Circle:
                    assert edge.IsClosed() and abs(curve.LastParameter() - curve.FirstParameter() - 2 * math.pi) * radius <= 1e-9
                    assert abs(curve.Circle().Radius() - radius) <= 1e-9
                    center = curve.Circle().Location().Coord()
                    assert math.hypot(center[0], center[1]) <= 1e-9
                    caps.append(center[2])
            assert sorted(caps) == pytest.approx([0, height], abs=1e-9)
        rows.append({"kind": name, "volume_mm3": actual.Volume(), "bidirectional_difference_mm3": differences,
                     "bbox_errors_mm": bbox_errors, "authored_vertex_errors_mm": errors})
    assert project["geometry"]["design_version"] == project["current_version"]
    write_json(env["directory"] / f"{label}-material.json", {
        "kind": kind, "radius_mm": radius, "height_mm": height, "version": project["current_version"],
        "STEP_sha256": hashlib.sha256(response.content).hexdigest(), "results": rows})


def assert_old_versions(env, project, old):
    store = env["client"].app.state.service.store
    for version, raw in old["history"].items():
        assert store.load_raw(project["id"], version) == raw
        directory = store.artifact_dir(project["id"], version)
        assert {str(path.relative_to(directory)): path.read_bytes() for path in directory.rglob("*") if path.is_file()} == old["files"][version]


def assert_fresh(env, project, kind, radius, height, sweep):
    payload = env["directory"] / "fresh-project.json"
    output = env["directory"] / "fresh-result.json"
    directory = env["directory"] / "fresh-cad"
    write_json(payload, project)
    code = '''
import json,math,sys
from pathlib import Path
import cadquery as cq
from OCP.BRepAlgoAPI import BRepAlgoAPI_Check
from OCP.BRepCheck import BRepCheck_Analyzer
from app import cad
project=json.loads(Path(sys.argv[1]).read_text());kind=sys.argv[4];radius,height,sweep=map(float,sys.argv[5:8]);memory=[]
original=cad._export
def capture(shape,*args,**kwargs):
    memory.append(shape)
    return original(shape,*args,**kwargs)
cad._export=capture
result=cad.build_geometry(project,Path(sys.argv[2]));actual=memory[-1]
expected=cq.Solid.makeCylinder(radius,height)
if kind=="arc":
    clip=cq.Solid.makeBox(4*radius,4*radius,height,cq.Vector(-2*radius,radius*math.cos(abs(sweep)/2),0))
    clip=clip.rotate((0,0,0),(0,0,1),math.degrees(sweep/2)-90)
    expected=expected.intersect(clip)
assert BRepCheck_Analyzer(actual.wrapped).IsValid() and BRepAlgoAPI_Check(actual.wrapped,False,True).IsValid()
assert len(actual.Solids())==1
differences=[actual.cut(expected).Volume(),expected.cut(actual).Volume()]
assert max(differences)<=1e-8
Path(sys.argv[3]).write_text(json.dumps({"geometry":result,"memory_difference_mm3":differences}))
'''
    command = [sys.executable, "-c", code, str(payload), str(directory), str(output), kind, str(radius), str(height), str(sweep)]
    completed = subprocess.run(command, cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, timeout=60)
    (env["directory"] / "fresh-process.stdout.txt").write_text(completed.stdout + completed.stderr)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    result = json.loads(output.read_text())
    assert result["geometry"]["design_version"] == project["current_version"]
    assert result["geometry"]["sketch_reports"] == project["geometry"]["sketch_reports"]
    fresh = cq.importers.importStep(str(directory / "model.step")).val()
    expected = reference_material(root_profile(kind, radius, sweep), height, sweep=sweep)
    assert BRepCheck_Analyzer(fresh.wrapped).IsValid() and BRepAlgoAPI_Check(fresh.wrapped, False, True).IsValid()
    differences = [fresh.cut(expected).Volume(), expected.cut(fresh).Volume()]
    assert max(differences) <= 1e-8
    write_json(env["directory"] / "fresh-material.json", {
        "memory_difference_mm3": result["memory_difference_mm3"], "STEP_difference_mm3": differences,
        "volume_mm3": fresh.Volume(), "STEP_sha256": hashlib.sha256((directory / "model.step").read_bytes()).hexdigest()})


@pytest.mark.parametrize(("kind", "sweep"), [("circle", math.pi), ("arc", math.pi), ("arc", 3 * math.pi / 2)],
                         ids=["circle-equal-concentric", "semicircle-chord", "major-arc-chord"])
def test_linked_curve_consumer_radius_history_json_cas_and_real_material(api, kind, sweep):
    env, project = curve_root(api, kind, sweep)
    before = snapshot(env, project)
    proposed = proposal(env, project)
    entity, link = assert_projection(env, project, proposed, "proposal")
    assert entity["type"] == kind and snapshot(env, project) == before
    raw_report = solve_sketch(Sketch.model_validate(proposed["sketch"]))
    assert raw_report["status"] == "invalid_geometry"
    identity = copy.deepcopy(link["projection_source"])
    project = save_consumer(env, project, proposed)
    initial_version = project["current_version"]
    old = snapshot(env, project)
    # Fusion may retain a real shared seam with merged, ambiguous provenance.
    assert not any(identity["source_key"] in ref["source_keys"] and ref["source_status"] == "unique" for part in project["geometry"]["parts"]
                   for ref in part["topology_refs"] if ref["kind"] == "edge")
    for index, radius in enumerate((8, 10, 8, 10)):
        if index:
            project = resized(env, project, kind, radius, sweep)
        result = preview_saved(env, project)
        actual, current_link = assert_projection(env, project, result, f"linked-{index}")
        assert current_link["projection_source"] == identity
        assert result["report"]["degrees_of_freedom"] == 0 and result["report"]["closed_wire_count"] == result["report"]["wire_count"] == 1
        assert_material(env, project, kind, radius, 6, sweep, f"linked-{index}")
        assert_old_versions(env, project, old)
    assert_fresh(env, project, kind, 10, 6, sweep)
    current = snapshot(env, project)
    stale = raw_tool(env, project, "update_sketch", {"sketch": root_profile(kind, 12, sweep)}, expected_version=initial_version)
    assert_rejected(env, project, current, stale, 409)
    exported = env["client"].get(env["url"] + f"/export/json?version={project['current_version']}")
    assert exported.status_code == 200
    reopened = env["client"].post("/api/v1/projects/imports/json", json=exported.json())
    assert reopened.status_code == 200, reopened.text
    imported = reopened.json()
    imported_env = {**env, "url": f"/api/v1/projects/{imported['id']}"}
    result = preview_saved(imported_env, imported)
    _, imported_link = assert_projection(imported_env, imported, result, "json-reopened")
    source = imported_link["projection_source"]
    assert source == {**identity, "topology_origin": {"project_id": project["id"], "design_version": project["current_version"]}}
    assert_material(imported_env, imported, kind, 10, 6, sweep, "json-reopened")
    assert_old_versions(env, project, old)


def save_construction(env, project):
    result = proposal(env, project)
    assert_projection(env, project, result, "initial-proposal")
    project = change(env["client"], env["url"], project, "create_sketch", {"sketch": result["sketch"]})
    return project, result


@pytest.mark.parametrize("kind", ["circle", "arc"])
def test_unconsumed_curve_link_and_attached_top_frame_follow_real_height_and_radius(api, kind):
    env, project = curve_root(api, kind, attached=True)
    project, initial = save_construction(env, project)
    identity = initial["sketch"]["constraints"][0]["projection_source"]
    old = snapshot(env, project)
    project = change(env["client"], env["url"], project, "update_feature_parameters", {
        "feature_id": ROOT, "parameters": {"length": 6}})
    project = resized(env, project, kind, 10, math.pi)
    before = snapshot(env, project)
    for index in range(2):
        result = preview_saved(env, project)
        _, link = assert_projection(env, project, result, f"height-preview-{index}")
        assert link["projection_source"] == identity and result["report"]["degrees_of_freedom"] == 0
        assert result["report"]["wire_count"] == result["report"]["closed_wire_count"] == 0
        assert abs(result["report"]["plane_frame"]["origin_mm"][2] - 6) <= 1e-9
        assert snapshot(env, project) == before
    assert_material(env, project, kind, 10, 6, math.pi, "unconsumed-height")
    assert_old_versions(env, project, old)


@pytest.mark.parametrize("kind", ["circle", "arc"])
def test_parallel_antiparallel_translated_near_unit_frame_preserves_physical_complete_curve(api, kind):
    # Antiparallel plane, arbitrary in-plane basis and an accepted near-unit authored Quaternion.
    half = math.radians(37) / 2
    quaternion = [1.000000002 * math.cos(half), 1.000000002 * math.sin(half), 0, 0]
    sweep = -3 * math.pi / 2
    env, project = curve_root(api, kind, sweep, quaternion=quaternion)
    datum = copy.deepcopy(project["part_definitions"][0]["datums"][0])
    datum["pose"]["translation_mm"] = [3, -2, 4]
    project = change(env["client"], env["url"], project, "update_datum", {"definition_id": ROOT, "datum": datum})
    before = snapshot(env, project)
    result = proposal(env, project)
    entity, _ = assert_projection(env, project, result, "antiparallel-proposal")
    assert entity["type"] == kind and snapshot(env, project) == before
    project = change(env["client"], env["url"], project, "create_sketch", {"sketch": result["sketch"]})
    assert project["part_definitions"][0]["datums"][0]["pose"]["rotation_xyzw"] == quaternion
    result = preview_saved(env, project)
    assert_projection(env, project, result, "antiparallel-saved")


@pytest.mark.parametrize(("kind", "mutation"), [("circle", "center"), ("circle", "radius"),
    ("arc", "start"), ("arc", "through"), ("arc", "end"), ("arc", "support")])
def test_type_specific_locked_curve_geometry_cannot_be_edited_with_otherwise_valid_author_geometry(api, kind, mutation):
    env, project = curve_root(api, kind)
    project, _ = save_construction(env, project)
    sketch = copy.deepcopy(next(row for row in project["sketches"] if row["sketch_id"] == TARGET))
    entity = sketch["entities"][0]
    if kind == "circle":
        if mutation == "center":
            entity["center"][0] += .01
        else:
            entity["radius"] += .01
    elif mutation == "support":
        for field in ("start", "through", "end"):
            entity[field][0] += .01
        entity["support_circle"]["center_mm"][0] += .01
    else:
        center, radius = entity["support_circle"]["center_mm"], entity["support_circle"]["radius_mm"]
        angle = math.atan2(entity[mutation][1] - center[1], entity[mutation][0] - center[0]) + .01
        entity[mutation] = [center[0] + radius * math.cos(angle), center[1] + radius * math.sin(angle)]
    Sketch.model_validate(sketch)  # This reaches source immutability rather than failing witness/schema validation.
    before = snapshot(env, project)
    response = raw_tool(env, project, "update_sketch", {"sketch": sketch})
    assert_rejected(env, project, before, response)
    write_json(env["directory"] / "locked-geometry-rejection.json", {"kind": kind, "mutation": mutation,
                                                                   "status": response.status_code, "response": response.json()})


@pytest.mark.parametrize("kind", ["circle", "arc"])
@pytest.mark.parametrize("mutation", ["unlink", "source-key", "duplicate-link", "source-author", "creator", "source-delete"])
def test_curve_link_source_identity_and_dependency_loss_reject_atomically(api, kind, mutation):
    env, project = curve_root(api, kind)
    project, _ = save_construction(env, project)
    before = snapshot(env, project)
    sketch = copy.deepcopy(next(row for row in project["sketches"] if row["sketch_id"] == TARGET))
    if mutation in ("unlink", "source-key", "duplicate-link"):
        if mutation == "unlink":
            sketch["constraints"] = []
        elif mutation == "source-key":
            sketch["constraints"][0]["projection_source"]["source_key"] = "topo_" + "0" * 64
        else:
            duplicate = copy.deepcopy(sketch["constraints"][0])
            duplicate["constraint_id"] = "duplicate-root-link"
            sketch["constraints"].append(duplicate)
        response = raw_tool(env, project, "update_sketch", {"sketch": sketch})
    elif mutation == "source-author":
        sketch = copy.deepcopy(next(row for row in project["sketches"] if row["sketch_id"] == PROFILE))
        old_id = sketch["entities"][0]["entity_id"]
        sketch["entities"][0]["entity_id"] = "replacement-author"
        for constraint in sketch["constraints"]:
            constraint["entity_ids"] = ["replacement-author" if key == old_id else key for key in constraint["entity_ids"]]
        response = raw_tool(env, project, "update_sketch", {"sketch": sketch})
    elif mutation == "source-delete":
        response = raw_tool(env, project, "delete_feature", {"feature_id": ROOT})
    else:
        exported = env["client"].get(env["url"] + f"/export/json?version={project['current_version']}")
        assert exported.status_code == 200
        document = exported.json()
        document["project"]["features"][0]["created_at"] = "2026-11-01T00:00:00Z"
        response = env["client"].post("/api/v1/projects/imports/json", json=document)
    assert_rejected(env, project, before, response)
    write_json(env["directory"] / "identity-rejection.json", {"kind": kind, "mutation": mutation,
                                                             "status": response.status_code, "response": response.json()})


@pytest.mark.parametrize("kind", ["circle", "arc"])
def test_actual_current_unique_partial_circle_or_arc_cannot_create_a_new_whole_root_binding(api, kind):
    env, project = curve_root(api, kind)
    proposed = proposal(env, project)
    _, link = assert_projection(env, project, proposed, "original")
    source_key = link["projection_source"]["source_key"]
    cutter = rectangle_profile([-16, -16, 4], 32 if kind == "circle" else 12, 16 if kind == "circle" else 32)
    project = change(env["client"], env["url"], project, "apply_design_changes", {
        "idempotency_key": "modify-displayed-curve", "changes": [
            {"tool": "create_sketch", "arguments": {"sketch": cutter}},
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": "display-cut", "name": "局部切除", "type": "cut", "depends_on": [ROOT],
                "parameters": {"sketch_id": "source-cutter", "length": 4, "reverse": True}}}}]})
    part, ref = source_selection(env, project, "partial-root")
    directory = env["client"].app.state.service.store.artifact_dir(project["id"], project["current_version"])
    current = env["live_parts"][str(directory)][part["part_id"]]
    status, edge = topology.resolve(current, "edge", source_key)
    assert status == "unique" and edge.geomType() == "CIRCLE" and not edge.IsClosed()
    assert ref["selectable"] and ref["source_status"] == "unique"
    curve = BRepAdaptor_Curve(edge.wrapped)
    assert (curve.LastParameter() - curve.FirstParameter()) < (2 * math.pi if kind == "circle" else math.pi) - 1e-9
    before = snapshot(env, project)
    response = raw_tool(env, project, "preview_sketch", {"sketch": target(), "projection": {
        "source_feature_id": ROOT, "part_id": part["part_id"], "reference_id": ref["reference_id"],
        "fingerprint": ref["fingerprint"], "design_version": project["current_version"],
        "entity_id": LINE, "constraint_id": LINK}})
    assert_rejected(env, project, before, response)
    write_json(env["directory"] / "partial-selection-rejection.json", {"kind": kind, "reference": ref,
        "actual_range": [curve.FirstParameter(), curve.LastParameter()], "response": response.json()})


@pytest.mark.parametrize("kind", ["circle", "arc"])
def test_genuine_tilted_plane_proposal_rejects_ellipse_or_elliptic_arc_without_changing_current(api, kind):
    angle = math.radians(30) / 2
    env, project = curve_root(api, kind, quaternion=[math.sin(angle), 0, 0, math.cos(angle)])
    part, ref = source_selection(env, project, "tilted-source")
    before = snapshot(env, project)
    response = raw_tool(env, project, "preview_sketch", {"sketch": target(), "projection": {
        "source_feature_id": ROOT, "part_id": part["part_id"], "reference_id": ref["reference_id"],
        "fingerprint": ref["fingerprint"], "design_version": project["current_version"],
        "entity_id": LINE, "constraint_id": LINK}})
    assert_rejected(env, project, before, response)
    write_json(env["directory"] / "tilted-rejection.json", {"kind": kind, "response": response.json()})


@pytest.mark.parametrize("kind", ["circle", "arc"])
def test_conflicting_driving_circle_radius_or_arc_sweep_cannot_move_external_curve(api, kind):
    env, project = curve_root(api, kind)
    project, _ = save_construction(env, project)
    sketch = copy.deepcopy(next(row for row in project["sketches"] if row["sketch_id"] == TARGET))
    sketch["constraints"].append({"constraint_id": "conflict-external-curve", "kind": "radius" if kind == "circle" else "arc_angle",
                                  "entity_ids": [LINE], "value": 10 if kind == "circle" else 90})
    before = snapshot(env, project)
    response = raw_tool(env, project, "preview_sketch", {"sketch": sketch})
    assert response.status_code == 200, response.text
    result = response.json()["result"]
    assert result["report"]["status"] == "contradictory" and result["entities"] == []
    assert snapshot(env, project) == before
    assert_rejected(env, project, before, raw_tool(env, project, "update_sketch", {"sketch": sketch}))
