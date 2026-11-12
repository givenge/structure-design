"""Independent real API/STEP acceptance of root-stage finite LINE projection."""

import asyncio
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
from OCP.BRepAlgoAPI import BRepAlgoAPI_Check
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.Bnd import Bnd_Box

from app import cad, topology
from app.main import create_app
from auth_helpers import login
from test_topology_references import change


ROOT = "projection-root"
PROFILE = "root-profile"
TARGET = "projected-strip"
LINE = "projected-edge"
LINK = "root-edge-projection"
DATUM = "root-top"


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def root_profile(width=20):
    corners = [(0, 0), (width, 0), (width, 10), (0, 10)]
    names = ["bottom", "right", "top", "left"]
    return {"sketch_id": PROFILE, "name": "四线根轮廓", "plane": "XY", "origin": [0, 0, 0],
            "entities": [{"entity_id": name, "type": "line", "start": list(corners[i]),
                          "end": list(corners[(i + 1) % 4])} for i, name in enumerate(names)],
            "constraints": [
                {"constraint_id": "root-anchor", "kind": "fixed", "entity_ids": ["left"]},
                *[{"constraint_id": f"root-join-{a}", "kind": "coincident",
                   "entity_ids": [a, b]}
                  for a, b in zip(names, names[1:] + names[:1])],
                *[{"constraint_id": f"root-direction-{name}", "kind": kind, "entity_ids": [name]}
                  for name, kind in [("bottom", "horizontal"), ("right", "vertical"), ("top", "horizontal")]],
                {"constraint_id": "root-width", "kind": "length", "entity_ids": ["bottom"], "value": width},
            ]}


def raw_tool(env, project, tool, arguments, expected_version=None):
    return env["client"].post(env["url"] + "/tools", json={
        "tool": tool, "expected_version": project["current_version"] if expected_version is None else expected_version,
        "arguments": arguments,
    })


def snapshot(env, project):
    store = env["client"].app.state.service.store
    versions = store.versions(project["id"])
    files = {}
    for row in versions:
        directory = store.artifact_dir(project["id"], row["version"])
        files[row["version"]] = {str(p.relative_to(directory)): p.read_bytes()
                                 for p in directory.rglob("*") if p.is_file()}
    return {"projects": env["client"].get("/api/v1/projects").json(),
            "current": store.load_raw(project["id"]), "versions": versions,
            "history": {row["version"]: store.load_raw(project["id"], row["version"]) for row in versions},
            "files": files}


def assert_rejected(env, project, before, response, status=422):
    assert response.status_code == status, response.text
    assert snapshot(env, project) == before


@pytest.fixture
def api(tmp_path, monkeypatch):
    memory, live_parts, active = {}, {}, [None]
    real_export, real_part = cad._export, cad._part

    def observe_export(shape, directory, *args, **kwargs):
        memory[str(Path(directory))] = shape
        return real_export(shape, directory, *args, **kwargs)

    def observe_part(shape, *args, **kwargs):
        result = real_part(shape, *args, **kwargs)
        live_parts[active[0]][result["part_id"]] = shape
        return result

    def real_build(project, directory, **kwargs):
        key = str(Path(directory))
        active[0], live_parts[key] = key, {}
        try:
            return cad.build_geometry(project, directory, **kwargs)
        finally:
            active[0] = None

    monkeypatch.setattr(cad, "_export", observe_export)
    monkeypatch.setattr(cad, "_part", observe_part)
    with TestClient(create_app(tmp_path / "data", build=real_build)) as client:
        login(client)
        response = client.post("/api/v1/projects", json={"template_id": "blank"})
        assert response.status_code == 200, response.text
        project = response.json()
        url = f"/api/v1/projects/{project['id']}"
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "finite-line-root", "changes": [
                {"tool": "create_sketch", "arguments": {"sketch": root_profile()}},
                {"tool": "create_feature", "arguments": {"feature": {
                    "feature_id": ROOT, "name": "投影来源根体", "type": "extrude", "depends_on": [],
                    "parameters": {"sketch_id": PROFILE, "length": 4, "reverse": False}}}},
            ]})
        part = project["geometry"]["parts"][0]
        top = [r for r in part["topology_refs"] if r["kind"] == "face"
               and r["normal"] == [0, 0, 1] and abs(r["point_mm"][2] - 4) < 1e-9]
        assert len(top) == 1 and top[0]["source_status"] == "unique" and top[0]["selectable"]
        project = change(client, url, project, "create_datum", {
            "definition_id": ROOT, "datum": {"datum_id": DATUM, "name": "根体顶面", "kind": "plane",
                "pose": {"translation_mm": [0, 0, 4], "rotation_xyzw": [0, 0, 0, 1]},
                "topology_source": {"part_id": part["part_id"], "reference_id": top[0]["reference_id"],
                                    "fingerprint": top[0]["fingerprint"], "design_version": project["current_version"]}}})
        yield {"client": client, "url": url, "project": project, "directory": tmp_path,
               "memory": memory, "live_parts": live_parts, "build": real_build}


