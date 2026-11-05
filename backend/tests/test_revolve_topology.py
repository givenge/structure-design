import math

import cadquery as cq
import pytest
from OCP.BRep import BRep_Tool

from app import topology


def rectangle(radius=5, width=4, height=7, order=(0, 1, 2, 3)):
    points = [(radius, 0), (radius + width, 0), (radius + width, height), (radius, height)]
    return {f"line{i}": cq.Edge.makeLine(cq.Vector(*points[i]), cq.Vector(*points[(i + 1) % 4]))
            for i in order}


def revolved(angle=120, radius=5, width=4, height=7, order=(0, 1, 2, 3), generation=None, plane=None):
    plane = plane or cq.Plane.named("XY")
    return topology.revolve(rectangle(radius, width, height, order), plane.location,
                            plane.toWorldCoords((0, 0)), plane.toWorldCoords((0, 1)),
                            angle, "turned", "profile", generation)


def key(*role, generation=None):
    origin = ["revolve", "turned", "profile"]
    if generation:
        origin.append(generation)
    return topology.source_key(*origin, *role)


def all_keys(shape):
    return {source for sources, _ in topology.entries(shape).values() for source in sources}


@pytest.mark.parametrize("angle", [120, 360])
def test_revolve_real_solid_and_step_keep_generated_sides(angle, tmp_path):
    shape = revolved(angle)
    expected_volume = math.pi * (9 ** 2 - 5 ** 2) * 7 * angle / 360
    assert shape.isValid() and len(shape.Solids()) == 1
    assert shape.Volume() == pytest.approx(expected_volume)
    assert all(topology.describe(shape, face)["source_status"] == "unique" for face in shape.Faces())
    for entity in range(4):
        assert topology.resolve(shape, "face", key("entity", f"line{entity}", "side"))[0] == "unique"
    path = tmp_path / "turned.step"
    cq.exporters.export(shape, str(path))
    restored = cq.importers.importStep(str(path)).val()
    assert restored.isValid() and len(restored.Solids()) == 1
    assert restored.Volume() == pytest.approx(expected_volume)
    assert (restored.BoundingBox().xlen, restored.BoundingBox().ylen, restored.BoundingBox().zlen) == pytest.approx(
        (shape.BoundingBox().xlen, shape.BoundingBox().ylen, shape.BoundingBox().zlen))


@pytest.mark.parametrize("angle, changed_angle", [(120, 240), (360, 360)])
def test_dimension_and_angle_edits_preserve_authored_identity(angle, changed_angle):
    before = revolved(angle)
    after = revolved(changed_angle, radius=6, width=5, height=10)
    assert after.isValid()
    assert all_keys(after) == all_keys(before)
    for source in all_keys(before):
        for kind in ("face", "edge"):
            assert topology.resolve(after, kind, source)[0] == topology.resolve(before, kind, source)[0]
    status, outer = topology.resolve(after, "face", key("entity", "line1", "side"))
    assert status == "unique" and outer.geomType() == "CYLINDER"
    assert outer.Area() == pytest.approx(2 * math.pi * 11 * 10 * changed_angle / 360)


@pytest.mark.parametrize("angle", [120, 360])
def test_wire_input_order_keeps_each_exact_source_on_its_geometry(angle):
    original = revolved(angle)
    reordered = revolved(angle, order=(2, 0, 3, 1))
    assert reordered.isValid() and reordered.Volume() == pytest.approx(original.Volume())
    assert all_keys(reordered) == all_keys(original)
    for source in all_keys(original):
        for kind in ("face", "edge"):
            status, item = topology.resolve(original, kind, source)
            new_status, new_item = topology.resolve(reordered, kind, source)
            assert new_status == status
            if status == "unique":
                assert new_item.Center().toTuple() == pytest.approx(item.Center().toTuple())
                assert new_item.Area() == pytest.approx(item.Area())


@pytest.mark.parametrize("generation", [["feature-new", "sketch-old"], ["feature-old", "sketch-new"]])
def test_recreated_feature_or_sketch_cannot_reuse_old_source_identity(generation):
    original = revolved(generation=["feature-old", "sketch-old"])
    recreated = revolved(generation=generation)
    assert original.Volume() == pytest.approx(recreated.Volume())
    assert all_keys(original).isdisjoint(all_keys(recreated))
    for source in all_keys(original):
        assert topology.resolve(recreated, "face", source)[0] == "missing"
        assert topology.resolve(recreated, "edge", source)[0] == "missing"


