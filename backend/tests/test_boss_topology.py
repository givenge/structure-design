import json
import math
from copy import deepcopy
from pathlib import Path

import cadquery as cq
import pytest

from app import topology
from app.cad import EPS, GeometryFailure, _make_feature, build_geometry


def boss_project():
    project = json.loads((Path(__file__).parent / "fixtures" / "enclosure.json").read_text())
    project["features"] = [item for item in project["features"]
                           if item["feature_id"] in ("shell", "boss-1", "boss-2")]
    for item in project["features"]:
        item["created_at"] = "2026-11-03T06:00:00Z"
    feature(project, "shell")["parameters"].update(length=50, width=40, height=20, corner_radius=2)
    feature(project, "boss-1")["parameters"].update(height=8)
    feature(project, "boss-2")["parameters"].update(x=35, y=25, height=6)
    return project


def feature(project, feature_id):
    return next(item for item in project["features"] if item["feature_id"] == feature_id)


def origin(item):
    return [item["feature_id"], item["type"], item.get("created_at")]


def boss_key(project, feature_id, tool, role):
    scope = [origin(feature(project, feature_id)), origin(feature(project, "shell"))]
    return topology.source_key("template", [scope, tool], "face", role)


def direct_boss(project, feature_id="boss-1"):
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


@pytest.mark.parametrize("angle", [0, 1])
def test_boss_roles_preserve_original_real_geometry_and_step(angle, tmp_path):
    project = boss_project()
    shell = feature(project, "shell")["parameters"]
    shell["draft_angle"] = angle
    p = feature(project, "boss-1")["parameters"]
    radius, inner = p["outer_diameter"] / 2, p["hole_diameter"] / 2
    taper = p["height"] * math.tan(math.radians(angle))
    point = cq.Vector(p["x"], p["y"], shell["floor_thickness"])
    outer = (cq.Solid.makeCylinder(radius, p["height"], point) if taper <= EPS else
             cq.Solid.makeCone(radius, radius - taper, p["height"], point))
    bore = (cq.Solid.makeCylinder(inner, p["height"], point) if taper <= EPS else
            cq.Solid.makeCone(inner, inner + taper, p["height"], point))
    original = outer.cut(bore)
    shape = direct_boss(project)
    assert shape.isValid() and len(shape.Solids()) == 1
    assert shape.Volume() == pytest.approx(original.Volume(), rel=1e-9)
    assert shape.cut(original).Volume() + original.cut(shape).Volume() < 1e-7
    assert shape.Volume() == pytest.approx(math.pi * p["height"] / 3 * (
        radius ** 2 + radius * (radius - taper) + (radius - taper) ** 2
        - inner ** 2 - inner * (inner + taper) - (inner + taper) ** 2), rel=1e-9)

    top = source_face(shape, boss_key(project, "boss-1", "outer", "Top"))
    bottom = source_face(shape, boss_key(project, "boss-1", "outer", "Bottom"))
    assert top.geomType() == bottom.geomType() == "PLANE"
    assert top.Center().toTuple() == pytest.approx((10, 10, 10))
    assert bottom.Center().z == pytest.approx(2)
    assert top.Area() == pytest.approx(math.pi * ((radius - taper) ** 2 - (inner + taper) ** 2))
    for tool in ("outer", "bore"):
        side = source_face(shape, boss_key(project, "boss-1", tool, "Side"))
        assert side.geomType() == ("CYLINDER" if angle == 0 else "CONE")
        assert side.Center().toTuple() == pytest.approx((10, 10, side.Center().z))
        for role in ("Top", "Bottom"):
            if tool == "bore":
                assert topology.resolve(shape, "face", boss_key(project, "boss-1", tool, role))[0] == "missing"
    assert len(shape.Faces()) == 4
    assert all(topology.describe(shape, face)["source_status"] == "unique" for face in shape.Faces())
    seams = [edge for edge in shape.Edges() if edge.geomType() == "LINE"]
    assert len(seams) == 2
    assert all(topology.describe(shape, edge)["source_status"] == "untracked" for edge in seams)
    assert all(topology.describe(shape, edge)["source_status"] == "unique"
               for edge in shape.Edges() if edge.geomType() == "CIRCLE")

    path = tmp_path / "boss.step"
    cq.exporters.export(shape, str(path))
    imported = cq.importers.importStep(str(path)).val()
    assert imported.isValid() and len(imported.Solids()) == 1
    assert imported.Volume() == pytest.approx(shape.Volume(), rel=1e-8)
    assert imported.cut(shape).Volume() + shape.cut(imported).Volume() < 1e-7


