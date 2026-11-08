"""Actual Circle/finite-ARC projections, exact locks and independent CAD material."""

from copy import deepcopy
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys

import cadquery as cq
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.BRepAlgoAPI import BRepAlgoAPI_Check
import pytest

from app import topology
from app.cad import build_geometry
from app.domain import Datum, Feature, PartDefinition, PartInstance, Project, Sketch
from app.drawing import create_drawing_pdf
from app.sketch_projection import _live_context, _source_curve, resolve_drawing_projections, resolve_projected_sketch
from app.sketch_solver import preview_sketch, solve_sketch


CREATED = "2026-11-07T12:00:00+00:00"


def record(name, data):
    if directory := os.environ.get("CURVE_PROJECTION_EVIDENCE"):
        path = Path(directory)
        path.mkdir(parents=True, exist_ok=True)
        (path / (name + ".json")).write_text(json.dumps(data, ensure_ascii=False, indent=2))


def root_project(directory, kind="circle", radius=8, sweep=math.pi, datum=None, through_fraction=0.5):
    if kind == "circle":
        entities = [{"entity_id": "rim", "type": "circle", "center": [0, 0], "radius": radius}]
    else:
        at = lambda angle: [radius * math.cos(angle), radius * math.sin(angle)]
        entities = [{"entity_id": "rim", "type": "arc", "start": at(0), "through": at(sweep * through_fraction), "end": at(sweep),
                     "support_circle": {"center_mm": [0, 0], "radius_mm": radius}},
                    {"entity_id": "chord", "type": "line", "start": at(sweep), "end": at(0)}]
    profile = Sketch(sketch_id="root-profile", name="曲线轮廓", created_at=CREATED, modified_at=CREATED,
                     entities=entities, constraints=[{"constraint_id": "fixed-" + entity["entity_id"], "kind": "fixed",
                                                      "entity_ids": [entity["entity_id"]]} for entity in entities])
    feature = Feature(feature_id="root", name="曲线根拉伸", type="extrude", created_at=CREATED, modified_at=CREATED,
                      parameters={"sketch_id": "root-profile", "length": 4, "reverse": False})
    plane = datum or Datum(datum_id="top", name="投影面", kind="plane", pose={"translation_mm": [0, 0, 4]})
    definition = PartDefinition(definition_id="native", name="原生曲线零件", kind="manufactured", source_part_id="root",
                                source_feature_ids=["root"], datums=[plane])
    project = Project(name="圆曲线投影验证", template_id="blank", sketches=[profile], features=[feature],
                      part_definitions=[definition], instances=[PartInstance(instance_id="root", definition_id="native", name="零件")]).model_dump()
    geometry = build_geometry(project, directory)
    assert geometry["status"] == "success", geometry["diagnostics"]
    project["geometry"] = geometry
    return project


def top_curve(project):
    matches = [reference for reference in project["geometry"]["parts"][0]["topology_refs"]
               if reference["kind"] == "edge" and reference["geometry_type"] == "CIRCLE"
               and all(abs(point["point_mm"][2] - 4) <= 1e-9 for point in reference["derived_points"])
               and any(point["point_role"] == "center" and abs(point["point_mm"][2] - 4) <= 1e-9
                       for point in reference["derived_points"])]
    assert len(matches) == 1, matches
    return matches[0]


def target(plane="XY", origin=None):
    return {"sketch_id": "linked", "name": "关联曲线", "plane": plane, "origin": origin or [0, 0, 0],
            "datum_definition_id": "native", "datum_id": "top", "entities": [], "constraints": [],
            "created_at": CREATED, "modified_at": CREATED}


def request(project, reference=None):
    reference = reference or top_curve(project)
    return {"source_feature_id": "root", "part_id": "root", "reference_id": reference["reference_id"],
            "fingerprint": reference["fingerprint"], "design_version": project["current_version"],
            "entity_id": "projected", "constraint_id": "projection"}


def proposal(project, raw=None, reference=None):
    result = preview_sketch({"project": project, "sketch": raw or target(), "source_version": project["current_version"],
                             "projection_request": request(project, reference)})
    assert "error" not in result, result
    assert result["report"]["status"] == "fully_constrained" and result["report"]["degrees_of_freedom"] == 0
    assert result["entities"] == result["sketch"]["entities"]
    return result


