import json
import math
from copy import deepcopy
from pathlib import Path

import cadquery as cq
import pytest

from app import topology
from app.cad import EPS, GeometryFailure, _bbox, _make_feature, build_geometry


ROLES = ("Bottom", "Top", "Front", "Right", "Back", "Left")


def rib_project():
    project = json.loads((Path(__file__).parent / "fixtures" / "enclosure.json").read_text())
    project["features"] = [item for item in project["features"]
                           if item["feature_id"] in ("shell", "rib-1")]
    for item in project["features"]:
        item["created_at"] = "2026-11-03T10:00:00Z"
    feature(project, "shell")["parameters"].update(length=50, width=40, height=20, corner_radius=2)
    feature(project, "rib-1")["parameters"].update(x=8, y=8, length=14, thickness=3, height=8)
    project["features"].append({
        "feature_id": "rib-2", "type": "rib", "name": "Second rib", "depends_on": ["shell"],
        "created_at": "2026-11-03T10:00:00Z",
        "parameters": {"x": 35, "y": 22, "length": 10, "thickness": 3, "height": 6, "axis": "y"},
    })
    return project


def feature(project, feature_id):
    return next(item for item in project["features"] if item["feature_id"] == feature_id)


def origin(item):
    return [item["feature_id"], item["type"], item.get("created_at")]


def rib_scope(project, feature_id="rib-1"):
    return [origin(feature(project, feature_id)), origin(feature(project, "shell"))]


def rib_key(project, role, feature_id="rib-1"):
    return topology.source_key("template", rib_scope(project, feature_id), "face", role)


def edge_key(project, first, second, feature_id="rib-1"):
    adjacent = sorted(rib_key(project, role, feature_id) for role in (first, second))
    return topology.source_key("template", rib_scope(project, feature_id), "edge", adjacent)


def direct_rib(project, feature_id="rib-1"):
    item = feature(project, feature_id)
    shell = {**feature(project, "shell")["parameters"],
             "_topology_origin": origin(feature(project, "shell"))}
    return _make_feature(item, item["parameters"], shell, {}, [], [], [])


def source_face(shape, key):
    status, face = topology.resolve(shape, "face", key)
    assert status == "unique"
    return face


def keys(shape):
    return {key for values, _ in topology.entries(shape).values() for key in values}


def original_rib(project):
    p = feature(project, "rib-1")["parameters"]
    shell = feature(project, "shell")["parameters"]
    dx, dy = (p["length"], p["thickness"]) if p["axis"] == "x" else (p["thickness"], p["length"])
    x, y, z = p["x"], p["y"], shell["floor_thickness"]
    height, angle = p["height"], shell["draft_angle"]
    if angle <= EPS:
        return cq.Solid.makeBox(dx, dy, height, cq.Vector(x, y, z))
    shrink = height * math.tan(math.radians(angle))
    bottom = cq.Workplane("XY", origin=(x, y, z)).rect(dx, dy, centered=False).wire().val()
    top = (cq.Workplane("XY", origin=(x + shrink, y + shrink, z + height))
           .rect(dx - 2 * shrink, dy - 2 * shrink, centered=False).wire().val())
    return cq.Solid.makeLoft([bottom, top], ruled=True)


