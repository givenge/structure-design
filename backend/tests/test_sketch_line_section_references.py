"""Public four-LINE Section: real HTTP authority and independent native material."""

import copy
import hashlib
import json
import math
import subprocess
import sys
from pathlib import Path

import cadquery as cq
import pytest
from OCP.BRepAlgoAPI import BRepAlgoAPI_Check, BRepAlgoAPI_Section
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.TopoDS import TopoDS_Face
from OCP.gp import gp_Dir, gp_Pln, gp_Pnt

from app import service as service_module, topology
from app.domain import Sketch
from app.sketch_projection import ResolvedProjectionSketch, resolve_drawing_projections
from app.sketch_solver import solve_sketch
from test_sketch_circular_model_projection_references import assert_old_versions, physical_plane
from test_sketch_circular_projection_sources import precise_bbox
from test_sketch_model_projection_references import (
    api as line_api, ROOT, PROFILE, TARGET, DATUM, root_profile,
    raw_tool, snapshot, assert_rejected, root_stage, preview_saved, write_json,
)
from test_topology_references import change


LINK = "four-side-section"
CONSUMER = "section-consumer"


@pytest.fixture
def api(tmp_path, monkeypatch):
    generator = line_api.__wrapped__(tmp_path, monkeypatch)
    env = next(generator)
    env["live_parts"][None] = {}
    env["directory"] = tmp_path / "line-section-evidence"
    env["directory"].mkdir()
    try:
        yield env
    finally:
        next(generator, None)


def line_root(env, z=2, quaternion=None):
    response = env["client"].post("/api/v1/projects", json={"template_id": "blank"})
    assert response.status_code == 200, response.text
    project = response.json()
    env = {**env, "url": f"/api/v1/projects/{project['id']}"}
    project = change(env["client"], env["url"], project, "apply_design_changes", {
        "idempotency_key": "line-section-root", "changes": [
            {"tool": "create_sketch", "arguments": {"sketch": root_profile()}},
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": ROOT, "name": "四线根体", "type": "extrude", "depends_on": [],
                "parameters": {"sketch_id": PROFILE, "length": 4, "reverse": False}}}}]})
    project = change(env["client"], env["url"], project, "create_datum", {"definition_id": ROOT, "datum": {
        "datum_id": DATUM, "name": "截面", "kind": "plane",
        "pose": {"translation_mm": [0, 0, z], "rotation_xyzw": quaternion or [0, 0, 0, 1]}}})
    return env, project


def target():
    return {"sketch_id": TARGET, "name": "四线截面", "plane": "XY", "origin": [0, 0, 0],
            "datum_definition_id": ROOT, "datum_id": DATUM, "entities": [], "constraints": []}


def side_references(project):
    feature = next(row for row in project["features"] if row["feature_id"] == ROOT)
    profile = next(row for row in project["sketches"] if row["sketch_id"] == PROFILE)
    rows = []
    for entity in profile["entities"]:
        key = topology.source_key("prism", ROOT, PROFILE, [feature["created_at"], profile["created_at"]],
                                  "entity", entity["entity_id"], "side")
        matches = [(part, ref) for part in project["geometry"]["parts"] for ref in part["topology_refs"]
                   if ref["kind"] == "face" and key in ref["source_keys"]]
        assert len(matches) == 1, (entity["entity_id"], matches)
        part, ref = matches[0]
        assert ref["geometry_type"] == "PLANE" and ref["source_status"] == "unique" and ref["selectable"]
        assert ref["source_keys"] == [key]
        rows.append((key, "section-" + entity["entity_id"], part, ref))
    assert len(rows) == 4 and len({row[2]["part_id"] for row in rows}) == 1
    return rows


def selection(project, rows=None):
    rows = rows or side_references(project)
    return {"definition_id": ROOT, "source_feature_id": ROOT, "part_id": rows[0][2]["part_id"],
            "design_version": project["current_version"], "constraint_id": LINK,
            "face_references": [{"entity_id": entity_id, "reference_id": ref["reference_id"],
                                 "fingerprint": ref["fingerprint"]} for _, entity_id, _, ref in rows]}


