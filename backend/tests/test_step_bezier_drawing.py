"""STEP's exact spline encoding retains same-revision Bezier drawing references."""

import copy
import json
from hashlib import sha256

import cadquery as cq
import pytest
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
from OCP.GCPnts import GCPnts_AbscissaPoint

from app import cad, drawing


def reference_project(shape, kind):
    signature, descriptor = (cad._face_topology_signature(shape) if kind == "face"
                             else cad._edge_topology_signature(shape))
    reference = {**descriptor, "kind": kind, "reference_id": "bezier-reference", "design_version": 1,
                 "selectable": True, "fingerprint": sha256(signature.encode()).hexdigest(),
                 "point_mm": cad._topology_point(shape.Center() if kind == "face" else shape.positionAt(0.5))}
    boundary_refs = [{"kind": "edge", "design_version": 1,
                      "fingerprint": sha256(cad._edge_topology_signature(edge)[0].encode()).hexdigest()}
                     for edge in shape.Edges()] if kind == "face" else []
    return {"current_version": 1, "geometry": {"design_version": 1, "parts": [{"part_id": "bezier", "topology_refs": [reference, *boundary_refs]}]},
            "drawing_annotations": [{"annotation_id": "position", "brep_part_id": "bezier",
                                     "brep_reference_id": "bezier-reference", "brep_design_version": 1}]}, reference


@pytest.mark.parametrize("kind", ["edge", "face"])
def test_trimmed_translated_bezier_step_maps_once_and_rejects_coincident_copies(tmp_path, kind):
    curve = cq.Edge.makeBezier([cq.Vector(0, 0, 0), cq.Vector(2, 3, 0), cq.Vector(4, 0, 0)])
    edge = cq.Edge(BRepBuilderAPI_MakeEdge(curve._geomAdaptor().Bezier(), 0.1, 0.9).Edge())
    edge = edge.translate((7, -5, 2))
    shape = edge
    if kind == "face":
        start, end = edge.startPoint(), edge.endPoint()
        top_left, top_right = cq.Vector(start.x, 1, 2), cq.Vector(end.x, 1, 2)
        wire = cq.Wire.assembleEdges([edge, cq.Edge.makeLine(end, top_right),
                                      cq.Edge.makeLine(top_right, top_left), cq.Edge.makeLine(top_left, start)])
        shape = cq.Face.makeFromWires(wire)
    assert shape.isValid()
    project, reference = reference_project(shape, kind)
    original = copy.deepcopy(project)
    path = tmp_path / f"bezier-{kind}.step"
    cq.exporters.export(shape, str(path))
    step_bytes = path.read_bytes()
    restored = cq.importers.importStep(str(path)).val()
    candidates = restored.Faces() if kind == "face" else restored.Edges()
    assert len(candidates) == 1
    actual = candidates[0]
    signature_fn = cad._face_topology_signature if kind == "face" else cad._edge_topology_signature
    assert sha256(signature_fn(actual)[0].encode()).hexdigest() != reference["fingerprint"]
    edges = actual.Edges() if kind == "face" else [actual]
    assert any(item.geomType() == "BSPLINE" for item in edges)
    if kind == "edge":
        lengths = [GCPnts_AbscissaPoint.Length_s(item._geomAdaptor(), 1e-12) for item in (actual, shape)]
        assert lengths[0] == pytest.approx(lengths[1], rel=1e-9)
        assert actual.distance(cq.Vertex.makeVertex(*reference["point_mm"])) < 1e-7
    else:
        assert actual.Area() == pytest.approx(shape.Area(), rel=1e-9)
    pages, statuses = drawing._step_brep_annotation_pages(project, restored)
    assert len(pages) == 1 and pages[0]["reference"] == reference
    assert statuses == {"position": "同版 STEP 唯一映射，已生成位置引线"}
    duplicate = cq.Compound.makeCompound([actual, actual.copy()])
    pages, statuses = drawing._step_brep_annotation_pages(project, duplicate)
    assert pages == [] and statuses == {"position": "仅来源索引：同版 STEP 中有多个相同 B-rep 面/边"}
    historical = {**project, "current_version": 2}
    pages, statuses = drawing._step_brep_annotation_pages(historical, restored)
    assert pages == [] and "旧修订 v1" in statuses["position"]
    assert project == original and path.read_bytes() == step_bytes


def test_multispan_step_spline_does_not_gain_a_bezier_alias(tmp_path):
    edge = cq.Edge.makeSpline([cq.Vector(index, index % 2, 0) for index in range(8)])
    path = tmp_path / "multispan.step"
    cq.exporters.export(edge, str(path))
    restored = cq.importers.importStep(str(path)).val().Edges()[0]
    assert restored.geomType() == "BSPLINE" and restored._geomAdaptor().BSpline().NbKnots() > 2
    project, reference = reference_project(restored, "edge")
    _, descriptor = cad._edge_topology_signature(restored)
    alias = json.dumps({**descriptor, "geometry_type": "BEZIER"},
                       sort_keys=True, separators=(",", ":"), allow_nan=False)
    reference["fingerprint"] = sha256(alias.encode()).hexdigest()
    pages, statuses = drawing._step_brep_annotation_pages(project, restored)
    assert pages == [] and statuses == {"position": "仅来源索引：同版 STEP 未找到该 B-rep 面/边"}
