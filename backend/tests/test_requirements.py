import asyncio
from collections import Counter
import hashlib
import math
import struct
import time

from fastapi.testclient import TestClient
import pytest
import cadquery as cq
import ezdxf
from pydantic import ValidationError

from app.cad import _fdm_print_shape, _fdm_unsupported_triangles, build_geometry
from app.artifact_files import snapshot_files
from app.domain import Project, analyze_design_brief
from app.main import create_app
from app.service import DesignService
from app.store import DesignError, Store
from auth_helpers import login
from scripts import project_backup
from test_cad import _boolean_project
from test_domain_service import fake_geometry


def run(awaitable):
    return asyncio.run(awaitable)


def _closed_binary_stl_bounds(path):
    data = path.read_bytes()
    count = struct.unpack_from("<I", data, 80)[0]
    assert len(data) == 84 + count * 50 and count > 0
    edges, vertices = Counter(), []
    for index in range(count):
        values = struct.unpack_from("<12fH", data, 84 + index * 50)
        triangle = [tuple(round(value, 5) for value in values[offset:offset + 3]) for offset in (3, 6, 9)]
        vertices.extend(triangle)
        for start, end in zip(triangle, (triangle[1], triangle[2], triangle[0])):
            edges[tuple(sorted((start, end)))] += 1
    assert all(uses == 2 for uses in edges.values())
    return [min(point[axis] for point in vertices) for axis in range(3)], [max(point[axis] for point in vertices) for axis in range(3)]


def test_brief_extracts_only_explicit_facts_and_keeps_material_tokens_intact():
    brief = analyze_design_brief("PC/ABS 支架用于固定传感器，外形 120 × 80 × 40 mm，CNC", "blank")
    assert [(item.category, item.value) for item in brief.extracted_requirements] == [
        ("dimensions", "120 × 80 × 40 mm"),
        ("process", "CNC"),
        ("material", "PC/ABS"),
        ("function", "PC/ABS 支架用于固定传感器，外形 120 × 80 × 40 mm，CNC"),
    ]
    assert brief.clarification_questions == []
    assert brief.assumptions == []


def test_blank_project_questions_answers_and_first_solid_are_versioned(tmp_path):
    def one_solid(project, directory):
        geometry = fake_geometry(project, directory)
        geometry["exact"]["solid_count"] = sum(part.get("solid_count", 1) for part in geometry["parts"] if part["kind"] != "envelope")
        return geometry

    service = DesignService(Store(tmp_path), build=one_solid)
    project = run(service.create("测试空白项目", template_id="blank", request_text="制作固定支架并保护传感器"))
    assert project.geometry is None
    assert project.checks == []
    assert project.spec.material.density_g_cm3 is None
    assert len(project.design_brief.clarification_questions) == 3

    process_question = next(q for q in project.design_brief.clarification_questions if "制造工艺" in q)
    project, _ = run(service.tool(project.id, "update_design_brief", 1, {"answers": {process_question: "CNC"}}))
    assert project.current_version == 2 and project.geometry is None
    assert process_question not in project.design_brief.clarification_questions
    assert process_question not in project.spec.unknowns

    material_question = next(q for q in project.design_brief.clarification_questions if "材料牌号" in q)
    project, _ = run(service.tool(project.id, "update_design_brief", 2, {"answers": {material_question: "6061-T6"}}))
    assert project.current_version == 3 and project.geometry is None
    assert [item.value for item in project.design_brief.extracted_requirements if item.category == "clarification"] == [
        f"{process_question} 答复：CNC", f"{material_question} 答复：6061-T6",
    ]
    assert len(project.design_brief.clarification_questions) == 1
    assert project.spec.unknowns == project.design_brief.clarification_questions

    project, _ = run(service.tool(project.id, "create_feature", 3, {"feature": {
        "name": "支架主体", "type": "shell",
        "parameters": {"length": 120, "width": 80, "height": 40, "wall_thickness": 2,
                       "floor_thickness": 2, "corner_radius": 4},
        "depends_on": [],
    }}))
    assert project.current_version == 4
    assert project.geometry["design_version"] == 4
    assert project.geometry["exact"]["valid"] is True


def test_ai_cannot_confirm_template_assumption(tmp_path):
    service = DesignService(Store(tmp_path), build=fake_geometry)
    project = run(service.create())
    assumption = project.design_brief.assumptions[0]
    try:
        run(service.tool(project.id, "update_design_brief", 1,
                         {"confirmed_assumptions": [assumption]}, actor="ai"))
    except DesignError as exc:
        assert exc.code == "confirmation_required"
    else:
        raise AssertionError("AI must not confirm a template assumption")
    assert service.store.load(project.id).current_version == 1


def test_capability_read_lists_only_current_tools_and_features(tmp_path):
    service = DesignService(Store(tmp_path), build=fake_geometry)
    project = run(service.create())
    _, capabilities = run(service.tool(project.id, "get_capabilities", 1, {}))
    assert "shell" in capabilities["features"]
    assert "wall_thickness" in capabilities["features"]["shell"]["properties"]
    assert "apply_design_changes" in capabilities["tools"]
    assert "get_capabilities" in capabilities["tools"]
    assert "delete_feature" not in capabilities["tools"]


def test_blank_project_backup_restores_without_cad_exports(tmp_path):
    store = Store(tmp_path / "source")
    service = DesignService(store, build=fake_geometry)
    project = run(service.create(template_id="blank", request_text="固定一个传感器"))
    saved = project_backup.backup_project(store.directory, tmp_path / "backup")
    restored = Store(project_backup.restore_project(saved, tmp_path / "restored"))
    assert restored.load(project.id).model_dump() == project.model_dump()
    assert list(restored.artifact_dir(project.id, 1).iterdir()) == []


@pytest.mark.integration
def test_blank_project_first_shell_produces_real_step_geometry(tmp_path):
    service = DesignService(Store(tmp_path), build=build_geometry)
    blank = run(service.create(template_id="blank"))
    project, _ = run(service.tool(blank.id, "create_feature", 1, {"feature": {
        "name": "外壳主体", "type": "shell",
        "parameters": {"length": 120, "width": 80, "height": 40, "wall_thickness": 2,
                       "floor_thickness": 2, "corner_radius": 4},
        "depends_on": [],
    }}))
    step = service.store.artifact_dir(project.id, 2) / "model.step"
    shape = cq.importers.importStep(str(step)).val()
    assert project.geometry["exact"]["valid"] is True
    assert shape.isValid()
    assert len(shape.Solids()) == project.geometry["exact"]["solid_count"]
    assert shape.Volume() == pytest.approx(project.geometry["exact"]["volume_mm3"], rel=1e-7)