def selected_edge(project, role="bottom", cap="end"):
    feature = next(f for f in project["features"] if f["feature_id"] == ROOT)
    sketch = next(s for s in project["sketches"] if s["sketch_id"] == PROFILE)
    key = topology.source_key("prism", ROOT, PROFILE, [feature["created_at"], sketch["created_at"]],
                              "entity", role, cap)
    matches = [(part, ref) for part in project["geometry"]["parts"] for ref in part["topology_refs"]
               if ref["kind"] == "edge" and key in ref["source_keys"]]
    assert len(matches) == 1, matches
    part, reference = matches[0]
    assert reference["source_status"] == "unique" and reference["selectable"]
    assert reference["geometry_type"] == "LINE" and len(reference["source_keys"]) == 1
    endpoints = reference["derived_points"]
    assert len(endpoints) == 2 and all(p["point_role"] == "endpoint" and p["source_status"] == "unique"
                                        and p["endpoint_source_key"] for p in endpoints)
    assert len({p["endpoint_source_key"] for p in endpoints}) == 2
    return part, reference


def empty_target(datum_id=DATUM):
    return {"sketch_id": TARGET, "name": "关联投影槽", "plane": "XY", "origin": [0, 0, 0],
            "datum_definition_id": ROOT, "datum_id": datum_id, "entities": [], "constraints": []}


def proposal(env, project, sketch=None, selection=None):
    part, ref = selection or selected_edge(project)
    response = raw_tool(env, project, "preview_sketch", {
        "sketch": sketch or empty_target(), "projection": {
            "source_feature_id": ROOT, "part_id": part["part_id"], "reference_id": ref["reference_id"],
            "fingerprint": ref["fingerprint"], "design_version": project["current_version"],
            "entity_id": LINE, "constraint_id": LINK}})
    assert response.status_code == 200, response.text
    result = response.json()["result"]
    assert result["source_version"] == project["current_version"]
    assert result["sketch"]["entities"] == result["entities"]
    assert len(result["entities"]) == len((sketch or empty_target())["entities"]) + 1
    source = next(c for c in result["sketch"]["constraints"] if c["constraint_id"] == LINK)
    root = next(f for f in project["features"] if f["feature_id"] == ROOT)
    assert source["kind"] == "model_projection" and source["entity_ids"] == [LINE]
    assert source["driving"] is True and all(source[k] is None for k in ("value", "positions", "pattern"))
    identity = source["projection_source"]
    assert set(identity) == {"definition_id", "part_id", "source_feature_id", "source_feature_created_at",
                             "source_key", "endpoint_source_keys", "reference_id", "fingerprint",
                             "design_version", "topology_origin"}
    assert identity["definition_id"] == ROOT and identity["part_id"] == part["part_id"]
    assert identity["source_feature_id"] == ROOT and identity["source_feature_created_at"] == root["created_at"]
    assert identity["source_key"] == ref["source_keys"][0]
    assert set(identity["endpoint_source_keys"]) == {p["endpoint_source_key"] for p in ref["derived_points"]}
    assert identity["reference_id"] == ref["reference_id"] and identity["fingerprint"] == ref["fingerprint"]
    assert identity["design_version"] == project["current_version"] and identity["topology_origin"] is None
    line = next(e for e in result["entities"] if e["entity_id"] == LINE)
    assert line["type"] == "line" and line["construction"] is True
    return result


def root_stage(env, project, label):
    payload = copy.deepcopy(project)
    payload["features"] = [f for f in payload["features"] if f["feature_id"] == ROOT]
    payload["sketches"] = [s for s in payload["sketches"] if s["sketch_id"] == PROFILE]
    directory = env["directory"] / (label + "-root-stage")
    result = env["build"](payload, str(directory))
    assert result["status"] == "success", result["diagnostics"]
    assert len(env["live_parts"][str(directory)]) == 1
    return next(iter(env["live_parts"][str(directory)].values()))


def assert_projection(env, project, result, label):
    sketch = result["sketch"]
    link = next(c for c in sketch["constraints"] if c["kind"] == "model_projection")
    source = link["projection_source"]
    stage = root_stage(env, project, label)
    status, edge = topology.resolve(stage, "edge", source["source_key"])
    assert status == "unique" and edge.geomType() == "LINE"
    assert math.isfinite(edge.Length()) and edge.Length() > 1e-9
    frame = result["report"]["plane_frame"]
    origin, x_dir, normal = (frame[k] for k in ("origin_mm", "x_dir", "normal"))
    y_dir = [normal[1] * x_dir[2] - normal[2] * x_dir[1], normal[2] * x_dir[0] - normal[0] * x_dir[2],
             normal[0] * x_dir[1] - normal[1] * x_dir[0]]
    line = next(e for e in result["entities"] if e["entity_id"] == LINE)
    checks = []
    for field, key in zip(("start", "end"), source["endpoint_source_keys"]):
        status, vertex = topology.resolve(stage, "vertex", key)
        assert status == "unique" and any(vertex.isSame(v) for v in edge.Vertices())
        point = vertex.Center().toTuple()
        expected = [sum((point[i] - origin[i]) * direction[i] for i in range(3)) for direction in (x_dir, y_dir)]
        error = math.dist(line[field], expected)
        assert error <= 1e-9, (field, point, line[field], expected, error)
        foot = [origin[i] + line[field][0] * x_dir[i] + line[field][1] * y_dir[i] for i in range(3)]
        independent_foot = [point[i] - sum((point[j] - origin[j]) * normal[j] for j in range(3)) * normal[i]
                            for i in range(3)]
        assert math.dist(foot, independent_foot) <= 1e-9
        checks.append({"field": field, "endpoint_source_key": key, "actual_root_vertex_mm": point,
                       "expected_uv_mm": expected, "returned_uv_mm": line[field], "error_mm": error})
    write_json(env["directory"] / (label + "-projection.json"), checks)
    return line, link