def proposal(env, project, sketch=None, request=None):
    requested = sketch or target()
    arguments = {"sketch": requested, "section": request or selection(project)}
    response = raw_tool(env, project, "preview_sketch", arguments)
    write_json(env["directory"] / "proposal-http.json", {"arguments": arguments, "status": response.status_code,
                                                         "response": response.json()})
    assert response.status_code == 200, response.text
    result = response.json()["result"]
    assert result["source_version"] == project["current_version"]
    assert result["sketch"]["entities"] == result["entities"]
    assert len(result["entities"]) == len(requested["entities"]) + 4
    assert len(result["sketch"]["constraints"]) == len(requested["constraints"]) + 1
    assert result["report"]["status"] == "fully_constrained" and result["report"]["degrees_of_freedom"] == 0
    assert result["report"]["constraint_count"] == len(result["sketch"]["constraints"])
    link = next(row for row in result["sketch"]["constraints"] if row["constraint_id"] == LINK)
    assert link["kind"] == "model_section" and link["driving"] is True
    assert all(link[field] is None for field in ("value", "positions", "pattern"))
    assert "projection_source" not in link
    assert set(link["section_source"]) == {"definition_id", "part_id", "source_feature_id", "source_feature_created_at",
                                           "components", "endpoints", "design_version", "topology_origin"}
    return result


def assert_loop(env, project, result, label):
    sketch = result["sketch"]
    link = next(row for row in sketch["constraints"] if row["constraint_id"] == LINK)
    source = link["section_source"]
    components, endpoints = source["components"], source["endpoints"]
    assert len(components) == len(endpoints) == len(link["entity_ids"]) == 4
    assert components == sorted(components, key=lambda row: row["source_face_key"])
    assert endpoints == sorted(endpoints, key=lambda row: row["endpoint_source_key"])
    assert link["entity_ids"] == [row["entity_id"] for row in components]
    stage = root_stage(env, project, label)
    plane = physical_plane(project, result)
    operation = BRepAlgoAPI_Section(stage.wrapped,
        gp_Pln(gp_Pnt(*plane.origin.toTuple()), gp_Dir(*plane.zDir.toTuple())), False)
    operation.Build()
    assert operation.IsDone()
    actual = cq.Shape.cast(operation.Shape())
    assert len(actual.Edges()) == len(actual.Vertices()) == 4 and not actual.Faces() and not actual.Solids()
    entities = {row["entity_id"]: row for row in result["entities"]}
    endpoint_points, endpoint_vertices, checks = {}, {}, []

    def new_key(member_type, parent):
        return topology.source_key("section", LINK, "line_loop", source["definition_id"], source["source_feature_id"],
            source["source_feature_created_at"], "effective_sketch_plane", sketch["datum_definition_id"],
            sketch["datum_id"], sketch["sketch_id"], sketch["created_at"], member_type, parent)

    for endpoint in endpoints:
        key = endpoint["endpoint_source_key"]
        parent_key = endpoint["source_axial_edge_key"]
        assert key == new_key("vertex", parent_key)
        status, axis = topology.resolve(stage, "edge", parent_key)
        assert status == "unique" and axis.geomType() == "LINE"
        generated = [cq.Shape.cast(shape) for shape in topology._history_shapes(operation.Generated(axis.wrapped))]
        vertices = [shape for shape in generated if shape.ShapeType() == "Vertex"
                    and any(shape.isSame(vertex) for vertex in actual.Vertices())]
        assert len(vertices) == 1
        vertex = vertices[0]
        endpoint_vertices[key] = vertex
        point = vertex.Center()
        local = plane.toLocalCoords(point)
        assert abs(local.z) <= 1e-9
        endpoint_points[key] = [local.x, local.y]
        assert sum(key in row["endpoint_source_keys"] for row in components) == 2
        assert topology.resolve(stage, "vertex", key) == ("missing", None)
    for component in components:
        entity = entities[component["entity_id"]]
        assert entity["type"] == "line" and entity["construction"] is True
        assert component["component_source_key"] == new_key("edge", component["source_face_key"])
        status, face = topology.resolve(stage, "face", component["source_face_key"])
        assert status == "unique" and face.geomType() == "PLANE"
        generated = [cq.Shape.cast(shape) for shape in topology._history_shapes(operation.Generated(face.wrapped))]
        edges = [shape for shape in generated if shape.ShapeType() == "Edge"
                 and any(shape.isSame(edge) for edge in actual.Edges())]
        assert len(edges) == 1
        ancestor = TopoDS_Face()
        assert operation.HasAncestorFaceOn1(edges[0].wrapped, ancestor) and ancestor.IsSame(face.wrapped)
        assert component["endpoint_source_keys"] == sorted(component["endpoint_source_keys"])
        for field, key in zip(("start", "end"), component["endpoint_source_keys"]):
            assert any(endpoint_vertices[key].isSame(vertex) for vertex in edges[0].Vertices())
            error = math.dist(entity[field], endpoint_points[key])
            assert error <= 1e-9
            checks.append({"entity_id": entity["entity_id"], "field": field, "parent_face": component["source_face_key"],
                           "endpoint_source_key": key, "returned_uv_mm": entity[field], "actual_uv_mm": endpoint_points[key],
                           "error_mm": error})
        assert topology.resolve(stage, "edge", component["component_source_key"]) == ("missing", None)
    write_json(env["directory"] / f"{label}-section.json", {"version": project["current_version"], "source": source,
        "sketch_creator": sketch["created_at"], "checks": checks, "report": result["report"]})
    return source


