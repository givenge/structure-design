"""Existing multi-section solver-weld lofts keep formal source and STEP identities."""

from hashlib import sha256
import cadquery as cq
import pytest
from OCP.BRep import BRep_Builder, BRep_Tool
from OCP.TopExp import TopExp
from OCP.TopLoc import TopLoc_Location
from OCP.gp import gp_Pnt

from app import topology, step_export
from app.cad import _edge_topology_signature, _face_topology_signature, _plane_for_sketch
from app.drawing import _step_brep_fingerprints
from test_solver_weld_loft_topology import input_snapshot, legacy
from test_solver_weld_loft_guards import assert_fallback, raw_state
from test_solver_weld_topology import weld_item


def multi_sections(count, *, scale=1, height=9, plane="XY", origin=(0, 0, 0), reverse_map=False):
    normal = cq.Plane.named(plane).zDir.toTuple()
    items = []
    for index in range(count):
        item = weld_item((10 - index) * scale, (8 + index / 2) * scale, plane,
                         tuple(origin[axis] + normal[axis] * height * index / (count - 1)
                               for axis in range(3)), reverse_map)
        item[3].update(sketch_id=f"section{index}", created_at=f"section{index}-stamp")
        items.append(item)
    return items


def primitive(items, ruled):
    ids = [item[3]["sketch_id"] for item in items]
    generation = ["feature-stamp", *[item[3]["created_at"] for item in items]]
    return topology.loft([item[4] for item in items],
                         [_plane_for_sketch(item[0], item[2]).location for item in items],
                         "multi-weld-loft", ids, ruled, generation,
                         solver_wires=[item[1][0] for item in items],
                         welded_profiles=[True] * len(items))


def source_keys(shape):
    return {key for sources, _ in topology.entries(shape).values() for key in sources}


def assert_material_and_step_sources(shape, expected, path):
    assert shape.isValid() and len(shape.Solids()) == 1
    assert abs(topology.volume(shape) - topology.volume(expected)) <= 1e-8
    assert topology.volume(shape.cut(expected)) <= 1e-8
    assert topology.volume(expected.cut(shape)) <= 1e-8
    step_export.write_step(shape, path, required_parts=[shape])
    restored = cq.importers.importStep(str(path)).val()
    assert restored.isValid() and len(restored.Solids()) == 1
    assert abs(topology.volume(restored) - topology.volume(shape)) <= 1e-8
    assert topology.volume(restored.cut(expected)) <= 1e-8
    assert topology.volume(expected.cut(restored)) <= 1e-8
    edge_fingerprints = {sha256(_edge_topology_signature(edge)[0].encode()).hexdigest() for edge in shape.Edges()}
    for kind, signature, members in (("face", _face_topology_signature, shape.Faces()),
                                      ("edge", _edge_topology_signature, shape.Edges())):
        restored_members = restored.Faces() if kind == "face" else restored.Edges()
        for member in members:
            description = topology.describe(shape, member)
            assert description["source_status"] in {"unique", "ambiguous"}
            fingerprint = sha256(signature(member)[0].encode()).hexdigest()
            assert sum(fingerprint in _step_brep_fingerprints(candidate, kind, edge_fingerprints)
                       for candidate in restored_members) == 1
            for key in description["source_keys"]:
                status, resolved = topology.resolve(shape, kind, key)
                if description["source_status"] == "ambiguous":
                    assert status == "ambiguous" and resolved is None
                else:
                    assert status == "unique" and resolved.isSame(member)
    return restored


@pytest.mark.parametrize("count,ruled", [(3, False), (3, True), (4, False), (4, True)],
                         ids=["three-smooth", "three-ruled", "four-smooth", "four-ruled"])
