"""Public single-circle native Prism to actual internal Section provenance."""
import copy
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys

import cadquery as cq
import pytest
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.BRepAlgoAPI import BRepAlgoAPI_Check, BRepAlgoAPI_Section
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepBndLib import BRepBndLib
from OCP.Bnd import Bnd_Box
from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
from OCP.GeomAbs import GeomAbs_BSplineCurve, GeomAbs_Circle, GeomAbs_Line
from OCP.ShapeUpgrade import ShapeUpgrade_ShapeDivideClosed
from OCP.TopTools import TopTools_ListOfShape
from OCP.TopoDS import TopoDS_Face
from OCP.gp import gp_Dir, gp_Pln, gp_Pnt, gp_Quaternion, gp_Trsf, gp_Vec

from app import cad, topology
from app.domain import Sketch, SketchPlaneFrame
from app.sketch_solver import solve_sketch
from app.sketch_projection import _live_context
from test_sketch_circular_projection_sources import (
    api as circular_api, assert_history, create_root, historical_state, instance_reference, plane_for, precise_bbox,
    profile, reference_material, write_json,
)
from test_topology_references import change


@pytest.fixture
def api(tmp_path, monkeypatch):
    generator = circular_api.__wrapped__(tmp_path, monkeypatch)
    env = next(generator)
    try:
        yield env
    finally:
        next(generator, None)


def root(env, radius=8, height=4, reverse=False, origin=None, center=None, plane="XY"):
    sketch = profile("circle", radius=radius, origin=origin or [0, 0, 0], center=center or [0, 0], plane=plane)
    project = create_root(env, sketch, height, reverse)
    return project, next(row for row in project["sketches"] if row["sketch_id"] == "block-profile")


def add_plane(env, project, origin=(0, 0, 2), quaternion=(0, 0, 0, 1)):
    datum = {"datum_id": "section-plane", "name": "截面", "kind": "plane",
             "pose": {"translation_mm": list(origin), "rotation_xyzw": list(quaternion)}}
    project = change(env["client"], env["url"], project, "create_datum", {"definition_id": "block", "datum": datum})
    actual = next(row for row in project["part_definitions"] if row["definition_id"] == "block")["datums"]
    datum = next(row for row in actual if row["datum_id"] == "section-plane")
    assert datum["status"] == "valid" and not datum.get("topology_source")
    target = {"sketch_id": "section-profile", "plane": "XY", "origin": [0, 0, 0],
              "datum_definition_id": "block", "datum_id": "section-plane"}
    frame = cad._datum_sketch_plane_frame(target, datum, project["current_version"])
    SketchPlaneFrame.model_validate(frame)
    return project, datum, frame


def save_target(env, project, origin=None):
    target = {"sketch_id": "section-profile", "name": "截面轮廓", "plane": "XY", "origin": origin or [0, 0, 0],
              "datum_definition_id": "block", "datum_id": "section-plane",
              "entities": [{"entity_id": "probe", "type": "circle", "center": [0, 0], "radius": 1}],
              "constraints": [{"constraint_id": "fixed-probe", "kind": "fixed", "entity_ids": ["probe"]}]}
    project = change(env["client"], env["url"], project, "create_sketch", {"sketch": target})
    return project, next(row for row in project["sketches"] if row["sketch_id"] == "section-profile")


def independent_plane(project, target):
    definition = next(row for row in project["part_definitions"] if row["definition_id"] == "block")
    datum = next(row for row in definition["datums"] if row["datum_id"] == "section-plane")
    rotation = datum["pose"]["rotation_xyzw"]
    norm = math.hypot(*rotation)
    vector = cq.Vector(*(value / norm for value in rotation[:3]))
    scalar = rotation[3] / norm

    def rotate(value):
        value = cq.Vector(*value)
        return value + vector.cross(value) * (2 * scalar) + vector.cross(vector.cross(value)) * 2

    origin = cq.Vector(*datum["pose"]["translation_mm"]) + rotate(target["origin"])
    return cq.Plane(origin=origin, xDir=rotate((1, 0, 0)), normal=rotate((0, 0, 1)))


def section_source(project, native):
    side = [row for row in native.Faces() if row.geomType() == "CYLINDER"]
    assert len(side) == 1
    descriptor = topology.describe(native, side[0])
    assert descriptor["source_status"] == "unique" and len(descriptor["source_keys"]) == 1
    return {"definition_id": "block", "source_feature_id": "block",
            "source_feature_created_at": next(row for row in project["features"] if row["feature_id"] == "block")["created_at"],
            "source_face_key": descriptor["source_keys"][0]}


def resolved_section(project, target, source=None, context=None):
    from app.sketch_section import resolve_circle_section
    if context is None:
        _, context = _live_context(project, "block")
    native = context["shapes"]["block"]
    source = source or section_source(project, native)
    result = resolve_circle_section(project, target, source, native, context["datums"], context["step_sources"],
                                    operation_id="section-source-operation")
    return result, native, context


def thin_section(edge, normal):
    wire = cq.Wire.assembleEdges([edge])
    assert wire.IsClosed() and len(wire.Edges()) == 1 and wire.Edges()[0].isSame(edge)
    face = cq.Face.makeFromWires(wire)
    assert face.isValid() and len(face.Edges()) == 1 and face.Edges()[0].isSame(edge)
    operation = BRepPrimAPI_MakePrism(face.wrapped, normal.wrapped, True)
    operation.Build()
    assert operation.IsDone()
    return cq.Shape.cast(operation.Shape())


