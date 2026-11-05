"""Colliding author sets need exact curve and parameter endpoint provenance."""

import math

import cadquery as cq
import pytest
from OCP.BRep import BRep_Tool
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
from OCP.TopLoc import TopLoc_Location

from app import topology


def semicircle(radius=5, reverse=False):
    edges = {"arc": cq.Edge.makeThreePointArc((radius, 0, 0), (0, radius, 0), (-radius, 0, 0)),
             "chord": cq.Edge.makeLine((-radius, 0, 0), (radius, 0, 0))}
    return ({name: cq.Edge(edge.wrapped.Reversed()) for name, edge in reversed(list(edges.items()))}
            if reverse else edges)


def endpoint_role(role):
    return ["arc", "chord", "endpoint", "arc", role]


def all_keys(shape):
    return {key for keys, _ in topology.entries(shape).values() for key in keys}


def resolved(shape, kind, key):
    status, item = topology.resolve(shape, kind, key)
    assert status == "unique" and item is not None
    return item


def assert_step_material(shape, expected, path):
    assert shape.isValid() and len(shape.Solids()) == 1
    assert shape.Volume() == pytest.approx(expected.Volume(), rel=1e-7)
    assert shape.cut(expected).Volume() < 1e-6
    assert expected.cut(shape).Volume() < 1e-6
    cq.exporters.export(shape, str(path))
    restored = cq.importers.importStep(str(path)).val()
    assert restored.isValid() and len(restored.Solids()) == 1
    assert restored.Volume() == pytest.approx(shape.Volume(), rel=1e-7)
    assert restored.cut(expected).Volume() < 1e-6
    assert expected.cut(restored).Volume() < 1e-6


def half_cylinder(radius, height):
    return cq.Solid.makeCylinder(radius, height).intersect(
        cq.Solid.makeBox(2 * radius, radius, height, cq.Vector(-radius, 0, 0)))


def test_arc_chord_prism_endpoints_follow_parameters_reversal_placement_and_real_step(tmp_path):
    shapes = []
    for index, (radius, height, reverse, location) in enumerate([
            (5, 8, False, cq.Location()),
            (7, 11, True, cq.Location(cq.Vector(3, 7, 11), cq.Vector(1, 2, 3), 47))]):
        direction = cq.Vector(cq.Vector(0, 0, height).wrapped.Transformed(location.wrapped.Transformation()))
        shape = topology.prism(semicircle(radius, reverse), location, direction, "body", "profile")
        assert len(shape.Vertices()) == 4
        for endpoint, x in (("first", radius), ("last", -radius)):
            for cap, z in (("start", 0), ("end", height)):
                source = topology.source_key("prism", "body", "profile", "vertex", endpoint_role(endpoint), cap)
                vertex = resolved(shape, "vertex", source)
                expected = cq.Vertex.makeVertex(x, 0, z).moved(location).Center()
                assert vertex.Center().toTuple() == pytest.approx(expected.toTuple())
                parent = resolved(shape, "edge", topology.source_key("prism", "body", "profile", "entity", "arc", cap))
                assert vertex in parent.Vertices()
        for cap in ("start", "end"):
            old = topology.source_key("prism", "body", "profile", "vertex", ["arc", "chord"], cap)
            assert topology.resolve(shape, "vertex", old)[0] == "missing"
        assert_step_material(shape, half_cylinder(radius, height).moved(location), tmp_path / f"prism-{index}.step")
        shapes.append(shape)
    assert all_keys(shapes[0]) == all_keys(shapes[1])


@pytest.mark.parametrize("generation", [["new-body", "profile"], ["body", "new-profile"]])
def test_recreated_arc_chord_feature_or_profile_does_not_inherit_endpoint_keys(generation):
    before = topology.prism(semicircle(), cq.Location(), cq.Vector(0, 0, 8), "body", "profile", ["body", "profile"])
    after = topology.prism(semicircle(), cq.Location(), cq.Vector(0, 0, 8), "body", "profile", generation)
    vertex_keys = {key for vertex in before.Vertices() for key in topology.describe(before, vertex)["source_keys"]}
    assert len(vertex_keys) == 4
    assert all(topology.resolve(after, "vertex", key)[0] == "missing" for key in vertex_keys)
    assert before.Volume() == pytest.approx(after.Volume())


@pytest.mark.parametrize("angle", [120, 360])
def test_arc_chord_revolve_uses_actual_endpoints_and_keeps_full_turn_ambiguity(angle, tmp_path):
    location = cq.Plane(origin=(8, 0, 0), xDir=(1, 0, 0), normal=(0, -1, 0)).location
    edges = semicircle(3, True)
    shape = topology.revolve(edges, location, cq.Vector(), cq.Vector(0, 0, 1), angle, "body", "profile")
    expected = cq.Solid.revolve(cq.Wire.assembleEdges(list(semicircle(3).values())).moved(location), [],
                                angle, cq.Vector(), cq.Vector(0, 0, 1))
    assert_step_material(shape, expected, tmp_path / f"revolve-{angle}.step")
    for endpoint, x in (("first", 11), ("last", 5)):
        for cap in ("start", "end"):
            key = topology.source_key("revolve", "body", "profile", "vertex", endpoint_role(endpoint), cap)
            status, point = topology.resolve(shape, "vertex", key)
            assert status == ("unique" if angle == 120 else "ambiguous")
            if angle == 120 and cap == "start":
                assert point.Center().toTuple() == pytest.approx((x, 0, 0))


