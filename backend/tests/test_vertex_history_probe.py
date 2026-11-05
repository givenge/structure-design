"""Real OCCT vertex relations; these probes do not add product reference support."""

import math

import cadquery as cq
import pytest
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy, BRepBuilderAPI_Transform
from OCP.BRepFilletAPI import BRepFilletAPI_MakeFillet
from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism, BRepPrimAPI_MakeRevol
from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec

from app import topology


def rectangle(length=10, width=8, order=(0, 1, 2, 3)):
    corners = [(0, 0), (length, 0), (length, width), (0, width)]
    return {f"line{i}": cq.Edge.makeLine(cq.Vector(*corners[i], 0),
                                       cq.Vector(*corners[(i + 1) % 4], 0)) for i in order}


def primitive_vertices(edges, location=cq.Location(), height=5, angle=None):
    face, actual = topology._profile_face(edges, location)
    operation = (BRepPrimAPI_MakePrism(face.wrapped, cq.Vector(0, 0, height).wrapped, True)
                 if angle is None else BRepPrimAPI_MakeRevol(
                     face.wrapped, gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)), math.radians(angle), True))
    shape = cq.Shape.cast(operation.Shape())
    members, roles = set(shape.Vertices()), {}
    for vertex in face.Vertices():
        adjacent = tuple(sorted(entity_id for entity_id, edge in actual.items()
                                if vertex in edge.Vertices()))
        if len(adjacent) <= 1:
            continue
        for role, item in (("start", operation.FirstShape(vertex.wrapped)),
                           ("end", operation.LastShape(vertex.wrapped))):
            if not item.IsNull():
                target = cq.Shape.cast(item)
                if target in members:
                    roles[(adjacent, role)] = target
    return shape, roles


def descendants(operation, original, result):
    members = set(result.Vertices())
    candidates = {original}
    candidates.update(cq.Shape.cast(item) for item in operation.Modified(original.wrapped))
    candidates.update(cq.Shape.cast(item) for item in operation.Generated(original.wrapped))
    return candidates & members


def template_vertices(shape, origin):
    roles = {}
    for vertex in shape.Vertices():
        incident = [edge for edge in shape.Edges() if vertex in edge.Vertices()]
        if len(incident) < 2 or any(edge.IsClosed() or topology.describe(shape, edge)["source_status"] != "unique"
                                    for edge in incident):
            continue
        keys = sorted({key for edge in incident for key in topology.describe(shape, edge)["source_keys"]})
        roles[topology.source_key("template", origin, "vertex", keys)] = vertex
    return roles


def test_probe_box_vertices_have_actual_incident_edge_roles_stable_under_dimensions():
    original = topology.box(10, 8, 5, ["stock", "created"])
    resized = topology.box(12, 9, 7, ["stock", "created"])
    roles = template_vertices(original, ["stock", "created"])
    new_roles = template_vertices(resized, ["stock", "created"])
    assert len(roles) == len(set(roles.values())) == 8
    assert roles.keys() == new_roles.keys()
    assert all(vertex in original.Vertices() for vertex in roles.values())
    assert all(sum(vertex in face.Vertices() for face in original.Faces()) == 3 for vertex in roles.values())


def test_probe_cylinder_seam_vertices_have_no_authored_template_corner():
    cylinder = topology.cylinder_or_cone(3, 3, 5, ["pin", "created"])
    assert len(cylinder.Vertices()) == 2
    assert not template_vertices(cylinder, ["pin", "created"])
    assert all(any(topology.describe(cylinder, edge)["source_status"] == "untracked"
                   for edge in cylinder.Edges() if vertex in edge.Vertices()) for vertex in cylinder.Vertices())


def test_probe_prism_first_last_vertices_are_actual_members_and_keep_authored_neighbor_ids():
    original, roles = primitive_vertices(rectangle())
    resized, changed = primitive_vertices(rectangle(12, 9, (2, 0, 3, 1)), cq.Location((20, 30, 40)), 7)
    assert original.isValid() and resized.isValid()
    assert len(roles) == len(set(roles.values())) == 8
    assert roles.keys() == changed.keys()
    assert roles[(("line0", "line3"), "start")].Center().toTuple() == pytest.approx((0, 0, 0))
    assert changed[(("line0", "line3"), "end")].Center().toTuple() == pytest.approx((20, 30, 47))


def test_probe_circle_prism_does_not_turn_the_parameter_seam_into_an_author_endpoint():
    shape, roles = primitive_vertices({"circle": cq.Edge.makeCircle(3)})
    assert shape.isValid() and len(shape.Vertices()) == 2
    assert not roles


@pytest.mark.parametrize("angle", [120, 360])
def test_probe_revolve_first_last_vertex_members_keep_coincident_roles(angle):
    edges = rectangle(2, 4)
    placed = cq.Location(cq.Plane(cq.Vector(2, 0, 0), cq.Vector(1, 0, 0), cq.Vector(0, -1, 0)))
    shape, roles = primitive_vertices(edges, placed, angle=angle)
    assert shape.isValid() and len(roles) == 8
    for adjacent in {key[0] for key in roles}:
        start, end = roles[(adjacent, "start")], roles[(adjacent, "end")]
        assert start in shape.Vertices() and end in shape.Vertices()
        assert start.isSame(end) == (angle == 360)


