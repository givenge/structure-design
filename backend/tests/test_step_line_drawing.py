"""Finite STEP line aliases preserve revision-local drawings and independent vertices."""

import copy
import json
from hashlib import sha256

import cadquery as cq
import pytest
from OCP.BRep import BRep_Builder, BRep_Tool
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeVertex
from OCP.Geom import Geom_BSplineCurve
from OCP.TColgp import TColgp_Array1OfPnt
from OCP.TColStd import TColStd_Array1OfInteger, TColStd_Array1OfReal
from OCP.gp import gp_Pnt

from app import cad, drawing
from test_step_bezier_drawing import reference_project


def spline(poles, degree=1, knots=(0., 1.), multiplicities=(2, 2), weights=None, trim=None, periodic=False):
    points = TColgp_Array1OfPnt(1, len(poles))
    parameters = TColStd_Array1OfReal(1, len(knots))
    multiples = TColStd_Array1OfInteger(1, len(knots))
    for index, point in enumerate(poles, 1):
        points.SetValue(index, gp_Pnt(*point))
    for index, (knot, multiplicity) in enumerate(zip(knots, multiplicities), 1):
        parameters.SetValue(index, knot)
        multiples.SetValue(index, multiplicity)
    args = [points, parameters, multiples, degree, periodic]
    if weights is not None:
        values = TColStd_Array1OfReal(1, len(weights))
        for index, value in enumerate(weights, 1):
            values.SetValue(index, value)
        args.insert(1, values)
    curve = Geom_BSplineCurve(*args)
    builder = BRepBuilderAPI_MakeEdge(curve, *(trim or [curve.FirstParameter(), curve.LastParameter()]))
    assert builder.IsDone()
    return cq.Edge(builder.Edge())


def fingerprint(shape, kind="edge"):
    signature = cad._face_topology_signature(shape)[0] if kind == "face" else cad._edge_topology_signature(shape)[0]
    return sha256(signature.encode()).hexdigest()


def restored_step(shape, tmp_path, name):
    path = tmp_path / f"{name}.step"
    cq.exporters.export(shape, str(path))
    return cq.importers.importStep(str(path)).val(), path


def test_finite_line_roundtrip_preserves_raw_fingerprint_without_granting_source(tmp_path):
    width = 9.9999995
    finite = spline([(0, 0, 0), (width, 0, 0)], knots=(0., width), weights=(2., 2.))
    restored, path = restored_step(finite, tmp_path, "finite-line")
    actual = restored.Edges()[0]
    points = [BRep_Tool.Pnt_s(vertex.wrapped).Coord() for vertex in actual.Vertices()]
    assert sorted(points) == [(0., 0., 0.), (width, 0., 0.)]
    expected = cq.Edge.makeLine(cq.Vector(0, 0, 0), cq.Vector(width, 0, 0))
    project, reference = reference_project(expected, "edge")
    original = copy.deepcopy(project), path.read_bytes()
    aliases = drawing._step_brep_fingerprints(actual, "edge")
    assert {fingerprint(actual), reference["fingerprint"]} <= aliases
    assert actual.geomType() == "BSPLINE" and fingerprint(actual) != reference["fingerprint"]
    pages, statuses = drawing._step_brep_annotation_pages(project, restored)
    assert len(pages) == 1 and statuses["position"] == "同版 STEP 唯一映射，已生成位置引线"
    assert not pages[0]["reference"].get("source_keys")
    assert [BRep_Tool.Pnt_s(vertex.wrapped).Coord() for vertex in actual.Vertices()] == points
    for vertex in actual.Vertices():
        signature = cad._vertex_topology_signature(vertex)[0]
        assert drawing._step_brep_fingerprints(vertex, "vertex") == {sha256(signature.encode()).hexdigest()}
    duplicate = actual.copy()
    duplicate.wrapped.Reverse()
    pages, statuses = drawing._step_brep_annotation_pages(project, cq.Compound.makeCompound([actual, duplicate]))
    assert pages == [] and "多个相同" in statuses["position"]
    pages, statuses = drawing._step_brep_annotation_pages({**project, "current_version": 2}, restored)
    assert pages == [] and "旧修订 v1" in statuses["position"]
    forged = copy.deepcopy(project)
    forged["drawing_annotations"][0].update(kind="linear", brep_point_role="endpoint", brep_source_key="topo_" + "a" * 64,
                                            brep_endpoint_source_key="topo_" + "b" * 64)
    pages, statuses = drawing._step_brep_annotation_pages(forged, restored)
    assert pages == [] and "没有唯一可证明的来源" in statuses["position"]
    foreign = copy.deepcopy(project)
    foreign["drawing_annotations"][0]["topology_origin"] = {"project_id": "other", "design_version": 1}
    pages, statuses = drawing._step_brep_annotation_pages(foreign, restored)
    assert pages == [] and statuses["position"].startswith("仅来源索引：")
    assert (project, path.read_bytes()) == original