def test_boss_dimensions_and_draft_switch_keep_authors_and_follow_geometry():
    project = boss_project()
    first = direct_boss(project)
    old_keys = keys(first)
    p = feature(project, "boss-1")["parameters"]
    shell = feature(project, "shell")["parameters"]
    p.update(x=18, y=15, height=11, outer_diameter=8, hole_diameter=3.5)
    shell.update(floor_thickness=3, draft_angle=1)
    drafted = direct_boss(project)
    assert keys(drafted) == old_keys
    assert source_face(drafted, boss_key(project, "boss-1", "outer", "Top")).Center().toTuple() == pytest.approx((18, 15, 14))
    assert source_face(drafted, boss_key(project, "boss-1", "outer", "Bottom")).Center().z == pytest.approx(3)
    for tool in ("outer", "bore"):
        assert source_face(drafted, boss_key(project, "boss-1", tool, "Side")).geomType() == "CONE"
    shell["draft_angle"] = 0
    straight = direct_boss(project)
    assert keys(straight) == old_keys
    for tool in ("outer", "bore"):
        assert source_face(straight, boss_key(project, "boss-1", tool, "Side")).geomType() == "CYLINDER"
    assert straight.Volume() != pytest.approx(drafted.Volume())


@pytest.mark.parametrize("recreated_id", ["boss-1", "shell"])
def test_boss_sources_require_both_author_creation_identities(recreated_id):
    project = boss_project()
    first, other = direct_boss(project), direct_boss(project, "boss-2")
    feature(project, recreated_id)["created_at"] = "2026-11-03T07:00:00Z"
    recreated, new_other = direct_boss(project), direct_boss(project, "boss-2")
    assert keys(first).isdisjoint(keys(recreated))
    assert recreated.Volume() == pytest.approx(first.Volume(), rel=1e-9)
    if recreated_id == "boss-1":
        assert keys(other) == keys(new_other)
    else:
        assert keys(other).isdisjoint(keys(new_other))


def test_boss_split_and_coincident_author_merge_remain_ambiguous():
    project = boss_project()
    shape = direct_boss(project)
    top = boss_key(project, "boss-1", "outer", "Top")
    cutter = cq.Solid.makeBox(1, 12, 12, cq.Vector(9.5, 4, 1))
    split = topology.boolean(shape, cutter, "cut", "boss-split")
    assert split.isValid() and len(split.Solids()) == 2
    assert topology.resolve(split, "face", top)[0] == "ambiguous"
    other_project = deepcopy(project)
    feature(other_project, "boss-1")["feature_id"] = "second-author"
    coincident = direct_boss(other_project, "second-author")
    merged = topology.boolean(shape, coincident, "fuse", "boss-merge")
    assert merged.isValid() and len(merged.Solids()) == 1
    assert merged.Volume() == pytest.approx(shape.Volume(), rel=1e-9)
    for tool, role in (("outer", "Top"), ("outer", "Side"), ("bore", "Side")):
        key = boss_key(project, "boss-1", tool, role)
        other_key = boss_key(other_project, "second-author", tool, role)
        assert topology.resolve(merged, "face", key)[0] == "ambiguous"
        assert topology.resolve(merged, "face", other_key)[0] == "ambiguous"
        contributors = [face for face in merged.Faces() if key in topology.describe(merged, face)["source_keys"]]
        assert len(contributors) == 1 and other_key in topology.describe(merged, contributors[0])["source_keys"]


def test_boss_copied_sources_cannot_recover_by_distance():
    project = boss_project()
    shape = direct_boss(project)
    repeated = topology.translated(topology.copy(shape), (15, 0, 0))
    compound = topology.boolean(shape, repeated, "fuse", "boss-copy")
    assert compound.isValid() and len(compound.Solids()) == 2
    for tool, role in (("outer", "Top"), ("outer", "Side"), ("bore", "Side")):
        key = boss_key(project, "boss-1", tool, role)
        assert topology.resolve(repeated, "face", key)[0] == "unique"
        assert topology.resolve(compound, "face", key)[0] == "ambiguous"


