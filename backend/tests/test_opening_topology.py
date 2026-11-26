import json
import math
from copy import deepcopy
from pathlib import Path

import cadquery as cq
import pytest

from app import topology
from app.cad import EPS, GeometryFailure, _bbox, _instance_shape, _make_feature, build_geometry
from test_rib_topology import feature, origin, source_face


ROLES = ("Bottom", "Top", "Lower", "Inner", "Upper", "Outer")


def opening_project():
    project = json.loads((Path(__file__).parent / "fixtures" / "enclosure.json").read_text())
    project["features"] = [item for item in project["features"]
                           if item["feature_id"] in ("shell", "opening-1")]
    for item in project["features"]:
        item["created_at"] = "2026-11-03T11:00:00Z"
    feature(project, "shell")["parameters"].update(length=50, width=40, height=20, corner_radius=2)
    feature(project, "opening-1")["parameters"].update(x=8, z=5, width=12, height=6)
    return project


def opening_key(project, role, feature_id="opening-1"):
    scope = [origin(feature(project, feature_id)), origin(feature(project, "shell"))]
    return topology.source_key("template", scope, "face", role)


def opening_edge_key(project, first, second, feature_id="opening-1"):
    scope = [origin(feature(project, feature_id)), origin(feature(project, "shell"))]
    adjacent = sorted(opening_key(project, role, feature_id) for role in (first, second))
    return topology.source_key("template", scope, "edge", adjacent)


def direct_opening(project, feature_id="opening-1"):
    item = feature(project, feature_id)
    shell = {**feature(project, "shell")["parameters"],
             "_topology_origin": origin(feature(project, "shell"))}
    return _make_feature(item, item["parameters"], shell, {}, [], [], [])


def reference(part, key, kind="face"):
    refs = [item for item in part["topology_refs"] if item["kind"] == kind and key in item["source_keys"]]
    assert len(refs) == 1 and refs[0]["source_status"] == "unique"
    return refs[0]


def build(project, directory):
    result = build_geometry(project, directory)
    assert result["status"] == "success", result["diagnostics"]
    step = cq.importers.importStep(str(directory / "model.step")).val()
    assert step.isValid() and len(step.Solids()) == 1
    part = next(item for item in result["parts"] if item["part_id"] == "shell")
    assert step.Volume() == pytest.approx(part["volume_mm3"], rel=1e-7)
    assert all(item["design_version"] == project["current_version"] for item in part["topology_refs"])
    return result, part, step


def test_opening_final_step_has_its_own_lower_author(tmp_path):
    project = opening_project()
    _, part, step = build(project, tmp_path)
    actual = [face for face in step.Faces() if face.geomType() == "PLANE"
              and face.Center().toTuple() == pytest.approx((14, 1, 5), abs=1e-6)]
    assert len(actual) == 1 and actual[0].Area() == pytest.approx(24)
    lower = reference(part, opening_key(project, "Lower"))
    assert lower["point_mm"] == pytest.approx(actual[0].Center().toTuple())
    assert lower["geometry_type"] == "PLANE"


def original_opening(project):
    p = feature(project, "opening-1")["parameters"]
    shell = feature(project, "shell")["parameters"]
    wall, width = shell["wall_thickness"], shell["width"]
    draft = math.tan(math.radians(shell["draft_angle"]))
    if p["side"] == "front":
        bottom, top = wall + (shell["height"] - p["z"]) * draft + EPS, wall + (shell["height"] - p["z"] - p["height"]) * draft + EPS
        points = ((-EPS, p["z"]), (bottom, p["z"]), (top, p["z"] + p["height"]),
                  (-EPS, p["z"] + p["height"]))
    else:
        bottom = width - wall - (shell["height"] - p["z"]) * draft - EPS
        top = width - wall - (shell["height"] - p["z"] - p["height"]) * draft - EPS
        points = ((bottom, p["z"]), (width + EPS, p["z"]),
                  (width + EPS, p["z"] + p["height"]), (top, p["z"] + p["height"]))
    wire = cq.Wire.makePolygon([cq.Vector(0, y, z) for y, z in points], close=True)
    return cq.Solid.extrudeLinear(wire, [], cq.Vector(p["width"], 0, 0)).translate((p["x"], 0, 0))


def direct_shell(project):
    item = feature(project, "shell")
    return _make_feature(item, item["parameters"], item["parameters"], {}, [], [], [])


