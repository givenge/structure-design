"""Real geometry survives incomplete provenance; failed legacy solids stay failed."""

import hashlib
import json

import cadquery as cq
import pytest
from OCP.BRep import BRep_Tool
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
from OCP.TopAbs import TopAbs_EDGE, TopAbs_VERTEX
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS_Shape

from app import cad, topology
from test_coincident_sketch_topology import SHELL, assert_same_solid
from test_solver_weld_topology import weld_item


def snapshot(item):
    vertices = {name: set(edge.Vertices()) for name, edge in item[4].items()}
    return vertices, {vertex: vertex.Center().toTuple() for group in vertices.values() for vertex in group}


def make(item):
    return cad._make_feature({"type": "extrude", "feature_id": "guard"},
                             {"sketch_id": "profile", "length": 5, "reverse": False},
                             SHELL, {"profile": item}, [], [], [])


def legacy(item):
    return cq.Solid.extrudeLinear(item[1][0].copy(), [], cq.Vector(0, 0, 5))


def assert_fallback(item, before, expected, tmp_path, details):
    shape = make(item)
    path = tmp_path / "fallback.step"
    assert_same_solid(shape, expected, path)
    assert not topology.entries(shape)
    assert snapshot(item) == before
    (tmp_path / "guard-evidence.json").write_text(json.dumps({
        **details, "valid": shape.isValid(), "solid_count": len(shape.Solids()),
        "volume_mm3": shape.Volume(), "extra_mm3": shape.cut(expected).Volume(),
        "missing_mm3": expected.cut(shape).Volume(), "source_count": len(topology.entries(shape)),
        "raw_inputs_unchanged": True, "step_bytes": path.stat().st_size,
        "step_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }, indent=2) + "\n")


@pytest.mark.parametrize("damage", ["missing", "foreign", "cycle"])
def test_actual_freebounds_geometry_with_broken_vertex_map_keeps_legacy_untracked_material(
        damage, monkeypatch, tmp_path):
    item = weld_item()
    before, expected = snapshot(item), legacy(item)
    inputs = {vertex for group in before[0].values() for vertex in group}
    freebounds = topology.ShapeAnalysis_FreeBounds
    evidence = {"stage": "freebounds-map", "damage": damage, "calls": 0}

    class BrokenMap:
        @staticmethod
        def ConnectWiresToWires_s(wires, tolerance, shared, outputs, vertices):
            freebounds.ConnectWiresToWires_s(wires, tolerance, shared, outputs, vertices)
            assert outputs.Length() == 1
            actual_wire = cq.Wire(outputs.Value(1))
            assert actual_wire.isValid() and actual_wire.IsClosed()
            source = next(vertex for vertex in inputs if vertices.IsBound(vertex.wrapped)
                          and not vertices.Find(vertex.wrapped).IsSame(vertex.wrapped))
            target = vertices.Find(source.wrapped)
            evidence.update(calls=evidence["calls"] + 1, actual_connected_wire_valid=True)
            if damage == "missing":
                vertices.UnBind(source.wrapped)
            elif damage == "foreign":
                vertices.UnBind(source.wrapped)
                vertices.Bind(source.wrapped, cq.Vertex.makeVertex(100, 100, 0).wrapped)
            else:
                if vertices.IsBound(target):
                    vertices.UnBind(target)
                vertices.Bind(target, source.wrapped)

    monkeypatch.setattr(topology, "ShapeAnalysis_FreeBounds", BrokenMap)
    assert_fallback(item, before, expected, tmp_path, evidence)
    assert evidence["calls"] == 1


@pytest.mark.parametrize("damage", ["missing", "foreign", "wrong_actual_member"])
def test_real_face_with_incomplete_or_unproven_vertex_context_keeps_legacy_untracked_material(
        damage, monkeypatch, tmp_path):
    item = weld_item()
    before, expected = snapshot(item), legacy(item)
    context_type = topology.ShapeBuild_ReShape
    evidence = {"stage": "face-context", "damage": damage, "vertex_queries": 0}

    class BrokenContext(context_type):
        def __init__(self):
            super().__init__()
            self.actual_edge_vertices = set()

        def Apply(self, original, *args):
            result = super().Apply(original, *args)
            if original.ShapeType() == TopAbs_EDGE and not result.IsNull():
                self.actual_edge_vertices.update(cq.Shape.cast(result).Vertices())
            if original.ShapeType() != TopAbs_VERTEX:
                return result
            evidence["vertex_queries"] += 1
            if damage == "missing":
                return TopoDS_Shape()
            if damage == "foreign":
                return cq.Vertex.makeVertex(100, 100, 0).wrapped
            # The real face already exists. Return another real edge endpoint, leaving genuine history intact.
            return next(vertex.wrapped for vertex in self.actual_edge_vertices
                        if not vertex.wrapped.IsSame(original))

    monkeypatch.setattr(topology, "ShapeBuild_ReShape", BrokenContext)
    assert_fallback(item, before, expected, tmp_path, evidence)
    assert evidence["vertex_queries"] > 0


@pytest.mark.parametrize("damage", ["equal_volume_different_material", "not_a_solid"])
def test_real_welded_candidate_requires_valid_matching_material_before_source_adoption(
        damage, monkeypatch, tmp_path):
    item = weld_item()
    before, expected = snapshot(item), legacy(item)
    prism = topology.prism
    evidence = {"stage": "candidate", "damage": damage, "calls": 0}

    def damaged_candidate(*args, **kwargs):
        candidate = prism(*args, **kwargs)
        assert candidate.isValid() and len(candidate.Solids()) == 1 and topology.entries(candidate)
        evidence.update(calls=evidence["calls"] + 1, actual_candidate_valid=True)
        if damage == "not_a_solid":
            return candidate.Faces()[0]
        shifted = topology.translated(candidate, (0.25, 0, 0))
        assert shifted.isValid() and len(shifted.Solids()) == 1
        assert shifted.Volume() == pytest.approx(candidate.Volume())
        extra, missing = shifted.cut(expected).Volume(), expected.cut(shifted).Volume()
        assert extra > cad.EPS and missing > cad.EPS
        evidence.update(candidate_extra_mm3=extra, candidate_missing_mm3=missing)
        return shifted

    monkeypatch.setattr(topology, "prism", damaged_candidate)
    assert_fallback(item, before, expected, tmp_path, evidence)
    assert evidence["calls"] == 1


def test_invalid_real_legacy_result_fails_before_candidate_and_preserves_raw_inputs(monkeypatch, tmp_path):
    item = weld_item()
    before = snapshot(item)
    expected = legacy(item)
    assert expected.isValid() and len(expected.Solids()) == 1
    extrude, prism = cq.Solid.extrudeLinear, topology.prism
    evidence = {"stage": "legacy", "legacy_calls": 0, "candidate_calls": 0}
    nesting = 0

    def invalid_legacy(*args, **kwargs):
        nonlocal nesting
        nesting += 1
        try:
            actual = extrude(*args, **kwargs)
        finally:
            nesting -= 1
        # CadQuery dispatches wire extrusion through this class method again with a face.
        if nesting:
            return actual
        assert actual.isValid() and len(actual.Solids()) == 1
        evidence["legacy_calls"] += 1
        return actual.Faces()[0]

    def observe_candidate(*args, **kwargs):
        evidence["candidate_calls"] += 1
        return prism(*args, **kwargs)

    monkeypatch.setattr(cq.Solid, "extrudeLinear", staticmethod(invalid_legacy))
    monkeypatch.setattr(topology, "prism", observe_candidate)
    with pytest.raises(cad.GeometryFailure, match="invalid_solid"):
        make(item)
    assert evidence == {"stage": "legacy", "legacy_calls": 1, "candidate_calls": 0}
    assert snapshot(item) == before
    (tmp_path / "guard-evidence.json").write_text(json.dumps({
        **evidence, "result": "invalid_solid", "raw_inputs_unchanged": True,
        "real_legacy_before_perturbation_valid": expected.isValid(),
    }, indent=2) + "\n")


def test_same_curve_with_different_trim_cannot_acquire_original_solver_sources(tmp_path):
    item = weld_item()
    original = item[4]["line0"]
    curve = BRep_Tool.Curve_s(original.wrapped, TopLoc_Location(), 0.0, 0.0)
    first, last = BRep_Tool.Range_s(original.wrapped)
    trimmed = cq.Edge(BRepBuilderAPI_MakeEdge(curve, first, last - 1e-7).Edge())
    assert trimmed.isValid()
    assert curve.This() is BRep_Tool.Curve_s(trimmed.wrapped, TopLoc_Location(), 0.0, 0.0).This()
    assert BRep_Tool.Range_s(trimmed.wrapped) != (first, last)
    authors = {**item[4], "line0": trimmed}
    damaged = (*item[:4], authors)
    assert_fallback(damaged, snapshot(damaged), legacy(item), tmp_path, {
        "stage": "author-trim", "same_curve_handle": True,
        "original_range": [first, last], "damaged_range": list(BRep_Tool.Range_s(trimmed.wrapped)),
    })