def test_line_alias_preserves_actual_q_vertex_identity_separate_from_finite_support():
    width = 9.9999995
    finite = spline([(0, 0, 0), (width, 0, 0)], knots=(0., width))
    vertices = [BRepBuilderAPI_MakeVertex(gp_Pnt(*point)).Vertex()
                for point in ((0., 0., 0.), (9.99999975, 0., 0.))]
    builder = BRep_Builder()
    for vertex in vertices:
        builder.UpdateVertex(vertex, 5.25000002404852e-7)
    edge = cq.Edge(BRepBuilderAPI_MakeEdge(finite._geomAdaptor().BSpline(), *vertices, 0., width).Edge())
    points = [BRep_Tool.Pnt_s(vertex).Coord() for vertex in vertices]
    assert sorted(BRep_Tool.Pnt_s(vertex.wrapped).Coord() for vertex in edge.Vertices()) == sorted(points)
    assert points[1] == (9.99999975, 0., 0.)
    assert drawing._step_line_signature(edge) == cad._edge_topology_signature(cq.Edge.makeLine(cq.Vector(), cq.Vector(width, 0, 0)))[0]
    assert {fingerprint(edge)} <= drawing._step_brep_fingerprints(edge, "edge")
    for vertex, point in zip(vertices, points):
        assert BRep_Tool.Pnt_s(vertex).Coord() == point
        assert sum(vertex.IsSame(member.wrapped) for member in edge.Vertices()) == 1


def test_oblique_located_finite_line_keeps_full_support_and_bbox():
    finite = spline([(0, 0, 0), (8, 6, 0)], knots=(-2., 7.)).moved(cq.Location(cq.Vector(7, -5, 2)))
    line = cq.Edge.makeLine(cq.Vector(7, -5, 2), cq.Vector(15, 1, 2))
    original = cad._edge_topology_signature(finite)[0]
    alias = drawing._step_line_signature(finite)
    assert alias == cad._edge_topology_signature(line)[0]
    assert json.loads(alias)["bbox"] == {"min": [7., -5., 2.], "max": [15., 1., 2.]}
    assert cad._edge_topology_signature(finite)[0] == original


@pytest.mark.parametrize("width", [7.9999995, 9.9999995])
@pytest.mark.parametrize("sign", [1, -1])
def test_translated_finite_line_alias_keeps_length_half_ties(width, sign):
    native = cq.Edge.makeLine((0, 0, 0), (sign * width, 0, 0)).translate((sign * 3, -4, 14))
    points = [point.toTuple() for point in (native.startPoint(), native.endPoint())]
    finite = spline(points, knots=(0., width))
    before = cad._edge_topology_signature(finite)[0], [vertex.Center().toTuple() for vertex in finite.Vertices()]
    assert drawing._step_line_signature(finite) == cad._edge_topology_signature(native)[0]
    changed = cq.Edge.makeLine((0, 0, 0), (sign * (width + 2e-6), 0, 0)).translate((sign * 3, -4, 14))
    assert cad._edge_topology_signature(changed)[1]["length_mm"] != cad._edge_topology_signature(native)[1]["length_mm"]
    assert fingerprint(changed) not in drawing._step_brep_fingerprints(finite, "edge")
    assert (cad._edge_topology_signature(finite)[0], [vertex.Center().toTuple() for vertex in finite.Vertices()]) == before


