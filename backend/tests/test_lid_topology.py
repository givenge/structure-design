import json
import math
from pathlib import Path

import cadquery as cq
import pytest

from app import topology
from app.cad import (EPS, GeometryFailure, _drafted_rounded_box, _make_feature,
                     _rectangle_wire, _rounded_profile, _rounded_wire, _snap_fit_geometry, build_geometry)


def lid_project():
    project = json.loads((Path(__file__).parent / "fixtures" / "enclosure.json").read_text())
    project["features"] = [feature for feature in project["features"]
                           if feature["feature_id"] in ("shell", "lid", "boss-1", "boss-2")]
    for feature in project["features"]:
        feature["created_at"] = "2026-11-03T03:00:00Z"
    project["features"].extend([
        {"feature_id": "locator-front", "name": "Front pin", "type": "locator",
         "created_at": "2026-11-03T03:00:00Z", "depends_on": ["shell", "lid"],
         "parameters": {"side": "front", "position": 50, "pin_diameter": 1,
                        "pin_length": 3.5, "clearance": 0.2}},
        {"feature_id": "locator-back", "name": "Back pin", "type": "locator",
         "created_at": "2026-11-03T03:00:00Z", "depends_on": ["shell", "lid"],
         "parameters": {"side": "back", "position": 100, "pin_diameter": 1,
                        "pin_length": 3.5, "clearance": 0.2}},
    ])
    return project


def feature(project, feature_id):
    return next(item for item in project["features"] if item["feature_id"] == feature_id)


def origin(item):
    return [item["feature_id"], item["type"], item.get("created_at")]


def lid_scope(project):
    return [origin(feature(project, "lid")), origin(feature(project, "shell"))]


def key(scope, role):
    return topology.source_key("template", scope, "face", role)


def source_face(shape, source):
    status, face = topology.resolve(shape, "face", source)
    assert status == "unique"
    return face


def direct_lid(project, snaps=()):
    shell = {**feature(project, "shell")["parameters"],
             "_topology_origin": origin(feature(project, "shell"))}
    return _make_feature(feature(project, "lid"), feature(project, "lid")["parameters"], shell, {},
                         [item for item in project["features"] if item["type"] == "boss"],
                         [item for item in project["features"] if item["type"] == "locator"], list(snaps))


@pytest.mark.parametrize("radii", [(3, 3), (2, 3), (3, 2)])
def test_round_primitive_caps_sides_and_untracked_seam_match_real_geometry(radii):
    bottom, top = radii
    shape = topology.cylinder_or_cone(bottom, top, 5, "round-tool")
    old = cq.Solid.makeCylinder(bottom, 5) if bottom == top else cq.Solid.makeCone(bottom, top, 5)
    assert shape.isValid() and len(shape.Solids()) == 1
    assert shape.Volume() == pytest.approx(math.pi * 5 * (bottom ** 2 + bottom * top + top ** 2) / 3)
    assert shape.cut(old).Volume() + old.cut(shape).Volume() < 1e-7
    assert source_face(shape, key("round-tool", "Bottom")).Center().z == pytest.approx(0)
    assert source_face(shape, key("round-tool", "Top")).Center().z == pytest.approx(5)
    assert source_face(shape, key("round-tool", "Side")).geomType() == ("CYLINDER" if bottom == top else "CONE")
    seams = [edge for edge in shape.Edges() if edge.geomType() == "LINE"]
    assert len(seams) == 1
    assert topology.describe(shape, seams[0])["source_status"] == "untracked"
    assert all(topology.describe(shape, edge)["source_status"] == "unique"
               for edge in shape.Edges() if edge not in seams)


@pytest.mark.parametrize("radius", [0, 5])
def test_ring_uses_real_inner_wire_and_preserves_distinct_outer_inner_sources(radius):
    inner_radius = max(radius - 2, 0)
    shape = topology.template_ring(_rounded_profile(40, 30, radius),
                                   _rounded_profile(36, 26, inner_radius, 0, 2, 2), 0.8, "seal")
    face = cq.Face.makeFromWires(_rounded_wire(40, 30, radius, 0),
                                [_rounded_wire(36, 26, inner_radius, 0, 2, 2)])
    old = cq.Solid.extrudeLinear(face.outerWire(), face.innerWires(), cq.Vector(0, 0, 0.8))
    assert shape.isValid() and len(shape.Solids()) == 1
    assert shape.Volume() == pytest.approx(face.Area() * 0.8, rel=1e-8)
    assert shape.cut(old).Volume() + old.cut(shape).Volume() < 1e-7
    assert len(source_face(shape, key("seal", "Top")).innerWires()) == 1
    assert source_face(shape, key("seal", "Bottom")).Center().z == pytest.approx(0)
    assert source_face(shape, key("seal", "OuterFront")).Center().y == pytest.approx(0)
    assert source_face(shape, key("seal", "InnerFront")).Center().y == pytest.approx(2)
    void_probe = cq.Solid.makeCylinder(1, 0.8, cq.Vector(20, 15, 0))
    assert shape.intersect(void_probe).Volume() < 1e-7
    assert all(topology.describe(shape, item)["source_status"] == "unique"
               for item in shape.Faces() + shape.Edges())


