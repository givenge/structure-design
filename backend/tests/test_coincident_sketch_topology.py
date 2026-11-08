from sketch_fixtures import authored_arc
import math

import cadquery as cq
import pytest

from app import topology
from app.cad import GeometryFailure, _authored_edges, _make_feature, build_geometry
from app.sketch_solver import solve_sketch
from test_topology_history import block_project


SURVIVING = ("chord-a", "radial-start", "outer-b", "radial-end")
CONSUMED = ("inner-a", "inner-b")
SHELL = {"length": 1, "width": 1, "height": 1, "wall_thickness": 0, "floor_thickness": 0}


def shared_arc_sketch(radius=5, reverse_order=False):
    def point(degrees, r):
        angle = math.radians(degrees)
        return [r * math.cos(angle), r * math.sin(angle)]

    entities = [
        authored_arc({"entity_id": "inner-a", "type": "arc", "start": point(30, 3), "through": point(90, 3), "end": point(150, 3)}),
        {"entity_id": "chord-a", "type": "line", "start": point(150, 3), "end": point(30, 3)},
        authored_arc({"entity_id": "inner-b", "type": "arc", "start": point(150, 3), "through": point(90, 3), "end": point(30, 3)}),
        {"entity_id": "radial-start", "type": "line", "start": point(30, 3), "end": point(30, radius)},
        authored_arc({"entity_id": "outer-b", "type": "arc", "start": point(30, radius), "through": point(90, radius), "end": point(150, radius)}),
        {"entity_id": "radial-end", "type": "line", "start": point(150, radius), "end": point(150, 3)},
    ]
    if reverse_order:
        entities.reverse()
    return {"sketch_id": "profile", "name": "Shared arc", "entities": entities,
            "constraints": [{"kind": "fixed", "entity_ids": [item["entity_id"]]} for item in entities]}


def solved(sketch, origin=(0, 0, 0)):
    report, wires, edges = solve_sketch(sketch, return_entity_edges=True)
    assert report["status"] == "fully_constrained", report
    return report, wires, list(origin), sketch, edges


def feature_shape(kind="extrude", radius=5, height=5, reverse_order=False):
    item = solved(shared_arc_sketch(radius))
    if reverse_order:
        item = (*item[:4], dict(reversed(list(item[4].items()))))
    assert item[0]["closed_wire_count"] == len(item[1]) == 1
    parameters = {"sketch_id": "profile", "length": height, "reverse": False}
    if kind == "revolve":
        parameters = {"sketch_id": "profile", "axis": "x", "axis_position": 0, "angle_degrees": 90}
    shape = _make_feature({"type": kind, "feature_id": "shared"}, parameters,
                          SHELL, {"profile": item}, [], [], [])
    expected = (cq.Solid.revolve(item[1][0], [], 90, cq.Vector(0, 0, 0), cq.Vector(1, 0, 0))
                if kind == "revolve" else cq.Solid.extrudeLinear(item[1][0], [], cq.Vector(0, 0, height)))
    return shape, expected


def assert_same_solid(shape, expected, path):
    assert shape.isValid() and len(shape.Solids()) == 1
    assert expected.isValid() and len(expected.Solids()) == 1
    assert shape.Volume() == pytest.approx(expected.Volume(), rel=1e-7)
    assert shape.cut(expected).Volume() < 1e-6
    assert expected.cut(shape).Volume() < 1e-6
    cq.exporters.export(shape, str(path))
    restored = cq.importers.importStep(str(path)).val()
    assert restored.isValid() and len(restored.Solids()) == 1
    assert restored.Volume() == pytest.approx(shape.Volume(), rel=1e-7)
    assert restored.cut(shape).Volume() < 1e-5
    assert shape.cut(restored).Volume() < 1e-5


def key(kind, *role):
    return topology.source_key(kind, "shared", "profile", *role)


def all_keys(shape):
    return {source for sources, _ in topology.entries(shape).values() for source in sources}


def assert_shared_sources(shape, kind="prism"):
    for entity_id in SURVIVING:
        status, side = topology.resolve(shape, "face", key(kind, "entity", entity_id, "side"))
        assert status == "unique" and side.Area() > 0
        for role in ("start", "end"):
            status, boundary = topology.resolve(shape, "edge", key(kind, "entity", entity_id, role))
            assert status == "unique" and boundary.Length() > 0
    for role in ("start", "end"):
        status, cap = topology.resolve(shape, "face", key(kind, "cap", role))
        assert status == "unique" and cap.Area() > 0
    for entity_id in CONSUMED:
        for role, item_kind in (("start", "edge"), ("end", "edge"), ("side", "face")):
            assert topology.resolve(shape, item_kind, key(kind, "entity", entity_id, role))[0] == "missing"


