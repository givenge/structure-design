import cadquery as cq
import pytest
from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse
from OCP.TopTools import TopTools_ListOfShape

from app import topology


@pytest.mark.parametrize("count", [0, 1, 3])
def test_history_list_consumption_preserves_order_duplicates_and_builder_list(count):
    vertices = [cq.Vertex.makeVertex(1, 2, 3), cq.Vertex.makeVertex(4, 5, 6)]
    expected = [vertices[0], vertices[1], vertices[0]][:count]
    shapes = TopTools_ListOfShape()
    for item in expected:
        shapes.Append(item.wrapped)
    for _ in range(2):
        actual = list(topology._history_shapes(shapes))
        assert len(actual) == len(shapes) == count
        assert all(item.IsSame(reference.wrapped) for item, reference in zip(actual, expected))
    assert list(topology._history_shapes(expected)) == expected


@pytest.mark.parametrize("count", [0, 3])
def test_history_list_consumption_does_not_request_native_iterator_termination(count):
    class SizedHistory:
        def __len__(self):
            return count

        def __iter__(self):
            self.index = 0
            return self

        def __next__(self):
            assert self.index < count, "native iterator termination must not be requested"
            self.index += 1
            return self.index

    assert list(topology._history_shapes(SizedHistory())) == list(range(1, count + 1))


def test_actual_builder_histories_keep_every_member_in_the_same_order():
    left = topology.box(4, 4, 4, "left")
    right = topology.translated(topology.box(4, 4, 4, "right"), (2, 1, 1))
    operation = BRepAlgoAPI_Fuse(left.wrapped, right.wrapped)
    operation.Build()
    for original in [left, right]:
        for member in topology._members(original):
            for method in [operation.Modified, operation.Generated]:
                shapes = method(member.wrapped)
                expected = list(shapes)
                actual = list(topology._history_shapes(shapes))
                assert len(actual) == len(expected) == len(shapes)
                assert all(item.IsSame(reference) for item, reference in zip(actual, expected))


@pytest.mark.parametrize("kind,source_count", [("box", 26), ("cylinder", 5)])
def test_template_adjacency_enumerates_each_face_and_edge_only_once(monkeypatch, kind, source_count):
    shape = cq.Solid.makeBox(4, 5, 6) if kind == "box" else cq.Solid.makeCylinder(3, 6)
    faces, edges = shape.Faces(), shape.Edges()
    face_calls, edge_calls = {}, {}
    face_edges, edge_vertices = cq.Face.Edges, cq.Edge.Vertices

    def counted_edges(face):
        face_calls[face] = face_calls.get(face, 0) + 1
        return face_edges(face)

    def counted_vertices(edge):
        edge_calls[edge] = edge_calls.get(edge, 0) + 1
        return edge_vertices(edge)

    monkeypatch.setattr(cq.Face, "Edges", counted_edges)
    monkeypatch.setattr(cq.Edge, "Vertices", counted_vertices)
    topology._template_sources(shape, [(face, str(index)) for index, face in enumerate(faces)], kind)
    assert face_calls == {face: 1 for face in faces}
    assert edge_calls == {edge: 1 for edge in edges}
    assert len(topology.entries(shape)) == source_count
    assert all(topology.describe(shape, item)["source_status"] == "unique" for item in topology.entries(shape))