@pytest.mark.parametrize("radius,angle", [(0, 0), (4, 0), (4, 2), (0.1, 2)])
def test_lid_matches_top_envelope_with_holes_groove_pins_and_clip(radius, angle):
    project = lid_project()
    shell = feature(project, "shell")["parameters"]
    shell.update({"corner_radius": radius, "draft_angle": angle})
    lid = feature(project, "lid")["parameters"]
    lid.update({"seal_groove_width": 1, "seal_groove_depth": 0.5, "seal_groove_inset": 15})
    snap = {"feature_id": "snap-front", "type": "snap_fit", "created_at": "2026-11-03T03:00:00Z",
            "parameters": {"side": "front", "position": 75, "beam_width": 6, "beam_thickness": 0.8,
                           "beam_length": 8, "hook_depth": 1, "hook_height": 1.5,
                           "hook_overhang": 0.5, "clearance": 0.3}}
    snap["source_origin"] = [origin(feature(project, "shell")), origin(feature(project, "lid")), origin(snap)]
    snap["clip"], snap["window"] = _snap_fit_geometry(snap["parameters"], shell, lid,
                                                     snap["feature_id"], snap["source_origin"])
    length, width = shell["length"], shell["width"]
    lid_radius = radius
    old = _drafted_rounded_box(length, width, lid["thickness"], lid_radius, angle, "lid")
    for boss in (item["parameters"] for item in project["features"] if item["type"] == "boss"):
        hole_radius = (boss["screw_shank_diameter"] + lid["hole_clearance"]) / 2
        bottom_radius = hole_radius - lid["thickness"] * math.tan(math.radians(angle))
        bore = (cq.Solid.makeCylinder(hole_radius, lid["thickness"]) if angle == 0 else
                cq.Solid.makeCone(bottom_radius, hole_radius, lid["thickness"]))
        old = old.cut(bore.translate((boss["x"], boss["y"], 0)))
    outer_length, outer_width = length - 30, width - 30
    outer_radius = max(lid_radius - 15, 0)
    ring = cq.Face.makeFromWires(_rounded_wire(outer_length, outer_width, outer_radius, 0, 15, 15),
                                [_rounded_wire(outer_length - 2, outer_width - 2,
                                               max(outer_radius - 1, 0), 0, 16, 16)])
    groove = cq.Solid.extrudeLinear(ring.outerWire(), ring.innerWires(), cq.Vector(0, 0, 0.5))
    old = old.cut(groove)
    local_delta = (0, 0, -shell["height"] - lid["gap"])
    for locator in (item for item in project["features"] if item["type"] == "locator"):
        lp = locator["parameters"]
        y = 1 if lp["side"] == "front" else shell["width"] - 1
        base = cq.Vector(lp["position"], y, 40.2 - lp["pin_length"])
        tip_radius = 0.5 - lp["pin_length"] * math.tan(math.radians(angle))
        pin = (cq.Solid.makeCylinder(0.5, lp["pin_length"], base) if angle == 0 else
               cq.Solid.makeCone(tip_radius, 0.5, lp["pin_length"], base))
        old = old.fuse(pin.translate(local_delta))
    old = old.fuse(snap["clip"].translate(local_delta)).clean()
    old = old.translate((0, 0, shell["height"] + lid["gap"]))
    assert old.isValid() and len(old.Solids()) == 1
    shape = direct_lid(project, [snap])
    assert shape.isValid() and len(shape.Solids()) == 1
    assert shape.Volume() == pytest.approx(old.Volume(), rel=1e-8)
    assert shape.cut(old).Volume() + old.cut(shape).Volume() < 1e-5
    assert source_face(shape, key(lid_scope(project), "Top")).Center().z == pytest.approx(42.2)
    for boss in (item for item in project["features"] if item["type"] == "boss"):
        bore = source_face(shape, key([lid_scope(project), "bore", origin(boss)], "Side"))
        assert bore.Center().x == pytest.approx(boss["parameters"]["x"], abs=1e-6)
        assert bore.Center().y == pytest.approx(boss["parameters"]["y"], abs=1e-6)
        seam = next(edge for edge in bore.Edges() if edge.geomType() == "LINE")
        assert topology.describe(shape, seam)["source_status"] == "untracked"
    floor = source_face(shape, key([lid_scope(project), "groove"], "Top"))
    assert floor.Center().z == pytest.approx(40.7)
    assert floor.normalAt().z == pytest.approx(-1)
    for locator in (item for item in project["features"] if item["type"] == "locator"):
        pin_scope = [lid_scope(project), "pin", origin(locator)]
        assert source_face(shape, key(pin_scope, "Bottom")).Center().z == pytest.approx(36.7)
        pin_wall = source_face(shape, key(pin_scope, "Side"))
        assert pin_wall.Center().x == pytest.approx(locator["parameters"]["position"])
        seam = next(edge for edge in pin_wall.Edges() if edge.geomType() == "LINE")
        assert topology.describe(shape, seam)["source_status"] == "untracked"
    assert topology.resolve(shape, "face", key(lid_scope(project), "Bottom"))[0] == "ambiguous"


