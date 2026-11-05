"""Two LINE-section lofts reject unproven candidates without hiding missing candidate paths."""
import hashlib
import json

import cadquery as cq
import pytest
from OCP.BRep import BRep_Tool
from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy, BRepBuilderAPI_MakeEdge
from OCP.TopLoc import TopLoc_Location

from app import cad, topology
from test_coincident_sketch_topology import SHELL, line_sketch, shared_arc_sketch, solved
from test_shared_loft_profile_guard import (
    assert_profile_inputs_unchanged, endpoint_connection_matrix, profile_input_snapshot,
)


def loft_sections(kind="weld"):
    result = []
    for index in range(2):
        raw = shared_arc_sketch() if kind == "shared" else line_sketch("weld")
        raw["sketch_id"] = f"section{index}"
        raw["origin"] = [0, 0, 8 * index]
        if kind == "ordinary":
            raw["entities"][0]["end"][0] = 10
        result.append(solved(raw, origin=raw["origin"]))
    return result


def make(sections, ruled):
    return cad._make_feature({"type": "loft", "feature_id": "loft-guard"},
                             {"section_sketch_ids": [item[3]["sketch_id"] for item in sections],
                              "ruled": ruled, "operation": "add"},
                             SHELL, {item[3]["sketch_id"]: item for item in sections}, [], [], [])


def legacy(sections, ruled):
    wires = [item[1][0].copy().moved(cad._plane_for_sketch(item[0], item[2]).location) for item in sections]
    shape = cq.Solid.makeLoft(wires, ruled)
    assert shape.isValid() and len(shape.Solids()) == 1
    return shape


def transform_values(location):
    matrix = location.Transformation()
    return [matrix.Value(row, column) for row in range(1, 4) for column in range(1, 5)]


def raw_state(sections):
    native, locations, parameters, numbers = [], [], [], []
    for item in sections:
        native.append(profile_input_snapshot(item))
        edges = [*item[4].items(), *[(f"solver-{index}", edge) for index, edge in enumerate(item[1][0].Edges())]]
        section_numbers = []
        for name, edge in edges:
            locations.append((edge, edge.wrapped.Location()))
            curve_location = TopLoc_Location()
            BRep_Tool.Curve_s(edge.wrapped, curve_location, 0.0, 0.0)
            vertices = []
            for vertex in edge.Vertices():
                parameter = BRep_Tool.Parameter_s(vertex.wrapped, edge.wrapped)
                parameters.append((edge, vertex, parameter))
                vertices.append({"point_mm": vertex.Center().toTuple(), "parameter": parameter,
                                 "tolerance": BRep_Tool.Tolerance_s(vertex.wrapped),
                                 "orientation": int(vertex.wrapped.Orientation())})
            section_numbers.append({"name": name, "range": BRep_Tool.Range_s(edge.wrapped),
                                    "orientation": int(edge.wrapped.Orientation()),
                                    "shape_location": transform_values(edge.wrapped.Location()),
                                    "curve_location": transform_values(curve_location), "vertices": vertices})
        numbers.append({"sketch_id": item[3]["sketch_id"], "edges": section_numbers,
                        "wire_flags": [int(value) for value in native[-1]["wire_flags"]],
                        "endpoint_connections": endpoint_connection_matrix([edge for _, edge in edges])})
    return native, locations, parameters, numbers


def inputs_unchanged(sections, before):
    try:
        for item, saved in zip(sections, before[0]):
            assert_profile_inputs_unchanged(item, saved)
        assert all(edge.wrapped.Location().IsEqual(location) for edge, location in before[1])
        assert all(BRep_Tool.Parameter_s(vertex.wrapped, edge.wrapped) == parameter
                   for edge, vertex, parameter in before[2])
        assert raw_state(sections)[3] == before[3]
    except AssertionError:
        return False
    return True


def save_evidence(tmp_path, details):
    (tmp_path / "loft-guard-evidence.json").write_text(json.dumps(details, indent=2) + "\n")


