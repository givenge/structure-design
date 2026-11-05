"""Welded loft identities follow actual section history without changing solver material."""

import json

import cadquery as cq
import pytest
from OCP.BRep import BRep_Tool
from OCP.BRepOffsetAPI import BRepOffsetAPI_ThruSections
from OCP.TopExp import TopExp
from OCP.TopLoc import TopLoc_Location

from app import topology
from app.cad import _edge_topology_signature, _face_topology_signature, _make_feature, _plane_for_sketch
from test_coincident_sketch_topology import SHELL, assert_same_solid
from test_solver_weld_topology import weld_item


def sections(width=10, depth=8, top_width=10, top_depth=8, height=8,
             plane="XY", origin=(0, 0, 0), reverse_map=False):
    normal = cq.Plane.named(plane).zDir
    items = [weld_item(width, depth, plane, origin, reverse_map),
             weld_item(top_width, top_depth, plane,
                       tuple(origin[axis] + normal.toTuple()[axis] * height for axis in range(3)), reverse_map)]
    for index, item in enumerate(items):
        item[3].update(sketch_id=("bottom", "top")[index], created_at=("bottom-stamp", "top-stamp")[index])
    return items


def input_snapshot(items):
    result = []
    for item in items:
        shapes = [("author", key, edge) for key, edge in item[4].items()]
        shapes += [("solver", index, edge) for index, edge in enumerate(item[1][0].Edges())]
        for scope, name, edge in shapes:
            location = TopLoc_Location()
            curve = BRep_Tool.Curve_s(edge.wrapped, location, 0.0, 0.0)
            transform = location.Transformation()
            result.append((scope, name, edge, edge.wrapped.Orientation(),
                           tuple(transform.Value(row, column) for row in range(1, 4) for column in range(1, 5)),
                           curve.This() if curve is not None else None, BRep_Tool.Range_s(edge.wrapped),
                           frozenset((vertex, vertex.Center().toTuple(), BRep_Tool.Tolerance_s(vertex.wrapped),
                                      BRep_Tool.Parameter_s(vertex.wrapped, edge.wrapped)) for vertex in edge.Vertices())))
        wire = item[1][0]
        result.append(("wire", wire, wire.IsClosed(), wire.wrapped.Orientation(), wire.wrapped.Closed()))
    return result


def legacy(items, ruled):
    return cq.Solid.makeLoft([item[1][0].copy().moved(_plane_for_sketch(item[0], item[2]).location)
                              for item in items], ruled)


def product(items, ruled):
    return _make_feature({"type": "loft", "feature_id": "weld-loft", "created_at": "feature-stamp"},
                         {"section_sketch_ids": ["bottom", "top"], "ruled": ruled},
                         SHELL, dict(zip(("bottom", "top"), items)), [], [], [])


def native_history(items, ruled):
    profiles, contexts = [], []
    for item in items:
        contributors = {}
        wire, actual = topology._loft_profile_wire(item[4], _plane_for_sketch(item[0], item[2]).location,
                                                  solver_wire=item[1][0], vertex_contributors=contributors)
        profiles.append((wire, actual))
        contexts.append(contributors)
    operation = BRepOffsetAPI_ThruSections(True, ruled)
    for wire, _ in profiles:
        operation.AddWire(wire.wrapped)
    operation.Build()
    return cq.Shape.cast(operation.Shape()), profiles, contexts, operation


def assert_cap_sources(shape, generation=("feature-stamp", "bottom-stamp", "top-stamp"), restored=None):
    for index, (section, role) in enumerate((("bottom", "start"), ("top", "end"))):
        origin = ["loft", "weld-loft", section, [generation[0], generation[index + 1]]]
        status, cap = topology.resolve(shape, "face", topology.source_key(*origin, "cap", role))
        assert status == "unique"
        if restored is not None:
            signature = _face_topology_signature(cap)[0]
            assert sum(_face_topology_signature(face)[0] == signature for face in restored.Faces()) == 1
        for entity in ("line0", "line1", "line2", "line3"):
            status, boundary = topology.resolve(shape, "edge", topology.source_key(
                *origin, "section", section, "entity", entity, "boundary"))
            assert status == "unique"
            if restored is not None:
                signature = _edge_topology_signature(boundary)[0]
                assert sum(_edge_topology_signature(edge)[0] == signature for edge in restored.Edges()) == 1
    tracks = [edge for edge in shape.Edges() if topology.describe(shape, edge)["source_status"] == "ambiguous"]
    assert len(tracks) == 4
    assert all(topology.describe(shape, vertex)["source_status"] == "untracked" for vertex in shape.Vertices())