@pytest.mark.integration
def test_blank_project_can_create_a_freeform_part_and_compose_sketch_features(tmp_path):
    service = DesignService(Store(tmp_path), build=build_geometry)

    def circle(sketch_id, plane, origin, radius):
        return {"sketch_id": sketch_id, "name": sketch_id, "plane": plane, "origin": origin,
                "entities": [{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": radius}],
                "constraints": []}

    def apply(project, key, changes):
        updated, _ = run(service.tool(project.id, "apply_design_changes", project.current_version, {
            "idempotency_key": key, "changes": changes,
        }))
        return updated

    def profile_change(sketch, feature_id, name, kind, length, depends_on, reverse=False):
        return [
            {"tool": "create_sketch", "arguments": {"sketch": sketch}},
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": feature_id, "name": name, "type": kind,
                "parameters": {"sketch_id": sketch["sketch_id"], "length": length, "reverse": reverse},
                "depends_on": depends_on,
            }}},
        ]

    try:
        project = run(service.create(template_id="blank", request_text="参数化管件"))
        project = apply(project, "freeform-root", profile_change(
            circle("trunk-profile", "YZ", [-30, 0, 0], 8), "trunk", "主管外形", "extrude", 60, []))
        assert project.geometry["exact"]["valid"] is True
        assert project.geometry["exact"]["solid_count"] == 1
        definition = next(item for item in project.part_definitions if item.source_part_id == "trunk")
        assert project.instances[0].definition_id == definition.definition_id
        trunk_volume = project.geometry["exact"]["volume_mm3"]

        project = apply(project, "freeform-branch", profile_change(
            circle("branch-profile", "XZ", [0, 0, 0], 8), "branch", "支管外形", "extrude", 30,
            ["trunk"], reverse=True))
        assert project.geometry["exact"]["valid"] is True
        assert project.geometry["exact"]["solid_count"] == 1
        branch_volume = project.geometry["exact"]["volume_mm3"]
        assert branch_volume > trunk_volume

        project = apply(project, "freeform-main-bore", profile_change(
            circle("main-bore-profile", "YZ", [-30, 0, 0], 6), "main-bore", "主管流道", "cut", 60,
            ["trunk"]))
        project = apply(project, "freeform-branch-bore", profile_change(
            circle("branch-bore-profile", "XZ", [0, 0, 0], 6), "branch-bore", "支管流道", "cut", 30,
            ["trunk"], reverse=True))
        step = service.store.artifact_dir(project.id, project.current_version) / "model.step"
        shape = cq.importers.importStep(str(step)).val()
        assert project.geometry["exact"]["valid"] is True
        assert project.geometry["exact"]["solid_count"] == 1
        assert shape.isValid() and len(shape.Solids()) == 1
        assert shape.Volume() == pytest.approx(project.geometry["exact"]["volume_mm3"], rel=1e-7)
        assert project.geometry["exact"]["volume_mm3"] < branch_volume
        definition = next(item for item in project.part_definitions if item.source_part_id == "trunk")
        assert {"trunk", "branch", "main-bore", "branch-bore"}.issubset(set(definition.source_feature_ids))
    finally:
        run(service.close())


