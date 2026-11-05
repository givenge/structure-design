"""Sweep origins follow proven section/path history rather than face enumeration."""

import math

import cadquery as cq
import pytest

from app import topology


def profile(kind="box", width=4, order=(0, 1, 2, 3)):
    if kind == "circle":
        return {"circle": cq.Edge.makeCircle(width / 2)}
    points = [(-width / 2, -width / 2), (width / 2, -width / 2),
              (width / 2, width / 2), (-width / 2, width / 2)]
    return {f"line{i}": cq.Edge.makeLine(cq.Vector(*points[i]), cq.Vector(*points[(i + 1) % 4]))
            for i in order}


def swept(kind="box", height=20, width=4, generation=None, order=(0, 1, 2, 3), path=None):
    path = path or {"rail": cq.Edge.makeLine(cq.Vector(), cq.Vector(0, 0, height))}
    return topology.sweep(profile(kind, width, order), cq.Location(), path, cq.Location(),
                          "swept", "profile", "path", generation)


def key(*role, generation=None):
    origin = ["sweep", "swept", "profile", "path"]
    if generation:
        origin.append(generation)
    return topology.source_key(*origin, *role)


def all_keys(shape):
    return {source for sources, _ in topology.entries(shape).values() for source in sources}


@pytest.mark.parametrize("kind", ["box", "circle"])
def test_straight_sweep_keeps_caps_and_each_authored_side_in_real_step(kind, tmp_path):
    shape = swept(kind)
    area = 16 if kind == "box" else 4 * math.pi
    assert shape.isValid() and len(shape.Solids()) == 1
    assert shape.Volume() == pytest.approx(area * 20)
    for role, z in (("start", 0), ("end", 20)):
        status, cap = topology.resolve(shape, "face", key("cap", role))
        assert status == "unique" and cap.Center().z == pytest.approx(z)
        assert cap.Area() == pytest.approx(area)
    for entity in profile(kind):
        assert topology.resolve(shape, "face", key("entity", entity, "path", "rail", "side"))[0] == "unique"
        for role in ("start", "end"):
            assert topology.resolve(shape, "edge", key("entity", entity, role))[0] == "unique"
    path = tmp_path / "swept.step"
    cq.exporters.export(shape, str(path))
    restored = cq.importers.importStep(str(path)).val()
    assert restored.isValid() and len(restored.Solids()) == 1
    assert restored.Volume() == pytest.approx(shape.Volume())
    assert (restored.BoundingBox().xlen, restored.BoundingBox().ylen, restored.BoundingBox().zlen) == pytest.approx(
        (shape.BoundingBox().xlen, shape.BoundingBox().ylen, shape.BoundingBox().zlen))


@pytest.mark.parametrize("kind", ["box", "circle"])
def test_sweep_dimensions_preserve_exact_identity_and_circle_seam_is_not_authored(kind):
    before, after = swept(kind), swept(kind, width=6, height=30)
    assert after.isValid() and all_keys(after) == all_keys(before)
    for source in all_keys(before):
        for kind_of_ref in ("face", "edge"):
            assert topology.resolve(after, kind_of_ref, source)[0] == topology.resolve(before, kind_of_ref, source)[0]
    if kind == "circle":
        assert any(topology.describe(after, edge)["source_status"] == "untracked" for edge in after.Edges())
    else:
        assert all(topology.describe(after, edge)["source_status"] == "unique" for edge in after.Edges())


def test_sweep_profile_input_order_keeps_each_source_on_same_geometry():
    original, reordered = swept(), swept(order=(2, 0, 3, 1))
    assert reordered.isValid() and all_keys(original) == all_keys(reordered)
    for source in all_keys(original):
        for kind in ("face", "edge"):
            status, item = topology.resolve(original, kind, source)
            new_status, new_item = topology.resolve(reordered, kind, source)
            assert new_status == status
            if status == "unique":
                assert new_item.Center().toTuple() == pytest.approx(item.Center().toTuple())


@pytest.mark.parametrize("generation", [["new-feature", "profile", "path"],
                                       ["feature", "new-profile", "path"], ["feature", "profile", "new-path"]])
def test_recreated_sweep_feature_profile_or_path_does_not_inherit_old_origins(generation):
    before = swept(generation=["feature", "profile", "path"])
    after = swept(generation=generation)
    assert before.Volume() == pytest.approx(after.Volume())
    assert all_keys(before) and all_keys(before).isdisjoint(all_keys(after))


