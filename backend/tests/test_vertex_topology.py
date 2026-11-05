import math

import cadquery as cq
import pytest
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox

from app import topology
from app.cad import _topology_preview
from test_vertex_history_probe import rectangle


def prism(length=10, width=8, height=5, generation=None, order=(0, 1, 2, 3), location=cq.Location()):
    return topology.prism(rectangle(length, width, order), location, cq.Vector(0, 0, height),
                          "block", "profile", generation)


def key(adjacent=("line0", "line3"), role="start", generation=None):
    origin = ["prism", "block", "profile"]
    if generation:
        origin.append(generation)
    return topology.source_key(*origin, "vertex", list(adjacent), role)


def vertex_keys(shape):
    return {key for vertex in shape.Vertices() for key in topology.describe(shape, vertex)["source_keys"]}


def vertex(shape, source_key):
    status, selected = topology.resolve(shape, "vertex", source_key)
    assert status == "unique"
    assert selected in shape.Vertices()
    return selected


def assert_material(shape, original, step):
    assert shape.isValid() and len(shape.Solids()) == len(original.Solids())
    assert shape.Volume() == pytest.approx(original.Volume(), rel=1e-7)
    assert shape.cut(original).Volume() < 1e-6
    assert original.cut(shape).Volume() < 1e-6
    cq.exporters.export(shape, str(step))
    restored = cq.importers.importStep(str(step)).val()
    assert restored.isValid() and len(restored.Solids()) == len(shape.Solids())
    assert restored.Volume() == pytest.approx(shape.Volume(), rel=1e-7)
    assert restored.cut(shape).Volume() < 1e-6
    assert shape.cut(restored).Volume() < 1e-6


def test_prism_vertex_sources_follow_dimensions_input_order_and_placement_with_real_step(tmp_path):
    original = prism()
    changed = prism(12, 9, 7, order=(2, 0, 3, 1), location=cq.Location((20, 30, 40)))
    assert len(vertex_keys(original)) == len(original.Vertices()) == 8
    assert vertex_keys(original) == vertex_keys(changed)
    assert all(topology.describe(original, point)["source_status"] == "unique" for point in original.Vertices())
    assert vertex(original, key()).Center().toTuple() == pytest.approx((0, 0, 0))
    assert vertex(changed, key(role="end")).Center().toTuple() == pytest.approx((20, 30, 47))
    assert_material(original, cq.Solid.makeBox(10, 8, 5), tmp_path / "prism.step")
    assert_material(changed, cq.Solid.makeBox(12, 9, 7, cq.Vector(20, 30, 40)), tmp_path / "changed.step")


def test_feature_and_sketch_creation_identity_cannot_inherit_old_vertex_keys():
    original = prism(generation=["feature-1", "sketch-1"])
    for generation in (["feature-2", "sketch-1"], ["feature-1", "sketch-2"]):
        rebuilt = prism(generation=generation)
        assert not vertex_keys(original) & vertex_keys(rebuilt)
        assert all(topology.resolve(rebuilt, "vertex", source)[0] == "missing" for source in vertex_keys(original))


def test_template_box_vertices_use_actual_incident_edge_roles_and_keep_original_material(tmp_path):
    origin = ["stock", "created"]
    original = topology.box(10, 8, 5, origin)
    resized = topology.box(12, 9, 7, origin)
    assert len(vertex_keys(original)) == len(original.Vertices()) == 8
    assert vertex_keys(original) == vertex_keys(resized)
    for point in original.Vertices():
        incident = [edge for edge in original.Edges() if point in edge.Vertices()]
        assert len(incident) == 3
        edge_keys = sorted({source for edge in incident for source in topology.describe(original, edge)["source_keys"]})
        source = topology.source_key("template", origin, "vertex", edge_keys)
        assert vertex(original, source).isSame(point)
    assert_material(original, cq.Solid.makeBox(10, 8, 5), tmp_path / "stock.step")
    recreated = topology.box(10, 8, 5, ["stock", "recreated"])
    assert all(topology.resolve(recreated, "vertex", source)[0] == "missing" for source in vertex_keys(original))