def material(shape, reference):
    assert shape.isValid() and len(shape.Solids()) == 1
    assert BRepAlgoAPI_Check(shape.wrapped, False, True).IsValid()
    differences = [shape.cut(reference).Volume(), reference.cut(shape).Volume()]
    assert max(differences) <= 1e-8
    assert shape.Volume() == pytest.approx(reference.Volume(), abs=1e-7)
    return {"volume_mm3": shape.Volume(), "material_differences_mm3": differences}


def fresh_build(project, directory):
    directory.mkdir(parents=True)
    source, output = directory / "project.json", directory / "result.json"
    source.write_text(json.dumps(project))
    code = ("import json,sys; from pathlib import Path; from app.cad import build_geometry; "
            "result=build_geometry(json.loads(Path(sys.argv[1]).read_text()),sys.argv[2]); "
            "Path(sys.argv[3]).write_text(json.dumps(result))")
    process = subprocess.run([sys.executable, "-c", code, str(source), str(directory), str(output)],
                             env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])},
                             capture_output=True, text=True, timeout=60)
    assert process.returncode == 0, process.stderr
    result = json.loads(output.read_text())
    assert result["status"] == "success", result["diagnostics"]
    return result


def add_consumer(project, raw):
    project["sketches"].append(Sketch.model_validate(raw).model_dump())
    project["features"].append(Feature(feature_id="add", name="关联追加", type="extrude", depends_on=["root"],
                                       created_at=CREATED, modified_at=CREATED,
                                       parameters={"sketch_id": "linked", "length": 2, "reverse": False}).model_dump())
    project["part_definitions"][0]["source_feature_ids"].append("add")
    project["current_version"] += 1


def resize(project, radius):
    root = project["sketches"][0]
    entity = root["entities"][0]
    if entity["type"] == "circle":
        entity["radius"] = radius
    else:
        previous = entity["support_circle"]["radius_mm"]
        for key in ("start", "through", "end"):
            entity[key] = [value * radius / previous for value in entity[key]]
        entity["support_circle"]["radius_mm"] = radius
        root["entities"][1]["start"], root["entities"][1]["end"] = entity["end"][:], entity["start"][:]
    project["current_version"] += 1


def test_circle_first_proposal_has_actual_support_no_seam_roles_and_no_write(tmp_path):
    project = root_project(tmp_path / "root")
    before = deepcopy(project)
    result = proposal(project)
    assert project == before
    entity = result["entities"][0]
    assert entity == {"entity_id": "projected", "type": "circle", "center": [0, 0], "radius": 8, "construction": True}
    source = result["sketch"]["constraints"][0]["projection_source"]
    assert source["endpoint_source_keys"] == []
    assert source["source_key"] == top_curve(project)["source_keys"][0]
    assert result["report"]["wire_count"] == 0
    assert solve_sketch(result["sketch"])["status"] == "invalid_geometry"
    record("circle-first-proposal", result)