def assert_tool_roles(project, shape):
    p = feature(project, "opening-1")["parameters"]
    shell = feature(project, "shell")["parameters"]
    x, xmax, z, zmax = p["x"], p["x"] + p["width"], p["z"], p["z"] + p["height"]
    draft = math.tan(math.radians(shell["draft_angle"]))
    lower_depth, upper_depth = (shell["wall_thickness"] + (shell["height"] - level) * draft + 2 * EPS for level in (z, zmax))
    outer = -EPS if p["side"] == "front" else shell["width"] + EPS
    lower_inner = outer + lower_depth if p["side"] == "front" else outer - lower_depth
    upper_inner = outer + upper_depth if p["side"] == "front" else outer - upper_depth
    ymin, ymax = min(outer, lower_inner, upper_inner), max(outer, lower_inner, upper_inner)
    bounds = {
        "Bottom": ([x, ymin, z], [x, ymax, zmax]),
        "Top": ([xmax, ymin, z], [xmax, ymax, zmax]),
        "Lower": ([x, min(outer, lower_inner), z], [xmax, max(outer, lower_inner), z]),
        "Upper": ([x, min(outer, upper_inner), zmax], [xmax, max(outer, upper_inner), zmax]),
        "Inner": ([x, min(lower_inner, upper_inner), z], [xmax, max(lower_inner, upper_inner), zmax]),
        "Outer": ([x, outer, z], [xmax, outer, zmax]),
    }
    faces = {role: source_face(shape, opening_key(project, role)) for role in ROLES}
    assert len(shape.Faces()) == 6 and len(shape.Edges()) == 12
    assert len(set(topology.entries(shape)).intersection(shape.Faces() + shape.Edges())) == 18
    for role, face in faces.items():
        assert face.geomType() == "PLANE"
        assert _bbox(face)["min"] == pytest.approx(bounds[role][0], abs=1e-6)
        assert _bbox(face)["max"] == pytest.approx(bounds[role][1], abs=1e-6)
    assert faces["Lower"].Area() == pytest.approx(p["width"] * lower_depth, rel=1e-9)
    assert faces["Upper"].Area() == pytest.approx(p["width"] * upper_depth, rel=1e-9)
    assert faces["Inner"].Area() == pytest.approx(p["width"] * p["height"] * math.sqrt(1 + draft ** 2))
    assert faces["Bottom"].Area() == pytest.approx(p["height"] * (lower_depth + upper_depth) / 2)
    for edge in shape.Edges():
        adjacent = [role for role, face in faces.items() if edge in face.Edges()]
        assert len(adjacent) == 2 and edge.geomType() == "LINE"
        status, resolved = topology.resolve(shape, "edge", opening_edge_key(project, *adjacent))
        assert status == "unique" and resolved == edge


def assert_final_roles(project, part, step):
    p = feature(project, "opening-1")["parameters"]
    x, xmax, z, zmax = p["x"], p["x"] + p["width"], p["z"], p["z"] + p["height"]
    for role, axis, coordinate in (("Bottom", 0, x), ("Top", 0, xmax), ("Lower", 2, z), ("Upper", 2, zmax)):
        ref = reference(part, opening_key(project, role))
        assert ref["geometry_type"] == "PLANE" and ref["selectable"]
        assert ref["point_mm"][axis] == pytest.approx(coordinate)
        actual = [face for face in step.Faces() if face.geomType() == "PLANE"
                  and face.Center().toTuple() == pytest.approx(ref["point_mm"], abs=1e-6)
                  # STEP re-integration of drafted shell trims differs by a few square microns.
                  and face.Area() == pytest.approx(ref["area_mm2"], rel=1e-7, abs=1e-5)]
        assert len(actual) == 1, (role, ref["point_mm"], ref["area_mm2"],
                                  [(face.Center().toTuple(), face.Area()) for face in step.Faces()
                                   if face.geomType() == "PLANE"])
        assert ref["normal"] == pytest.approx(actual[0].normalAt().toTuple(), abs=1e-6)
    for role in ("Inner", "Outer"):
        assert not any(opening_key(project, role) in item["source_keys"] for item in part["topology_refs"])
    for end, coordinate in (("Bottom", x), ("Top", xmax)):
        for level, height in (("Lower", z), ("Upper", zmax)):
            ref = reference(part, opening_edge_key(project, end, level), "edge")
            assert ref["geometry_type"] == "LINE"
            assert ref["point_mm"][0] == pytest.approx(coordinate)
            assert ref["point_mm"][2] == pytest.approx(height)
            actual = [edge for edge in step.Edges() if edge.geomType() == "LINE"
                      and edge.Center().toTuple() == pytest.approx(ref["point_mm"], abs=1e-6)
                      and edge.Length() == pytest.approx(ref["length_mm"], rel=1e-7, abs=1e-6)]
            assert len(actual) == 1