@pytest.mark.parametrize("parameters,angle,diagnostic", [
    ({"hole_diameter": 7}, 0, "invalid_boss"),
    ({"x": 2}, 0, "invalid_boss"),
    ({"height": 19}, 0, "invalid_boss"),
    ({"hole_diameter": 6.8}, 1, "invalid_boss_draft"),
])
def test_boss_source_construction_keeps_geometry_guards(parameters, angle, diagnostic):
    project = boss_project()
    feature(project, "boss-1")["parameters"].update(parameters)
    feature(project, "shell")["parameters"]["draft_angle"] = angle
    with pytest.raises(GeometryFailure, match=diagnostic):
        direct_boss(project)


def test_boss_final_fusion_cache_and_creation_scope_round_trip_real_step(tmp_path):
    project = boss_project()

    def build(label):
        result = build_geometry(project, tmp_path / label)
        assert result["status"] == "success", result["diagnostics"]
        step = cq.importers.importStep(str(tmp_path / label / "model.step")).val()
        assert step.isValid() and len(step.Solids()) == 1
        part = next(item for item in result["parts"] if item["part_id"] == "shell")
        assert step.Volume() == pytest.approx(result["exact"]["volume_mm3"], rel=1e-7)
        assert step.Volume() == pytest.approx(part["volume_mm3"], rel=1e-7)
        assert all(item["design_version"] == project["current_version"] for item in part["topology_refs"])
        return result, part, step

    def reference(part, key):
        refs = [item for item in part["topology_refs"] if item["kind"] == "face" and key in item["source_keys"]]
        assert len(refs) == 1 and refs[0]["source_status"] == "unique" and refs[0]["selectable"]
        return refs[0]

    def material_at(shape, x, y, radius=0.5, z=3):
        return shape.intersect(cq.Solid.makeCylinder(radius, 1, cq.Vector(x, y, z))).Volume()

    first, part, initial_step = build("first")
    sources = {fid: [boss_key(project, fid, tool, role) for tool, role in
                    (("outer", "Top"), ("outer", "Side"), ("bore", "Side"))] for fid in ("boss-1", "boss-2")}
    shell_bottom = topology.source_key("template", [origin(feature(project, "shell")), "outer"], "face", "Bottom")
    assert reference(part, sources["boss-1"][0])["point_mm"] == pytest.approx([10, 10, 10])
    assert not any(boss_key(project, "boss-1", "outer", "Bottom") in item["source_keys"] for item in part["topology_refs"])
    assert material_at(initial_step, 10, 10) < 1e-7
    assert material_at(initial_step, 12.5, 10) == pytest.approx(math.pi * 0.25)
    for fid in sources:
        for key in sources[fid]:
            reference(part, key)
    warm, warm_part, _ = build("warm")
    assert not warm["recomputed_feature_ids"]
    assert reference(warm_part, sources["boss-1"][2])["reference_id"] == reference(part, sources["boss-1"][2])["reference_id"]

    feature(project, "boss-1")["parameters"].update(x=18, y=15, height=10, outer_diameter=8, hole_diameter=4)
    project["current_version"] += 1
    moved, moved_part, moved_step = build("moved")
    assert "boss-1" in moved["recomputed_feature_ids"]
    assert reference(moved_part, sources["boss-1"][0])["point_mm"] == pytest.approx([18, 15, 12])
    assert reference(moved_part, sources["boss-1"][2])["point_mm"][:2] == pytest.approx([18, 15])
    assert reference(moved_part, sources["boss-1"][2])["fingerprint"] != reference(part, sources["boss-1"][2])["fingerprint"]
    assert material_at(moved_step, 12.5, 10) < 1e-7
    assert material_at(moved_step, 21, 15) == pytest.approx(math.pi * 0.25)
    assert material_at(moved_step, 18, 15) < 1e-7
    assert material_at(moved_step, 19.7, 15, 0.1) < 1e-7
    assert material_at(initial_step, 11.7, 10, 0.1) == pytest.approx(math.pi * 0.01)
    for key in sources["boss-2"] + [shell_bottom]:
        assert reference(moved_part, key)["fingerprint"] == reference(part, key)["fingerprint"]

    feature(project, "shell")["parameters"]["draft_angle"] = 1
    project["current_version"] += 1
    drafted, drafted_part, drafted_step = build("drafted")
    assert set(drafted["recomputed_feature_ids"]) >= {"shell", "boss-1", "boss-2"}
    for fid in sources:
        assert reference(drafted_part, sources[fid][0])["geometry_type"] == "PLANE"
        for key in sources[fid][1:]:
            assert reference(drafted_part, key)["geometry_type"] == "CONE"
    assert material_at(drafted_step, 18, 15) < 1e-7
    assert drafted_step.Volume() != pytest.approx(moved_step.Volume())
    feature(project, "shell")["parameters"]["draft_angle"] = 0
    project["current_version"] += 1
    _, straight_part, straight_step = build("straight-again")
    for fid in sources:
        for key in sources[fid][1:]:
            assert reference(straight_part, key)["geometry_type"] == "CYLINDER"
    assert straight_step.Volume() == pytest.approx(moved_step.Volume(), rel=1e-9)

    feature(project, "boss-1")["created_at"] = "2026-11-03T07:00:00Z"
    project["current_version"] += 1
    recreated, recreated_part, recreated_step = build("recreated-boss")
    assert "boss-1" in recreated["recomputed_feature_ids"]
    assert not any(key in item["source_keys"] for key in sources["boss-1"] for item in recreated_part["topology_refs"])
    for tool, role in (("outer", "Top"), ("outer", "Side"), ("bore", "Side")):
        reference(recreated_part, boss_key(project, "boss-1", tool, role))
    for key in sources["boss-2"] + [shell_bottom]:
        assert reference(recreated_part, key)["fingerprint"] == reference(moved_part, key)["fingerprint"]
    assert recreated_step.Volume() == pytest.approx(moved_step.Volume(), rel=1e-9)
    recreated_sources = [boss_key(project, fid, tool, role) for fid in sources
                         for tool, role in (("outer", "Top"), ("outer", "Side"), ("bore", "Side"))]

    feature(project, "shell")["created_at"] = "2026-11-03T08:00:00Z"
    project["current_version"] += 1
    reshelled, reshelled_part, reshelled_step = build("recreated-shell")
    assert set(reshelled["recomputed_feature_ids"]) >= {"shell", "boss-1", "boss-2"}
    for key in recreated_sources + [shell_bottom]:
        assert not any(key in item["source_keys"] for item in reshelled_part["topology_refs"])
    for fid in sources:
        for tool, role in (("outer", "Top"), ("outer", "Side"), ("bore", "Side")):
            reference(reshelled_part, boss_key(project, fid, tool, role))
    assert reshelled_step.Volume() == pytest.approx(recreated_step.Volume(), rel=1e-9)
    assert material_at(reshelled_step, 18, 15) < 1e-7


