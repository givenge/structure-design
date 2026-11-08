"""Public single-Circle Section: real HTTP/CAD/STEP and atomic source authority."""

import copy
import hashlib
import json
import math
import subprocess
import sys
from pathlib import Path

import cadquery as cq
import pytest
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.BRepAlgoAPI import BRepAlgoAPI_Check
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.GeomAbs import GeomAbs_Circle

from app import service as service_module, topology
from app.domain import Sketch
from app.sketch_projection import ResolvedProjectionSketch, resolve_drawing_projections
from app.sketch_solver import solve_sketch
from test_sketch_circular_model_projection_references import assert_old_versions, physical_plane
from test_sketch_circular_projection_sources import precise_bbox, rectangle_profile
from test_sketch_model_projection_references import (
    api as line_api, ROOT, PROFILE, TARGET, DATUM,
    raw_tool, snapshot, assert_rejected, root_stage, preview_saved, write_json,
)
from test_topology_references import change


SECTION = "section-circle"
LINK = "side-face-section"
CONSUMER = "section-consumer"


@pytest.fixture
def api(tmp_path, monkeypatch):
    # Reuse the isolated HTTP/CAD observers without changing their accepted LINE fixture.
    generator = line_api.__wrapped__(tmp_path, monkeypatch)
    env = next(generator)
    env["live_parts"][None] = {}
    try:
        yield env
    finally:
        next(generator, None)


def root_profile(radius=8):
    return {"sketch_id": PROFILE, "name": "圆柱根轮廓", "plane": "XY", "origin": [0, 0, 0],
            "entities": [{"entity_id": "root-circle", "type": "circle", "center": [0, 0], "radius": radius}],
            "constraints": [{"constraint_id": "root-fixed", "kind": "fixed", "entity_ids": ["root-circle"]}]}


def circle_root(env, z=2, quaternion=None):
    response = env["client"].post("/api/v1/projects", json={"template_id": "blank"})
    assert response.status_code == 200, response.text
    project = response.json()
    env = {**env, "url": f"/api/v1/projects/{project['id']}", "project": project}
    project = change(env["client"], env["url"], project, "apply_design_changes", {
        "idempotency_key": "section-root", "changes": [
            {"tool": "create_sketch", "arguments": {"sketch": root_profile()}},
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": ROOT, "name": "圆柱根体", "type": "extrude", "depends_on": [],
                "parameters": {"sketch_id": PROFILE, "length": 4, "reverse": False}}}}]})
    project = change(env["client"], env["url"], project, "create_datum", {"definition_id": ROOT, "datum": {
        "datum_id": DATUM, "name": "截面", "kind": "plane",
        "pose": {"translation_mm": [0, 0, z], "rotation_xyzw": quaternion or [0, 0, 0, 1]}}})
    return env, project


def target():
    return {"sketch_id": TARGET, "name": "关联截面", "plane": "XY", "origin": [0, 0, 0],
            "datum_definition_id": ROOT, "datum_id": DATUM, "entities": [], "constraints": []}


def face_selection(env, project, label):
    stage = root_stage(env, project, label)
    sides = [face for face in stage.Faces() if face.geomType() == "CYLINDER"]
    assert len(sides) == 1
    description = topology.describe(stage, sides[0])
    assert description["source_status"] == "unique" and len(description["source_keys"]) == 1
    matches = [(part, ref) for part in project["geometry"]["parts"] for ref in part["topology_refs"]
               if ref["kind"] == "face" and description["source_keys"][0] in ref["source_keys"]]
    assert len(matches) == 1
    part, ref = matches[0]
    assert ref["geometry_type"] == "CYLINDER" and ref["selectable"] and ref["source_status"] == "unique"
    assert len(ref["source_keys"]) == 1
    return part, ref


def selection(project, part, ref):
    return {"definition_id": ROOT, "source_feature_id": ROOT, "part_id": part["part_id"],
            "reference_id": ref["reference_id"], "fingerprint": ref["fingerprint"],
            "design_version": project["current_version"], "entity_id": SECTION, "constraint_id": LINK}