def test_uncertain_template_boundary_makes_actual_corner_ambiguous():
    operation = BRepPrimAPI_MakeBox(10, 8, 5)
    shape = cq.Shape.cast(operation.Shape())
    roles = [(cq.Shape.cast(getattr(operation, name + "Face")()), "side" if name in ("Left", "Right") else name)
             for name in ("Bottom", "Top", "Left", "Right", "Front", "Back")]
    shape = topology._template_sources(shape, roles, ["duplicate", "created"])
    assert vertex_keys(shape)
    assert all(topology.describe(shape, point)["source_status"] == "ambiguous" for point in shape.Vertices())
    assert all(topology.resolve(shape, "vertex", source)[0] == "ambiguous" for source in vertex_keys(shape))


@pytest.mark.parametrize("kind", ["cylinder", "circle-prism", "circle-revolve"])
def test_circle_parameter_seams_do_not_get_author_vertex_identity(kind):
    if kind == "cylinder":
        shape = topology.cylinder_or_cone(3, 3, 5, ["pin", "created"])
    elif kind == "circle-prism":
        shape = topology.prism({"circle": cq.Edge.makeCircle(3)}, cq.Location(), cq.Vector(0, 0, 5), "round", "profile")
    else:
        placement = cq.Location(cq.Plane(cq.Vector(5, 0, 0), cq.Vector(1, 0, 0), cq.Vector(0, -1, 0)))
        shape = topology.revolve({"circle": cq.Edge.makeCircle(3)}, placement, cq.Vector(0, 0, 0), cq.Vector(0, 0, 1),
                                 120, "round", "profile")
    assert shape.isValid() and shape.Vertices()
    assert not vertex_keys(shape)
    assert all(topology.describe(shape, point)["source_status"] == "untracked" for point in shape.Vertices())


@pytest.mark.parametrize("kind", ["prism", "revolve"])
def test_duplicate_author_ids_on_one_actual_circle_do_not_create_a_vertex_or_track(kind, tmp_path):
    circle = cq.Edge.makeCircle(3)
    authors = {"circle-a": circle, "circle-b": circle}
    location = (cq.Location() if kind == "prism" else
                cq.Location(cq.Plane(cq.Vector(5, 0, 0), cq.Vector(1, 0, 0), cq.Vector(0, -1, 0))))
    face, actual = topology._profile_face(authors, location)
    assert face.isValid() and len(face.Edges()) == 1
    assert len(actual) == 2 and len(set(actual.values())) == 1
    if kind == "prism":
        shape = topology.prism(authors, location, cq.Vector(0, 0, 5), "aliased-round", "profile")
        expected = cq.Solid.makeCylinder(3, 5)
    else:
        shape = topology.revolve(authors, location, cq.Vector(0, 0, 0), cq.Vector(0, 0, 1),
                                 120, "aliased-round", "profile")
        wire = cq.Wire.assembleEdges([cq.Edge.makeCircle(3)]).moved(location)
        expected = cq.Solid.revolve(wire, [], 120, cq.Vector(0, 0, 0), cq.Vector(0, 0, 1))
    assert_material(shape, expected, tmp_path / f"aliased-{kind}.step")
    assert shape.Vertices() and not vertex_keys(shape)
    for role in ((), ("start",), ("end",)):
        source = topology.source_key(kind, "aliased-round", "profile", "vertex", ["circle-a", "circle-b"], *role)
        assert topology.resolve(shape, "vertex", source)[0] == "missing"
        assert topology.resolve(shape, "edge", source)[0] == "missing"


