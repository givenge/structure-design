"""Read-only binding/constructor evidence, not an alternate topology identity policy."""

import cadquery as cq
import pytest
from OCP.BRep import BRep_Tool
from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy, BRepBuilderAPI_MakeEdge
from OCP.TopLoc import TopLoc_Location

from app.cad import _authored_edges
from test_coincident_sketch_topology import line_sketch, shared_arc_sketch, solved


def curve_record(edge):
    location = TopLoc_Location()
    curve = BRep_Tool.Curve_s(edge.wrapped, location, 0.0, 0.0)
    return curve, curve.This(), BRep_Tool.Range_s(edge.wrapped), location


def same_curve_and_trim(first, second):
    return first[1] is second[1] and first[2] == second[2] and first[3].IsEqual(second[3])


def candidate_map(authored, actual):
    originals = {entity_id: curve_record(edge) for entity_id, edge in authored.items()}
    records = [curve_record(edge) for edge in actual]
    return {entity_id: [index for index, record in enumerate(records) if same_curve_and_trim(original, record)]
            for entity_id, original in originals.items()}


def line(start=0, end=10):
    return cq.Edge.makeLine(cq.Vector(start, 0, 0), cq.Vector(end, 0, 0))


def on_curve(curve, first, last):
    return cq.Edge(BRepBuilderAPI_MakeEdge(curve, first, last).Edge())


def test_shared_arc_combine_keeps_exact_curve_handles_and_full_parameter_ranges():
    item = solved(shared_arc_sketch())
    actual = item[1][0].Edges()
    assert len(actual) == len(item[4]) == 6
    matches = candidate_map(item[4], actual)
    assert all(len(indices) == 1 for indices in matches.values())
    assert len({indices[0] for indices in matches.values()}) == 6
    assert not any(edge.isSame(target) for edge in item[4].values() for target in actual)


def test_solver_only_weld_keeps_curve_and_trim_without_proving_vertex_identity():
    item = solved(line_sketch("weld"))
    actual = item[1][0].Edges()
    matches = candidate_map(item[4], actual)
    assert all(len(indices) == 1 for indices in matches.values())
    assert _authored_edges(item) is None
    assert any(not any(vertex.isSame(old_vertex) for old_vertex in original.Vertices())
               for entity_id, indices in matches.items()
               for original in (item[4][entity_id],)
               for vertex in actual[indices[0]].Vertices())


def test_separately_constructed_equal_geometry_has_distinct_curve_objects():
    first, second = line(), line()
    records = curve_record(first), curve_record(second)
    assert records[0][1] is not records[1][1]
    assert records[0][2] == records[1][2]
    assert records[0][3].IsEqual(records[1][3])
    assert first.Length() == second.Length()
    actual = [edge for wire in cq.Wire.combine([first, second]) for edge in wire.Edges()]
    matches = candidate_map({"first": first, "second": second}, actual)
    assert all(len(indices) == 1 for indices in matches.values())
    assert matches["first"] != matches["second"]


def test_same_curve_same_trim_distinct_authors_cannot_be_unique_by_curve_identity():
    base = curve_record(line())[0]
    first, second = on_curve(base, 0, 10), on_curve(base, 0, 10)
    assert not first.isSame(second)
    assert same_curve_and_trim(curve_record(first), curve_record(second))
    actual = [edge for wire in cq.Wire.combine([first, second]) for edge in wire.Edges()]
    matches = candidate_map({"first": first, "second": second}, actual)
    assert actual and matches["first"] == matches["second"]
    assert all(sum(index in indices for indices in matches.values()) == 2 for index in matches["first"])


def test_same_curve_different_trims_keep_exact_distinct_ranges_after_combine():
    base = curve_record(line())[0]
    first, second = on_curve(base, 0, 4), on_curve(base, 4, 10)
    records = curve_record(first), curve_record(second)
    assert records[0][1] is records[1][1]
    assert records[0][2] == (0.0, 4.0) and records[1][2] == (4.0, 10.0)
    actual = [edge for wire in cq.Wire.combine([first, second]) for edge in wire.Edges()]
    matches = candidate_map({"first": first, "second": second}, actual)
    assert all(len(indices) == 1 for indices in matches.values())
    assert matches["first"] != matches["second"]


@pytest.mark.parametrize("copy_geometry", [False, True])
def test_copy_has_formal_modified_history_even_when_curve_handle_changes(copy_geometry):
    original = line()
    operation = BRepBuilderAPI_Copy(original.wrapped, copy_geometry, False)
    copied = cq.Shape.cast(operation.Shape())
    first, second = curve_record(original), curve_record(copied)
    assert (first[1] is second[1]) is (not copy_geometry)
    assert first[2] == second[2]
    assert not original.isSame(copied)
    modified = [cq.Shape.cast(item) for item in operation.Modified(original.wrapped)]
    assert len(modified) == 1 and modified[0].isSame(copied)


def test_same_curve_handle_with_different_location_is_not_the_same_edge_context():
    original = line()
    placed = original.moved(cq.Location(cq.Vector(100, 0, 0)))
    first, second = curve_record(original), curve_record(placed)
    assert first[1] is second[1] and first[2] == second[2]
    assert not first[3].IsEqual(second[3])
    assert not same_curve_and_trim(first, second)
    transformed_curve = BRep_Tool.Curve_s(placed.wrapped, 0.0, 0.0)
    assert transformed_curve.This() is not first[1]


@pytest.mark.parametrize("kind", ["shared", "weld"])
def test_probe_vertex_map_reshape_history_does_not_identify_existing_output_edge(kind):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeWire
    from OCP.BRepTools import BRepTools_ReShape
    from OCP.ShapeAnalysis import ShapeAnalysis_FreeBounds
    from OCP.TopTools import TopTools_DataMapOfShapeShape, TopTools_HSequenceOfShape

    item = solved(shared_arc_sketch() if kind == "shared" else line_sketch("weld"))
    inputs, outputs = TopTools_HSequenceOfShape(), TopTools_HSequenceOfShape()
    for edge in item[4].values():
        inputs.Append(BRepBuilderAPI_MakeWire(edge.wrapped).Wire())
    vertices = TopTools_DataMapOfShapeShape()
    ShapeAnalysis_FreeBounds.ConnectWiresToWires_s(inputs, 1e-6, False, outputs, vertices)
    actual = [edge for index in range(1, outputs.Length() + 1)
              for edge in cq.Wire(outputs.Value(index)).Edges()]
    matches = candidate_map(item[4], actual)
    reshape = BRepTools_ReShape()
    substitutions = 0
    for edge in item[4].values():
        for original in edge.Vertices():
            current = original.wrapped
            visited = set()
            while vertices.IsBound(current):
                replacement = vertices.Find(current)
                if replacement.IsSame(current) or cq.Shape.cast(current) in visited:
                    break
                visited.add(cq.Shape.cast(current))
                reshape.Replace(current, replacement)
                substitutions += 1
                current = replacement
    assert substitutions
    for entity_id, edge in item[4].items():
        reconstructed = cq.Shape.cast(reshape.Apply(edge.wrapped))
        target = actual[matches[entity_id][0]]
        modified = [cq.Shape.cast(value) for value in reshape.History().Modified(edge.wrapped)]
        if not reconstructed.isSame(edge):
            assert any(value.isSame(reconstructed) for value in modified)
        assert not reconstructed.isSame(target)
        assert same_curve_and_trim(curve_record(reconstructed), curve_record(target))