def assert_roles(project, shape):
    p = feature(project, "rib-1")["parameters"]
    shell = feature(project, "shell")["parameters"]
    dx, dy = (p["length"], p["thickness"]) if p["axis"] == "x" else (p["thickness"], p["length"])
    x, y, z = p["x"], p["y"], shell["floor_thickness"]
    h = p["height"]
    t = h * math.tan(math.radians(shell["draft_angle"])) if shell["draft_angle"] > EPS else 0
    bounds = {
        "Bottom": ([x, y, z], [x + dx, y + dy, z]),
        "Top": ([x + t, y + t, z + h], [x + dx - t, y + dy - t, z + h]),
        "Front": ([x, y, z], [x + dx, y + t, z + h]),
        "Right": ([x + dx - t, y, z], [x + dx, y + dy, z + h]),
        "Back": ([x, y + dy - t, z], [x + dx, y + dy, z + h]),
        "Left": ([x, y, z], [x + t, y + dy, z + h]),
    }
    faces = {role: source_face(shape, rib_key(project, role)) for role in ROLES}
    assert len(shape.Faces()) == 6 and len(shape.Edges()) == 12
    assert len(set(topology.entries(shape)).intersection(shape.Faces() + shape.Edges())) == 18
    for role, face in faces.items():
        expected_type = "PLANE" if t == 0 or role in ("Top", "Bottom") else "BSPLINE"
        assert face.geomType() == expected_type
        assert _bbox(face)["min"] == pytest.approx(bounds[role][0], abs=1e-6)
        assert _bbox(face)["max"] == pytest.approx(bounds[role][1], abs=1e-6)
    assert faces["Top"].Area() == pytest.approx((dx - 2 * t) * (dy - 2 * t), rel=1e-8)
    assert faces["Bottom"].Area() == pytest.approx(dx * dy, rel=1e-8)
    assert faces["Top"].Center().toTuple() == pytest.approx((x + dx / 2, y + dy / 2, z + h))
    for edge in shape.Edges():
        adjacent = [role for role, face in faces.items() if edge in face.Edges()]
        assert len(adjacent) == 2
        status, resolved = topology.resolve(shape, "edge", edge_key(project, *adjacent))
        assert status == "unique" and resolved == edge
        expected_type = "LINE" if t == 0 or {"Top", "Bottom"}.intersection(adjacent) else "BSPLINE"
        assert edge.geomType() == expected_type


@pytest.mark.parametrize("axis", ["x", "y"])
@pytest.mark.parametrize("angle", [0, 1])
def test_rib_roles_preserve_independent_original_geometry_and_real_step(axis, angle, tmp_path):
    project = rib_project()
    feature(project, "rib-1")["parameters"]["axis"] = axis
    feature(project, "shell")["parameters"]["draft_angle"] = angle
    shape, original = direct_rib(project), original_rib(project)
    assert shape.isValid() and len(shape.Solids()) == 1
    assert shape.Volume() == pytest.approx(original.Volume(), rel=1e-9)
    assert shape.cut(original).Volume() + original.cut(shape).Volume() < 1e-7
    assert sorted(face.geomType() for face in shape.Faces()) == sorted(face.geomType() for face in original.Faces())
    assert sorted(edge.geomType() for edge in shape.Edges()) == sorted(edge.geomType() for edge in original.Edges())
    assert_roles(project, shape)
    path = tmp_path / "rib.step"
    cq.exporters.export(shape, str(path))
    imported = cq.importers.importStep(str(path)).val()
    assert imported.isValid() and len(imported.Solids()) == 1
    assert imported.Volume() == pytest.approx(original.Volume(), rel=1e-8)
    assert imported.cut(original).Volume() + original.cut(imported).Volume() < 1e-7


@pytest.mark.parametrize("angle", [EPS / 2, EPS, 2 * EPS])
def test_rib_retains_the_original_eps_draft_branch(angle):
    project = rib_project()
    feature(project, "shell")["parameters"]["draft_angle"] = angle
    shape, original = direct_rib(project), original_rib(project)
    assert shape.isValid() and len(shape.Solids()) == 1
    assert shape.Volume() == pytest.approx(original.Volume(), rel=1e-9)
    assert shape.cut(original).Volume() + original.cut(shape).Volume() < 1e-7
    assert_roles(project, shape)