def strip(proposed):
    sketch = copy.deepcopy(proposed["sketch"])
    line = sketch["entities"][0]
    line["construction"] = False
    a, b = line["start"], line["end"]
    sketch["entities"].extend([
        {"entity_id": "strip-right", "type": "line", "start": b, "end": [b[0], b[1] + 2]},
        {"entity_id": "strip-top", "type": "line", "start": [b[0], b[1] + 2], "end": [a[0], a[1] + 2]},
        {"entity_id": "strip-left", "type": "line", "start": [a[0], a[1] + 2], "end": a},
    ])
    ids = [LINE, "strip-right", "strip-top", "strip-left"]
    sketch["constraints"].extend([
        *[{"constraint_id": f"strip-join-{a}", "kind": "coincident", "entity_ids": [a, b]}
          for a, b in zip(ids, ids[1:] + ids[:1])],
        *[{"constraint_id": f"strip-direction-{name}", "kind": kind, "entity_ids": [name]}
          for name, kind in [("strip-right", "vertical"), ("strip-top", "horizontal"), ("strip-left", "vertical")]],
        {"constraint_id": "strip-width", "kind": "length", "entity_ids": ["strip-right"], "value": 2},
    ])
    return sketch


def save_strip(env, project):
    proposed = proposal(env, project)
    project = change(env["client"], env["url"], project, "apply_design_changes", {
        "idempotency_key": "projected-strip-cut", "changes": [
            {"tool": "create_sketch", "arguments": {"sketch": strip(proposed)}},
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": "strip-cut", "name": "关联窄槽切除", "type": "cut", "depends_on": [ROOT],
                "parameters": {"sketch_id": TARGET, "length": 1, "reverse": True}}}},
        ]})
    return project


def preview_saved(env, project):
    sketch = next(s for s in project["sketches"] if s["sketch_id"] == TARGET)
    response = raw_tool(env, project, "preview_sketch", {"sketch": sketch})
    assert response.status_code == 200, response.text
    result = response.json()["result"]
    assert result["source_version"] == project["current_version"]
    assert result["sketch"]["entities"] == result["entities"]
    assert result["report"]["sketch_id"] == TARGET
    assert result["report"]["datum_definition_id"] == ROOT and result["report"]["datum_id"] == sketch["datum_id"]
    return result


def assert_material(env, project, width, label):
    expected = cq.Solid.makeBox(width, 10, 4).cut(cq.Solid.makeBox(width, 2, 1, cq.Vector(0, 0, 3)))
    store = env["client"].app.state.service.store
    directory = store.artifact_dir(project["id"], project["current_version"])
    response = env["client"].get(env["url"] + f"/export/step?version={project['current_version']}")
    assert response.status_code == 200 and response.content == (directory / "model.step").read_bytes(), response.text
    path = env["directory"] / (label + "-downloaded.step")
    path.write_bytes(response.content)
    downloaded = cq.importers.importStep(str(path)).val()
    memory = env["memory"][str(directory)]
    results = []
    for name, actual in [("memory", memory), ("downloaded_STEP", downloaded)]:
        assert BRepCheck_Analyzer(actual.wrapped).IsValid() and actual.isValid()
        assert len(actual.Solids()) == 1 and BRepAlgoAPI_Check(actual.wrapped, False, True).IsValid()
        assert actual.Volume() == pytest.approx(width * 38, abs=1e-6)
        differences = [actual.cut(expected).Volume(), expected.cut(actual).Volume()]
        assert all(abs(value) < 1e-6 for value in differences), (name, differences)
        box = Bnd_Box()
        BRepBndLib.AddOptimal_s(actual.wrapped, box, False, False)
        assert box.Get() == pytest.approx([0, 0, 0, width, 10, 4], abs=1e-9)
        points = [v.Center().toTuple() for v in actual.Vertices()]
        expected_points = [v.Center().toTuple() for v in expected.Vertices()]
        assert len(points) == len(expected_points)
        errors = [min(math.dist(p, q) for q in points) for p in expected_points]
        assert max(errors) <= 1e-9, (name, errors)
        results.append({"kind": name, "volume_mm3": actual.Volume(), "bidirectional_difference_mm3": differences,
                        "geometric_bbox_mm": box.Get(), "expected_vertex_errors_mm": errors})
    assert project["geometry"]["design_version"] == project["current_version"]
    assert project["geometry"]["exact"]["volume_mm3"] == pytest.approx(width * 38, abs=1e-6)
    write_json(env["directory"] / (label + "-material.json"), {
        "project_id": project["id"], "version": project["current_version"], "width_mm": width,
        "STEP_sha256": hashlib.sha256(response.content).hexdigest(), "results": results})


def resized(env, project, width):
    sketch = copy.deepcopy(next(s for s in project["sketches"] if s["sketch_id"] == PROFILE))
    next(c for c in sketch["constraints"] if c["constraint_id"] == "root-width")["value"] = width
    return change(env["client"], env["url"], project, "update_sketch", {"sketch": sketch})