def assert_resolved(env, project, target, sketch, height, reverse=False, source=None, label="resolved"):
    result, native, context = resolved_section(project, target, source)
    edge, shape, identity = result["edge"], result["shape"], result["source"]
    key = identity["component_source_key"]
    assert identity["endpoint_source_keys"] == []
    status, recovered = topology.resolve(shape, "edge", key)
    assert status == "unique" and recovered.isSame(edge) and edge in shape.Edges()
    assert topology.describe(shape, edge.Vertices()[0])["source_status"] == "untracked"
    assert not any(edge.isSame(row) for row in native.Edges())
    assert topology.resolve(native, "edge", key) == ("missing", None)
    plane = independent_plane(project, target)
    for field, expected in (("origin_mm", plane.origin), ("x_dir", plane.xDir), ("normal", plane.zDir)):
        assert math.dist(result["plane_frame"][field], expected.toTuple()) <= 1e-9
    reports = [row for row in project["geometry"]["sketch_reports"] if row["sketch_id"] == target["sketch_id"]]
    assert len(reports) == 1 and project["geometry"]["design_version"] == project["current_version"]
    for field in ("origin_mm", "x_dir", "normal"):
        assert math.dist(reports[0]["plane_frame"][field], result["plane_frame"][field]) <= 1e-9
    cylinder_plane = plane_for(sketch)
    author = sketch["entities"][0]
    base = cylinder_plane.toWorldCoords((*author["center"], 0))
    axis = cylinder_plane.zDir
    assert abs(abs(axis.dot(plane.zDir)) - 1) <= 1e-12
    distance = (plane.origin - base).dot(plane.zDir) / axis.dot(plane.zDir)
    assert (-height if reverse else 0) < distance < (0 if reverse else height)
    center = base + axis * distance
    curve = BRepAdaptor_Curve(edge.wrapped)
    assert curve.GetType() == GeomAbs_Circle and edge.IsClosed() and len(edge.Vertices()) == 1
    first, last = curve.FirstParameter(), curve.LastParameter()
    assert abs(last - first - 2 * math.pi) * author["radius"] <= 1e-9
    assert math.dist(curve.Circle().Location().Coord(), center.toTuple()) <= 1e-9
    assert abs(curve.Circle().Radius() - author["radius"]) <= 1e-9
    assert abs(abs(cq.Vector(*curve.Circle().Axis().Direction().Coord()).dot(plane.zDir)) - 1) <= 1e-12
    local = plane.toLocalCoords(center)
    assert result["geometry"]["type"] == "circle"
    assert math.dist(result["geometry"]["center"], [local.x, local.y]) <= 1e-9
    assert abs(result["geometry"]["radius"] - author["radius"]) <= 1e-9
    samples = []
    for fraction in [index / 16 for index in range(17)]:
        point = cq.Vector(*curve.Value(first + (last - first) * fraction).Coord())
        samples.extend([abs((point - plane.origin).dot(plane.zDir)), abs((point - center).Length - author["radius"])])
    assert all(math.isfinite(value) for value in samples) and max(samples) <= 1e-9
    probe = {"sketch_id": "geometry-probe", "name": "量测", "plane": "XY", "origin": [0, 0, 0],
             "entities": [{"entity_id": "circle", **result["geometry"]}],
             "constraints": [{"constraint_id": "probe-fixed", "kind": "fixed", "entity_ids": ["circle"]}]}
    report, _, actual = solve_sketch(Sketch.model_validate(probe), return_entity_edges=True)
    assert report["status"] == "fully_constrained"
    placed = BRepAdaptor_Curve(actual["circle"].moved(plane.location).wrapped)
    assert math.dist(placed.Circle().Location().Coord(), center.toTuple()) <= 1e-9
    assert abs(placed.Circle().Radius() - author["radius"]) <= 1e-9
    thin = thin_section(edge, plane.zDir)
    expected_root = reference_material(sketch, height, reverse=reverse)
    expected_thin = cq.Solid.makeCylinder(author["radius"], 1, center, plane.zDir)
    response = env["client"].get(f"{env['url']}/export/step?version={project['current_version']}")
    assert response.status_code == 200
    root_step, thin_step = env["path"] / f"{label}-root-downloaded.step", env["path"] / f"{label}-section-thin.step"
    root_step.write_bytes(response.content)
    cq.exporters.export(thin, str(thin_step))
    instance = next(row for row in project["instances"] if row["definition_id"] == "block")
    rows = [{"kind": "root_memory", **assert_material(native, expected_root)},
            {"kind": "root_HTTP_STEP", **assert_material(cq.importers.importStep(str(root_step)).val(), instance_reference(expected_root, instance["pose"]))},
            {"kind": "section_thin_memory", **assert_material(thin, expected_thin)},
            {"kind": "section_thin_STEP", **assert_material(cq.importers.importStep(str(thin_step)).val(), expected_thin)}]
    write_json(env["path"] / f"{label}-section-source.json", {
        "design_version": project["current_version"], "source": identity, "geometry": result["geometry"],
        "plane_frame": result["plane_frame"], "provenance": result["provenance"],
        "actual_circle": {"center_mm": curve.Circle().Location().Coord(), "radius_mm": curve.Circle().Radius(),
                          "axis": curve.Circle().Axis().Direction().Coord(), "range": [first, last]},
        "sample_errors_mm": samples, "results": rows, "root_STEP_sha256": hashlib.sha256(response.content).hexdigest(),
        "thin_STEP_sha256": hashlib.sha256(thin_step.read_bytes()).hexdigest(),
        "feature_created_at": next(row for row in project["features"] if row["feature_id"] == "block")["created_at"],
        "sketch_created_at": sketch["created_at"], "target_created_at": target["created_at"],
    })
    return result, native, context


def assert_material(actual, expected):
    assert actual.isValid() and BRepCheck_Analyzer(actual.wrapped).IsValid()
    assert BRepAlgoAPI_Check(actual.wrapped, False, True).IsValid() and len(actual.Solids()) == 1
    differences = [actual.cut(expected).Volume(), expected.cut(actual).Volume()]
    assert all(math.isfinite(value) for value in differences) and max(differences) <= 1e-8
    assert abs(actual.Volume() - expected.Volume()) <= 1e-8
    bbox_errors = [abs(a - b) for a, b in zip(precise_bbox(actual), precise_bbox(expected))]
    assert all(math.isfinite(value) for value in bbox_errors) and max(bbox_errors) <= 1e-9
    return {"volume_mm3": actual.Volume(), "bidirectional_difference_mm3": differences, "bbox_errors_mm": bbox_errors}


