"""Public persistent-circle/ARC source bridge, independent of projection helpers."""

import copy
import hashlib
import json
import math
import subprocess
import sys
from pathlib import Path

import cadquery as cq
import pytest
from fastapi.testclient import TestClient
from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.BRepAlgoAPI import BRepAlgoAPI_Check
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.Bnd import Bnd_Box
from OCP.GeomAbs import GeomAbs_Circle

from app import cad, topology
from app.domain import Sketch
from app.main import create_app
from app.sketch_solver import solve_sketch
from auth_helpers import login
from test_topology_references import change


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def profile(kind="arc", radius=8, start=0, sweep=math.pi, plane="XY", origin=None, center=None):
    center = center or [2, -1]
    if kind == "circle":
        entities = [{"entity_id": "circle", "type": "circle", "center": center, "radius": radius}]
    else:
        def point(fraction):
            angle = start + sweep * fraction
            return [center[0] + radius * math.cos(angle), center[1] + radius * math.sin(angle)]
        arc = {"entity_id": "arc", "type": "arc", "start": point(0), "through": point(.5), "end": point(1),
               "support_circle": {"center_mm": center, "radius_mm": radius}}
        entities = [arc, {"entity_id": "chord", "type": "line", "start": arc["end"], "end": arc["start"]}]
    return {"sketch_id": "block-profile", "name": "源轮廓", "plane": plane, "origin": origin or [3, 4, 5],
            "entities": entities, "constraints": [
                {"constraint_id": f"fixed-{entity['entity_id']}", "kind": "fixed", "entity_ids": [entity["entity_id"]]}
                for entity in entities]}


def plane_for(sketch):
    axes = {"XY": ((1, 0, 0), (0, 0, 1)), "XZ": ((1, 0, 0), (0, -1, 0)),
            "YZ": ((0, 1, 0), (1, 0, 0))}
    x, normal = axes[sketch["plane"]]
    return cq.Plane(origin=sketch["origin"], xDir=x, normal=normal)


def precise_bbox(shape):
    box = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape.wrapped, box, False, False)
    return list(box.Get())


def reference_material(sketch, height, start=0, sweep=math.pi, reverse=False):
    entity = sketch["entities"][0]
    radius = entity["radius"] if entity["type"] == "circle" else entity["support_circle"]["radius_mm"]
    center = entity["center"] if entity["type"] == "circle" else entity["support_circle"]["center_mm"]
    cylinder = cq.Solid.makeCylinder(radius, height)
    if entity["type"] == "arc":
        # Chord half-space: radial coordinate along the arc midpoint is >= R*cos(|sweep|/2).
        # For major arcs this bound is negative and retains the large circular segment.
        clip = cq.Solid.makeBox(4 * radius, 4 * radius, height,
                                cq.Vector(-2 * radius, radius * math.cos(abs(sweep) / 2), 0))
        clip = clip.rotate((0, 0, 0), (0, 0, 1), math.degrees(start + sweep / 2) - 90)
        cylinder = cylinder.intersect(clip)
    cylinder = cylinder.translate((center[0], center[1], -height if reverse else 0))
    return cylinder.moved(plane_for(sketch).location)