def consumer(result):
    sketch = copy.deepcopy(result["sketch"])
    for component in sketch["constraints"][0]["section_source"]["components"]:
        source_id = component["entity_id"]
        entity = next(row for row in sketch["entities"] if row["entity_id"] == source_id)
        entity_id = "consumer-" + source_id
        sketch["entities"].append({**entity, "entity_id": entity_id, "start": entity["end"],
                                   "end": entity["start"], "construction": False})
        sketch["constraints"].extend({"constraint_id": f"{entity_id}-{field}", "kind": "coincident", "entity_ids": pair}
            for field, pair in (("start", [source_id, entity_id]), ("end", [entity_id, source_id])))
    return sketch


def save_consumer(env, project, result):
    return change(env["client"], env["url"], project, "apply_design_changes", {
        "idempotency_key": "four-line-section-consumer", "changes": [
            {"tool": "create_sketch", "arguments": {"sketch": consumer(result)}},
            {"tool": "create_feature", "arguments": {"feature": {"feature_id": CONSUMER,
                "name": "截面加料", "type": "extrude", "depends_on": [ROOT],
                "parameters": {"sketch_id": TARGET, "length": 6, "reverse": False}}}}]})


def material_rows(actuals, width, height):
    expected = cq.Workplane("XY").box(width, 10, height, centered=(False, False, False)).val()
    rows = []
    for label, actual in actuals:
        assert actual.isValid() and BRepCheck_Analyzer(actual.wrapped).IsValid()
        assert BRepAlgoAPI_Check(actual.wrapped, False, True).IsValid() and len(actual.Solids()) == 1
        differences = [actual.cut(expected).Volume(), expected.cut(actual).Volume()]
        volume_error = abs(actual.Volume() - expected.Volume())
        bbox_errors = [abs(a - b) for a, b in zip(precise_bbox(actual), precise_bbox(expected))]
        assert max(differences) <= 1e-8 and volume_error <= 1e-8 and max(bbox_errors) <= 1e-9
        rows.append({"kind": label, "volume_mm3": actual.Volume(), "independent_volume_error_mm3": volume_error,
                     "bidirectional_material_difference_mm3": differences, "bbox_errors_mm": bbox_errors})
    return rows


def assert_material(env, project, width, height, label):
    directory = env["client"].app.state.service.store.artifact_dir(project["id"], project["current_version"])
    response = env["client"].get(env["url"] + f"/export/step?version={project['current_version']}")
    assert response.status_code == 200 and response.content == (directory / "model.step").read_bytes()
    step = env["directory"] / f"{label}-downloaded.step"
    step.write_bytes(response.content)
    rows = material_rows((("memory", env["memory"][str(directory)]),
                          ("downloaded_STEP", cq.importers.importStep(str(step)).val())), width, height)
    assert project["geometry"]["design_version"] == project["current_version"]
    write_json(env["directory"] / f"{label}-material.json", {"width_mm": width, "depth_mm": 10, "height_mm": height,
        "version": project["current_version"], "STEP_sha256": hashlib.sha256(response.content).hexdigest(), "results": rows})


def assert_fresh(env, project, width, height, label):
    payload, output = [env["directory"] / f"{label}-fresh-{suffix}.json" for suffix in ("project", "result")]
    directory = env["directory"] / f"{label}-fresh-cad"
    write_json(payload, project)
    code = '''
import json,sys
from pathlib import Path
sys.path.insert(0,str(Path.cwd()/"tests"))
from app import cad
from test_sketch_line_section_references import material_rows
import cadquery as cq
project=json.loads(Path(sys.argv[1]).read_text());memory=[];original=cad._export
def capture(shape,*args,**kwargs):
    memory.append(shape)
    return original(shape,*args,**kwargs)
cad._export=capture
result=cad.build_geometry(project,Path(sys.argv[2]))
assert result["status"]=="success",result["diagnostics"]
step=cq.importers.importStep(str(Path(sys.argv[2])/"model.step")).val()
rows=material_rows((("fresh_memory",memory[-1]),("fresh_STEP",step)),float(sys.argv[4]),float(sys.argv[5]))
Path(sys.argv[3]).write_text(json.dumps({"geometry":result,"results":rows}))
'''
    command = [sys.executable, "-c", code, str(payload), str(directory), str(output), str(width), str(height)]
    completed = subprocess.run(command, cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, timeout=60)
    (env["directory"] / f"{label}-fresh.stdout.txt").write_text(completed.stdout + completed.stderr)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    result = json.loads(output.read_text())
    assert result["geometry"]["design_version"] == project["current_version"]
    assert result["geometry"]["sketch_reports"] == project["geometry"]["sketch_reports"]
    write_json(env["directory"] / f"{label}-fresh-material.json", {"command": command, "results": result["results"],
        "STEP_sha256": hashlib.sha256((directory / "model.step").read_bytes()).hexdigest()})