def test_circle_concentric_equal_consumer_tracks_radius_after_source_rim_is_consumed(tmp_path):
    project = root_project(tmp_path / "root")
    raw = proposal(project)["sketch"]
    source_key = raw["constraints"][0]["projection_source"]["source_key"]
    raw["entities"].append({"entity_id": "profile", "type": "circle", "center": [0, 0], "radius": 8, "construction": False})
    raw["constraints"].extend([{"constraint_id": "equal", "kind": "equal", "entity_ids": ["projected", "profile"]},
                               {"constraint_id": "center", "kind": "concentric", "entity_ids": ["projected", "profile"]}])
    add_consumer(project, raw)
    raw = project["sketches"][1]
    records = []
    for index, radius in enumerate((8, 10, 8)):
        if index:
            resize(project, radius)
        directory = tmp_path / str(index)
        context = {}
        memory_result = build_geometry(project, directory, projection_context=context)
        assert memory_result["status"] == "success", memory_result["diagnostics"]
        result = build_geometry(project, directory)
        assert result["status"] == "success", result["diagnostics"]
        reference = cq.Solid.makeCylinder(radius, 6)
        memory = material(context["bodies"]["root"], reference)
        step = material(cq.importers.importStep(str(directory / "model.step")).val(), reference)
        assert topology.resolve(context["shapes"]["root"], "edge", source_key)[0] == "unique"
        assert topology.resolve(context["bodies"]["root"], "edge", source_key)[0] == "missing"
        resolved = result["projection_sketches"][0]
        assert resolved["entities"][0]["radius"] == radius and resolved["entities"][0]["construction"] is True
        assert resolved["constraints"] == raw["constraints"]
        assert resolved["entities"][1] == raw["entities"][1]
        report = next(item for item in result["sketch_reports"] if item["sketch_id"] == "linked")
        assert report["degrees_of_freedom"] == 0 and report["closed_wire_count"] == 1
        project["geometry"], project["sketches"][1] = result, resolved
        fresh_directory = tmp_path / (str(index) + "-fresh")
        fresh = fresh_build(project, fresh_directory)
        fresh_material = material(cq.importers.importStep(str(fresh_directory / "model.step")).val(), reference)
        assert fresh["projection_sketches"] == result["projection_sketches"]
        assert result["recomputed_feature_ids"] == [] and set(fresh["recomputed_feature_ids"]) == {"root", "add"}
        records.append({"radius_mm": radius, "memory": memory, "step": step, "fresh_process_step": fresh_material, "report": report})
    record("circle-additive-radius-history", records)


@pytest.mark.parametrize("rotation,plane", [
    ([0, 0, math.sqrt(0.5), math.sqrt(0.5)], "XY"),
    ([1, 0, 0, 0], "XY"),
    ([0, -math.sqrt(0.5), 0, math.sqrt(0.5)], "YZ"),
])
def test_circle_parallel_antiparallel_and_rotated_target_use_actual_plane(tmp_path, rotation, plane):
    scale = 1 + 9e-9
    rotation = [value * scale for value in rotation]
    project = root_project(tmp_path / "root", datum=Datum(datum_id="top", name="投影面", kind="plane", pose={
        "translation_mm": [3, -2, 7], "rotation_xyzw": rotation}))
    result = proposal(project, target(plane, [1, 2, 0]))
    assert result["entities"][0]["radius"] == 8
    _, context = _live_context(project, "root")
    resolved = resolve_projected_sketch(project, result["sketch"], context["shapes"], context["datums"], context["step_sources"])
    report, _, edges = solve_sketch(resolved, return_entity_edges=True)
    assert report["degrees_of_freedom"] == 0
    frame = result["report"]["plane_frame"]
    plane3d = cq.Plane(cq.Vector(*frame["origin_mm"]), cq.Vector(*frame["x_dir"]), cq.Vector(*frame["normal"]))
    actual = edges["projected"].moved(plane3d.location)
    distance = sum((0 - base) * n for base, n in zip(frame["origin_mm"], frame["normal"]))
    center_foot = [-distance * n for n in frame["normal"]]
    assert math.dist(actual.arcCenter().toTuple(), center_foot) <= 1e-9
    assert project["part_definitions"][0]["datums"][0]["pose"]["rotation_xyzw"] == rotation
    record("circle-frame-" + plane + "-" + str(rotation[0]), {"frame": frame, "actual_center_mm": actual.arcCenter().toTuple(), "report": report})


@pytest.mark.parametrize("kind", ["circle", "arc"])
@pytest.mark.parametrize("rotation,plane", [([0, math.sin(math.pi / 8), 0, math.cos(math.pi / 8)], "XY"), ([0, 0, 0, 1], "YZ")])
def test_circle_oblique_and_edge_on_projection_explicitly_reject(tmp_path, rotation, plane, kind):
    project = root_project(tmp_path / "root", kind, datum=Datum(datum_id="top", name="投影面", kind="plane", pose={"rotation_xyzw": rotation}))
    result = preview_sketch({"project": project, "sketch": target(plane), "source_version": 1, "projection_request": request(project)})
    assert "parallel or antiparallel" in result["error"] and "sketch" not in result and "entities" not in result


