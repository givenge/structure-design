import math

import cadquery as cq
import pytest

from app import topology
from app.cad import EPS, _locator_center, _make_feature, build_geometry
from test_lid_topology import feature, lid_project, origin


def locator_project():
    project = lid_project()
    project["features"] = [item for item in project["features"] if item["type"] != "boss"]
    return project


def hole_key(project, locator_id="locator-front", kind="face", role="Side"):
    scope = [origin(feature(project, "shell")), origin(feature(project, "lid")),
             origin(feature(project, locator_id)), "hole"]
    return topology.source_key("template", scope, kind, role)


def bottom_edge_key(project, locator_id="locator-front"):
    return hole_key(project, locator_id, "edge", sorted([
        hole_key(project, locator_id, role="Bottom"), hole_key(project, locator_id)]))


def reference(part, source, kind="face"):
    refs = [item for item in part["topology_refs"] if item["kind"] == kind and source in item["source_keys"]]
    assert len(refs) == 1 and refs[0]["source_status"] == "unique"
    return refs[0]


def build(project, directory):
    result = build_geometry(project, directory)
    assert result["status"] == "success", result["diagnostics"]
    step = cq.importers.importStep(str(directory / "model.step")).val()
    assert step.isValid() and len(step.Solids()) == 2
    assert step.Volume() == pytest.approx(result["exact"]["volume_mm3"], rel=1e-7)
    part = next(item for item in result["parts"] if item["part_id"] == "shell")
    shell = min(step.Solids(), key=lambda solid: solid.Center().z)
    assert shell.Volume() == pytest.approx(part["volume_mm3"], rel=1e-7)
    return result, part, shell


def test_locator_hole_wall_has_its_own_author_source(tmp_path):
    project = locator_project()
    _, part, shell = build(project, tmp_path)
    wall = reference(part, hole_key(project))
    assert wall["geometry_type"] == "CYLINDER"
    assert wall["point_mm"] == pytest.approx([50, 1, 38.35])
    actual = [face for face in shell.Faces() if face.geomType() == "CYLINDER"
              and abs(face.Center().x - 50) < 1e-6 and abs(face.Center().y - 1) < 1e-6]
    assert len(actual) == 1
    assert actual[0].Area() == pytest.approx(2 * math.pi * 0.6 * 3.3)


def assert_hole(project, part, shell, locator_id="locator-front"):
    p = feature(project, locator_id)["parameters"]
    shell_parameters = feature(project, "shell")["parameters"]
    gap = feature(project, "lid")["parameters"]["gap"]
    x, y = _locator_center(p, shell_parameters, locator_id)
    radius, depth = (p["pin_diameter"] + p["clearance"]) / 2, p["pin_length"] - gap
    bottom = shell_parameters["height"] - depth
    wall = reference(part, hole_key(project, locator_id))
    assert wall["geometry_type"] == "CYLINDER"
    assert wall["point_mm"] == pytest.approx([x, y, bottom + depth / 2], abs=1e-6)
    assert wall["area_mm2"] == pytest.approx(2 * math.pi * radius * depth, abs=1e-6)
    floor = reference(part, hole_key(project, locator_id, role="Bottom"))
    assert floor["geometry_type"] == "PLANE"
    assert floor["point_mm"] == pytest.approx([x, y, bottom], abs=1e-6)
    assert floor["area_mm2"] == pytest.approx(math.pi * radius ** 2, abs=1e-6)
    edge = reference(part, bottom_edge_key(project, locator_id), "edge")
    assert edge["geometry_type"] == "CIRCLE"
    assert edge["length_mm"] == pytest.approx(2 * math.pi * radius, abs=1e-6)
    faces = [face for face in shell.Faces() if face.geomType() == "CYLINDER"
             and math.dist(face.Center().toTuple(), wall["point_mm"]) < 1e-6]
    assert len(faces) == 1
    circles = [item for item in faces[0].Edges() if item.geomType() == "CIRCLE"]
    assert sorted(item.radius() for item in circles) == pytest.approx([radius, radius], abs=1e-7)
    assert sorted(item.Center().z for item in circles) == pytest.approx([bottom, shell_parameters["height"]], abs=1e-6)
    seam = [item for item in part["topology_refs"] if item["kind"] == "edge"
            and item["geometry_type"] == "LINE" and math.dist(item["point_mm"], [x + radius, y, bottom + depth / 2]) < 1e-6]
    assert len(seam) == 1 and seam[0]["source_status"] == "untracked"
    probe = cq.Solid.makeCylinder(radius * 0.8, depth * 0.8, cq.Vector(x, y, bottom + depth * 0.1))
    assert shell.intersect(probe).Volume() < 1e-7
    assert shell.isInside(cq.Vector(x, y, bottom - 0.1), 1e-7)
    return wall