def instance_reference(shape, pose):
    if not pose or pose == {"translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}:
        return shape
    pivot = precise_bbox(shape)[:3]
    quaternion = pose["rotation_xyzw"]
    norm = math.sqrt(sum(value * value for value in quaternion))
    x, y, z, w = [value / norm for value in quaternion]
    sine = math.sqrt(x * x + y * y + z * z)
    result = shape.translate(tuple(-value for value in pivot))
    if sine:
        result = result.rotate((0, 0, 0), (x / sine, y / sine, z / sine), math.degrees(2 * math.atan2(sine, w)))
    return result.translate(tuple(a + b for a, b in zip(pivot, pose["translation_mm"])))


@pytest.fixture
def api(tmp_path, monkeypatch):
    observed = {"native": [], "placed": [], "export": [], "authors": []}
    original_instance, original_export, original_authors = cad._instance_shape, cad._export, cad._authored_edges

    def instance(shape, row):
        actual = original_instance(shape, row)
        observed["native"].append(shape)
        observed["placed"].append(actual)
        return actual

    def export(shape, *args, **kwargs):
        observed["export"].append(shape)
        return original_export(shape, *args, **kwargs)

    def authors(data, *args, **kwargs):
        actual = original_authors(data, *args, **kwargs)
        if data[3]["sketch_id"] == "block-profile":
            observed["authors"].append((data, actual))
        return actual

    monkeypatch.setattr(cad, "_instance_shape", instance)
    monkeypatch.setattr(cad, "_export", export)
    monkeypatch.setattr(cad, "_authored_edges", authors)
    with TestClient(create_app(tmp_path / "data", build=cad.build_geometry)) as client:
        login(client)
        response = client.post("/api/v1/projects", json={"template_id": "blank"})
        assert response.status_code == 200, response.text
        project = response.json()
        yield {"client": client, "url": f"/api/v1/projects/{project['id']}", "project": project,
               "observed": observed, "path": tmp_path}


def create_root(env, sketch, height=4, reverse=False):
    return change(env["client"], env["url"], env["project"], "apply_design_changes", {
        "idempotency_key": "curve-source-root", "changes": [
            {"tool": "create_sketch", "arguments": {"sketch": sketch}},
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": "block", "name": "圆弧源", "type": "extrude", "depends_on": [],
                "parameters": {"sketch_id": "block-profile", "length": height, "reverse": reverse}}}}]})