def receipt(env, label, response, **data):
    write_json(env["directory"] / f"{label}-rejection.json", {"status": response.status_code,
                                                            "response": response.json(), **data})


def assert_drawing(env, project, label, pdf=False):
    before = snapshot(env, project)
    prepared = resolve_drawing_projections(project)
    sketch = next(row for row in prepared["sketches"] if row["sketch_id"] == TARGET)
    stored = next(row for row in project["sketches"] if row["sketch_id"] == TARGET)
    assert isinstance(sketch, ResolvedProjectionSketch)
    assert sketch["entities"] == stored["entities"] and sketch["constraints"] == stored["constraints"]
    source_ids = set(stored["constraints"][0]["entity_ids"])
    assert sketch.projection_entity_ids == source_ids and len(source_ids) == 4
    report, wires, edges = solve_sketch(sketch, return_entity_edges=True)
    same_version = next(row for row in project["geometry"]["sketch_reports"] if row["sketch_id"] == TARGET)
    assert report["status"] == same_version["status"] == "fully_constrained"
    assert report["degrees_of_freedom"] == same_version["degrees_of_freedom"] == 0
    assert report["wire_count"] == same_version["wire_count"] == len(wires) == 1
    assert report["closed_wire_count"] == same_version["closed_wire_count"] == 1
    assert sketch.plane_frame == same_version["plane_frame"] and source_ids <= set(edges)
    record = {"version": project["current_version"], "source_ids": sorted(source_ids), "report": report,
              "plane_frame": sketch.plane_frame}
    if pdf:
        response = env["client"].get(env["url"] + f"/export/pdf?version={project['current_version']}")
        assert response.status_code == 200 and response.content.startswith(b"%PDF"), response.text
        digest = hashlib.sha256(response.content).hexdigest()
        assert response.headers["X-Drawing-Content-SHA256"] == digest
        (env["directory"] / f"{label}-downloaded.pdf").write_bytes(response.content)
        record.update(PDF_sha256=digest, PDF_bytes=len(response.content))
    assert snapshot(env, project) == before
    write_json(env["directory"] / f"{label}-drawing.json", record)


def test_four_line_empty_draft_canonicalizes_reordered_faces_and_adopts_all_members(api):
    env, project = line_root(api)
    before = snapshot(env, project)
    draft = target()
    draft.update(created_at="2020-01-01T00:00:00Z", modified_at="2020-01-01T00:00:00Z")
    request = selection(project, list(reversed(side_references(project))))
    result = proposal(env, project, draft, request)
    assert result["sketch"]["created_at"] != draft["created_at"]
    source = assert_loop(env, project, result, "empty-draft")
    expected = sorted(side_references(project), key=lambda row: row[0])
    assert [(row["source_face_key"], row["entity_id"], row["reference_id"], row["fingerprint"]) for row in source["components"]] == [
        (key, entity_id, ref["reference_id"], ref["fingerprint"]) for key, entity_id, _, ref in expected]
    assert result["report"]["wire_count"] == result["report"]["closed_wire_count"] == 0
    raw, wires, edges = solve_sketch(Sketch.model_validate(result["sketch"]), return_entity_edges=True)
    assert raw["status"] == "invalid_geometry" and wires == [] and edges == {}
    assert snapshot(env, project) == before
    repeated = raw_tool(env, project, "preview_sketch", {"sketch": result["sketch"]})
    assert repeated.status_code == 200, repeated.text
    assert repeated.json()["result"]["sketch"] == result["sketch"]
    project = change(env["client"], env["url"], project, "create_sketch", {"sketch": result["sketch"]})
    saved = next(row for row in project["sketches"] if row["sketch_id"] == TARGET)
    assert saved["created_at"] == result["sketch"]["created_at"] and saved["entities"] == result["entities"]
    current = preview_saved(env, project)
    assert assert_loop(env, project, current, "adopted") == source
    assert_material(env, project, 20, 4, "adopted-root")