@pytest.mark.parametrize("side", ["front", "back"])
@pytest.mark.parametrize("angle", [0, 1])
def test_opening_roles_preserve_original_polygon_recipe_and_real_step(side, angle, tmp_path):
    project = opening_project()
    feature(project, "opening-1")["parameters"]["side"] = side
    feature(project, "shell")["parameters"]["draft_angle"] = angle
    shape, original = direct_opening(project), original_opening(project)
    assert shape.isValid() and len(shape.Solids()) == 1
    assert shape.Volume() == pytest.approx(original.Volume(), rel=1e-9)
    assert shape.cut(original).Volume() + original.cut(shape).Volume() < 1e-7
    assert sorted(face.geomType() for face in shape.Faces()) == sorted(face.geomType() for face in original.Faces())
    assert_tool_roles(project, shape)
    cq.exporters.export(shape, str(tmp_path / "tool.step"))
    tool_step = cq.importers.importStep(str(tmp_path / "tool.step")).val()
    assert tool_step.isValid() and len(tool_step.Solids()) == 1
    assert tool_step.Volume() == pytest.approx(original.Volume(), rel=1e-8)
    assert tool_step.cut(original).Volume() + original.cut(tool_step).Volume() < 1e-7
    _, part, step = build(project, tmp_path)
    assert_final_roles(project, part, step)
    old_final = direct_shell(project).cut(original).clean()
    assert step.Volume() == pytest.approx(old_final.Volume(), rel=1e-7)
    assert step.cut(old_final).Volume() + old_final.cut(step).Volume() < 1e-6


def test_opening_same_process_cache_follows_dimensions_draft_and_author_recreation(tmp_path):
    project = opening_project()
    _, first_part, first_step = build(project, tmp_path / "first")
    assert_final_roles(project, first_part, first_step)
    warm, warm_part, _ = build(project, tmp_path / "warm")
    assert not warm["recomputed_feature_ids"]
    lower_key, edge_key = opening_key(project, "Lower"), opening_edge_key(project, "Bottom", "Lower")
    assert reference(warm_part, lower_key)["reference_id"] == reference(first_part, lower_key)["reference_id"]
    updates = [("opening-1", {"x": 12}), ("opening-1", {"z": 7}),
               ("opening-1", {"width": 14}), ("opening-1", {"height": 8}),
               ("shell", {"wall_thickness": 3}), ("shell", {"height": 22}),
               ("shell", {"draft_angle": 1}), ("opening-1", {"side": "back"}),
               ("shell", {"width": 44}), ("shell", {"draft_angle": 0})]
    previous_part = first_part
    for index, (fid, parameters) in enumerate(updates):
        feature(project, fid)["parameters"].update(parameters)
        project["current_version"] += 1
        result, part, step = build(project, tmp_path / str(index))
        assert fid in result["recomputed_feature_ids"]
        assert "opening-1" in result["recomputed_feature_ids"]
        assert_final_roles(project, part, step)
        expected = direct_shell(project).cut(original_opening(project)).clean()
        assert step.Volume() == pytest.approx(expected.Volume(), rel=1e-7)
        if fid == "opening-1" or "wall_thickness" in parameters or "draft_angle" in parameters or "width" in parameters:
            changed_key = opening_key(project, "Upper") if fid == "opening-1" and "height" in parameters else lower_key
            assert reference(part, changed_key)["fingerprint"] != reference(previous_part, changed_key)["fingerprint"]
        previous_part = part
    assert reference(previous_part, edge_key, "edge")["fingerprint"] != reference(first_part, edge_key, "edge")["fingerprint"]
    for index, fid in enumerate(("opening-1", "shell")):
        old_keys = [opening_key(project, role) for role in ROLES]
        old_edge = opening_edge_key(project, "Bottom", "Lower")
        feature(project, fid)["created_at"] = f"2026-11-03T{12 + index}:00:00Z"
        project["current_version"] += 1
        result, part, recreated_step = build(project, tmp_path / f"recreated-{fid}")
        assert fid in result["recomputed_feature_ids"] and "opening-1" in result["recomputed_feature_ids"]
        assert all(not set(old_keys + [old_edge]).intersection(item["source_keys"]) for item in part["topology_refs"])
        assert_final_roles(project, part, recreated_step)
        assert recreated_step.Volume() == pytest.approx(step.Volume(), rel=1e-9)


def test_opening_split_faces_and_authored_edges_are_ambiguous():
    project = opening_project()
    cutter = direct_opening(project)
    split = topology.boolean(cutter, cq.Solid.makeBox(2, 5, 8, cq.Vector(13, -1, 4)), "cut", "split-tool")
    assert split.isValid() and len(split.Solids()) == 2
    for role in ("Lower", "Upper", "Inner", "Outer"):
        assert topology.resolve(split, "face", opening_key(project, role))[0] == "ambiguous"
    assert topology.resolve(split, "edge", opening_edge_key(project, "Lower", "Outer"))[0] == "ambiguous"
    shell = topology.boolean(direct_shell(project), cutter, "cut", "opening-cut")
    second = deepcopy(project)
    feature(second, "opening-1")["feature_id"] = "splitting-opening"
    feature(second, "splitting-opening")["parameters"].update(x=13, z=4, width=2, height=8)
    shell = topology.boolean(shell, direct_opening(second, "splitting-opening"), "cut", "second-cut")
    assert shell.isValid() and len(shell.Solids()) == 1
    for role in ("Lower", "Upper"):
        key = opening_key(project, role)
        assert topology.resolve(shell, "face", key)[0] == "ambiguous"
        assert len([face for face in shell.Faces() if key in topology.describe(shell, face)["source_keys"]]) == 2
    for role in ("Bottom", "Top"):
        assert topology.resolve(shell, "face", opening_key(project, role))[0] == "unique"