def source_bridge(env, project, sketch, height, start=0, sweep=math.pi, reverse=False, label="source"):
    expected_entity = sketch["entities"][0]
    kind = expected_entity["type"]
    report, wires, solved_edges = solve_sketch(Sketch.model_validate(sketch), return_entity_edges=True)
    assert report["status"] == "fully_constrained" and report["degrees_of_freedom"] == 0
    assert len(wires) == 1 and wires[0].IsClosed()
    authors = cad._authored_edges((report, wires, report["origin"], sketch, solved_edges))
    assert authors is not None and set(authors) == ({"circle"} if kind == "circle" else {"arc", "chord"})
    assert all(edge is solved_edges[name] for name, edge in authors.items())
    native = env["observed"]["native"][-1]
    frame = plane_for(sketch)
    radius = expected_entity["radius"] if kind == "circle" else expected_entity["support_circle"]["radius_mm"]
    center = expected_entity["center"] if kind == "circle" else expected_entity["support_circle"]["center_mm"]
    top_center = frame.toWorldCoords((*center, -height if reverse else height)).toTuple()
    candidates = []
    for edge in native.Edges():
        curve = BRepAdaptor_Curve(edge.wrapped)
        if curve.GetType() == GeomAbs_Circle and math.dist(curve.Circle().Location().Coord(), top_center) <= 1e-9:
            candidates.append((edge, curve))
    assert len(candidates) == 1
    edge, curve = candidates[0]
    parent = topology.describe(native, edge)
    assert parent["source_status"] == "unique" and len(parent["source_keys"]) == 1
    key = parent["source_keys"][0]
    status, recovered = topology.resolve(native, "edge", key)
    assert status == "unique" and recovered.isSame(edge)
    assert abs(curve.Circle().Radius() - radius) <= 1e-9
    axis = curve.Circle().Axis().Direction().Coord()
    normal = frame.zDir.toTuple()
    assert min(math.dist(axis, normal), math.dist(axis, tuple(-x for x in normal))) <= 1e-12
    first, last = curve.FirstParameter(), curve.LastParameter()
    assert abs((last - first) - (2 * math.pi if kind == "circle" else abs(sweep))) * radius <= 1e-9
    points = []
    if kind == "circle":
        assert edge.IsClosed() and len(edge.Vertices()) == 1
        assert topology.describe(native, edge.Vertices()[0])["source_status"] == "untracked"
    else:
        assert not edge.IsClosed() and len(edge.Vertices()) == 2
        expected_endpoints = [frame.toWorldCoords((*expected_entity[field], -height if reverse else height)).toTuple()
                              for field in ("start", "end")]
        for vertex in edge.Vertices():
            descriptor = topology.describe(native, vertex)
            assert descriptor["source_status"] == "unique" and len(descriptor["source_keys"]) == 1
            endpoint_key = descriptor["source_keys"][0]
            status, resolved = topology.resolve(native, "vertex", endpoint_key)
            assert status == "unique" and resolved.isSame(vertex) and resolved in edge.Vertices()
            parameter = BRep_Tool.Parameter_s(vertex.wrapped, edge.wrapped)
            role = "first" if abs(parameter - first) < 1e-12 else "last" if abs(parameter - last) < 1e-12 else None
            assert role is not None
            point = vertex.Center().toTuple()
            assert min(math.dist(point, expected) for expected in expected_endpoints) <= 1e-9
            assert math.dist(point, curve.Value(parameter).Coord()) <= 1e-9
            points.append({"role": role, "source_key": endpoint_key, "point_mm": point, "parameter": parameter})
        assert {point["role"] for point in points} == {"first", "last"}
        assert len({point["source_key"] for point in points}) == 2
        starts_at_author_start = math.dist(curve.Value(first).Coord(), expected_endpoints[0]) <= 1e-9
        for fraction in (0, .125, .5, .875, 1):
            author_fraction = fraction if starts_at_author_start else 1 - fraction
            angle = start + sweep * author_fraction
            expected = frame.toWorldCoords((center[0] + radius * math.cos(angle),
                                            center[1] + radius * math.sin(angle), -height if reverse else height))
            assert math.dist(curve.Value(first + (last - first) * fraction).Coord(), expected.toTuple()) <= 1e-9
    public = next(ref for ref in project["geometry"]["parts"][0]["topology_refs"]
                  if ref["kind"] == "edge" and key in ref["source_keys"])
    assert public["selectable"] and public["source_status"] == "unique" and public["geometry_type"] == "CIRCLE"
    if kind == "circle":
        assert [point["point_role"] for point in public["derived_points"]] == ["center"]
        assert all("endpoint_source_key" not in point for point in public["derived_points"])
    else:
        assert {point["endpoint_source_key"] for point in public["derived_points"] if point["point_role"] == "endpoint"} == {
            point["source_key"] for point in points}
    record = {"design_version": project["current_version"], "kind": kind, "source_key": key,
              "actual_circle": {"center_mm": curve.Circle().Location().Coord(), "axis": axis, "radius_mm": radius},
              "trim_parameters": [first, last], "closed": edge.IsClosed(), "endpoints": points,
              "public_reference": public, "sketch_created_at": project["sketches"][0]["created_at"],
              "feature_created_at": project["features"][0]["created_at"]}
    write_json(env["path"] / f"{label}-source.json", record)
    return record


