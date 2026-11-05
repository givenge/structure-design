"""Candidate construction uses actual ReShape descendants, not old connector identity."""

import cadquery as cq
import pytest
from OCP.BRep import BRep_Builder
from OCP.BRepTools import BRepTools_ReShape
from OCP.ShapeAnalysis import ShapeAnalysis_FreeBounds
from OCP.TopAbs import TopAbs_FORWARD
from OCP.TopTools import TopTools_DataMapOfShapeShape, TopTools_HSequenceOfShape
from OCP.TopoDS import TopoDS_Wire

from app import topology
from test_coincident_sketch_topology import line_sketch, shared_arc_sketch, solved
from test_shared_loft_probe import restored_step, sections


BASE_SOURCE_KEY = topology.source_key


def single_wire(edge):
    builder, wire = BRep_Builder(), TopoDS_Wire()
    builder.MakeWire(wire)
    builder.Add(wire, edge.wrapped)
    return wire


def formal_reshaped_wires(author_edges):
    inputs, legacy = TopTools_HSequenceOfShape(), TopTools_HSequenceOfShape()
    for edge in author_edges.values():
        inputs.Append(single_wire(edge))
    vertices = TopTools_DataMapOfShapeShape()
    ShapeAnalysis_FreeBounds.ConnectWiresToWires_s(inputs, 1e-6, False, legacy, vertices)
    reshape = BRepTools_ReShape()
    for edge in author_edges.values():
        for vertex in edge.Vertices():
            current, visited = vertex.wrapped, set()
            while vertices.IsBound(current):
                target = vertices.Find(current)
                if target.IsSame(current) or cq.Shape.cast(current) in visited:
                    break
                visited.add(cq.Shape.cast(current))
                reshape.Replace(current.Oriented(TopAbs_FORWARD), target.Oriented(TopAbs_FORWARD))
                current = target
    descendants = {}
    new_inputs = TopTools_HSequenceOfShape()
    for index, (entity_id, original) in enumerate(author_edges.items(), start=1):
        descendant = cq.Shape.cast(reshape.Apply(original.wrapped))
        modified = [cq.Shape.cast(item) for item in reshape.History().Modified(original.wrapped)]
        assert descendant.isSame(original) or any(descendant.isSame(item) for item in modified)
        # The connector's input wire still contains the original edge; only its direction may change.
        oriented_original = cq.Wire(inputs.Value(index)).Edges()[0]
        assert oriented_original.isSame(original)
        descendant = cq.Shape.cast(descendant.wrapped.Oriented(oriented_original.wrapped.Orientation()))
        descendants[entity_id] = descendant
        new_inputs.Append(single_wire(descendant))
    outputs = TopTools_HSequenceOfShape()
    ShapeAnalysis_FreeBounds.ConnectWiresToWires_s(new_inputs, 1e-6, True, outputs)
    wires = [cq.Wire(outputs.Value(index)) for index in range(1, outputs.Length() + 1)]
    members = set(edge for wire in wires for edge in wire.Edges())
    assert all(descendant in members for descendant in descendants.values())
    return wires, descendants, reshape, [cq.Wire(legacy.Value(index)) for index in range(1, legacy.Length() + 1)]


@pytest.mark.parametrize("kind", ["shared", "weld"])
def test_official_reshape_descendants_are_actual_new_shared_wire_members(kind):
    from app.cad import _authored_edges
    item = solved(shared_arc_sketch() if kind == "shared" else line_sketch("weld"))
    assert _authored_edges(item) is None
    assert _authored_edges(item, face_profile=True) == (item[4] if kind == "shared" else None)
    wires, descendants, history, legacy = formal_reshaped_wires(item[4])
    assert len(wires) == 1 and wires[0].IsClosed() and wires[0].isValid()
    assert len(wires[0].Edges()) == len(descendants) == len(item[4])
    for entity_id, original in item[4].items():
        modified = [cq.Shape.cast(item) for item in history.History().Modified(original.wrapped)]
        assert descendants[entity_id].isSame(original) or any(item.isSame(descendants[entity_id]) for item in modified)
        assert not any(descendants[entity_id].isSame(edge) for wire in legacy for edge in wire.Edges())