@pytest.mark.parametrize("side", ["front", "back"])
def test_clip_components_and_window_keep_actual_authors_after_fusion(side):
    project = lid_project()
    shell, lid = feature(project, "shell")["parameters"], feature(project, "lid")["parameters"]
    shell["draft_angle"] = 1
    snap = {"feature_id": "snap", "type": "snap_fit", "created_at": "2026-11-03T03:00:00Z"}
    p = {"side": side, "position": 75, "beam_width": 6, "beam_thickness": 0.8,
         "beam_length": 8, "hook_depth": 1, "hook_height": 1.5, "hook_overhang": 0.5, "clearance": 0.3}
    scope = [origin(feature(project, "shell")), origin(feature(project, "lid")), origin(snap)]
    clip, window = _snap_fit_geometry(p, shell, lid, "snap", scope)
    assert clip.isValid() and len(clip.Solids()) == 1
    if side == "front":
        slope = math.tan(math.radians(1))
        z0 = 32.2
        beam_y0, beam_yh = (40 - z0) * slope - 1.1, -1.1
        old_beam = cq.Solid.makeLoft([_rectangle_wire(6, 0.8, z0, 72, beam_y0),
                                      _rectangle_wire(6, 0.8, 40, 72, beam_yh)], ruled=True)
        inner_yh = 2 + (40 - z0 - 1.5) * slope
        old_connector = cq.Solid.makeBox(6, 1 - beam_yh, 0.2 + EPS,
                                         cq.Vector(72, beam_yh, 40))
        neck_y = (40 - z0 - 1.5) * slope - 0.3 - EPS
        old_neck = cq.Solid.makeBox(6, inner_yh + 0.3 - neck_y, 1.5,
                                    cq.Vector(72, neck_y, z0))
        old_head = cq.Solid.makeBox(7, 1, 1.5, cq.Vector(71.5, inner_yh + 0.3, z0))
        old_clip = old_beam.fuse(old_connector).fuse(old_neck).fuse(old_head).clean()
        assert old_clip.isValid() and len(old_clip.Solids()) == 1
        assert clip.Volume() == pytest.approx(old_clip.Volume(), rel=1e-8)
        assert clip.cut(old_clip).Volume() + old_clip.cut(clip).Volume() < 1e-6
    for component in ("beam", "connector", "neck", "head"):
        component_keys = {key([scope, component], role)
                          for role in ("Top", "Bottom", "Left", "Right", "Front", "Back")}
        descendants = [face for face in clip.Faces()
                       if component_keys.intersection(topology.describe(clip, face)["source_keys"])]
        assert descendants, component
        assert all(topology.describe(clip, face)["source_status"] in ("unique", "ambiguous") for face in descendants)
    neck_faces = [face for face in clip.Faces()
                  if any(key([scope, "neck"], role) in topology.describe(clip, face)["source_keys"]
                         for role in ("Top", "Bottom", "Left", "Right", "Front", "Back"))]
    assert any(len(topology.describe(clip, face)["source_keys"]) > 1 for face in neck_faces)
    outer_role = "Front" if side == "front" else "Back"
    assert source_face(clip, key([scope, "beam"], outer_role)).Center().x == pytest.approx(75)
    assert source_face(window, key([scope, "window"], "Top")).Center().z == pytest.approx(34 + EPS)
    assert source_face(window, key([scope, "window"], "Front")).Center().x == pytest.approx(78.3)
    assert all(topology.describe(window, item)["source_status"] == "unique"
               for item in window.Faces() + window.Edges())
    shape = direct_lid(project, [{"feature_id": "snap", "source_origin": scope, "clip": clip}])
    beam = source_face(shape, key([scope, "beam"], outer_role))
    assert beam.Center().x == pytest.approx(75)
    assert beam.BoundingBox().zmin == pytest.approx(32.2, abs=1e-5)
    assert beam.BoundingBox().zmax == pytest.approx(40, abs=1e-5)
    assert source_face(shape, key(lid_scope(project), "Top")).Center().z == pytest.approx(42.2)