def assert_fresh_process(env, project, width):
    payload = env["directory"] / "fresh-process-project.json"
    result_path = env["directory"] / "fresh-process-result.json"
    directory = env["directory"] / "fresh-process-cad"
    write_json(payload, project)
    script = """
import json, sys
from pathlib import Path
import cadquery as cq
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepAlgoAPI import BRepAlgoAPI_Check
from app import cad
captured = []
original = cad._export
def observe(shape, directory, *args, **kwargs):
    captured.append(shape)
    return original(shape, directory, *args, **kwargs)
cad._export = observe
project = json.loads(Path(sys.argv[1]).read_text())
result = cad.build_geometry(project, sys.argv[2])
assert result['status'] == 'success', result['diagnostics']
actual = captured[-1]
width = float(sys.argv[4])
expected = cq.Solid.makeBox(width, 10, 4).cut(cq.Solid.makeBox(width, 2, 1, cq.Vector(0, 0, 3)))
assert BRepCheck_Analyzer(actual.wrapped).IsValid() and BRepAlgoAPI_Check(actual.wrapped, False, True).IsValid()
assert len(actual.Solids()) == 1
differences = [actual.cut(expected).Volume(), expected.cut(actual).Volume()]
assert all(abs(value) < 1e-6 for value in differences), differences
Path(sys.argv[3]).write_text(json.dumps({'geometry': result, 'memory_difference_mm3': differences}))
"""
    process = subprocess.run([sys.executable, "-c", script, str(payload), str(directory), str(result_path), str(width)],
                             cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, timeout=60)
    assert process.returncode == 0, process.stdout + process.stderr
    result = json.loads(result_path.read_text())
    assert result["geometry"]["design_version"] == project["current_version"]
    assert result["geometry"]["exact"]["volume_mm3"] == pytest.approx(width * 38, abs=1e-6)
    restored = cq.importers.importStep(str(directory / "model.step")).val()
    expected = cq.Solid.makeBox(width, 10, 4).cut(cq.Solid.makeBox(width, 2, 1, cq.Vector(0, 0, 3)))
    assert restored.isValid() and len(restored.Solids()) == 1
    assert BRepAlgoAPI_Check(restored.wrapped, False, True).IsValid()
    assert abs(restored.cut(expected).Volume()) < 1e-6 and abs(expected.cut(restored).Volume()) < 1e-6
    fresh = next(r for r in result["geometry"]["sketch_reports"] if r["sketch_id"] == TARGET)
    warm = next(r for r in project["geometry"]["sketch_reports"] if r["sketch_id"] == TARGET)
    assert fresh == warm


def test_root_catalogue_has_real_unique_four_line_edges_and_endpoint_membership(api):
    project = api["project"]
    stage = root_stage(api, project, "initial")
    for role in ("bottom", "right", "top", "left"):
        _, ref = selected_edge(project, role)
        status, edge = topology.resolve(stage, "edge", ref["source_keys"][0])
        assert status == "unique" and edge.geomType() == "LINE"
        for point in ref["derived_points"]:
            status, vertex = topology.resolve(stage, "vertex", point["endpoint_source_key"])
            assert status == "unique" and any(vertex.isSame(v) for v in edge.Vertices())
            assert math.dist(vertex.Center().toTuple(), point["point_mm"]) <= 1e-9


def test_empty_draft_projection_is_read_only_and_saves_a_real_unconsumed_link(api):
    project = api["project"]
    before = snapshot(api, project)
    proposed = proposal(api, project)
    line, link = assert_projection(api, project, proposed, "first-proposal")
    assert proposed["report"]["degrees_of_freedom"] == 0
    assert proposed["report"]["status"] == "fully_constrained"
    assert proposed["report"]["wire_count"] == proposed["report"]["closed_wire_count"] == 0
    assert snapshot(api, project) == before
    project = change(api["client"], api["url"], project, "create_sketch", {"sketch": proposed["sketch"]})
    for index in range(3):
        current = preview_saved(api, project)
        actual, actual_link = assert_projection(api, project, current, f"unconsumed-preview-{index}")
        assert actual["start"] == line["start"] and actual["end"] == line["end"]
        assert actual_link["projection_source"]["source_key"] == link["projection_source"]["source_key"]
    contradictory = copy.deepcopy(current["sketch"])
    contradictory["constraints"].append({"constraint_id": "contradict-projection", "kind": "length",
                                          "entity_ids": [LINE], "value": 40})
    before = snapshot(api, project)
    failed = raw_tool(api, project, "preview_sketch", {"sketch": contradictory})
    assert failed.status_code == 200, failed.text
    assert failed.json()["result"]["report"]["status"] == "contradictory"
    assert failed.json()["result"]["entities"] == []
    assert snapshot(api, project) == before
    assert_rejected(api, project, before, raw_tool(api, project, "update_sketch", {"sketch": contradictory}))
    report = next(r for r in project["geometry"]["sketch_reports"] if r["sketch_id"] == TARGET)
    assert report["degrees_of_freedom"] == 0 and report["status"] == "fully_constrained"
    project = resized(api, project, 24)
    result = preview_saved(api, project)
    actual, _ = assert_projection(api, project, result, "unconsumed-resized")
    assert math.dist(actual["start"], actual["end"]) == pytest.approx(24, abs=1e-9)
    assert next(r for r in project["geometry"]["sketch_reports"] if r["sketch_id"] == TARGET)["degrees_of_freedom"] == 0