def test_old_length_edge_and_face_fingerprints_keep_unique_same_revision_step(tmp_path):
    width = 9.9999995
    native_bottom = cq.Edge.makeLine((0, 0, 0), (width, 0, 0))
    sides = [cq.Edge.makeLine((width, 0, 0), (width, 4, 0)),
             cq.Edge.makeLine((width, 4, 0), (0, 4, 0)), cq.Edge.makeLine((0, 4, 0), (0, 0, 0))]
    native = cq.Face.makeFromWires(cq.Wire.assembleEdges([native_bottom, *sides]))
    finite = cq.Face.makeFromWires(cq.Wire.assembleEdges([spline([(0, 0, 0), (width, 0, 0)]), *sides]))
    saved, path = restored_step(finite, tmp_path, "old-length")

    def legacy(edge):
        descriptor = cad._edge_topology_signature(edge)[1]
        descriptor["length_mm"] = round(float(edge.Length()), 6)
        return json.dumps(descriptor, sort_keys=True, separators=(",", ":"), allow_nan=False)

    old_edges = [legacy(edge) for edge in native.Edges()]
    assert json.loads(legacy(native_bottom))["length_mm"] == 9.999999
    assert cad._edge_topology_signature(native_bottom)[1]["length_mm"] == 10.
    project, reference = reference_project(native, "face")
    descriptor = {**cad._face_topology_signature(native)[1], "edges": sorted(old_edges)}
    old_face = json.dumps(descriptor, sort_keys=True, separators=(",", ":"), allow_nan=False)
    reference.update(descriptor, fingerprint=sha256(old_face.encode()).hexdigest())
    refs = project["geometry"]["parts"][0]["topology_refs"]
    for item, signature in zip(refs[1:], old_edges):
        item["fingerprint"] = sha256(signature.encode()).hexdigest()
    original = copy.deepcopy(project), path.read_bytes()
    pages, statuses = drawing._step_brep_annotation_pages(project, saved)
    assert len(pages) == 1 and statuses["position"] == "同版 STEP 唯一映射，已生成位置引线"
    assert not pages[0]["reference"].get("source_keys")
    edge_project, edge_ref = reference_project(native_bottom, "edge")
    edge_ref["fingerprint"] = sha256(legacy(native_bottom).encode()).hexdigest()
    edge_original = copy.deepcopy(edge_project)
    pages, statuses = drawing._step_brep_annotation_pages(edge_project, saved)
    assert len(pages) == 1 and statuses["position"] == "同版 STEP 唯一映射，已生成位置引线"
    assert not pages[0]["reference"].get("source_keys")
    duplicate = cq.Compound.makeCompound([saved, saved.copy()])
    assert drawing._step_brep_annotation_pages(project, duplicate)[0] == []
    assert drawing._step_brep_annotation_pages({**project, "current_version": 2}, saved)[0] == []
    ambiguous = copy.deepcopy(project)
    ambiguous["geometry"]["parts"][0]["topology_refs"].append(
        {"kind": "edge", "design_version": 1, "fingerprint": fingerprint(native_bottom)})
    assert drawing._step_brep_annotation_pages(ambiguous, saved)[0] == []
    assert (project, path.read_bytes()) == original and edge_project == edge_original