def formal_wires_in_connector_order(author_edges):
    from test_curve_handle_probe import curve_record, same_curve_and_trim
    _, descendants, history, legacy = formal_reshaped_wires(author_edges)
    records = {entity_id: curve_record(edge) for entity_id, edge in author_edges.items()}
    result, used = [], set()
    for old_wire in legacy:
        builder, new_wire = BRep_Builder(), TopoDS_Wire()
        builder.MakeWire(new_wire)
        for old_edge in old_wire.Edges():
            old_record = curve_record(old_edge)
            # Curve object/range is used only to choose assembly order; identity remains formal Modified.
            candidates = [entity_id for entity_id, record in records.items()
                          if same_curve_and_trim(record, old_record)]
            if len(candidates) != 1 or candidates[0] in used:
                raise ValueError("connector assembly correspondence is not one-to-one")
            entity_id = candidates[0]
            used.add(entity_id)
            edge = descendants[entity_id]
            builder.Add(new_wire, edge.wrapped.Oriented(old_edge.wrapped.Orientation()))
        new_wire.Closed(old_wire.wrapped.Closed())
        result.append(cq.Wire(new_wire))
    assert used == set(author_edges)
    members = set(edge for wire in result for edge in wire.Edges())
    assert all(edge in members for edge in descendants.values())
    return result, descendants, history, legacy


@pytest.mark.parametrize("ruled", [False, True])
@pytest.mark.parametrize("count", [2, 3])
def test_probe_formal_descendants_in_connector_order_preserve_legacy_material(monkeypatch, tmp_path, ruled, count):
    data, locations, ids = sections(count)
    histories = []
    def profile_wire(author_edges, location):
        wires, descendants, history, legacy = formal_wires_in_connector_order(author_edges)
        assert len(wires) == 1 and wires[0].IsClosed() and wires[0].isValid()
        for entity_id, original in author_edges.items():
            modified = [cq.Shape.cast(item) for item in history.History().Modified(original.wrapped)]
            assert descendants[entity_id].isSame(original) or any(item.isSame(descendants[entity_id]) for item in modified)
        histories.append((history, descendants))
        wire = wires[0].moved(location)
        actual = {entity_id: edge.moved(location) for entity_id, edge in descendants.items()}
        assert all(edge in set(wire.Edges()) for edge in actual.values())
        return wire, actual
    monkeypatch.setattr(topology, "_profile_wire", profile_wire)
    shape = topology.loft([item[4] for item in data], locations, "formal-ordered", ids, ruled)
    expected = cq.Solid.makeLoft([item[1][0].moved(location) for item, location in zip(data, locations)], ruled)
    assert shape.isValid() and len(shape.Solids()) == 1
    baseline = restored_step(expected, tmp_path / "ordered-legacy.step")
    candidate = restored_step(shape, tmp_path / "ordered-candidate.step")
    differences = candidate.cut(baseline).Volume(), baseline.cut(candidate).Volume()
    assert shape.Volume() == pytest.approx(baseline.Volume(), rel=1e-7)
    assert all(value < 1e-6 for value in differences)


def test_shared_reconnection_without_connector_order_still_has_invalid_smooth_loft(monkeypatch):
    data, locations, ids = sections(3)
    def profile_wire(author_edges, location):
        wires, descendants, _, _ = formal_reshaped_wires(author_edges)
        assert len(wires) == 1 and wires[0].IsClosed() and wires[0].isValid()
        return wires[0].moved(location), {entity_id: edge.moved(location) for entity_id, edge in descendants.items()}
    monkeypatch.setattr(topology, "_profile_wire", profile_wire)
    shape = topology.loft([item[4] for item in data], locations, "reconnected", ids, False)
    assert not shape.isValid()


def test_connector_order_rejects_distinct_authors_on_same_curve_and_complete_trim():
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
    from test_curve_handle_probe import curve_record
    curve = curve_record(cq.Edge.makeLine(cq.Vector(0, 0, 0), cq.Vector(10, 0, 0)))[0]
    edges = {"first": cq.Edge(BRepBuilderAPI_MakeEdge(curve, 0.0, 10.0).Edge()),
             "second": cq.Edge(BRepBuilderAPI_MakeEdge(curve, 0.0, 10.0).Edge())}
    assert not edges["first"].isSame(edges["second"])
    with pytest.raises(ValueError, match="one-to-one"):
        formal_wires_in_connector_order(edges)


def test_connector_order_rejects_unknown_curve_context_without_geometry_fallback(monkeypatch):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
    from test_curve_handle_probe import curve_record, same_curve_and_trim
    item = solved(shared_arc_sketch())
    original = formal_reshaped_wires
    def copied_connector(author_edges):
        wires, descendants, history, legacy = original(author_edges)
        copied = [cq.Shape.cast(BRepBuilderAPI_Copy(wire.wrapped, True, False).Shape()) for wire in legacy]
        assert all(wire.isValid() and wire.IsClosed() for wire in copied)
        assert sum(wire.Length() for wire in copied) == pytest.approx(sum(wire.Length() for wire in legacy))
        assert not any(same_curve_and_trim(curve_record(edge), curve_record(author))
                       for wire in copied for edge in wire.Edges() for author in author_edges.values())
        return wires, descendants, history, copied
    monkeypatch.setitem(globals(), "formal_reshaped_wires", copied_connector)
    with pytest.raises(ValueError, match="one-to-one"):
        formal_wires_in_connector_order(item[4])