def proposal(env, project, sketch=None):
    part, ref = face_selection(env, project, "proposal-selection")
    requested = sketch or target()
    arguments = {"sketch": requested, "section": selection(project, part, ref)}
    response = raw_tool(env, project, "preview_sketch", arguments)
    write_json(env["directory"] / "proposal-http.json", {"request": {
        "tool": "preview_sketch", "expected_version": project["current_version"], "arguments": arguments},
        "status": response.status_code, "response": response.json()})
    assert response.status_code == 200, response.text
    result = response.json()["result"]
    assert set(result) == {"source_version", "report", "entities", "sketch"}
    assert result["source_version"] == project["current_version"]
    assert result["sketch"]["entities"] == result["entities"]
    assert len(result["entities"]) == len(requested["entities"]) + 1
    assert result["sketch"]["created_at"] == result["sketch"]["modified_at"]
    link = next(row for row in result["sketch"]["constraints"] if row["constraint_id"] == LINK)
    assert link["kind"] == "model_section" and link["entity_ids"] == [SECTION] and link["driving"] is True
    assert all(link[key] is None for key in ("value", "positions", "pattern")) and link.get("projection_source") is None
    source = link["section_source"]
    assert set(source) == {"definition_id", "part_id", "source_feature_id", "source_feature_created_at",
                           "source_face_key", "component_source_key", "reference_id", "fingerprint",
                           "design_version", "endpoint_source_keys", "topology_origin"}
    assert source["definition_id"] == source["source_feature_id"] == ROOT and source["part_id"] == part["part_id"]
    root = next(row for row in project["features"] if row["feature_id"] == ROOT)
    assert source["source_feature_created_at"] == root["created_at"]
    assert source["source_face_key"] == ref["source_keys"][0]
    assert source["component_source_key"] != source["source_face_key"] and source["component_source_key"].startswith("topo_")
    assert source["reference_id"] == ref["reference_id"] and source["fingerprint"] == ref["fingerprint"]
    assert source["design_version"] == project["current_version"] and source["endpoint_source_keys"] == []
    assert source["topology_origin"] is None
    assert result["report"]["status"] == "fully_constrained" and result["report"]["degrees_of_freedom"] == 0
    return result


def assert_section(env, project, result, label):
    entity = next(row for row in result["entities"] if row["entity_id"] == SECTION)
    source = next(row for row in result["sketch"]["constraints"] if row["constraint_id"] == LINK)["section_source"]
    assert entity["type"] == "circle" and entity["construction"] is True
    stage = root_stage(env, project, label)
    status, face = topology.resolve(stage, "face", source["source_face_key"])
    assert status == "unique" and face.geomType() == "CYLINDER"
    cylinder = face._geomAdaptor().Cylinder()
    plane = physical_plane(project, result)
    axis = cylinder.Axis().Direction().Coord()
    assert abs(abs(sum(a * b for a, b in zip(axis, plane.zDir.toTuple()))) - 1) <= 1e-12
    base = cylinder.Location().Coord()
    z = plane.origin.z
    expected_center = (base[0], base[1], z)
    local = plane.toLocalCoords(cq.Vector(*expected_center))
    errors = [math.dist(entity["center"], (local.x, local.y)), abs(entity["radius"] - cylinder.Radius())]
    physical = {"sketch_id": "section-probe", "name": "截面量测", "plane": "XY", "origin": [0, 0, 0],
                "entities": [{**entity, "construction": False}],
                "constraints": [{"constraint_id": "probe-fixed", "kind": "fixed", "entity_ids": [SECTION]}]}
    report, _, edges = solve_sketch(Sketch.model_validate(physical), return_entity_edges=True)
    assert report["status"] == "fully_constrained"
    placed = edges[SECTION].moved(plane.location)
    curve = BRepAdaptor_Curve(placed.wrapped)
    assert curve.GetType() == GeomAbs_Circle and placed.IsClosed()
    errors.extend([math.dist(curve.Circle().Location().Coord(), expected_center),
                   abs(curve.Circle().Radius() - cylinder.Radius()),
                   abs(curve.LastParameter() - curve.FirstParameter() - 2 * math.pi) * cylinder.Radius()])
    for index in range(33):
        point = curve.Value(curve.FirstParameter() + (curve.LastParameter() - curve.FirstParameter()) * index / 32)
        errors.extend([abs(point.Z() - z), abs(math.hypot(point.X() - base[0], point.Y() - base[1]) - cylinder.Radius())])
    assert max(errors) <= 1e-9
    assert not any(source["component_source_key"] in topology.describe(stage, member)["source_keys"]
                   for member in [*stage.Faces(), *stage.Edges(), *stage.Vertices()])
    write_json(env["directory"] / f"{label}-section.json", {"source": source, "entity": entity,
        "version": project["current_version"], "independent_center_mm": expected_center,
        "independent_radius_mm": cylinder.Radius(), "physical_errors_mm": errors, "report": result["report"]})
    return entity, source