def test_projected_model_edge_reference_length_follows_source_and_never_measures_failed_geometry(api):
    project = api["project"]
    proposed = proposal(api, project)
    proposed["sketch"]["constraints"].append({"constraint_id": "model-edge-length", "kind": "length",
        "entity_ids": [LINE], "driving": False, "value": None})
    project = change(api["client"], api["url"], project, "create_sketch", {"sketch": proposed["sketch"]})
    identity = copy.deepcopy(next(c for s in project["sketches"] if s["sketch_id"] == TARGET
                                  for c in s["constraints"] if c["constraint_id"] == LINK)["projection_source"])

    def measure(env, current, width, label):
        before = snapshot(env, current)
        result = preview_saved(env, current)
        assert_projection(env, current, result, label)
        assert snapshot(env, current) == before
        report = next(row for row in current["geometry"]["sketch_reports"] if row["sketch_id"] == TARGET)
        for actual in (result["report"], report):
            assert actual["status"] == "fully_constrained" and actual["degrees_of_freedom"] == 0
            values = {row["constraint_id"]: row["value"] for row in actual["reference_dimensions"]}
            assert values == pytest.approx({"model-edge-length": width}, abs=1e-9)
        source = next(c for c in result["sketch"]["constraints"] if c["constraint_id"] == LINK)["projection_source"]
        assert source["source_key"] == identity["source_key"] and source["endpoint_source_keys"] == identity["endpoint_source_keys"]
        stage = root_stage(env, current, label + "-measurement")
        status, native = topology.resolve(stage, "edge", source["source_key"])
        assert status == "unique" and native.Length() == pytest.approx(width, abs=1e-9)
        store = env["client"].app.state.service.store
        path = store.artifact_dir(current["id"], current["current_version"]) / "model.step"
        step = cq.importers.importStep(str(path)).val()
        assert step.isValid() and len(step.Solids()) == 1 and step.Volume() == pytest.approx(width * 40, abs=1e-8)
        _, reference = selected_edge(current)
        fingerprint = hashlib.sha256(cad._edge_topology_signature(native)[0].encode()).hexdigest()
        assert fingerprint == reference["fingerprint"]
        matches = [edge for edge in step.Edges() if hashlib.sha256(cad._edge_topology_signature(edge)[0].encode()).hexdigest() == fingerprint]
        assert len(matches) == 1 and matches[0].Length() == pytest.approx(width, abs=1e-9)
        write_json(env["directory"] / (label + "-measurement.json"), {
            "design_version": current["current_version"], "source": source,
            "reference_dimensions": report["reference_dimensions"], "native_length_mm": native.Length(),
            "STEP_length_mm": matches[0].Length(), "STEP_sha256": hashlib.sha256(path.read_bytes()).hexdigest()})

    old = snapshot(api, project)
    for width in (20, 24):
        if width != 20:
            project = resized(api, project, width)
        measure(api, project, width, f"reference-length-{width}")
    for version, value in old["history"].items():
        assert api["client"].app.state.service.store.load_raw(project["id"], version) == value
    current = snapshot(api, project)
    sketch = copy.deepcopy(next(s for s in project["sketches"] if s["sketch_id"] == TARGET))
    sketch["constraints"].append({"constraint_id": "contradiction", "kind": "length", "entity_ids": [LINE], "value": 30})
    rejected = raw_tool(api, project, "preview_sketch", {"sketch": sketch})
    assert rejected.status_code == 200, rejected.text
    failed = rejected.json()["result"]
    assert failed["report"]["status"] == "contradictory"
    assert failed["entities"] == [] and failed["report"]["reference_dimensions"] == []
    assert snapshot(api, project) == current
    assert_rejected(api, project, current, raw_tool(api, project, "update_sketch", {"sketch": sketch}))
    replaced = root_profile(24)
    for entity in replaced["entities"]:
        if entity["entity_id"] == "bottom":
            entity["entity_id"] = "replacement-bottom"
    for constraint in replaced["constraints"]:
        constraint["entity_ids"] = ["replacement-bottom" if key == "bottom" else key for key in constraint["entity_ids"]]
    assert_rejected(api, project, current, raw_tool(api, project, "update_sketch", {"sketch": replaced}))
    exported = api["client"].get(api["url"] + f"/export/json?version={project['current_version']}")
    assert exported.status_code == 200, exported.text
    response = api["client"].post("/api/v1/projects/imports/json", json=exported.json())
    assert response.status_code == 200, response.text
    imported = response.json()
    imported_env = {**api, "url": f"/api/v1/projects/{imported['id']}"}
    measure(imported_env, imported, 24, "reference-length-json")
    imported = resized(imported_env, imported, 26)
    measure(imported_env, imported, 26, "reference-length-json-resized")


