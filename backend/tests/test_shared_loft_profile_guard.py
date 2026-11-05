from types import SimpleNamespace

import cadquery as cq
import pytest
from OCP.BRep import BRep_Tool
from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy, BRepBuilderAPI_MakeEdge
from OCP.BRepTools import BRepTools_WireExplorer
from OCP.TopExp import TopExp
from OCP.TopTools import TopTools_DataMapOfShapeShape, TopTools_HSequenceOfShape

from app import topology
from app.cad import _authored_edges
from test_coincident_sketch_topology import shared_arc_sketch, solved
from test_curve_handle_probe import curve_record, same_curve_and_trim
from test_reshape_wire_loft_probe import single_wire


def test_product_loft_profile_rejects_distinct_authors_on_same_curve_and_complete_trim():
    curve = curve_record(cq.Edge.makeLine((0, 0, 0), (10, 0, 0)))[0]
    authors = {entity_id: cq.Edge(BRepBuilderAPI_MakeEdge(curve, 0.0, 10.0).Edge())
               for entity_id in ("first", "second")}
    assert not authors["first"].isSame(authors["second"])
    assert same_curve_and_trim(curve_record(authors["first"]), curve_record(authors["second"]))
    inputs, outputs = TopTools_HSequenceOfShape(), TopTools_HSequenceOfShape()
    for author in authors.values():
        inputs.Append(single_wire(author))
    topology.ShapeAnalysis_FreeBounds.ConnectWiresToWires_s(
        inputs, 1e-6, False, outputs, TopTools_DataMapOfShapeShape())
    assert outputs.Length() == 1
    wire = cq.Wire(outputs.Value(1))
    assert wire.isValid() and len(wire.Edges()) == 2 and wire.Length() == pytest.approx(20)
    assert all(all(same_curve_and_trim(curve_record(edge), curve_record(author))
                   for author in authors.values()) for edge in wire.Edges())
    with pytest.raises(ValueError, match="one-to-one"):
        topology._loft_profile_wire(authors, cq.Location())


def test_product_loft_profile_rejects_unknown_curve_context_without_geometry_fallback(monkeypatch):
    item = solved(shared_arc_sketch())
    connect = topology.ShapeAnalysis_FreeBounds.ConnectWiresToWires_s
    verified = []

    def copied_connector(inputs, tolerance, shared, outputs, vertices):
        connect(inputs, tolerance, shared, outputs, vertices)
        assert outputs.Length() == 1
        original = cq.Wire(outputs.Value(1))
        copied = cq.Shape.cast(BRepBuilderAPI_Copy(original.wrapped, True, False).Shape())
        assert original.isValid() and original.IsClosed() and copied.isValid() and copied.IsClosed()
        assert copied.Length() == pytest.approx(original.Length())
        assert len(copied.Edges()) == len(original.Edges()) == len(item[4])
        assert not any(same_curve_and_trim(curve_record(edge), curve_record(author))
                       for edge in copied.Edges() for author in item[4].values())
        outputs.SetValue(1, copied.wrapped)
        verified.append(True)

    monkeypatch.setattr(topology, "ShapeAnalysis_FreeBounds",
                        SimpleNamespace(ConnectWiresToWires_s=copied_connector))
    with pytest.raises(ValueError, match="one-to-one"):
        topology._loft_profile_wire(item[4], cq.Location())
    assert verified == [True]


def test_product_loft_profile_rejects_unknown_explicit_solver_wire_context():
    item = solved(shared_arc_sketch())
    original = item[1][0]
    copied = cq.Shape.cast(BRepBuilderAPI_Copy(original.wrapped, True, False).Shape())
    assert original.isValid() and original.IsClosed() and copied.isValid() and copied.IsClosed()
    assert copied.Length() == pytest.approx(original.Length())
    assert len(copied.Edges()) == len(original.Edges()) == len(item[4])
    assert not any(same_curve_and_trim(curve_record(edge), curve_record(author))
                   for edge in copied.Edges() for author in item[4].values())
    with pytest.raises(ValueError, match="one-to-one"):
        topology._loft_profile_wire(item[4], cq.Location(), solver_wire=copied)