def assert_material(env, project, expected, label, critical_points=None):
    response = env["client"].get(f"{env['url']}/export/step?version={project['current_version']}")
    assert response.status_code == 200, response.text
    step = env["path"] / f"{label}-downloaded.step"
    step.write_bytes(response.content)
    restored = cq.importers.importStep(str(step)).val()
    records = []
    for kind, actual in (("memory", env["observed"]["export"][-1]), ("downloaded_STEP", restored)):
        assert actual.isValid() and BRepCheck_Analyzer(actual.wrapped).IsValid()
        assert len(actual.Solids()) == 1 and BRepAlgoAPI_Check(actual.wrapped, False, True).IsValid()
        differences = [actual.cut(expected).Volume(), expected.cut(actual).Volume()]
        assert max(differences) <= 1e-8
        assert abs(actual.Volume() - expected.Volume()) <= 1e-8
        bbox_errors = [abs(a - b) for a, b in zip(precise_bbox(actual), precise_bbox(expected))]
        assert max(bbox_errors) <= 1e-9
        # Cylinder parameter seams may subdivide the independent reference differently.
        # Trim cases check the independently specified authored endpoints, never seam aliases.
        points = critical_points if critical_points is not None else [vertex.Center().toTuple() for vertex in expected.Vertices()]
        vertex_errors = [min(math.dist(point, candidate.Center().toTuple())
                             for candidate in actual.Vertices()) for point in points]
        assert max(vertex_errors) <= 1e-9
        records.append({"kind": kind, "volume_mm3": actual.Volume(), "bidirectional_difference_mm3": differences,
                        "bbox_errors_mm": bbox_errors, "expected_vertex_errors_mm": vertex_errors})
    write_json(env["path"] / f"{label}-material.json", {
        "design_version": project["current_version"], "STEP_sha256": hashlib.sha256(response.content).hexdigest(),
        "expected_volume_mm3": expected.Volume(), "results": records})


@pytest.mark.parametrize("sweep", [math.pi / 2, math.pi, 3 * math.pi / 2, -math.pi / 2, -math.pi, -3 * math.pi / 2],
                         ids=["quarter-ccw", "semicircle-ccw", "major-ccw", "quarter-cw", "semicircle-cw", "major-cw"])
def test_required_support_arc_public_solver_native_prism_has_actual_trim_and_two_unique_vertices(api, sweep):
    sketch = profile(sweep=sweep)
    project = create_root(api, sketch)
    assert api["observed"]["authors"] and api["observed"]["authors"][-1][1] is not None
    source_bridge(api, project, sketch, 4, sweep=sweep)
    expected = reference_material(sketch, 4, sweep=sweep)
    assert abs(expected.Volume() - 32 * (abs(sweep) - math.sin(abs(sweep))) * 4) <= 1e-8
    assert_material(api, project, expected, "initial")


@pytest.mark.parametrize("plane", ["XY", "XZ", "YZ"])
def test_single_circle_native_source_is_full_period_without_authored_seam_endpoint(api, plane):
    sketch = profile("circle", plane=plane)
    project = create_root(api, sketch)
    source_bridge(api, project, sketch, 4)
    assert_material(api, project, reference_material(sketch, 4), "initial")


def historical_state(env, project):
    store = env["client"].app.state.service.store
    records = {}
    for row in store.versions(project["id"]):
        version = row["version"]
        directory = store.artifact_dir(project["id"], version)
        records[version] = {"snapshot": store.load_raw(project["id"], version),
                            "files": {name: (directory / name).read_bytes() for name in ("model.step", "model.stl")
                                      if (directory / name).is_file()}}
    return records


def assert_history(env, project, old):
    store = env["client"].app.state.service.store
    for version, record in old.items():
        assert store.load_raw(project["id"], version) == record["snapshot"]
        directory = store.artifact_dir(project["id"], version)
        assert all((directory / name).read_bytes() == content for name, content in record["files"].items())
        if "model.step" in record["files"]:
            response = env["client"].get(f"{env['url']}/export/step?version={version}")
            assert response.status_code == 200 and response.content == record["files"]["model.step"]


def endpoint_reference_points(sketch, height, reverse=False, pose=None, material=None):
    if sketch["entities"][0]["type"] != "arc":
        return None
    points = [plane_for(sketch).toWorldCoords((*sketch["entities"][0][field], z)).toTuple()
              for field in ("start", "end") for z in (0, -height if reverse else height)]
    if not pose:
        return points
    pivot = precise_bbox(material)[:3]
    x, y, z, w = pose["rotation_xyzw"]
    sine = math.sqrt(x * x + y * y + z * z)
    result = []
    for point in points:
        vertex = cq.Vertex.makeVertex(*point).translate(tuple(-value for value in pivot))
        vertex = vertex.rotate((0, 0, 0), (x / sine, y / sine, z / sine), math.degrees(2 * math.atan2(sine, w)))
        result.append(vertex.translate(tuple(a + b for a, b in zip(pivot, pose["translation_mm"]))).Center().toTuple())
    return result