def test_projected_strip_cut_follows_root_stage_through_cache_history_cas_and_json(api):
    project = save_strip(api, api["project"])
    first_version = project["current_version"]
    original = snapshot(api, project)
    identity = next(c for s in project["sketches"] if s["sketch_id"] == TARGET for c in s["constraints"]
                    if c["kind"] == "model_projection")["projection_source"]
    assert not any(identity["source_key"] in r["source_keys"] for part in project["geometry"]["parts"]
                   for r in part["topology_refs"] if r["kind"] == "edge")
    for index, width in enumerate((20, 24, 22, 20, 24)):
        if index:
            project = resized(api, project, width)
        result = preview_saved(api, project)
        line, link = assert_projection(api, project, result, f"linked-{index}")
        assert link["projection_source"]["source_key"] == identity["source_key"]
        assert link["projection_source"]["endpoint_source_keys"] == identity["endpoint_source_keys"]
        assert link["projection_source"]["source_feature_created_at"] == identity["source_feature_created_at"]
        assert link["projection_source"] == identity
        assert math.dist(line["start"], line["end"]) == pytest.approx(width, abs=1e-9)
        assert result["report"]["degrees_of_freedom"] == 0
        assert result["report"]["closed_wire_count"] == result["report"]["wire_count"] == 1
        assert_material(api, project, width, f"linked-{index}")
    assert_fresh_process(api, project, 24)
    current = snapshot(api, project)
    stale = raw_tool(api, project, "update_sketch", {"sketch": root_profile(26)}, expected_version=first_version)
    assert_rejected(api, project, current, stale, 409)
    for version, old in original["history"].items():
        assert api["client"].app.state.service.store.load_raw(project["id"], version) == old
        directory = api["client"].app.state.service.store.artifact_dir(project["id"], version)
        assert {str(p.relative_to(directory)): p.read_bytes() for p in directory.rglob("*") if p.is_file()} == original["files"][version]
    exported = api["client"].get(api["url"] + f"/export/json?version={project['current_version']}")
    assert exported.status_code == 200, exported.text
    imported = api["client"].post("/api/v1/projects/imports/json", json=exported.json())
    assert imported.status_code == 200, imported.text
    reopened = imported.json()
    assert reopened["id"] != project["id"] and reopened["current_version"] == 1
    reopened_env = {**api, "url": f"/api/v1/projects/{reopened['id']}"}
    previewed = preview_saved(reopened_env, reopened)
    _, imported_link = assert_projection(reopened_env, reopened, previewed, "json-reopened")
    assert imported_link["projection_source"]["source_key"] == identity["source_key"]
    assert imported_link["projection_source"]["endpoint_source_keys"] == identity["endpoint_source_keys"]
    assert imported_link["projection_source"]["source_feature_created_at"] == identity["source_feature_created_at"]
    assert imported_link["projection_source"]["topology_origin"] == {
        "project_id": project["id"], "design_version": project["current_version"]}
    assert_material(reopened_env, reopened, 24, "json-reopened")


def test_normal_preview_and_save_still_reject_empty_sketches(api):
    project = api["project"]
    before = snapshot(api, project)
    for tool in ("preview_sketch", "create_sketch"):
        assert_rejected(api, project, before, raw_tool(api, project, tool, {"sketch": empty_target()}))


def test_new_projection_rejects_a_current_unique_modified_partial_root_edge(api):
    project = save_strip(api, api["project"])
    stage = root_stage(api, project, "partial-selection")
    directory = api["client"].app.state.service.store.artifact_dir(project["id"], project["current_version"])
    candidates = []
    for part in project["geometry"]["parts"]:
        actual = api["live_parts"][str(directory)][part["part_id"]]
        for ref in part["topology_refs"]:
            if ref["kind"] != "edge" or ref["geometry_type"] != "LINE" or ref["source_status"] != "unique":
                continue
            status, root_edge = topology.resolve(stage, "edge", ref["source_keys"][0])
            current_status, current_edge = topology.resolve(actual, "edge", ref["source_keys"][0])
            if (status == current_status == "unique" and not current_edge.isSame(root_edge)
                    and abs(current_edge.Length() - root_edge.Length()) > 1e-9):
                candidates.append((part, ref, root_edge.Length(), current_edge.Length()))
    assert candidates, "The real notch must shorten a retained root boundary before this rejection is exercised"
    part, ref, root_length, current_length = candidates[0]
    draft = empty_target()
    draft["sketch_id"] = "partial-root-draft"
    before = snapshot(api, project)
    response = raw_tool(api, project, "preview_sketch", {"sketch": draft, "projection": {
        "source_feature_id": ROOT, "part_id": part["part_id"], "reference_id": ref["reference_id"],
        "fingerprint": ref["fingerprint"], "design_version": project["current_version"],
        "entity_id": LINE, "constraint_id": LINK}})
    assert_rejected(api, project, before, response)
    write_json(api["directory"] / "partial-selection-rejection.json", {
        "reference": ref, "root_length_mm": root_length, "current_partial_length_mm": current_length,
        "response": response.json()})


@pytest.mark.parametrize("mutation", ["unlink", "coordinate", "source-key", "endpoint-key", "root-created-at", "duplicate-link"])
def test_link_geometry_and_source_identity_cannot_be_changed_through_api(api, mutation):
    project = save_strip(api, api["project"])
    sketch = copy.deepcopy(next(s for s in project["sketches"] if s["sketch_id"] == TARGET))
    link = next(c for c in sketch["constraints"] if c["kind"] == "model_projection")
    if mutation == "unlink":
        sketch["constraints"].remove(link)
    elif mutation == "coordinate":
        next(e for e in sketch["entities"] if e["entity_id"] == LINE)["start"][0] += 0.1
    elif mutation == "source-key":
        link["projection_source"]["source_key"] = "topo_" + "0" * 64
    elif mutation == "endpoint-key":
        link["projection_source"]["endpoint_source_keys"][0] = "topo_" + "0" * 64
    elif mutation == "root-created-at":
        link["projection_source"]["source_feature_created_at"] = "2020-01-01T00:00:00+00:00"
    else:
        duplicate = copy.deepcopy(link)
        duplicate["constraint_id"] = "duplicate-projection"
        sketch["constraints"].append(duplicate)
    before = snapshot(api, project)
    assert_rejected(api, project, before, raw_tool(api, project, "update_sketch", {"sketch": sketch}))