@pytest.mark.parametrize("side", ["front", "back"])
def test_thin_drafted_clip_neck_joins_beam_and_lid(side):
    project = lid_project()
    shell, lid = feature(project, "shell")["parameters"], feature(project, "lid")["parameters"]
    shell["draft_angle"] = 2
    snap = {"feature_id": "snap", "type": "snap_fit", "created_at": "2026-11-03T03:00:00Z"}
    p = {"side": side, "position": 75, "beam_width": 6, "beam_thickness": 0.01,
         "beam_length": 8, "hook_depth": 1, "hook_height": 1.5, "hook_overhang": 0.5, "clearance": 0.3}
    assert p["hook_height"] * math.tan(math.radians(shell["draft_angle"])) > p["beam_thickness"]
    scope = [origin(feature(project, "shell")), origin(feature(project, "lid")), origin(snap)]
    clip, window = _snap_fit_geometry(p, shell, lid, "snap", scope)
    assert clip.isValid() and len(clip.Solids()) == 1
    assert window.isValid() and len(window.Solids()) == 1
    shape = direct_lid(project, [{"feature_id": "snap", "source_origin": scope, "clip": clip}])
    assert shape.isValid() and len(shape.Solids()) == 1


def test_lid_rounding_disappears_and_actual_split_or_merge_is_ambiguous():
    project = lid_project()
    project["features"] = project["features"][:2]
    first = direct_lid(project)
    scope = lid_scope(project)
    corner = key(scope, "FrontRight")
    assert source_face(first, corner).geomType() == "CYLINDER"
    feature(project, "shell")["parameters"].update({"length": 160, "width": 110, "height": 45,
                                                    "corner_radius": 5, "draft_angle": 2})
    resized = direct_lid(project)
    assert source_face(resized, corner).geomType() == "CONE"
    assert source_face(resized, key(scope, "Top")).Center().z == pytest.approx(47.2)
    feature(project, "shell")["parameters"].update({"corner_radius": 0, "draft_angle": 0})
    square = direct_lid(project)
    assert topology.resolve(square, "face", corner)[0] == "missing"
    top_key = key(scope, "Top")
    cutter = cq.Solid.makeBox(2, 112, 4, cq.Vector(79, -1, 44.2))
    split = topology.boolean(square, cutter, "cut", "lid-split")
    assert len(split.Solids()) == 2
    assert topology.resolve(split, "face", top_key)[0] == "ambiguous"
    extension = topology.translated(topology.box(10, 110, 2, "extension"), (160, 0, 45.2))
    merged = topology.boolean(square, extension, "fuse", "lid-merge")
    assert merged.isValid() and len(merged.Solids()) == 1
    assert merged.Volume() == pytest.approx(square.Volume() + extension.Volume())
    assert topology.resolve(merged, "face", top_key)[0] == "ambiguous"