def test_multiple_welded_sections_keep_actual_side_segment_and_step_sources(count, ruled, tmp_path):
    items = multi_sections(count, plane="YZ" if count == 4 else "XY", origin=(3, -4, 5), reverse_map=True)
    before = input_snapshot(items)
    expected = legacy(items, ruled)
    shape = primitive(items, ruled)
    assert_material_and_step_sources(shape, expected, tmp_path / "multi-weld-loft.step")
    assert input_snapshot(items) == before
    for index, role in ((0, "start"), (count - 1, "end")):
        section = items[index][3]
        origin = ["loft", "multi-weld-loft", section["sketch_id"], ["feature-stamp", section["created_at"]]]
        assert topology.resolve(shape, "face", topology.source_key(*origin, "cap", role))[0] == "unique"
        for entity in items[index][4]:
            assert topology.resolve(shape, "edge", topology.source_key(
                *origin, "section", section["sketch_id"], "entity", entity, "boundary"))[0] == "unique"
    for index in range(1, count - 1):
        section = items[index][3]
        origin = ["loft", "multi-weld-loft", section["sketch_id"], ["feature-stamp", section["created_at"]]]
        for entity in items[index][4]:
            status, edge = topology.resolve(shape, "edge", topology.source_key(
                *origin, "section", section["sketch_id"], "entity", entity, "boundary"))
            assert status == ("unique" if ruled else "missing")
            assert (edge is not None) == ruled
    tracks = [edge for edge in shape.Edges() if topology.describe(shape, edge)["source_status"] == "ambiguous"]
    assert len(tracks) == 4 * (count - 1) if ruled else len(tracks) == 4
    assert all(topology.describe(shape, vertex)["source_status"] == "untracked" for vertex in shape.Vertices())


@pytest.mark.parametrize("ruled", [False, True])
def test_multiple_welded_sections_follow_dimensions_without_reusing_recreated_authors(ruled):
    initial = primitive(multi_sections(3), ruled)
    changed_items = multi_sections(3, scale=1.2, height=13, reverse_map=True)
    changed = primitive(changed_items, ruled)
    assert source_keys(initial) == source_keys(changed)
    changed_items[1][3]["created_at"] = "replacement-middle-stamp"
    recreated = primitive(changed_items, ruled)
    assert source_keys(initial) - source_keys(recreated)
    for index, role in ((0, "start"), (2, "end")):
        section = changed_items[index][3]
        key = topology.source_key("loft", "multi-weld-loft", section["sketch_id"],
                                  ["feature-stamp", section["created_at"]], "cap", role)
        assert topology.resolve(initial, "face", key)[0] == topology.resolve(recreated, "face", key)[0] == "unique"


@pytest.mark.parametrize("ruled", [False, True], ids=["smooth", "ruled"])
@pytest.mark.parametrize("damage", ["missing_author", "unknown_curve"])
def test_multiple_welded_sections_do_not_infer_unproven_middle_author_history(damage, ruled, tmp_path):
    items = multi_sections(3)
    expected = legacy(items, ruled)
    authors = dict(items[1][4])
    if damage == "missing_author":
        del authors["line0"]
    else:
        edge = authors["line0"]
        authors["line0"] = cq.Edge.makeLine(edge.startPoint(), edge.endPoint())
    items[1] = (*items[1][:4], authors)
    before = raw_state(items)
    assert_fallback(items, ruled, before, expected, tmp_path, {"stage": "middle-author", "damage": damage})


@pytest.mark.parametrize("dimensions", [
    [(10, 8, 0), (8, 7, 8), (10, 8, 16)],
    [(12, 9, 0), (10, 8, 9), (12, 9, 18)],
], ids=["browser-initial", "browser-resized"])
def test_weld_candidate_scalar_material_difference_keeps_real_solver_loft_untracked(dimensions, tmp_path, monkeypatch):
    items = []
    for index, (width, depth, z) in enumerate(dimensions):
        item = weld_item(width, depth, "XY", (0, 0, z))
        item[3].update(sketch_id=f"section{index}", created_at=f"section{index}-stamp")
        items.append(item)
    before = raw_state(items)
    expected = legacy(items, True)
    profile_wire = topology._loft_profile_wire

    def normalized_candidate(*args, **kwargs):
        # Reproduce the real former Prism trim normalization; the scalar gate must still reject it.
        return profile_wire(*args, **{**kwargs, "normalize_trim": True})

    monkeypatch.setattr(topology, "_loft_profile_wire", normalized_candidate)
    candidate = primitive(items, True)
    extra, missing = topology.volume(candidate.cut(expected)), topology.volume(expected.cut(candidate))
    scalar_difference = abs(topology.volume(candidate) - topology.volume(expected))
    assert extra <= 1e-8 and missing <= 1e-8
    assert scalar_difference > 1e-6
    assert_fallback(items, True, before, expected, tmp_path, {
        "stage": "browser-real-scalar-material", "dimensions": dimensions,
        "candidate_scalar_difference_mm3": scalar_difference,
        "candidate_bidirectional_difference_mm3": [extra, missing],
    })