@pytest.mark.parametrize("kind", ["circle", "arc"])
def test_public_curve_source_keys_follow_radius_height_start_trim_plane_origin_pose_cache_and_fresh(api, kind):
    sketch = profile(kind)
    project = create_root(api, sketch)
    sketch = copy.deepcopy(project["sketches"][0])
    first = source_bridge(api, project, sketch, 4, label="stage-0")
    old = historical_state(api, project)
    originals = (first["source_key"], {row["role"]: row["source_key"] for row in first["endpoints"]})
    stages = [(10, 6, .3, 3 * math.pi / 2, "XY", [3, 4, 5], [2, -1], False),
              (8, 4, -.7, math.pi / 2, "XZ", [7, -2, 4], [-1, 3], True)]
    for index, (radius, height, start, sweep, plane, origin, center, reverse) in enumerate(stages, 1):
        replacement = profile(kind, radius, start, sweep, plane, origin, center)
        sketch.update(replacement)
        project = change(api["client"], api["url"], project, "apply_design_changes", {
            "idempotency_key": f"source-stage-{index}", "changes": [
                {"tool": "update_sketch", "arguments": {"sketch": sketch}},
                {"tool": "update_feature_parameters", "arguments": {
                    "feature_id": "block", "parameters": {"length": height, "reverse": reverse}}}]})
        sketch = copy.deepcopy(project["sketches"][0])
        record = source_bridge(api, project, sketch, height, start, sweep, reverse, f"stage-{index}")
        assert (record["source_key"], {row["role"]: row["source_key"] for row in record["endpoints"]}) == originals
        assert (record["feature_created_at"], record["sketch_created_at"]) == (first["feature_created_at"], first["sketch_created_at"])
        expected = reference_material(sketch, height, start, sweep, reverse)
        assert_material(api, project, expected, f"stage-{index}", endpoint_reference_points(sketch, height, reverse))
        assert_history(api, project, old)
        old.update(historical_state(api, project))
    angle = math.radians(41)
    scale = math.sin(angle / 2) / math.sqrt(14)
    pose = {"translation_mm": [11, -7, 3], "rotation_xyzw": [scale, 2 * scale, 3 * scale, math.cos(angle / 2)]}
    project = change(api["client"], api["url"], project, "update_part_instance_pose", {"instance_id": "block", "pose": pose})
    record = source_bridge(api, project, sketch, height, start, sweep, reverse, "placed")
    assert (record["source_key"], {row["role"]: row["source_key"] for row in record["endpoints"]}) == originals
    local = reference_material(sketch, height, start, sweep, reverse)
    expected = instance_reference(local, pose)
    critical = endpoint_reference_points(sketch, height, reverse, pose, local)
    assert_material(api, project, expected, "placed", critical)
    assert_history(api, project, old)
    # The same process must use the native cache without regenerating either root or endpoints.
    warm = cad.build_geometry(project, api["path"] / "warm-cad")
    assert "block" not in warm["recomputed_feature_ids"]
    source_bridge(api, project, sketch, height, start, sweep, reverse, "warm-cache")
    assert_material(api, project, expected, "warm-cache", critical)
    write_json(api["path"] / "fresh-project.json", project)
    write_json(api["path"] / "fresh-expected.json", {"edge_key": originals[0], "endpoint_keys": list(originals[1].values())})
    code = '''
import json,sys
from pathlib import Path
from app import cad,topology
from OCP.BRepAdaptor import BRepAdaptor_Curve
project=json.loads(Path(sys.argv[1]).read_text());expected=json.loads(Path(sys.argv[2]).read_text());native=[]
original=cad._instance_shape
def capture(shape,row):
    native.append(shape)
    return original(shape,row)
cad._instance_shape=capture
result=cad.build_geometry(project,Path(sys.argv[3]));shape=native[-1]
status,edge=topology.resolve(shape,"edge",expected["edge_key"])
assert status=="unique" and edge is not None
curve=BRepAdaptor_Curve(edge.wrapped)
points=[]
for key in expected["endpoint_keys"]:
    status,vertex=topology.resolve(shape,"vertex",key)
    assert status=="unique" and vertex in edge.Vertices()
    points.append({"source_key":key,"point_mm":vertex.Center().toTuple()})
Path(sys.argv[4]).write_text(json.dumps({"design_version":result["design_version"],"exact":result["exact"],
"sketch_reports":result["sketch_reports"],"source_key":expected["edge_key"],"endpoints":points,
"center_mm":curve.Circle().Location().Coord(),"radius_mm":curve.Circle().Radius(),
"trim_parameters":[curve.FirstParameter(),curve.LastParameter()]}))
'''
    completed = subprocess.run([sys.executable, "-c", code, str(api["path"] / "fresh-project.json"),
                                str(api["path"] / "fresh-expected.json"), str(api["path"] / "fresh-cad"),
                                str(api["path"] / "fresh-result.json")],
                               cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, timeout=60)
    (api["path"] / "fresh-process.stdout.txt").write_text(completed.stdout + completed.stderr)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    fresh = json.loads((api["path"] / "fresh-result.json").read_text())
    assert fresh["design_version"] == project["current_version"] and fresh["sketch_reports"] == warm["sketch_reports"]
    assert fresh["source_key"] == record["source_key"]
    assert fresh["center_mm"] == pytest.approx(record["actual_circle"]["center_mm"], abs=1e-9)
    assert fresh["trim_parameters"] == pytest.approx(record["trim_parameters"], abs=1e-12)
    for point in fresh["endpoints"]:
        expected_point = next(row for row in record["endpoints"] if row["source_key"] == point["source_key"])
        assert math.dist(point["point_mm"], expected_point["point_mm"]) <= 1e-9
    fresh_shape = cq.importers.importStep(str(api["path"] / "fresh-cad" / "model.step")).val()
    assert BRepCheck_Analyzer(fresh_shape.wrapped).IsValid() and BRepAlgoAPI_Check(fresh_shape.wrapped, False, True).IsValid()
    differences = [fresh_shape.cut(expected).Volume(), expected.cut(fresh_shape).Volume()]
    assert max(differences) <= 1e-8
    write_json(api["path"] / "fresh-material.json", {"bidirectional_difference_mm3": differences,
                                                      "volume_mm3": fresh_shape.Volume()})
    assert_history(api, project, old)