def test_four_line_ordinary_consumer_follows_root_plane_cas_history_json_and_fresh(api):
    env, project = line_root(api)
    proposed = proposal(env, project)
    identity = assert_loop(env, project, proposed, "consumer-proposal")
    project = save_consumer(env, project, proposed)
    initial_version = project["current_version"]
    old = snapshot(env, project)
    stages = [(20, 4, 2), (24, 4, 2), (24, 5, 2), (24, 5, 3), (20, 5, 3)]
    for index, (width, height, z) in enumerate(stages):
        if index in (1, 4):
            root = copy.deepcopy(next(row for row in project["sketches"] if row["sketch_id"] == PROFILE))
            next(row for row in root["constraints"] if row["constraint_id"] == "root-width")["value"] = width
            project = change(env["client"], env["url"], project, "update_sketch", {"sketch": root})
        elif index == 2:
            project = change(env["client"], env["url"], project, "update_feature_parameters", {"feature_id": ROOT, "parameters": {"length": height}})
        elif index == 3:
            datum = copy.deepcopy(project["part_definitions"][0]["datums"][0])
            datum["pose"]["translation_mm"][2] = z
            project = change(env["client"], env["url"], project, "update_datum", {"definition_id": ROOT, "datum": datum})
        result = preview_saved(env, project)
        assert assert_loop(env, project, result, f"consumer-{index}") == identity
        assert result["report"]["wire_count"] == result["report"]["closed_wire_count"] == 1
        assert result["report"]["degrees_of_freedom"] == 0
        assert_material(env, project, width, max(height, z + 6), f"consumer-{index}")
        assert_drawing(env, project, f"consumer-{index}", pdf=index in (0, 4))
        assert_old_versions(env, project, old)
    stage = root_stage(env, project, "consumed-root")
    directory = env["client"].app.state.service.store.artifact_dir(project["id"], project["current_version"])
    final = env["live_parts"][str(directory)][identity["part_id"]]
    carriers = []
    for component in identity["components"]:
        status, parent = topology.resolve(stage, "face", component["source_face_key"])
        current_status, current = topology.resolve(final, "face", component["source_face_key"])
        assert status == "unique"
        assert current_status != "unique" or not current.isSame(parent)
        carriers.append({"source_face_key": component["source_face_key"], "final_status": current_status,
                         "same_as_root": current.isSame(parent) if current is not None else False})
    write_json(env["directory"] / "consumer-final-side-recovery.json", carriers)
    assert_fresh(env, project, 20, 9, "consumer")
    before = snapshot(env, project)
    stale = raw_tool(env, project, "update_sketch", {"sketch": root_profile(26)}, expected_version=initial_version)
    assert_rejected(env, project, before, stale, 409)
    receipt(env, "cas", stale)
    exported = env["client"].get(env["url"] + f"/export/json?version={project['current_version']}")
    assert exported.status_code == 200
    document = exported.json()
    write_json(env["directory"] / "consumer-export.json", document)
    response = env["client"].post("/api/v1/projects/imports/json", json=document)
    assert response.status_code == 200, response.text
    imported = response.json()
    imported_env = {**env, "url": f"/api/v1/projects/{imported['id']}"}
    result = preview_saved(imported_env, imported)
    assert assert_loop(imported_env, imported, result, "json-import") == {
        **identity, "topology_origin": {"project_id": project["id"], "design_version": project["current_version"]}}
    assert result["sketch"]["created_at"] == proposed["sketch"]["created_at"]
    assert_material(imported_env, imported, 20, 9, "json-import")
    assert_drawing(imported_env, imported, "json-import", pdf=True)
    assert_fresh(imported_env, imported, 20, 9, "json-import")
    assert_old_versions(env, project, old)


@pytest.mark.parametrize("index", range(4))
def test_all_four_section_members_reject_adoption_coordinate_edits(api, index):
    env, project = line_root(api)
    sketch = proposal(env, project)["sketch"]
    sketch["entities"][index]["end"][0] += .1
    before = snapshot(env, project)
    response = raw_tool(env, project, "create_sketch", {"sketch": sketch})
    assert_rejected(env, project, before, response)
    receipt(env, "adoption", response, member_index=index)


@pytest.mark.parametrize("mutation", ["coordinate-last", "source-face", "component", "axial-parent", "endpoint",
    "source-creator", "unlink", "partial-keep-link", "partial-remove-link", "membership", "duplicate"])