def test_circle_exact_lock_rejects_conflicting_diameter_and_drawing_tampered_support(tmp_path):
    project = root_project(tmp_path / "root")
    raw = proposal(project)["sketch"]
    project["sketches"].append(raw)
    project["current_version"] = 2
    result = build_geometry(project, tmp_path / "saved")
    assert result["status"] == "success", result["diagnostics"]
    project["geometry"], project["sketches"][1] = result, result["projection_sketches"][0]
    prepared = resolve_drawing_projections(project)
    assert solve_sketch(prepared["sketches"][1])["degrees_of_freedom"] == 0
    step = tmp_path / "saved" / "model.step"
    assert create_drawing_pdf(project, step, hashlib.sha256(step.read_bytes()).hexdigest(), None, None, None).startswith(b"%PDF")
    for key in ("center", "radius"):
        stale = deepcopy(project)
        if key == "center":
            stale["sketches"][1]["entities"][0][key][0] += 1
        else:
            stale["sketches"][1]["entities"][0][key] += 1
        with pytest.raises(ValueError, match="stored linked coordinates"):
            resolve_drawing_projections(stale)
    resolve_drawing_projections(project)
    for key in ("origin_mm", "x_dir", "normal"):
        for value in (float("nan"), float("inf"), float("-inf")):
            stale = deepcopy(project)
            report = next(item for item in stale["geometry"]["sketch_reports"] if item["sketch_id"] == "linked")
            report["plane_frame"][key][0] = value
            with pytest.raises(ValueError, match="stored target frame"):
                resolve_drawing_projections(stale)
    for change in ("missing", "duplicate", "failed", "plane", "origin", "datum", "counts", "boolean-count"):
        stale = deepcopy(project)
        reports = stale["geometry"]["sketch_reports"]
        report = next(item for item in reports if item["sketch_id"] == "linked")
        if change == "missing":
            reports.remove(report)
        elif change == "duplicate":
            reports.append(deepcopy(report))
        elif change == "failed":
            report["status"] = "contradictory"
        elif change == "plane":
            report["plane"] = "XZ"
        elif change == "origin":
            report["origin"] = [123, 0, 0]
        elif change == "datum":
            report["datum_id"] = "other"
        else:
            report["entity_count"] = True if change == "boolean-count" else 0
        with pytest.raises(ValueError, match="stored report"):
            resolve_drawing_projections(stale)
    _, context = _live_context(project, "root")
    conflict = deepcopy(raw)
    conflict["constraints"].append({"constraint_id": "wrong-diameter", "kind": "diameter", "entity_ids": ["projected"], "value": 17})
    resolved = resolve_projected_sketch(project, conflict, context["shapes"], context["datums"], context["step_sources"])
    before = deepcopy(dict(resolved))
    report, wires, edges = solve_sketch(resolved, return_entity_edges=True)
    assert report["status"] == "contradictory" and not wires and not edges and dict(resolved) == before
    record("circle-conflict", report)