def inspect_section(native, frame, path):
    operation = BRepAlgoAPI_Section(native.wrapped, gp_Pln(gp_Pnt(*frame["origin_mm"]), gp_Dir(*frame["normal"])), False)
    operation.ComputePCurveOn1(True)
    operation.Approximation(False)
    operation.Build()
    record = {"IsDone": operation.IsDone(), "frame": frame}
    assert operation.IsDone()
    section = cq.Shape.cast(operation.Shape())
    sides = [face for face in native.Faces() if face.geomType() == "CYLINDER"]
    sources = [topology.describe(native, side) for side in sides]
    record.update(root_side_sources=sources, edge_count=len(section.Edges()), vertex_count=len(section.Vertices()))
    generated = [cq.Shape.cast(item) for side in sides for item in topology._history_shapes(operation.Generated(side.wrapped))]
    record["side_generated"] = [{"shape_type": item.ShapeType(), "member": item in section.Edges() + section.Vertices()} for item in generated]
    record["all_root_generated"] = []
    for parent in native.Faces() + native.Edges():
        descendants = [cq.Shape.cast(item) for item in topology._history_shapes(operation.Generated(parent.wrapped))]
        record["all_root_generated"].append({"parent_type": parent.ShapeType(), "parent_geometry": parent.geomType(),
            "parent_source": topology.describe(native, parent), "outputs": [{"type": item.ShapeType(),
            "member": item in section.Edges() + section.Vertices(), "is_section_edge": item in section.Edges(),
            "is_section_vertex": item in section.Vertices()} for item in descendants]})
    records = []
    for edge in section.Edges():
        ancestor = TopoDS_Face()
        found = operation.HasAncestorFaceOn1(edge.wrapped, ancestor)
        ancestor2 = TopoDS_Face()
        found2 = operation.HasAncestorFaceOn2(edge.wrapped, ancestor2)
        curve = BRepAdaptor_Curve(edge.wrapped)
        records.append({"geometry_type": edge.geomType(), "closed": edge.IsClosed(),
                        "generated_by_side": any(item.isSame(edge) for item in generated),
                        "HasAncestorFaceOn1": found,
                        "ancestor_is_actual_side": found and any(cq.Face(ancestor).isSame(side) for side in sides),
                        "HasAncestorFaceOn2": found2,
                        "operand2_ancestor": None if not found2 else {"geometry_type": cq.Face(ancestor2).geomType(),
                            "root_member": cq.Face(ancestor2) in native.Faces(), "section_member": cq.Face(ancestor2) in section.Faces(),
                            "root_source": topology.describe(native, cq.Face(ancestor2)),
                            "section_source": topology.describe(section, cq.Face(ancestor2))},
                        "is_root_edge": any(edge.isSame(item) for item in native.Edges()),
                        "range": [curve.FirstParameter(), curve.LastParameter()],
                        "source": topology.describe(section, edge)})
        if curve.GetType() == GeomAbs_Circle:
            records[-1]["actual_circle"] = {"center_mm": curve.Circle().Location().Coord(),
                "axis": curve.Circle().Axis().Direction().Coord(), "radius_mm": curve.Circle().Radius()}
    record["edges"] = records
    write_json(path, record)
    return operation, section, record


def actual_section(native, frame, path):
    operation, section, record = inspect_section(native, frame, path)
    plane = cq.Plane(origin=frame["origin_mm"], xDir=frame["x_dir"], normal=frame["normal"])
    assert len(record["root_side_sources"]) == 1
    source = record["root_side_sources"][0]
    records = record["edges"]
    assert source["source_status"] == "unique" and len(source["source_keys"]) == 1
    assert len(section.Edges()) == 1 and len(section.Vertices()) == 1
    edge = section.Edges()[0]
    assert records[0]["generated_by_side"] and records[0]["HasAncestorFaceOn1"] and records[0]["ancestor_is_actual_side"]
    operand2 = records[0]["operand2_ancestor"]
    if operand2:
        assert not operand2["root_member"] and not operand2["section_member"]
        assert operand2["root_source"]["source_status"] == operand2["section_source"]["source_status"] == "untracked"
    assert not records[0]["is_root_edge"] and records[0]["source"]["source_status"] == "untracked"
    assert topology.describe(section, edge.Vertices()[0])["source_status"] == "untracked"
    curve = BRepAdaptor_Curve(edge.wrapped)
    assert curve.GetType() == GeomAbs_Circle and edge.IsClosed()
    circle = curve.Circle()
    assert abs(curve.LastParameter() - curve.FirstParameter() - 2 * math.pi) * circle.Radius() <= 1e-9
    assert abs(cq.Vector(*circle.Location().Coord()).sub(plane.origin).dot(plane.zDir)) <= 1e-9
    assert abs(abs(cq.Vector(*circle.Axis().Direction().Coord()).dot(plane.zDir)) - 1) <= 1e-12
    wire = cq.Wire.assembleEdges([edge])
    assert wire.IsClosed() and len(wire.Edges()) == 1 and wire.Edges()[0].isSame(edge)
    face = cq.Face.makeFromWires(wire)
    assert face.isValid() and len(face.Edges()) == 1 and face.Edges()[0].isSame(edge)
    prism = BRepPrimAPI_MakePrism(face.wrapped, plane.zDir.wrapped, True)
    prism.Build()
    assert prism.IsDone()
    thin = cq.Shape.cast(prism.Shape())
    return operation, section, thin, source["source_keys"][0], record


def test_public_circle_native_prism_internal_plane_has_one_actual_generated_circle_and_independent_material(api):
    project, sketch = root(api)
    report, wires, edges = solve_sketch(Sketch.model_validate(sketch), return_entity_edges=True)
    assert report["status"] == "fully_constrained" and report["degrees_of_freedom"] == 0
    assert len(wires) == 1 and wires[0].IsClosed()
    authors = cad._authored_edges((report, wires, report["origin"], sketch, edges))
    assert authors is not None and set(authors) == {"circle"} and authors["circle"] is edges["circle"]
    project, datum, frame = add_plane(api, project)
    native = api["observed"]["native"][-1]
    operation, section, thin, key, record = actual_section(native, frame, api["path"] / "initial-section-builder.json")
    curve = BRepAdaptor_Curve(section.Edges()[0].wrapped)
    assert math.dist(curve.Circle().Location().Coord(), [0, 0, 2]) <= 1e-9
    assert abs(curve.Circle().Radius() - 8) <= 1e-9
    sample_errors = []
    for fraction in [index / 16 for index in range(17)]:
        point = curve.Value(curve.FirstParameter() + 2 * math.pi * fraction).Coord()
        # Independent Cylinder(8,4) intersected by the authored plane z2. Circle has no semantic phase/direction.
        sample_errors.extend([abs(point[2] - 2), abs(math.hypot(point[0], point[1]) - 8)])
    assert max(sample_errors) <= 1e-9
    expected_root = cq.Solid.makeCylinder(8, 4)
    expected_thin = cq.Solid.makeCylinder(8, 1, cq.Vector(0, 0, 2))
    response = api["client"].get(f"{api['url']}/export/step?version={project['current_version']}")
    assert response.status_code == 200
    step = api["path"] / "initial-root-downloaded.step"
    step.write_bytes(response.content)
    thin_step = api["path"] / "initial-section-thin.step"
    cq.exporters.export(thin, str(thin_step))
    rows = [
        {"kind": "root_memory", **assert_material(native, expected_root)},
        {"kind": "root_HTTP_STEP", **assert_material(cq.importers.importStep(str(step)).val(), expected_root)},
        {"kind": "section_thin_memory", **assert_material(thin, expected_thin)},
        {"kind": "section_thin_STEP", **assert_material(cq.importers.importStep(str(thin_step)).val(), expected_thin)},
    ]
    write_json(api["path"] / "initial-section-material.json", {
        "design_version": project["current_version"], "side_face_key": key, "results": rows,
        "root_STEP_sha256": hashlib.sha256(response.content).hexdigest(), "thin_STEP_sha256": hashlib.sha256(thin_step.read_bytes()).hexdigest(),
        "sample_errors_mm": sample_errors, "feature_created_at": project["features"][0]["created_at"],
        "sketch_created_at": project["sketches"][0]["created_at"], "datum": datum,
    })