@pytest.mark.parametrize("axis", ["x", "y"])
def test_rib_dimensions_floor_axis_and_draft_switch_keep_six_faces_and_adjacent_edges(axis):
    project = rib_project()
    feature(project, "rib-1")["parameters"]["axis"] = axis
    first = direct_rib(project)
    old_keys = keys(first)
    assert_roles(project, first)
    feature(project, "rib-1")["parameters"].update(x=16, y=14, length=12, thickness=4, height=10,
                                                 axis="y" if axis == "x" else "x")
    shell = feature(project, "shell")["parameters"]
    shell.update(floor_thickness=3, draft_angle=1)
    drafted = direct_rib(project)
    assert keys(drafted) == old_keys
    assert_roles(project, drafted)
    shell["draft_angle"] = 0
    straight = direct_rib(project)
    assert keys(straight) == old_keys
    assert_roles(project, straight)
    assert straight.Volume() != pytest.approx(drafted.Volume())


@pytest.mark.parametrize("recreated_id", ["rib-1", "shell"])
def test_rib_sources_require_self_and_shell_creation_without_unrelated_authors(recreated_id):
    project = rib_project()
    first, other = direct_rib(project), direct_rib(project, "rib-2")
    feature(project, recreated_id)["created_at"] = "2026-11-03T11:00:00Z"
    recreated, new_other = direct_rib(project), direct_rib(project, "rib-2")
    assert keys(first).isdisjoint(keys(recreated))
    assert recreated.Volume() == pytest.approx(first.Volume(), rel=1e-9)
    if recreated_id == "rib-1":
        assert keys(other) == keys(new_other)
    else:
        assert keys(other).isdisjoint(keys(new_other))


def test_rib_split_faces_and_existing_adjacent_edges_remain_ambiguous():
    project = rib_project()
    body = direct_rib(project)
    split = topology.boolean(body, cq.Solid.makeBox(2, 5, 10, cq.Vector(14, 7, 1)), "cut", "rib-split")
    assert split.isValid() and len(split.Solids()) == 2
    assert split.Volume() == pytest.approx(body.Volume() - 2 * 3 * 8)
    for role in ("Top", "Bottom", "Front", "Back"):
        assert topology.resolve(split, "face", rib_key(project, role))[0] == "ambiguous"
    assert topology.resolve(split, "edge", edge_key(project, "Top", "Front"))[0] == "ambiguous"
    for role in ("Left", "Right"):
        assert topology.resolve(split, "face", rib_key(project, role))[0] == "unique"


@pytest.mark.parametrize("offset", [0, 7, 14])
def test_rib_coincident_overlapping_and_shared_coplanar_authors_remain_ambiguous(offset):
    project = rib_project()
    body = direct_rib(project)
    other_project = deepcopy(project)
    item = feature(other_project, "rib-1")
    item["feature_id"] = "second-author"
    item["parameters"]["x"] += offset
    other = direct_rib(other_project, "second-author")
    merged = topology.boolean(body, other, "fuse", "rib-merge")
    assert merged.isValid() and len(merged.Solids()) == 1
    assert merged.Volume() == pytest.approx((14 + offset) * 3 * 8)
    for role in ("Top", "Bottom", "Front", "Back"):
        key, other_key = rib_key(project, role), rib_key(other_project, role, "second-author")
        assert topology.resolve(merged, "face", key)[0] == "ambiguous"
        assert topology.resolve(merged, "face", other_key)[0] == "ambiguous"
        contributors = [face for face in merged.Faces() if key in topology.describe(merged, face)["source_keys"]]
        assert len(contributors) == 1 and other_key in topology.describe(merged, contributors[0])["source_keys"]
    if offset:
        assert topology.resolve(merged, "face", rib_key(project, "Right"))[0] == "missing"
        assert topology.resolve(merged, "face", rib_key(other_project, "Left", "second-author"))[0] == "missing"


def test_rib_copied_sources_cannot_recover_by_distance():
    project = rib_project()
    body = direct_rib(project)
    repeated = topology.translated(topology.copy(body), (20, 0, 0))
    compound = topology.boolean(body, repeated, "fuse", "rib-copy")
    assert compound.isValid() and len(compound.Solids()) == 2
    for role in ROLES:
        key = rib_key(project, role)
        assert topology.resolve(repeated, "face", key)[0] == "unique"
        assert topology.resolve(compound, "face", key)[0] == "ambiguous"
    assert topology.resolve(compound, "edge", edge_key(project, "Top", "Front"))[0] == "ambiguous"