@pytest.mark.parametrize("kind", ["copy", "transform", "clean"])
def test_probe_actual_vertex_descendants_survive_copy_transform_and_clean(kind):
    shape, roles = primitive_vertices(rectangle())
    if kind == "copy":
        operation = BRepBuilderAPI_Copy(shape.wrapped, True, False)
        result = cq.Shape.cast(operation.Shape())
    elif kind == "transform":
        transformation = gp_Trsf()
        transformation.SetTranslation(gp_Vec(20, 30, 40))
        operation = BRepBuilderAPI_Transform(shape.wrapped, transformation, True)
        result = cq.Shape.cast(operation.Shape())
    else:
        cleaner = ShapeUpgrade_UnifySameDomain(shape.wrapped, True, True, True)
        cleaner.AllowInternalEdges(False)
        cleaner.Build()
        operation, result = cleaner.History(), cq.Shape.cast(cleaner.Shape())
    assert result.isValid()
    for original in roles.values():
        actual = descendants(operation, original, result)
        assert len(actual) == 1
        if kind != "clean":
            assert original not in actual


def test_probe_fillet_consumes_author_vertex_without_nearest_point_substitution():
    shape, roles = primitive_vertices(rectangle())
    start = roles[(("line0", "line1"), "start")]
    end = roles[(("line0", "line1"), "end")]
    vertical = next(edge for edge in shape.Edges() if start in edge.Vertices() and end in edge.Vertices())
    operation = BRepFilletAPI_MakeFillet(shape.wrapped)
    operation.Add(1, vertical.wrapped)
    result = cq.Shape.cast(operation.Shape())
    assert result.isValid()
    assert not descendants(operation, start, result)
    assert not descendants(operation, end, result)
    assert len(descendants(operation, roles[(("line2", "line3"), "start")], result)) == 1


def test_probe_boolean_cut_consumes_corner_and_preserves_unaffected_author_vertex():
    shape, roles = primitive_vertices(rectangle())
    tool = cq.Solid.makeBox(3, 3, 7, cq.Vector(-1, -1, -1))
    operation = BRepAlgoAPI_Cut()
    result = shape._bool_op([shape], [tool], operation)
    assert result.isValid()
    assert not descendants(operation, roles[(("line0", "line3"), "start")], result)
    assert not descendants(operation, roles[(("line0", "line3"), "end")], result)
    assert len(descendants(operation, roles[(("line1", "line2"), "end")], result)) == 1


def test_probe_copy_keeps_two_distinct_formal_vertex_descendants_even_at_the_same_point():
    shape, roles = primitive_vertices(rectangle())
    operation = BRepBuilderAPI_Copy(shape.wrapped, True, False)
    copied = cq.Shape.cast(operation.Shape())
    compound = cq.Compound.makeCompound([shape, copied])
    for original in roles.values():
        copied_descendants = descendants(operation, original, copied)
        assert len(copied_descendants) == 1
        candidates = copied_descendants | {original}
        assert len(candidates & set(compound.Vertices())) == 2
        target = next(iter(copied_descendants))
        assert original.Center().toTuple() == pytest.approx(target.Center().toTuple())
        assert not original.isSame(target)


def test_probe_cut_generated_vertices_record_the_real_input_dimensions():
    shape, _ = primitive_vertices(rectangle())
    tool = cq.Solid.makeBox(3, 3, 7, cq.Vector(-1, -1, -1))
    operation = BRepAlgoAPI_Cut()
    result = shape._bool_op([shape], [tool], operation)
    members = set(result.Vertices())
    generated = {vertex: [] for vertex in members}
    for name, operand in (("body", shape), ("tool", tool)):
        for original in operand.Faces() + operand.Edges() + operand.Vertices():
            for item in operation.Generated(original.wrapped):
                target = cq.Shape.cast(item)
                if target in members:
                    generated[target].append((name, original.ShapeType()))
    new_vertices = members - set(shape.Vertices()) - set(tool.Vertices())
    assert len(new_vertices) == 6
    assert all(set(generated[vertex]) in ({("body", "Edge"), ("tool", "Face")},
                                         {("body", "Face"), ("tool", "Edge")}) for vertex in new_vertices)


def test_probe_boolean_split_at_a_retained_author_vertex_reports_actual_topology():
    shape, roles = primitive_vertices(rectangle(10, 10))
    tool = cq.Workplane("XY").polyline([(0, 0), (20, 4), (4, 20)]).close().extrude(7).translate((0, 0, -1)).val()
    operation = BRepAlgoAPI_Cut()
    result = shape._bool_op([shape], [tool], operation)
    original = roles[(("line0", "line3"), "start")]
    actual = descendants(operation, original, result)
    assert result.isValid() and len(result.Solids()) == 2
    assert actual == {original}
    assert sum(original in solid.Vertices() for solid in result.Solids()) == 2
    assert not list(operation.Modified(original.wrapped))