def test_internal_circle_adapter_publishes_only_actual_side_derived_component_without_seam_identity(api):
    project, sketch = root(api)
    project, _, _ = add_plane(api, project)
    project, target = save_target(api, project)
    assert_resolved(api, project, target, sketch, 4, label="initial-adapter")


def test_section_component_follows_radius_height_internal_plane_cache_json_and_fresh_process(api):
    project, sketch = root(api)
    project, _, _ = add_plane(api, project)
    project, target = save_target(api, project)
    first, _, _ = assert_resolved(api, project, target, sketch, 4, label="stage-0")
    identity = copy.deepcopy(first["source"])
    old = historical_state(api, project)
    creation = (sketch["created_at"], target["created_at"], project["features"][0]["created_at"])
    for index, (radius, height, plane_z) in enumerate([(10, 4, 1), (8, 6, 3), (8, 4, 2)], 1):
        sketch = copy.deepcopy(sketch)
        sketch["entities"][0]["radius"] = radius
        datum = copy.deepcopy(next(row for row in project["part_definitions"] if row["definition_id"] == "block")["datums"][0])
        datum["pose"]["translation_mm"][2] = plane_z
        project = change(api["client"], api["url"], project, "apply_design_changes", {
            "idempotency_key": f"section-stage-{index}", "changes": [
                {"tool": "update_sketch", "arguments": {"sketch": sketch}},
                {"tool": "update_feature_parameters", "arguments": {"feature_id": "block", "parameters": {"length": height}}},
                {"tool": "update_datum", "arguments": {"definition_id": "block", "datum": datum}}]})
        sketch = next(row for row in project["sketches"] if row["sketch_id"] == "block-profile")
        target = next(row for row in project["sketches"] if row["sketch_id"] == "section-profile")
        current, _, _ = assert_resolved(api, project, target, sketch, height, source=identity, label=f"stage-{index}")
        assert current["source"] == identity
        assert (sketch["created_at"], target["created_at"], project["features"][0]["created_at"]) == creation
        assert_history(api, project, old)
        old.update(historical_state(api, project))
    for index, plane_z in enumerate([1, 2, 3, 2]):
        datum = copy.deepcopy(next(row for row in project["part_definitions"] if row["definition_id"] == "block")["datums"][0])
        datum["pose"]["translation_mm"][2] = plane_z
        project = change(api["client"], api["url"], project, "update_datum", {"definition_id": "block", "datum": datum})
        target = next(row for row in project["sketches"] if row["sketch_id"] == "section-profile")
        current, _, _ = assert_resolved(api, project, target, sketch, 4, source=identity, label=f"plane-only-{index}")
        assert current["source"] == identity
        assert_history(api, project, old)
        old.update(historical_state(api, project))
    context = {}
    warm = cad.build_geometry(project, api["path"] / "warm-cad", projection_context=context)
    assert warm["status"] == "success" and "block" not in warm["recomputed_feature_ids"]
    cached, _, _ = resolved_section(project, target, identity, context)
    assert cached["source"] == identity
    assert cached["geometry"] == current["geometry"]
    write_json(api["path"] / "warm-cache.json", {"source": cached["source"], "geometry": cached["geometry"],
        "recomputed_feature_ids": warm["recomputed_feature_ids"], "design_version": warm["design_version"]})
    payload, output = api["path"] / "fresh-project.json", api["path"] / "fresh-result.json"
    write_json(payload, {"project": project, "source": identity})
    code = '''
import hashlib,json,math,sys
from pathlib import Path
import cadquery as cq
from OCP.BRepAlgoAPI import BRepAlgoAPI_Check
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
from app import cad,topology
from app.sketch_section import resolve_circle_section
from app.sketch_projection import _live_context
from OCP.Bnd import Bnd_Box
from OCP.BRepBndLib import BRepBndLib
data=json.loads(Path(sys.argv[1]).read_text());project=data["project"]
directory=Path(sys.argv[2]);geometry=cad.build_geometry(project,directory)
assert geometry["status"]=="success"
_,context=_live_context(project,"block")
target=next(row for row in project["sketches"] if row["sketch_id"]=="section-profile")
result=resolve_circle_section(project,target,data["source"],context["shapes"]["block"],context["datums"],context["step_sources"],operation_id="section-source-operation")
assert result["source"]==data["source"] and result["source"]["endpoint_source_keys"]==[]
status,edge=topology.resolve(result["shape"],"edge",result["source"]["component_source_key"])
assert status=="unique" and edge.isSame(result["edge"])
assert topology.describe(result["shape"],edge.Vertices()[0])["source_status"]=="untracked"
face=cq.Face.makeFromWires(cq.Wire.assembleEdges([edge]));builder=BRepPrimAPI_MakePrism(face.wrapped,cq.Vector(0,0,1).wrapped,True)
thin=cq.Shape.cast(builder.Shape());step=directory/"section-thin.step";cq.exporters.export(thin,str(step))
root_expected=cq.Solid.makeCylinder(8,4);thin_expected=cq.Solid.makeCylinder(8,1,cq.Vector(0,0,2))
rows=[]
for kind,actual,expected in [("root_memory",context["shapes"]["block"],root_expected),("root_STEP",cq.importers.importStep(str(directory/"model.step")).val(),root_expected),("thin_memory",thin,thin_expected),("thin_STEP",cq.importers.importStep(str(step)).val(),thin_expected)]:
 assert BRepCheck_Analyzer(actual.wrapped).IsValid() and BRepAlgoAPI_Check(actual.wrapped,False,True).IsValid() and len(actual.Solids())==1
 differences=[actual.cut(expected).Volume(),expected.cut(actual).Volume()];assert all(math.isfinite(v) for v in differences) and max(differences)<=1e-8
 box_a=Bnd_Box();box_b=Bnd_Box();BRepBndLib.AddOptimal_s(actual.wrapped,box_a,False,False);BRepBndLib.AddOptimal_s(expected.wrapped,box_b,False,False)
 errors=[abs(a-b) for a,b in zip(box_a.Get(),box_b.Get())];assert all(math.isfinite(v) for v in errors) and max(errors)<=1e-9
 rows.append({"kind":kind,"bidirectional_difference_mm3":differences,"bbox_errors_mm":errors})
Path(sys.argv[3]).write_text(json.dumps({"design_version":geometry["design_version"],"source":result["source"],"geometry":result["geometry"],"provenance":result["provenance"],"results":rows,"root_STEP_sha256":hashlib.sha256((directory/"model.step").read_bytes()).hexdigest(),"thin_STEP_sha256":hashlib.sha256(step.read_bytes()).hexdigest()}))
'''
    completed = subprocess.run([sys.executable, "-c", code, str(payload), str(api["path"] / "fresh-cad"), str(output)],
                               cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, timeout=60)
    (api["path"] / "fresh-process.stdout.txt").write_text(completed.stdout + completed.stderr)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    fresh = json.loads(output.read_text())
    assert fresh["design_version"] == project["current_version"] and fresh["source"] == identity
    assert fresh["geometry"] == current["geometry"]
    exported = api["client"].get(f"{api['url']}/export/json?version={project['current_version']}")
    assert exported.status_code == 200
    response = api["client"].post("/api/v1/projects/imports/json", json=exported.json())
    assert response.status_code == 200, response.text
    imported = response.json()
    reopened_env = {**api, "url": f"/api/v1/projects/{imported['id']}"}
    reopened_sketch = next(row for row in imported["sketches"] if row["sketch_id"] == "block-profile")
    reopened_target = next(row for row in imported["sketches"] if row["sketch_id"] == "section-profile")
    reopened, _, _ = assert_resolved(reopened_env, imported, reopened_target, reopened_sketch, 4, source=identity, label="json-reopened")
    assert reopened["source"] == identity
    assert_history(api, project, old)