def test_sweep_duplicate_circle_author_ids_do_not_name_a_seam_track(tmp_path):
    circle = cq.Edge.makeCircle(3)
    authors = {"circle-a": circle, "circle-b": circle}
    path = {"line": cq.Edge.makeLine((0, 0, 0), (0, 0, 5))}
    shape = topology.sweep(authors, cq.Location(), path, cq.Location(), "aliased-round", "profile", "path")
    assert_material(shape, cq.Solid.makeCylinder(3, 5), tmp_path / "aliased-sweep.step")
    assert shape.Vertices() and not vertex_keys(shape)
    seam = [edge for edge in shape.Edges() if edge.geomType() == "LINE"]
    assert len(seam) == 1 and not topology.describe(shape, seam[0])["source_keys"]
    source = topology.source_key("sweep", "aliased-round", "profile", "path", "vertex",
                                 ["circle-a", "circle-b"], "path", "line")
    assert topology.resolve(shape, "edge", source)[0] == "missing"


@pytest.mark.parametrize("angle", [120, 360])
def test_revolve_vertices_keep_real_start_end_members_and_full_turn_ambiguity(angle, tmp_path):
    placement = cq.Location(cq.Plane(cq.Vector(2, 0, 0), cq.Vector(1, 0, 0), cq.Vector(0, -1, 0)))
    edges = rectangle(2, 4)
    shape = topology.revolve(edges, placement, cq.Vector(0, 0, 0), cq.Vector(0, 0, 1), angle, "turn", "profile")
    expected = cq.Solid.revolve(cq.Wire.combine(list(edges.values()))[0].moved(placement), [], angle,
                                cq.Vector(0, 0, 0), cq.Vector(0, 0, 1))
    assert len(vertex_keys(shape)) == 8
    assert shape.Volume() == pytest.approx(8 * 3 * math.radians(angle))
    assert_material(shape, expected, tmp_path / f"turn-{angle}.step")
    for adjacent in (("line0", "line1"), ("line1", "line2"), ("line2", "line3"), ("line0", "line3")):
        sources = [topology.source_key("revolve", "turn", "profile", "vertex", list(adjacent), role)
                   for role in ("start", "end")]
        states = [topology.resolve(shape, "vertex", source)[0] for source in sources]
        assert states == (["unique", "unique"] if angle == 120 else ["ambiguous", "ambiguous"])
        if angle == 360:
            target = [point for point in shape.Vertices() if set(sources) <= set(topology.describe(shape, point)["source_keys"])]
            assert len(target) == 1


@pytest.mark.parametrize("kind", ["copy", "transform", "clean"])
def test_actual_vertex_history_survives_copy_transform_and_clean(kind):
    original = prism()
    if kind == "copy":
        changed = topology.copy(original)
    elif kind == "transform":
        changed = topology.rotated(original, cq.Vector(0, 0, 0), cq.Vector(0, 0, 1), 90)
        changed = topology.translated(changed, (20, 30, 40))
    else:
        changed = topology.clean(original)
    assert changed.isValid() and changed.Volume() == pytest.approx(original.Volume())
    assert vertex_keys(original) == vertex_keys(changed)
    assert all(topology.resolve(changed, "vertex", source)[0] == "unique" for source in vertex_keys(original))
    if kind == "transform":
        assert vertex(changed, key(role="end")).Center().toTuple() == pytest.approx((20, 30, 45))


def test_fillet_consumes_original_author_vertices_and_keeps_unaffected_vertex():
    original = prism()
    edge_key = topology.source_key("prism", "block", "profile", "vertex", ["line0", "line1"])
    state, edge = topology.resolve(original, "edge", edge_key)
    assert state == "unique"
    changed = topology.edge_treatment(original, [edge], 1, "fillet", "round")
    assert changed.isValid()
    for role in ("start", "end"):
        assert topology.resolve(changed, "vertex", key(("line0", "line1"), role))[0] == "missing"
    assert topology.resolve(changed, "vertex", key(("line2", "line3")))[0] == "unique"