@pytest.mark.parametrize("ruled", [False, True])
def test_solver_only_weld_loft_keeps_legacy_step_and_formal_boundary_sources(tmp_path, ruled):
    from app.cad import _authored_edges, _make_feature, _plane_for_sketch
    from test_coincident_sketch_topology import SHELL
    ids = ["weld0", "weld1"]
    data = [solved(line_sketch("weld"), origin=(0, 0, height)) for height in (0, 8)]
    assert all(item[0]["closed_wire_count"] == 1 and _authored_edges(item) is None
               and _authored_edges(item, face_profile=True) is None for item in data)
    shape = _make_feature({"type": "loft", "feature_id": "weld-loft"},
                          {"section_sketch_ids": ids, "ruled": ruled}, SHELL,
                          dict(zip(ids, data)), [], [], [])
    expected = cq.Solid.makeLoft([item[1][0].moved(_plane_for_sketch(item[0], item[2]).location)
                                 for item in data], ruled)
    assert shape.isValid() and len(shape.Solids()) == 1
    for index, section_id in enumerate(ids):
        origin = ["loft", "weld-loft", section_id]
        assert topology.resolve(shape, "face", BASE_SOURCE_KEY(*origin, "cap", ("start", "end")[index]))[0] == "unique"
        for entity_id in data[index][4]:
            assert topology.resolve(shape, "edge", BASE_SOURCE_KEY(
                *origin, "section", section_id, "entity", entity_id, "boundary"))[0] == "unique"
    assert sum(topology.describe(shape, edge)["source_status"] == "ambiguous" for edge in shape.Edges()) == 4
    assert all(topology.describe(shape, vertex)["source_status"] == "untracked" for vertex in shape.Vertices())
    baseline = restored_step(expected, tmp_path / "weld-legacy.step")
    candidate = restored_step(shape, tmp_path / "weld-candidate.step")
    assert candidate.cut(baseline).Volume() < 1e-6
    assert baseline.cut(candidate).Volume() < 1e-6


def test_formal_ordered_smooth_loft_has_real_generated_authors_caps_and_same_classification(monkeypatch):
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.TopAbs import TopAbs_IN, TopAbs_OUT
    from OCP.gp import gp_Pnt
    from test_coincident_sketch_topology import SURVIVING, CONSUMED
    data, locations, ids = sections(3)
    def profile_wire(author_edges, location):
        wires, descendants, history, _ = formal_wires_in_connector_order(author_edges)
        wire = wires[0].moved(location)
        actual = {entity_id: edge.moved(location) for entity_id, edge in descendants.items()}
        for entity_id, original in author_edges.items():
            changed = [cq.Shape.cast(item) for item in history.History().Modified(original.wrapped)]
            assert descendants[entity_id].isSame(original) or any(item.isSame(descendants[entity_id]) for item in changed)
            assert actual[entity_id] in set(wire.Edges())
        return wire, actual
    monkeypatch.setattr(topology, "_profile_wire", profile_wire)
    shape = topology.loft([item[4] for item in data], locations, "formal-ordered", ids, False)
    expected = cq.Solid.makeLoft([item[1][0].moved(location) for item, location in zip(data, locations)], False)
    assert shape.isValid() and len(shape.Solids()) == 1
    for entity_id in (*SURVIVING, *CONSUMED):
        key = BASE_SOURCE_KEY("loft", "formal-ordered", ids, "generated", "Face",
                              [(section_id, entity_id) for section_id in ids])
        status, face = topology.resolve(shape, "face", key)
        assert status == "unique" and face.Area() > 0
    for role, section_id in (("start", ids[0]), ("end", ids[-1])):
        assert topology.resolve(shape, "face", BASE_SOURCE_KEY("loft", "formal-ordered", section_id, "cap", role))[0] == "unique"
    for item in (shape, expected):
        classifier = BRepClass3d_SolidClassifier(item.wrapped)
        classifier.PerformInfinitePoint(1e-7)
        assert classifier.State() == TopAbs_OUT
        classifier.Perform(gp_Pnt(0, 4, 4), 1e-7)
        assert classifier.State() == TopAbs_IN
        classifier.Perform(gp_Pnt(0, 1, 4), 1e-7)
        assert classifier.State() == TopAbs_OUT