def source_point_datum(env, project, record, endpoint=None):
    ref = record["public_reference"]
    role = "center" if record["kind"] == "circle" else "endpoint"
    points = [point for point in ref["derived_points"] if point["point_role"] == role]
    point = min(points, key=lambda row: row["point_mm"][0]) if endpoint == "left" else points[0]
    arguments = {"definition_id": "block", "datum": {
        "datum_id": "source-point", "name": "来源点", "kind": "point",
        "pose": {"translation_mm": point["point_mm"], "rotation_xyzw": [0, 0, 0, 1]},
        "topology_source": {"kind": "edge", "part_id": "block", "reference_id": ref["reference_id"],
                            "fingerprint": ref["fingerprint"], "design_version": project["current_version"],
                            "point_role": role, "endpoint_source_key": point.get("endpoint_source_key")}}}
    project = change(env["client"], env["url"], project, "create_datum", arguments)
    assert project["part_definitions"][0]["datums"][0]["status"] == "valid"
    return project


@pytest.mark.parametrize("kind", ["circle", "arc"])
@pytest.mark.parametrize("creator", ["feature", "profile"])
def test_json_reopen_preserves_creator_but_recreated_feature_or_profile_cannot_inherit_curve_source(api, kind, creator):
    sketch = profile(kind)
    project = create_root(api, sketch)
    record = source_bridge(api, project, sketch, 4, label="original")
    project = source_point_datum(api, project, record)
    old = historical_state(api, project)
    response = api["client"].get(f"{api['url']}/export/json?version={project['current_version']}")
    assert response.status_code == 200
    document = response.json()
    reopened = api["client"].post("/api/v1/projects/imports/json", json=document)
    assert reopened.status_code == 200, reopened.text
    current = reopened.json()
    env = {**api, "url": f"/api/v1/projects/{current['id']}"}
    current_record = source_bridge(env, current, current["sketches"][0], 4, label="json-preserved")
    assert current_record["source_key"] == record["source_key"]
    assert {row["source_key"] for row in current_record["endpoints"]} == {row["source_key"] for row in record["endpoints"]}
    assert current_record["feature_created_at"] == record["feature_created_at"]
    assert current_record["sketch_created_at"] == record["sketch_created_at"]
    assert current["part_definitions"][0]["datums"][0]["status"] == "valid"
    assert_material(env, current, reference_material(sketch, 4), "json-preserved")
    changed = copy.deepcopy(document)
    collection = "features" if creator == "feature" else "sketches"
    changed["project"][collection][0]["created_at"] = "2026-11-01T00:00:00Z"
    recreated = api["client"].post("/api/v1/projects/imports/json", json=changed)
    assert recreated.status_code == 200, recreated.text
    current = recreated.json()
    env = {**api, "url": f"/api/v1/projects/{current['id']}"}
    native = api["observed"]["native"][-1]
    assert topology.resolve(native, "edge", record["source_key"])[0] == "missing"
    assert all(topology.resolve(native, "vertex", row["source_key"])[0] == "missing" for row in record["endpoints"])
    datum = current["part_definitions"][0]["datums"][0]
    assert datum["status"] == "invalid" and "missing" in datum["invalid_reason"]
    replacement = source_bridge(env, current, current["sketches"][0], 4, label="recreated")
    assert replacement["source_key"] != record["source_key"]
    assert_material(env, current, reference_material(sketch, 4), "recreated")
    write_json(api["path"] / "creator-rejection.json", {
        "changed_creator": creator, "old_source_key": record["source_key"],
        "old_endpoint_keys": [row["source_key"] for row in record["endpoints"]],
        "replacement_source_key": replacement["source_key"], "datum": datum})
    assert_history(api, project, old)