def consumer(result):
    sketch = copy.deepcopy(result["sketch"])
    entity = next(row for row in sketch["entities"] if row["entity_id"] == SECTION)
    sketch["entities"].append({"entity_id": "consumer-circle", "type": "circle", "center": entity["center"], "radius": entity["radius"]})
    sketch["constraints"].extend([
        {"constraint_id": "consumer-equal", "kind": "equal", "entity_ids": [SECTION, "consumer-circle"]},
        {"constraint_id": "consumer-concentric", "kind": "concentric", "entity_ids": [SECTION, "consumer-circle"]}])
    return sketch


def save_consumer(env, project, result):
    return change(env["client"], env["url"], project, "apply_design_changes", {
        "idempotency_key": "section-consumer", "changes": [
            {"tool": "create_sketch", "arguments": {"sketch": consumer(result)}},
            {"tool": "create_feature", "arguments": {"feature": {"feature_id": CONSUMER,
                "name": "截面加料", "type": "extrude", "depends_on": [ROOT],
                "parameters": {"sketch_id": TARGET, "length": 6, "reverse": False}}}}]})


def save_construction(env, project):
    result = proposal(env, project)
    project = change(env["client"], env["url"], project, "create_sketch", {"sketch": result["sketch"]})
    return project, result


def material_rows(actuals, radius, height):
    expected = cq.Solid.makeCylinder(radius, height)
    rows = []
    for name, actual in actuals:
        assert actual.isValid() and BRepCheck_Analyzer(actual.wrapped).IsValid()
        assert BRepAlgoAPI_Check(actual.wrapped, False, True).IsValid() and len(actual.Solids()) == 1
        differences = [actual.cut(expected).Volume(), expected.cut(actual).Volume()]
        volume_error = abs(actual.Volume() - expected.Volume())
        bbox_errors = [abs(a - b) for a, b in zip(precise_bbox(actual), precise_bbox(expected))]
        assert max(differences) <= 1e-8 and volume_error <= 1e-8 and max(bbox_errors) <= 1e-9
        caps = []
        for edge in actual.Edges():
            curve = BRepAdaptor_Curve(edge.wrapped)
            if curve.GetType() == GeomAbs_Circle:
                assert edge.IsClosed() and abs(curve.Circle().Radius() - radius) <= 1e-9
                assert abs(curve.LastParameter() - curve.FirstParameter() - 2 * math.pi) * radius <= 1e-9
                center = curve.Circle().Location().Coord()
                assert math.hypot(center[0], center[1]) <= 1e-9
                caps.append(center[2])
        assert sorted(caps) == pytest.approx([0, height], abs=1e-9)
        rows.append({"kind": name, "volume_mm3": actual.Volume(), "volume_error_mm3": volume_error,
                     "bidirectional_difference_mm3": differences, "bbox_errors_mm": bbox_errors})
    return rows


def assert_material(env, project, radius, height, label):
    directory = env["client"].app.state.service.store.artifact_dir(project["id"], project["current_version"])
    response = env["client"].get(env["url"] + f"/export/step?version={project['current_version']}")
    assert response.status_code == 200 and response.content == (directory / "model.step").read_bytes()
    step = env["directory"] / f"{label}-downloaded.step"
    step.write_bytes(response.content)
    rows = material_rows((("memory", env["memory"][str(directory)]),
                          ("downloaded_STEP", cq.importers.importStep(str(step)).val())), radius, height)
    assert project["geometry"]["design_version"] == project["current_version"]
    write_json(env["directory"] / f"{label}-material.json", {"radius_mm": radius, "height_mm": height,
        "version": project["current_version"], "STEP_sha256": hashlib.sha256(response.content).hexdigest(), "results": rows})