@pytest.mark.parametrize(("plane", "origin", "center", "reverse", "datum_origin", "quaternion"), [
    ("XY", [3, 4, 5], [2, -1], True, [7, -2, 3], [1 + 2e-9, 0, 0, 0]),
    ("XZ", [7, -2, 4], [-1, 3], False, [8, -4, 2], [math.sqrt(.5), 0, 0, math.sqrt(.5)]),
    ("YZ", [1, 3, 4], [2, -1], False, [3, 2, 7], [0, math.sqrt(.5), 0, math.sqrt(.5)]),
], ids=["reverse-antiparallel-near-unit", "XZ", "YZ"])
def test_section_uses_complete_effective_plane_origin_reverse_near_unit_and_instance_placement(api, plane, origin, center, reverse, datum_origin, quaternion):
    project, sketch = root(api, reverse=reverse, origin=origin, center=center, plane=plane)
    project, _, _ = add_plane(api, project, datum_origin, quaternion)
    project, target = save_target(api, project, [.5, -1, .25])
    first, _, _ = assert_resolved(api, project, target, sketch, 4, reverse, label="unplaced")
    angle = math.radians(41)
    scale = math.sin(angle / 2) / math.sqrt(14)
    pose = {"translation_mm": [11, -7, 3], "rotation_xyzw": [scale, 2 * scale, 3 * scale, math.cos(angle / 2)]}
    project = change(api["client"], api["url"], project, "update_part_instance_pose", {"instance_id": "block", "pose": pose})
    current, native, _ = assert_resolved(api, project, target, sketch, 4, reverse, first["source"], "placed")
    assert current["source"] == first["source"] and current["geometry"] == first["geometry"]
    root_expected = reference_material(sketch, 4, reverse=reverse)
    pivot = cq.Vector(*precise_bbox(root_expected)[:3])
    transform = gp_Trsf()
    transform.SetRotation(gp_Quaternion(*pose["rotation_xyzw"]))
    rotated_pivot = pivot.transform(cq.Matrix(transform))
    transform.SetTranslationPart(gp_Vec(*(cq.Vector(*pose["translation_mm"]) + pivot - rotated_pivot).toTuple()))
    world = topology.transform(current["shape"], transform)
    status, world_edge = topology.resolve(world, "edge", current["source"]["component_source_key"])
    assert status == "unique" and world_edge in world.Edges()
    plane_frame = independent_plane(project, target)
    thin = thin_section(current["edge"], plane_frame.zDir)
    placed_thin = topology.transform(thin, transform)
    curve = BRepAdaptor_Curve(current["edge"].wrapped)
    root_frame = plane_for(sketch)
    base = root_frame.toWorldCoords((*sketch["entities"][0]["center"], 0))
    section_center = base + root_frame.zDir * ((plane_frame.origin - base).dot(plane_frame.zDir) / root_frame.zDir.dot(plane_frame.zDir))
    independent_thin = cq.Solid.makeCylinder(8, 1, section_center, plane_frame.zDir)
    expected_placed = independent_thin.translate(tuple(-v for v in pivot.toTuple()))
    expected_placed = expected_placed.rotate((0, 0, 0), (1, 2, 3), 41)
    expected_placed = expected_placed.translate(tuple(a + b for a, b in zip(pivot.toTuple(), pose["translation_mm"])))
    record = assert_material(placed_thin, expected_placed)
    write_json(api["path"] / "placed-section-material.json", {"source": current["source"], "pose": pose,
        "result": record, "world_circle": {"center_mm": BRepAdaptor_Curve(world_edge.wrapped).Circle().Location().Coord(),
        "axis": BRepAdaptor_Curve(world_edge.wrapped).Circle().Axis().Direction().Coord()}})