@pytest.mark.parametrize("reverse_order", [False, True])
def test_shared_arc_extrusion_keeps_only_real_boundary_authors_and_original_step(tmp_path, reverse_order):
    shape, expected = feature_shape(reverse_order=reverse_order)
    assert_same_solid(shape, expected, tmp_path / "model.step")
    assert_shared_sources(shape)
    assert len(set(topology.entries(shape)).intersection(shape.Faces() + shape.Edges())) == 18


def test_shared_arc_sources_follow_dimensions_copy_and_world_transform(tmp_path):
    original, _ = feature_shape()
    resized, expected = feature_shape(radius=6, height=7, reverse_order=True)
    assert_same_solid(resized, expected, tmp_path / "resized.step")
    assert_shared_sources(resized)
    assert all_keys(original) == all_keys(resized)
    _, cap = topology.resolve(resized, "face", key("prism", "cap", "end"))
    assert cap.Center().z == pytest.approx(7)
    _, outer = topology.resolve(resized, "face", key("prism", "entity", "outer-b", "side"))
    assert outer._geomAdaptor().Cylinder().Radius() == pytest.approx(6)
    placed = topology.rotated(topology.translated(topology.copy(resized), (12, -3, 4)),
                              cq.Vector(0, 0, 0), cq.Vector(0, 0, 1), 30)
    assert placed.isValid() and placed.Volume() == pytest.approx(resized.Volume())
    assert all_keys(placed) == all_keys(resized)
    assert_shared_sources(placed)
    _, placed_cap = topology.resolve(placed, "face", key("prism", "cap", "end"))
    assert placed_cap.Center().z == pytest.approx(11)


def test_shared_arc_fix_history_survives_actual_non_xy_profile_placement(tmp_path):
    sketch = shared_arc_sketch()
    sketch["plane"] = "XZ"
    item = solved(sketch, origin=(3, 4, 5))
    shape = _make_feature({"type": "extrude", "feature_id": "shared"},
                          {"sketch_id": "profile", "length": 5, "reverse": False}, SHELL,
                          {"profile": item}, [], [], [])
    plane = cq.Plane.named("XZ", (3, 4, 5))
    expected = cq.Solid.extrudeLinear(item[1][0].moved(plane.location), [], plane.zDir * 5)
    assert_same_solid(shape, expected, tmp_path / "placed.step")
    assert_shared_sources(shape)
    _, cap = topology.resolve(shape, "face", key("prism", "cap", "end"))
    assert cap.Center().y == pytest.approx(-1)


def test_shared_arc_cache_reuses_same_context_and_recomputes_dimensions_and_creation_identity(tmp_path):
    project = block_project()
    project["sketches"] = [shared_arc_sketch()]
    first = build_geometry(project, tmp_path / "first")
    assert first["status"] == "success", first["diagnostics"]
    original_keys = {key for ref in first["parts"][0]["topology_refs"] for key in ref["source_keys"]}
    assert original_keys
    original_step = (tmp_path / "first" / "model.step").read_bytes()
    project["current_version"] = 2
    repeated = build_geometry(project, tmp_path / "repeated")
    assert repeated["status"] == "success", repeated["diagnostics"]
    assert repeated["recomputed_feature_ids"] == []
    project["current_version"] = 3
    project["features"][0]["parameters"]["length"] = 7
    project["sketches"] = [shared_arc_sketch(radius=6)]
    changed = build_geometry(project, tmp_path / "changed")
    assert changed["status"] == "success", changed["diagnostics"]
    assert "block" in changed["recomputed_feature_ids"]
    changed_keys = {key for ref in changed["parts"][0]["topology_refs"] for key in ref["source_keys"]}
    assert changed_keys == original_keys
    restored = cq.importers.importStep(str(tmp_path / "changed" / "model.step")).val()
    assert restored.isValid() and len(restored.Solids()) == 1
    expected = cq.Solid.extrudeLinear(solved(shared_arc_sketch(radius=6))[1][0], [], cq.Vector(0, 0, 7))
    assert restored.Volume() == pytest.approx(expected.Volume(), rel=1e-7)
    project["current_version"] = 4
    project["sketches"][0]["created_at"] = "2026-11-03T01:00:00Z"
    recreated = build_geometry(project, tmp_path / "recreated")
    assert recreated["status"] == "success", recreated["diagnostics"]
    assert "block" in recreated["recomputed_feature_ids"]
    current_keys = {key for ref in recreated["parts"][0]["topology_refs"] for key in ref["source_keys"]}
    assert current_keys and current_keys.isdisjoint(original_keys)
    assert (tmp_path / "first" / "model.step").read_bytes() == original_step


