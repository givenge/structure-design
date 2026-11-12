import cadquery as cq
import pytest
from OCP.IFSelect import IFSelect_RetDone
from OCP.STEPConstruct import STEPConstruct
from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer
from OCP.StepShape import StepShape_AdvancedFace, StepShape_EdgeCurve, StepShape_VertexPoint
from OCP.Transfer import Transfer_SimpleBinderOfTransient

from app import _native_topology_history as native


@pytest.fixture
def writer_box():
    shape = cq.Workplane("XY").box(10, 12, 14).val()
    writer = STEPControl_Writer()
    assert writer.Transfer(shape.wrapped, STEPControl_AsIs) == IFSelect_RetDone
    return writer, shape


def test_complete_writer_history_covers_real_edges_faces_vertices(writer_box):
    writer, shape = writer_box
    members = shape.Edges() + shape.Faces() + shape.Vertices()
    ids = native.step_entity_ids(writer, [item.wrapped for item in members])
    expected = {index for index in range(1, writer.Model().NbEntities() + 1)
                if isinstance(writer.Model().Value(index), (StepShape_EdgeCurve, StepShape_AdvancedFace, StepShape_VertexPoint))}
    assert len(ids) == len(set(ids)) == 26 and set(ids) == expected
    assert native.step_entity_ids(writer, [item.wrapped.Reversed() for item in members]) == ids
    for entity_id, member in zip(ids, members):
        entity = writer.Model().Value(entity_id)
        first_result = STEPConstruct.FindEntity_s(writer.WS().TransferWriter().FinderProcess(), member.wrapped)
        assert entity is first_result


@pytest.mark.parametrize("variant", ["copy", "located", "separate_equal"])
def test_writer_history_requires_exact_native_member_including_location(writer_box, variant):
    writer, shape = writer_box
    original = shape.Edges()[0]
    changed = {"copy": lambda: original.copy(),
               "located": lambda: original.moved(cq.Location(cq.Vector(1, 0, 0))),
               "separate_equal": lambda: cq.Workplane("XY").box(10, 12, 14).val().Edges()[0]}[variant]()
    with pytest.raises(ValueError, match="one unique entity"):
        native.step_entity_ids(writer, [changed.wrapped])


def test_writer_history_rejects_repeated_input_and_unsupported_shape(writer_box):
    writer, shape = writer_box
    edge = shape.Edges()[0].wrapped
    with pytest.raises(ValueError, match="repeats the same native member"):
        native.step_entity_ids(writer, [edge, edge.Reversed()])
    with pytest.raises(ValueError, match="requires an edge, face or vertex"):
        native.step_entity_ids(writer, [shape.wrapped])


def test_first_find_entity_does_not_hide_a_later_distinct_result(writer_box):
    writer, shape = writer_box
    first, second = shape.Edges()[:2]
    process = writer.WS().TransferWriter().FinderProcess()
    first_entity = STEPConstruct.FindEntity_s(process, first.wrapped)

    def binder(edge):
        entity = STEPConstruct.FindEntity_s(process, edge.wrapped)
        matches = [process.MapItem(index) for index in range(1, process.NbMapped() + 1)
                   if isinstance(process.MapItem(index), Transfer_SimpleBinderOfTransient)
                   and process.MapItem(index).Result() is entity]
        assert matches
        return matches[0]

    binder(first).AddResult(binder(second))
    assert STEPConstruct.FindEntity_s(process, first.wrapped) is first_entity
    with pytest.raises(ValueError, match="one unique entity"):
        native.step_entity_ids(writer, [first.wrapped])