@pytest.mark.parametrize("failure", ["missing-root", "missing-face", "ambiguous-face", "cap-face", "creator", "definition", "self-source",
                                      "missing-datum", "invalid-datum", "attached-datum", "foreign-definition"])
def test_section_missing_ambiguous_or_changed_author_and_invalid_independent_datum_refuse_without_writing(api, failure):
    project, _ = root(api)
    project, _, _ = add_plane(api, project)
    project, target = save_target(api, project)
    _, context = _live_context(project, "block")
    source = section_source(project, context["shapes"]["block"])
    context = {**context, "shapes": dict(context["shapes"]), "datums": copy.deepcopy(context["datums"])}
    altered = copy.deepcopy(project)
    if failure == "missing-root":
        context["shapes"]["block"] = None
    elif failure == "missing-face":
        source["source_face_key"] = topology.source_key("missing")
    elif failure == "ambiguous-face":
        shape = topology.copy(context["shapes"]["block"])
        status, face = topology.resolve(shape, "face", source["source_face_key"])
        assert status == "unique"
        entries = dict(topology.entries(shape))
        entries[face] = (entries[face][0], True)
        context["shapes"]["block"] = topology.attach(shape, entries)
        assert topology.resolve(shape, "face", source["source_face_key"]) == ("ambiguous", None)
    elif failure == "cap-face":
        cap = next(face for face in context["shapes"]["block"].Faces() if face.geomType() == "PLANE")
        source["source_face_key"] = topology.describe(context["shapes"]["block"], cap)["source_keys"][0]
    elif failure == "creator":
        source["source_feature_created_at"] += "-other"
    elif failure == "definition":
        altered["part_definitions"] = []
    elif failure == "self-source":
        target = {**next(row for row in project["sketches"] if row["sketch_id"] == "block-profile"),
                  "datum_definition_id": "block", "datum_id": "section-plane"}
    elif failure == "missing-datum":
        context["datums"].pop(("block", "section-plane"))
    elif failure == "invalid-datum":
        context["datums"][("block", "section-plane")]["status"] = "invalid"
    elif failure == "attached-datum":
        context["datums"][("block", "section-plane")]["topology_source"] = {"source_key": source["source_face_key"]}
    else:
        target = {**target, "datum_definition_id": "other-definition"}
    old = historical_state(api, project)
    raw = api["client"].app.state.service.store.load_raw(project["id"])
    with pytest.raises(cad.GeometryFailure) as rejected:
        resolved_section(altered, target, source, context)
    assert "section" in str(rejected.value)
    assert api["client"].app.state.service.store.load_raw(project["id"]) == raw
    assert_history(api, project, old)
    write_json(api["path"] / "author-datum-rejection.json", {"case": failure, "error": str(rejected.value),
               "design_version": project["current_version"], "source": source})


@pytest.mark.parametrize(("case", "origin", "quaternion"), [
    ("bottom-common", [0, 0, 0], [0, 0, 0, 1]), ("top-common", [0, 0, 4], [0, 0, 0, 1]),
    ("outside-bottom", [0, 0, -1], [0, 0, 0, 1]), ("outside-top", [0, 0, 5], [0, 0, 0, 1]),
    ("near-cap", [0, 0, .5e-9], [0, 0, 0, 1]),
    ("ellipse", [0, 0, 2], [math.sin(math.radians(1)), 0, 0, math.cos(math.radians(1))]),
    ("edge-on", [0, 0, 2], [0, math.sqrt(.5), 0, math.sqrt(.5)]),
    ("tangent-seam", [8, 0, 2], [0, math.sqrt(.5), 0, math.sqrt(.5)]),
], ids=lambda value: value if isinstance(value, str) else None)
def test_actual_cap_common_outside_tilt_ellipse_edge_on_and_tangent_sections_never_gain_a_circle_identity(api, case, origin, quaternion):
    project, _ = root(api)
    project, _, frame = add_plane(api, project, origin, quaternion)
    project, target = save_target(api, project)
    _, context = _live_context(project, "block")
    native = context["shapes"]["block"]
    source = section_source(project, native)
    _, actual, record = inspect_section(native, frame, api["path"] / "rejected-actual-builder.json")
    if case.startswith("outside"):
        assert record["edge_count"] == 0
    elif case == "ellipse":
        assert record["edge_count"] == 1 and record["edges"][0]["geometry_type"] == "ELLIPSE"
    elif case.endswith("common"):
        assert record["edge_count"] == 1 and record["edges"][0]["is_root_edge"]
    elif case in ("edge-on", "tangent-seam"):
        assert actual.Edges() and all(edge.geomType() == "LINE" for edge in actual.Edges())
    old = historical_state(api, project)
    current = api["client"].app.state.service.store.load_raw(project["id"])
    with pytest.raises(cad.GeometryFailure, match="unsupported_section_plane") as rejected:
        resolved_section(project, target, source, context)
    assert api["client"].app.state.service.store.load_raw(project["id"]) == current
    assert_history(api, project, old)
    write_json(api["path"] / "geometric-section-rejection.json", {"case": case, "error": str(rejected.value),
               "source": source, "design_version": project["current_version"], "actual_builder": record})


@pytest.mark.parametrize("extra", ["isolated-vertex", "same-circle-face"])
def test_actual_section_member_guard_refuses_extra_real_shapes_from_a_faulted_builder(api, monkeypatch, extra):
    from app import sketch_section
    project, _ = root(api)
    project, _, frame = add_plane(api, project)
    project, target = save_target(api, project)
    _, context = _live_context(project, "block")
    native = context["shapes"]["block"]
    source = section_source(project, native)
    original = sketch_section.BRepAlgoAPI_Section
    observed = {}

    class FaultedBuilder:
        def __init__(self, *args):
            self.builder = original(*args)

        def __getattr__(self, name):
            return getattr(self.builder, name)

        def Shape(self):
            section = cq.Shape.cast(self.builder.Shape())
            assert len(section.Edges()) == len(section.Vertices()) == 1
            addition = (cq.Vertex.makeVertex(20, 0, 2) if extra == "isolated-vertex" else
                        cq.Face.makeFromWires(cq.Wire.assembleEdges(section.Edges())))
            result = cq.Compound.makeCompound([section, addition])
            assert result.isValid()
            observed.update(edge_count=len(result.Edges()), vertex_count=len(result.Vertices()), face_count=len(result.Faces()),
                            actual_builder_done=self.builder.IsDone(), extra=extra)
            return result.wrapped

    monkeypatch.setattr(sketch_section, "BRepAlgoAPI_Section", FaultedBuilder)
    old = historical_state(api, project)
    current = api["client"].app.state.service.store.load_raw(project["id"])
    with pytest.raises(cad.GeometryFailure, match="invalid_section_curve") as rejected:
        resolved_section(project, target, source, context)
    assert observed["actual_builder_done"]
    assert api["client"].app.state.service.store.load_raw(project["id"]) == current
    assert_history(api, project, old)
    write_json(api["path"] / "extra-member-rejection.json", {"fault_injection": observed, "error": str(rejected.value), "source": source})