@pytest.mark.parametrize("failure", ["curve", "trim", "location", "unknown", "alias", "unmapped"])
def test_unproven_author_correspondence_cannot_refine_colliding_vertex_keys(failure):
    authors = semicircle()
    face, actual = topology._profile_face(authors, cq.Location())
    assert face.isValid() and len(face.Vertices()) == 2
    if failure == "curve":
        authors["arc"] = semicircle()["arc"]
    elif failure == "trim":
        curve = BRep_Tool.Curve_s(authors["arc"].wrapped, TopLoc_Location(), 0.0, 0.0)
        authors["arc"] = cq.Edge(BRepBuilderAPI_MakeEdge(curve, 0.0, math.pi / 2).Edge())
    elif failure == "location":
        authors["arc"] = authors["arc"].moved(cq.Location((1, 0, 0)))
    elif failure == "unknown":
        authors.pop("arc")
    elif failure == "alias":
        authors["arc-alias"], actual["arc-alias"] = authors["arc"], actual["arc"]
    else:
        actual.pop("arc")
    roles = list(topology._author_vertex_roles(face, actual, authors, cq.Location()))
    if failure == "unmapped":
        assert not roles
    else:
        assert len(roles) == 2
        assert all(role == adjacent for _, adjacent, role in roles)


def test_sweep_arc_chord_profile_refines_real_tracks_without_claiming_cap_vertices(tmp_path):
    shapes = []
    for radius, height, reverse in ((3, 8, False), (5, 11, True)):
        path = {"rail": cq.Edge.makeLine((0, 0, 0), (0, 0, height))}
        shape = topology.sweep(semicircle(radius, reverse), cq.Location(), path, cq.Location(), "body", "profile", "path")
        for endpoint, x in (("first", radius), ("last", -radius)):
            key = topology.source_key("sweep", "body", "profile", "path", "vertex", endpoint_role(endpoint), "path", "rail")
            track = resolved(shape, "edge", key)
            assert track.Center().toTuple() == pytest.approx((x, 0, height / 2))
        old = topology.source_key("sweep", "body", "profile", "path", "vertex", ["arc", "chord"], "path", "rail")
        assert topology.resolve(shape, "edge", old)[0] == "missing"
        assert all(topology.describe(shape, vertex)["source_status"] == "untracked" for vertex in shape.Vertices())
        assert_step_material(shape, half_cylinder(radius, height), tmp_path / f"sweep-{radius}.step")
        shapes.append(shape)
    assert all_keys(shapes[0]) == all_keys(shapes[1])


def test_closed_two_arc_sweep_path_refines_real_station_boundaries(tmp_path):
    shapes = []
    for radius, section_radius, reverse in ((10, 1, False), (12, 1.5, True)):
        path = {"arc-a": cq.Edge.makeThreePointArc((radius, 0, 0), (0, radius, 0), (-radius, 0, 0)),
                "arc-b": cq.Edge.makeThreePointArc((-radius, 0, 0), (0, -radius, 0), (radius, 0, 0))}
        if reverse:
            path = {name: cq.Edge(edge.wrapped.Reversed()) for name, edge in reversed(list(path.items()))}
        location = cq.Plane(origin=(radius, 0, 0), xDir=(1, 0, 0), normal=(0, 1, 0)).location
        shape = topology.sweep({"circle": cq.Edge.makeCircle(section_radius)}, location, path, cq.Location(),
                               "torus", "profile", "path")
        for endpoint, x in (("first", radius), ("last", -radius)):
            role = ["arc-a", "arc-b", "endpoint", "arc-a", endpoint]
            key = topology.source_key("sweep", "torus", "profile", "path", "entity", "circle", "path_vertex", role)
            station = resolved(shape, "edge", key)
            assert station.Center().toTuple() == pytest.approx((x, 0, 0))
        assert_step_material(shape, cq.Solid.makeTorus(radius, section_radius), tmp_path / f"torus-{radius}.step")
        assert shape.Volume() == pytest.approx(2 * math.pi**2 * radius * section_radius**2)
        shapes.append(shape)
    assert all_keys(shapes[0]) == all_keys(shapes[1])


@pytest.mark.parametrize("ruled", [False, True])
def test_loft_arc_chord_sections_refine_tracks_with_real_step_and_stable_dimensions(ruled, tmp_path):
    shapes = []
    for index, (bottom, top, height, reverse) in enumerate(((5, 3, 8, False), (7, 4, 11, True))):
        shape = topology.loft([semicircle(bottom, reverse), semicircle(top, reverse)],
                              [cq.Location(), cq.Location((0, 0, height))], "body", ["bottom", "top"], ruled)
        for endpoint, x in (("first", (bottom + top) / 2), ("last", -(bottom + top) / 2)):
            role = tuple(endpoint_role(endpoint))
            authors = [("bottom", role), ("top", role)]
            origin = ["loft", "body", ["bottom", "top"]]
            key = (topology.source_key(*origin, "segment", ["bottom", "top", role], authors) if ruled else
                   topology.source_key(*origin, "generated", "Edge", authors))
            assert resolved(shape, "edge", key).Center().toTuple() == pytest.approx((x, 0, height / 2))
        assert all(topology.describe(shape, vertex)["source_status"] == "untracked" for vertex in shape.Vertices())
        expected = cq.Solid.makeCone(bottom, top, height).intersect(
            cq.Solid.makeBox(2 * bottom, bottom, height, cq.Vector(-bottom, 0, 0)))
        assert_step_material(shape, expected, tmp_path / f"loft-{ruled}-{index}.step")
        shapes.append(shape)
    assert all_keys(shapes[0]) == all_keys(shapes[1])