def test_saved_four_line_source_and_group_membership_reject_edits_atomically(api, mutation):
    env, project = line_root(api)
    proposed = proposal(env, project)
    project = change(env["client"], env["url"], project, "create_sketch", {"sketch": proposed["sketch"]})
    sketch = copy.deepcopy(next(row for row in project["sketches"] if row["sketch_id"] == TARGET))
    link = sketch["constraints"][0]
    source = link["section_source"]
    if mutation == "coordinate-last":
        next(row for row in sketch["entities"] if row["entity_id"] == link["entity_ids"][-1])["start"][1] += .1
    elif mutation in ("source-face", "component", "endpoint"):
        field = {"source-face": "source_face_key", "component": "component_source_key", "endpoint": "endpoint_source_keys"}[mutation]
        source["components"][-1][field] = ["topo_" + "0" * 64, "topo_" + "1" * 64] if mutation == "endpoint" else "topo_" + "0" * 64
    elif mutation == "axial-parent":
        source["endpoints"][-1]["source_axial_edge_key"] = "topo_" + "0" * 64
    elif mutation == "source-creator":
        source["source_feature_created_at"] = "2020-01-01T00:00:00Z"
    elif mutation == "unlink":
        sketch["constraints"] = []
    elif mutation.startswith("partial"):
        sketch["entities"] = [row for row in sketch["entities"] if row["entity_id"] != link["entity_ids"][0]]
        if mutation == "partial-remove-link":
            sketch["constraints"] = []
    elif mutation == "membership":
        old_id, new_id = link["entity_ids"][-1], "replacement-line"
        next(row for row in sketch["entities"] if row["entity_id"] == old_id)["entity_id"] = new_id
        link["entity_ids"][-1] = source["components"][-1]["entity_id"] = new_id
    else:
        duplicate = copy.deepcopy(link)
        duplicate["constraint_id"] = "duplicate-section"
        sketch["constraints"].append(duplicate)
    before = snapshot(env, project)
    response = raw_tool(env, project, "update_sketch", {"sketch": sketch})
    assert_rejected(env, project, before, response)
    receipt(env, "saved-group", response, mutation=mutation)


def test_whole_section_group_deletion_keeps_independent_geometry_and_old_step(api):
    env, project = line_root(api)
    proposed = proposal(env, project)
    sketch = proposed["sketch"]
    sketch["entities"].append({"entity_id": "independent-circle", "type": "circle", "center": [3, 4], "radius": 1, "construction": True})
    sketch["constraints"].append({"constraint_id": "independent-fixed", "kind": "fixed", "entity_ids": ["independent-circle"]})
    project = change(env["client"], env["url"], project, "create_sketch", {"sketch": sketch})
    old = snapshot(env, project)
    sketch = copy.deepcopy(next(row for row in project["sketches"] if row["sketch_id"] == TARGET))
    group_ids = set(sketch["constraints"][0]["entity_ids"])
    sketch["entities"] = [row for row in sketch["entities"] if row["entity_id"] not in group_ids]
    sketch["constraints"] = [row for row in sketch["constraints"] if row["constraint_id"] != LINK]
    project = change(env["client"], env["url"], project, "update_sketch", {"sketch": sketch})
    saved = next(row for row in project["sketches"] if row["sketch_id"] == TARGET)
    assert [row["entity_id"] for row in saved["entities"]] == ["independent-circle"]
    assert [row["constraint_id"] for row in saved["constraints"]] == ["independent-fixed"]
    assert_material(env, project, 20, 4, "deleted-group-root")
    assert_old_versions(env, project, old)
    write_json(env["directory"] / "whole-group-deletion.json", {"removed_ids": sorted(group_ids), "remaining_sketch": saved})


@pytest.mark.parametrize("mutation", ["stale", "fingerprint", "duplicate-face", "cap", "missing-face", "extra-operation"])
def test_new_group_requires_four_current_native_side_faces(api, mutation):
    env, project = line_root(api)
    request = selection(project)
    if mutation == "stale":
        request["design_version"] -= 1
    elif mutation == "fingerprint":
        request["face_references"][-1]["fingerprint"] = "0" * 64
    elif mutation == "duplicate-face":
        request["face_references"][-1].update({key: request["face_references"][0][key] for key in ("reference_id", "fingerprint")})
    elif mutation == "missing-face":
        request["face_references"].pop()
    elif mutation == "extra-operation":
        request["operation_id"] = "redundant-operation"
    else:
        selected_keys = {row[0] for row in side_references(project)}
        cap = next(ref for ref in project["geometry"]["parts"][0]["topology_refs"]
                   if ref["kind"] == "face" and ref["source_status"] == "unique" and not selected_keys.intersection(ref["source_keys"]))
        request["face_references"][-1].update(reference_id=cap["reference_id"], fingerprint=cap["fingerprint"])
    before = snapshot(env, project)
    response = raw_tool(env, project, "preview_sketch", {"sketch": target(), "section": request})
    assert_rejected(env, project, before, response)
    receipt(env, "selection", response, mutation=mutation)