@pytest.mark.parametrize("mutation", ["source-author", "source-feature-identity", "producer-consumes-target", "missing-consumer-dependency"])
def test_source_stage_author_or_dependency_loss_preserves_current_history_and_step(api, mutation):
    project = save_strip(api, api["project"])
    if mutation == "source-author":
        sketch = copy.deepcopy(next(s for s in project["sketches"] if s["sketch_id"] == PROFILE))
        for entity in sketch["entities"]:
            if entity["entity_id"] == "bottom":
                entity["entity_id"] = "replacement-bottom"
        for constraint in sketch["constraints"]:
            constraint["entity_ids"] = ["replacement-bottom" if e == "bottom" else e for e in constraint["entity_ids"]]
        tool, arguments = "update_sketch", {"sketch": sketch}
    elif mutation == "producer-consumes-target":
        feature = copy.deepcopy(next(f for f in project["features"] if f["feature_id"] == ROOT))
        feature["parameters"]["sketch_id"] = TARGET
        tool, arguments = "update_feature_parameters", {"feature_id": ROOT, "parameters": feature["parameters"]}
    else:
        exported = api["client"].get(api["url"] + f"/export/json?version={project['current_version']}")
        assert exported.status_code == 200, exported.text
        document = exported.json()
        feature = next(f for f in document["project"]["features"] if f["feature_id"] ==
                       (ROOT if mutation == "source-feature-identity" else "strip-cut"))
        if mutation == "source-feature-identity":
            feature["created_at"] = "2020-01-01T00:00:00+00:00"
        else:
            feature["depends_on"] = []
        before = snapshot(api, project)
        response = api["client"].post("/api/v1/projects/imports/json", json=document)
        assert_rejected(api, project, before, response)
        return
    before = snapshot(api, project)
    assert_rejected(api, project, before, raw_tool(api, project, tool, arguments))


@pytest.mark.parametrize("field,value", [("fingerprint", "0" * 64), ("reference_id", "brep_" + "0" * 64),
                                        ("design_version", 1), ("source_feature_id", "missing-root")])
def test_projection_creation_rejects_stale_or_forged_current_selection(api, field, value):
    project = api["project"]
    proposal(api, project)
    part, reference = selected_edge(project)
    selection = {"source_feature_id": ROOT, "part_id": part["part_id"], "reference_id": reference["reference_id"],
                 "fingerprint": reference["fingerprint"], "design_version": project["current_version"],
                 "entity_id": LINE, "constraint_id": LINK}
    selection[field] = value
    before = snapshot(api, project)
    response = raw_tool(api, project, "preview_sketch", {"sketch": empty_target(), "projection": selection})
    assert_rejected(api, project, before, response, 409 if field == "design_version" else 422)
    if field == "design_version":
        assert response.json()["detail"]["code"] == "stale_brep_reference"


@pytest.mark.parametrize("changed", ["producer", "profile", "datum"])
@pytest.mark.parametrize("source_first", [False, True])
def test_new_projection_and_same_batch_source_or_frame_edits_reject_stale_catalogue(api, changed, source_first):
    project = api["project"]
    proposed = proposal(api, project)
    new_link = {"tool": "create_sketch", "arguments": {"sketch": proposed["sketch"]}}
    if changed == "producer":
        modification = {"tool": "update_feature_parameters", "arguments": {
            "feature_id": ROOT, "parameters": {"length": 5}}}
    elif changed == "profile":
        sketch = copy.deepcopy(next(s for s in project["sketches"] if s["sketch_id"] == PROFILE))
        next(c for c in sketch["constraints"] if c["constraint_id"] == "root-width")["value"] = 24
        modification = {"tool": "update_sketch", "arguments": {"sketch": sketch}}
    else:
        datum = copy.deepcopy(next(d for p in project["part_definitions"] if p["definition_id"] == ROOT
                                   for d in p["datums"] if d["datum_id"] == DATUM))
        datum["pose"]["translation_mm"][1] += 1
        modification = {"tool": "update_datum", "arguments": {"definition_id": ROOT, "datum": datum}}
    before = snapshot(api, project)
    response = raw_tool(api, project, "apply_design_changes", {
        "idempotency_key": f"projection-stale-{changed}-{source_first}",
        "changes": [modification, new_link] if source_first else [new_link, modification]})
    assert_rejected(api, project, before, response, 409)