@pytest.mark.parametrize("failure", ["missing-support", "wrong-support", "zero-trim", "full-turn"])
def test_invalid_required_arc_support_and_zero_or_closed_trim_preserve_current_history_and_step(api, failure):
    sketch = profile()
    project = create_root(api, sketch)
    record = source_bridge(api, project, sketch, 4)
    old = historical_state(api, project)
    current = api["client"].app.state.service.store.load_raw(project["id"])
    invalid = copy.deepcopy(project["sketches"][0])
    arc = invalid["entities"][0]
    if failure == "missing-support":
        arc.pop("support_circle")
    elif failure == "wrong-support":
        arc["support_circle"]["radius_mm"] += .001
    elif failure == "zero-trim":
        arc["through"] = arc["end"] = arc["start"]
    else:
        arc["end"] = arc["start"]
    response = api["client"].post(api["url"] + "/tools", json={
        "tool": "update_sketch", "expected_version": project["current_version"], "arguments": {"sketch": invalid}})
    assert response.status_code == 422, response.text
    assert api["client"].app.state.service.store.load_raw(project["id"]) == current
    assert_history(api, project, old)
    write_json(api["path"] / "invalid-support-rejection.json", {"failure": failure, "status": response.status_code,
                                                                 "response": response.json(), "source_key": record["source_key"]})