@pytest.mark.parametrize("ruled", [False, True])
def test_actual_two_welded_sections_keep_all_vertex_contributors_and_generated_tracks(ruled, tmp_path):
    items = sections(top_width=6, top_depth=5)
    before = input_snapshot(items)
    expected = legacy(items, ruled)
    shape, profiles, contexts, operation = native_history(items, ruled)
    assert_same_solid(shape, expected, tmp_path / "formal.step")
    records, actual_tracks = [], set()
    members = set(shape.Edges())
    for index, ((wire, _), contributors) in enumerate(zip(profiles, contexts)):
        assert set(contributors) == set(wire.Vertices()) and len(contributors) == 4
        assert all(len(originals) == 2 for originals in contributors.values())
        for vertex, originals in contributors.items():
            generated = [cq.Shape.cast(item) for item in topology._history_shapes(operation.Generated(vertex.wrapped))]
            tracks = set(generated) & members
            actual_tracks.update(tracks)
            records.append({"section": index, "input_count": len(originals), "point_mm": vertex.Center().toTuple(),
                            "actual_generated_edge_count": len(tracks)})
    assert len(actual_tracks) == 4
    assert input_snapshot(items) == before
    (tmp_path / "vertex-history.json").write_text(json.dumps(records, indent=2) + "\n")


@pytest.mark.parametrize("ruled", [False, True])
@pytest.mark.parametrize("dimensions", [
    (10, 8, 10, 8, 8, "XY", (0, 0, 0), False),
    (12, 9, 12, 9, 11, "XY", (3, -4, 5), True),
    (10, 8, 6, 5, 8, "XY", (0, 0, 0), True),
    (10, 8, 6, 5, -8, "XZ", (11, -6, 4), False),
    (12, 9, 7, 5, 9, "YZ", (-3, 4, 9), True),
])
def test_weld_loft_product_sources_material_step_and_inputs_follow_world_variants(ruled, dimensions, tmp_path):
    items = sections(*dimensions)
    before = input_snapshot(items)
    expected = legacy(items, ruled)
    shape = product(items, ruled)
    path = tmp_path / "product.step"
    assert_same_solid(shape, expected, path)
    assert input_snapshot(items) == before
    restored = cq.importers.importStep(str(path)).val()
    (tmp_path / "material.json").write_text(json.dumps({
        "valid": shape.isValid(), "solids": len(shape.Solids()), "volume_mm3": shape.Volume(),
        "extra_mm3": shape.cut(expected).Volume(), "missing_mm3": expected.cut(shape).Volume(),
        "inputs_unchanged": True,
    }, indent=2) + "\n")
    assert_cap_sources(shape, restored=restored)


@pytest.mark.parametrize("ruled", [False, True])
def test_explicit_welded_loft_primitive_uses_formal_section_history_and_keeps_track_ambiguity(ruled, tmp_path):
    items = sections()
    expected = legacy(items, ruled)
    before = input_snapshot(items)
    shape = topology.loft([item[4] for item in items],
                          [_plane_for_sketch(item[0], item[2]).location for item in items],
                          "weld-loft", ["bottom", "top"], ruled,
                          ["feature-stamp", "bottom-stamp", "top-stamp"],
                          solver_wires=[item[1][0] for item in items], welded_profiles=[True, True])
    assert_same_solid(shape, expected, tmp_path / "primitive.step")
    assert input_snapshot(items) == before
    assert_cap_sources(shape)