@pytest.mark.parametrize("fault", ["missing-generated", "false-ancestor", "extra-untracked-seam-contributor", "modified-side"])
def test_formal_section_provenance_requires_generated_and_ancestor_and_keeps_untracked_contributors(api, monkeypatch, fault):
    from app import sketch_section
    project, _ = root(api)
    project, _, _ = add_plane(api, project)
    project, target = save_target(api, project)
    _, context = _live_context(project, "block")
    native = context["shapes"]["block"]
    source = section_source(project, native)
    _, side = topology.resolve(native, "face", source["source_face_key"])
    seam = next(edge for edge in native.Edges() if edge.geomType() == "LINE")
    assert topology.describe(native, seam)["source_status"] == "untracked"
    original = sketch_section.BRepAlgoAPI_Section
    observed = {}

    class FaultedHistory:
        def __init__(self, *args):
            self.builder = original(*args)

        def __getattr__(self, name):
            return getattr(self.builder, name)

        def Generated(self, parent):
            if fault == "missing-generated" and parent.IsSame(side.wrapped):
                observed["mutated_relation"] = "Generated(side) empty"
                return TopTools_ListOfShape()
            rows = self.builder.Generated(parent)
            if fault == "extra-untracked-seam-contributor" and parent.IsSame(seam.wrapped):
                mutated = TopTools_ListOfShape()
                for item in topology._history_shapes(rows):
                    mutated.Append(item)
                mutated.Append(cq.Shape.cast(self.builder.Shape()).Edges()[0].wrapped)
                observed["mutated_relation"] = "Generated(untracked seam) also contains actual new Circle"
                return mutated
            return rows

        def Modified(self, parent):
            if fault == "modified-side" and parent.IsSame(side.wrapped):
                rows = TopTools_ListOfShape()
                rows.Append(cq.Shape.cast(self.builder.Shape()).Edges()[0].wrapped)
                observed["mutated_relation"] = "Modified(side) contains actual new Circle"
                return rows
            return self.builder.Modified(parent)

        def HasAncestorFaceOn1(self, edge, face):
            if fault == "false-ancestor":
                observed["mutated_relation"] = "HasAncestorFaceOn1 false"
                return False
            return self.builder.HasAncestorFaceOn1(edge, face)

    monkeypatch.setattr(sketch_section, "BRepAlgoAPI_Section", FaultedHistory)
    old = historical_state(api, project)
    current = api["client"].app.state.service.store.load_raw(project["id"])
    with pytest.raises(cad.GeometryFailure, match="ambiguous_section_provenance") as rejected:
        resolved_section(project, target, source, context)
    assert "mutated_relation" in observed
    assert api["client"].app.state.service.store.load_raw(project["id"]) == current
    assert_history(api, project, old)
    write_json(api["path"] / "formal-provenance-rejection.json", {"fault_injection": {"case": fault, **observed},
               "error": str(rejected.value), "source": source, "untracked_seam": topology.describe(native, seam)})


@pytest.mark.parametrize("author", ["feature", "profile", "target"])
def test_recreated_authors_cannot_reuse_actual_side_or_section_component_identity(api, author):
    project, sketch = root(api)
    project, _, _ = add_plane(api, project)
    project, target = save_target(api, project)
    first, _, _ = resolved_section(project, target)
    identity, old_key = first["source"], first["source"]["component_source_key"]
    old = historical_state(api, project)
    if author == "target":
        project = change(api["client"], api["url"], project, "delete_sketch", {"sketch_id": "section-profile"})
        project, fresh_target = save_target(api, project)
        assert fresh_target["created_at"] != target["created_at"]
        with pytest.raises(cad.GeometryFailure, match="invalid_section_target"):
            resolved_section(project, target, identity)
        fresh, _, _ = resolved_section(project, fresh_target, identity)
        assert fresh["source"]["component_source_key"] != old_key
        assert topology.resolve(fresh["shape"], "edge", old_key) == ("missing", None)
    elif author == "feature":
        project = change(api["client"], api["url"], project, "delete_sketch", {"sketch_id": "section-profile"})
        project = change(api["client"], api["url"], project, "apply_design_changes", {
            "idempotency_key": "recreate-section-root", "changes": [
                {"tool": "delete_feature", "arguments": {"feature_id": "block", "confirm": True}},
                {"tool": "create_feature", "arguments": {"feature": {
                    "feature_id": "block", "name": "重建来源", "type": "extrude", "depends_on": [],
                    "parameters": {"sketch_id": "block-profile", "length": 4, "reverse": False}}}}]})
        definition = next(row for row in project["part_definitions"] if row["definition_id"] == "block")
        if not any(row["datum_id"] == "section-plane" for row in definition["datums"]):
            project, _, _ = add_plane(api, project)
        project, fresh_target = save_target(api, project)
        with pytest.raises(cad.GeometryFailure, match="invalid_section_source"):
            resolved_section(project, fresh_target, identity)
        fresh, native, _ = resolved_section(project, fresh_target)
        assert fresh["source"]["source_feature_created_at"] != identity["source_feature_created_at"]
        assert topology.resolve(native, "face", identity["source_face_key"]) == ("missing", None)
    else:
        alternate = copy.deepcopy(sketch)
        alternate.update(sketch_id="alternate-profile", name="临时来源")
        alternate.pop("created_at")
        project = change(api["client"], api["url"], project, "create_sketch", {"sketch": alternate})
        project = change(api["client"], api["url"], project, "update_feature_parameters", {
            "feature_id": "block", "parameters": {"sketch_id": "alternate-profile"}})
        project = change(api["client"], api["url"], project, "delete_sketch", {"sketch_id": "block-profile"})
        recreated = copy.deepcopy(sketch)
        recreated.pop("created_at")
        project = change(api["client"], api["url"], project, "create_sketch", {"sketch": recreated})
        project = change(api["client"], api["url"], project, "update_feature_parameters", {
            "feature_id": "block", "parameters": {"sketch_id": "block-profile"}})
        with pytest.raises(cad.GeometryFailure, match="missing_section_source"):
            resolved_section(project, target, identity)
        fresh, native, _ = resolved_section(project, target)
        assert fresh["source"]["source_feature_created_at"] == identity["source_feature_created_at"]
        assert topology.resolve(native, "face", identity["source_face_key"]) == ("missing", None)
    assert fresh["source"]["component_source_key"] != old_key
    assert_history(api, project, old)
    write_json(api["path"] / "creation-identity.json", {"author": author, "original": identity, "recreated": fresh["source"],
               "old_component_missing": topology.resolve(fresh["shape"], "edge", old_key)[0], "design_version": project["current_version"]})