@pytest.mark.parametrize("case", ["higher_degree", "multispan", "closed", "partial", "unequal_weights", "periodic"])
def test_noncanonical_splines_keep_raw_and_cannot_gain_a_line_alias(case):
    cases = {
        "higher_degree": lambda: spline([(0, 0, 0), (5, 1e-12, 0), (10, 0, 0)], 2, multiplicities=(3, 3)),
        "multispan": lambda: spline([(0, 0, 0), (5, 0, 0), (10, 0, 0)], knots=(0., .5, 1.), multiplicities=(2, 1, 2)),
        "closed": lambda: spline([(0, 0, 0), (10, 0, 0), (0, 0, 0)], knots=(0., 1., 2.), multiplicities=(2, 1, 2)),
        "partial": lambda: spline([(0, 0, 0), (10, 0, 0)], trim=(.2, .8)),
        "unequal_weights": lambda: spline([(0, 0, 0), (10, 0, 0)], weights=(1., 2.)),
        "periodic": lambda: spline([(0, 0, 0), (10, 0, 0), (5, 2, 0)], knots=(0., 1., 2., 3.), multiplicities=(1, 1, 1, 1), periodic=True),
    }
    edge = cases[case]()
    assert drawing._step_line_signature(edge) is None
    assert fingerprint(edge) in drawing._step_brep_fingerprints(edge, "edge")


def mixed_face(finite_bottom):
    bottom = spline([(0, 0, 0), (10, 0, 0)]) if finite_bottom else cq.Edge.makeLine(cq.Vector(0, 0, 0), cq.Vector(10, 0, 0))
    right = spline([(10, 0, 0), (11, 2, 0), (10, 4, 0)], 2, multiplicities=(3, 3))
    top = cq.Edge.makeBezier([cq.Vector(10, 4, 0), cq.Vector(5, 5, 0), cq.Vector(0, 4, 0)])
    left = cq.Edge.makeLine(cq.Vector(0, 4, 0), cq.Vector(0, 0, 0))
    face = cq.Face.makeFromWires(cq.Wire.assembleEdges([bottom, right, top, left]))
    assert face.isValid()
    return face


def test_mixed_face_restores_only_unique_boundary_representations(tmp_path):
    native = mixed_face(False)
    restored, path = restored_step(mixed_face(True), tmp_path, "mixed-face")
    actual = restored.Faces()[0]
    project, reference = reference_project(native, "face")
    original = copy.deepcopy(project), path.read_bytes()
    assert fingerprint(actual, "face") != reference["fingerprint"]
    candidates = {item["fingerprint"] for item in project["geometry"]["parts"][0]["topology_refs"] if item["kind"] == "edge"}
    assert {fingerprint(actual, "face"), reference["fingerprint"]} <= drawing._step_brep_fingerprints(actual, "face", candidates)
    pages, statuses = drawing._step_brep_annotation_pages(project, restored)
    assert len(pages) == 1 and statuses["position"] == "同版 STEP 唯一映射，已生成位置引线"
    duplicate = cq.Compound.makeCompound([actual, actual.copy()])
    pages, statuses = drawing._step_brep_annotation_pages(project, duplicate)
    assert pages == [] and "多个相同" in statuses["position"]
    assert (project, path.read_bytes()) == original


@pytest.mark.parametrize("problem", ["missing", "ambiguous", "geometry_version", "boundary_version"])
def test_face_alias_rejects_missing_ambiguous_or_stale_boundary_candidates(tmp_path, problem):
    native = mixed_face(False)
    restored, _ = restored_step(mixed_face(True), tmp_path, problem)
    actual = restored.Faces()[0]
    project, _ = reference_project(native, "face")
    refs = project["geometry"]["parts"][0]["topology_refs"]
    if problem == "missing":
        refs.pop()
    elif problem == "ambiguous":
        alternate = cq.Edge.makeBezier([cq.Vector(10, 0, 0), cq.Vector(11, 2, 0), cq.Vector(10, 4, 0)])
        refs.append({"kind": "edge", "design_version": 1, "fingerprint": fingerprint(alternate)})
    elif problem == "geometry_version":
        project["geometry"]["design_version"] = 2
    else:
        refs[-1]["design_version"] = 2
    pages, statuses = drawing._step_brep_annotation_pages(project, restored)
    assert pages == [] and "未找到" in statuses["position"]
    assert fingerprint(actual, "face") in drawing._step_brep_fingerprints(actual, "face")
