"""Public transverse oblique four-LINE Section with independent solid references."""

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
from OCP.gp import gp_Dir, gp_Pln, gp_Pnt

from app import topology
from app.domain import Sketch
from app.sketch_projection import ResolvedProjectionSketch, resolve_drawing_projections
from app.sketch_solver import solve_sketch
from test_sketch_circular_model_projection_references import assert_old_versions
from test_sketch_circular_projection_sources import precise_bbox
from test_sketch_line_section_references import (
    api, line_root, target, proposal, selection, side_references, assert_loop, save_consumer,
    assert_material as assert_root_material, assert_drawing, receipt, CONSUMER,
    ROOT, PROFILE, TARGET, DATUM, raw_tool, snapshot, assert_rejected, root_stage, preview_saved, write_json,
)
from test_topology_references import change


def plane_pose(rx=0, ry=0, z=2):
    x, y = math.radians(rx) / 2, math.radians(ry) / 2
    sx, cx, sy, cy = math.sin(x), math.cos(x), math.sin(y), math.cos(y)
    return {"translation_mm": [10, 5, z], "rotation_xyzw": [cy * sx, sy * cx, -sy * sx, cy * cx]}


def move_plane(env, project, pose):
    datum = copy.deepcopy(next(row for definition in project["part_definitions"] if definition["definition_id"] == ROOT
                               for row in definition["datums"] if row["datum_id"] == DATUM))
    datum["pose"] = pose
    return change(env["client"], env["url"], project, "update_datum", {"definition_id": ROOT, "datum": datum})


def oblique_root(env, pose):
    env, project = line_root(env)
    return env, move_plane(env, project, pose)