def test_closing_revolution_removes_caps_and_keeps_both_coincident_edge_roles():
    partial, full = revolved(), revolved(360)
    for role in ("start", "end"):
        assert topology.resolve(partial, "face", key("cap", role))[0] == "unique"
        assert topology.resolve(full, "face", key("cap", role))[0] == "missing"
        assert topology.resolve(partial, "edge", key("entity", "line1", role))[0] == "unique"
        assert topology.resolve(full, "edge", key("entity", "line1", role))[0] == "ambiguous"
        assert topology.resolve(full, "edge", key("entity", "line0", role))[0] == "missing"
    roles = {key("entity", "line1", role) for role in ("start", "end")}
    matches = [edge for edge in full.Edges() if roles & topology.entries(full).get(edge, (set(), False))[0]]
    assert len(matches) == 1
    assert topology.describe(full, matches[0]) == {"source_keys": sorted(roles), "source_status": "ambiguous"}


@pytest.mark.parametrize("angle", [120, 360])
def test_axis_edges_and_vertices_never_get_a_fabricated_generated_source(angle):
    shape = revolved(angle, radius=0)
    assert shape.isValid() and len(shape.Solids()) == 1
    assert shape.Volume() == pytest.approx(math.pi * 4 ** 2 * 7 * angle / 360)
    assert topology.resolve(shape, "face", key("entity", "line3", "side"))[0] == "missing"
    for adjacent in (["line0", "line3"], ["line2", "line3"]):
        assert topology.resolve(shape, "edge", key("vertex", adjacent))[0] == "missing"
    for role in ("start", "end"):
        assert topology.resolve(shape, "edge", key("entity", "line3", role))[0] == (
            "ambiguous" if angle < 360 else "missing")
    assert topology.resolve(shape, "face", key("entity", "line1", "side"))[0] == "unique"


def test_circle_seam_without_authored_vertex_remains_untracked():
    circle = cq.Edge.makeCircle(2, cq.Vector(6, 0, 0))
    shape = topology.revolve({"circle": circle}, cq.Location(), cq.Vector(), cq.Vector(0, 1, 0),
                             360, "turned", "profile")
    assert shape.isValid() and shape.Volume() == pytest.approx(2 * math.pi ** 2 * 6 * 2 ** 2)
    assert topology.resolve(shape, "face", key("entity", "circle", "side"))[0] == "unique"
    assert any(topology.describe(shape, edge)["source_status"] == "untracked" for edge in shape.Edges())
    assert topology.resolve(shape, "edge", key("vertex", ["circle"]))[0] == "missing"


def test_spherical_pole_degeneracy_does_not_seed_selectable_edges():
    edges = {"arc": cq.Edge.makeThreePointArc(cq.Vector(0, -3), cq.Vector(3, 0), cq.Vector(0, 3)),
             "axis": cq.Edge.makeLine(cq.Vector(0, 3), cq.Vector(0, -3))}
    shape = topology.revolve(edges, cq.Location(), cq.Vector(), cq.Vector(0, 1, 0), 360, "turned", "profile")
    assert shape.isValid() and shape.Volume() == pytest.approx(4 / 3 * math.pi * 3 ** 3)
    assert topology.resolve(shape, "face", key("entity", "axis", "side"))[0] == "missing"
    assert topology.resolve(shape, "edge", key("vertex", ["arc", "axis"]))[0] == "missing"
    for edge in shape.Edges():
        if BRep_Tool.Degenerated_s(edge.wrapped):
            assert topology.describe(shape, edge)["source_status"] == "untracked"


@pytest.mark.parametrize("plane_name", ["XY", "XZ", "YZ"])
def test_revolve_uses_world_axis_and_located_profile(plane_name):
    plane = cq.Plane.named(plane_name, origin=(20, 30, 40))
    original, placed = revolved(), revolved(plane=plane)
    assert placed.isValid() and placed.Volume() == pytest.approx(original.Volume())
    assert all_keys(placed) == all_keys(original)
    for source in all_keys(original):
        for kind in ("face", "edge"):
            status, item = topology.resolve(original, kind, source)
            new_status, new_item = topology.resolve(placed, kind, source)
            assert new_status == status
            if status == "unique":
                assert new_item.Center().toTuple() == pytest.approx(plane.toWorldCoords(item.Center()).toTuple())


def test_prism_keys_are_unchanged_by_shared_profile_assembly():
    shape = topology.prism(rectangle(radius=0), cq.Location(), cq.Vector(0, 0, 5), "block", "profile")
    roles = [("cap", role) for role in ("start", "end")]
    roles += [("entity", f"line{i}", role) for i in range(4) for role in ("start", "end", "side")]
    roles += [("vertex", sorted([f"line{i}", f"line{(i + 1) % 4}"])) for i in range(4)]
    face_edges = set(shape.Faces() + shape.Edges())
    assert {source for item, (sources, _) in topology.entries(shape).items() if item in face_edges
            for source in sources} == {topology.source_key("prism", "block", "profile", *role) for role in roles}
    assert len(set(topology.entries(shape)).intersection(shape.Faces() + shape.Edges())) == 18
    assert all(topology.describe(shape, item)["source_status"] == "unique" for item in topology.entries(shape))