def assert_fresh(env, project, radius, height, label):
    payload, output = [env["directory"] / f"{label}-fresh-{suffix}.json" for suffix in ("project", "result")]
    directory = env["directory"] / f"{label}-fresh-cad"
    write_json(payload, project)
    code = '''
import json,sys
from pathlib import Path
sys.path.insert(0,str(Path.cwd()/"tests"))
from app import cad
from test_sketch_model_section_references import material_rows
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
    command = [sys.executable, "-c", code, str(payload), str(directory), str(output), str(radius), str(height)]
    completed = subprocess.run(command, cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, timeout=60)
    (env["directory"] / f"{label}-fresh.stdout.txt").write_text(completed.stdout + completed.stderr)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    result = json.loads(output.read_text())
    assert result["geometry"]["design_version"] == project["current_version"]
    assert result["geometry"]["sketch_reports"] == project["geometry"]["sketch_reports"]
    write_json(env["directory"] / f"{label}-fresh-material.json", {"command": command,
        "results": result["results"], "STEP_sha256": hashlib.sha256((directory / "model.step").read_bytes()).hexdigest()})


def receipt(env, label, response, **data):
    write_json(env["directory"] / f"{label}-rejection.json", {"status": response.status_code, "response": response.json(), **data})


def assert_drawing(env, project, label, pdf=False):
    before = snapshot(env, project)
    prepared = resolve_drawing_projections(project)
    sketch = next(row for row in prepared["sketches"] if row["sketch_id"] == TARGET)
    stored = next(row for row in project["sketches"] if row["sketch_id"] == TARGET)
    assert isinstance(sketch, ResolvedProjectionSketch)
    assert sketch["entities"] == stored["entities"] and sketch["constraints"] == stored["constraints"]
    report, wires, edges = solve_sketch(sketch, return_entity_edges=True)
    same_version = next(row for row in project["geometry"]["sketch_reports"] if row["sketch_id"] == TARGET)
    assert report["status"] == same_version["status"] == "fully_constrained"
    assert report["degrees_of_freedom"] == same_version["degrees_of_freedom"] == 0
    assert report["wire_count"] == same_version["wire_count"] == len(wires) == 1
    assert report["closed_wire_count"] == same_version["closed_wire_count"] == 1
    assert sketch.plane_frame == same_version["plane_frame"]
    assert abs(edges[SECTION].radius() - stored["entities"][0]["radius"]) <= 1e-9
    record = {"version": project["current_version"], "authoritative_sketch": dict(sketch), "report": report,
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


def test_empty_section_draft_has_server_creator_and_adopts_exact_authority(api):
    env, project = circle_root(api)
    before = snapshot(env, project)
    draft = target()
    draft.update(created_at="2020-01-01T00:00:00Z", modified_at="2020-01-01T00:00:00Z")
    result = proposal(env, project, draft)
    assert result["sketch"]["created_at"] != draft["created_at"]
    entity, source = assert_section(env, project, result, "empty-draft")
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
    for index in range(2):
        current = preview_saved(env, project)
        actual, identity = assert_section(env, project, current, f"adopted-{index}")
        assert actual == entity and identity == source and current["sketch"]["created_at"] == saved["created_at"]
    assert_material(env, project, 8, 4, "adopted-root")


@pytest.mark.parametrize("field", ["center", "radius"])
def test_new_section_adoption_rejects_changed_authoritative_coordinates(api, field):
    env, project = circle_root(api)
    result = proposal(env, project)
    sketch = copy.deepcopy(result["sketch"])
    if field == "center":
        sketch["entities"][0]["center"][0] += .1
    else:
        sketch["entities"][0]["radius"] += .1
    before = snapshot(env, project)
    response = raw_tool(env, project, "create_sketch", {"sketch": sketch})
    assert_rejected(env, project, before, response)
    receipt(env, "adoption", response, field=field)


def test_public_section_antiparallel_translated_near_unit_plane_preserves_physical_circle(api):
    angle = math.radians(37) / 2
    quaternion = [1.000000002 * math.cos(angle), 1.000000002 * math.sin(angle), 0, 0]
    env, project = circle_root(api, quaternion=quaternion)
    datum = copy.deepcopy(project["part_definitions"][0]["datums"][0])
    datum["pose"]["translation_mm"] = [3, -2, 2]
    project = change(env["client"], env["url"], project, "update_datum", {"definition_id": ROOT, "datum": datum})
    before = snapshot(env, project)
    result = proposal(env, project)
    entity, identity = assert_section(env, project, result, "antiparallel-draft")
    assert snapshot(env, project) == before
    project = change(env["client"], env["url"], project, "create_sketch", {"sketch": result["sketch"]})
    current = preview_saved(env, project)
    actual, retained = assert_section(env, project, current, "antiparallel-saved")
    assert actual == entity and retained == identity
    assert_material(env, project, 8, 4, "antiparallel-root")


def test_section_equal_concentric_consumer_follows_source_plane_history_cas_json_and_fresh(api):
    env, project = circle_root(api)
    proposed = proposal(env, project)
    _, identity = assert_section(env, project, proposed, "consumer-proposal")
    project = save_consumer(env, project, proposed)
    initial_version = project["current_version"]
    old = snapshot(env, project)
    stages = [(8, 4, 2), (10, 4, 2), (10, 5, 2), (10, 5, 3), (8, 5, 3)]
    for index, (radius, height, z) in enumerate(stages):
        if index == 1 or index == 4:
            root = copy.deepcopy(next(row for row in project["sketches"] if row["sketch_id"] == PROFILE))
            root["entities"][0]["radius"] = radius
            project = change(env["client"], env["url"], project, "update_sketch", {"sketch": root})
        elif index == 2:
            project = change(env["client"], env["url"], project, "update_feature_parameters", {"feature_id": ROOT, "parameters": {"length": height}})
        elif index == 3:
            datum = copy.deepcopy(project["part_definitions"][0]["datums"][0])
            datum["pose"]["translation_mm"][2] = z
            project = change(env["client"], env["url"], project, "update_datum", {"definition_id": ROOT, "datum": datum})
        result = preview_saved(env, project)
        entity, source = assert_section(env, project, result, f"consumer-{index}")
        assert source == identity and abs(entity["radius"] - radius) <= 1e-9
        assert result["report"]["wire_count"] == result["report"]["closed_wire_count"] == 1
        assert result["report"]["degrees_of_freedom"] == 0
        assert_material(env, project, radius, max(height, z + 6), f"consumer-{index}")
        assert_drawing(env, project, f"consumer-{index}", pdf=index in (0, 4))
        assert_old_versions(env, project, old)
    assert_fresh(env, project, 8, 9, "consumer")
    before = snapshot(env, project)
    stale = raw_tool(env, project, "update_sketch", {"sketch": root_profile(12)}, expected_version=initial_version)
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
    _, source = assert_section(imported_env, imported, result, "json-import")
    assert source == {**identity, "topology_origin": {"project_id": project["id"], "design_version": project["current_version"]}}
    assert result["sketch"]["created_at"] == proposed["sketch"]["created_at"]
    assert_material(imported_env, imported, 8, 9, "json-import")
    assert_drawing(imported_env, imported, "json-import", pdf=True)
    assert_fresh(imported_env, imported, 8, 9, "json-import")
    assert_old_versions(env, project, old)


@pytest.mark.parametrize("field,value", [("definition_id", "missing-definition"), ("source_feature_id", "missing-root"),
    ("part_id", "missing-part"), ("reference_id", "brep_" + "0" * 64), ("fingerprint", "0" * 64), ("design_version", 1)])
def test_new_section_rejects_forged_or_stale_current_face_audit(api, field, value):
    env, project = circle_root(api)
    part, ref = face_selection(env, project, "audit-source")
    request = selection(project, part, ref)
    request[field] = value
    before = snapshot(env, project)
    response = raw_tool(env, project, "preview_sketch", {"sketch": target(), "section": request})
    assert_rejected(env, project, before, response, 409 if field == "design_version" else 422)
    receipt(env, "audit", response, field=field, reference=ref)


@pytest.mark.parametrize("kind", ["cap-face", "rim-edge", "projection-and-section", "second-plane"])
def test_section_request_requires_one_current_side_face_and_one_sketch_plane(api, kind):
    env, project = circle_root(api)
    part, side = face_selection(env, project, "kind-source")
    request = selection(project, part, side)
    arguments = {"sketch": target(), "section": request}
    if kind in ("cap-face", "rim-edge"):
        ref = next(row for row in part["topology_refs"] if row["kind"] == ("face" if kind == "cap-face" else "edge")
                   and row["geometry_type"] == ("PLANE" if kind == "cap-face" else "CIRCLE") and row["selectable"])
        request.update(reference_id=ref["reference_id"], fingerprint=ref["fingerprint"])
    elif kind == "projection-and-section":
        arguments["projection"] = {key: value for key, value in request.items() if key != "definition_id"}
    else:
        request["plane"] = {"origin_mm": [0, 0, 2], "normal": [0, 0, 1]}
    before = snapshot(env, project)
    response = raw_tool(env, project, "preview_sketch", arguments)
    assert_rejected(env, project, before, response)
    receipt(env, "request-kind", response, mutation=kind)


@pytest.mark.parametrize("mutation", ["center", "radius", "source-face", "component", "source-creator",
    "fingerprint", "reference", "version", "endpoint", "unlink", "duplicate"])
def test_saved_section_geometry_and_source_authority_reject_edits_atomically(api, mutation):
    env, project = circle_root(api)
    project, _ = save_construction(env, project)
    sketch = copy.deepcopy(next(row for row in project["sketches"] if row["sketch_id"] == TARGET))
    source = sketch["constraints"][0]["section_source"]
    if mutation == "center":
        sketch["entities"][0]["center"][0] += .1
    elif mutation == "radius":
        sketch["entities"][0]["radius"] += .1
    elif mutation in ("source-face", "component", "source-creator", "fingerprint", "reference", "version", "endpoint"):
        field, value = {"source-face": ("source_face_key", "topo_" + "0" * 64),
            "component": ("component_source_key", "topo_" + "0" * 64),
            "source-creator": ("source_feature_created_at", "2020-01-01T00:00:00Z"),
            "fingerprint": ("fingerprint", "0" * 64), "reference": ("reference_id", "brep_" + "0" * 64),
            "version": ("design_version", 1), "endpoint": ("endpoint_source_keys", ["topo_" + "0" * 64])}[mutation]
        source[field] = value
    elif mutation == "unlink":
        sketch["constraints"] = []
    else:
        duplicate = copy.deepcopy(sketch["constraints"][0])
        duplicate["constraint_id"] = "duplicate-section"
        sketch["constraints"].append(duplicate)
    before = snapshot(env, project)
    response = raw_tool(env, project, "update_sketch", {"sketch": sketch})
    assert_rejected(env, project, before, response)
    receipt(env, "locked-source", response, mutation=mutation)


def test_saved_section_update_normalizes_requested_creator_to_stored_authority(api):
    env, project = circle_root(api)
    project, original = save_construction(env, project)
    old = snapshot(env, project)
    sketch = copy.deepcopy(next(row for row in project["sketches"] if row["sketch_id"] == TARGET))
    creator, source = sketch["created_at"], copy.deepcopy(sketch["constraints"][0]["section_source"])
    sketch["created_at"] = "2020-01-01T00:00:00Z"
    project = change(env["client"], env["url"], project, "update_sketch", {"sketch": sketch})
    current = preview_saved(env, project)
    _, retained = assert_section(env, project, current, "canonical-creator")
    assert current["sketch"]["created_at"] == creator and retained == source
    assert current["entities"] == original["entities"]
    assert_old_versions(env, project, old)
    assert_material(env, project, 8, 4, "canonical-creator")
    write_json(env["directory"] / "canonical-creator.json", {"requested_created_at": sketch["created_at"],
        "stored_created_at": creator, "preserved_source": source, "accepted_version": project["current_version"]})


@pytest.mark.parametrize("mutation", ["tilt", "lower-cap", "upper-cap", "outside"])
def test_saved_section_rejects_illegal_plane_moves_and_keeps_history_step(api, mutation):
    env, project = circle_root(api)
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


def test_modified_actual_unique_side_face_cannot_create_a_new_root_section(api):
    env, project = circle_root(api)
    original = proposal(env, project)
    identity = original["sketch"]["constraints"][0]["section_source"]
    project = change(env["client"], env["url"], project, "create_sketch", {"sketch": original["sketch"]})
    cutter = rectangle_profile([-16, -16, 4], 32, 16)
    project = change(env["client"], env["url"], project, "apply_design_changes", {
        "idempotency_key": "modify-section-side", "changes": [
            {"tool": "create_sketch", "arguments": {"sketch": cutter}},
            {"tool": "create_feature", "arguments": {"feature": {"feature_id": "side-cut", "name": "半圆柱切除",
                "type": "cut", "depends_on": [ROOT],
                "parameters": {"sketch_id": cutter["sketch_id"], "length": 4, "reverse": True}}}}]})
    stage = root_stage(env, project, "modified-root")
    status, root_face = topology.resolve(stage, "face", identity["source_face_key"])
    part, ref = face_selection(env, project, "modified-selection")
    directory = env["client"].app.state.service.store.artifact_dir(project["id"], project["current_version"])
    current_status, current_face = topology.resolve(env["live_parts"][str(directory)][part["part_id"]], "face", identity["source_face_key"])
    assert status == current_status == "unique" and not current_face.isSame(root_face)
    assert abs(current_face.Area() - root_face.Area()) > 1e-9
    draft = target()
    draft["sketch_id"] = "new-section-after-consumer"
    before = snapshot(env, project)
    response = raw_tool(env, project, "preview_sketch", {"sketch": draft, "section": selection(project, part, ref)})
    assert_rejected(env, project, before, response)
    receipt(env, "modified-side", response, reference=ref, root_area_mm2=root_face.Area(), current_area_mm2=current_face.Area())
    result = preview_saved(env, project)
    _, retained = assert_section(env, project, result, "retained-root-source")
    assert retained == identity


def test_section_conflicting_radius_exposes_no_adoptable_geometry(api):
    env, project = circle_root(api)
    project, _ = save_construction(env, project)
    sketch = copy.deepcopy(next(row for row in project["sketches"] if row["sketch_id"] == TARGET))
    sketch["constraints"].append({"constraint_id": "conflicting-radius", "kind": "radius", "entity_ids": [SECTION], "value": 10})
    before = snapshot(env, project)
    response = raw_tool(env, project, "preview_sketch", {"sketch": sketch})
    assert response.status_code == 200, response.text
    result = response.json()["result"]
    assert result["report"]["status"] == "contradictory" and result["entities"] == [] and result.get("sketch") is None
    assert snapshot(env, project) == before
    write_json(env["directory"] / "contradictory-preview.json", result)
    response = raw_tool(env, project, "update_sketch", {"sketch": sketch})
    assert_rejected(env, project, before, response)
    receipt(env, "contradictory-save", response)


@pytest.mark.parametrize("mutation", ["source-author", "source-delete", "datum-delete", "source-creator", "target-creator", "consumer-dependency"])
def test_section_author_deletion_or_dependency_loss_is_atomic(api, mutation):
    env, project = circle_root(api)
    project = save_consumer(env, project, proposal(env, project))
    before = snapshot(env, project)
    if mutation == "source-author":
        sketch = copy.deepcopy(next(row for row in project["sketches"] if row["sketch_id"] == PROFILE))
        sketch["entities"][0]["entity_id"] = "replacement-circle"
        sketch["constraints"][0]["entity_ids"] = ["replacement-circle"]
        response = raw_tool(env, project, "update_sketch", {"sketch": sketch})
    elif mutation == "source-delete":
        response = raw_tool(env, project, "delete_feature", {"feature_id": ROOT})
    elif mutation == "datum-delete":
        response = raw_tool(env, project, "delete_datum", {"definition_id": ROOT, "datum_id": DATUM, "confirm": True})
    else:
        exported = env["client"].get(env["url"] + f"/export/json?version={project['current_version']}")
        assert exported.status_code == 200
        document = exported.json()
        if mutation == "source-creator":
            document["project"]["features"][0]["created_at"] = "2020-01-01T00:00:00Z"
        elif mutation == "target-creator":
            next(row for row in document["project"]["sketches"] if row["sketch_id"] == TARGET)["created_at"] = "2020-01-01T00:00:00Z"
        else:
            next(row for row in document["project"]["features"] if row["feature_id"] == CONSUMER)["depends_on"] = []
        response = env["client"].post("/api/v1/projects/imports/json", json=document)
    assert_rejected(env, project, before, response)
    receipt(env, "author", response, mutation=mutation)


def test_same_id_datum_recreation_preserves_actual_section_without_a_birth_guarantee(api):
    env, project = circle_root(api)
    original = proposal(env, project)
    project = save_consumer(env, project, original)
    old = snapshot(env, project)
    datum = copy.deepcopy(project["part_definitions"][0]["datums"][0])
    assert "created_at" not in datum
    project = change(env["client"], env["url"], project, "apply_design_changes", {
        "idempotency_key": "recreate-section-datum", "changes": [
            {"tool": "delete_datum", "arguments": {"definition_id": ROOT, "datum_id": DATUM, "confirm": True}},
            {"tool": "create_datum", "arguments": {"definition_id": ROOT, "datum": datum}}]})
    assert project["part_definitions"][0]["datums"][0] == datum
    current = preview_saved(env, project)
    _, source = assert_section(env, project, current, "same-id-datum")
    assert source == original["sketch"]["constraints"][0]["section_source"]
    assert current["sketch"]["created_at"] == original["sketch"]["created_at"]
    assert current["report"]["degrees_of_freedom"] == 0 and current["report"]["closed_wire_count"] == 1
    assert_material(env, project, 8, 8, "same-id-datum")
    assert_drawing(env, project, "same-id-datum")
    assert_old_versions(env, project, old)
    write_json(env["directory"] / "same-id-datum-boundary.json", {"datum": datum, "source": source,
        "accepted_version": project["current_version"], "boundary": "Datum has no creator field; same-ID same-pose replacement in an atomic batch is accepted and retains the declared role. This is not a datum birth-identity guarantee."})


@pytest.mark.parametrize("mutation", ["version", "missing-report", "duplicate-report", "frame", "center", "radius"])
def test_drawing_rebuild_rejects_stale_section_snapshot_and_reports(api, mutation):
    env, project = circle_root(api)
    project = save_consumer(env, project, proposal(env, project))
    before = snapshot(env, project)
    invalid = copy.deepcopy(project)
    sketch = next(row for row in invalid["sketches"] if row["sketch_id"] == TARGET)
    reports = invalid["geometry"]["sketch_reports"]
    report = next(row for row in reports if row["sketch_id"] == TARGET)
    if mutation == "version":
        invalid["geometry"]["design_version"] -= 1
    elif mutation == "missing-report":
        reports.remove(report)
    elif mutation == "duplicate-report":
        reports.append(copy.deepcopy(report))
    elif mutation == "frame":
        report["plane_frame"]["origin_mm"][2] += .1
    elif mutation == "center":
        sketch["entities"][0]["center"][0] += .1
    else:
        sketch["entities"][0]["radius"] += .1
    with pytest.raises(ValueError) as rejected:
        resolve_drawing_projections(invalid)
    assert snapshot(env, project) == before
    write_json(env["directory"] / "drawing-rejection.json", {"mutation": mutation, "error": str(rejected.value), "rejected_snapshot": invalid})


@pytest.mark.parametrize("mutation", ["version", "count", "dof", "coordinate", "radius", "source-face", "component", "creator", "failed-adoptable"])
def test_real_section_worker_forgery_is_rejected_without_project_changes(api, monkeypatch, mutation):
    env, project = circle_root(api)
    project, _ = save_construction(env, project)
    sketch = next(row for row in project["sketches"] if row["sketch_id"] == TARGET)
    actual_create = service_module.asyncio.create_subprocess_exec
    observed, forged = [], []

    async def intercept(*args, **kwargs):
        process = await actual_create(*args, **kwargs)
        actual_communicate = process.communicate

        async def communicate(*values, **options):
            stdout, stderr = await actual_communicate(*values, **options)
            result = json.loads(stdout)
            assert result["report"]["status"] == "fully_constrained" and result["sketch"]["constraints"][0]["kind"] == "model_section"
            observed.append(copy.deepcopy(result))
            if mutation == "version":
                result["source_version"] -= 1
            elif mutation == "count":
                result["report"]["constraint_count"] += 1
            elif mutation == "dof":
                result["report"]["degrees_of_freedom"] = 1
            elif mutation == "coordinate":
                result["entities"][0]["center"][0] += .1
                result["sketch"]["entities"] = result["entities"]
            elif mutation == "radius":
                result["entities"][0]["radius"] += .1
                result["sketch"]["entities"] = result["entities"]
            elif mutation in ("source-face", "component"):
                result["sketch"]["constraints"][0]["section_source"]["source_face_key" if mutation == "source-face" else "component_source_key"] = "topo_" + "0" * 64
            elif mutation == "creator":
                result["sketch"]["created_at"] = "2020-01-01T00:00:00Z"
            else:
                result["report"]["status"] = "contradictory"
            forged.append(copy.deepcopy(result))
            return json.dumps(result, allow_nan=False).encode(), stderr

        process.communicate = communicate
        return process

    before = snapshot(env, project)
    monkeypatch.setattr(service_module.asyncio, "create_subprocess_exec", intercept)
    response = raw_tool(env, project, "preview_sketch", {"sketch": sketch})
    assert observed
    receipt(env, "worker", response, mutation=mutation, actual_worker_result=observed[0], forged_worker_result=forged[0])
    assert_rejected(env, project, before, response)