def test_bent_path_sides_follow_both_authored_entities_without_segment_number_guessing():
    path = {"upright": cq.Edge.makeLine(cq.Vector(), cq.Vector(0, 0, 15)),
            "across": cq.Edge.makeLine(cq.Vector(0, 0, 15), cq.Vector(10, 0, 20))}
    shape = swept(path=path)
    assert shape.isValid() and len(shape.Solids()) == 1
    wire, _ = topology._profile_wire(profile(), cq.Location())
    spine, _ = topology._profile_wire(path, cq.Location())
    previous = cq.Solid.sweep(wire, [], spine, True, False)
    assert shape.Volume() == pytest.approx(previous.Volume())
    assert all(topology.describe(shape, face)["source_status"] == "unique" for face in shape.Faces())
    assert all(topology.describe(shape, edge)["source_status"] == "unique" for edge in shape.Edges())
    for entity in profile():
        assert topology.resolve(shape, "edge", key("entity", entity, "path_vertex", sorted(path)))[0] == "unique"
        for segment in path:
            assert topology.resolve(shape, "face", key("entity", entity, "path", segment, "side"))[0] == "unique"
    reordered = swept(path=dict(reversed(list(path.items()))))
    assert reordered.isValid() and all_keys(reordered) == all_keys(shape)
    for source in all_keys(shape):
        for kind in ("face", "edge"):
            status, item = topology.resolve(shape, kind, source)
            new_status, new_item = topology.resolve(reordered, kind, source)
            assert new_status == status
            if status == "unique":
                assert new_item.Center().toTuple() == pytest.approx(item.Center().toTuple())


def test_circular_arc_path_uses_real_history_and_analytic_volume():
    radius = 20
    arc = cq.Edge.makeThreePointArc(cq.Vector(),
        cq.Vector(radius * (1 - math.sqrt(0.5)), 0, radius * math.sqrt(0.5)), cq.Vector(radius, 0, radius))
    shape = swept("circle", path={"arc": arc})
    assert shape.isValid() and len(shape.Solids()) == 1
    assert shape.Volume() == pytest.approx(4 * math.pi * radius * math.pi / 2, rel=1e-6)
    assert topology.resolve(shape, "face", key("entity", "circle", "path", "arc", "side"))[0] == "unique"
    assert all(topology.describe(shape, face)["source_status"] == "unique" for face in shape.Faces())


def test_closed_path_removes_caps_and_does_not_name_section_seams_as_end_boundaries():
    path = {"circle-path": cq.Edge.makeCircle(20, cq.Vector(20, 0, 0), cq.Vector(0, 1, 0))}
    shape = swept(path=path)
    assert shape.isValid() and len(shape.Solids()) == 1
    assert shape.Volume() == pytest.approx(16 * 40 * math.pi, rel=1e-6)
    for role in ("start", "end"):
        assert topology.resolve(shape, "face", key("cap", role))[0] == "missing"
        for entity in profile():
            assert topology.resolve(shape, "edge", key("entity", entity, role))[0] == "missing"
    assert all(topology.describe(shape, face)["source_status"] == "unique" for face in shape.Faces())


def test_straightening_and_cleaning_two_path_segments_preserves_both_sources_as_ambiguous():
    before = swept(path={"upright": cq.Edge.makeLine(cq.Vector(), cq.Vector(0, 0, 15)),
                        "across": cq.Edge.makeLine(cq.Vector(0, 0, 15), cq.Vector(10, 0, 20))})
    after = topology.clean(swept(path={"upright": cq.Edge.makeLine(cq.Vector(), cq.Vector(0, 0, 15)),
                                      "across": cq.Edge.makeLine(cq.Vector(0, 0, 15), cq.Vector(0, 0, 30))}))
    assert before.isValid() and after.isValid() and len(after.Solids()) == 1
    assert after.Volume() == pytest.approx(16 * 30)
    for entity in profile():
        for segment in ("upright", "across"):
            source = key("entity", entity, "path", segment, "side")
            assert topology.resolve(before, "face", source)[0] == "unique"
            assert topology.resolve(after, "face", source)[0] == "ambiguous"
        assert topology.resolve(after, "edge", key("entity", entity, "path_vertex", ["across", "upright"]))[0] == "missing"
    for role in ("start", "end"):
        assert topology.resolve(after, "face", key("cap", role))[0] == "unique"


@pytest.mark.parametrize("plane_name", ["XY", "XZ", "YZ"])
def test_sweep_sources_follow_the_same_world_transform_on_section_and_path(plane_name):
    original = swept()
    plane = cq.Plane.named(plane_name, origin=(20, 30, 40))
    location = plane.location
    path = {"rail": cq.Edge.makeLine(cq.Vector(), cq.Vector(0, 0, 20))}
    placed = topology.sweep(profile(), location, path, location, "swept", "profile", "path")
    assert placed.isValid() and placed.Volume() == pytest.approx(original.Volume())
    assert all_keys(placed) == all_keys(original)
    for source in all_keys(original):
        for kind in ("face", "edge"):
            status, item = topology.resolve(original, kind, source)
            new_status, new_item = topology.resolve(placed, kind, source)
            assert new_status == status
            if status == "unique":
                assert new_item.Center().toTuple() == pytest.approx(plane.toWorldCoords(item.Center()).toTuple())