def line_sketch(kind):
    points = [(0, 0), (10, 0), (10, 8), (0, 8)]
    entities = [{"entity_id": f"line{i}", "type": "line", "start": list(point), "end": list(points[(i + 1) % 4])}
                for i, point in enumerate(points)]
    if kind == "duplicate":
        entities.append({"entity_id": "duplicate", "type": "line", "start": [10, 0], "end": [0, 0]})
    elif kind == "collinear":
        entities[0]["end"] = [4, 0]
        entities.append({"entity_id": "continued", "type": "line", "start": [4, 0], "end": [10, 0]})
    else:
        entities[0]["end"] = [10 - 0.5e-6, 0]
    return {"sketch_id": "profile", "name": kind, "entities": entities,
            "constraints": [{"kind": "fixed", "entity_ids": [item["entity_id"]]} for item in entities]}


def test_collinear_authors_merged_into_one_real_wall_remain_ambiguous(tmp_path):
    item = solved(line_sketch("collinear"))
    shape = _make_feature({"type": "extrude", "feature_id": "shared"},
                          {"sketch_id": "profile", "length": 5, "reverse": False}, SHELL,
                          {"profile": item}, [], [], [])
    merged = topology.clean(shape)
    assert_same_solid(merged, cq.Solid.makeBox(10, 8, 5), tmp_path / "merged.step")
    wall_keys = {key("prism", "entity", entity_id, "side") for entity_id in ("line0", "continued")}
    walls = [item for item, (keys, _) in topology.entries(merged).items() if wall_keys <= keys]
    assert len(walls) == 1 and walls[0].ShapeType() == "Face"
    assert topology.describe(merged, walls[0])["source_status"] == "ambiguous"
    assert all(topology.resolve(merged, "face", wall_key)[0] == "ambiguous" for wall_key in wall_keys)
    assert topology.resolve(merged, "face", key("prism", "cap", "end"))[0] == "unique"


def test_solver_only_half_micron_weld_preserves_material_and_formal_ambiguous_vertex_sources(tmp_path):
    item = solved(line_sketch("weld"))
    assert item[0]["closed_wire_count"] == 1
    assert _authored_edges(item) is None
    shape = _make_feature({"type": "extrude", "feature_id": "shared"},
                          {"sketch_id": "profile", "length": 5, "reverse": False}, SHELL,
                          {"profile": item}, [], [], [])
    assert_same_solid(shape, cq.Solid.extrudeLinear(item[1][0], [], cq.Vector(0, 0, 5)), tmp_path / "weld.step")
    for role in ("start", "end"):
        assert topology.resolve(shape, "face", key("prism", "cap", role))[0] == "unique"
        for entity_id in item[4]:
            assert topology.resolve(shape, "edge", key("prism", "entity", entity_id, role))[0] == "unique"
    for entity_id in item[4]:
        assert topology.resolve(shape, "face", key("prism", "entity", entity_id, "side"))[0] == "unique"
    for vertex in shape.Vertices():
        assert topology.describe(shape, vertex)["source_status"] == "ambiguous"


def test_reversed_duplicate_line_is_open_and_cannot_become_a_solid():
    item = solved(line_sketch("duplicate"))
    assert item[0]["closed_wire_count"] == 0
    with pytest.raises(GeometryFailure, match="exactly one closed"):
        _make_feature({"type": "extrude", "feature_id": "shared"},
                      {"sketch_id": "profile", "length": 5, "reverse": False}, SHELL,
                      {"profile": item}, [], [], [])