def assert_fallback(sections, ruled, before, expected, tmp_path, details):
    shape = make(sections, ruled)
    assert shape.isValid() and len(shape.Solids()) == 1
    assert shape.Volume() == pytest.approx(expected.Volume(), rel=1e-7)
    native_difference = [shape.cut(expected).Volume(), expected.cut(shape).Volume()]
    assert max(native_difference) < cad.EPS
    paths = [tmp_path / "fallback.step", tmp_path / "legacy.step"]
    for value, path in zip((shape, expected), paths):
        cq.exporters.export(value, str(path))
    restored = [cq.importers.importStep(str(path)).val() for path in paths]
    assert all(value.isValid() and len(value.Solids()) == 1 for value in restored)
    step_difference = [restored[0].cut(restored[1]).Volume(), restored[1].cut(restored[0]).Volume()]
    assert max(step_difference) < cad.EPS
    assert not topology.entries(shape)
    unchanged = inputs_unchanged(sections, before)
    save_evidence(tmp_path, {**details, "ruled": ruled, "valid": True, "solid_count": 1,
        "volume_mm3": shape.Volume(), "native_bidirectional_difference_mm3": native_difference,
        "STEP_bidirectional_difference_mm3": step_difference, "source_count": 0,
        "raw_inputs_unchanged": unchanged, "raw_input_snapshot": before[3],
        "steps": [{"path": str(path), "bytes": path.stat().st_size,
                   "sha256": hashlib.sha256(path.read_bytes()).hexdigest()} for path in paths]})
    assert unchanged


def observe_loft(monkeypatch, evidence):
    loft = topology.loft

    def observed(*args, **kwargs):
        evidence["candidate_calls"] += 1
        return loft(*args, **kwargs)

    monkeypatch.setattr(topology, "loft", observed)


@pytest.mark.parametrize("ruled", [False, True], ids=["smooth", "ruled"])
@pytest.mark.parametrize("damage", ["missing", "foreign", "cycle"])
def test_real_connected_weld_map_must_be_checked_before_legacy_fallback(damage, ruled, monkeypatch, tmp_path):
    sections = loft_sections()
    before, expected = raw_state(sections), legacy(sections, ruled)
    assert inputs_unchanged(sections, before)
    originals = [vertex for item in sections for edge in item[4].values() for vertex in edge.Vertices()]
    freebounds = topology.ShapeAnalysis_FreeBounds
    evidence = {"stage": "freebounds-map", "damage": damage, "candidate_calls": 0,
                "actual_freebounds_calls": 0, "damaged_raw_map_calls": 0,
                "baseline_category": "new_weld_candidate_path_required"}

    class BrokenMap:
        @staticmethod
        def ConnectWiresToWires_s(wires, tolerance, shared, outputs, vertices):
            freebounds.ConnectWiresToWires_s(wires, tolerance, shared, outputs, vertices)
            evidence["actual_freebounds_calls"] += 1
            assert outputs.Length() == 1
            connected = cq.Wire(outputs.Value(1))
            assert connected.isValid() and connected.IsClosed()
            matches = [vertex for vertex in originals if vertices.IsBound(vertex.wrapped)
                       and not vertices.Find(vertex.wrapped).IsSame(vertex.wrapped)]
            if not matches:
                return
            source = matches[0].wrapped
            target = vertices.Find(source)
            evidence.update(damaged_raw_map_calls=evidence["damaged_raw_map_calls"] + 1,
                            real_connected_wire_valid_before_damage=True)
            if damage == "missing":
                vertices.UnBind(source)
            elif damage == "foreign":
                vertices.UnBind(source)
                vertices.Bind(source, cq.Vertex.makeVertex(100, 100, 0).wrapped)
            else:
                if vertices.IsBound(target):
                    vertices.UnBind(target)
                vertices.Bind(target, source)

    observe_loft(monkeypatch, evidence)
    monkeypatch.setattr(topology, "ShapeAnalysis_FreeBounds", BrokenMap)
    assert_fallback(sections, ruled, before, expected, tmp_path, evidence)
    assert evidence["candidate_calls"] == 1, "missing new weld candidate path; legacy-only fallback is insufficient"
    assert evidence["damaged_raw_map_calls"] == 1