def rectangle_profile(origin, width, depth):
    corners = [(0, 0), (width, 0), (width, depth), (0, depth)]
    return {"sketch_id": "source-cutter", "name": "来源切除", "plane": "XY", "origin": origin,
            "entities": [{"entity_id": str(index), "type": "line", "start": corners[index],
                          "end": corners[(index + 1) % 4]} for index in range(4)],
            "constraints": [{"constraint_id": f"cut-fixed-{index}", "kind": "fixed", "entity_ids": [str(index)]}
                            for index in range(4)]}


@pytest.mark.parametrize("kind", ["circle", "arc"])
@pytest.mark.parametrize("modification", ["partial", "split"])
def test_real_modified_curve_exposes_partial_trim_or_ambiguous_descendants_without_retargeting_old_endpoints(api, kind, modification):
    sketch = profile(kind, origin=[0, 0, 0], center=[0, 0])
    project = create_root(api, sketch)
    record = source_bridge(api, project, sketch, 4, label="root")
    if kind == "arc":
        project = source_point_datum(api, project, record, "left")
    old = historical_state(api, project)
    if modification == "split":
        cutter = rectangle_profile([-1, -16, 4], 2, 32)
        cut_depth = 1
        removed = cq.Solid.makeBox(2, 32, 1, cq.Vector(-1, -16, 3))
    elif kind == "circle":
        cutter = rectangle_profile([-16, -16, 4], 32, 16)
        cut_depth = 4
        removed = cq.Solid.makeBox(32, 16, 4, cq.Vector(-16, -16, 0))
    else:
        cutter = rectangle_profile([-16, -16, 4], 12, 32)
        cut_depth = 4
        removed = cq.Solid.makeBox(12, 32, 4, cq.Vector(-16, -16, 0))
    project = change(api["client"], api["url"], project, "apply_design_changes", {
        "idempotency_key": "modify-circle-source", "changes": [
            {"tool": "create_sketch", "arguments": {"sketch": cutter}},
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": "source-cut", "name": "来源切除", "type": "cut", "depends_on": ["block"],
                "parameters": {"sketch_id": "source-cutter", "length": cut_depth, "reverse": True}}}}]})
    native = api["observed"]["native"][-1]
    status, resolved = topology.resolve(native, "edge", record["source_key"])
    assert status == ("ambiguous" if modification == "split" else "unique")
    descendants = [edge for edge in native.Edges() if record["source_key"] in topology.describe(native, edge)["source_keys"]]
    assert len(descendants) == (3 if modification == "split" and kind == "circle" else 2 if modification == "split" else 1)
    actual_curves = []
    for edge in descendants:
        curve = BRepAdaptor_Curve(edge.wrapped)
        assert curve.GetType() == GeomAbs_Circle and not edge.IsClosed() and len(edge.Vertices()) == 2
        assert curve.LastParameter() - curve.FirstParameter() < (2 * math.pi if kind == "circle" else math.pi) - 1e-9
        actual_curves.append({"range": [curve.FirstParameter(), curve.LastParameter()],
                              "length_mm": edge.Length(), "source": topology.describe(native, edge),
                              "vertices": [{"point_mm": vertex.Center().toTuple(), **topology.describe(native, vertex)}
                                           for vertex in edge.Vertices()]})
    endpoint_statuses = {row["source_key"]: topology.resolve(native, "vertex", row["source_key"])[0]
                         for row in record["endpoints"]}
    if kind == "arc":
        datum = project["part_definitions"][0]["datums"][0]
        assert datum["status"] == "invalid"
        assert ("ambiguous" if modification == "split" else "missing") in datum["invalid_reason"]
    expected = reference_material(sketch, 4).cut(removed)
    assert_material(api, project, expected, "modified")
    assert_history(api, project, old)
    write_json(api["path"] / "modified-source.json", {"kind": kind, "modification": modification,
        "old_source_key": record["source_key"], "old_parent_resolution": status, "actual_descendants": actual_curves,
        "old_endpoint_statuses": endpoint_statuses,
        "datum": project["part_definitions"][0]["datums"][0] if kind == "arc" else None})
