"""OCCT integration regression tests; run with the pinned native CAD environment."""

from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path
import struct

import cadquery as cq
import pytest

from app import topology
from app.cad import _SHAPES, _bbox, _check_trajectory, _part, build_geometry
from app.domain import GeometryPart, Project
from app.service import DesignService


@pytest.fixture
def enclosure():
    return json.loads((Path(__file__).parent / "fixtures" / "enclosure.json").read_text())


def _trajectory_part(part_id, shape):
    return {"part_id": part_id, "kind": "manufactured", "bbox": _bbox(shape),
            "mass_properties": {"center_of_mass_mm": list(shape.Center().toTuple())}}


def _trajectory_state(part_id, shape, translation_mm=(0, 0, 0), rotation=(0, 0, 0, 1)):
    center = shape.Center().toTuple()
    return {"instance_id": part_id,
            "position_m": [(center[i] + translation_mm[i]) / 1000 for i in range(3)],
            "rotation_xyzw": list(rotation)}


def _trajectory_sample(time_s, *bodies):
    return {"time_s": time_s, "bodies": list(bodies)}


def _boolean_project(operation, *, tool_x=4.5):
    sketches = [
        {"sketch_id": "target-profile", "name": "目标圆柱截面", "plane": "XY", "origin": [0, 0, 0],
         "entities": [{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": 5}], "constraints": []},
        {"sketch_id": "tool-profile", "name": "工具截面", "plane": "XY", "origin": [0, 0, 0],
         "entities": [{"entity_id": "circle", "type": "circle", "center": [tool_x, 0], "radius": 5}], "constraints": []},
    ]
    if operation == "split":
        sketches[1] = {"sketch_id": "tool-profile", "name": "分割刀截面", "plane": "XY", "origin": [0, 0, 0],
                      "entities": [
                          {"entity_id": "bottom", "type": "line", "start": [-1, -10], "end": [1, -10]},
                          {"entity_id": "right", "type": "line", "start": [1, -10], "end": [1, 10]},
                          {"entity_id": "top", "type": "line", "start": [1, 10], "end": [-1, 10]},
                          {"entity_id": "left", "type": "line", "start": [-1, 10], "end": [-1, -10]},
                      ], "constraints": []}
    return {
        "schema_version": "1.0", "units": "mm", "current_version": 1,
        "spec": {"process": "injection_molding"}, "features": [
            {"feature_id": "target", "name": "目标体", "type": "extrude",
             "parameters": {"sketch_id": "target-profile", "length": 10, "reverse": False}, "depends_on": []},
            {"feature_id": "tool", "name": "工具体", "type": "extrude",
             "parameters": {"sketch_id": "tool-profile", "length": 10, "reverse": False}, "depends_on": []},
            {"feature_id": "operation", "name": "布尔结果", "type": "boolean",
             "parameters": {"operation": operation, "target_feature_id": "target", "tool_feature_id": "tool"},
             "depends_on": ["target", "tool"]},
        ], "sketches": sketches, "part_definitions": [], "instances": [], "step_imports": [],
    }


def test_exact_step_roundtrip_and_real_preview(enclosure, tmp_path):
    result = build_geometry(enclosure, tmp_path)
    assert result["status"] == "success", result["diagnostics"]
    assert result["design_version"] == 1
    assert result["protocol_version"] == "1"
    assert result["exact"]["valid"] and result["exact"]["solid_count"] == 2
    assert result["bounding_box"]["min"] == pytest.approx([0, 0, 0], abs=1e-5)
    assert result["bounding_box"]["max"] == pytest.approx([150, 100, 42.2], abs=1e-5)
    restored = cq.importers.importStep(str(tmp_path / "model.step")).val()
    assert restored.isValid() and len(restored.Solids()) == 2
    assert restored.Volume() == pytest.approx(result["exact"]["volume_mm3"], rel=1e-7)
    assert len(result["parts"]) == 4
    pcb = next(part for part in result["parts"] if part["part_id"] == "pcb")
    mass = pcb["mass_properties"]
    assert mass["center_of_mass_mm"] == pytest.approx([59, 43, 12])
    expected_inertia = [
        41_000 * (50**2 + 10**2) / 12,
        41_000 * (82**2 + 10**2) / 12,
        41_000 * (82**2 + 50**2) / 12,
    ]
    assert [mass["inertia_tensor_mm5"][i][i] for i in range(3)] == pytest.approx(expected_inertia)
    assert all(mass["inertia_tensor_mm5"][i][j] == pytest.approx(mass["inertia_tensor_mm5"][j][i])
               for i in range(3) for j in range(3))
    # Component envelopes must be visible in the preview and absent from manufacturing exports.
    manufactured_volume = sum(p["volume_mm3"] for p in result["parts"] if p["kind"] == "manufactured")
    assert manufactured_volume == pytest.approx(restored.Volume())
    assert sum(p["kind"] == "envelope" for p in result["parts"]) == 2
    assert result["interferences"] == []
    assert len(result["clearances"]) == 5
    assert min(pair["distance_mm"] for pair in result["clearances"]) >= 1
    for part in result["parts"]:
        vertices, triangles = part["mesh"]["vertices"], part["mesh"]["triangles"]
        assert len(vertices) > 0 and len(vertices) % 3 == 0
        assert len(triangles) > 0 and len(triangles) % 3 == 0
        assert all(math.isfinite(v) for v in vertices)
        assert all(0 <= i < len(vertices) // 3 for i in triangles)
    stl = (tmp_path / "model.stl").read_bytes()
    triangle_count = struct.unpack("<I", stl[80:84])[0]
    assert triangle_count > 0 and len(stl) == 84 + 50 * triangle_count


def test_brep_references_bind_to_revision_and_ambiguous_faces_are_not_selectable():
    box = cq.Workplane("XY").box(10, 20, 30).val()
    first = GeometryPart.model_validate(_part(box.copy(), "box", "Box", "manufactured", ["box"], 7))
    replay = GeometryPart.model_validate(_part(box.copy(), "box", "Box", "manufactured", ["box"], 7))
    next_version = GeometryPart.model_validate(_part(box.copy(), "box", "Box", "manufactured", ["box"], 8))
    first_ids = {item.reference_id for item in first.topology_refs}

    assert first_ids == {item.reference_id for item in replay.topology_refs}
    assert first_ids.isdisjoint(item.reference_id for item in next_version.topology_refs)
    assert sum(item.kind == "face" for item in first.topology_refs) == 6
    assert sum(item.kind == "edge" for item in first.topology_refs) == 12
    assert all(item.selectable for item in first.topology_refs)
    assert len(first.mesh.triangle_reference_indices) == len(first.mesh.triangles) // 3
    assert all(first.topology_refs[index].kind == "face" for index in first.mesh.triangle_reference_indices)
    assert len(first.mesh.edge_reference_indices) == len(first.mesh.edge_segments) // 6
    assert all(first.topology_refs[index].kind == "edge" for index in first.mesh.edge_reference_indices)

    duplicate = cq.Compound.makeCompound([box.copy(), box.copy()])
    ambiguous = GeometryPart.model_validate(_part(duplicate, "duplicate", "Duplicate", "manufactured",
                                                   ["duplicate"], 7))
    assert ambiguous.topology_refs and all(not item.selectable for item in ambiguous.topology_refs)


def test_static_mesh_source_is_the_selected_current_exact_manufactured_part(enclosure, tmp_path):
    result = build_geometry(enclosure, tmp_path, mesh_instance_id="shell")
    assert result["status"] == "success", result["diagnostics"]
    source = result["mesh_source"]
    assert source["design_version"] == result["design_version"] == 1
    assert source["instance_id"] == "shell" and source["file_name"] == "static-part.step"
    assert source["size"] == (tmp_path / source["file_name"]).stat().st_size
    assert source["sha256"] == hashlib.sha256((tmp_path / source["file_name"]).read_bytes()).hexdigest()
    restored = cq.importers.importStep(str(tmp_path / source["file_name"])).val()
    selected = next(part for part in result["parts"] if part["part_id"] == "shell")
    assert restored.isValid() and len(restored.Solids()) == selected["solid_count"]
    assert restored.Volume() == pytest.approx(selected["volume_mm3"], rel=1e-7)
    assert result["exact"]["valid"] and result.get("trajectory") is None


def test_material_volume_regression(enclosure, tmp_path):
    result = build_geometry(enclosure, tmp_path)
    assert result["status"] == "success", result["diagnostics"]
    # Rounded rectangles: L*W-(4-pi)*R². Bosses, rib and opening have analytic volumes.
    outer_area = 150 * 100 - (4 - math.pi) * 4**2
    inner_area = 146 * 96 - (4 - math.pi) * 2**2
    lid_hole_radius = (2.5 + 0.4) / 2
    expected = outer_area * 40 - inner_area * 38 + outer_area * 2 - 4 * math.pi * lid_hole_radius**2 * 2
    expected += 4 * math.pi * (3.5**2 - 1.5**2) * 9
    expected += 80 * 1.2 * 6 - 20 * 2 * 10
    assert result["exact"]["volume_mm3"] == pytest.approx(expected, abs=1e-5)


def test_feature_bounds_locate_primitive_feature(enclosure, tmp_path):
    result = build_geometry(enclosure, tmp_path)
    assert result["status"] == "success", result["diagnostics"]
    boss = next(item for item in result["feature_bounds"] if item["feature_id"] == "boss-1")
    part = next(item for item in result["parts"] if item["part_id"] == boss["part_id"])
    assert boss["bbox"]["min"] == pytest.approx([6.5, 6.5, 2])
    assert boss["bbox"]["max"] == pytest.approx([13.5, 13.5, 11])
    assert boss["bbox"]["max"][0] - boss["bbox"]["min"][0] < part["bbox"]["max"][0] - part["bbox"]["min"][0]


def test_feature_bounds_follow_instance_rotation_and_translation():
    from app.cad import _instance_bbox

    shape = cq.Solid.makeBox(2, 4, 6, cq.Vector(10, 20, 30))
    instance = {"pose": {"translation_mm": [100, 0, 0],
                         "rotation_xyzw": [0, 0, math.sqrt(0.5), math.sqrt(0.5)]}}
    bounds = _instance_bbox(shape, instance, (10, 20, 30))
    assert bounds["min"] == pytest.approx([106, 20, 30])
    assert bounds["max"] == pytest.approx([110, 22, 36])


@pytest.mark.parametrize("side", ["front", "back"])
def test_opening_cuts_through_a_drafted_shell_wall(enclosure, tmp_path, side):
    project = deepcopy(enclosure)
    shell, opening = project["features"][0], project["features"][9]
    shell["parameters"]["draft_angle"] = 1
    opening["parameters"].update(x=45, z=12, width=20, height=10, side=side)
    project["features"] = [shell, opening]

    result = build_geometry(project, tmp_path)
    assert result["status"] == "success", result["diagnostics"]
    step = cq.importers.importStep(str(tmp_path / "model.step")).val()
    assert step.isValid() and len(step.Solids()) == 1
    housing = step.Solids()[0]
    probe_y = -1 if side == "front" else 96
    probe = cq.Solid.makeBox(1, 4, 1, cq.Vector(50, probe_y, 16.5))
    assert housing.intersect(probe).Volume() == pytest.approx(0, abs=1e-7)


def test_incremental_recomputation_and_wall_change(enclosure, tmp_path):
    _SHAPES.clear()
    first = build_geometry(enclosure, tmp_path / "v1")
    assert first["status"] == "success", first["diagnostics"]
    assert set(first["recomputed_feature_ids"]) == {f["feature_id"] for f in enclosure["features"]}
    same = build_geometry(enclosure, tmp_path / "same")
    assert same["status"] == "success", same["diagnostics"]
    assert same["recomputed_feature_ids"] == []
    moved = deepcopy(enclosure)
    moved["current_version"] = 2
    moved["features"][2]["parameters"]["x"] += 1
    changed = build_geometry(moved, tmp_path / "v2")
    assert changed["status"] == "success", changed["diagnostics"]
    assert changed["recomputed_feature_ids"] == ["pcb"]
    assert changed["exact"]["volume_mm3"] == pytest.approx(first["exact"]["volume_mm3"])
    assert changed["design_version"] == 2
    moved["current_version"] = 3
    moved["features"][0]["parameters"]["wall_thickness"] = 2.5
    thicker = build_geometry(moved, tmp_path / "v3")
    assert thicker["status"] == "success", thicker["diagnostics"]
    assert set(thicker["recomputed_feature_ids"]) == {f["feature_id"] for f in enclosure["features"]}
    assert thicker["exact"]["volume_mm3"] > first["exact"]["volume_mm3"]


def test_drafted_shell_bosses_ribs_and_lid_holes_round_trip(enclosure, tmp_path):
    enclosure["features"][0]["parameters"]["draft_angle"] = 2
    result = build_geometry(enclosure, tmp_path)
    assert result["status"] == "success", result["diagnostics"]
    shape = cq.importers.importStep(str(tmp_path / "model.step")).val()
    assert shape.isValid() and len(shape.Solids()) == 2
    shell, lid = sorted(shape.Solids(), key=lambda solid: solid.Volume(), reverse=True)

    def section_bbox(solid, z, x, y, width, height):
        slab = cq.Solid.makeBox(width, height, 0.001, cq.Vector(x, y, z))
        return solid.intersect(slab).BoundingBox()

    assert section_bbox(shell, 5, -1, -1, 152, 102).xlen < section_bbox(shell, 30, -1, -1, 152, 102).xlen
    assert section_bbox(shell, 3, 5, 5, 10, 10).xlen > section_bbox(shell, 10, 5, 5, 10, 10).xlen
    assert section_bbox(shell, 3, 20, 79, 80, 4).ylen > section_bbox(shell, 7, 20, 79, 80, 4).ylen
    shank_check = cq.Solid.makeCylinder(1.2, 2, cq.Vector(10, 10, 40.2))
    assert lid.intersect(shank_check).Volume() <= 1e-6


def test_seal_groove_and_matched_lid_locators_round_trip(enclosure, tmp_path):
    enclosure["features"][0]["parameters"]["draft_angle"] = 2
    enclosure["features"][1]["parameters"].update({"seal_groove_width": 1, "seal_groove_depth": 0.5, "seal_groove_inset": 15})
    locators = [
        {"feature_id": "locator-front", "name": "前定位销", "type": "locator",
         "parameters": {"side": "front", "position": 50, "pin_diameter": 1, "pin_length": 3.5, "clearance": 0.2},
         "depends_on": ["shell", "lid"]},
        {"feature_id": "locator-back", "name": "后定位销", "type": "locator",
         "parameters": {"side": "back", "position": 100, "pin_diameter": 1, "pin_length": 3.5, "clearance": 0.2},
         "depends_on": ["shell", "lid"]},
    ]
    enclosure["features"].extend(locators)
    result = build_geometry(enclosure, tmp_path / "grooved")
    assert result["status"] == "success", result["diagnostics"]
    assert result["interferences"] == []
    step = cq.importers.importStep(str(tmp_path / "grooved" / "model.step")).val()
    shell, lid = sorted(step.Solids(), key=lambda solid: solid.Volume(), reverse=True)
    assert step.isValid() and len(step.Solids()) == 2
    assert {"locator-front", "locator-back"} <= set(next(p for p in result["parts"] if p["part_id"] == "lid")["feature_ids"])
    top_key = topology.source_key("template", [["shell", "shell", None], "outer"], "face", "Top")
    shell_keys = {key for ref in next(p for p in result["parts"] if p["part_id"] == "shell")["topology_refs"]
                  for key in ref["source_keys"]}
    for locator in locators:
        assert topology.source_key("generated", locator["feature_id"], "Edge", [top_key]) in shell_keys
    center_y = 1
    shell_hole = cq.Solid.makeCylinder(0.6, 3.3, cq.Vector(50, center_y, 36.7))
    assert shell.intersect(shell_hole).Volume() <= 1e-5
    pin_probe = cq.Solid.makeCylinder(0.2, 0.2, cq.Vector(50, center_y, 38))
    assert lid.intersect(pin_probe).Volume() > 0

    no_groove = deepcopy(enclosure)
    no_groove["features"][1]["parameters"].update({"seal_groove_width": 0, "seal_groove_depth": 0})
    plain = build_geometry(no_groove, tmp_path / "plain")
    assert plain["status"] == "success", plain["diagnostics"]
    outer_len, outer_width = 150 - 30, 100 - 30
    inner_len, inner_width = outer_len - 2, outer_width - 2
    expected_groove_volume = (outer_len * outer_width - inner_len * inner_width) * 0.5
    assert plain["exact"]["volume_mm3"] - result["exact"]["volume_mm3"] == pytest.approx(expected_groove_volume, abs=1e-4)


@pytest.mark.parametrize("side", ["front", "back"])
@pytest.mark.parametrize("draft", [0, 1])
def test_simple_snap_fit_has_a_real_clear_window_and_lid_hook(enclosure, tmp_path, side, draft):
    shell_parameters = enclosure["features"][0]["parameters"]
    shell_parameters["draft_angle"] = draft
    snap_id = f"snap-{side}"
    enclosure["features"].append({
        "feature_id": snap_id, "name": "悬臂卡扣", "type": "snap_fit",
        "parameters": {"side": side, "position": 75, "beam_width": 6, "beam_thickness": 0.8,
                       "beam_length": 8, "hook_depth": 1, "hook_height": 1.5,
                       "hook_overhang": 0.5, "clearance": 0.3},
        "depends_on": ["shell", "lid"],
    })
    result = build_geometry(enclosure, tmp_path / side)
    assert result["status"] == "success", result["diagnostics"]
    assert result["interferences"] == []
    step = cq.importers.importStep(str(tmp_path / side / "model.step")).val()
    shell, lid = sorted(step.Solids(), key=lambda solid: solid.Volume(), reverse=True)
    assert step.isValid() and len(step.Solids()) == 2
    lid_part = next(part for part in result["parts"] if part["part_id"] == "lid")
    assert snap_id in lid_part["feature_ids"]
    bottom_key = topology.source_key("template", [["shell", "shell", None], "outer"], "face", "Bottom")
    bottom = next(ref for ref in next(p for p in result["parts"] if p["part_id"] == "shell")["topology_refs"]
                  if bottom_key in ref["source_keys"])
    assert bottom["source_status"] == "unique"
    snap = enclosure["features"][-1]["parameters"]
    height, width = shell_parameters["height"], shell_parameters["width"]
    slope = math.tan(math.radians(draft))
    z0 = height + enclosure["features"][1]["parameters"]["gap"] - snap["beam_length"]
    probe_z = z0 + 0.2
    outer_y = (height - probe_z - 1) * slope
    inner_y = shell_parameters["wall_thickness"] + (height - probe_z) * slope
    probe_y = outer_y - 0.1 if side == "front" else width - inner_y - 0.1
    shell_probe = cq.Solid.makeBox(1, inner_y - outer_y + 0.2, 1,
                                   cq.Vector(snap["position"] - 0.5, probe_y, probe_z))
    assert shell.intersect(shell_probe).Volume() <= 1e-5
    inner_y = shell_parameters["wall_thickness"] + (height - z0 - snap["hook_height"]) * slope
    hook_y = (inner_y + snap["clearance"] + snap["hook_depth"] / 2 - 0.25 if side == "front"
              else width - inner_y - snap["clearance"] - snap["hook_depth"] / 2 - 0.25)
    hook_probe = cq.Solid.makeBox(0.5, 0.5, 0.5,
                                  cq.Vector(snap["position"] - 0.25, hook_y, z0 + 0.5))
    assert lid.intersect(hook_probe).Volume() > 0


def test_snap_fit_rejects_a_beam_that_leaves_the_shell_wall(enclosure, tmp_path):
    enclosure["features"].append({
        "feature_id": "too-long-snap", "name": "过长卡扣", "type": "snap_fit",
        "parameters": {"side": "front", "position": 75, "beam_width": 6, "beam_thickness": 0.8,
                       "beam_length": 100, "hook_depth": 1, "hook_height": 1.5,
                       "hook_overhang": 0.5, "clearance": 0.3},
        "depends_on": ["shell", "lid"],
    })
    result = build_geometry(enclosure, tmp_path)
    assert result["status"] == "geometry_failure"
    assert "invalid_snap_fit" in " ".join(result["diagnostics"])
    assert not (tmp_path / "model.step").exists()


@pytest.mark.parametrize("feature_index,key,value,reason", [
    (0, "wall_thickness", 60, "empty_cavity"),
    (0, "corner_radius", 50, "invalid_radius"),
    (0, "length", float("nan"), "finite numeric"),
    (0, "height", -1, "positive"),
    (4, "hole_diameter", 8, "invalid_boss"),
    (4, "x", 500, "invalid_boss"),
    (8, "y", 200, "invalid_rib"),
    (9, "z", 0, "invalid_opening"),
])
def test_invalid_geometry_is_diagnostic_and_does_not_export(enclosure, tmp_path, feature_index, key, value, reason):
    enclosure["features"][feature_index]["parameters"][key] = value
    result = build_geometry(enclosure, tmp_path)
    assert result["status"] == "geometry_failure"
    assert reason in " ".join(result["diagnostics"])
    assert not result["exact"]["valid"] and result["parts"] == []
    assert not (tmp_path / "model.step").exists()


def test_unsupported_feature_is_not_silently_ignored(enclosure, tmp_path):
    enclosure["features"].append({"feature_id": "unsupported", "type": "unsupported_feature", "parameters": {}, "depends_on": ["shell"]})
    result = build_geometry(enclosure, tmp_path)
    assert result["status"] == "geometry_failure"
    assert "unsupported_feature" in result["diagnostics"][0]


def test_cycle_and_missing_dependency_fail_before_export(enclosure, tmp_path):
    enclosure["features"][0]["depends_on"] = ["pcb"]
    result = build_geometry(enclosure, tmp_path)
    assert result["status"] == "geometry_failure"
    assert "cyclic_dependency" in result["diagnostics"][0]
    enclosure["features"][0]["depends_on"] = []
    enclosure["features"][2]["depends_on"] = ["missing-shell"]
    result = build_geometry(enclosure, tmp_path)
    assert result["status"] == "geometry_failure"
    assert "invalid_dependencies" in result["diagnostics"][0]


def test_failed_change_keeps_input_and_previous_export(enclosure, tmp_path):
    original = deepcopy(enclosure)
    valid = build_geometry(enclosure, tmp_path)
    assert valid["status"] == "success", valid["diagnostics"]
    exported = (tmp_path / "model.step").read_bytes()
    broken = deepcopy(enclosure)
    broken["features"][0]["parameters"]["floor_thickness"] = 50
    failure = build_geometry(broken, tmp_path)
    assert failure["status"] == "geometry_failure"
    assert enclosure == original
    assert (tmp_path / "model.step").read_bytes() == exported


@pytest.mark.parametrize("blocker", [
    {"feature_id": "blocking-rib", "type": "rib", "parameters": {"x": 8.5, "y": 8.5, "length": 3, "thickness": 3, "height": 9, "axis": "x"}},
    {"feature_id": "blocking-boss", "type": "boss", "parameters": {"x": 10, "y": 10, "height": 9, "outer_diameter": 7, "hole_diameter": 2, "screw_shank_diameter": 2.5, "screw_head_diameter": 5, "screw_length": 10, "min_engagement_length": 6}},
])
def test_filled_boss_bore_fails_without_overwriting_valid_step(enclosure, tmp_path, blocker):
    # The open shell isolates blocked boss bores from lid clearance-hole validation.
    enclosure = deepcopy(enclosure)
    enclosure["features"] = [feature for feature in enclosure["features"] if feature["type"] not in ("lid", "locator")]
    valid = build_geometry(enclosure, tmp_path)
    assert valid["status"] == "success", valid["diagnostics"]
    exported = (tmp_path / "model.step").read_bytes()
    shape = cq.importers.importStep(str(tmp_path / "model.step")).val()
    bore = cq.Solid.makeCylinder(1.5, 9, cq.Vector(10, 10, 2))
    assert shape.intersect(bore).Volume() <= 1e-6
    broken = deepcopy(enclosure)
    broken["current_version"] = 2
    broken["features"].append({**blocker, "name": "Conflicting structure", "depends_on": ["shell"]})
    # Repeating the failed request must not bypass validation through cached Boolean results.
    for _ in range(2):
        failure = build_geometry(broken, tmp_path)
        assert failure["status"] == "geometry_failure"
        assert failure["failed_feature_id"] == "boss-1"
        assert "blocked_boss_hole" in failure["diagnostics"][0]
        assert blocker["feature_id"] in failure["diagnostics"][0]
        assert not failure["exact"]["valid"] and not failure["parts"]
        assert (tmp_path / "model.step").read_bytes() == exported


def test_unit_and_schema_boundary(enclosure, tmp_path):
    enclosure["units"] = "inch"
    result = build_geometry(enclosure, tmp_path)
    assert result["status"] == "geometry_failure"
    assert "protocol_mismatch" in result["diagnostics"][0]


def test_exact_component_interference_including_rounded_wall(enclosure, tmp_path):
    enclosure["features"][3]["parameters"].update({"x": 50, "y": 30})
    result = build_geometry(enclosure, tmp_path / "component-overlap")
    assert result["status"] == "success", result["diagnostics"]
    assert any(set(p["part_ids"]) == {"pcb", "battery"} and p["volume_mm3"] > 0 for p in result["interferences"])
    enclosure["features"][2]["parameters"].update({"x": 2, "y": 2, "z": 7, "length": 2, "width": 2, "height": 2})
    result = build_geometry(enclosure, tmp_path / "corner-overlap")
    assert result["status"] == "success", result["diagnostics"]
    # Nominal wall-aligned AABBs miss this collision with the rounded inner corner.
    assert any(set(p["part_ids"]) == {"shell", "pcb"} and p["volume_mm3"] > 0 for p in result["interferences"])
    step = cq.importers.importStep(str(tmp_path / "corner-overlap" / "model.step")).val()
    assert step.Volume() == pytest.approx(result["exact"]["volume_mm3"], rel=1e-7)


def test_trajectory_refines_between_solver_samples_and_reports_initial_penetration():
    moving = cq.Solid.makeBox(1, 1, 1, cq.Vector(0, 0, 0))
    fixed = cq.Solid.makeBox(1, 1, 1, cq.Vector(2, 0, 0))
    parts = [_trajectory_part("moving", moving), _trajectory_part("fixed", fixed)]
    samples = [
        _trajectory_sample(0, _trajectory_state("moving", moving), _trajectory_state("fixed", fixed)),
        _trajectory_sample(1, _trajectory_state("moving", moving, (4, 0, 0)), _trajectory_state("fixed", fixed)),
    ]
    report = _check_trajectory(parts, [moving, fixed], samples, 3, 0.1, 0.5)
    assert report["status"] == "collision" and report["coverage_complete"]
    assert report["solver_sample_count"] == 2 and report["checked_sample_count"] == 9
    assert report["interpolated_sample_count"] == 7
    collision = report["collisions"][0]
    assert collision["first_sampled_collision_time_s"] == pytest.approx(0.375)
    assert collision["maximum_interference_volume_mm3"] == pytest.approx(1)
    assert report["initial_penetrations"] == []

    penetrated = cq.Solid.makeBox(1, 1, 1, cq.Vector(0.8, 0, 0))
    parts = [_trajectory_part("moving", moving), _trajectory_part("penetrated", penetrated)]
    bodies = (_trajectory_state("moving", moving), _trajectory_state("penetrated", penetrated))
    report = _check_trajectory(parts, [moving, penetrated], [_trajectory_sample(0, *bodies), _trajectory_sample(1, *bodies)], 3, 0.1, 1)
    assert report["status"] == "collision"
    assert report["initial_penetrations"][0]["initial_interference_volume_mm3"] == pytest.approx(0.2)
    assert report["collisions"][0]["first_sampled_collision_time_s"] == 0


def test_trajectory_uses_all_bbox_corners_and_marks_capped_sampling_inconclusive(monkeypatch):
    main = cq.Solid.makeBox(1, 1, 1, cq.Vector(0, 0, 9))
    arm = cq.Solid.makeBox(10, 0.01, 0.01, cq.Vector(0, 0, 0))
    rotating = cq.Compound.makeCompound([main, arm])
    far = cq.Solid.makeBox(1, 1, 1, cq.Vector(100, 0, 0))
    parts = [_trajectory_part("rotating", rotating), _trajectory_part("far", far)]
    center = rotating.Center().toTuple()
    true_radius = max(math.dist(center, [x, y, z])
                      for x in _bbox(rotating)["min"][0:1] + _bbox(rotating)["max"][0:1]
                      for y in (_bbox(rotating)["min"][1], _bbox(rotating)["max"][1])
                      for z in (_bbox(rotating)["min"][2], _bbox(rotating)["max"][2]))
    samples = [_trajectory_sample(0, _trajectory_state("rotating", rotating), _trajectory_state("far", far)),
               _trajectory_sample(1, _trajectory_state("rotating", rotating, rotation=(0, 1, 0, 0)), _trajectory_state("far", far))]
    report = _check_trajectory(parts, [rotating, far], samples, 4, 0, 10)
    expected_steps = math.ceil(math.pi * true_radius / 10)
    assert report["status"] == "clear" and report["coverage_complete"]
    assert report["maximum_surface_motion_mm"] == pytest.approx(math.pi * true_radius / expected_steps)

    monkeypatch.setattr("app.cad._TRAJECTORY_MAX_PAIR_CHECKS", 1)
    report = _check_trajectory(parts, [rotating, far], samples, 4, 0, 0.1)
    assert report["status"] == "inconclusive" and not report["coverage_complete"]
    assert report["checked_sample_count"] == 1 and report["pair_check_count"] == 1
    assert report["diagnostics"]


def test_export_io_failure_is_distinct_from_geometry_failure(enclosure, tmp_path):
    destination = tmp_path / "occupied"
    destination.write_text("preserve this file")
    result = build_geometry(enclosure, destination)
    assert result["status"] == "internal_error"
    assert "FileExistsError" in result["diagnostics"][0]
    assert not result["exact"]["valid"] and not result["parts"]
    assert destination.read_text() == "preserve this file"


@pytest.mark.parametrize(("operation", "expected_solids"), [
    ("fuse", 1), ("common", 1), ("cut", 1), ("split", 2),
])
def test_native_boolean_operations_are_valid_and_round_trip_step(tmp_path, operation, expected_solids):
    _SHAPES.clear()
    result = build_geometry(_boolean_project(operation), tmp_path / operation)
    assert result["status"] == "success", result["diagnostics"]
    assert result["exact"]["valid"] and result["exact"]["solid_count"] == expected_solids
    assert len(result["parts"]) == expected_solids
    assert all(part["solid_count"] == 1 for part in result["parts"])
    assert all(part["part_id"] != "tool" for part in result["parts"])
    restored = cq.importers.importStep(str(tmp_path / operation / "model.step")).val()
    assert restored.isValid() and len(restored.Solids()) == expected_solids
    assert restored.Volume() == pytest.approx(result["exact"]["volume_mm3"], rel=1e-7)


def test_boolean_consumption_syncs_definitions_and_split_creates_stable_parts(tmp_path):
    split_data = _boolean_project("split")
    split_project = Project.model_validate({"template_id": "blank", "features": split_data["features"],
                                            "sketches": split_data["sketches"]})
    split_geometry = build_geometry(split_project.model_dump(), tmp_path / "split-first")
    assert split_geometry["status"] == "success", split_geometry["diagnostics"]
    DesignService._sync_part_instances(split_project, split_geometry)
    split_project.geometry = split_geometry
    split_project = Project.model_validate(split_project.model_dump())
    split_ids = [item.source_part_id for item in split_project.part_definitions]
    assert len(split_ids) == 4 and len(set(split_ids)) == 4
    assert {"target", "tool"} <= set(split_ids)
    assert len(split_project.instances) == 4
    assert split_project.inactive_definition_ids == {"target", "tool"}

    repeated = build_geometry(split_project.model_dump(), tmp_path / "split-repeat")
    assert repeated["status"] == "success", repeated["diagnostics"]
    assert {part["part_id"] for part in repeated["parts"]} == {
        item.instance_id for item in split_project.instances if item.definition_id not in split_project.inactive_definition_ids}
    split_project.instances.pop()
    removed = build_geometry(split_project.model_dump(), tmp_path / "split-one-instance")
    assert removed["status"] == "success", removed["diagnostics"]
    assert len(removed["parts"]) == 1
    DesignService._sync_part_instances(split_project, removed)
    split_project.geometry = removed
    split_project = Project.model_validate(split_project.model_dump())
    rebuilt = build_geometry(split_project.model_dump(), tmp_path / "split-one-instance-again")
    assert rebuilt["status"] == "success", rebuilt["diagnostics"]
    assert len(rebuilt["parts"]) == 1

    fuse_data = _boolean_project("fuse")
    fuse_project = Project.model_validate({"template_id": "blank", "features": fuse_data["features"],
                                            "sketches": fuse_data["sketches"]})
    fused = build_geometry(fuse_project.model_dump(), tmp_path / "fuse-sync")
    assert fused["status"] == "success", fused["diagnostics"]
    DesignService._sync_part_instances(fuse_project, fused)
    fuse_project.geometry = fused
    fuse_project = Project.model_validate(fuse_project.model_dump())
    assert [item.source_part_id for item in fuse_project.part_definitions] == ["target", "tool"]
    assert [item.instance_id for item in fuse_project.instances] == ["target", "tool"]
    assert fuse_project.inactive_definition_ids == {"tool"}


def test_boolean_rejects_noop_cut_and_reused_tool(tmp_path):
    no_op = build_geometry(_boolean_project("cut", tool_x=50), tmp_path / "no-op")
    assert no_op["status"] == "geometry_failure"
    assert any("empty_cut" in item for item in no_op["diagnostics"])

    reused = _boolean_project("fuse")
    reused["features"].append({"feature_id": "operation-again", "name": "重复布尔", "type": "boolean",
                               "parameters": {"operation": "cut", "target_feature_id": "target", "tool_feature_id": "tool"},
                               "depends_on": ["target", "tool"]})
    with pytest.raises(ValueError, match="boolean tool body must not have dependent features"):
        Project.model_validate({"template_id": "blank", "features": reused["features"],
                                "sketches": reused["sketches"]})

    cross_body = _boolean_project("fuse")
    cross_body["features"].append({"feature_id": "unrelated", "name": "无关根体", "type": "extrude",
                                   "parameters": {"sketch_id": "unrelated-profile", "length": 3, "reverse": False},
                                   "depends_on": []})
    cross_body["sketches"].append({"sketch_id": "unrelated-profile", "name": "无关截面", "plane": "XY",
                                   "origin": [0, 0, 0], "entities": [
                                       {"entity_id": "other-circle", "type": "circle", "center": [40, 0], "radius": 2}],
                                   "constraints": []})
    cross_body["features"][2]["depends_on"].append("unrelated")
    with pytest.raises(ValueError, match="combine two independent native solid roots"):
        Project.model_validate({"template_id": "blank", "features": cross_body["features"],
                                "sketches": cross_body["sketches"]})
    invalid_worker = build_geometry(cross_body, tmp_path / "cross-body")
    assert invalid_worker["status"] == "geometry_failure"
    assert any("Boolean operands must be independent native roots" in item for item in invalid_worker["diagnostics"])


def test_boolean_rebuild_is_local_and_preserves_unrelated_native_body(tmp_path):
    _SHAPES.clear()
    project = _boolean_project("fuse")
    project["features"].append({"feature_id": "unrelated", "name": "未参与零件", "type": "extrude",
                                "parameters": {"sketch_id": "unrelated-profile", "length": 3, "reverse": False},
                                "depends_on": []})
    project["sketches"].append({"sketch_id": "unrelated-profile", "name": "未参与圆柱", "plane": "XY",
                                "origin": [0, 0, 0], "entities": [
                                    {"entity_id": "other-circle", "type": "circle", "center": [40, 0], "radius": 2}],
                                "constraints": []})
    first = build_geometry(project, tmp_path / "first")
    assert first["status"] == "success", first["diagnostics"]
    unrelated = next(item for item in first["parts"] if item["part_id"] == "unrelated")

    changed = deepcopy(project)
    changed.update(current_version=2, invalidated_feature_ids=["target", "operation"])
    changed["features"][0]["parameters"]["length"] = 12
    rebuilt = build_geometry(changed, tmp_path / "rebuilt")
    assert rebuilt["status"] == "success", rebuilt["diagnostics"]
    assert {item["part_id"] for item in rebuilt["parts"]} == {"target", "unrelated"}
    assert rebuilt["recomputed_feature_ids"] == ["target", "operation"]
    assert next(item for item in rebuilt["parts"] if item["part_id"] == "unrelated")["volume_mm3"] == pytest.approx(
        unrelated["volume_mm3"])
