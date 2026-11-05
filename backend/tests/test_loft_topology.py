"""Loft identities come from actual section generation, including compatibility splits."""

import math

import cadquery as cq
import pytest

from app import topology


def section(kind="box", width=4, order=(0, 1, 2, 3)):
    if kind == "circle":
        return {"circle": cq.Edge.makeCircle(width / 2)}
    points = [(-width / 2, -width / 2), (width / 2, -width / 2),
              (width / 2, width / 2), (-width / 2, width / 2)]
    return {f"line{i}": cq.Edge.makeLine(cq.Vector(*points[i]), cq.Vector(*points[(i + 1) % 4]))
            for i in order}


def lofted(kinds=("box", "box"), ruled=False, height=20, width=4, order=(0, 1, 2, 3), generation=None):
    edges = [section(kind, width, order) for kind in kinds]
    locations = [cq.Location(cq.Vector(0, 0, height * index / (len(kinds) - 1))) for index in range(len(kinds))]
    return topology.loft(edges, locations, "lofted", [f"section{i}" for i in range(len(kinds))], ruled, generation)


def keys(shape):
    return {key for sources, _ in topology.entries(shape).values() for key in sources}


@pytest.mark.parametrize("ruled", [False, True])
@pytest.mark.parametrize("kinds", [("box", "box"), ("circle", "circle"), ("box", "box", "box")])
def test_compatible_loft_keeps_true_sides_caps_and_real_step(kinds, ruled, tmp_path):
    shape = lofted(kinds, ruled)
    assert shape.isValid() and len(shape.Solids()) == 1
    assert shape.Volume() == pytest.approx((4 * math.pi if kinds[0] == "circle" else 16) * 20)
    assert all(topology.describe(shape, face)["source_status"] == "unique" for face in shape.Faces())
    if kinds[0] == "box":
        assert all(topology.describe(shape, edge)["source_status"] == "unique" for edge in shape.Edges())
    else:
        assert any(topology.describe(shape, edge)["source_status"] == "untracked" for edge in shape.Edges())
    path = tmp_path / "lofted.step"
    cq.exporters.export(shape, str(path))
    restored = cq.importers.importStep(str(path)).val()
    assert restored.isValid() and len(restored.Solids()) == 1
    assert restored.Volume() == pytest.approx(shape.Volume())


@pytest.mark.parametrize("ruled", [False, True])
@pytest.mark.parametrize("kinds", [("box", "box", "box"), ("box", "circle"), ("circle", "box", "circle")])
def test_dimensions_and_input_edge_order_preserve_proven_source_sets(kinds, ruled):
    before = lofted(kinds, ruled)
    after = lofted(kinds, ruled, height=30, width=6, order=(2, 0, 3, 1))
    assert before.isValid() and after.isValid()
    assert keys(before) and keys(after) == keys(before)
    for key in keys(before):
        for kind in ("face", "edge"):
            assert topology.resolve(after, kind, key)[0] == topology.resolve(before, kind, key)[0]


@pytest.mark.parametrize("ruled", [False, True])
def test_compatibility_split_keeps_multiple_generated_faces_ambiguous(ruled):
    shape = lofted(("circle", "box", "circle"), ruled)
    assert shape.isValid() and len(shape.Solids()) == 1
    ambiguous = [face for face in shape.Faces() if topology.describe(shape, face)["source_status"] == "ambiguous"]
    assert len(ambiguous) >= 2
    for face in ambiguous:
        for key in topology.describe(shape, face)["source_keys"]:
            assert topology.resolve(shape, "face", key)[0] == "ambiguous"
    for role in ("start", "end"):
        key = topology.source_key("loft", "lofted", "section0" if role == "start" else "section2", "cap", role)
        assert topology.resolve(shape, "face", key)[0] == "unique"


@pytest.mark.parametrize("generation", [["new-feature", "first", "last"], ["feature", "new-first", "last"],
                                       ["feature", "first", "new-last"]])
def test_recreated_feature_or_section_does_not_reuse_generated_identity(generation):
    before = lofted(generation=["feature", "first", "last"])
    after = lofted(generation=generation)
    assert before.Volume() == pytest.approx(after.Volume())
    if generation[0] == "new-feature":
        assert keys(before).isdisjoint(keys(after))
    else:
        unchanged = "end" if generation[1] == "new-first" else "start"
        section_id = "section1" if unchanged == "end" else "section0"
        stamp = "last" if unchanged == "end" else "first"
        key = topology.source_key("loft", "lofted", section_id, ["feature", stamp], "cap", unchanged)
        assert topology.resolve(before, "face", key)[0] == "unique"
        assert topology.resolve(after, "face", key)[0] == "unique"
        assert keys(before) - keys(after)


@pytest.mark.parametrize("ruled", [False, True])
def test_replacing_another_section_keeps_own_cap_and_boundary_keys(ruled):
    edges = [section("box"), section("box")]
    locations = [cq.Location(), cq.Location(cq.Vector(0, 0, 20))]
    before = topology.loft(edges, locations, "lofted", ["bottom", "top"], ruled, ["feature", "bottom", "top"])
    after = topology.loft(edges, locations, "lofted", ["new-bottom", "top"], ruled, ["feature", "new-bottom", "top"])
    cap_key = topology.source_key("loft", "lofted", "top", ["feature", "top"], "cap", "end")
    assert topology.resolve(before, "face", cap_key)[0] == topology.resolve(after, "face", cap_key)[0] == "unique"
    for entity in section():
        key = topology.source_key("loft", "lofted", "top", ["feature", "top"],
                                  "section", "top", "entity", entity, "boundary")
        assert topology.resolve(before, "edge", key)[0] == topology.resolve(after, "edge", key)[0] == "unique"