def test_raw_shared_entity_reversal_preserves_independent_material_and_authors(tmp_path):
    item = solved(shared_arc_sketch(reverse_order=True))
    assert len(item[1]) == item[0]["closed_wire_count"] == 1
    assert item[1][0].isValid() and item[1][0].IsClosed()
    wedge = cq.Wire.makePolygon([
        cq.Vector(0, 0, 0), cq.Vector(20 * math.cos(math.pi / 6), 10, 0),
        cq.Vector(-20 * math.cos(math.pi / 6), 10, 0), cq.Vector(0, 0, 0),
    ])
    independent = cq.Solid.makeCylinder(5, 5).intersect(
        cq.Solid.extrudeLinear(wedge, [], cq.Vector(0, 0, 5))).intersect(
            cq.Solid.makeBox(40, 40, 5, cq.Vector(-20, 1.5, 0)))
    analytic_volume = 5 * (25 * math.pi / 3 - 9 * math.sqrt(3) / 4)
    assert independent.Volume() == pytest.approx(analytic_volume, abs=1e-9)
    shape = _make_feature({"type": "extrude", "feature_id": "shared"},
                          {"sketch_id": "profile", "length": 5, "reverse": False}, SHELL,
                          {"profile": item}, [], [], [])
    assert shape.Volume() == pytest.approx(analytic_volume, abs=1e-9)
    assert len(shape.Faces()) == 6
    path = tmp_path / "raw-reversed.step"
    assert_same_solid(shape, independent, path)
    restored = cq.importers.importStep(str(path)).val()
    assert restored.cut(independent).Volume() < 1e-6
    assert independent.cut(restored).Volume() < 1e-6
    assert_shared_sources(shape)
    project = block_project()
    project["sketches"] = [shared_arc_sketch()]
    previous_dir = tmp_path / "previous"
    previous = build_geometry(project, previous_dir)
    assert previous["status"] == "success", previous["diagnostics"]
    old_artifacts = {str(path.relative_to(previous_dir)): path.read_bytes() for path in previous_dir.rglob("*") if path.is_file()}
    assert old_artifacts["model.step"]
    project["current_version"] += 1
    project["sketches"] = [shared_arc_sketch(reverse_order=True)]
    reversed_dir = tmp_path / "reversed"
    reversed_build = build_geometry(project, reversed_dir)
    assert reversed_build["status"] == "success", reversed_build["diagnostics"]
    previous_step = cq.importers.importStep(str(previous_dir / "model.step")).val()
    reversed_step = cq.importers.importStep(str(reversed_dir / "model.step")).val()
    assert reversed_step.isValid() and len(reversed_step.Solids()) == 1
    assert reversed_step.cut(previous_step).Volume() < 1e-6
    assert previous_step.cut(reversed_step).Volume() < 1e-6
    assert {str(path.relative_to(previous_dir)): path.read_bytes() for path in previous_dir.rglob("*") if path.is_file()} == old_artifacts


@pytest.mark.parametrize("reverse_order", [False, True])
def test_shared_arc_revolve_keeps_real_boundary_authors_without_changing_recipe(tmp_path, reverse_order):
    shape, expected = feature_shape("revolve", reverse_order=reverse_order)
    assert_same_solid(shape, expected, tmp_path / "revolved.step")
    assert_shared_sources(shape, "revolve")


def test_shared_arc_cut_bottom_and_wall_sources_survive_real_boolean(tmp_path):
    cutter, raw_cutter = feature_shape(kind="cut", height=6)
    body = cq.Solid.makeBox(30, 20, 10, cq.Vector(-15, -4, 0))
    cutter = topology.translated(cutter, (0, 0, 5))
    cut = topology.boolean(body, cutter, "cut", "cut-shared")
    expected = body.cut(raw_cutter.translate(cq.Vector(0, 0, 5))).clean()
    assert_same_solid(cut, expected, tmp_path / "cut.step")
    assert topology.resolve(cut, "face", key("prism", "cap", "start"))[0] == "unique"
    for entity_id in SURVIVING:
        assert topology.resolve(cut, "face", key("prism", "entity", entity_id, "side"))[0] == "unique"
    for entity_id in CONSUMED:
        assert topology.resolve(cut, "face", key("prism", "entity", entity_id, "side"))[0] == "missing"