@pytest.mark.parametrize("tracked_tool", [False, True])
def test_boolean_corner_cut_keeps_actual_generated_vertex_contributors_ambiguous(tracked_tool):
    original = prism()
    tool = (topology.translated(topology.box(3, 3, 7, ["tool", "created"]), (-1, -1, -1))
            if tracked_tool else cq.Solid.makeBox(3, 3, 7, cq.Vector(-1, -1, -1)))
    operation = BRepAlgoAPI_Cut()
    raw = original._bool_op([original], [tool], operation)
    changed = topology.clean(topology.history(raw, [original, tool], operation, "corner-cut"))
    assert changed.isValid() and changed.Volume() == pytest.approx(380)
    for role in ("start", "end"):
        assert topology.resolve(changed, "vertex", key(role=role))[0] == "missing"
    assert topology.resolve(changed, "vertex", key(("line1", "line2"), "end"))[0] == "unique"
    new_vertices = set(changed.Vertices()) - set(original.Vertices()) - set(tool.Vertices())
    assert len(new_vertices) == 6
    for point in new_vertices:
        contributors = {name for name, operand in (("body", original), ("tool", tool))
                        for item in topology._members(operand)
                        if point in {cq.Shape.cast(output) for output in operation.Generated(item.wrapped)}}
        assert contributors == {"body", "tool"}
        described = topology.describe(changed, point)
        assert described["source_status"] == "ambiguous" and described["source_keys"]
        assert len(described["source_keys"]) == (2 if tracked_tool else 1)
        assert all(topology.resolve(changed, "vertex", source)[0] == "ambiguous" for source in described["source_keys"])


@pytest.mark.parametrize("offset", [0, 20])
def test_repeated_author_vertices_remain_ambiguous_for_same_point_and_separate_copies(offset):
    original = prism()
    copied = topology.translated(topology.copy(original), (offset, 0, 0))
    changed = topology.boolean(original, copied, "fuse", "repeat")
    assert changed.isValid()
    for source in vertex_keys(original):
        assert topology.resolve(changed, "vertex", source)[0] == "ambiguous"
        targets = [point for point in changed.Vertices() if source in topology.describe(changed, point)["source_keys"]]
        assert len(targets) == (1 if offset == 0 else 2)


def test_public_vertex_references_keep_actual_authors_and_face_edge_mesh_indices():
    shape = prism()
    mesh, references = _topology_preview(shape, "block", 1)
    points = [reference for reference in references if reference["kind"] == "vertex"]
    assert len(points) == len(shape.Vertices()) == 8
    assert len(references) == 26
    assert {reference["kind"] for reference in references} == {"face", "edge", "vertex"}
    assert {key for point in points for key in point["source_keys"]} == vertex_keys(shape)
    assert all(point["selectable"] and point["source_status"] == "unique" for point in points)
    assert {tuple(point["point_mm"]) for point in points} == {vertex.Center().toTuple() for vertex in shape.Vertices()}
    assert all(point["geometry_type"] == "VERTEX" and point["normal"] is point["area_mm2"] is point["length_mm"] is None
               for point in points)
    assert mesh["vertices"] and mesh["triangles"]
    assert all(references[index]["kind"] == "face" for index in mesh["triangle_reference_indices"])
    assert all(references[index]["kind"] == "edge" for index in mesh["edge_reference_indices"])


def test_public_vertex_duplicates_never_select_one_of_separate_actual_vertices():
    shape = prism()
    copied = topology.copy(shape)
    compound = cq.Compound.makeCompound([shape, copied])
    topology.attach(compound, {**topology.entries(shape), **topology.entries(copied)})
    assert len(compound.Vertices()) == 16
    _, references = _topology_preview(compound, "duplicates", 1)
    points = [reference for reference in references if reference["kind"] == "vertex"]
    assert len(points) == 8
    assert all(not point["selectable"] and point["source_status"] == "ambiguous" for point in points)


def test_public_circle_seam_is_current_geometry_without_invented_author_vertex():
    shape = topology.cylinder_or_cone(3, 3, 5, ["pin", "created"])
    _, references = _topology_preview(shape, "pin", 1)
    points = [reference for reference in references if reference["kind"] == "vertex"]
    assert len(points) == len(shape.Vertices()) == 2
    assert all(point["selectable"] and point["source_status"] == "untracked" and not point["source_keys"] for point in points)