@pytest.mark.parametrize("ruled", [False, True], ids=["smooth", "ruled"])
@pytest.mark.parametrize("damage", ["unknown_curve", "curve_location", "missing_author", "missing_all", "same_curve_different_trim"])
def test_unproven_author_keeps_real_legacy_material_and_raw_inputs(damage, ruled, monkeypatch, tmp_path):
    sections = loft_sections()
    expected = legacy(sections, ruled)
    authors = dict(sections[0][4])
    original = authors["line0"]
    if damage == "unknown_curve":
        entity = sections[0][3]["entities"][0]
        authors["line0"] = cq.Edge.makeLine(cq.Vector(*entity["start"], 0), cq.Vector(*entity["end"], 0))
    elif damage == "curve_location":
        authors["line0"] = original.moved(cq.Location((0, 0, 1)))
    elif damage == "missing_author":
        del authors["line0"]
    elif damage == "missing_all":
        authors.clear()
    else:
        curve = BRep_Tool.Curve_s(original.wrapped, TopLoc_Location(), 0.0, 0.0)
        first, last = BRep_Tool.Range_s(original.wrapped)
        authors["line0"] = cq.Edge(BRepBuilderAPI_MakeEdge(curve, first, last - 1e-7).Edge())
        assert curve.This() is BRep_Tool.Curve_s(authors["line0"].wrapped, TopLoc_Location(), 0.0, 0.0).This()
        assert BRep_Tool.Range_s(authors["line0"].wrapped) != (first, last)
    sections[0] = (*sections[0][:4], authors)
    before = raw_state(sections)
    evidence = {"stage": "author-context", "damage": damage, "candidate_calls": 0,
                "baseline_category": "existing_identity_rejection_if_candidate_not_reached"}
    observe_loft(monkeypatch, evidence)
    assert_fallback(sections, ruled, before, expected, tmp_path, evidence)


@pytest.mark.parametrize("ruled", [False, True], ids=["smooth", "ruled"])
@pytest.mark.parametrize("damage", ["equal_volume_different_material", "not_a_solid"])
def test_real_candidate_needs_valid_bidirectionally_matching_material(damage, ruled, monkeypatch, tmp_path):
    sections = loft_sections()
    before, expected = raw_state(sections), legacy(sections, ruled)
    loft = topology.loft
    evidence = {"stage": "candidate-material", "damage": damage, "candidate_calls": 0,
                "baseline_category": "new_weld_candidate_path_required"}

    def damaged_candidate(*args, **kwargs):
        candidate = loft(*args, **kwargs)
        assert candidate.isValid() and len(candidate.Solids()) == 1 and topology.entries(candidate)
        evidence.update(candidate_calls=evidence["candidate_calls"] + 1, actual_candidate_valid_before_damage=True)
        if damage == "not_a_solid":
            return candidate.Faces()[0]
        shifted = topology.translated(candidate, (0.25, 0, 0))
        assert shifted.isValid() and len(shifted.Solids()) == 1
        assert shifted.Volume() == pytest.approx(candidate.Volume())
        extra, missing = shifted.cut(expected).Volume(), expected.cut(shifted).Volume()
        assert extra > cad.EPS and missing > cad.EPS
        evidence.update(candidate_extra_mm3=extra, candidate_missing_mm3=missing)
        return shifted

    monkeypatch.setattr(topology, "loft", damaged_candidate)
    assert_fallback(sections, ruled, before, expected, tmp_path, evidence)
    assert evidence["candidate_calls"] == 1, "missing new weld candidate path; untested rejection is insufficient"