@pytest.mark.parametrize("sweep", [math.pi / 2, -math.pi / 2, math.pi, -math.pi, 3 * math.pi / 2, -3 * math.pi / 2])
@pytest.mark.parametrize("reverse", [False, True])
def test_arc_actual_support_ordered_vertices_midpoint_and_complete_trim(tmp_path, sweep, reverse):
    datum = Datum(datum_id="top", name="投影面", kind="plane", pose={"translation_mm": [3, -2, 7],
                  "rotation_xyzw": [1, 0, 0, 0] if reverse else [0, 0, math.sqrt(0.5), math.sqrt(0.5)]})
    project = root_project(tmp_path / "root", "arc", sweep=sweep, datum=datum, through_fraction=0.2)
    before = deepcopy(project)
    result = proposal(project, target(origin=[1, 2, 0]))
    entity = result["entities"][0]
    assert entity["type"] == "arc" and entity["construction"] is True
    source = result["sketch"]["constraints"][0]["projection_source"]
    assert len(set(source["endpoint_source_keys"])) == 2 and source["endpoint_source_keys"] == sorted(source["endpoint_source_keys"])
    _, context = _live_context(project, "root")
    shape = context["shapes"]["root"]
    _, edge = topology.resolve(shape, "edge", source["source_key"])
    captured = _source_curve(shape, edge, source["endpoint_source_keys"])
    resolved = resolve_projected_sketch(project, result["sketch"], context["shapes"], context["datums"], context["step_sources"])
    report, _, edges = solve_sketch(resolved, return_entity_edges=True)
    frame = result["report"]["plane_frame"]
    plane = cq.Plane(cq.Vector(*frame["origin_mm"]), cq.Vector(*frame["x_dir"]), cq.Vector(*frame["normal"]))
    actual = edges["projected"].moved(plane.location)
    curve, actual_curve = captured["curve"], BRepAdaptor_Curve(actual.wrapped)
    assert abs(actual_curve.LastParameter() - actual_curve.FirstParameter() - abs(sweep)) <= 1e-12
    first = curve.Value(curve.FirstParameter())
    forward = math.dist(captured["points"][0], (first.X(), first.Y(), first.Z())) <= 1e-9
    errors = []
    for fraction in (0, 0.125, 0.25, 0.5, 0.75, 0.875, 1):
        source_fraction = fraction if forward else 1 - fraction
        expected = curve.Value(curve.FirstParameter() + source_fraction * (curve.LastParameter() - curve.FirstParameter()))
        expected = [expected.X(), expected.Y(), expected.Z()]
        distance = sum((value - base) * n for value, base, n in zip(expected, frame["origin_mm"], frame["normal"]))
        foot = [value - distance * n for value, n in zip(expected, frame["normal"])]
        point = actual_curve.Value(actual_curve.FirstParameter() + fraction * (actual_curve.LastParameter() - actual_curve.FirstParameter()))
        errors.append(math.dist((point.X(), point.Y(), point.Z()), foot))
    assert max(errors) <= 1e-9 and project == before
    assert entity["support_circle"]["radius_mm"] == 8 and report["degrees_of_freedom"] == 0
    record("arc-trim-" + str(sweep) + "-" + str(reverse), {"proposal": result, "trim_foot_errors_mm": errors})


def test_arc_nonconstruction_and_coincident_chord_consumer_tracks_half_cylinder(tmp_path):
    project = root_project(tmp_path / "root", "arc")
    raw = proposal(project)["sketch"]
    projected = raw["entities"][0]
    projected["construction"] = False
    raw["entities"].append({"entity_id": "profile-chord", "type": "line", "start": projected["end"][:],
                            "end": projected["start"][:], "construction": False})
    raw["constraints"].extend([{"constraint_id": "join-end", "kind": "coincident", "entity_ids": ["projected", "profile-chord"]},
                               {"constraint_id": "join-start", "kind": "coincident", "entity_ids": ["profile-chord", "projected"]}])
    add_consumer(project, raw)
    raw = project["sketches"][1]
    source = deepcopy(raw["constraints"][0]["projection_source"])
    records = []
    for index, radius in enumerate((8, 10, 8)):
        if index:
            resize(project, radius)
        directory, context = tmp_path / str(index), {}
        memory_result = build_geometry(project, directory, projection_context=context)
        assert memory_result["status"] == "success", memory_result["diagnostics"]
        result = build_geometry(project, directory)
        assert result["status"] == "success", result["diagnostics"]
        reference = cq.Solid.makeCylinder(radius, 6).intersect(cq.Solid.makeBox(2 * radius, radius, 6, cq.Vector(-radius, 0, 0)))
        memory = material(context["bodies"]["root"], reference)
        step = material(cq.importers.importStep(str(directory / "model.step")).val(), reference)
        resolved = result["projection_sketches"][0]
        assert resolved["entities"][0]["support_circle"]["radius_mm"] == radius
        assert resolved["entities"][0]["construction"] is False
        assert resolved["entities"][1] == raw["entities"][1] and resolved["constraints"][0]["projection_source"] == source
        assert topology.resolve(context["shapes"]["root"], "edge", source["source_key"])[0] == "unique"
        assert topology.resolve(context["bodies"]["root"], "edge", source["source_key"])[0] == "missing"
        report = next(item for item in result["sketch_reports"] if item["sketch_id"] == "linked")
        assert report["degrees_of_freedom"] == 0 and report["closed_wire_count"] == 1
        project["geometry"], project["sketches"][1] = result, resolved
        refreshed = preview_sketch({"project": project, "sketch": resolved, "source_version": project["current_version"]})
        assert "error" not in refreshed, refreshed
        assert refreshed["sketch"]["constraints"][0]["projection_source"] == source
        fresh_directory = tmp_path / (str(index) + "-fresh")
        fresh = fresh_build(project, fresh_directory)
        fresh_material = material(cq.importers.importStep(str(fresh_directory / "model.step")).val(), reference)
        assert fresh["projection_sketches"] == result["projection_sketches"]
        assert result["recomputed_feature_ids"] == [] and set(fresh["recomputed_feature_ids"]) == {"root", "add"}
        records.append({"radius_mm": radius, "memory": memory, "step": step, "fresh_process_step": fresh_material, "report": report})
    record("arc-additive-radius-history", records)