def test_lid_cache_updates_one_bore_and_recreation_invalidates_only_its_authors(tmp_path):
    project = lid_project()

    def build(label):
        result = build_geometry(project, tmp_path / label)
        assert result["status"] == "success", result["diagnostics"]
        step = cq.importers.importStep(str(tmp_path / label / "model.step")).val()
        assert step.isValid() and len(step.Solids()) == 2
        assert step.Volume() == pytest.approx(result["exact"]["volume_mm3"], rel=1e-7)
        lid = max(step.Solids(), key=lambda item: item.Center().z)
        part = next(item for item in result["parts"] if item["part_id"] == "lid")
        assert lid.Volume() == pytest.approx(part["volume_mm3"], rel=1e-7)
        return result, part, lid

    def reference(part, source):
        refs = [item for item in part["topology_refs"] if item["kind"] == "face" and source in item["source_keys"]]
        assert len(refs) == 1 and refs[0]["source_status"] == "unique"
        return refs[0]

    def material_at(lid, x, y):
        return lid.intersect(cq.Solid.makeCylinder(0.5, 1, cq.Vector(x, y, 40.7))).Volume()

    top_key = key(lid_scope(project), "Top")
    boss1, boss2 = feature(project, "boss-1"), feature(project, "boss-2")
    bore1 = key([lid_scope(project), "bore", origin(boss1)], "Side")
    bore2 = key([lid_scope(project), "bore", origin(boss2)], "Side")
    pin1 = key([lid_scope(project), "pin", origin(feature(project, "locator-front"))], "Side")
    pin2 = key([lid_scope(project), "pin", origin(feature(project, "locator-back"))], "Side")
    first, part, old_step = build("first")
    pin_probe = cq.Solid.makeCylinder(0.2, 0.5, cq.Vector(50, 1, 37))
    assert "lid" in first["recomputed_feature_ids"]
    assert reference(part, bore1)["point_mm"][:2] == pytest.approx([10, 10])
    assert reference(part, bore2)["point_mm"][:2] == pytest.approx([140, 10])
    assert material_at(old_step, 10, 10) < 1e-7
    assert material_at(old_step, 20, 10) == pytest.approx(math.pi * 0.25)
    assert old_step.intersect(pin_probe).Volume() == pytest.approx(pin_probe.Volume(), rel=1e-7)
    warm, warm_part, _ = build("warm")
    assert "lid" not in warm["recomputed_feature_ids"]
    assert reference(warm_part, bore1)["reference_id"] == reference(part, bore1)["reference_id"]

    boss1["parameters"]["x"] = 20
    project["current_version"] += 1
    moved, moved_part, moved_step = build("moved")
    assert "lid" in moved["recomputed_feature_ids"]
    assert reference(moved_part, bore1)["point_mm"][:2] == pytest.approx([20, 10])
    assert reference(moved_part, bore1)["fingerprint"] != reference(part, bore1)["fingerprint"]
    assert material_at(moved_step, 10, 10) == pytest.approx(math.pi * 0.25)
    assert material_at(moved_step, 20, 10) < 1e-7
    assert material_at(moved_step, 140, 10) < 1e-7
    assert reference(moved_part, top_key)["point_mm"][2] == pytest.approx(42.2)
    assert reference(moved_part, bore2)["fingerprint"] == reference(part, bore2)["fingerprint"]

    boss1["created_at"] = "2026-11-03T04:00:00Z"
    project["current_version"] += 1
    recreated, recreated_part, recreated_step = build("recreated-boss")
    assert "lid" in recreated["recomputed_feature_ids"]
    assert not any(bore1 in item["source_keys"] for item in recreated_part["topology_refs"])
    new_bore1 = key([lid_scope(project), "bore", origin(boss1)], "Side")
    assert reference(recreated_part, new_bore1)["point_mm"][:2] == pytest.approx([20, 10])
    assert material_at(recreated_step, 20, 10) < 1e-7
    assert recreated_step.Volume() == pytest.approx(moved_step.Volume(), rel=1e-8)
    for source in (top_key, bore2, pin1, pin2):
        assert reference(recreated_part, source)["fingerprint"] == reference(moved_part, source)["fingerprint"]

    feature(project, "locator-front")["created_at"] = "2026-11-03T04:00:00Z"
    project["current_version"] += 1
    repinned, repinned_part, repinned_step = build("recreated-pin")
    assert "lid" in repinned["recomputed_feature_ids"]
    assert not any(pin1 in item["source_keys"] for item in repinned_part["topology_refs"])
    new_pin1 = key([lid_scope(project), "pin", origin(feature(project, "locator-front"))], "Side")
    assert reference(repinned_part, new_pin1)["point_mm"][0] == pytest.approx(50)
    assert repinned_step.Volume() == pytest.approx(recreated_step.Volume(), rel=1e-8)
    assert repinned_step.intersect(pin_probe).Volume() == pytest.approx(pin_probe.Volume(), rel=1e-7)
    for source in (top_key, bore2, new_bore1, pin2):
        assert reference(repinned_part, source)["fingerprint"] == reference(recreated_part, source)["fingerprint"]

    feature(project, "shell")["created_at"] = "2026-11-03T04:00:00Z"
    project["current_version"] += 1
    reshelled, reshelled_part, reshelled_step = build("recreated-shell")
    assert "lid" in reshelled["recomputed_feature_ids"]
    assert not any(top_key in item["source_keys"] for item in reshelled_part["topology_refs"])
    assert reference(reshelled_part, key(lid_scope(project), "Top"))["point_mm"][2] == pytest.approx(42.2)
    assert reshelled_step.Volume() == pytest.approx(repinned_step.Volume(), rel=1e-8)
    assert material_at(reshelled_step, 20, 10) < 1e-7