@pytest.mark.parametrize("ruled", [False, True], ids=["smooth", "ruled"])
def test_real_invalid_legacy_stays_failed_before_weld_candidate(ruled, monkeypatch, tmp_path):
    sections = loft_sections()
    before, expected = raw_state(sections), legacy(sections, ruled)
    make_loft = cq.Solid.makeLoft
    evidence = {"stage": "legacy-validity", "legacy_calls": 0, "candidate_calls": 0,
                "baseline_category": "existing_legacy_validity_protection"}

    def invalid_legacy(*args, **kwargs):
        actual = make_loft(*args, **kwargs)
        assert actual.isValid() and len(actual.Solids()) == 1
        evidence.update(legacy_calls=evidence["legacy_calls"] + 1, actual_legacy_valid_before_damage=True)
        return actual.Faces()[0]

    observe_loft(monkeypatch, evidence)
    monkeypatch.setattr(cq.Solid, "makeLoft", staticmethod(invalid_legacy))
    with pytest.raises(cad.GeometryFailure, match="invalid_solid"):
        make(sections, ruled)
    unchanged = inputs_unchanged(sections, before)
    save_evidence(tmp_path, {**evidence, "ruled": ruled, "result": "invalid_solid",
                            "raw_inputs_unchanged": unchanged, "raw_input_snapshot": before[3],
                            "independent_legacy_volume_mm3": expected.Volume()})
    assert evidence["legacy_calls"] == 1 and evidence["candidate_calls"] == 0 and unchanged


@pytest.mark.parametrize("ruled", [False, True], ids=["smooth", "ruled"])
@pytest.mark.parametrize("kind", ["ordinary", "shared"])
def test_existing_nonweld_candidate_invalidity_keeps_geometry_failure_policy(kind, ruled, monkeypatch, tmp_path):
    sections = loft_sections(kind)
    loft = topology.loft
    evidence = {"stage": "old-nonweld-policy", "kind": kind, "candidate_calls": 0,
                "baseline_category": "existing_nonweld_candidate_invalidity_policy"}

    def invalid_candidate(*args, **kwargs):
        candidate = loft(*args, **kwargs)
        assert candidate.isValid() and len(candidate.Solids()) == 1
        evidence.update(candidate_calls=evidence["candidate_calls"] + 1,
                        actual_nonweld_candidate_valid_before_damage=True,
                        actual_nonweld_candidate_volume_mm3=candidate.Volume())
        return candidate.Faces()[0]

    monkeypatch.setattr(topology, "loft", invalid_candidate)
    with pytest.raises(cad.GeometryFailure, match="invalid_solid"):
        make(sections, ruled)
    save_evidence(tmp_path, {**evidence, "ruled": ruled, "result": "geometry_failure",
                            "raw_input_preservation_not_asserted_outside_weld_scope": True})
    assert evidence["candidate_calls"] == 1


@pytest.mark.parametrize("ruled", [False, True], ids=["smooth", "ruled"])
def test_unknown_reshape_edge_history_keeps_actual_legacy_and_raw_inputs(ruled, monkeypatch, tmp_path):
    sections = loft_sections()
    before, expected = raw_state(sections), legacy(sections, ruled)
    reshape = topology.BRepTools_ReShape
    evidence = {"stage": "reshape-edge-history", "candidate_calls": 0, "damaged_descendants": 0}

    class UnprovenDescendant:
        def __init__(self):
            self.actual = reshape()

        def Replace(self, *args):
            return self.actual.Replace(*args)

        def Apply(self, item):
            descendant = self.actual.Apply(item)
            if cq.Shape.cast(item).ShapeType() == "Edge":
                copied = BRepBuilderAPI_Copy(descendant, False, False).Shape()
                assert not copied.IsSame(descendant)
                assert cq.Shape.cast(copied).isValid()
                evidence["damaged_descendants"] += 1
                return copied
            return descendant

        def History(self):
            return self.actual.History()

    observe_loft(monkeypatch, evidence)
    monkeypatch.setattr(topology, "BRepTools_ReShape", UnprovenDescendant)
    assert_fallback(sections, ruled, before, expected, tmp_path, evidence)
    assert evidence["candidate_calls"] == 1 and evidence["damaged_descendants"] >= 1


