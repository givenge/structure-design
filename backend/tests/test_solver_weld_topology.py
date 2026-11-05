"""Actual solver welds retain material and formal authors without picking a merged vertex."""

import copy

import cadquery as cq
import pytest
from OCP.BRep import BRep_Tool

from app import topology
from app.cad import _face_topology_signature, _make_feature, _plane_for_sketch
from test_coincident_sketch_topology import SHELL, assert_same_solid, line_sketch, solved


def weld_item(width=10, depth=8, plane="XY", origin=(0, 0, 0), reverse_map=False):
    sketch = copy.deepcopy(line_sketch("weld"))
    sketch["plane"] = plane
    for entity in sketch["entities"]:
        for field in ("start", "end"):
            x, y = entity[field]
            entity[field] = [x * width / 10, y * depth / 8]
    sketch["entities"][0]["end"][0] = width - 0.5e-6
    item = solved(sketch, origin=origin)
    return (*item[:4], dict(reversed(list(item[4].items())))) if reverse_map else item


@pytest.mark.parametrize("width,depth,height,plane,origin,reverse_map", [
    (10, 8, 5, "XY", (0, 0, 0), False),
    (12, 9, 7, "XY", (0, 0, 0), True),
    (10, 8, -5, "XZ", (11, -6, 4), False),
    (12, 9, 7, "YZ", (-3, 4, 9), True),
])
def test_weld_prism_sources_follow_material_placement_and_preserve_original_inputs(
        width, depth, height, plane, origin, reverse_map, tmp_path):
    item = weld_item(width, depth, plane, origin, reverse_map)
    before = {key: set(edge.Vertices()) for key, edge in item[4].items()}
    ranges = {key: BRep_Tool.Range_s(edge.wrapped) for key, edge in item[4].items()}
    parameters = {(key, vertex): BRep_Tool.Parameter_s(vertex.wrapped, edge.wrapped)
                  for key, edge in item[4].items() for vertex in edge.Vertices()}
    points = {vertex: vertex.Center().toTuple() for group in before.values() for vertex in group}
    world = _plane_for_sketch(item[0], item[2])
    expected = cq.Solid.extrudeLinear(item[1][0].copy().moved(world.location), [], world.zDir * height)
    shape = _make_feature({"type": "extrude", "feature_id": "weld"},
                          {"sketch_id": "profile", "length": abs(height), "reverse": height < 0},
                          SHELL, {"profile": item}, [], [], [])
    assert_same_solid(shape, expected, tmp_path / "weld.step")
    restored = cq.importers.importStep(str(tmp_path / "weld.step")).val()
    assert sorted(_face_topology_signature(face)[0] for face in shape.Faces()) == sorted(
        _face_topology_signature(face)[0] for face in restored.Faces())
    assert before == {key: set(edge.Vertices()) for key, edge in item[4].items()}
    assert ranges == {key: BRep_Tool.Range_s(edge.wrapped) for key, edge in item[4].items()}
    assert parameters == {(key, vertex): BRep_Tool.Parameter_s(vertex.wrapped, edge.wrapped)
                          for key, edge in item[4].items() for vertex in edge.Vertices()}
    assert points == {vertex: vertex.Center().toTuple() for group in before.values() for vertex in group}
    for role in ("start", "end"):
        assert topology.resolve(shape, "face", topology.source_key("prism", "weld", "profile", "cap", role))[0] == "unique"
        for entity_id in item[4]:
            assert topology.resolve(shape, "edge", topology.source_key("prism", "weld", "profile", "entity", entity_id, role))[0] == "unique"
    for entity_id in item[4]:
        assert topology.resolve(shape, "face", topology.source_key("prism", "weld", "profile", "entity", entity_id, "side"))[0] == "unique"
    for adjacent in (["line0", "line1"], ["line1", "line2"], ["line2", "line3"], ["line0", "line3"]):
        assert topology.resolve(shape, "edge", topology.source_key("prism", "weld", "profile", "vertex", adjacent))[0] == "ambiguous"
        for role in ("start", "end"):
            assert topology.resolve(shape, "vertex", topology.source_key("prism", "weld", "profile", "vertex", adjacent, role))[0] == "ambiguous"


@pytest.mark.parametrize("corruption", ["curve", "location", "missing_author"])
def test_weld_unknown_author_correspondence_keeps_original_valid_untracked_material(corruption, tmp_path):
    item = weld_item()
    authors = dict(item[4])
    if corruption == "curve":
        entity = item[3]["entities"][0]
        authors["line0"] = cq.Edge.makeLine(cq.Vector(*entity["start"], 0), cq.Vector(*entity["end"], 0))
    elif corruption == "location":
        authors["line0"] = authors["line0"].moved(cq.Location((0, 0, 1)))
    else:
        del authors["line0"]
    damaged = (*item[:4], authors)
    shape = _make_feature({"type": "extrude", "feature_id": "weld"},
                          {"sketch_id": "profile", "length": 5, "reverse": False},
                          SHELL, {"profile": damaged}, [], [], [])
    assert_same_solid(shape, cq.Solid.extrudeLinear(item[1][0], [], cq.Vector(0, 0, 5)), tmp_path / "fallback.step")
    assert not topology.entries(shape)