@pytest.mark.parametrize("side", ["front", "back", "left", "right"])
@pytest.mark.parametrize("draft", [0, 1])
def test_locator_hole_roles_match_original_cylinder_recipe_and_real_step(tmp_path, side, draft):
    project = locator_project()
    feature(project, "shell")["parameters"]["draft_angle"] = draft
    feature(project, "locator-front")["parameters"].update(side=side, position=50)
    _, part, shape = build(project, tmp_path)
    assert_hole(project, part, shape)
    assert_hole(project, part, shape, "locator-back")
    item = feature(project, "shell")
    p = item["parameters"]
    original = _make_feature(item, p, {**p, "_topology_origin": origin(item)}, {}, [], [], [])
    root_volume = original.Volume()
    removed = 0
    for locator in (item for item in project["features"] if item["type"] == "locator"):
        lp = locator["parameters"]
        x, y = _locator_center(lp, p, locator["feature_id"])
        depth = lp["pin_length"] - feature(project, "lid")["parameters"]["gap"]
        radius = (lp["pin_diameter"] + lp["clearance"]) / 2
        original = original.cut(cq.Solid.makeCylinder(radius, depth + EPS, cq.Vector(x, y, p["height"] - depth))).clean()
        removed += math.pi * radius ** 2 * depth
    assert shape.Volume() == pytest.approx(original.Volume(), rel=1e-8)
    assert shape.cut(original).Volume() + original.cut(shape).Volume() < 1e-5
    assert root_volume - original.Volume() == pytest.approx(removed, abs=1e-5)


def test_locator_hole_same_process_cache_follows_each_dimension_and_keeps_other_author(tmp_path):
    project = locator_project()
    first, part, shape = build(project, tmp_path / "first")
    first_wall = assert_hole(project, part, shape)
    other_key = hole_key(project, "locator-back")
    other = reference(part, other_key)
    warm, warm_part, warm_shape = build(project, tmp_path / "warm")
    assert "locator-front" not in warm["recomputed_feature_ids"]
    assert assert_hole(project, warm_part, warm_shape)["reference_id"] == first_wall["reference_id"]
    for index, parameters in enumerate([
        {"position": 55}, {"pin_diameter": 1.1}, {"clearance": 0.3}, {"pin_length": 4},
    ]):
        feature(project, "locator-front")["parameters"].update(parameters)
        project["current_version"] += 1
        result, new_part, new_shape = build(project, tmp_path / f"dimension-{index}")
        assert "locator-front" in result["recomputed_feature_ids"]
        assert_hole(project, new_part, new_shape)
        assert reference(new_part, other_key)["fingerprint"] == other["fingerprint"]
    for index, (fid, parameters) in enumerate([
        ("lid", {"gap": 0.4}),
        ("shell", {"length": 160, "width": 110, "height": 45, "wall_thickness": 2.4, "draft_angle": 1}),
    ]):
        feature(project, fid)["parameters"].update(parameters)
        project["current_version"] += 1
        result, new_part, new_shape = build(project, tmp_path / f"upstream-{index}")
        assert "locator-front" in result["recomputed_feature_ids"]
        assert_hole(project, new_part, new_shape)
        assert_hole(project, new_part, new_shape, "locator-back")


@pytest.mark.parametrize("author", ["locator-front", "shell", "lid"])
def test_locator_hole_source_requires_self_shell_lid_identity_with_unrelated_scope_preserved(tmp_path, author):
    project = locator_project()
    _, part, shape = build(project, tmp_path / "first")
    old_key, other_key = hole_key(project), hole_key(project, "locator-back")
    old_wall, old_other = reference(part, old_key), reference(part, other_key)
    feature(project, author)["created_at"] = "2026-11-03T08:00:00Z"
    project["current_version"] += 1
    _, replaced, new_shape = build(project, tmp_path / "replaced")
    assert not any(old_key in item["source_keys"] for item in replaced["topology_refs"])
    new_wall = assert_hole(project, replaced, new_shape)
    assert new_wall["fingerprint"] == old_wall["fingerprint"]
    assert new_shape.Volume() == pytest.approx(shape.Volume(), rel=1e-8)
    if author == "locator-front":
        assert reference(replaced, other_key)["fingerprint"] == old_other["fingerprint"]
    else:
        assert not any(other_key in item["source_keys"] for item in replaced["topology_refs"])
        assert_hole(project, replaced, new_shape, "locator-back")