@pytest.mark.parametrize("mutation", ["tilt", "lower-cap", "upper-cap", "outside"])
def test_saved_four_line_section_rejects_illegal_plane_moves_and_preserves_history(api, mutation):
    env, project = line_root(api)
    project = save_consumer(env, project, proposal(env, project))
    datum = copy.deepcopy(project["part_definitions"][0]["datums"][0])
    if mutation == "tilt":
        angle = math.radians(30) / 2
        datum["pose"]["rotation_xyzw"] = [math.sin(angle), 0, 0, math.cos(angle)]
    else:
        datum["pose"]["translation_mm"][2] = {"lower-cap": 0, "upper-cap": 4, "outside": 5}[mutation]
    before = snapshot(env, project)
    response = raw_tool(env, project, "update_datum", {"definition_id": ROOT, "datum": datum})
    assert_rejected(env, project, before, response)
    receipt(env, "plane", response, mutation=mutation)


@pytest.mark.parametrize("index", range(4))
def test_complete_signed_worker_result_rejects_both_copy_line_tampering(api, monkeypatch, index):
    env, project = line_root(api)
    proposed = proposal(env, project)
    project = change(env["client"], env["url"], project, "create_sketch", {"sketch": proposed["sketch"]})
    sketch = next(row for row in project["sketches"] if row["sketch_id"] == TARGET)
    actual_create = service_module.asyncio.create_subprocess_exec
    observed, forged = [], []

    async def intercept(*args, **kwargs):
        process = await actual_create(*args, **kwargs)
        actual_communicate = process.communicate

        async def communicate(*values, **options):
            stdout, stderr = await actual_communicate(*values, **options)
            result = json.loads(stdout)
            assert result["report"]["status"] == "fully_constrained"
            assert len(result["sketch"]["constraints"][0]["section_source"]["components"]) == 4
            assert isinstance(result["_response_mac"], str) and len(result["_response_mac"]) == 64
            observed.append({key: copy.deepcopy(value) for key, value in result.items() if key != "_response_mac"})
            result["entities"][index]["end"][0] += .1
            result["sketch"]["entities"] = copy.deepcopy(result["entities"])
            forged.append({key: copy.deepcopy(value) for key, value in result.items() if key != "_response_mac"})
            return json.dumps(result, allow_nan=False).encode(), stderr

        process.communicate = communicate
        return process

    before = snapshot(env, project)
    monkeypatch.setattr(service_module.asyncio, "create_subprocess_exec", intercept)
    response = raw_tool(env, project, "preview_sketch", {"sketch": sketch})
    assert observed and forged
    receipt(env, "worker", response, member_index=index, actual_worker_result=observed[0], forged_worker_result=forged[0])
    assert_rejected(env, project, before, response)


def test_four_line_antiparallel_translated_plane_keeps_all_physical_endpoints(api):
    angle = math.radians(37) / 2
    env, project = line_root(api, quaternion=[1.000000002 * math.cos(angle), 1.000000002 * math.sin(angle), 0, 0])
    datum = copy.deepcopy(project["part_definitions"][0]["datums"][0])
    datum["pose"]["translation_mm"] = [3, -2, 2]
    project = change(env["client"], env["url"], project, "update_datum", {"definition_id": ROOT, "datum": datum})
    result = proposal(env, project)
    identity = assert_loop(env, project, result, "antiparallel")
    project = change(env["client"], env["url"], project, "create_sketch", {"sketch": result["sketch"]})
    assert assert_loop(env, project, preview_saved(env, project), "antiparallel-saved") == identity
    assert_material(env, project, 20, 4, "antiparallel-root")


