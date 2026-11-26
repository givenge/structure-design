"""Typed elliptic Section: public request, native ELLIPSE and canonical UV authority."""

import copy
import math
from pathlib import Path

import pytest

from app import topology
from app.cad import build_geometry
from app.domain import Datum, Project, Sketch
from app.sketch_projection import resolve_projected_sketch
from app.sketch_section import resolve_ellipse_section, section_component_key
from app.sketch_solver import preview_sketch, solve_sketch
from app.service import PreviewSketchArguments, SketchEllipseSectionRequest

from test_sketch_circular_projection_runtime import CREATED, root_project, target


RADIUS = 8
TILT = 20


def oblique_datum(z):
    return Datum(datum_id="top", name="斜截面", kind="plane",
                 pose={"translation_mm": [0, 0, z],
                       "rotation_xyzw": [math.sin(math.radians(TILT) / 2), 0, 0, math.cos(math.radians(TILT) / 2)]})


def native_project(tmp_path, height=2 * RADIUS):
    project = root_project(tmp_path, radius=RADIUS, datum=oblique_datum(height / 2))
    project["features"][0]["parameters"]["length"] = height
    geometry = build_geometry(project, tmp_path / f"geometry-{height}")
    assert geometry["status"] == "success", geometry["diagnostics"]
    project["geometry"] = geometry
    return project


def cylinder_face(project):
    rows = [row for row in project["geometry"]["parts"][0]["topology_refs"]
            if row["kind"] == "face" and row["geometry_type"] == "CYLINDER"]
    assert len(rows) == 1 and rows[0]["source_status"] == "unique" and len(rows[0]["source_keys"]) == 1
    return rows[0]


def ellipse_request(project):
    face = cylinder_face(project)
    return {"definition_id": "native", "source_feature_id": "root", "part_id": "root",
            "reference_id": face["reference_id"], "fingerprint": face["fingerprint"],
            "design_version": project["current_version"], "entity_id": "section-ellipse",
            "constraint_id": "ellipse-section", "curve_type": "ellipse"}


def proposal(project, request=None):
    result = preview_sketch({"project": project, "sketch": target(), "source_version": project["current_version"],
                             "section_request": request or ellipse_request(project)})
    assert "error" not in result, result
    assert result["report"]["status"] == "fully_constrained"
    assert result["report"]["degrees_of_freedom"] == 0
    assert result["entities"] == result["sketch"]["entities"]
    return result


def test_typed_ellipse_preview_is_native_full_section_with_canonical_uv(tmp_path):
    project = native_project(tmp_path)
    result = proposal(project)
    entity = result["entities"][0]
    major = RADIUS / math.cos(math.radians(TILT))
    assert entity == {"entity_id": "section-ellipse", "type": "ellipse", "center": [0, 0],
                      "major_radius": pytest.approx(major, abs=1e-9), "minor_radius": pytest.approx(RADIUS, abs=1e-9),
                      "rotation_degrees": pytest.approx(90, abs=1e-9), "construction": True}
    sketch, relation = result["sketch"], result["sketch"]["constraints"][0]
    source = relation["section_source"]
    assert relation["kind"] == "model_section" and "projection_source" not in relation
    assert source["curve_type"] == "ellipse" and source["endpoint_source_keys"] == []
    assert source["source_face_key"] == cylinder_face(project)["source_keys"][0]
    assert source["component_source_key"] == section_component_key(sketch, source, relation["constraint_id"], curve_type="ellipse")
    assert source["component_source_key"] != source["source_face_key"]
    assert source["component_source_key"] != section_component_key(sketch, source, relation["constraint_id"])

    saved = copy.deepcopy(project)
    saved["sketches"].append(sketch)
    Project.model_validate(saved)
    from app.sketch_projection import _live_context
    _, context = _live_context(saved, "root")
    section = resolve_ellipse_section(saved, sketch, source, context["shapes"]["root"], context["datums"],
                                      context["step_sources"], operation_id=relation["constraint_id"])
    curve = section["edge"].wrapped
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    adaptor = BRepAdaptor_Curve(curve)
    assert section["edge"].geomType() == "ELLIPSE" and section["edge"].IsClosed()
    assert abs(adaptor.LastParameter() - adaptor.FirstParameter() - math.tau) <= 1e-12
    assert math.dist(adaptor.Ellipse().Location().Coord(), [0, 0, RADIUS]) <= 1e-9
    assert topology.describe(section["shape"], section["edge"].Vertices()[0])["source_status"] == "untracked"
    resolved = resolve_projected_sketch(saved, sketch, context["shapes"], context["datums"], context["step_sources"])
    report, _, edges = solve_sketch(resolved, return_entity_edges=True)
    assert report["status"] == "fully_constrained" and report["degrees_of_freedom"] == 0 and len(edges) == 1
    assert edges["section-ellipse"].geomType() == "ELLIPSE"
    assert preview_sketch({"project": project, "sketch": sketch, "source_version": 1})["sketch"] == sketch


def test_ellipse_section_rejects_clipped_mixed_and_coplanar_topology(tmp_path):
    project = native_project(tmp_path, height=4)
    result = preview_sketch({"project": project, "sketch": target(), "source_version": project["current_version"],
                             "section_request": ellipse_request(project)})
    assert result["error"] == "invalid_section_curve: actual Section must contain exactly one valid complete Ellipse"
    parallel = copy.deepcopy(project)
    parallel["part_definitions"][0]["datums"][0]["pose"]["rotation_xyzw"] = [0, 0, 0, 1]
    request = ellipse_request(parallel)
    result = preview_sketch({"project": parallel, "sketch": target(), "source_version": parallel["current_version"],
                             "section_request": request})
    assert "invalid_section_curve" in result["error"]


def test_ellipse_source_cannot_be_relabelled_as_circle_or_have_forged_component_identity(tmp_path):
    project = native_project(tmp_path)
    result = proposal(project)
    sketch, source = result["sketch"], result["sketch"]["constraints"][0]["section_source"]
    with pytest.raises(ValueError):
        Sketch.model_validate({**sketch, "constraints": [{**sketch["constraints"][0],
            "section_source": {**source, "curve_type": "circle"}}]})
    forged = copy.deepcopy(sketch)
    forged["constraints"][0]["section_source"]["component_source_key"] = section_component_key(
        forged, source, "ellipse-section", curve_type="circle")
    repeat = preview_sketch({"project": project, "sketch": forged, "source_version": project["current_version"]})
    assert "invalid_projection_selection" in repeat["error"]


def test_preview_arguments_expose_typed_ellipse_request_without_relaxing_circle_request():
    request = {"source_feature_id": "root", "part_id": "root", "reference_id": "brep_" + "a" * 64,
               "fingerprint": "a" * 64, "design_version": 1, "entity_id": "ellipse", "constraint_id": "relation",
               "definition_id": "native"}
    sketch = {"sketch_id": "linked", "name": "关联草图", "plane": "XY", "origin": [0, 0, 0],
              "entities": [{"entity_id": "draft", "type": "point", "position": [0, 0], "construction": True}],
              "constraints": [], "created_at": CREATED, "modified_at": CREATED}
    parsed = PreviewSketchArguments.model_validate({"sketch": sketch, "section": {**request, "curve_type": "ellipse"}})
    assert isinstance(parsed.section, SketchEllipseSectionRequest)
    assert parsed.section.curve_type == "ellipse"
    PreviewSketchArguments.model_validate({"sketch": sketch, "section": request})
    with pytest.raises(ValueError):
        PreviewSketchArguments.model_validate({"sketch": sketch, "section": {**request, "curve_type": "circle"}})