def test_opening_intersection_edges_keep_the_existing_boolean_event_author():
    project = opening_project()
    item = feature(project, "opening-1")
    event_author = [item["feature_id"], item["created_at"]]
    body = topology.boolean(direct_shell(project), direct_opening(project), "cut", event_author)
    actual = {key for values, _ in topology.entries(body).values() for key in values}
    for role in ("Lower", "Upper", "Bottom", "Top"):
        source = [opening_key(project, role)]
        assert topology.source_key("generated", event_author, "Edge", source) in actual
        assert topology.source_key("generated", origin(item), "Edge", source) not in actual


@pytest.mark.parametrize("offset", [0, 6, 12])
def test_opening_coincident_overlapping_and_adjacent_authors_remain_ambiguous(offset):
    project = opening_project()
    second = deepcopy(project)
    feature(second, "opening-1")["feature_id"] = "second-opening"
    feature(second, "second-opening")["parameters"]["x"] += offset
    merged = topology.boolean(direct_opening(project), direct_opening(second, "second-opening"), "fuse", "merge-tools")
    assert merged.isValid() and len(merged.Solids()) == 1
    assert merged.Volume() == pytest.approx((12 + offset) * (2 + 2 * EPS) * 6)
    final = topology.boolean(direct_shell(project), merged, "cut", "merged-opening-cut")
    assert final.isValid() and len(final.Solids()) == 1
    for role in ("Lower", "Upper"):
        first_key, second_key = opening_key(project, role), opening_key(second, role, "second-opening")
        assert topology.resolve(final, "face", first_key)[0] == "ambiguous"
        assert topology.resolve(final, "face", second_key)[0] == "ambiguous"
        contributors = [face for face in final.Faces() if first_key in topology.describe(final, face)["source_keys"]]
        assert len(contributors) == 1 and second_key in topology.describe(final, contributors[0])["source_keys"]
    if offset:
        assert topology.resolve(final, "face", opening_key(project, "Top"))[0] == "missing"
        assert topology.resolve(final, "face", opening_key(second, "Bottom", "second-opening"))[0] == "missing"


@pytest.mark.parametrize("placement", ["copy", "instance"])
def test_opening_copies_cannot_recover_by_proximity(placement):
    project = opening_project()
    body = direct_opening(project)
    repeated = (topology.translated(topology.copy(body), (25, 0, 0)) if placement == "copy" else
                _instance_shape(body, {"pose": {"translation_mm": [25, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}}))
    compound = topology.boolean(body, repeated, "fuse", "repeated-opening")
    assert compound.isValid() and len(compound.Solids()) == 2
    for role in ROLES:
        key = opening_key(project, role)
        assert topology.resolve(repeated, "face", key)[0] == "unique"
        assert topology.resolve(compound, "face", key)[0] == "ambiguous"
    assert topology.resolve(compound, "edge", opening_edge_key(project, "Bottom", "Lower"))[0] == "ambiguous"


@pytest.mark.parametrize("parameters", [{"x": -1}, {"x": 40}, {"z": 1}, {"height": 16}])
def test_opening_sources_keep_existing_wall_and_floor_guards(parameters, tmp_path):
    project = opening_project()
    feature(project, "opening-1")["parameters"].update(parameters)
    with pytest.raises(GeometryFailure, match="invalid_opening"):
        direct_opening(project)
    result = build_geometry(project, tmp_path)
    assert result["status"] == "geometry_failure" and not result["exact"]["valid"]
    assert result["parts"] == [] and result["diagnostics"]
    assert not (tmp_path / "model.step").exists()


def test_duplicate_openings_cannot_report_success_for_empty_second_cut(tmp_path):
    project = opening_project()
    second = deepcopy(feature(project, "opening-1"))
    second["feature_id"] = "duplicate-opening"
    project["features"].append(second)
    result = build_geometry(project, tmp_path)
    assert result["status"] == "geometry_failure" and not result["exact"]["valid"]
    assert any("invalid_cut" in item for item in result["diagnostics"])
    assert not (tmp_path / "model.step").exists()
