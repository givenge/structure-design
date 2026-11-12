import math

import cadquery as cq
import pytest
from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse
from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeThickSolid
from OCP.GeomAbs import GeomAbs_Arc
from OCP.TopTools import TopTools_ListOfShape

from app import topology


def solid(kind="box", size=20, height=20, feature="body"):
    if kind == "cylinder":
        edges = {"circle": cq.Edge.makeCircle(size / 2)}
    else:
        points = [(0, 0), (size, 0), (size, size), (0, size)]
        edges = {f"line{i}": cq.Edge.makeLine(cq.Vector(*point), cq.Vector(*points[(i + 1) % 4]))
                 for i, point in enumerate(points)}
    return topology.prism(edges, cq.Location(), cq.Vector(0, 0, height), feature, "profile")


def cap_key(role, feature="body"):
    return topology.source_key("prism", feature, "profile", "cap", role)


def hollowed(body, thickness=-1, feature="hollow"):
    status, opening = topology.resolve(body, "face", cap_key("end"))
    assert status == "unique"
    return topology.hollow(body, [opening], thickness, feature)


def all_keys(shape):
    return {key for keys, _ in topology.entries(shape).values() for key in keys}


@pytest.mark.parametrize("kind", ["box", "cylinder"])
@pytest.mark.parametrize("thickness", [-1, 1])
def test_hollow_keeps_original_offset_and_opening_faces_distinct(kind, thickness, tmp_path):
    body = solid(kind)
    result = hollowed(body, thickness)
    assert result.isValid() and len(result.Solids()) == 1
    bottom_key = cap_key("start")
    inner_key = topology.source_key("generated", "hollow", "Face", [bottom_key])
    opening_key = topology.source_key("hollow", "hollow", "opening", [cap_key("end")])
    for key, z in [(bottom_key, 0), (inner_key, -thickness), (opening_key, 20)]:
        status, face = topology.resolve(result, "face", key)
        assert status == "unique"
        assert face.Center().z == pytest.approx(z)
        assert topology.describe(result, face)["source_keys"] == [key]
    assert topology.resolve(result, "face", cap_key("end"))[0] == "missing"
    assert topology.resolve(body, "face", cap_key("end"))[0] == "unique"

    opening = topology.resolve(body, "face", cap_key("end"))[1]
    expected = body.hollow([opening], thickness).clean()
    assert result.Volume() == pytest.approx(expected.Volume())
    if thickness < 0:
        cavity = 18 ** 2 * 19 if kind == "box" else math.pi * 9 ** 2 * 19
        assert result.Volume() == pytest.approx(body.Volume() - cavity)
    path = tmp_path / "hollow.step"
    cq.exporters.export(result, str(path))
    restored = cq.importers.importStep(str(path)).val()
    assert restored.isValid() and len(restored.Solids()) == 1
    assert restored.Volume() == pytest.approx(result.Volume())
    assert (restored.BoundingBox().xlen, restored.BoundingBox().ylen,
            restored.BoundingBox().zlen) == pytest.approx(
                (result.BoundingBox().xlen, result.BoundingBox().ylen, result.BoundingBox().zlen))


@pytest.mark.parametrize("kind", ["box", "cylinder"])
def test_hollow_sources_follow_dimensions_and_thickness_without_rebinding_opening(kind):
    before = hollowed(solid(kind))
    after = hollowed(solid(kind, size=24, height=30), -2)
    assert after.isValid()
    assert all_keys(after) == all_keys(before)
    for source in all_keys(before):
        for topology_kind in ("face", "edge"):
            assert topology.resolve(after, topology_kind, source)[0] == topology.resolve(before, topology_kind, source)[0]
    offset_key = topology.source_key("generated", "hollow", "Face", [cap_key("start")])
    status, inner_bottom = topology.resolve(after, "face", offset_key)
    assert status == "unique" and inner_bottom.Center().z == pytest.approx(2)
    assert topology.resolve(after, "face", cap_key("end"))[0] == "missing"


def test_recreated_hollow_does_not_reuse_offset_or_opening_identity():
    body = solid()
    before = hollowed(body, feature=["hollow", "old"])
    after = hollowed(body, feature=["hollow", "new"])
    generated = all_keys(before) - all_keys(body)
    assert generated
    for key in generated:
        assert topology.resolve(after, "face", key)[0] == "missing"
        assert topology.resolve(after, "edge", key)[0] == "missing"
    assert topology.resolve(after, "face", cap_key("start"))[0] == "unique"


@pytest.mark.parametrize("role", ["start", "end"])
def test_untracked_faces_do_not_get_offset_or_opening_identity(role):
    body = solid()
    opening = topology.resolve(body, "face", cap_key("end"))[1]
    untracked = topology.resolve(body, "face", cap_key(role))[1]
    topology.attach(body, {item: value for item, value in topology.entries(body).items()
                           if not item.isSame(untracked)})
    result = topology.hollow(body, [opening], -1, "hollow")
    assert result.isValid()
    elevations = (0, 1) if role == "start" else (20,)
    faces = [face for face in result.Faces() if any(abs(face.Center().z - z) < 1e-6 for z in elevations)]
    assert len(faces) == len(elevations)
    assert all(topology.describe(result, face)["source_status"] == "untracked" for face in faces)