@pytest.mark.parametrize("kind", ["sweep", "loft"])
def test_shared_profiles_keep_real_sweep_loft_recipe_with_only_proved_sources(tmp_path, kind):
    item = solved(shared_arc_sketch())
    sketches = {"profile": item}
    if kind == "sweep":
        path = {"sketch_id": "path", "name": "Path", "plane": "XZ", "entities": [
            {"entity_id": "trajectory", "type": "line", "start": [0, 0], "end": [0, 8]}],
            "constraints": [{"kind": "fixed", "entity_ids": ["trajectory"]}]}
        path_item = solved(path)
        sketches["path"] = path_item
        parameters = {"profile_sketch_id": "profile", "path_sketch_id": "path"}
        path_wire = path_item[1][0].moved(cq.Plane.named("XZ").location)
        expected = cq.Solid.sweep(item[1][0], [], path_wire, True, False)
    else:
        section = shared_arc_sketch(radius=6)
        section["sketch_id"] = "top"
        top_item = solved(section, origin=(0, 0, 8))
        sketches["top"] = top_item
        parameters = {"section_sketch_ids": ["profile", "top"], "ruled": True}
        expected = cq.Solid.makeLoft([item[1][0].copy(),
                                     top_item[1][0].copy().moved(cq.Location(cq.Vector(0, 0, 8)))], True)
    legacy_step = tmp_path / f"legacy-{kind}.step"
    cq.exporters.export(expected, str(legacy_step))
    expected = cq.importers.importStep(str(legacy_step)).val()
    assert expected.isValid() and len(expected.Solids()) == 1
    shape = _make_feature({"type": kind, "feature_id": "shared"}, parameters,
                          SHELL, sketches, [], [], [])
    assert_same_solid(shape, expected, tmp_path / f"{kind}.step")
    if kind == "sweep":
        cap = topology.source_key("sweep", "shared", "profile", "path", "cap", "end")
        assert topology.resolve(shape, "face", cap)[0] == "unique"
        for author in CONSUMED:
            source = topology.source_key("sweep", "shared", "profile", "path", "entity", author,
                                         "path", "trajectory", "side")
            assert topology.resolve(shape, "face", source)[0] == "missing"
    else:
        actual = cq.importers.importStep(str(tmp_path / "loft.step")).val()
        assert abs(actual.cut(expected).Volume()) < 1e-6
        assert abs(expected.cut(actual).Volume()) < 1e-6

        def side_source(author):
            return topology.source_key("loft", "shared", ["profile", "top"], "segment",
                                       ["profile", "top", author], [("profile", author), ("top", author)])

        for author in (*SURVIVING, *CONSUMED):
            assert topology.resolve(shape, "face", side_source(author))[0] == (
                "unique" if author in SURVIVING else "missing")
        for role, section_id in (("start", "profile"), ("end", "top")):
            cap = topology.source_key("loft", "shared", section_id, "cap", role)
            assert topology.resolve(shape, "face", cap)[0] == "unique"
            for author in (*SURVIVING, *CONSUMED):
                boundary = topology.source_key("loft", "shared", section_id, "section", section_id,
                                               "entity", author, "boundary")
                assert topology.resolve(shape, "edge", boundary)[0] == (
                    "unique" if author in SURVIVING else "missing")
        wedge = cq.Wire.makePolygon([
            cq.Vector(0, 0, 0), cq.Vector(20 * math.cos(math.pi / 6), 10, 0),
            cq.Vector(-20 * math.cos(math.pi / 6), 10, 0), cq.Vector(0, 0, 0),
        ])
        independent = cq.Solid.makeCone(5, 6, 8).intersect(
            cq.Solid.extrudeLinear(wedge, [], cq.Vector(0, 0, 8))).intersect(
                cq.Solid.makeBox(40, 40, 8, cq.Vector(-20, 1.5, 0)))
        assert independent.isValid() and len(independent.Solids()) == 1
        assert actual.cut(independent).Volume() < 1e-6
        assert independent.cut(actual).Volume() < 1e-6
        tracks = [edge for edge in shape.Edges() if abs(edge.startPoint().z - edge.endPoint().z) > 8 - 1e-6]
        assert len(shape.Faces()) == 6 and len(tracks) == 4
        merged = {side_source(authors) for authors in (("chord-a", "inner-b"), ("inner-a", "radial-end"))}
        merged_tracks = [edge for edge in tracks if set(topology.describe(shape, edge)["source_keys"]) == merged]
        assert len(merged_tracks) == 1
        assert topology.describe(shape, merged_tracks[0])["source_status"] == "ambiguous"
        right_tracks = [edge for edge in tracks if edge.Center().x > 0]
        assert len(right_tracks) == 2
        assert all(topology.describe(shape, edge)["source_status"] == "unique" for edge in right_tracks)
        assert all(topology.resolve(shape, "edge", source)[0] == "ambiguous" for source in merged)