def test_batch_last_member_coordinate_edit_rolls_back_earlier_root_width_change(api):
    env, project = line_root(api)
    project = save_consumer(env, project, proposal(env, project))
    root = copy.deepcopy(next(row for row in project["sketches"] if row["sketch_id"] == PROFILE))
    next(row for row in root["constraints"] if row["constraint_id"] == "root-width")["value"] = 24
    sketch = copy.deepcopy(next(row for row in project["sketches"] if row["sketch_id"] == TARGET))
    last_id = sketch["constraints"][0]["entity_ids"][-1]
    next(row for row in sketch["entities"] if row["entity_id"] == last_id)["end"][1] += .1
    before = snapshot(env, project)
    response = raw_tool(env, project, "apply_design_changes", {"idempotency_key": "bad-last-member-batch", "changes": [
        {"tool": "update_sketch", "arguments": {"sketch": root}},
        {"tool": "update_sketch", "arguments": {"sketch": sketch}}]})
    assert_rejected(env, project, before, response)
    receipt(env, "batch", response, edited_last_entity_id=last_id)


@pytest.mark.parametrize("mutation", ["member-0", "member-1", "member-2", "member-3", "frame", "version"])
def test_drawing_rebuild_rejects_every_stale_section_member_or_report(api, mutation):
    env, project = line_root(api)
    project = save_consumer(env, project, proposal(env, project))
    before = snapshot(env, project)
    invalid = copy.deepcopy(project)
    sketch = next(row for row in invalid["sketches"] if row["sketch_id"] == TARGET)
    if mutation.startswith("member"):
        entity_id = sketch["constraints"][0]["entity_ids"][int(mutation[-1])]
        next(row for row in sketch["entities"] if row["entity_id"] == entity_id)["start"][0] += .1
    elif mutation == "frame":
        report = next(row for row in invalid["geometry"]["sketch_reports"] if row["sketch_id"] == TARGET)
        report["plane_frame"]["origin_mm"][2] += .1
    else:
        invalid["geometry"]["design_version"] -= 1
    with pytest.raises(ValueError) as rejected:
        resolve_drawing_projections(invalid)
    assert snapshot(env, project) == before
    write_json(env["directory"] / "drawing-rejection.json", {"mutation": mutation, "error": str(rejected.value),
                                                            "rejected_snapshot": invalid})


@pytest.mark.parametrize("mutation", ["last-parent-author", "source-delete", "datum-delete", "consumer-dependency"])
def test_four_line_author_or_consumer_dependency_loss_is_atomic(api, mutation):
    env, project = line_root(api)
    project = save_consumer(env, project, proposal(env, project))
    before = snapshot(env, project)
    if mutation == "last-parent-author":
        sketch = copy.deepcopy(next(row for row in project["sketches"] if row["sketch_id"] == PROFILE))
        old_id, new_id = sketch["entities"][-1]["entity_id"], "replacement-parent-line"
        sketch["entities"][-1]["entity_id"] = new_id
        for constraint in sketch["constraints"]:
            constraint["entity_ids"] = [new_id if item == old_id else item for item in constraint["entity_ids"]]
        response = raw_tool(env, project, "update_sketch", {"sketch": sketch})
    elif mutation == "source-delete":
        response = raw_tool(env, project, "delete_feature", {"feature_id": ROOT})
    elif mutation == "datum-delete":
        response = raw_tool(env, project, "delete_datum", {"definition_id": ROOT, "datum_id": DATUM, "confirm": True})
    else:
        exported = env["client"].get(env["url"] + f"/export/json?version={project['current_version']}")
        assert exported.status_code == 200
        document = exported.json()
        next(row for row in document["project"]["features"] if row["feature_id"] == CONSUMER)["depends_on"] = []
        response = env["client"].post("/api/v1/projects/imports/json", json=document)
    assert_rejected(env, project, before, response)
    receipt(env, "author", response, mutation=mutation)


def test_four_entity_proposal_counts_all_members_against_draft_budget_before_worker(api, monkeypatch):
    env, project = line_root(api)
    sketch = target()
    sketch["entities"] = [{"entity_id": f"ordinary-{index}", "type": "circle", "center": [index * 2, 0],
                           "radius": 1, "construction": True} for index in range(61)]
    sketch["constraints"] = [{"constraint_id": f"fixed-{index}", "kind": "fixed", "entity_ids": [row["entity_id"]]}
                             for index, row in enumerate(sketch["entities"])]
    request = selection(project)
    started = []

    async def unexpected_worker(*args, **kwargs):
        started.append(args)
        raise AssertionError("The 61+4 entity budget must reject before launching the native worker")

    before = snapshot(env, project)
    monkeypatch.setattr(service_module.asyncio, "create_subprocess_exec", unexpected_worker)
    response = raw_tool(env, project, "preview_sketch", {"sketch": sketch, "section": request})
    assert_rejected(env, project, before, response)
    assert response.json()["detail"]["code"] == "sketch_budget" and started == []
    receipt(env, "four-member-budget", response, existing_entity_count=61, proposed_entity_count=4,
            worker_launch_count=len(started))