def test_arc_rebuild_refreshes_midpoint_trim_and_rejects_unproven_endpoint_roles(tmp_path):
    project = root_project(tmp_path / "root", "arc", sweep=3 * math.pi / 2, through_fraction=0.2)
    result = proposal(project)
    raw = result["sketch"]
    source = deepcopy(raw["constraints"][0]["projection_source"])
    swapped = deepcopy(raw)
    swapped["constraints"][0]["projection_source"]["endpoint_source_keys"].reverse()
    rejected = preview_sketch({"project": project, "sketch": swapped, "source_version": 1})
    assert "endpoint roles" in rejected["error"]
    project["sketches"].append(raw)
    root = project["sketches"][0]
    end = [8 * math.cos(math.pi / 2), 8 * math.sin(math.pi / 2)]
    through = [8 * math.cos(math.pi / 10), 8 * math.sin(math.pi / 10)]
    root["entities"][0].update(end=end, through=through)
    root["entities"][1]["start"] = end[:]
    project["current_version"] = 2
    rebuilt = build_geometry(project, tmp_path / "quarter")
    assert rebuilt["status"] == "success", rebuilt["diagnostics"]
    entity = rebuilt["projection_sketches"][0]["entities"][0]
    assert entity["through"] == pytest.approx([8 / math.sqrt(2), 8 / math.sqrt(2)], abs=1e-9)
    assert rebuilt["projection_sketches"][0]["constraints"][0]["projection_source"] == source
    project["geometry"], project["sketches"][1] = rebuilt, rebuilt["projection_sketches"][0]
    resolve_drawing_projections(project)
    for field in ("through", "support_circle"):
        stale = deepcopy(project)
        if field == "through":
            stale["sketches"][1]["entities"][0][field] = [8 * math.cos(math.pi / 8), 8 * math.sin(math.pi / 8)]
        else:
            stale["sketches"][1]["entities"][0][field]["radius_mm"] += 1
        with pytest.raises(ValueError, match="stored linked coordinates"):
            resolve_drawing_projections(stale)
    _, context = _live_context(project, "root")
    foreign = next(reference for reference in project["geometry"]["parts"][0]["topology_refs"]
                   if reference["kind"] == "vertex" and reference["source_status"] == "unique"
                   and reference["source_keys"][0] not in source["endpoint_source_keys"])
    project["sketches"][1]["constraints"][0]["projection_source"]["endpoint_source_keys"][0] = foreign["source_keys"][0]
    with pytest.raises(ValueError, match="no longer belongs"):
        resolve_projected_sketch(project, project["sketches"][1], context["shapes"], context["datums"], context["step_sources"])


def test_d_profile_chord_stays_outside_four_line_projection_scope(tmp_path):
    project = root_project(tmp_path / "root", "arc")
    reference = next(item for item in project["geometry"]["parts"][0]["topology_refs"]
                     if item["kind"] == "edge" and item["geometry_type"] == "LINE" and item["length_mm"] == pytest.approx(16))
    result = preview_sketch({"project": project, "sketch": target(), "source_version": 1, "projection_request": request(project, reference)})
    assert "independent four-LINE" in result["error"] and "entities" not in result