@pytest.mark.parametrize("late_change", ["version", "permission"])
def test_linked_preview_rejects_late_version_or_permission_change_after_real_worker(api, monkeypatch, late_change):
    project = api["project"]
    proposed = proposal(api, project)
    project = change(api["client"], api["url"], project, "create_sketch", {"sketch": proposed["sketch"]})
    sketch = next(s for s in project["sketches"] if s["sketch_id"] == TARGET)
    headers = {}
    if late_change == "permission":
        password = "ProjectionTestPassword42!"
        created = api["client"].post("/api/v1/admin/users", json={"username": "projection-editor", "password": password})
        assert created.status_code == 200 and created.json()["is_admin"] is False, created.text
        added = api["client"].put(api["url"] + "/members", json={"username": "projection-editor", "role": "editor"})
        assert added.status_code == 200, added.text
        authenticated = api["client"].post("/api/v1/auth/login", json={"username": "projection-editor", "password": password})
        assert authenticated.status_code == 200, authenticated.text
        headers["X-Session-Token"] = authenticated.json()["token"]
    service = api["client"].app.state.service
    actual_preview = service._solve_sketch_preview
    first, after_change, observed = [True], [], []

    def change_context():
        if late_change == "version":
            updated = resized(api, project, 24)
            assert updated["current_version"] == project["current_version"] + 1
        else:
            removed = api["client"].delete(api["url"] + "/members/projection-editor")
            assert removed.status_code == 200 and removed.json() == {"removed": True}, removed.text
            updated = project
        after_change.append(snapshot(api, updated))

    async def finish_real_preview_then_change_context(*args, **kwargs):
        result = await actual_preview(*args, **kwargs)
        if first[0]:
            first[0] = False
            assert result["source_version"] == project["current_version"]
            assert result["report"]["status"] == "fully_constrained" and result["entities"]
            observed.append(result)
            await asyncio.to_thread(change_context)
        return result

    monkeypatch.setattr(service, "_solve_sketch_preview", finish_real_preview_then_change_context)
    response = api["client"].post(api["url"] + "/tools", headers=headers, json={
        "tool": "preview_sketch", "expected_version": project["current_version"], "arguments": {"sketch": sketch}})
    assert observed and after_change
    assert response.status_code == (409 if late_change == "version" else 403), response.text
    assert response.json()["detail"]["code"] == ("version_conflict" if late_change == "version" else "permission_revoked")
    current = api["client"].get(api["url"]).json()
    assert snapshot(api, current) == after_change[0]
    write_json(api["directory"] / ("late-" + late_change + "-preview.json"), {
        "actual_worker_result": observed[0], "rejected_response": response.json(),
        "current_version_after_accepted_context_change": current["current_version"]})


def assert_independent_physical_frame(env, project, result, label):
    sketch = result["sketch"]
    datum = next(d for p in project["part_definitions"] if p["definition_id"] == ROOT
                 for d in p["datums"] if d["datum_id"] == sketch["datum_id"])
    quaternion = datum["pose"]["rotation_xyzw"]
    norm = math.hypot(*quaternion)
    x, y, z, w = [component / norm for component in quaternion]
    x_dir = [1 - 2 * (y * y + z * z), 2 * (x * y + z * w), 2 * (x * z - y * w)]
    normal = [2 * (x * z + y * w), 2 * (y * z - x * w), 1 - 2 * (x * x + y * y)]
    origin = datum["pose"]["translation_mm"]
    frame = result["report"]["plane_frame"]
    assert sketch["plane"] == "XY" and sketch["origin"] == [0, 0, 0]
    for field, expected in [("origin_mm", origin), ("x_dir", x_dir), ("normal", normal)]:
        assert math.dist(frame[field], expected) <= 1e-9, (field, frame[field], expected)
    physical_plane = cq.Plane(origin=tuple(origin), xDir=tuple(x_dir), normal=tuple(normal))
    line = next(e for e in result["entities"] if e["entity_id"] == LINE)
    world = [physical_plane.toWorldCoords(cq.Vector(*line[field], 0)) for field in ("start", "end")]
    kernel_line = cq.Edge.makeLine(*world)
    link = next(c for c in sketch["constraints"] if c["kind"] == "model_projection")
    stage = root_stage(env, project, label)
    expected_points = []
    for index, key in enumerate(link["projection_source"]["endpoint_source_keys"]):
        status, vertex = topology.resolve(stage, "vertex", key)
        assert status == "unique"
        point = vertex.Center().toTuple()
        distance = sum((point[i] - origin[i]) * normal[i] for i in range(3))
        foot = [point[i] - distance * normal[i] for i in range(3)]
        expected_points.append(foot)
        assert math.dist(world[index].toTuple(), foot) <= 1e-9
        assert min(math.dist(v.Center().toTuple(), foot) for v in kernel_line.Vertices()) <= 1e-9
    assert abs(kernel_line.Length() - math.dist(*expected_points)) <= 1e-9
    write_json(env["directory"] / (label + "-physical-frame.json"), {
        "raw_quaternion": quaternion, "raw_norm": norm, "independent_origin_mm": origin,
        "independent_x_dir": x_dir, "independent_normal": normal,
        "expected_physical_feet_mm": expected_points,
        "actual_kernel_endpoints_mm": [p.toTuple() for p in world], "actual_kernel_length_mm": kernel_line.Length()})


def test_near_unit_quaternion_datum_uses_independent_physical_frame_through_api_and_rebuild(api):
    project = api["project"]
    angle = math.radians(37) / 2
    factor = 1.000000002
    quaternion = [factor * math.sin(angle) * value / math.sqrt(14) for value in (1, 2, 3)]
    quaternion.append(factor * math.cos(angle))
    project = change(api["client"], api["url"], project, "create_datum", {
        "definition_id": ROOT, "datum": {"datum_id": "near-unit-plane", "name": "独立倾斜平面", "kind": "plane",
            "pose": {"translation_mm": [3, -2, 4], "rotation_xyzw": quaternion}}})
    before = snapshot(api, project)
    proposed = proposal(api, project, sketch=empty_target("near-unit-plane"))
    assert_independent_physical_frame(api, project, proposed, "near-unit-proposal")
    assert snapshot(api, project) == before
    project = change(api["client"], api["url"], project, "create_sketch", {"sketch": proposed["sketch"]})
    for width in (20, 24):
        if width == 24:
            project = resized(api, project, width)
        result = preview_saved(api, project)
        assert_independent_physical_frame(api, project, result, f"near-unit-saved-{width}")