def test_actual_closed_face_division_splits_section_at_a_new_seam_and_refuses_old_single_circle_identity(api):
    project, _ = root(api)
    project, _, frame = add_plane(api, project)
    project, target = save_target(api, project)
    _, context = _live_context(project, "block")
    native = topology.copy(context["shapes"]["block"])
    source = section_source(project, native)
    status, side = topology.resolve(native, "face", source["source_face_key"])
    assert status == "unique"
    division = ShapeUpgrade_ShapeDivideClosed(native.wrapped)
    division.SetNbSplitPoints(1)
    assert division.Perform()
    history = division.GetContext().History()
    split = topology.history(cq.Shape.cast(division.Result()), [native], history)
    descendants = [cq.Shape.cast(item) for item in topology._history_shapes(history.Modified(side.wrapped))]
    old_status, _ = topology.resolve(split, "face", source["source_face_key"])
    _, section, record = inspect_section(split, frame, api["path"] / "split-section-builder.json")
    expected = cq.Solid.makeCylinder(8, 4)
    boxes = []
    for shape in (split, expected):
        box = Bnd_Box()
        BRepBndLib.AddOptimal_s(shape.wrapped, box, False, False)
        padded, gap = list(box.Get()), box.GetGap()
        box.SetGap(0)
        boxes.append({"padded_mm": padded, "box_gap_mm": gap, "without_box_gap_mm": list(box.Get())})
    # AddOptimal gives this formally divided cylinder a 1e-7 envelope despite GetGap0.
    # Measure exact analytic circles and only demonstrably two-pole degree-one nonrational seams.
    points = []
    boundary_records = []
    for edge in split.Edges():
        curve = BRepAdaptor_Curve(edge.wrapped)
        first, last = curve.FirstParameter(), curve.LastParameter()
        parameters = [first, last]
        boundary_record = {"type": edge.geomType(), "range": [first, last]}
        boundary_records.append(boundary_record)
        if curve.GetType() == GeomAbs_Circle:
            circle = curve.Circle()
            x, y = circle.Position().XDirection().Coord(), circle.Position().YDirection().Coord()
            for axis in range(3):
                if math.hypot(x[axis], y[axis]) > 1e-15:
                    for base in (math.atan2(y[axis], x[axis]), math.atan2(y[axis], x[axis]) + math.pi):
                        parameters.extend(base + turn * 2 * math.pi for turn in range(-2, 3)
                                          if first <= base + turn * 2 * math.pi <= last)
        elif curve.GetType() == GeomAbs_BSplineCurve:
            spline = curve.BSpline()
            boundary_record.update(degree=spline.Degree(), pole_count=spline.NbPoles(), rational=spline.IsRational(),
                poles=[spline.Pole(index).Coord() for index in range(1, spline.NbPoles() + 1)],
                weights=[spline.Weight(index) for index in range(1, spline.NbPoles() + 1)])
            write_json(api["path"] / "split-boundary-curves.json", boundary_records)
            assert spline.Degree() == 1 and spline.NbPoles() == 2 and not spline.IsRational()
            assert abs(first - spline.FirstParameter()) <= 1e-12 and abs(last - spline.LastParameter()) <= 1e-12
        else:
            assert curve.GetType() == GeomAbs_Line
        points.extend(curve.Value(parameter).Coord() for parameter in parameters)
    boundary_bbox = [min(point[axis] for point in points) for axis in range(3)] + [max(point[axis] for point in points) for axis in range(3)]
    bbox_errors = [abs(a - b) for a, b in zip(boundary_bbox, precise_bbox(expected))]
    differences = [split.cut(expected).Volume(), expected.cut(split).Volume()]
    audit = {"original_side_source": topology.describe(native, side),
        "old_face_status": old_status, "modified": [{"shape_type": item.ShapeType(), "member": item in split.Faces()} for item in descendants],
        "split_face_count": len(split.Faces()), "split_cylinder_count": sum(face.geomType() == "CYLINDER" for face in split.Faces()),
        "material": {"bidirectional_difference_mm3": differences, "volume_mm3": split.Volume(), "bbox_errors_mm": bbox_errors},
        "negative_fixture_add_optimal_envelope": boxes, "actual_analytic_boundary_bbox_mm": boundary_bbox,
        "actual_boundary_curves": boundary_records}
    write_json(api["path"] / "split-source-history.json", audit)
    assert BRepCheck_Analyzer(split.wrapped).IsValid() and BRepAlgoAPI_Check(split.wrapped, False, True).IsValid()
    assert len(split.Solids()) == 1 and abs(split.Volume() - expected.Volume()) <= 1e-8
    assert max(differences) <= 1e-8 and all(math.isfinite(value) for value in differences)
    assert max(bbox_errors) <= 1e-9 and all(math.isfinite(value) for value in bbox_errors)
    assert len(section.Edges()) == 2 and all(edge.geomType() == "CIRCLE" and not edge.IsClosed() for edge in section.Edges())
    assert old_status == "ambiguous"
    altered = {**context, "shapes": {**context["shapes"], "block": split}}
    old = historical_state(api, project)
    with pytest.raises(cad.GeometryFailure, match="ambiguous_section_source") as rejected:
        resolved_section(project, target, source, altered)
    assert_history(api, project, old)
    write_json(api["path"] / "split-section-rejection.json", {"source": source, "error": str(rejected.value), "actual_builder": record})