def profile_input_snapshot(item):
    solver = item[1][0]
    edges = [*item[4].values(), *solver.Edges()]
    return {"wire_flags": tuple(getattr(solver.wrapped, flag)() for flag in
                                ("Free", "Modified", "Checked", "Closed", "Orientation")),
            "edges": [(edge, edge.wrapped.Orientation(), curve_record(edge),
                       edge.wrapped.TShape().Curves().Extent(),
                       [(vertex, vertex.toTuple(), BRep_Tool.Tolerance_s(vertex.wrapped),
                         vertex.wrapped.Orientation()) for vertex in edge.Vertices()]) for edge in edges]}


def assert_profile_inputs_unchanged(item, before):
    current = profile_input_snapshot(item)
    assert current["wire_flags"] == before["wire_flags"]
    assert len(current["edges"]) == len(before["edges"])
    for now, old in zip(current["edges"], before["edges"]):
        assert now[0].isSame(old[0]) and now[1] == old[1]
        assert same_curve_and_trim(now[2], old[2]) and now[3] == old[3]
        assert len(now[4]) == len(old[4])
        for vertex, previous in zip(now[4], old[4]):
            assert vertex[0].isSame(previous[0]) and vertex[1:] == previous[1:]


def actual_wire_traversal(wire):
    explorer = BRepTools_WireExplorer(wire.wrapped)
    edges = []
    while explorer.More():
        edges.append(cq.Shape.cast(explorer.Current()))
        explorer.Next()
    return edges


def endpoint_connection_matrix(edges):
    vertices = [vertex for edge in edges for vertex in
                (TopExp.FirstVertex_s(edge.wrapped, True), TopExp.LastVertex_s(edge.wrapped, True))]
    return [[first.IsSame(second) for second in vertices] for first in vertices]


@pytest.mark.parametrize("radius,z", [(6, 0), (8, 6.5), (7, 13)])
def test_shared_loft_material_gates_preserve_sketch_inputs_and_formal_connections(radius, z):
    item = solved(shared_arc_sketch(radius), origin=(0, 0, z))
    before = profile_input_snapshot(item)
    assert _authored_edges(item) is None
    assert_profile_inputs_unchanged(item, before)
    authors = _authored_edges(item, face_profile=True)
    assert authors is not None and set(authors) == set(item[4])
    assert all(edge.isSame(item[4][entity]) for entity, edge in authors.items())
    assert_profile_inputs_unchanged(item, before)
    face, retained = topology._profile_face(authors, cq.Location(cq.Vector(0, 0, z)), copy_inputs=True)
    assert face.isValid() and set(retained) == {"chord-a", "radial-start", "outer-b", "radial-end"}
    assert_profile_inputs_unchanged(item, before)
    wire, actual = topology._loft_profile_wire(authors, cq.Location(), solver_wire=item[1][0])
    traversed, reference = actual_wire_traversal(wire), actual_wire_traversal(item[1][0])
    assert wire.isValid() and wire.IsClosed() and len(wire.Vertices()) == 6
    assert len(traversed) == len(reference) == len(actual) == len(wire.Edges()) == 6
    assert set(traversed) == set(actual.values())
    assert all(same_curve_and_trim(curve_record(edge), curve_record(old))
               and edge.wrapped.Orientation() == old.wrapped.Orientation()
               for edge, old in zip(traversed, reference))
    assert endpoint_connection_matrix(traversed) == endpoint_connection_matrix(reference)
    assert all(TopExp.LastVertex_s(first.wrapped, True).IsSame(TopExp.FirstVertex_s(second.wrapped, True))
               for first, second in zip(traversed, traversed[1:] + traversed[:1]))


def test_shared_loft_rejects_connections_corrupted_by_actual_makewire_vertex_updates():
    item = solved(shared_arc_sketch(8), origin=(0, 0, 6.5))
    before = profile_input_snapshot(item)
    # Reproduce the old material gate's in-place kernel weld before formal reconnection.
    topology._profile_wire(item[4], cq.Location())
    face, _ = topology._profile_face(item[4], cq.Location())
    assert face.isValid()
    assert any(vertex[1:] != old[1:]
               for edge, previous in zip(profile_input_snapshot(item)["edges"], before["edges"])
               for vertex, old in zip(edge[4], previous[4]))
    solver = item[1][0]
    assert solver.isValid() and solver.IsClosed() and len(actual_wire_traversal(solver)) == 6
    assert all(any(same_curve_and_trim(curve_record(author), curve_record(edge)) for edge in solver.Edges())
               for author in item[4].values())
    with pytest.raises(ValueError, match="traversal|endpoint connections"):
        topology._loft_profile_wire(item[4], cq.Location(), solver_wire=solver)