@pytest.mark.parametrize("dimensions", [
    [(10, 8, 0), (8, 7, 8), (10, 8, 16)],
    [(12, 9, 0), (10, 8, 9), (12, 9, 18)],
], ids=["browser-initial", "browser-resized"])
def test_welded_loft_retains_actual_solver_trim_vertices_and_scalar_material(dimensions):
    items = []
    for index, (width, depth, z) in enumerate(dimensions):
        item = weld_item(width, depth, "XY", (0, 0, z))
        item[3].update(sketch_id=f"section{index}", created_at=f"section{index}-stamp")
        items.append(item)
    before = input_snapshot(items)
    expected = legacy(items, True)
    shape = primitive(items, True)
    assert abs(topology.volume(shape) - topology.volume(expected)) <= 1e-8
    assert topology.entries(shape)
    for item in items:
        wire, actual = topology._loft_profile_wire(item[4], cq.Location(), solver_wire=item[1][0],
                                                  vertex_contributors={}, normalize_trim=False)
        assert wire.isValid() and wire.IsClosed()
        for edge in actual.values():
            placement = TopLoc_Location()
            curve = BRep_Tool.Curve_s(edge.wrapped, placement, 0.0, 0.0)
            matches = [candidate for candidate in item[1][0].Edges()
                       if BRep_Tool.Curve_s(candidate.wrapped, TopLoc_Location(), 0.0, 0.0).This() is curve.This()
                       and BRep_Tool.Range_s(candidate.wrapped) == BRep_Tool.Range_s(edge.wrapped)]
            assert len(matches) == 1
            for endpoint in (TopExp.FirstVertex_s, TopExp.LastVertex_s):
                target, source = endpoint(edge.wrapped), endpoint(matches[0].wrapped)
                assert BRep_Tool.Pnt_s(target).Distance(BRep_Tool.Pnt_s(source)) <= 1e-9
                assert BRep_Tool.Parameter_s(target, edge.wrapped) == BRep_Tool.Parameter_s(source, matches[0].wrapped)
    assert input_snapshot(items) == before


@pytest.mark.parametrize("damage", ["point", "parameter"])
def test_retained_loft_trim_rejects_changed_formal_copy_endpoints(damage, monkeypatch):
    item = weld_item(10, 8, "XY", (0, 0, 0))
    before = input_snapshot([item])
    copy_builder = topology.BRepBuilderAPI_Copy
    changed = []

    class ChangedEndpoint:
        def __init__(self, source, *args):
            self.actual = copy_builder(source, *args)
            copied = cq.Shape.cast(self.actual.Shape())
            assert copied.ShapeType() == "Wire" and copied.isValid()
            edge = copied.Edges()[0]
            vertex = TopExp.FirstVertex_s(edge.wrapped)
            assert not any(vertex.IsSame(original.wrapped) for original in cq.Shape.cast(source).Vertices())
            builder = BRep_Builder()
            if damage == "point":
                point = BRep_Tool.Pnt_s(vertex)
                builder.UpdateVertex(vertex, gp_Pnt(point.X() + 1e-8, point.Y(), point.Z()),
                                     BRep_Tool.Tolerance_s(vertex))
            else:
                builder.UpdateVertex(vertex, BRep_Tool.Parameter_s(vertex, edge.wrapped) + 1e-8,
                                     edge.wrapped, BRep_Tool.Tolerance_s(vertex))
            assert copied.isValid()
            changed.append(vertex)

        def __getattr__(self, name):
            return getattr(self.actual, name)

    monkeypatch.setattr(topology, "BRepBuilderAPI_Copy", ChangedEndpoint)
    message = "changed its actual solver endpoint" if damage == "point" else "changed its curve context"
    with pytest.raises(ValueError, match=message):
        topology._loft_profile_wire(item[4], cq.Location(), solver_wire=item[1][0],
                                    vertex_contributors={}, normalize_trim=False)
    assert len(changed) == 1 and input_snapshot([item]) == before