def independent_reference(project):
    root = next(row for row in project["features"] if row["feature_id"] == ROOT)
    instance = next(row for row in project["instances"] if row["instance_id"] == ROOT)
    assert instance["pose"] == {"translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}
    assert instance["parent_instance_id"] is None
    profile = next(row for row in project["sketches"] if row["sketch_id"] == PROFILE)
    width = next(row["value"] for row in profile["constraints"] if row["constraint_id"] == "root-width")
    height = root["parameters"]["length"]
    consumer = next(row for row in project["features"] if row["feature_id"] == CONSUMER)
    length = consumer["parameters"]["length"]
    datum = next(row for definition in project["part_definitions"] if definition["definition_id"] == ROOT
                 for row in definition["datums"] if row["datum_id"] == DATUM)
    q = datum["pose"]["rotation_xyzw"]
    x, y, z, w = [value / math.hypot(*q) for value in q]
    normal = [2 * (x * z + y * w), 2 * (y * z - x * w), 1 - 2 * (x * x + y * y)]
    origin = datum["pose"]["translation_mm"]
    assert abs(normal[2]) > 1e-12 and not root["parameters"]["reverse"]
    points = [[u, v, origin[2] - (normal[0] * (u - origin[0]) + normal[1] * (v - origin[1])) / normal[2]]
              for u, v in ((0, 0), (width, 0), (width, 10), (0, 10))]
    assert all(1e-9 < point[2] < height - 1e-9 for point in points)
    wire = cq.Wire.makePolygon([cq.Vector(*point) for point in points], close=True)
    prism = cq.Solid.extrudeLinear(wire, [], cq.Vector(*normal) * length)
    area = width * 10 / abs(normal[2])
    assert abs(prism.Volume() - area * length) <= 1e-8
    root_box = cq.Workplane("XY").box(width, 10, height, centered=(False, False, False)).val()
    expected = root_box.fuse(prism).clean()
    assert expected.isValid() and len(expected.Solids()) == 1
    return expected, {"width_mm": width, "depth_mm": 10, "root_height_mm": height, "consumer_length_mm": length,
                      "independent_normal": normal, "independent_corners_mm": points,
                      "independent_section_area_mm2": area, "independent_prism_volume_mm3": area * length}


def material_rows(actuals, project):
    expected, dimensions = independent_reference(project)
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
    return rows, dimensions


def assert_material(env, project, label):
    directory = env["client"].app.state.service.store.artifact_dir(project["id"], project["current_version"])
    response = env["client"].get(env["url"] + f"/export/step?version={project['current_version']}")
    assert response.status_code == 200 and response.content == (directory / "model.step").read_bytes()
    step = env["directory"] / f"{label}-downloaded.step"
    step.write_bytes(response.content)
    rows, dimensions = material_rows((("memory", env["memory"][str(directory)]),
                                       ("downloaded_STEP", cq.importers.importStep(str(step)).val())), project)
    assert project["geometry"]["design_version"] == project["current_version"]
    write_json(env["directory"] / f"{label}-material.json", {"version": project["current_version"], **dimensions,
        "STEP_sha256": hashlib.sha256(response.content).hexdigest(), "results": rows})


def assert_fresh(env, project, label):
    payload, output = [env["directory"] / f"{label}-fresh-{suffix}.json" for suffix in ("project", "result")]
    directory = env["directory"] / f"{label}-fresh-cad"
    write_json(payload, project)
    code = '''
import json,sys
from pathlib import Path
sys.path.insert(0,str(Path.cwd()/"tests"))
from app import cad
from test_sketch_line_section_oblique_references import material_rows
import cadquery as cq
project=json.loads(Path(sys.argv[1]).read_text());memory=[];original=cad._export
def capture(shape,*args,**kwargs):
    memory.append(shape)
    return original(shape,*args,**kwargs)
cad._export=capture
result=cad.build_geometry(project,Path(sys.argv[2]))
assert result["status"]=="success",result["diagnostics"]
step=cq.importers.importStep(str(Path(sys.argv[2])/"model.step")).val()
rows,dimensions=material_rows((("fresh_memory",memory[-1]),("fresh_STEP",step)),project)
Path(sys.argv[3]).write_text(json.dumps({"geometry":result,"results":rows,"dimensions":dimensions}))
'''
    command = [sys.executable, "-c", code, str(payload), str(directory), str(output)]
    completed = subprocess.run(command, cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, timeout=60)
    (env["directory"] / f"{label}-fresh.stdout.txt").write_text(completed.stdout + completed.stderr)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    result = json.loads(output.read_text())
    assert result["geometry"]["design_version"] == project["current_version"]
    assert result["geometry"]["sketch_reports"] == project["geometry"]["sketch_reports"]
    write_json(env["directory"] / f"{label}-fresh-material.json", {"command": command, "results": result["results"],
        **result["dimensions"], "STEP_sha256": hashlib.sha256((directory / "model.step").read_bytes()).hexdigest()})


def test_first_oblique_capture_adopts_four_private_members_and_keeps_normal_operation_identity(api):
    env, project = oblique_root(api, plane_pose(4, 5))
    before = snapshot(env, project)
    result = proposal(env, project, request=selection(project, list(reversed(side_references(project)))))
    identity = assert_loop(env, project, result, "oblique-first")
    raw, wires, edges = solve_sketch(Sketch.model_validate(result["sketch"]), return_entity_edges=True)
    assert raw["status"] == "invalid_geometry" and wires == [] and edges == {}
    assert snapshot(env, project) == before
    project = change(env["client"], env["url"], project, "create_sketch", {"sketch": result["sketch"]})
    creator = result["sketch"]["created_at"]
    for index, pose in enumerate((plane_pose(), plane_pose(10), plane_pose(4, 5))):
        project = move_plane(env, project, pose)
        current = preview_saved(env, project)
        assert current["sketch"]["created_at"] == creator
        assert assert_loop(env, project, current, f"same-operation-{index}") == identity
        prepared = resolve_drawing_projections(project)
        sketch = next(row for row in prepared["sketches"] if row["sketch_id"] == TARGET)
        assert isinstance(sketch, ResolvedProjectionSketch)
        assert sketch.projection_entity_ids == set(sketch["constraints"][0]["entity_ids"])
        report, wires, edges = solve_sketch(sketch, return_entity_edges=True)
        assert report["status"] == "fully_constrained" and report["degrees_of_freedom"] == 0
        assert wires == [] and len(edges) == 4
    assert_root_material(env, project, 20, 4, "oblique-construction-root")


def test_oblique_ordinary_consumer_tracks_safe_plane_width_height_history_json_and_fresh(api):
    env, project = oblique_root(api, plane_pose(8))
    proposed = proposal(env, project)
    identity = assert_loop(env, project, proposed, "consumer-proposal")
    project = save_consumer(env, project, proposed)
    initial_version = project["current_version"]
    old = snapshot(env, project)
    for index in range(5):
        if index == 1:
            project = move_plane(env, project, plane_pose(4, 5))
        elif index == 2:
            root = copy.deepcopy(next(row for row in project["sketches"] if row["sketch_id"] == PROFILE))
            next(row for row in root["constraints"] if row["constraint_id"] == "root-width")["value"] = 24
            project = change(env["client"], env["url"], project, "update_sketch", {"sketch": root})
        elif index == 3:
            project = change(env["client"], env["url"], project, "update_feature_parameters", {
                "feature_id": ROOT, "parameters": {"length": 5}})
        elif index == 4:
            project = move_plane(env, project, plane_pose(7, -4, 2.5))
        result = preview_saved(env, project)
        assert assert_loop(env, project, result, f"consumer-{index}") == identity
        assert result["sketch"]["created_at"] == proposed["sketch"]["created_at"]
        assert result["report"]["degrees_of_freedom"] == 0
        assert result["report"]["wire_count"] == result["report"]["closed_wire_count"] == 1
        assert_material(env, project, f"consumer-{index}")
        assert_drawing(env, project, f"consumer-{index}", pdf=index in (0, 4))
        assert_old_versions(env, project, old)
    assert_fresh(env, project, "consumer")
    before = snapshot(env, project)
    stale = raw_tool(env, project, "update_feature_parameters", {"feature_id": ROOT, "parameters": {"length": 6}},
                     expected_version=initial_version)
    assert_rejected(env, project, before, stale, 409)
    receipt(env, "oblique-cas", stale)
    exported = env["client"].get(env["url"] + f"/export/json?version={project['current_version']}")
    assert exported.status_code == 200
    document = exported.json()
    write_json(env["directory"] / "oblique-export.json", document)
    response = env["client"].post("/api/v1/projects/imports/json", json=document)
    assert response.status_code == 200, response.text
    imported = response.json()
    imported_env = {**env, "url": f"/api/v1/projects/{imported['id']}"}
    result = preview_saved(imported_env, imported)
    assert assert_loop(imported_env, imported, result, "json-import") == {
        **identity, "topology_origin": {"project_id": project["id"], "design_version": project["current_version"]}}
    assert result["sketch"]["created_at"] == proposed["sketch"]["created_at"]
    assert_material(imported_env, imported, "json-import")
    assert_drawing(imported_env, imported, "json-import", pdf=True)
    assert_fresh(imported_env, imported, "json-import")
    assert_old_versions(env, project, old)


def unsafe_pose(kind):
    return {"vertical": plane_pose(0, 90), "cap-clipped": plane_pose(30),
            "cap-touch": plane_pose(10, z=5 * math.tan(math.radians(10))), "rim": plane_pose(z=0)}[kind]


def assert_raw_ineligible_plane(env, project, pose, label):
    stage = root_stage(env, project, label)
    q = pose["rotation_xyzw"]
    x, y, z, w = [value / math.hypot(*q) for value in q]
    normal = [2 * (x * z + y * w), 2 * (y * z - x * w), 1 - 2 * (x * x + y * y)]
    operation = BRepAlgoAPI_Section(stage.wrapped,
        gp_Pln(gp_Pnt(*pose["translation_mm"]), gp_Dir(*normal)), False)
    operation.Build()
    assert operation.IsDone()
    section = cq.Shape.cast(operation.Shape())
    assert section.isValid() and len(section.Edges()) == len(section.Vertices()) == 4
    sides = {row[0] for row in side_references(project)}
    contributed = set()
    for face in stage.Faces():
        if not sides.intersection(topology.describe(stage, face)["source_keys"]):
            continue
        for generated in topology._history_shapes(operation.Generated(face.wrapped)):
            member = cq.Shape.cast(generated)
            contributed.update(index for index, edge in enumerate(section.Edges()) if member.isSame(edge))
    same_root = [index for index, edge in enumerate(section.Edges()) if any(edge.isSame(parent) for parent in stage.Edges())]
    assert len(contributed) < 4 or same_root
    write_json(env["directory"] / f"{label}-raw-ineligible.json", {"plane_pose": pose,
        "actual_edge_count": 4, "actual_vertex_count": 4, "fixed_side_generated_edge_indices": sorted(contributed),
        "root_common_edge_indices": same_root, "boundary": "A valid four-edge raw Section does not grant the fixed four-side/four-axial lineage."})


@pytest.mark.parametrize("kind", ["vertical", "cap-clipped", "cap-touch", "rim"])
def test_ineligible_oblique_plane_never_grants_partial_public_authority_or_changes_saved_material(api, kind):
    pose = unsafe_pose(kind)
    invalid_env, invalid_project = oblique_root(api, pose)
    assert_raw_ineligible_plane(invalid_env, invalid_project, pose, kind)
    before = snapshot(invalid_env, invalid_project)
    arguments = {"sketch": target(), "section": selection(invalid_project)}
    response = raw_tool(invalid_env, invalid_project, "preview_sketch", arguments)
    assert_rejected(invalid_env, invalid_project, before, response)
    assert "result" not in response.json()
    receipt(invalid_env, "invalid-first-capture", response, mutation=kind, arguments=arguments)
    env, project = oblique_root(api, plane_pose(8))
    project = save_consumer(env, project, proposal(env, project))
    datum = copy.deepcopy(next(row for definition in project["part_definitions"] if definition["definition_id"] == ROOT
                               for row in definition["datums"] if row["datum_id"] == DATUM))
    datum["pose"] = pose
    before = snapshot(env, project)
    response = raw_tool(env, project, "update_datum", {"definition_id": ROOT, "datum": datum})
    assert_rejected(env, project, before, response)
    receipt(env, "invalid-saved-plane", response, mutation=kind)
    assert_material(env, project, "preserved-consumer")