def test_arc_exact_five_parameter_lock_rejects_conflicting_sweep(tmp_path):
    project = root_project(tmp_path / "root", "arc")
    raw = proposal(project)["sketch"]
    raw["constraints"].append({"constraint_id": "wrong-angle", "kind": "arc_angle", "entity_ids": ["projected"], "value": 90})
    _, context = _live_context(project, "root")
    resolved = resolve_projected_sketch(project, raw, context["shapes"], context["datums"], context["step_sources"])
    before = deepcopy(dict(resolved))
    report, wires, edges = solve_sketch(resolved, return_entity_edges=True)
    assert report["status"] == "contradictory" and not wires and not edges and dict(resolved) == before
    record("arc-conflict", report)


@pytest.mark.parametrize("kind", ["circle", "arc"])
def test_curve_root_top_datum_follows_height_and_drawing_rebuilds_current_source(tmp_path, kind):
    project = root_project(tmp_path / "root", kind)
    face = next(item for item in project["geometry"]["parts"][0]["topology_refs"]
                if item["kind"] == "face" and item["normal"] == [0, 0, 1] and abs(item["point_mm"][2] - 4) <= 1e-9)
    project["part_definitions"][0]["datums"][0]["topology_source"] = {
        "kind": "face", "part_id": "root", "reference_id": face["reference_id"], "fingerprint": face["fingerprint"],
        "design_version": 1, "source_key": face["source_keys"][0], "source_plane": {"normal": [0, 0, 1], "offset_mm": 4}}
    raw = proposal(project)["sketch"]
    source = deepcopy(raw["constraints"][0]["projection_source"])
    project["sketches"].append(raw)
    project["features"][0]["parameters"]["length"] = 6
    project["current_version"] = 2
    directory = tmp_path / "height6"
    result = build_geometry(project, directory)
    assert result["status"] == "success", result["diagnostics"]
    report = next(item for item in result["sketch_reports"] if item["sketch_id"] == "linked")
    assert report["plane_frame"]["origin_mm"] == pytest.approx([0, 0, 6], abs=1e-9) and report["degrees_of_freedom"] == 0
    assert result["projection_sketches"][0]["constraints"][0]["projection_source"] == source
    reference = cq.Solid.makeCylinder(8, 6)
    if kind == "arc":
        reference = reference.intersect(cq.Solid.makeBox(16, 8, 6, cq.Vector(-8, 0, 0)))
    step = directory / "model.step"
    checked = material(cq.importers.importStep(str(step)).val(), reference)
    project["geometry"], project["sketches"][1] = result, result["projection_sketches"][0]
    prepared = resolve_drawing_projections(project)
    assert prepared["sketches"][1].plane_frame["origin_mm"] == pytest.approx([0, 0, 6], abs=1e-9)
    assert create_drawing_pdf(project, step, hashlib.sha256(step.read_bytes()).hexdigest(), None, None, None).startswith(b"%PDF")
    record("root-top-datum-" + kind, {"report": report, "step": checked, "source": source})


@pytest.mark.parametrize("kind", ["circle", "arc"])
def test_drawing_rejects_nonfinite_projected_coordinates_and_support(tmp_path, kind):
    project = root_project(tmp_path / "root", kind)
    project["sketches"].append(proposal(project)["sketch"])
    project["current_version"] = 2
    result = build_geometry(project, tmp_path / "saved")
    assert result["status"] == "success", result["diagnostics"]
    project["geometry"], project["sketches"][1] = result, result["projection_sketches"][0]
    for role in ("point", "radius", "center"):
        stale = deepcopy(project)
        entity = stale["sketches"][1]["entities"][0]
        if kind == "circle":
            if role == "radius":
                entity["radius"] = float("nan")
            else:
                entity["center"][0] = float("nan")
        elif role == "point":
            entity["through"][0] = float("nan")
        elif role == "radius":
            entity["support_circle"]["radius_mm"] = float("nan")
        else:
            entity["support_circle"]["center_mm"][0] = float("nan")
        with pytest.raises(ValueError, match="stored linked coordinates"):
            resolve_drawing_projections(stale)