@pytest.mark.parametrize("parameters,angle,diagnostic", [
    ({"thickness": .1}, 1, "draft_angle_consumes_profile"),
    ({"x": 1}, 0, "invalid_rib"),
    ({"y": 38}, 0, "invalid_rib"),
    ({"height": 19}, 0, "invalid_rib"),
])
def test_rib_source_construction_keeps_draft_and_cavity_guards(parameters, angle, diagnostic):
    project = rib_project()
    feature(project, "rib-1")["parameters"].update(parameters)
    feature(project, "shell")["parameters"]["draft_angle"] = angle
    with pytest.raises(GeometryFailure, match=diagnostic):
        direct_rib(project)


def test_rib_final_fusion_cache_parameters_and_author_scope_round_trip_real_step(tmp_path):
    project = rib_project()

    def build(label):
        result = build_geometry(project, tmp_path / label)
        assert result["status"] == "success", result["diagnostics"]
        shape = cq.importers.importStep(str(tmp_path / label / "model.step")).val()
        assert shape.isValid() and len(shape.Solids()) == 1
        part = next(item for item in result["parts"] if item["part_id"] == "shell")
        assert shape.Volume() == pytest.approx(result["exact"]["volume_mm3"], rel=1e-7)
        assert shape.Volume() == pytest.approx(part["volume_mm3"], rel=1e-7)
        assert all(item["design_version"] == project["current_version"] for item in part["topology_refs"])
        return result, part, shape

    def reference(part, key, kind="face"):
        refs = [item for item in part["topology_refs"] if item["kind"] == kind and key in item["source_keys"]]
        assert len(refs) == 1 and refs[0]["source_status"] == "unique" and refs[0]["selectable"]
        return refs[0]

    def material_at(shape, x, y, z=3):
        return shape.intersect(cq.Solid.makeBox(.4, .4, .4, cq.Vector(x - .2, y - .2, z))).Volume()

    first, part, initial_step = build("first")
    sources = {fid: [rib_key(project, role, fid) for role in ROLES if role != "Bottom"]
               for fid in ("rib-1", "rib-2")}
    shell_bottom = topology.source_key("template", [origin(feature(project, "shell")), "outer"], "face", "Bottom")
    top_edge = edge_key(project, "Top", "Front")
    assert reference(part, sources["rib-1"][0])["point_mm"] == pytest.approx([15, 9.5, 10])
    for fid in sources:
        assert not any(rib_key(project, "Bottom", fid) in item["source_keys"] for item in part["topology_refs"])
    assert material_at(initial_step, 12, 9.5) == pytest.approx(.4 ** 3)
    for fid in sources:
        for key in sources[fid]:
            reference(part, key)
    reference(part, top_edge, "edge")
    warm, warm_part, _ = build("warm")
    assert not warm["recomputed_feature_ids"]
    assert reference(warm_part, top_edge, "edge")["reference_id"] == reference(part, top_edge, "edge")["reference_id"]

    feature(project, "rib-1")["parameters"].update(x=16, y=14, length=12, thickness=4, height=10, axis="y")
    project["current_version"] += 1
    moved, moved_part, moved_step = build("moved")
    assert set(moved["recomputed_feature_ids"]) == {"rib-1", "rib-2"}
    assert reference(moved_part, sources["rib-1"][0])["point_mm"] == pytest.approx([18, 20, 12])
    assert reference(moved_part, top_edge, "edge")["fingerprint"] != reference(part, top_edge, "edge")["fingerprint"]
    assert material_at(moved_step, 12, 9.5) < 1e-7
    assert material_at(moved_step, 18, 20) == pytest.approx(.4 ** 3)
    for key in sources["rib-2"] + [shell_bottom]:
        assert reference(moved_part, key)["fingerprint"] == reference(part, key)["fingerprint"]

    shell = feature(project, "shell")["parameters"]
    shell.update(floor_thickness=3, draft_angle=1)
    project["current_version"] += 1
    drafted, drafted_part, drafted_step = build("drafted")
    assert set(drafted["recomputed_feature_ids"]) == {"shell", "rib-1", "rib-2"}
    assert reference(drafted_part, sources["rib-1"][0])["point_mm"] == pytest.approx([18, 20, 13])
    assert reference(drafted_part, rib_key(project, "Front"))["normal"][2] > .01
    reference(drafted_part, top_edge, "edge")
    assert material_at(drafted_step, 18, 20, z=12.5) == pytest.approx(.4 ** 3)
    assert material_at(moved_step, 18, 20, z=12.5) < 1e-7
    assert drafted_step.Volume() != pytest.approx(moved_step.Volume())
    shell["draft_angle"] = 0
    project["current_version"] += 1
    _, straight_part, straight_step = build("straight-again")
    assert reference(straight_part, rib_key(project, "Front"))["normal"][2] == pytest.approx(0)
    assert straight_step.Volume() > drafted_step.Volume()

    feature(project, "rib-1")["created_at"] = "2026-11-03T11:00:00Z"
    project["current_version"] += 1
    recreated, recreated_part, recreated_step = build("recreated-rib")
    assert set(recreated["recomputed_feature_ids"]) == {"rib-1", "rib-2"}
    for key in sources["rib-1"] + [top_edge]:
        assert not any(key in item["source_keys"] for item in recreated_part["topology_refs"])
    for role in ROLES[1:]:
        reference(recreated_part, rib_key(project, role))
    for key in sources["rib-2"] + [shell_bottom]:
        assert reference(recreated_part, key)["fingerprint"] == reference(straight_part, key)["fingerprint"]
    assert recreated_step.Volume() == pytest.approx(straight_step.Volume(), rel=1e-9)
    recreated_sources = [rib_key(project, role, fid) for fid in sources for role in ROLES[1:]]

    feature(project, "shell")["created_at"] = "2026-11-03T12:00:00Z"
    project["current_version"] += 1
    reshelled, reshelled_part, reshelled_step = build("recreated-shell")
    assert set(reshelled["recomputed_feature_ids"]) == {"shell", "rib-1", "rib-2"}
    for key in recreated_sources + [shell_bottom]:
        assert not any(key in item["source_keys"] for item in reshelled_part["topology_refs"])
    for fid in sources:
        for role in ROLES[1:]:
            reference(reshelled_part, rib_key(project, role, fid))
    assert reshelled_step.Volume() == pytest.approx(recreated_step.Volume(), rel=1e-9)
    assert material_at(reshelled_step, 12, 9.5) < 1e-7


@pytest.mark.parametrize("parameters,angle,diagnostic", [
    ({"thickness": .1}, 1, "draft_angle_consumes_profile"),
    ({"x": 1}, 0, "invalid_rib"),
])
def test_rib_failed_cached_build_preserves_the_previous_real_step(parameters, angle, diagnostic, tmp_path):
    project = rib_project()
    valid = build_geometry(project, tmp_path)
    assert valid["status"] == "success", valid["diagnostics"]
    exported = (tmp_path / "model.step").read_bytes()
    broken = deepcopy(project)
    broken["current_version"] += 1
    feature(broken, "rib-1")["parameters"].update(parameters)
    feature(broken, "shell")["parameters"]["draft_angle"] = angle
    for _ in range(2):
        result = build_geometry(broken, tmp_path)
        assert result["status"] == "geometry_failure"
        assert result["failed_feature_id"] == "rib-1"
        assert diagnostic in result["diagnostics"][0]
        assert not result["exact"]["valid"] and not result["parts"]
        assert (tmp_path / "model.step").read_bytes() == exported