@pytest.mark.integration
def test_project_keeps_multiple_parametric_bodies_owned_recomputable_and_exported_separately(tmp_path):
    service = DesignService(Store(tmp_path), build=build_geometry)

    def circle(sketch_id, origin, radius):
        return {"sketch_id": sketch_id, "name": sketch_id, "plane": "XY", "origin": origin,
                "entities": [{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": radius}],
                "constraints": []}

    project = run(service.create(template_id="blank", request_text="包含多个独立参数化零件"))
    changes = [{"tool": "create_feature", "arguments": {"feature": {
        "feature_id": "shell-main", "name": "外壳", "type": "shell",
        "parameters": {"length": 30, "width": 30, "height": 20, "wall_thickness": 2,
                       "floor_thickness": 2, "corner_radius": 3, "draft_angle": 0},
        "depends_on": [],
    }}}]
    profiles = [
        ("part-a", "孔板 A", "profile-a", "hole-a", 50, 8, 2, 12),
        ("part-b", "孔板 B", "profile-b", "hole-b", 85, 6, 1.5, 10),
    ]
    for root_id, name, sketch_id, cut_id, x, radius, hole_radius, length in profiles:
        changes.append({"tool": "create_sketch", "arguments": {"sketch": circle(sketch_id, [x, 0, 0], radius)}})
        changes.append({"tool": "create_feature", "arguments": {"feature": {
            "feature_id": root_id, "name": name, "type": "extrude",
            "parameters": {"sketch_id": sketch_id, "length": length, "reverse": False}, "depends_on": [],
        }}})
        hole_sketch_id = f"{sketch_id}-hole"
        changes.append({"tool": "create_sketch", "arguments": {"sketch": circle(hole_sketch_id, [x, 0, 0], hole_radius)}})
        changes.append({"tool": "create_feature", "arguments": {"feature": {
            "feature_id": cut_id, "name": f"{name}通孔", "type": "cut",
            "parameters": {"sketch_id": hole_sketch_id, "length": length, "reverse": False},
            "depends_on": [root_id],
        }}})

    try:
        project, _ = run(service.tool(project.id, "apply_design_changes", 1, {
            "idempotency_key": "multiple-native-bodies",
            "changes": changes,
        }))
        assert project.geometry["design_version"] == project.current_version == 2
        assert project.geometry["exact"]["valid"] is True
        assert project.geometry["exact"]["solid_count"] == 3
        definitions = {item.source_part_id: item for item in project.part_definitions if item.source_part_id}
        assert {"shell-main", "part-a", "part-b"} <= set(definitions)
        assert definitions["part-a"].source_feature_ids == ["part-a", "hole-a"]
        assert definitions["part-b"].source_feature_ids == ["part-b", "hole-b"]
        assert {"shell-main", "part-a", "part-b"} <= {item.instance_id for item in project.instances}

        invalid = project.model_dump(mode="json")
        invalid["features"].append({
            "feature_id": "cross-body-cut", "name": "跨零件切除", "type": "cut",
            "parameters": {"sketch_id": "profile-a-hole", "length": 1, "reverse": False},
            "depends_on": ["part-a", "part-b"],
        })
        with pytest.raises(ValidationError, match="different part bodies"):
            type(project).model_validate(invalid)
        invalid_geometry = build_geometry(invalid, tmp_path / "cross-body")
        assert invalid_geometry["status"] == "geometry_failure"
        assert "multiple freeform roots" in invalid_geometry["diagnostics"][0]

        project, _ = run(service.tool(project.id, "create_part_instance", project.current_version, {
            "instance_id": "part-b-copy", "definition_id": definitions["part-b"].definition_id,
            "name": "孔板 B 副本", "pose": {"translation_mm": [40, 0, 0], "rotation_xyzw": [0, 0, 0, 1]},
        }))
        assert project.geometry["exact"]["solid_count"] == 4
        parts = {part["part_id"]: part for part in project.geometry["parts"]}
        assert {"shell-main", "part-a", "part-b", "part-b-copy"} <= set(parts)
        assert {"part-b", "hole-b"} <= set(parts["part-b-copy"]["feature_ids"])
        step_path = service.store.artifact_dir(project.id, project.current_version) / "model.step"
        step = cq.importers.importStep(str(step_path)).val()
        assert step.isValid() and len(step.Solids()) == 4
        assert step.Volume() == pytest.approx(project.geometry["exact"]["volume_mm3"], rel=1e-7)

        project, _ = run(service.tool(project.id, "update_feature_parameters", project.current_version, {
            "feature_id": "part-a", "parameters": {"length": 14},
        }))
        recomputed = set(project.geometry["recomputed_feature_ids"])
        assert {"part-a", "hole-a"} <= recomputed
        assert not recomputed.intersection({"part-b", "hole-b"})
        assert project.geometry["exact"]["solid_count"] == 4
        assert project.current_version == project.geometry["design_version"]
        step = cq.importers.importStep(str(service.store.artifact_dir(project.id, project.current_version) / "model.step")).val()
        assert step.isValid() and len(step.Solids()) == 4
    finally:
        run(service.close())


@pytest.mark.integration
@pytest.mark.parametrize("kind", ["revolve", "sweep", "loft"])
def test_blank_project_can_use_each_other_sketch_solid_as_its_root(tmp_path, kind):
    service = DesignService(Store(tmp_path), build=build_geometry)
    circle = lambda sketch_id, plane, origin, radius: {
        "sketch_id": sketch_id, "name": sketch_id, "plane": plane, "origin": origin,
        "entities": [{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": radius}],
        "constraints": [],
    }
    if kind == "revolve":
        sketches = [circle("profile", "XY", [0, 0, 0], 2)]
        parameters = {"sketch_id": "profile", "angle_degrees": 360, "axis": "y", "axis_position": 10}
    elif kind == "sweep":
        sketches = [
            circle("profile", "XZ", [0, 0, 0], 3),
            {"sketch_id": "path", "name": "path", "plane": "XY", "origin": [0, 0, 0],
             "entities": [{"entity_id": "line", "type": "line", "start": [0, 0], "end": [0, 20]}],
             "constraints": []},
        ]
        parameters = {"profile_sketch_id": "profile", "path_sketch_id": "path"}
    else:
        sketches = [circle("section-a", "XY", [0, 0, 0], 5), circle("section-b", "XY", [0, 0, 20], 3)]
        parameters = {"section_sketch_ids": ["section-a", "section-b"], "ruled": False}
    changes = [{"tool": "create_sketch", "arguments": {"sketch": sketch}} for sketch in sketches]
    changes.append({"tool": "create_feature", "arguments": {"feature": {
        "feature_id": "root", "name": "独立根实体", "type": kind, "parameters": parameters, "depends_on": [],
    }}})
    try:
        project = run(service.create(template_id="blank", request_text="通用参数化零件"))
        project, _ = run(service.tool(project.id, "apply_design_changes", 1, {
            "idempotency_key": f"freeform-{kind}",
            "changes": changes,
        }))
        shape = cq.importers.importStep(str(service.store.artifact_dir(project.id, 2) / "model.step")).val()
        assert project.geometry["exact"]["valid"] is True
        assert project.geometry["exact"]["solid_count"] == 1
        assert shape.isValid() and len(shape.Solids()) == 1
        assert project.part_definitions[0].source_part_id == "root"
    finally:
        run(service.close())


@pytest.mark.integration
def test_explicit_ai_component_removal_rebuilds_valid_step(tmp_path):
    service = DesignService(Store(tmp_path), build=build_geometry)
    try:
        project = run(service.create())
        project, _ = run(service.tool(project.id, "apply_design_changes", 1, {
            "idempotency_key": "explicit-battery-removal",
            "changes": [{"tool": "delete_feature",
                         "arguments": {"feature_id": "battery", "confirm": True}}],
        }, actor="ai", ai_authorized_component_deletions={"battery"}))
        assert project.current_version == 2
        assert project.geometry["design_version"] == 2 and project.geometry["exact"]["valid"]
        assert "battery" not in {part["part_id"] for part in project.geometry["parts"]}
        assert "battery" not in {part.definition_id for part in project.part_definitions}
        step = cq.importers.importStep(str(service.store.artifact_dir(project.id, 2) / "model.step")).val()
        assert step.isValid()
        assert len(step.Solids()) == project.geometry["exact"]["solid_count"]
    finally:
        asyncio.run(service.close())


@pytest.mark.integration
def test_blank_cnc_stock_pocket_and_counterbore_produce_real_step(tmp_path):
    service = DesignService(Store(tmp_path), build=build_geometry)
    project = run(service.create(template_id="blank"))
    project, _ = run(service.tool(project.id, "update_design_spec", project.current_version,
                                  {"patch": {"process": "cnc", "material": {"name": "6061-T6"}}}))
    project, _ = run(service.tool(project.id, "create_feature", project.current_version, {"feature": {
        "feature_id": "stock", "name": "100×60×20 毛坯", "type": "stock",
        "parameters": {"length": 100, "width": 60, "height": 20}, "depends_on": [],
    }}))
    assert len(project.geometry["part_cnc_exports"]) == 1
    stock_export = project.geometry["part_cnc_exports"][0]
    assert stock_export["design_version"] == project.current_version
    assert stock_export["definition_id"] == stock_export["instance_id"] == "stock"
    stock_step = service.store.artifact_dir(project.id, project.current_version) / stock_export["file_name"]
    stock_shape = cq.importers.importStep(str(stock_step)).val()
    assert stock_shape.isValid() and len(stock_shape.Solids()) == 1
    assert stock_shape.Volume() == pytest.approx(100 * 60 * 20, rel=1e-8)
    project, _ = run(service.tool(project.id, "create_feature", project.current_version, {"feature": {
        "feature_id": "pocket", "name": "圆角腔槽", "type": "pocket",
        "parameters": {"x": 20, "y": 15, "length": 40, "width": 30, "depth": 5,
                       "corner_radius": 3, "tool_diameter": 6, "tool_length": 20,
                       "min_wall_thickness": 2}, "depends_on": ["stock"],
    }}))
    project, _ = run(service.tool(project.id, "create_feature", project.current_version, {"feature": {
        "feature_id": "pocket-step", "name": "深台阶", "type": "pocket",
        "parameters": {"x": 30, "y": 25, "length": 20, "width": 10, "depth": 10,
                       "corner_radius": 3, "tool_diameter": 6, "tool_length": 20,
                       "min_wall_thickness": 2}, "depends_on": ["stock"],
    }}))
    project, _ = run(service.tool(project.id, "create_feature", project.current_version, {"feature": {
        "feature_id": "counterbore", "name": "通孔沉孔", "type": "counterbore",
        "parameters": {"x": 80, "y": 20, "hole_diameter": 6, "depth": 20, "tool_length": 20,
                       "counterbore_diameter": 10, "counterbore_depth": 3, "min_edge_distance": 2},
        "depends_on": ["stock"],
    }}))
    project, _ = run(service.tool(project.id, "create_feature", project.current_version, {"feature": {
        "feature_id": "blind-hole", "name": "盲孔", "type": "counterbore",
        "parameters": {"x": 75, "y": 40, "hole_diameter": 5, "depth": 10, "tool_length": 20,
                       "counterbore_diameter": 0, "counterbore_depth": 0, "min_edge_distance": 2},
        "depends_on": ["stock"],
    }}))

    assert project.spec.process == project.rule_set.process == "cnc"
    assert project.geometry["exact"]["valid"] and project.geometry["exact"]["solid_count"] == 1
    assert {item.definition_id for item in project.part_definitions} == {"stock"}
    assert {item.instance_id for item in project.instances} == {"stock"}
    assert project.geometry["parts"][0]["part_id"] == project.instances[0].instance_id
    checks = {check["rule_id"]: check for check in project.checks}
    assert checks["cnc.pocket_wall"]["status"] == "pass"
    assert checks["cnc.pocket_tool_reach"]["status"] == "pass"
    assert checks["cnc.pocket_internal_corner"]["status"] == "pass"
    assert checks["cnc.hole_reach"]["status"] == "pass"
    assert checks["cnc.hole_edge_distance"]["status"] == "pass"
    assert checks["cnc.process_limits"]["status"] == "not_checked"
    step = service.store.artifact_dir(project.id, project.current_version) / "model.step"
    shape = cq.importers.importStep(str(step)).val()
    assert shape.isValid() and len(shape.Solids()) == 1
    assert shape.Volume() == pytest.approx(project.geometry["exact"]["volume_mm3"], rel=1e-7)
    assert shape.Volume() < 100 * 60 * 20

    project, _ = run(service.tool(project.id, "update_feature_parameters", project.current_version, {
        "feature_id": "pocket", "parameters": {"tool_diameter": 8, "tool_length": 4, "min_wall_thickness": 22},
    }))
    checks = {check["rule_id"]: check for check in project.checks}
    assert project.geometry["exact"]["valid"]
    for rule_id in ("cnc.pocket_internal_corner", "cnc.pocket_tool_reach", "cnc.pocket_wall"):
        assert next(check for check in project.checks
                    if check["rule_id"] == rule_id and "pocket" in check["feature_ids"])["status"] == "fail"

    project, _ = run(service.tool(project.id, "update_feature_parameters", project.current_version, {
        "feature_id": "counterbore", "parameters": {"min_edge_distance": 30},
    }))
    assert next(check for check in project.checks
                if check["rule_id"] == "cnc.hole_edge_distance" and "counterbore" in check["feature_ids"])["status"] == "fail"


@pytest.mark.integration
def test_blank_sheet_metal_l_u_z_tray_and_cutouts_produce_real_step(tmp_path):
    service = DesignService(Store(tmp_path), build=build_geometry)
    project = run(service.create(template_id="blank"))
    project, _ = run(service.tool(project.id, "update_design_spec", project.current_version,
                                  {"patch": {"process": "sheet_metal"}}))
    project, _ = run(service.tool(project.id, "create_feature", project.current_version, {"feature": {
        "feature_id": "sheet", "name": "恒厚钣金毛坯", "type": "sheet_blank",
        "parameters": {"length": 100, "width": 60, "thickness": 2}, "depends_on": [],
    }}))
    assert {item.definition_id for item in project.part_definitions} == {"sheet"}
    assert {item.instance_id for item in project.instances} == {"sheet"}

    def add_flange(project, feature_id, side, direction="up", position=4, length=92):
        return run(service.tool(project.id, "create_feature", project.current_version, {"feature": {
            "feature_id": feature_id, "name": f"{side}法兰", "type": "flange",
            "parameters": {"side": side, "direction": direction, "position": position,
                           "length": length, "height": 15, "inside_radius": 2, "corner_relief": 4},
            "depends_on": ["sheet"],
        }}))[0]

    project = add_flange(project, "front-flange", "front")  # L
    expected_bent_volume = 100 * 60 * 2 + 92 * (2 * 15 + math.pi / 4 * (4**2 - 2**2))
    assert project.geometry["exact"]["volume_mm3"] == pytest.approx(expected_bent_volume, rel=1e-7)
    assert project.geometry["bounding_box"]["max"][2] == pytest.approx(19)
    project = add_flange(project, "back-flange", "back")   # U
    project, _ = run(service.tool(project.id, "update_feature_parameters", project.current_version, {
        "feature_id": "back-flange", "parameters": {"direction": "down"},
    }))                                                     # Z
    project = add_flange(project, "left-flange", "left", length=52)
    project = add_flange(project, "right-flange", "right", length=52)  # relieved tray
    project, _ = run(service.tool(project.id, "create_feature", project.current_version, {"feature": {
        "feature_id": "mount-hole", "name": "安装孔", "type": "sheet_cutout",
        "parameters": {"shape": "hole", "x": 20, "y": 20, "length": 6, "width": 6,
                       "corner_radius": 0, "min_edge_distance": 4}, "depends_on": ["sheet"],
    }}))
    project, _ = run(service.tool(project.id, "create_feature", project.current_version, {"feature": {
        "feature_id": "slot", "name": "长圆槽", "type": "sheet_cutout",
        "parameters": {"shape": "slot", "x": 40, "y": 20, "length": 20, "width": 6,
                       "corner_radius": 2.5, "min_edge_distance": 4}, "depends_on": ["sheet"],
    }}))

    assert project.spec.process == project.rule_set.process == "sheet_metal"
    assert project.geometry["exact"]["valid"] and project.geometry["exact"]["solid_count"] == 1
    checks = {check["rule_id"]: check for check in project.checks}
    assert checks["sheet.flange_relief"]["status"] == "pass"
    assert checks["sheet.bend_geometry"]["status"] == "pass"
    assert checks["sheet.cutout_edge_distance"]["status"] == "pass"
    assert checks["sheet.forming_limits"]["status"] == "not_checked"
    step = service.store.artifact_dir(project.id, project.current_version) / "model.step"
    shape = cq.importers.importStep(str(step)).val()
    assert shape.isValid() and len(shape.Solids()) == 1
    assert shape.Volume() == pytest.approx(project.geometry["exact"]["volume_mm3"], rel=1e-7)
    assert shape.Volume() > 100 * 60 * 2

    project, _ = run(service.tool(project.id, "update_feature_parameters", project.current_version, {
        "feature_id": "mount-hole", "parameters": {"min_edge_distance": 18},
    }))
    assert next(check for check in project.checks
                if check["rule_id"] == "sheet.cutout_edge_distance" and "mount-hole" in check["feature_ids"])["status"] == "fail"
    version = project.current_version
    with pytest.raises(DesignError):
        run(service.tool(project.id, "update_feature_parameters", version, {
            "feature_id": "front-flange", "parameters": {"corner_relief": 3},
        }))
    assert service.store.load(project.id).current_version == version


@pytest.mark.integration
def test_sheet_metal_dxf_requires_matching_bend_source_and_binds_file_to_version(tmp_path):
    with TestClient(create_app(tmp_path / "store", build=build_geometry)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "blank"}).json()
        url = f"/api/v1/projects/{project['id']}"

        def tool(name, arguments):
            response = client.post(url + "/tools", json={
                "tool": name, "expected_version": project["current_version"], "arguments": arguments,
            })
            assert response.status_code == 200, response.text
            return response.json()["project"]

        project = tool("update_design_spec", {"patch": {
            "process": "sheet_metal", "material": {"name": "SPCC"},
        }})

        def add_feature(feature_id, feature_type, parameters, depends_on):
            nonlocal project
            project = tool("create_feature", {"feature": {
                "feature_id": feature_id, "name": feature_id, "type": feature_type,
                "parameters": parameters, "depends_on": depends_on,
            }})

        add_feature("sheet", "sheet_blank", {"length": 100, "width": 60, "thickness": 2}, [])
        add_feature("front-flange", "flange", {
            "side": "front", "direction": "up", "position": 4, "length": 92,
            "height": 15, "inside_radius": 2, "corner_relief": 4,
        }, ["sheet"])
        add_feature("back-flange", "flange", {
            "side": "back", "direction": "down", "position": 4, "length": 92,
            "height": 10, "inside_radius": 2, "corner_relief": 4,
        }, ["sheet"])
        add_feature("left-flange", "flange", {
            "side": "left", "direction": "up", "position": 4, "length": 52,
            "height": 12, "inside_radius": 2, "corner_relief": 4,
        }, ["sheet"])
        add_feature("right-flange", "flange", {
            "side": "right", "direction": "down", "position": 4, "length": 52,
            "height": 13, "inside_radius": 2, "corner_relief": 4,
        }, ["sheet"])
        add_feature("mount-hole", "sheet_cutout", {
            "shape": "hole", "x": 20, "y": 20, "length": 6, "width": 6,
            "corner_radius": 0, "min_edge_distance": 4,
        }, ["sheet"])
        add_feature("slot", "sheet_cutout", {
            "shape": "slot", "x": 40, "y": 20, "length": 20, "width": 6,
            "corner_radius": 2.5, "min_edge_distance": 4,
        }, ["sheet"])
        unverified_version = project["current_version"]
        assert project["geometry"]["flat_pattern"]["status"] == "not_checked"
        assert next(c for c in project["checks"] if c["rule_id"] == "sheet.flat_pattern")["status"] == "not_checked"
        assert client.get(url + "/export/dxf", params={"version": unverified_version}).status_code == 409
        store = client.app.state.service.store
        assert not (store.artifact_dir(project["id"], unverified_version) / "model.dxf").exists()

        source = {
            "material_grade": "SPCC", "thickness_mm": 2, "inside_radius_mm": 2, "k_factor": 0.33,
            "source_title": "Synthetic bend table fixture", "source_revision": "fixture-1",
            "source_url": "https://example.invalid/bend-table", "retrieved_on": "2026-10-20",
        }
        project = tool("update_design_spec", {"patch": {"sheet_metal_bend_data": source}})
        version = project["current_version"]
        pattern = project["geometry"]["flat_pattern"]
        expected_allowance = math.pi / 2 * (2 + 0.33 * 2)
        assert pattern["status"] == "available" and pattern["design_version"] == version
        assert snapshot_files(project)["model.dxf"] == {"size": pattern["size"], "sha256": pattern["sha256"]}
        assert len(pattern["bend_allowances"]) == 4
        assert all(bend["allowance_mm"] == pytest.approx(expected_allowance) for bend in pattern["bend_allowances"])
        assert next(c for c in project["checks"] if c["rule_id"] == "sheet.flat_pattern")["status"] == "pass"
        exported = client.get(url + "/export/dxf", params={"version": version})
        assert exported.status_code == 200
        assert exported.headers["content-type"].startswith("application/dxf")
        dxf_path = store.artifact_dir(project["id"], version) / "model.dxf"
        assert dxf_path.read_bytes() == exported.content
        backup_dir = project_backup.backup_project(store.directory, tmp_path / "backup")
        manifest = project_backup.verify_backup(backup_dir)
        assert manifest["files"][dxf_path.relative_to(store.directory).as_posix()] == {
            "size": pattern["size"], "sha256": pattern["sha256"],
        }
        document = ezdxf.readfile(dxf_path)
        assert document.header["$INSUNITS"] == 4
        assert {layer.dxf.name for layer in document.layers} >= {"CUT", "BEND_UP", "BEND_DOWN"}
        entities = list(document.modelspace())
        assert sum(entity.dxftype() == "CIRCLE" and entity.dxf.layer == "CUT" for entity in entities) == 1
        assert sum(entity.dxftype() == "LINE" and entity.dxf.layer == "BEND_UP" for entity in entities) == 2
        assert sum(entity.dxftype() == "LINE" and entity.dxf.layer == "BEND_DOWN" for entity in entities) == 2
        cut_polylines = [entity for entity in entities if entity.dxftype() == "LWPOLYLINE" and entity.dxf.layer == "CUT"]
        assert len(cut_polylines) == 2 and all(entity.closed for entity in cut_polylines)
        outer = max(cut_polylines, key=lambda entity: abs(ezdxf.math.area(list(entity.get_points("xy")))))
        expected_area = 100 * 60 + 92 * (15 + expected_allowance) + 92 * (10 + expected_allowance)
        expected_area += 52 * (12 + expected_allowance) + 52 * (13 + expected_allowance)
        assert abs(ezdxf.math.area(list(outer.get_points("xy")))) == pytest.approx(expected_area)
        assert any(abs(point[2]) > 0 for entity in cut_polylines for point in entity.get_points("xyb"))

        project = tool("create_feature", {"feature": {
            "feature_id": "overlap-flange", "name": "重叠法兰", "type": "flange",
            "parameters": {"side": "front", "direction": "up", "position": 10, "length": 20,
                           "height": 8, "inside_radius": 2, "corner_relief": 4}, "depends_on": ["sheet"],
        }})
        overlap_version = project["current_version"]
        assert project["geometry"]["flat_pattern"]["status"] == "overlap"
        assert "model.dxf" not in snapshot_files(project)
        assert next(c for c in project["checks"] if c["rule_id"] == "sheet.flat_pattern")["status"] == "fail"
        assert client.get(url + "/export/dxf", params={"version": overlap_version}).status_code == 409
        project = tool("delete_feature", {"feature_id": "overlap-flange", "confirm": True})
        assert project["geometry"]["flat_pattern"]["status"] == "available"
        previous_bytes = client.get(url + "/export/dxf", params={"version": project["current_version"]}).content
        assert client.get(url + "/export/dxf", params={"version": version}).content == exported.content
        project = tool("set_parameter_locks", {
            "feature_id": "front-flange", "parameters": ["height"], "locked": True,
        })
        assert project["geometry"]["flat_pattern"]["design_version"] == project["current_version"]
        valid_version = project["current_version"]
        assert client.get(url + "/export/dxf", params={"version": valid_version}).content == previous_bytes
        project = tool("update_design_spec", {"patch": {
            "sheet_metal_bend_data": {**source, "inside_radius_mm": 3},
        }})
        invalid_version = project["current_version"]
        assert project["geometry"]["flat_pattern"]["status"] == "invalid_data"
        assert "model.dxf" not in snapshot_files(project)
        assert next(c for c in project["checks"] if c["rule_id"] == "sheet.flat_pattern")["status"] == "fail"
        assert client.get(url + "/export/dxf", params={"version": invalid_version}).status_code == 409
        assert client.get(url + "/export/dxf", params={"version": valid_version}).content == previous_bytes
        assert client.get(url + "/export/dxf", params={"version": version}).content == exported.content


@pytest.mark.integration
def test_first_atomic_fdm_shell_has_version_bound_part_export_checks_and_bom(tmp_path):
    with TestClient(create_app(tmp_path / "store", build=build_geometry)) as client:
        login(client)
        blank = client.post("/api/v1/projects", json={"template_id": "blank"}).json()
        assert blank["geometry"] is None and blank["part_definitions"] == [] and blank["instances"] == []
        url = f"/api/v1/projects/{blank['id']}"
        body = {
            "tool": "apply_design_changes", "expected_version": 1,
            "arguments": {"idempotency_key": "first-fdm-shell", "changes": [
                {"tool": "update_design_spec", "arguments": {"patch": {
                    "process": "fdm", "material": {"name": "Bambu PLA Basic"},
                    "fdm_print": {"orientation": "z_up", "build_volume_mm": {
                        "length": 60, "width": 40, "height": 20},
                        "max_overhang_from_vertical_degrees": 45},
                }}},
                {"tool": "create_feature", "arguments": {"feature": {
                    "feature_id": "shell", "name": "打印壳体", "type": "shell", "depends_on": [],
                    "parameters": {"length": 60, "width": 40, "height": 20, "wall_thickness": 2,
                                   "floor_thickness": 2, "corner_radius": 0, "draft_angle": 0},
                }}},
            ]},
        }
        response = client.post(url + "/tools", json=body)
        assert response.status_code == 200, response.text
        project = response.json()["project"]
        assert project["current_version"] == project["geometry"]["design_version"] == 2
        assert project["geometry"]["exact"]["valid"] and project["geometry"]["exact"]["solid_count"] == 1
        assert len(project["part_definitions"]) == len(project["instances"]) == 1
        definition, instance = project["part_definitions"][0], project["instances"][0]
        assert definition["definition_id"] == instance["definition_id"] == instance["instance_id"] == "shell"
        manufacturing = definition["manufacturing"]
        assert manufacturing["process"] == "fdm"
        assert manufacturing["material"]["material_id"] == "fdm-pla"
        assert manufacturing["material"]["grade"] == "Bambu PLA Basic"
        assert manufacturing["material"]["density_g_cm3"] == 1.24
        assert len(project["geometry"]["part_fdm_exports"]) == 1
        exported = project["geometry"]["part_fdm_exports"][0]
        assert exported["design_version"] == 2
        assert exported["definition_id"] == exported["instance_id"] == "shell"
        assert exported["orientation"] == "z_up"
        store = client.app.state.service.store
        directory = store.artifact_dir(project["id"], 2)
        stl_response = client.get(url + "/parts/shell/export/fdm-stl", params={"version": 2})
        assert stl_response.status_code == 200, stl_response.text
        stl = directory / exported["file_name"]
        assert stl_response.content == stl.read_bytes()
        assert len(stl_response.content) == exported["size"]
        assert hashlib.sha256(stl_response.content).hexdigest() == exported["sha256"]
        bounds = _closed_binary_stl_bounds(stl)
        assert bounds[0] == pytest.approx(exported["build_bbox"]["min"], abs=1e-5)
        assert bounds[1] == pytest.approx(exported["build_bbox"]["max"], abs=1e-5)
        assert [high - low for low, high in zip(*bounds)] == pytest.approx([60, 40, 20], abs=1e-5)
        assert snapshot_files(project)[exported["file_name"]] == {
            "size": exported["size"], "sha256": exported["sha256"]}
        step_response = client.get(url + "/export/step", params={"version": 2})
        assert step_response.status_code == 200 and step_response.content == (directory / "model.step").read_bytes()
        shape = cq.importers.importStep(str(directory / "model.step")).val()
        expected_volume = 60 * 40 * 20 - 56 * 36 * 18
        assert shape.isValid() and len(shape.Solids()) == 1
        assert shape.Volume() == pytest.approx(expected_volume, rel=1e-8)
        assert project["geometry"]["exact"]["volume_mm3"] == pytest.approx(expected_volume, rel=1e-8)
        checks = {check["rule_id"]: check for check in project["checks"]}
        for rule_id, status in (("fdm.part_build_envelope", "pass"),
                                ("fdm.part_support_requirement", "pass"),
                                ("fdm.part_process_limits", "not_checked")):
            assert checks[rule_id]["status"] == status
            assert checks[rule_id]["design_version"] == 2 and checks[rule_id]["feature_ids"] == ["shell"]
        bom_response = client.get(url + "/bom", params={"version": 2})
        assert bom_response.status_code == 200, bom_response.text
        bom = bom_response.json()
        assert bom["design_version"] == 2 and bom["mass_complete"] and len(bom["rows"]) == 1
        row = bom["rows"][0]
        assert row["definition_id"] == "shell" and row["instance_ids"] == ["shell"] and row["quantity"] == 1
        assert row["process"] == "fdm" and row["material"] == manufacturing["material"]
        assert row["unit_volume_mm3"] == pytest.approx(shape.Volume(), rel=1e-8)
        assert row["unit_mass_g"] == pytest.approx(expected_volume * 1.24 / 1000)
        assert bom["total_mass_g"] == pytest.approx(row["unit_mass_g"])
        assert "未扣除填充和工艺孔隙" in " ".join(row["warnings"])
        versions = client.get(url + "/versions").json()
        artifacts = {path.relative_to(store.artifacts): path.read_bytes()
                     for path in store.artifacts.rglob("*") if path.is_file()}
        replay = client.post(url + "/tools", json=body)
        assert replay.status_code == 200, replay.text
        assert replay.json()["project"] == project and replay.json()["result"]["replayed"] is True
        assert client.get(url + "/versions").json() == versions
        assert {path.relative_to(store.artifacts): path.read_bytes()
                for path in store.artifacts.rglob("*") if path.is_file()} == artifacts


@pytest.mark.integration
@pytest.mark.parametrize("existing_shell", [False, True])
def test_first_fdm_shell_cad_failure_keeps_snapshot_and_all_artifacts(tmp_path, existing_shell):
    with TestClient(create_app(tmp_path / "store", build=build_geometry)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "blank"}).json()
        url = f"/api/v1/projects/{project['id']}"
        if existing_shell:
            built = client.post(url + "/tools", json={
                "tool": "apply_design_changes", "expected_version": 1,
                "arguments": {"idempotency_key": "valid-shell", "changes": [
                    {"tool": "update_design_spec", "arguments": {"patch": {
                        "process": "fdm", "material": {"name": "Bambu PLA Basic"}}}},
                    {"tool": "create_feature", "arguments": {"feature": {
                        "feature_id": "shell", "name": "有效壳体", "type": "shell", "depends_on": [],
                        "parameters": {"length": 60, "width": 40, "height": 20, "wall_thickness": 2,
                                       "floor_thickness": 2, "corner_radius": 0, "draft_angle": 0},
                    }}},
                ]},
            })
            assert built.status_code == 200, built.text
            project = built.json()["project"]
            assert len(project["geometry"]["part_fdm_exports"]) == 1
        store = client.app.state.service.store
        versions = client.get(url + "/versions").json()
        artifacts = {path.relative_to(store.artifacts): path.read_bytes()
                     for path in store.artifacts.rglob("*") if path.is_file()}
        directories = {path.relative_to(store.artifacts) for path in store.artifacts.rglob("*") if path.is_dir()}
        rejected = client.post(url + "/tools", json={
            "tool": "apply_design_changes", "expected_version": project["current_version"],
            "arguments": {"idempotency_key": "invalid-first-shell", "changes": [
                {"tool": "update_design_spec", "arguments": {"patch": {
                    "process": "fdm", "material": {"name": "Bambu PLA Basic"},
                    "fdm_print": {"orientation": "x_up"},
                }}},
                {"tool": "update_feature_parameters", "arguments": {
                    "feature_id": "shell", "parameters": {"corner_radius": 0.1, "draft_angle": 2},
                }} if existing_shell else {"tool": "create_feature", "arguments": {"feature": {
                    "feature_id": "broken-shell", "name": "耗尽圆角的壳体", "type": "shell", "depends_on": [],
                    "parameters": {"length": 60, "width": 40, "height": 20, "wall_thickness": 2,
                                   "floor_thickness": 2, "corner_radius": 0.1, "draft_angle": 2},
                }}},
            ]},
        })
        assert rejected.status_code == 422, rejected.text
        assert rejected.json()["detail"]["code"] == "geometry_failure"
        assert client.get(url).json() == project
        assert client.get(url + "/versions").json() == versions
        assert {path.relative_to(store.artifacts): path.read_bytes()
                for path in store.artifacts.rglob("*") if path.is_file()} == artifacts
        assert {path.relative_to(store.artifacts) for path in store.artifacts.rglob("*") if path.is_dir()} == directories


@pytest.mark.integration
def test_fdm_split_batch_recompute_preserves_material_pose_copies_and_datums(tmp_path):
    with TestClient(create_app(tmp_path / "store", build=build_geometry)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "blank"}).json()
        url = f"/api/v1/projects/{project['id']}"

        def apply(key, changes):
            nonlocal project
            response = client.post(url + "/tools", json={
                "tool": "apply_design_changes", "expected_version": project["current_version"],
                "arguments": {"idempotency_key": key, "changes": changes},
            })
            assert response.status_code == 200, response.text
            project = response.json()["project"]

        raw = _boolean_project("split")
        apply("fdm-split-seed", [
            {"tool": "update_design_spec", "arguments": {"patch": {
                "process": "fdm", "material": {"name": "Bambu PLA Basic"}}}},
            *[{"tool": "create_sketch", "arguments": {"sketch": sketch}} for sketch in raw["sketches"]],
            *[{"tool": "create_feature", "arguments": {"feature": feature}} for feature in raw["features"]],
        ])
        seed_version = project["current_version"]
        seed_parts = {part["part_id"] for part in project["geometry"]["parts"]}
        seed_exports = {record["instance_id"]: record for record in project["geometry"]["part_fdm_exports"]}
        assert len(seed_parts) == 2
        assert set(seed_exports) == seed_parts
        store = client.app.state.service.store
        for instance_id, record in seed_exports.items():
            assert record["design_version"] == seed_version
            assert record["definition_id"] == next(item["definition_id"] for item in project["instances"]
                                                      if item["instance_id"] == instance_id)
            artifact = store.artifact_dir(project["id"], seed_version) / record["file_name"]
            assert artifact.is_file() and artifact.stat().st_size == record["size"]
            assert hashlib.sha256(artifact.read_bytes()).hexdigest() == record["sha256"]
            _closed_binary_stl_bounds(artifact)
            downloaded = client.get(f"{url}/parts/{instance_id}/export/fdm-stl", params={"version": seed_version})
            assert downloaded.status_code == 200, downloaded.text
            assert downloaded.content == artifact.read_bytes()
        split_id = project["geometry"]["parts"][0]["part_id"]
        definition_id = next(item["definition_id"] for item in project["instances"] if item["instance_id"] == split_id)
        apply("fdm-split-configure", [
            {"tool": "update_part_manufacturing", "arguments": {"definition_id": definition_id, "material_id": "fdm-petg"}},
            {"tool": "update_part_instance_pose", "arguments": {"instance_id": split_id,
                "pose": {"translation_mm": [30, 0, 0], "rotation_xyzw": [0, 0, 1, 0]}}},
            {"tool": "create_part_instance", "arguments": {"instance_id": "split-copy", "definition_id": definition_id,
                "name": "分割件副本", "pose": {"translation_mm": [60, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}}},
            {"tool": "create_datum", "arguments": {"definition_id": definition_id,
                "datum": {"datum_id": "origin", "name": "局部原点", "kind": "point",
                          "pose": {"translation_mm": [1, 2, 3], "rotation_xyzw": [0, 0, 0, 1]}}}},
        ])
        definitions, instances = project["part_definitions"], project["instances"]
        expected_parts = {part["part_id"] for part in project["geometry"]["parts"]}
        expected_volume = project["geometry"]["exact"]["volume_mm3"]
        apply("fdm-split-recompute", [{"tool": "update_design_spec", "arguments": {"patch": {
            "material": {"name": "Bambu PLA Basic"}, "fdm_print": {"orientation": "x_up"}}}}])
        assert project["part_definitions"] == definitions and project["instances"] == instances
        assert {part["part_id"] for part in project["geometry"]["parts"]} == expected_parts
        assert len(expected_parts) == 3 and "split-copy" in expected_parts
        assert {record["instance_id"] for record in project["geometry"]["part_fdm_exports"]} == expected_parts
        assert all(record["design_version"] == project["current_version"] and record["orientation"] == "x_up"
                   for record in project["geometry"]["part_fdm_exports"])
        shape = cq.importers.importStep(str(client.app.state.service.store.artifact_dir(
            project["id"], project["current_version"]) / "model.step")).val()
        assert shape.isValid() and len(shape.Solids()) == 3
        assert shape.Volume() == pytest.approx(expected_volume, rel=1e-8)


@pytest.mark.integration
@pytest.mark.parametrize("history_change", ["suppress", "rollback"])
def test_fdm_split_history_reactivation_exports_missing_native_roots(tmp_path, history_change):
    service = DesignService(Store(tmp_path), build=build_geometry)
    raw = _boolean_project("split")
    project = Project.model_validate({"template_id": "blank", "features": raw["features"],
        "sketches": raw["sketches"], "spec": {"process": "fdm", "material": {"name": "Bambu PLA Basic"}}})
    try:
        project, _ = run(service.compute(project, [feature.feature_id for feature in project.features]))
        split_ids = {part["part_id"] for part in project.geometry["parts"]}
        project.part_definitions = [item for item in project.part_definitions if item.source_part_id in split_ids]
        definitions = {item.definition_id for item in project.part_definitions}
        project.instances = [item for item in project.instances if item.definition_id in definitions]
        project = Project.model_validate(project.model_dump())
        if history_change == "suppress":
            operation = next(feature for feature in project.features if feature.feature_id == "operation")
            operation.suppressed, operation.status = True, "suppressed"
        else:
            project.rollback_before_feature_id = "operation"
        project.current_version = 2
        project.geometry, project.checks, project.assembly = None, [], []
        project = Project.model_validate(project.model_dump())
        restored, directory = run(service.compute(project, ["target", "tool", "operation"]))
        assert {part["part_id"] for part in restored.geometry["parts"]} == {"target", "tool"}
        assert {record["instance_id"] for record in restored.geometry["part_fdm_exports"]} == {"target", "tool"}
        for record in restored.geometry["part_fdm_exports"]:
            assert record["design_version"] == 2 and record["definition_id"] == record["instance_id"]
            assert record["size"] == (directory / record["file_name"]).stat().st_size
            assert record["sha256"] == hashlib.sha256((directory / record["file_name"]).read_bytes()).hexdigest()
            _closed_binary_stl_bounds(directory / record["file_name"])
        current_definitions = {item.definition_id: item for item in restored.part_definitions}
        assert all(current_definitions[root].manufacturing.material.material_id == "fdm-pla" for root in ("target", "tool"))
        assert split_ids <= set(current_definitions)
        shape = cq.importers.importStep(str(directory / "model.step")).val()
        assert shape.isValid() and len(shape.Solids()) == 2
        assert shape.Volume() == pytest.approx(math.pi * 5**2 * 10 + 2 * 20 * 10, rel=1e-8)
    finally:
        run(service.close())


@pytest.mark.integration
def test_fdm_print_orientation_closed_stl_and_user_threshold_checks(tmp_path):
    with TestClient(create_app(tmp_path / "store", build=build_geometry)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "blank"}).json()
        url = f"/api/v1/projects/{project['id']}"

        def tool(name, arguments):
            nonlocal project
            response = client.post(url + "/tools", json={
                "tool": name, "expected_version": project["current_version"], "arguments": arguments,
            })
            assert response.status_code == 200, response.text
            project = response.json()["project"]

        tool("update_design_spec", {"patch": {
            "process": "fdm", "material": {"name": "PLA"},
            "fdm_print": {
                "orientation": "x_up", "build_volume_mm": {"length": 16, "width": 21, "height": 31},
                "minimum_wall_thickness_mm": 1.5, "minimum_feature_size_mm": 2,
                "max_overhang_from_vertical_degrees": 90,
            },
        }})
        tool("create_feature", {"feature": {
            "feature_id": "shell", "name": "打印壳体", "type": "shell",
            "parameters": {"length": 30, "width": 20, "height": 15, "wall_thickness": 2,
                           "floor_thickness": 2, "corner_radius": 1, "draft_angle": 0},
            "depends_on": [],
        }})
        tool("create_feature", {"feature": {
            "feature_id": "thin-rib", "name": "薄筋", "type": "rib",
            "parameters": {"x": 4, "y": 4, "length": 8, "thickness": 1.8, "height": 5, "axis": "x"},
            "depends_on": ["shell"],
        }})

        assert project["geometry"]["exact"]["valid"]
        assert project["geometry"]["bounding_box"]["max"][0] - project["geometry"]["bounding_box"]["min"][0] == pytest.approx(30)
        printed = project["geometry"]["fdm_print"]
        assert printed["design_version"] == project["current_version"] and printed["orientation"] == "x_up"
        assert printed["build_bbox"]["max"][2] - printed["build_bbox"]["min"][2] == pytest.approx(30)
        checks = {check["rule_id"]: check for check in project["checks"]}
        assert checks["fdm.build_envelope"]["status"] == "pass"
        assert checks["fdm.minimum_wall"]["status"] == "pass"
        assert checks["fdm.minimum_feature"]["status"] == "fail"
        assert checks["fdm.support_requirement"]["status"] == "pass"
        store = client.app.state.service.store
        stl_path = store.artifact_dir(project["id"], project["current_version"]) / "model.stl"
        bounds = _closed_binary_stl_bounds(stl_path)
        assert [b - a for a, b in zip(*bounds)] == pytest.approx([15, 20, 30], abs=0.2)
        stl_bytes = stl_path.read_bytes()
        assert client.get(url + "/export/stl", params={"version": project["current_version"]}).content == stl_bytes
        tool("set_parameter_locks", {"feature_id": "thin-rib", "parameters": ["thickness"], "locked": True})
        assert project["geometry"]["fdm_print"]["design_version"] == project["current_version"]
        assert client.get(url + "/export/stl", params={"version": project["current_version"]}).content == stl_bytes

        tool("update_design_spec", {"patch": {"fdm_print": {
            "minimum_feature_size_mm": 1,
            "build_volume_mm": {"length": 14, "width": 21, "height": 31},
        }}})
        checks = {check["rule_id"]: check for check in project["checks"]}
        assert checks["fdm.minimum_feature"]["status"] == "pass"
        assert checks["fdm.build_envelope"]["status"] == "fail"
        assert checks["fdm.process_limits"]["status"] == "not_checked"


def test_fdm_overhang_triangle_heuristic_detects_bridge_that_needs_support():
    roof = cq.Solid.makeBox(10, 10, 2, cq.Vector(0, 0, 5))
    posts = [cq.Solid.makeBox(2, 2, 5, cq.Vector(x, y, 0)) for x, y in ((0, 0), (8, 0), (0, 8), (8, 8))]
    bridge = roof.fuse(*posts).clean()
    assert bridge.isValid()
    print_shape = _fdm_print_shape(bridge, "z_up")
    assert _fdm_unsupported_triangles(print_shape, 45) > 0


@pytest.mark.integration
def test_injection_locators_groove_and_simple_snap_use_real_project_cad(tmp_path):
    service = DesignService(Store(tmp_path), build=build_geometry)
    project = run(service.create())
    assert project.geometry["exact"]["valid"]
    assert [check["status"] for check in project.checks if check["rule_id"] == "assembly.locator_fit"] == ["pass", "pass"]

    lid = next(feature for feature in project.features if feature.type == "lid")
    project, _ = run(service.tool(project.id, "update_feature_parameters", project.current_version, {
        "feature_id": lid.feature_id,
        "parameters": {"seal_groove_width": 1, "seal_groove_depth": 0.5, "seal_groove_inset": 15},
    }))
    assert next(check for check in project.checks if check["rule_id"] == "seal.groove_geometry")["status"] == "pass"

    project, _ = run(service.tool(project.id, "create_feature", project.current_version, {"feature": {
        "name": "前侧悬臂卡扣", "type": "snap_fit",
        "parameters": {"side": "front", "position": 75, "beam_width": 6, "beam_thickness": 0.8,
                       "beam_length": 8, "hook_depth": 1, "hook_height": 1.5,
                       "hook_overhang": 0.5, "clearance": 0.3},
        "depends_on": ["shell", "lid"],
    }}))
    assert project.geometry["exact"]["valid"] and project.geometry["exact"]["solid_count"] == 2
    checks = {check["rule_id"]: check for check in project.checks}
    assert checks["molding.direct_pull"]["status"] == "fail"
    assert checks["molding.side_action"]["status"] == "fail"
    assert checks["snap.geometry"]["status"] == "pass"
    assert checks["snap.retention"]["status"] == "not_checked"
    step = cq.importers.importStep(str(service.store.artifact_dir(project.id, project.current_version) / "model.step")).val()
    assert step.isValid() and len(step.Solids()) == 2


def test_agent_tasks_restore_and_extend_chat_history(tmp_path):
    with TestClient(create_app(tmp_path, build=fake_geometry)) as client:
        login(client)
        response = client.post("/api/v1/projects", json={
            "name": "持续对话", "template_id": "blank", "request_text": "固定传感器，尺寸 120 × 80 × 40 mm",
        })
        assert response.status_code == 200, response.text
        project = response.json()
        url = f"/api/v1/projects/{project['id']}"

        def send_and_wait(message):
            submitted = client.post(url + "/agent", json={"expected_version": 1, "message": message})
            assert submitted.status_code == 202, submitted.text
            task_id = submitted.json()["task_id"]
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                task = client.get(f"{url}/tasks/{task_id}").json()
                if task["status"] in ("completed", "failed"):
                    assert task["status"] == "completed", task
                    return task
                time.sleep(0.01)
            raise AssertionError("agent task did not complete")

        send_and_wait("分析项目需求")
        second = send_and_wait("继续列出待确认条件")
        messages = second["conversation"]["messages"]
        visible = [(item["role"], item["content"]) for item in messages if item.get("role") in ("user", "assistant")]
        assert ("user", "分析项目需求") in visible
        assert ("user", "继续列出待确认条件") in visible
        assert any(role == "assistant" and "待确认" in content for role, content in visible)
        assert not any(item.get("role") in ("system", "tool") for item in messages)