@pytest.mark.parametrize("blocker_type", ["rib", "boss"])
def test_boss_authored_sources_do_not_bypass_cached_blocked_bore_failure(blocker_type, tmp_path):
    project = boss_project()
    valid = build_geometry(project, tmp_path)
    assert valid["status"] == "success", valid["diagnostics"]
    exported = (tmp_path / "model.step").read_bytes()
    broken = deepcopy(project)
    broken["current_version"] += 1
    blocker = ({"feature_id": "blocking-boss", "type": "boss", "parameters":
                {**feature(project, "boss-1")["parameters"], "hole_diameter": 2}} if blocker_type == "boss" else
               {"feature_id": "blocking-rib", "type": "rib", "parameters":
                {"x": 8.5, "y": 8.5, "length": 3, "thickness": 3, "height": 8, "axis": "x"}})
    broken["features"].append({**blocker, "name": "Bore obstruction", "depends_on": ["shell"],
                               "created_at": "2026-11-03T09:00:00Z"})
    for _ in range(2):
        result = build_geometry(broken, tmp_path)
        assert result["status"] == "geometry_failure"
        assert result["failed_feature_id"] == "boss-1"
        assert "blocked_boss_hole" in result["diagnostics"][0]
        assert blocker["feature_id"] in result["diagnostics"][0]
        assert not result["exact"]["valid"] and not result["parts"]
        assert (tmp_path / "model.step").read_bytes() == exported