def test_curved_seams_remain_untracked_and_spherical_joins_use_actual_vertex_history():
    cylinder = hollowed(solid("cylinder"))
    seams = [edge for edge in cylinder.Edges() if edge.geomType() == "LINE"]
    assert len(seams) == 2
    assert all(topology.describe(cylinder, edge)["source_status"] == "untracked" for edge in seams)
    body = solid()
    box = hollowed(body, 1)
    joins = [face for face in box.Faces() if face.geomType() == "SPHERE"]
    assert len(joins) == 4
    openings = TopTools_ListOfShape()
    openings.Append(topology.resolve(body, "face", cap_key("end"))[1].wrapped)
    operation = BRepOffsetAPI_MakeThickSolid()
    operation.MakeThickSolidByJoin(body.wrapped, openings, 1, .0001, Intersection=True, Join=GeomAbs_Arc)
    operation.Build()
    assert operation.IsDone()
    actual = {}
    for vertex in body.Vertices():
        for generated in operation.Generated(vertex.wrapped):
            face = cq.Shape.cast(generated)
            if face.ShapeType() == "Face" and face.geomType() == "SPHERE":
                key = topology.source_key("generated", "hollow", "Face", topology.describe(body, vertex)["source_keys"])
                actual[key] = face.Center().toTuple()
    assert len(actual) == 4
    for face in joins:
        source = topology.describe(box, face)
        assert source["source_status"] == "unique" and len(source["source_keys"]) == 1
        assert face.Center().toTuple() == pytest.approx(actual[source["source_keys"][0]], abs=1e-9, rel=0)


def test_hollow_inner_face_split_keeps_both_descendants_ambiguous():
    points = [(0, 0), (10, 0), (10, 4), (20, 4), (20, 0), (30, 0),
              (30, 10), (20, 10), (20, 6), (10, 6), (10, 10), (0, 10)]
    edges = {f"line{i}": cq.Edge.makeLine(cq.Vector(*point), cq.Vector(*points[(i + 1) % len(points)]))
             for i, point in enumerate(points)}
    body = topology.prism(edges, cq.Location(), cq.Vector(0, 0, 10), "body", "profile")
    key = topology.source_key("generated", "hollow", "Face", [cap_key("start")])
    before, after = hollowed(body, -.9), hollowed(body, -1.1)
    assert before.isValid() and after.isValid() and len(after.Solids()) == 1
    assert topology.resolve(before, "face", key)[0] == "unique"
    assert topology.resolve(after, "face", key)[0] == "ambiguous"
    faces = [face for face in after.Faces() if key in topology.describe(after, face)["source_keys"]]
    assert len(faces) == 2
    assert all(topology.describe(after, face)["source_status"] == "ambiguous" for face in faces)
    assert all(face.Center().z == pytest.approx(1.1) for face in faces)
    assert topology.resolve(after, "face", cap_key("start"))[0] == "unique"
    assert topology.resolve(after, "face", cap_key("end"))[0] == "missing"


@pytest.mark.parametrize("untracked_right", [False, True])
def test_hollow_inner_face_merge_preserves_all_contributors(untracked_right):
    left = solid(size=10, height=10, feature="left")
    right = topology.translated(solid(size=10, height=10, feature="right"), cq.Vector(10, 0, 0))
    if untracked_right:
        bottom = topology.resolve(right, "face", cap_key("start", "right"))[1]
        topology.attach(right, {item: value for item, value in topology.entries(right).items()
                                if not item.isSame(bottom)})
    operation = BRepAlgoAPI_Fuse()
    # Keep the authored coplanar faces separate until hollow's cleanup merges them.
    body = topology.history(left._bool_op([left], [right], operation), [left, right], operation, "join")
    openings = [topology.resolve(body, "face", cap_key("end", feature))[1] for feature in ("left", "right")]
    result = topology.hollow(body, openings, -1, "hollow")
    assert result.isValid() and len(result.Solids()) == 1
    keys = {topology.source_key("generated", "hollow", "Face", [cap_key("start", feature)])
            for feature in (("left",) if untracked_right else ("left", "right"))}
    faces = [face for face in result.Faces() if keys & set(topology.describe(result, face)["source_keys"])]
    assert len(faces) == 1
    assert faces[0].Center().z == pytest.approx(1)
    assert topology.describe(result, faces[0]) == {"source_keys": sorted(keys), "source_status": "ambiguous"}
    for key in keys:
        assert topology.resolve(result, "face", key)[0] == "ambiguous"