@pytest.mark.parametrize("ruled", [False, True], ids=["smooth", "ruled"])
@pytest.mark.parametrize("outside", ["three_sections", "mixed_section"])
def test_weld_source_scope_does_not_unlock_unaccepted_sections(outside, ruled, monkeypatch, tmp_path):
    sections = loft_sections()
    if outside == "three_sections":
        raw = line_sketch("weld")
        raw.update(sketch_id="section2", origin=[0, 0, 16])
        sections.append(solved(raw, origin=raw["origin"]))
    else:
        sections[1] = loft_sections("ordinary")[1]
    expected = legacy(sections, ruled)
    evidence = {"stage": "limited-weld-scope", "outside": outside, "candidate_calls": 0}
    observe_loft(monkeypatch, evidence)
    shape = make(sections, ruled)
    assert shape.isValid() and len(shape.Solids()) == 1
    assert max(shape.cut(expected).Volume(), expected.cut(shape).Volume()) < cad.EPS
    assert not topology.entries(shape) and evidence["candidate_calls"] == 0
    save_evidence(tmp_path, {**evidence, "ruled": ruled, "volume_mm3": shape.Volume(),
                            "raw_preservation_not_asserted_outside_weld_scope": True})


@pytest.mark.parametrize("ruled", [False, True], ids=["smooth", "ruled"])
@pytest.mark.parametrize("damage", ["missing", "foreign"])
def test_weld_copy_vertex_history_preserves_isolation_before_legacy_fallback(damage, ruled, monkeypatch, tmp_path):
    sections = loft_sections()
    before, expected = raw_state(sections), legacy(sections, ruled)
    originals = {member for item in sections for shape in [*item[4].values(), item[1][0]]
                 for member in [*shape.Edges(), *shape.Vertices()]}
    copy_builder = topology.BRepBuilderAPI_Copy
    evidence = {"stage": "copy-vertex-history", "damage": damage,
                "candidate_calls": 0, "actual_wire_copies": 0, "damaged_vertex_history": 0}

    class BrokenVertexHistory:
        def __init__(self, source, *args):
            self.actual = copy_builder(source, *args)
            self.source = cq.Shape.cast(source)
            self.copied = cq.Shape.cast(self.actual.Shape())
            self.wire_copy = self.source.ShapeType() == "Wire"
            if self.wire_copy:
                assert self.copied.isValid() and self.copied.IsClosed()
                copied_members = {*self.copied.Edges(), *self.copied.Vertices()}
                assert not copied_members & originals
                assert not copied_members & {*self.source.Edges(), *self.source.Vertices()}
                evidence.update(actual_wire_copies=evidence["actual_wire_copies"] + 1,
                                real_copy_isolates_raw_and_pre_copy_members=True)

        def Shape(self):
            return self.actual.Shape()

        def Modified(self, item):
            modified = self.actual.Modified(item)
            if self.wire_copy and cq.Shape.cast(item).ShapeType() == "Vertex":
                assert len(modified) == 1
                assert cq.Shape.cast(next(iter(modified))) in set(self.copied.Vertices())
                evidence["damaged_vertex_history"] += 1
                return [] if damage == "missing" else [cq.Vertex.makeVertex(100, 100, 100).wrapped]
            return modified

    observe_loft(monkeypatch, evidence)
    monkeypatch.setattr(topology, "BRepBuilderAPI_Copy", BrokenVertexHistory)
    assert_fallback(sections, ruled, before, expected, tmp_path, evidence)
    assert evidence["candidate_calls"] == 1 and evidence["actual_wire_copies"] == 1
    assert evidence["damaged_vertex_history"] == 1
