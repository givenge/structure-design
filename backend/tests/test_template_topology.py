import math

import cadquery as cq
import pytest

from app import topology
from app.cad import EPS, _drafted_rounded_box, _make_feature


def key_set(shape):
    return {key for keys, _ in topology.entries(shape).values() for key in keys}


@pytest.mark.parametrize("kind,height_field", [("stock", "height"), ("sheet_blank", "thickness")])
def test_box_template_roles_survive_dimensions_and_are_scoped_to_creation(kind, height_field):
    feature = {"feature_id": "blank", "type": kind, "created_at": "2026-11-03T00:00:00Z"}
    p = {"length": 20, "width": 20, height_field: 20}
    first = _make_feature(feature, p, p, {}, [], [], [])
    resized = _make_feature(feature, {**p, "length": 35, "width": 18, height_field: 7}, p, {}, [], [], [])
    assert len(set(topology.entries(first)).intersection(first.Faces() + first.Edges())) == 18
    assert key_set(first) == key_set(resized)
    for item in topology.entries(first):
        assert topology.describe(first, item)["source_status"] == "unique"
    origin = [feature["feature_id"], kind, feature["created_at"]]
    top_key = topology.source_key("template", origin, "face", "Top")
    assert topology.resolve(resized, "face", top_key)[1].Center().z == pytest.approx(7)
    recreated = _make_feature({**feature, "created_at": "2026-11-03T01:00:00Z"}, p, p, {}, [], [], [])
    assert key_set(first).isdisjoint(key_set(recreated))
    other_kind = "sheet_blank" if kind == "stock" else "stock"
    switched = _make_feature({**feature, "type": other_kind}, {**p, "height": 20, "thickness": 20}, p, {}, [], [], [])
    assert key_set(first).isdisjoint(key_set(switched))


@pytest.mark.parametrize("radius,angle", [(0, 0), (3, 0), (0, 2), (3, 2), (.1, 2)])
def test_shell_matches_original_exact_geometry_and_keeps_distinct_cavity_sources(radius, angle):
    p = {"length": 40, "width": 30, "height": 12, "wall_thickness": 2,
         "floor_thickness": 2, "corner_radius": radius, "draft_angle": angle}
    feature = {"feature_id": "shell", "type": "shell", "created_at": "2026-11-03T00:00:00Z"}
    shape = _make_feature(feature, p, p, {}, [], [], [])
    shrink = math.tan(math.radians(angle))
    outer = _drafted_rounded_box(40, 30, 12, radius, angle, "shell")
    inner = _drafted_rounded_box(36 - 4 * shrink, 26 - 4 * shrink, 10 + EPS,
                                 max(radius - 2 - 2 * shrink, 0), angle, "shell")
    original = outer.cut(inner.translate((2 + 2 * shrink, 2 + 2 * shrink, 2))).clean()
    assert shape.isValid() and len(shape.Solids()) == 1
    assert shape.Volume() == pytest.approx(original.Volume(), rel=1e-8)
    origin = ["shell", "shell", feature["created_at"]]
    floor_key = topology.source_key("template", [origin, "cavity"], "face", "Bottom")
    bottom_key = topology.source_key("template", [origin, "outer"], "face", "Bottom")
    assert topology.resolve(shape, "face", floor_key)[0] == "unique"
    assert topology.resolve(shape, "face", floor_key)[1].Center().z == pytest.approx(2)
    assert topology.resolve(shape, "face", bottom_key)[1].Center().z == pytest.approx(0)


def test_template_flat_faces_follow_draft_switch_and_corner_faces_disappear():
    origin = ["shell", "outer"]
    original = _drafted_rounded_box(40, 30, 12, 3, 0, "shell", origin)
    drafted = _drafted_rounded_box(45, 32, 14, 4, 2, "shell", origin)
    for role in ("Top", "Bottom", "Front", "Right", "Back", "Left", "FrontRight"):
        key = topology.source_key("template", origin, "face", role)
        assert topology.resolve(original, "face", key)[0] == "unique"
        assert topology.resolve(drafted, "face", key)[0] == "unique"
    square = _drafted_rounded_box(45, 32, 14, 0, 0, "shell", origin)
    assert topology.resolve(square, "face", topology.source_key("template", origin, "face", "FrontRight"))[0] == "missing"
    corner_edges = [edge for edge in original.Edges()
                    if edge.geomType() == "CIRCLE" and topology.describe(original, edge)["source_status"] == "unique"]
    assert len(corner_edges) == 8
    for edge in corner_edges:
        key = topology.describe(original, edge)["source_keys"][0]
        assert topology.resolve(square, "edge", key)[0] == "missing"


def test_box_template_splits_merges_and_copies_remain_ambiguous():
    body = topology.box(20, 10, 5, "stock")
    key = topology.source_key("template", "stock", "face", "Top")
    split = topology.boolean(body, cq.Solid.makeBox(2, 12, 7, cq.Vector(9, -1, -1)), "cut", "split")
    assert topology.resolve(split, "face", key)[0] == "ambiguous"
    adjacent = topology.translated(topology.box(10, 10, 5, "second"), (20, 0, 0))
    merged = topology.boolean(body, adjacent, "fuse", "merge")
    assert topology.resolve(merged, "face", key)[0] == "ambiguous"
    repeated = topology.translated(topology.copy(body), (15, 0, 0))
    copied = topology.boolean(body, repeated, "fuse", "copy")
    assert topology.resolve(copied, "face", key)[0] == "ambiguous"
