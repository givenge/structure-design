"""Real STEP import, hierarchy, unit and versioned-source regressions."""

import asyncio
import csv
import io
import math
import re
from pathlib import Path
from uuid import uuid4

import cadquery as cq
import ezdxf
import matplotlib.pyplot as plt
import pytest
from fastapi.testclient import TestClient

from app.cad import GeometryFailure, _step_nodes, build_geometry
from app.drawing import (_draw_step_dimension_page, _drawing_annotation_rows, _drawing_schedules,
                         _feature_detail_pages, _font, _instance_point, _instance_transform,
                         _same_version_analysis,
                         _step_dimension_annotations)
from app.domain import MAX_STEP_IMPORT_BYTES
from app.main import create_app
from app.service import _write_step_upload
from app.store import DesignError, Store
from auth_helpers import login
from scripts import project_backup
from test_requirements import _closed_binary_stl_bounds


def _assembly_file(path: Path, *, unit="MM", names=("Top", "Subassembly", "Part A", "Part B")) -> bytes:
    subassembly = cq.Assembly(name=names[1])
    subassembly.add(cq.Workplane("XY").box(10, 20, 30).val(), name=names[2], loc=cq.Location(cq.Vector(5, 0, 0)))
    assembly = cq.Assembly(name=names[0])
    assembly.add(subassembly, name=names[1], loc=cq.Location(cq.Vector(100, 0, 0)))
    assembly.add(cq.Workplane("XY").box(2, 2, 2).val(), name=names[3], loc=cq.Location(cq.Vector(0, 50, 0)))
    assembly.export(str(path), exportType="STEP", unit=unit)
    return path.read_bytes()


def _four_process_step(path: Path) -> bytes:
    assembly = cq.Assembly(name="Four process components")
    for name, size, x in (("CNC Part", (30, 30, 10), 180),
                          ("FDM Part", (2, 2, 2), 220),
                          ("Sheet Part", (5, 5, 2), 260)):
        assembly.add(cq.Workplane("XY").box(*size).val(), name=name,
                     loc=cq.Location(cq.Vector(x, 0, 0)))
    assembly.export(str(path), exportType="STEP", unit="MM")
    return path.read_bytes()


def _upload(client, contents: bytes, filename="fixture.step", unit="MM"):
    return client.post("/api/v1/projects/imports/step", params={"filename": filename, "unit": unit},
                       content=contents, headers={"Content-Type": "application/step"})


def _tool(client, project_id, name, version, arguments):
    return client.post(f"/api/v1/projects/{project_id}/tools", json={
        "tool": name, "expected_version": version, "arguments": arguments,
    })


def test_import_preserves_step_tree_geometry_name_and_original_file(tmp_path):
    source = _assembly_file(tmp_path / "names.step", names=("总装", "传动组件", "齿轮", "轴"))
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        response = _upload(client, source, "传动.step")
        assert response.status_code == 200, response.text
        project = response.json()
        assert project["spec"]["product_category"] == "mechanical_assembly"
        assert project["spec"]["process"] == "unspecified"
        assert len(project["step_imports"]) == 1
        imported = project["step_imports"][0]
        assert imported["original_name"] == "传动.step"
        assert imported["source_units"] == ["millimetre"]
        assert imported["unit_assumed"] is False
        assert imported["source_version"] == project["current_version"] == 1

        instances = {item["name"]: item for item in project["instances"]}
        assert set(instances) == {"总装", "传动组件", "齿轮", "轴"}
        assert instances["总装"]["parent_instance_id"] is None
        assert instances["传动组件"]["parent_instance_id"] == instances["总装"]["instance_id"]
        assert instances["齿轮"]["parent_instance_id"] == instances["传动组件"]["instance_id"]
        assert instances["齿轮"]["pose"]["translation_mm"] == pytest.approx([5, 0, 0])
        assert instances["轴"]["parent_instance_id"] == instances["总装"]["instance_id"]

        parts = {item["name"]: item for item in project["geometry"]["parts"]}
        assert set(parts) == {"齿轮", "轴"}
        assert parts["齿轮"]["local_bbox"] == {
            "min": [-5, -10, -15], "max": [5, 10, 15],
        }
        assert parts["齿轮"]["bbox"]["min"] == pytest.approx([100, -10, -15])
        assert parts["齿轮"]["bbox"]["max"] == pytest.approx([110, 10, 15])
        assert project["geometry"]["exact"]["solid_count"] == 2

        store = client.app.state.service.store
        source_path = store.artifact_dir(project["id"], 1) / imported["file_name"]
        assert source_path.read_bytes() == source
        download = client.get(f"/api/v1/projects/{project['id']}/imports/{imported['import_id']}?version=1")
        assert download.status_code == 200
        assert download.content == source
        bom = client.get(f"/api/v1/projects/{project['id']}/export/bom?version=1")
        rows = list(csv.DictReader(io.StringIO(bom.content.decode("utf-8-sig"))))
        assert {row["kind"] for row in rows} == {"purchased"}
        assert {row["process"] for row in rows} == {"未指定"}
        assert {row["material"] for row in rows} == {"未指定"}

        saved = project_backup.backup_project(store.directory, tmp_path / "verified-backup")
        restored = project_backup.restore_project(saved, tmp_path / "restored-data")
        restored_store = Store(restored)
        restored_project = restored_store.load(project["id"])
        assert (restored_store.artifact_dir(project["id"], 1) / imported["file_name"]).read_bytes() == source
        assert restored_project.step_imports[0].sha256 == imported["sha256"]


@pytest.mark.integration
def test_real_mixed_process_step_assembly_keeps_per_part_snapshots_and_unchecked_rules(tmp_path):
    source = _assembly_file(tmp_path / "mixed.step")
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        uploaded = _upload(client, source, "mixed.step")
        assert uploaded.status_code == 200, uploaded.text
        project = uploaded.json()
        definitions = [item for item in project["part_definitions"] if item["source_has_geometry"]]
        assert len(definitions) == 2
        catalog = client.get("/api/v1/catalog/materials").json()
        process_materials = [next(item for item in catalog if item["process"] == process)
                             for process in ("cnc", "fdm")]
        for index, (definition, material) in enumerate(zip(definitions, process_materials), start=1):
            response = _tool(client, project["id"], "update_part_manufacturing", index, {
                "definition_id": definition["definition_id"], "material_id": material["material_id"],
            })
            assert response.status_code == 200, response.text
            project = response.json()["project"]
        assert project["current_version"] == 3
        metadata = _tool(client, project["id"], "update_design_brief", 3,
                         {"request_text": "装配中的CNC零件需要加工"})
        assert metadata.status_code == 200, metadata.text
        project = metadata.json()["project"]
        assert project["current_version"] == 4
        cnc_metadata_export = next(item for item in project["geometry"]["part_cnc_exports"]
                                   if item["definition_id"] in {
                                       definition["definition_id"] for definition in project["part_definitions"]
                                       if definition["manufacturing"] is not None
                                       and definition["manufacturing"]["process"] == "cnc"})
        assert cnc_metadata_export["design_version"] == 4
        cnc_part = next(item for item in project["part_definitions"]
                        if item["manufacturing"] is not None and item["manufacturing"]["process"] == "cnc")
        cnc_instance = next(item for item in project["instances"] if item["definition_id"] == cnc_part["definition_id"])
        before_cnc = next(item for item in project["geometry"]["parts"]
                          if item["part_id"] == cnc_instance["instance_id"])["volume_mm3"]
        machined = _tool(client, project["id"], "create_feature", 4, {"feature": {
            "feature_id": "cnc-part-pocket", "name": "CNC 零件腔槽", "type": "pocket",
            "parameters": {"x": 1, "y": 2, "length": 8, "width": 12, "depth": 3,
                           "corner_radius": 2, "tool_diameter": 4, "tool_length": 5,
                           "min_wall_thickness": 1},
            "depends_on": [], "target_definition_id": cnc_part["definition_id"],
        }})
        assert machined.status_code == 200, machined.text
        project = machined.json()["project"]
        assert project["current_version"] == 5
        after_cnc = next(item for item in project["geometry"]["parts"]
                         if item["part_id"] == cnc_instance["instance_id"])["volume_mm3"]
        assert after_cnc < before_cnc
        assigned = [item for item in project["part_definitions"] if item["source_has_geometry"]]
        assert {item["manufacturing"]["process"] for item in assigned} == {"cnc", "fdm"}
        assert {item["kind"] for item in assigned} == {"manufactured"}
        scope_checks = [item for item in project["checks"] if item["rule_id"] == "manufacturing.part_process_scope"]
        assert len(scope_checks) == 1 and {item["status"] for item in scope_checks} == {"not_checked"}
        generic_checks = {item["rule_id"]: item["status"] for item in project["checks"]}
        assert generic_checks["geometry.exact_solid"] == "pass"
        assert generic_checks["material.imported_properties"] == "not_checked"
        cnc_checks = {item["rule_id"]: item["status"] for item in project["checks"]
                      if item["rule_id"].startswith("cnc.part_")}
        assert cnc_checks["cnc.part_pocket_tool_reach"] == "pass"
        assert cnc_checks["cnc.part_pocket_internal_corner"] == "pass"
        assert cnc_checks["cnc.part_pocket_tool_fit"] == "pass"
        assert cnc_checks["cnc.part_pocket_edge_stock"] == "not_checked"
        assert cnc_checks["cnc.part_process_limits"] == "not_checked"
        reviewed = _tool(client, project["id"], "update_feature_parameters", 5, {
            "feature_id": "cnc-part-pocket", "parameters": {"tool_diameter": 10, "tool_length": 1},
        })
        assert reviewed.status_code == 200, reviewed.text
        project = reviewed.json()["project"]
        assert project["current_version"] == 6
        failed_cnc = {item["rule_id"]: item["status"] for item in project["checks"]
                      if item["rule_id"].startswith("cnc.part_")}
        assert failed_cnc["cnc.part_pocket_tool_reach"] == "fail"
        assert failed_cnc["cnc.part_pocket_internal_corner"] == "fail"
        assert failed_cnc["cnc.part_pocket_tool_fit"] == "fail"
        fdm_part = next(item for item in assigned if item["manufacturing"]["process"] == "fdm")
        fdm_instance = next(item for item in project["instances"] if item["definition_id"] == fdm_part["definition_id"])
        fdm_export = next(item for item in project["geometry"]["part_fdm_exports"]
                          if item["instance_id"] == fdm_instance["instance_id"])
        assert fdm_export["design_version"] == project["current_version"] == 6
        assert fdm_export["file_name"] == f"part-fdm-{fdm_instance['instance_id']}.stl"
        assert next(item for item in project["checks"] if item["rule_id"] == "fdm.part_process_limits" and item["feature_ids"] == [fdm_instance["instance_id"]])["status"] == "not_checked"
        part_checks = {(item["rule_id"], item["feature_ids"][0]): item["status"] for item in project["checks"]
                       if item["rule_id"].startswith("fdm.part_")}
        assert part_checks[("fdm.part_build_envelope", fdm_instance["instance_id"])] == "not_checked"
        assert part_checks[("fdm.part_support_requirement", fdm_instance["instance_id"])] == "not_checked"
        assert project["geometry"].get("fdm_print") is None

        bom = client.get(f"/api/v1/projects/{project['id']}/bom?version=6")
        assert bom.status_code == 200
        assert {row["process"] for row in bom.json()["rows"]} == {"cnc", "fdm"}
        assert bom.json()["mass_complete"]
        exported = client.get(f"/api/v1/projects/{project['id']}/export/step?version=6")
        assert exported.status_code == 200
        step = tmp_path / "mixed-readback.step"
        step.write_bytes(exported.content)
        solid = cq.importers.importStep(str(step)).val()
        assert solid.isValid() and len(solid.Solids()) == 2
        cnc_export = next(item for item in project["geometry"]["part_cnc_exports"]
                          if item["instance_id"] == cnc_instance["instance_id"])
        assert cnc_export["design_version"] == project["current_version"] == 6
        assert client.get(f"/api/v1/projects/{project['id']}/parts/{cnc_instance['instance_id']}/export/cnc-step?version=1").status_code == 409
        part_step = client.get(f"/api/v1/projects/{project['id']}/parts/{cnc_instance['instance_id']}/export/cnc-step?version=6")
        assert part_step.status_code == 200
        cnc_step = tmp_path / "part-cnc.step"
        cnc_step.write_bytes(part_step.content)
        cnc_shape = cq.importers.importStep(str(cnc_step)).val()
        cnc_part_geometry = next(item for item in project["geometry"]["parts"]
                                 if item["part_id"] == cnc_instance["instance_id"])
        assert cnc_shape.isValid() and len(cnc_shape.Solids()) == 1
        assert cnc_shape.Volume() == pytest.approx(cnc_part_geometry["volume_mm3"], rel=1e-7)
        assert client.get(f"/api/v1/projects/{project['id']}/parts/{fdm_instance['instance_id']}/export/fdm-stl?version=2").status_code == 409
        part_export = client.get(f"/api/v1/projects/{project['id']}/parts/{fdm_instance['instance_id']}/export/fdm-stl?version=6")
        assert part_export.status_code == 200
        stl = tmp_path / "part-fdm.stl"
        stl.write_bytes(part_export.content)
        bounds = _closed_binary_stl_bounds(stl)
        assert bounds[0] == pytest.approx([0, 0, 0], abs=1e-5)
        assert bounds[1] == pytest.approx([2, 2, 2], abs=1e-5)
        saved = project_backup.backup_project(client.app.state.service.store.directory, tmp_path / "mixed-backup")
        restored = Store(project_backup.restore_project(saved, tmp_path / "mixed-restored"))
        restored_project = restored.load(project["id"], 6)
        restored_export = next(item for item in restored_project.geometry["part_fdm_exports"]
                               if item["instance_id"] == fdm_instance["instance_id"])
        assert (restored.artifact_dir(project["id"], 6) / restored_export["file_name"]).read_bytes() == stl.read_bytes()
        restored_cnc = next(item for item in restored_project.geometry["part_cnc_exports"]
                            if item["instance_id"] == cnc_instance["instance_id"])
        assert (restored.artifact_dir(project["id"], 6) / restored_cnc["file_name"]).read_bytes() == part_step.content


@pytest.mark.integration
def test_step_sheet_part_uses_explicit_blank_bend_source_and_versioned_dxf(tmp_path):
    source = _assembly_file(tmp_path / "sheet-assembly.step")
    bend_data = {
        "material_grade": "JIS G 3141 SPCC-SD", "thickness_mm": 2, "inside_radius_mm": 2,
        "k_factor": 0.33, "source_title": "Test bend table", "source_revision": "R1",
        "source_url": "https://example.invalid/bends", "retrieved_on": "2026-10-20",
    }
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        project = _upload(client, source, "sheet-assembly.step").json()
        sheet_part = next(item for item in project["part_definitions"] if item["source_has_geometry"])
        material = next(item for item in client.get("/api/v1/catalog/materials").json()
                        if item["process"] == "sheet_metal" and item["material_id"] == "sheet_metal-spcc")
        assigned = _tool(client, project["id"], "update_part_manufacturing", 1, {
            "definition_id": sheet_part["definition_id"], "material_id": material["material_id"],
        })
        assert assigned.status_code == 200, assigned.text
        project = assigned.json()["project"]
        instance = next(item for item in project["instances"] if item["definition_id"] == sheet_part["definition_id"])
        blank = _tool(client, project["id"], "create_feature", 2, {"feature": {
            "feature_id": "step-sheet-blank", "name": "显式钣金平板", "type": "sheet_blank",
            "parameters": {"length": 100, "width": 60, "thickness": 2},
            "depends_on": [], "target_definition_id": sheet_part["definition_id"],
        }})
        assert blank.status_code == 200, blank.text
        project = blank.json()["project"]
        flange = _tool(client, project["id"], "create_feature", 3, {"feature": {
            "feature_id": "step-sheet-flange", "name": "前侧法兰", "type": "flange",
            "parameters": {"side": "front", "direction": "up", "position": 4, "length": 92,
                           "height": 15, "inside_radius": 2, "corner_relief": 4},
            "depends_on": ["step-sheet-blank"], "target_definition_id": sheet_part["definition_id"],
        }})
        assert flange.status_code == 200, flange.text
        project = flange.json()["project"]
        assert project["current_version"] == 4
        instance = next(item for item in project["instances"] if item["definition_id"] == sheet_part["definition_id"])
        output = next(item for item in project["geometry"]["part_sheet_exports"]
                      if item["instance_id"] == instance["instance_id"])
        assert output["flat_pattern"]["status"] == "not_checked"
        assert next(item for item in project["checks"] if item["rule_id"] == "sheet.part_flat_pattern")["status"] == "not_checked"
        assert client.get(f"/api/v1/projects/{project['id']}/parts/{instance['instance_id']}/export/sheet-dxf?version=4").status_code == 409
        source_assigned = _tool(client, project["id"], "update_part_manufacturing", 4, {
            "definition_id": sheet_part["definition_id"], "material_id": material["material_id"],
            "sheet_metal_bend_data": bend_data,
        })
        assert source_assigned.status_code == 200, source_assigned.text
        project = source_assigned.json()["project"]
        assert project["current_version"] == 5
        instance = next(item for item in project["instances"] if item["definition_id"] == sheet_part["definition_id"])
        output = next(item for item in project["geometry"]["part_sheet_exports"]
                      if item["instance_id"] == instance["instance_id"])
        assert output["flat_pattern"]["status"] == "available"
        assert output["flat_pattern"]["source"] == bend_data
        assert output["flat_pattern"]["bend_allowances"][0]["allowance_mm"] == pytest.approx(
            math.pi / 2 * (2 + 0.33 * 2))
        checks = {item["rule_id"]: item["status"] for item in project["checks"]}
        assert checks["sheet.part_flat_pattern"] == "pass"
        metadata = _tool(client, project["id"], "update_design_brief", 5,
                         {"request_text": "钣金平板需要保留原始折弯资料"})
        assert metadata.status_code == 200, metadata.text
        project = metadata.json()["project"]
        assert project["current_version"] == 6
        rebound = next(item for item in project["geometry"]["part_sheet_exports"]
                       if item["instance_id"] == instance["instance_id"])
        assert rebound["design_version"] == rebound["flat_pattern"]["design_version"] == 6
        dxf = client.get(f"/api/v1/projects/{project['id']}/parts/{instance['instance_id']}/export/sheet-dxf?version=6")
        assert dxf.status_code == 200
        dxf_path = tmp_path / "part-sheet.dxf"
        dxf_path.write_bytes(dxf.content)
        document = ezdxf.readfile(dxf_path)
        assert document.header["$INSUNITS"] == 4
        assert {layer.dxf.name for layer in document.layers} >= {"CUT", "BEND_UP", "BEND_DOWN"}
        assert len([entity for entity in document.modelspace() if entity.dxf.layer == "BEND_UP"]) == 1
        assert client.get(f"/api/v1/projects/{project['id']}/parts/{instance['instance_id']}/export/sheet-dxf?version=2").status_code == 409

        mismatched = {**bend_data, "inside_radius_mm": 3}
        changed = _tool(client, project["id"], "update_part_manufacturing", 6, {
            "definition_id": sheet_part["definition_id"], "material_id": material["material_id"],
            "sheet_metal_bend_data": mismatched,
        })
        assert changed.status_code == 200, changed.text
        project = changed.json()["project"]
        output = next(item for item in project["geometry"]["part_sheet_exports"]
                      if item["instance_id"] == instance["instance_id"])
        assert output["flat_pattern"]["status"] == "invalid_data"
        assert client.get(f"/api/v1/projects/{project['id']}/parts/{instance['instance_id']}/export/sheet-dxf?version=7").status_code == 409

        saved = project_backup.backup_project(client.app.state.service.store.directory, tmp_path / "sheet-backup")
        restored = Store(project_backup.restore_project(saved, tmp_path / "sheet-restored"))
        restored_v6 = restored.load(project["id"], 6)
        restored_pattern = next(item for item in restored_v6.geometry["part_sheet_exports"]
                                if item["instance_id"] == instance["instance_id"])["flat_pattern"]
        assert (restored.artifact_dir(project["id"], 6) / restored_pattern["file_name"]).read_bytes() == dxf.content


@pytest.mark.integration
def test_four_manufacturing_processes_share_one_step_assembly_and_revision(tmp_path):
    source = _four_process_step(tmp_path / "four-process.step")
    bend_data = {
        "material_grade": "JIS G 3141 SPCC-SD", "thickness_mm": 2, "inside_radius_mm": 2,
        "k_factor": 0.33, "source_title": "Test bend table", "source_revision": "R1",
        "source_url": "https://example.invalid/bends", "retrieved_on": "2026-10-20",
    }
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        user = login(client)
        project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
        assert {item["manufacturing"]["process"] for item in project["part_definitions"]
                if item["manufacturing"]} == {"injection_molding"}
        imported = client.post(f"/api/v1/projects/{project['id']}/imports/step?expected_version=1&filename=four-process.step",
                               content=source, headers={"Content-Type": "application/step"})
        assert imported.status_code == 200, imported.text
        project = imported.json()["project"]
        catalog = client.get("/api/v1/catalog/materials").json()
        materials = {process: next(item for item in catalog if item["process"] == process)
                     for process in ("cnc", "fdm")}
        materials["sheet_metal"] = next(item for item in catalog if item["material_id"] == "sheet_metal-spcc")
        parts = {item["name"]: item for item in project["part_definitions"] if item["source_has_geometry"]}
        assert set(parts) == {"CNC Part", "FDM Part", "Sheet Part"}
        for version, (name, process) in enumerate((
                ("CNC Part", "cnc"), ("FDM Part", "fdm"), ("Sheet Part", "sheet_metal")), start=2):
            part = parts[name]
            result = _tool(client, project["id"], "update_part_manufacturing", version, {
                "definition_id": part["definition_id"], "material_id": materials[process]["material_id"],
            })
            assert result.status_code == 200, result.text
            project = result.json()["project"]

        parts = {item["name"]: item for item in project["part_definitions"] if item["source_has_geometry"]}
        cnc, fdm, sheet = (parts[name] for name in ("CNC Part", "FDM Part", "Sheet Part"))
        assert {item["manufacturing"]["process"] for item in parts.values()} == {"cnc", "fdm", "sheet_metal"}
        cnc_instance = next(item for item in project["instances"] if item["definition_id"] == cnc["definition_id"])
        fdm_instance = next(item for item in project["instances"] if item["definition_id"] == fdm["definition_id"])
        sheet_instance = next(item for item in project["instances"] if item["definition_id"] == sheet["definition_id"])

        version = project["current_version"]
        pocket = _tool(client, project["id"], "create_feature", version, {"feature": {
            "feature_id": "four-cnc-pocket", "name": "CNC 顶面腔槽", "type": "pocket",
            "parameters": {"x": 1, "y": 2, "length": 8, "width": 8, "depth": 3,
                           "corner_radius": 2, "tool_diameter": 4, "tool_length": 5,
                           "min_wall_thickness": 1},
            "depends_on": [], "target_definition_id": cnc["definition_id"],
        }})
        assert pocket.status_code == 200, pocket.text
        project = pocket.json()["project"]
        counterbore = _tool(client, project["id"], "create_feature", project["current_version"], {"feature": {
            "feature_id": "four-cnc-counterbore", "name": "CNC 安装沉孔", "type": "counterbore",
            "parameters": {"x": 23, "y": 23, "hole_diameter": 3, "depth": 5,
                           "tool_length": 6, "counterbore_diameter": 6, "counterbore_depth": 2,
                           "min_edge_distance": 2},
            "depends_on": [], "target_definition_id": cnc["definition_id"],
        }})
        assert counterbore.status_code == 200, counterbore.text
        project = counterbore.json()["project"]
        sketch = _tool(client, project["id"], "create_sketch", project["current_version"], {"sketch": {
            "sketch_id": "four-cnc-through-hole-sketch", "name": "CNC 通孔",
            "plane": "XY", "origin": [0, 0, -5],
            "entities": [{"entity_id": "hole-circle", "type": "circle",
                          "center": [0, 0], "radius": 1, "construction": False}],
            "constraints": [{"constraint_id": "hole-radius", "kind": "radius",
                             "entity_ids": ["hole-circle"], "value": 1.5}],
        }})
        assert sketch.status_code == 200, sketch.text
        project = sketch.json()["project"]
        hole = _tool(client, project["id"], "create_feature", project["current_version"], {"feature": {
            "feature_id": "four-cnc-sketch-hole", "name": "CNC 草图通孔", "type": "hole",
            "parameters": {"sketch_id": "four-cnc-through-hole-sketch", "length": 10,
                           "reverse": False},
            "depends_on": [], "target_definition_id": cnc["definition_id"],
        }})
        assert hole.status_code == 200, hole.text
        project = hole.json()["project"]
        rectangle_sketch = _tool(client, project["id"], "create_sketch", project["current_version"], {"sketch": {
            "sketch_id": "four-cnc-rectangle-sketch", "name": "CNC 矩形通槽",
            "plane": "XY", "origin": [0, 0, -5],
            "entities": [
                {"entity_id": "rect-bottom", "type": "line", "start": [5, -12], "end": [10, -12]},
                {"entity_id": "rect-right", "type": "line", "start": [10, -12], "end": [10, -8]},
                {"entity_id": "rect-top", "type": "line", "start": [10, -8], "end": [5, -8]},
                {"entity_id": "rect-left", "type": "line", "start": [5, -8], "end": [5, -12]},
            ], "constraints": [
                {"constraint_id": "rect-width", "kind": "length", "entity_ids": ["rect-bottom"], "value": 5},
                {"constraint_id": "rect-height", "kind": "length", "entity_ids": ["rect-right"], "value": 4},
                {"constraint_id": "rect-position", "kind": "distance",
                 "entity_ids": ["rect-left", "rect-right"], "value": 5, "positions": [0.5, 0.5]},
                {"constraint_id": "rect-angle", "kind": "angle",
                 "entity_ids": ["rect-bottom", "rect-right"], "value": -90},
                {"constraint_id": "rect-orientation", "kind": "orientation",
                 "entity_ids": ["rect-top"], "value": 180},
            ],
        }})
        assert rectangle_sketch.status_code == 200, rectangle_sketch.text
        project = rectangle_sketch.json()["project"]
        rectangle_cut = _tool(client, project["id"], "create_feature", project["current_version"], {"feature": {
            "feature_id": "four-cnc-rectangle-cut", "name": "CNC 矩形切槽", "type": "cut",
            "parameters": {"sketch_id": "four-cnc-rectangle-sketch", "length": 10,
                           "reverse": False},
            "depends_on": [], "target_definition_id": cnc["definition_id"],
        }})
        assert rectangle_cut.status_code == 200, rectangle_cut.text
        project = rectangle_cut.json()["project"]
        arc_sketch = _tool(client, project["id"], "create_sketch", project["current_version"], {"sketch": {
            "sketch_id": "four-cnc-arc-sketch", "name": "CNC 半圆切口", "plane": "XY",
            "origin": [0, 0, -5], "entities": [
                {"entity_id": "profile-arc", "type": "arc", "start": [12, -4],
                 "through": [10, -2], "end": [8, -4]},
                {"entity_id": "profile-chord", "type": "line", "start": [8, -4], "end": [12, -4]},
            ], "constraints": [
                {"constraint_id": "arc-radius", "kind": "radius", "entity_ids": ["profile-arc"], "value": 3},
                {"constraint_id": "arc-angle", "kind": "arc_angle", "entity_ids": ["profile-arc"], "value": 120},
                {"constraint_id": "arc-join-a", "kind": "coincident",
                 "entity_ids": ["profile-arc", "profile-chord"]},
                {"constraint_id": "arc-join-b", "kind": "coincident",
                 "entity_ids": ["profile-chord", "profile-arc"]},
            ],
        }})
        assert arc_sketch.status_code == 200, arc_sketch.text
        project = arc_sketch.json()["project"]
        arc_cut = _tool(client, project["id"], "create_feature", project["current_version"], {"feature": {
            "feature_id": "four-cnc-d-profile-cut", "name": "CNC 圆弧切口", "type": "cut",
            "parameters": {"sketch_id": "four-cnc-arc-sketch", "length": 10, "reverse": False},
            "depends_on": [], "target_definition_id": cnc["definition_id"],
        }})
        assert arc_cut.status_code == 200, arc_cut.text
        project = arc_cut.json()["project"]
        triangle_sketch = _tool(client, project["id"], "create_sketch", project["current_version"], {"sketch": {
            "sketch_id": "four-cnc-triangle-sketch", "name": "CNC 三角切口",
            "plane": "XY", "origin": [0, 0, -5], "entities": [
                {"entity_id": "triangle-bottom", "type": "line", "start": [-12, 8], "end": [-6, 8]},
                {"entity_id": "triangle-right", "type": "line", "start": [-6, 8], "end": [-6, 14]},
                {"entity_id": "triangle-slope", "type": "line", "start": [-6, 14], "end": [-12, 8]},
            ], "constraints": [
                {"constraint_id": "triangle-bottom-length", "kind": "length",
                 "entity_ids": ["triangle-bottom"], "value": 7},
                {"constraint_id": "triangle-join-right", "kind": "coincident",
                 "entity_ids": ["triangle-bottom", "triangle-right"]},
                {"constraint_id": "triangle-join-slope", "kind": "coincident",
                 "entity_ids": ["triangle-right", "triangle-slope"]},
                {"constraint_id": "triangle-join-bottom", "kind": "coincident",
                 "entity_ids": ["triangle-slope", "triangle-bottom"]},
            ],
        }})
        assert triangle_sketch.status_code == 200, triangle_sketch.text
        project = triangle_sketch.json()["project"]
        triangle_cut = _tool(client, project["id"], "create_feature", project["current_version"], {"feature": {
            "feature_id": "four-cnc-triangle-cut", "name": "CNC 三角切口", "type": "cut",
            "parameters": {"sketch_id": "four-cnc-triangle-sketch", "length": 10,
                           "reverse": False},
            "depends_on": [], "target_definition_id": cnc["definition_id"],
        }})
        assert triangle_cut.status_code == 200, triangle_cut.text
        project = triangle_cut.json()["project"]
        angle_sketch = _tool(client, project["id"], "create_sketch", project["current_version"], {"sketch": {
            "sketch_id": "four-cnc-polygon-angle-sketch", "name": "CNC 多边形角",
            "plane": "XY", "origin": [0, 0, -5], "entities": [
                {"entity_id": "angle-bottom", "type": "line", "start": [-4, 8], "end": [2, 8]},
                {"entity_id": "angle-right", "type": "line", "start": [2, 8], "end": [2, 14]},
                {"entity_id": "angle-slope", "type": "line", "start": [2, 14], "end": [-4, 8]},
                {"entity_id": "other-bottom", "type": "line", "start": [10, 11], "end": [13, 11]},
                {"entity_id": "other-right", "type": "line", "start": [13, 11], "end": [13, 14]},
                {"entity_id": "other-slope", "type": "line", "start": [13, 14], "end": [10, 11]},
            ], "constraints": [
                {"constraint_id": "polygon-bottom-length", "kind": "length",
                 "entity_ids": ["angle-bottom"], "value": 7},
                {"constraint_id": "polygon-right-angle", "kind": "angle",
                 "entity_ids": ["angle-bottom", "angle-right"], "value": -90},
                {"constraint_id": "polygon-bottom-right-join", "kind": "coincident",
                 "entity_ids": ["angle-bottom", "angle-right"]},
                {"constraint_id": "polygon-right-slope-join", "kind": "coincident",
                 "entity_ids": ["angle-right", "angle-slope"]},
                {"constraint_id": "polygon-slope-bottom-join", "kind": "coincident",
                 "entity_ids": ["angle-slope", "angle-bottom"]},
                {"constraint_id": "polygon-position", "kind": "distance",
                 "entity_ids": ["angle-bottom", "angle-right"], "positions": [0.5, 0.5], "value": 4.5},
                {"constraint_id": "polygon-bottom-orientation", "kind": "orientation",
                 "entity_ids": ["angle-bottom"], "value": 30},
            ],
        }})
        assert angle_sketch.status_code == 200, angle_sketch.text
        project = angle_sketch.json()["project"]
        angle_cut = _tool(client, project["id"], "create_feature", project["current_version"], {"feature": {
            "feature_id": "four-cnc-polygon-angle-cut", "name": "CNC 多边形角切口", "type": "cut",
            "parameters": {"sketch_id": "four-cnc-polygon-angle-sketch", "length": 10,
                           "reverse": False},
            "depends_on": [], "target_definition_id": cnc["definition_id"],
        }})
        assert angle_cut.status_code == 200, angle_cut.text
        project = angle_cut.json()["project"]
        circle_sketch = _tool(client, project["id"], "create_sketch", project["current_version"], {"sketch": {
            "sketch_id": "four-cnc-multiwire-sketch", "name": "CNC 混合多轮廓切削",
            "plane": "XY", "origin": [0, 0, -5], "entities": [
                {"entity_id": "left-circle", "type": "circle", "center": [-12, -3], "radius": 1.5},
                {"entity_id": "right-circle", "type": "circle", "center": [12, 3], "radius": 1.5},
                {"entity_id": "triangle-bottom", "type": "line", "start": [-5, -13], "end": [-2, -13]},
                {"entity_id": "triangle-right", "type": "line", "start": [-2, -13], "end": [-3.5, -10]},
                {"entity_id": "triangle-left", "type": "line", "start": [-3.5, -10], "end": [-5, -13]},
                {"entity_id": "arc", "type": "arc", "start": [-12, 1],
                 "through": [-10, 3], "end": [-12, 5]},
                {"entity_id": "chord", "type": "line", "start": [-12, 5], "end": [-12, 1]},
            ], "constraints": [
                {"constraint_id": "multiwire-arc-radius", "kind": "radius",
                 "entity_ids": ["arc"], "value": 2},
                {"constraint_id": "multiwire-left-circle-radius", "kind": "radius",
                 "entity_ids": ["left-circle"], "value": 1.5},
                {"constraint_id": "multiwire-right-circle-radius", "kind": "radius",
                 "entity_ids": ["right-circle"], "value": 1.5},
                {"constraint_id": "multiwire-arc-angle", "kind": "arc_angle",
                 "entity_ids": ["arc"], "value": 180},
                {"constraint_id": "multiwire-arc-join-a", "kind": "coincident",
                 "entity_ids": ["arc", "chord"]},
                {"constraint_id": "multiwire-arc-join-b", "kind": "coincident",
                 "entity_ids": ["chord", "arc"]},
                {"constraint_id": "multiwire-triangle-length", "kind": "length",
                 "entity_ids": ["triangle-bottom"], "value": 3},
                {"constraint_id": "multiwire-triangle-orientation", "kind": "orientation",
                 "entity_ids": ["triangle-bottom"], "value": 0},
                {"constraint_id": "multiwire-triangle-distance", "kind": "distance",
                 "entity_ids": ["triangle-bottom", "triangle-right"], "positions": [0.5, 0.5],
                 "value": math.sqrt(2.8125)},
                {"constraint_id": "multiwire-triangle-angle", "kind": "angle",
                 "entity_ids": ["triangle-bottom", "triangle-right"],
                 "value": -math.degrees(math.atan2(3, -1.5))},
                {"constraint_id": "multiwire-triangle-join-a", "kind": "coincident",
                 "entity_ids": ["triangle-bottom", "triangle-right"]},
                {"constraint_id": "multiwire-triangle-join-b", "kind": "coincident",
                 "entity_ids": ["triangle-right", "triangle-left"]},
                {"constraint_id": "multiwire-triangle-join-c", "kind": "coincident",
                 "entity_ids": ["triangle-left", "triangle-bottom"]},
            ],
        }})
        assert circle_sketch.status_code == 200, circle_sketch.text
        project = circle_sketch.json()["project"]
        circle_cut = _tool(client, project["id"], "create_feature", project["current_version"], {"feature": {
            "feature_id": "four-cnc-multiwire-cut", "name": "CNC 混合多轮廓切削", "type": "cut",
            "parameters": {"sketch_id": "four-cnc-multiwire-sketch", "length": 10,
                           "reverse": False},
            "depends_on": [], "target_definition_id": cnc["definition_id"],
        }})
        assert circle_cut.status_code == 200, circle_cut.text
        project = circle_cut.json()["project"]
        capsule_sketch = _tool(client, project["id"], "create_sketch", project["current_version"], {"sketch": {
            "sketch_id": "four-cnc-capsule-sketch", "name": "CNC 胶囊槽",
            "plane": "XY", "origin": [0, 0, -5], "entities": [
                {"entity_id": "capsule-top", "type": "line", "start": [-1, -5], "end": [1, -5]},
                {"entity_id": "capsule-right", "type": "arc", "start": [1, -5],
                 "through": [3, -7], "end": [1, -9]},
                {"entity_id": "capsule-bottom", "type": "line", "start": [1, -9], "end": [-1, -9]},
                {"entity_id": "capsule-left", "type": "arc", "start": [-1, -9],
                 "through": [-3, -7], "end": [-1, -5]},
            ], "constraints": [
                {"constraint_id": "capsule-top-length", "kind": "length",
                 "entity_ids": ["capsule-top"], "value": 2},
                {"constraint_id": "capsule-right-radius", "kind": "radius",
                 "entity_ids": ["capsule-right"], "value": 2},
                {"constraint_id": "capsule-left-radius", "kind": "radius",
                 "entity_ids": ["capsule-left"], "value": 2},
                {"constraint_id": "capsule-join-right", "kind": "coincident",
                 "entity_ids": ["capsule-top", "capsule-right"]},
                {"constraint_id": "capsule-join-bottom", "kind": "coincident",
                 "entity_ids": ["capsule-right", "capsule-bottom"]},
                {"constraint_id": "capsule-join-left", "kind": "coincident",
                 "entity_ids": ["capsule-bottom", "capsule-left"]},
                {"constraint_id": "capsule-join-top", "kind": "coincident",
                 "entity_ids": ["capsule-left", "capsule-top"]},
            ],
        }})
        assert capsule_sketch.status_code == 200, capsule_sketch.text
        project = capsule_sketch.json()["project"]
        capsule_cut = _tool(client, project["id"], "create_feature", project["current_version"], {"feature": {
            "feature_id": "four-cnc-capsule-cut", "name": "CNC 胶囊槽", "type": "cut",
            "parameters": {"sketch_id": "four-cnc-capsule-sketch", "length": 10,
                           "reverse": False},
            "depends_on": [], "target_definition_id": cnc["definition_id"],
        }})
        assert capsule_cut.status_code == 200, capsule_cut.text
        project = capsule_cut.json()["project"]
        version = project["current_version"]
        blank = _tool(client, project["id"], "create_feature", version, {"feature": {
            "feature_id": "four-sheet-blank", "name": "显式钣金平板", "type": "sheet_blank",
            "parameters": {"length": 100, "width": 60, "thickness": 2},
            "depends_on": [], "target_definition_id": sheet["definition_id"],
        }})
        assert blank.status_code == 200, blank.text
        project = blank.json()["project"]
        flange = _tool(client, project["id"], "create_feature", project["current_version"], {"feature": {
            "feature_id": "four-sheet-flange", "name": "钣金法兰", "type": "flange",
            "parameters": {"side": "front", "direction": "up", "position": 4, "length": 92,
                           "height": 15, "inside_radius": 2, "corner_relief": 4},
            "depends_on": ["four-sheet-blank"], "target_definition_id": sheet["definition_id"],
        }})
        assert flange.status_code == 200, flange.text
        project = flange.json()["project"]
        sheet_material = materials["sheet_metal"]
        bend = _tool(client, project["id"], "update_part_manufacturing", project["current_version"], {
            "definition_id": sheet["definition_id"], "material_id": sheet_material["material_id"],
            "sheet_metal_bend_data": bend_data,
        })
        assert bend.status_code == 200, bend.text
        project = bend.json()["project"]

        cutout = _tool(client, project["id"], "create_feature", project["current_version"], {"feature": {
            "feature_id": "four-sheet-cutout", "name": "钣金安装孔", "type": "sheet_cutout",
            "parameters": {"shape": "hole", "x": 25, "y": 20, "length": 8, "width": 8,
                           "corner_radius": 0, "min_edge_distance": 4},
            "depends_on": ["four-sheet-blank"], "target_definition_id": sheet["definition_id"],
        }})
        assert cutout.status_code == 200, cutout.text
        project = cutout.json()["project"]
        copied = _tool(client, project["id"], "create_part_instance", project["current_version"], {
            "instance_id": "cnc-copy", "definition_id": cnc["definition_id"],
            "name": "CNC Part 副本", "pose": {"translation_mm": [500, 0, 0],
                                               "rotation_xyzw": [0, 0, math.sin(math.pi / 8),
                                                                 math.cos(math.pi / 8)]},
        })
        assert copied.status_code == 200, copied.text
        project = copied.json()["project"]
        annotations = [
            {"annotation_id": "four-cnc-pocket-length", "feature_id": "four-cnc-pocket",
             "parameter": "length", "kind": "linear", "value": 0.1,
             "symbol": None, "datum_ids": [], "source_kind": "user_instruction",
             "source_reference": "集成回归 ±0.1 mm"},
            {"annotation_id": "four-cnc-pocket-width", "feature_id": "four-cnc-pocket",
             "parameter": "width", "kind": "linear", "value": 0.1,
             "symbol": None, "datum_ids": [], "source_kind": "user_instruction",
             "source_reference": "集成回归 ±0.1 mm"},
            {"annotation_id": "four-cnc-pocket-radius", "feature_id": "four-cnc-pocket",
             "parameter": "corner_radius", "kind": "linear", "value": 0.1,
             "symbol": None, "datum_ids": [], "source_kind": "user_instruction",
             "source_reference": "集成回归 ±0.1 mm"},
            {"annotation_id": "four-cnc-counterbore-depth", "feature_id": "four-cnc-counterbore",
             "parameter": "depth", "kind": "linear", "value": 0.1,
             "symbol": None, "datum_ids": [], "source_kind": "user_instruction",
             "source_reference": "集成回归 ±0.1 mm"},
            {"annotation_id": "four-cnc-sketch-hole-length", "feature_id": "four-cnc-sketch-hole",
             "parameter": "length", "kind": "linear", "value": 0.1,
             "symbol": None, "datum_ids": [], "source_kind": "user_instruction",
             "source_reference": "集成回归 ±0.1 mm"},
            {"annotation_id": "four-cnc-sketch-hole-radius", "sketch_id": "four-cnc-through-hole-sketch",
             "constraint_id": "hole-radius", "kind": "linear", "value": 0.1,
             "symbol": None, "datum_ids": [], "source_kind": "user_instruction",
             "source_reference": "集成回归 ±0.1 mm"},
            {"annotation_id": "four-cnc-rectangle-cut-length", "feature_id": "four-cnc-rectangle-cut",
             "parameter": "length", "kind": "linear", "value": 0.1,
             "symbol": None, "datum_ids": [], "source_kind": "user_instruction",
             "source_reference": "集成回归 ±0.1 mm"},
            {"annotation_id": "four-cnc-rectangle-width", "sketch_id": "four-cnc-rectangle-sketch",
             "constraint_id": "rect-width", "kind": "linear", "value": 0.1,
             "symbol": None, "datum_ids": [], "source_kind": "user_instruction",
             "source_reference": "集成回归 ±0.1 mm"},
            {"annotation_id": "four-cnc-rectangle-height", "sketch_id": "four-cnc-rectangle-sketch",
             "constraint_id": "rect-height", "kind": "linear", "value": 0.1,
             "symbol": None, "datum_ids": [], "source_kind": "user_instruction",
             "source_reference": "集成回归 ±0.1 mm"},
            {"annotation_id": "four-cnc-rectangle-position", "sketch_id": "four-cnc-rectangle-sketch",
             "constraint_id": "rect-position", "kind": "linear", "value": 0.1,
             "symbol": None, "datum_ids": [], "source_kind": "user_instruction",
             "source_reference": "集成回归 ±0.1 mm"},
            {"annotation_id": "four-cnc-rectangle-angle", "sketch_id": "four-cnc-rectangle-sketch",
             "constraint_id": "rect-angle", "kind": "angular", "value": 1,
             "symbol": None, "datum_ids": [], "source_kind": "user_instruction",
             "source_reference": "集成回归 ±1°"},
            {"annotation_id": "four-cnc-rectangle-orientation", "sketch_id": "four-cnc-rectangle-sketch",
             "constraint_id": "rect-orientation", "kind": "angular", "value": 1,
             "symbol": None, "datum_ids": [], "source_kind": "user_instruction",
             "source_reference": "集成回归 ±1°"},
            {"annotation_id": "four-cnc-d-profile-length", "feature_id": "four-cnc-d-profile-cut",
             "parameter": "length", "kind": "linear", "value": 0.1,
             "symbol": None, "datum_ids": [], "source_kind": "user_instruction",
             "source_reference": "集成回归 ±0.1 mm"},
            {"annotation_id": "four-cnc-triangle-length", "feature_id": "four-cnc-triangle-cut",
             "parameter": "length", "kind": "linear", "value": 0.1,
             "symbol": None, "datum_ids": [], "source_kind": "user_instruction",
             "source_reference": "集成回归 ±0.1 mm"},
            {"annotation_id": "four-cnc-triangle-bottom-length", "sketch_id": "four-cnc-triangle-sketch",
             "constraint_id": "triangle-bottom-length", "kind": "linear", "value": 0.1,
             "symbol": None, "datum_ids": [], "source_kind": "user_instruction",
             "source_reference": "集成回归 ±0.1 mm"},
            {"annotation_id": "four-cnc-polygon-right-angle", "sketch_id": "four-cnc-polygon-angle-sketch",
             "constraint_id": "polygon-right-angle", "kind": "angular", "value": 1,
             "symbol": None, "datum_ids": [], "source_kind": "user_instruction",
             "source_reference": "集成回归 ±1°"},
            {"annotation_id": "four-cnc-polygon-bottom-length", "sketch_id": "four-cnc-polygon-angle-sketch",
             "constraint_id": "polygon-bottom-length", "kind": "linear", "value": 0.1,
             "symbol": None, "datum_ids": [], "source_kind": "user_instruction",
             "source_reference": "集成回归 ±0.1 mm"},
            {"annotation_id": "four-cnc-polygon-position", "sketch_id": "four-cnc-polygon-angle-sketch",
             "constraint_id": "polygon-position", "kind": "linear", "value": 0.1,
             "symbol": None, "datum_ids": [], "source_kind": "user_instruction",
             "source_reference": "集成回归 ±0.1 mm"},
            {"annotation_id": "four-cnc-polygon-bottom-orientation", "sketch_id": "four-cnc-polygon-angle-sketch",
             "constraint_id": "polygon-bottom-orientation", "kind": "angular", "value": 1,
             "symbol": None, "datum_ids": [], "source_kind": "user_instruction",
             "source_reference": "集成回归 ±1°"},
            {"annotation_id": "four-cnc-polygon-cut-length", "feature_id": "four-cnc-polygon-angle-cut",
             "parameter": "length", "kind": "linear", "value": 0.1,
             "symbol": None, "datum_ids": [], "source_kind": "user_instruction",
             "source_reference": "集成回归 ±0.1 mm"},
            {"annotation_id": "four-cnc-multiwire-length", "feature_id": "four-cnc-multiwire-cut",
             "parameter": "length", "kind": "linear", "value": 0.1,
             "symbol": None, "datum_ids": [], "source_kind": "user_instruction",
             "source_reference": "集成回归 ±0.1 mm"},
            {"annotation_id": "four-cnc-multiwire-radius", "sketch_id": "four-cnc-multiwire-sketch",
             "constraint_id": "multiwire-arc-radius", "kind": "linear", "value": 0.1,
             "symbol": None, "datum_ids": [], "source_kind": "user_instruction",
             "source_reference": "集成回归 ±0.1 mm"},
            {"annotation_id": "four-cnc-multiwire-circle-radius", "sketch_id": "four-cnc-multiwire-sketch",
             "constraint_id": "multiwire-left-circle-radius", "kind": "linear", "value": 0.1,
             "symbol": None, "datum_ids": [], "source_kind": "user_instruction",
             "source_reference": "集成回归 ±0.1 mm"},
            {"annotation_id": "four-cnc-multiwire-right-circle-radius", "sketch_id": "four-cnc-multiwire-sketch",
             "constraint_id": "multiwire-right-circle-radius", "kind": "linear", "value": 0.1,
             "symbol": None, "datum_ids": [], "source_kind": "user_instruction",
             "source_reference": "集成回归 ±0.1 mm"},
            {"annotation_id": "four-cnc-multiwire-arc-angle", "sketch_id": "four-cnc-multiwire-sketch",
             "constraint_id": "multiwire-arc-angle", "kind": "angular", "value": 1,
             "symbol": None, "datum_ids": [], "source_kind": "user_instruction",
             "source_reference": "集成回归 ±1°"},
            {"annotation_id": "four-cnc-multiwire-triangle-length", "sketch_id": "four-cnc-multiwire-sketch",
             "constraint_id": "multiwire-triangle-length", "kind": "linear", "value": 0.1,
             "symbol": None, "datum_ids": [], "source_kind": "user_instruction",
             "source_reference": "集成回归 ±0.1 mm"},
            {"annotation_id": "four-cnc-multiwire-triangle-orientation", "sketch_id": "four-cnc-multiwire-sketch",
             "constraint_id": "multiwire-triangle-orientation", "kind": "angular", "value": 1,
             "symbol": None, "datum_ids": [], "source_kind": "user_instruction",
             "source_reference": "集成回归 ±1°"},
            {"annotation_id": "four-cnc-multiwire-triangle-distance", "sketch_id": "four-cnc-multiwire-sketch",
             "constraint_id": "multiwire-triangle-distance", "kind": "linear", "value": 0.1,
             "symbol": None, "datum_ids": [], "source_kind": "user_instruction",
             "source_reference": "集成回归 ±0.1 mm"},
            {"annotation_id": "four-cnc-multiwire-triangle-angle", "sketch_id": "four-cnc-multiwire-sketch",
             "constraint_id": "multiwire-triangle-angle", "kind": "angular", "value": 1,
             "symbol": None, "datum_ids": [], "source_kind": "user_instruction",
             "source_reference": "集成回归 ±1°"},
            {"annotation_id": "four-cnc-capsule-length", "feature_id": "four-cnc-capsule-cut",
             "parameter": "length", "kind": "linear", "value": 0.1,
             "symbol": None, "datum_ids": [], "source_kind": "user_instruction",
             "source_reference": "集成回归 ±0.1 mm"},
            {"annotation_id": "four-cnc-arc-radius", "sketch_id": "four-cnc-arc-sketch",
             "constraint_id": "arc-radius", "kind": "linear", "value": 0.1,
             "symbol": None, "datum_ids": [], "source_kind": "user_instruction",
             "source_reference": "集成回归 ±0.1 mm"},
            {"annotation_id": "four-cnc-arc-angle", "sketch_id": "four-cnc-arc-sketch",
             "constraint_id": "arc-angle", "kind": "angular", "value": 1,
             "symbol": None, "datum_ids": [], "source_kind": "user_instruction",
             "source_reference": "集成回归 ±1°"},
        ]
        for annotation in annotations:
            annotated = client.post(f"/api/v1/projects/{project['id']}/drawing-annotations", json={
                "expected_version": project["current_version"], "annotation": annotation,
            })
            assert annotated.status_code == 200, annotated.text
            project = annotated.json()
        width_annotation = next(item for item in annotations if item["annotation_id"] == "four-cnc-rectangle-width")
        duplicate_constraint = {**width_annotation, "annotation_id": "duplicate-rectangle-width"}
        duplicate_response = client.post(f"/api/v1/projects/{project['id']}/drawing-annotations", json={
            "expected_version": project["current_version"], "annotation": duplicate_constraint,
        })
        assert duplicate_response.status_code == 422
        assert client.get(f"/api/v1/projects/{project['id']}").json()["current_version"] == project["current_version"]

        processes = {row["process"] for row in client.get(
            f"/api/v1/projects/{project['id']}/bom?version={project['current_version']}"
        ).json()["rows"]}
        assert processes == {"injection_molding", "cnc", "fdm", "sheet_metal"}
        assert {item["rule_id"]: item["status"] for item in project["checks"]}["molding.draft_angle"] == "pass"
        assert project["geometry"]["exact"]["valid"] is True
        exports = {
            "cnc": client.get(f"/api/v1/projects/{project['id']}/parts/{cnc_instance['instance_id']}/export/cnc-step?version={project['current_version']}"),
            "fdm": client.get(f"/api/v1/projects/{project['id']}/parts/{fdm_instance['instance_id']}/export/fdm-stl?version={project['current_version']}"),
            "sheet": client.get(f"/api/v1/projects/{project['id']}/parts/{sheet_instance['instance_id']}/export/sheet-dxf?version={project['current_version']}"),
        }
        assert {name for name, response in exports.items() if response.status_code == 200} == {"cnc", "fdm", "sheet"}
        step_response = client.get(f"/api/v1/projects/{project['id']}/export/step?version={project['current_version']}")
        assert step_response.status_code == 200
        step_path = tmp_path / "four-process-readback.step"
        step_path.write_bytes(step_response.content)
        readback = cq.importers.importStep(str(step_path)).val()
        assert readback.isValid() and len(readback.Solids()) == 6

        details = _feature_detail_pages(project)
        cnc_detail = next(item for item in details if item["feature_id"] == "four-cnc-pocket")
        sheet_detail = next(item for item in details if item["feature_id"] == "four-sheet-cutout")
        assert cnc_detail["instance_names"] == ["CNC Part", "CNC Part 副本"]
        assert sheet_detail["instance_names"] == ["Sheet Part"]
        assert sheet_detail["views"][0]["data"]["circles"] == [(8, "孔 Ø8 mm")]

        store = client.app.state.service.store
        drawing_step = cq.importers.importStep(str(
            store.artifact_dir(project["id"], project["current_version"]) / "model.step")).val()
        projection_pages, projection_status = _step_dimension_annotations(project, drawing_step)
        missing_projections = {key: value for key, value in projection_status.items()
                               if not value.startswith("已唯一映射")}
        assert not missing_projections, missing_projections
        assert projection_status["four-cnc-rectangle-width"] == "已唯一映射 2 个同版 STEP 子形状", projection_status["four-cnc-rectangle-width"]
        assert len(projection_pages) == 64, projection_status
        cnc_instance_ids = {
            item["instance_id"] for item in project["instances"]
            if item["definition_id"] == cnc["definition_id"]
        }
        assert {item["part"]["part_id"] for item in projection_pages} == cnc_instance_ids
        assert {item["feature"]["feature_id"] for item in projection_pages} == {
            "four-cnc-pocket", "four-cnc-counterbore", "four-cnc-sketch-hole",
            "four-cnc-rectangle-cut", "four-cnc-d-profile-cut", "four-cnc-triangle-cut",
            "four-cnc-capsule-cut", "four-cnc-polygon-angle-cut", "four-cnc-multiwire-cut",
        }
        assert projection_status["four-cnc-pocket-length"] == "已唯一映射 2 个同版 STEP 子形状"
        assert projection_status["four-cnc-pocket-width"] == "已唯一映射 2 个同版 STEP 子形状"
        assert projection_status["four-cnc-pocket-radius"] == "已唯一映射 2 个同版 STEP 子形状"
        assert projection_status["four-cnc-counterbore-depth"] == "已唯一映射 2 个同版 STEP 子形状"
        assert projection_status["four-cnc-sketch-hole-length"] == "已唯一映射 2 个同版 STEP 子形状"
        assert projection_status["four-cnc-rectangle-cut-length"] == "已唯一映射 2 个同版 STEP 子形状"
        assert projection_status["four-cnc-d-profile-length"] == "已唯一映射 2 个同版 STEP 子形状"
        assert projection_status["four-cnc-triangle-length"] == "已唯一映射 2 个同版 STEP 子形状"
        assert projection_status["four-cnc-triangle-bottom-length"] == "已唯一映射 2 个同版 STEP 子形状"
        assert projection_status["four-cnc-polygon-right-angle"] == "已唯一映射 2 个同版 STEP 子形状"
        assert projection_status["four-cnc-polygon-bottom-length"] == "已唯一映射 2 个同版 STEP 子形状"
        assert projection_status["four-cnc-polygon-position"] == "已唯一映射 2 个同版 STEP 子形状"
        assert projection_status["four-cnc-polygon-bottom-orientation"] == "已唯一映射 2 个同版 STEP 子形状"
        assert projection_status["four-cnc-polygon-cut-length"] == "已唯一映射 2 个同版 STEP 子形状"
        assert projection_status["four-cnc-multiwire-length"] == "已唯一映射 2 个同版 STEP 子形状"
        assert projection_status["four-cnc-multiwire-radius"] == "已唯一映射 2 个同版 STEP 子形状"
        assert projection_status["four-cnc-multiwire-circle-radius"] == "已唯一映射 2 个同版 STEP 子形状"
        assert projection_status["four-cnc-multiwire-right-circle-radius"] == "已唯一映射 2 个同版 STEP 子形状"
        assert projection_status["four-cnc-multiwire-arc-angle"] == "已唯一映射 2 个同版 STEP 子形状"
        assert projection_status["four-cnc-multiwire-triangle-length"] == "已唯一映射 2 个同版 STEP 子形状"
        assert projection_status["four-cnc-multiwire-triangle-orientation"] == "已唯一映射 2 个同版 STEP 子形状"
        assert projection_status["four-cnc-multiwire-triangle-distance"] == "已唯一映射 2 个同版 STEP 子形状"
        assert projection_status["four-cnc-multiwire-triangle-angle"] == "已唯一映射 2 个同版 STEP 子形状"
        assert projection_status["four-cnc-capsule-length"] == "已唯一映射 2 个同版 STEP 子形状"
        pocket_pages = [item for item in projection_pages
                        if item["feature"]["feature_id"] == "four-cnc-pocket"
                        and item["annotation"]["parameter"] in ("length", "width")]
        assert len(pocket_pages) == 4
        assert {item["axis"] for item in pocket_pages} == {0, 1}
        assert all(math.dist(*item["constraint_points"]) == pytest.approx(8)
                   for item in pocket_pages)
        corner_radius_pages = [item for item in projection_pages
                               if item["feature"]["feature_id"] == "four-cnc-pocket"
                               and item["annotation"]["parameter"] == "corner_radius"]
        assert len(corner_radius_pages) == 2
        assert all(item["subshape_kind"] == "pocket-corner-radius"
                   and item["radius_geometry"][2] == pytest.approx(2)
                   for item in corner_radius_pages)
        for detail in corner_radius_pages:
            radius_fig = _draw_step_dimension_page(detail, _font(), project, "a" * 64)
            try:
                radius_fig.canvas.draw()
                labels = [item for item in radius_fig.axes[0].texts if item.get_text() == "R2 ±0.1 mm"]
                assert len(labels) == 1 and labels[0].arrow_patch is not None
                xs = [point[0] for path in detail["paths"] for point in path]
                ys = [point[1] for path in detail["paths"] for point in path]
                assert radius_fig.axes[0].get_xlim()[0] <= min(xs)
                assert radius_fig.axes[0].get_xlim()[1] >= max(xs)
                assert radius_fig.axes[0].get_ylim()[0] <= min(ys)
                assert radius_fig.axes[0].get_ylim()[1] >= max(ys)
            finally:
                plt.close(radius_fig)
        counterbore_pages = [item for item in projection_pages
                             if item["feature"]["feature_id"] == "four-cnc-counterbore"]
        assert len(counterbore_pages) == 2
        assert all(item["subshape_kind"] == "counterbore-depth" for item in counterbore_pages)
        sketch_holes = [item for item in projection_pages
                        if item["feature"]["feature_id"] == "four-cnc-sketch-hole"]
        assert len(sketch_holes) == 4
        length_pages = [item for item in sketch_holes if item.get("sketch_constraint") is None]
        radius_pages = [item for item in sketch_holes
                        if (item.get("sketch_constraint") or {}).get("constraint_id") == "hole-radius"]
        assert len(length_pages) == len(radius_pages) == 2
        assert all(item["model_size"] == pytest.approx((10, 3)) for item in length_pages)
        assert all(item["model_size"] == (3, 3) and item["subshape_kind"] == "sketch-hole-radius"
                   for item in radius_pages)
        radius_fig = _draw_step_dimension_page(radius_pages[0], _font(), project, "a" * 64)
        try:
            radius_fig.canvas.draw()
            labels = [item for item in radius_fig.axes[0].texts if item.get_text() == "R1.5 ±0.1 mm"]
            assert len(labels) == 1 and labels[0].arrow_patch is not None
        finally:
            plt.close(radius_fig)
        distance_pages = [item for item in projection_pages
                          if (item.get("sketch_constraint") or {}).get("constraint_id") == "rect-position"]
        assert len(distance_pages) == 2
        assert all(item["subshape_kind"] == "sketch-rect-distance"
                   and math.dist(*item["constraint_points"]) == pytest.approx(5)
                   for item in distance_pages)
        distance_fig = _draw_step_dimension_page(distance_pages[0], _font(), project, "a" * 64)
        try:
            distance_fig.canvas.draw()
            labels = [item for item in distance_fig.axes[0].texts if item.get_text() == "5 ±0.1 mm"]
            assert len(labels) == 1 and labels[0].get_rotation() == pytest.approx(0)
            assert any(item.get_text() == "" and item.arrow_patch is not None
                       for item in distance_fig.axes[0].texts)
        finally:
            plt.close(distance_fig)
        angle_pages = [item for item in projection_pages
                       if (item.get("sketch_constraint") or {}).get("constraint_id") == "rect-angle"]
        assert len(angle_pages) == 2
        assert all(item["subshape_kind"] == "sketch-rect-angle"
                   and item["angle_geometry"][3] == pytest.approx(90)
                   for item in angle_pages)
        angle_fig = _draw_step_dimension_page(angle_pages[0], _font(), project, "a" * 64)
        try:
            angle_fig.canvas.draw()
            labels = [item for item in angle_fig.axes[0].texts if item.get_text() == "90° ±1°"]
            arrows = [item for item in angle_fig.axes[0].texts if item.get_text() == "" and item.arrow_patch]
            assert len(labels) == 1 and len(arrows) == 2 and angle_fig.axes[0].patches
        finally:
            plt.close(angle_fig)
        orientation_pages = [item for item in projection_pages
                             if (item.get("sketch_constraint") or {}).get("constraint_id") == "rect-orientation"]
        assert len(orientation_pages) == 2, projection_status
        assert all(item["subshape_kind"] == "sketch-rect-orientation"
                   and item["orientation_geometry"][4] == pytest.approx(math.pi)
                   for item in orientation_pages)
        orientation_fig = _draw_step_dimension_page(orientation_pages[0], _font(), project, "a" * 64)
        try:
            orientation_fig.canvas.draw()
            labels = [item for item in orientation_fig.axes[0].texts if item.get_text() == "180° ±1°"]
            assert len(labels) == 1 and any(line.get_linewidth() == pytest.approx(0.7)
                                             for line in orientation_fig.axes[0].lines)
        finally:
            plt.close(orientation_fig)
        arc_pages = [item for item in projection_pages
                     if (item.get("sketch_constraint") or {}).get("constraint_id") == "arc-radius"]
        assert len(arc_pages) == 2, projection_status
        assert all(item["subshape_kind"] == "sketch-arc-radius"
                   and item["radius_geometry"][2] == pytest.approx(3)
                   for item in arc_pages)
        arc_fig = _draw_step_dimension_page(arc_pages[0], _font(), project, "a" * 64)
        try:
            arc_fig.canvas.draw()
            labels = [item for item in arc_fig.axes[0].texts if item.get_text() == "R3 ±0.1 mm"]
            assert len(labels) == 1 and labels[0].arrow_patch is not None
        finally:
            plt.close(arc_fig)
        arc_angle_pages = [item for item in projection_pages
                           if (item.get("sketch_constraint") or {}).get("constraint_id") == "arc-angle"]
        assert len(arc_angle_pages) == 2, projection_status
        assert all(item["subshape_kind"] == "sketch-arc-angle"
                   and item["arc_geometry"][2] == pytest.approx(3)
                   and abs(math.degrees(item["arc_geometry"][4])) == pytest.approx(120)
                   for item in arc_angle_pages)
        arc_angle_fig = _draw_step_dimension_page(arc_angle_pages[0], _font(), project, "a" * 64)
        try:
            arc_angle_fig.canvas.draw()
            labels = [item for item in arc_angle_fig.axes[0].texts if item.get_text() == "120° ±1°"]
            assert len(labels) == 1 and len(arc_angle_fig.axes[0].lines) >= 2
        finally:
            plt.close(arc_angle_fig)
        rectangle_cuts = [item for item in projection_pages
                          if item["subshape_kind"] == "sketch-rect-cut"]
        assert len(rectangle_cuts) == 2
        assert all(item["model_size"] == pytest.approx((item["feature"]["parameters"]["length"], 4))
                   for item in rectangle_cuts)
        d_profile_lengths = [item for item in projection_pages
                             if item["feature"]["feature_id"] == "four-cnc-d-profile-cut"
                             and item.get("sketch_constraint") is None]
        assert len(d_profile_lengths) == 2
        assert all(item["subshape_kind"] == "sketch-arc-cut"
                   and item["model_size"][0] == pytest.approx(10)
                   and item["model_size"][1] > 0 for item in d_profile_lengths)
        d_profile_fig = _draw_step_dimension_page(d_profile_lengths[1], _font(), project, "a" * 64)
        try:
            d_profile_fig.canvas.draw()
            labels = [item.get_text() for item in d_profile_fig.axes[0].texts]
            assert f"STEP 切削宽度 {d_profile_lengths[1]['model_size'][1]:g} mm" in labels
        finally:
            plt.close(d_profile_fig)
        triangle_lengths = [item for item in projection_pages
                            if item["feature"]["feature_id"] == "four-cnc-triangle-cut"
                            and item.get("sketch_constraint") is None]
        assert len(triangle_lengths) == 2
        assert all(item["subshape_kind"] == "sketch-polygon-cut"
                   and item["model_size"] == pytest.approx((10, 6)) for item in triangle_lengths)
        triangle_fig = _draw_step_dimension_page(triangle_lengths[1], _font(), project, "a" * 64)
        try:
            triangle_fig.canvas.draw()
            labels = [item.get_text() for item in triangle_fig.axes[0].texts]
            assert "CNC 三角切口.length 10 ±0.1 mm" in labels
            assert "STEP 切削宽度 6 mm" in labels
        finally:
            plt.close(triangle_fig)
        triangle_edge_lengths = [item for item in projection_pages
                                 if (item.get("sketch_constraint") or {}).get("constraint_id")
                                 == "triangle-bottom-length"]
        assert len(triangle_edge_lengths) == 2
        assert all(item["subshape_kind"] == "sketch-polygon-line-length"
                   and item["model_size"] == pytest.approx((10, 7))
                   for item in triangle_edge_lengths)
        triangle_edge_fig = _draw_step_dimension_page(
            triangle_edge_lengths[1], _font(), project, "a" * 64)
        try:
            triangle_edge_fig.canvas.draw()
            labels = [item.get_text() for item in triangle_edge_fig.axes[0].texts]
            assert any("triangle-bottom-length" in label and "7 ±0.1 mm" in label for label in labels)
            assert "STEP 切削深度 10 mm" in labels
        finally:
            plt.close(triangle_edge_fig)
        polygon_angle_pages = [item for item in projection_pages
                               if (item.get("sketch_constraint") or {}).get("constraint_id")
                               == "polygon-right-angle"]
        assert len(polygon_angle_pages) == 2
        assert all(item["subshape_kind"] == "sketch-polygon-angle"
                   and item["angle_geometry"][3] == pytest.approx(90)
                   for item in polygon_angle_pages)
        polygon_angle_fig = _draw_step_dimension_page(
            polygon_angle_pages[1], _font(), project, "a" * 64)
        try:
            polygon_angle_fig.canvas.draw()
            labels = [item.get_text() for item in polygon_angle_fig.axes[0].texts]
            assert "90° ±1°" in labels
        finally:
            plt.close(polygon_angle_fig)
        polygon_length_pages = [item for item in projection_pages
                                if (item.get("sketch_constraint") or {}).get("constraint_id")
                                == "polygon-bottom-length"]
        assert len(polygon_length_pages) == 2
        assert all(item["subshape_kind"] == "sketch-polygon-line-length"
                   and item["model_size"][0] == pytest.approx(10, abs=1e-4)
                   for item in polygon_length_pages)
        polygon_length_fig = _draw_step_dimension_page(
            polygon_length_pages[1], _font(), project, "a" * 64)
        try:
            polygon_length_fig.canvas.draw()
            labels = [item.get_text() for item in polygon_length_fig.axes[0].texts]
            assert any("polygon-bottom-length" in label and "7 ±0.1 mm" in label for label in labels)
        finally:
            plt.close(polygon_length_fig)
        polygon_distance_pages = [item for item in projection_pages
                                  if (item.get("sketch_constraint") or {}).get("constraint_id")
                                  == "polygon-position"]
        assert len(polygon_distance_pages) == 2
        assert all(item["subshape_kind"] == "sketch-polygon-distance"
                   and math.dist(*item["constraint_points"]) == pytest.approx(4.5, abs=1e-4)
                   for item in polygon_distance_pages)
        polygon_distance_fig = _draw_step_dimension_page(
            polygon_distance_pages[1], _font(), project, "a" * 64)
        try:
            polygon_distance_fig.canvas.draw()
            labels = [item.get_text() for item in polygon_distance_fig.axes[0].texts]
            assert "4.5 ±0.1 mm" in labels
            assert any(item.get_text() == "" and item.arrow_patch is not None
                       for item in polygon_distance_fig.axes[0].texts)
        finally:
            plt.close(polygon_distance_fig)
        polygon_orientation_pages = [item for item in projection_pages
                                     if (item.get("sketch_constraint") or {}).get("constraint_id")
                                     == "polygon-bottom-orientation"]
        assert len(polygon_orientation_pages) == 2
        assert all(item["subshape_kind"] == "sketch-polygon-orientation"
                   and item["orientation_geometry"][4] == pytest.approx(math.radians(30))
                   for item in polygon_orientation_pages)
        polygon_orientation_fig = _draw_step_dimension_page(
            polygon_orientation_pages[1], _font(), project, "a" * 64)
        try:
            polygon_orientation_fig.canvas.draw()
            labels = [item.get_text() for item in polygon_orientation_fig.axes[0].texts]
            assert "30° ±1°" in labels
        finally:
            plt.close(polygon_orientation_fig)
        polygon_cut_length_pages = [item for item in projection_pages
                                    if item["feature"]["feature_id"] == "four-cnc-polygon-angle-cut"
                                    and item.get("sketch_constraint") is None]
        assert len(polygon_cut_length_pages) == 2
        assert all(item["subshape_kind"] == "sketch-polygon-cut"
                   for item in polygon_cut_length_pages)
        capsule_lengths = [item for item in projection_pages
                           if item["feature"]["feature_id"] == "four-cnc-capsule-cut"
                           and item.get("sketch_constraint") is None]
        assert len(capsule_lengths) == 2
        assert all(item["subshape_kind"] == "sketch-capsule-cut"
                   and item["model_size"] == pytest.approx((10, 4)) for item in capsule_lengths)
        circle_lengths = [item for item in projection_pages
                          if item["feature"]["feature_id"] == "four-cnc-multiwire-cut"
                          and item.get("sketch_constraint") is None]
        assert len(circle_lengths) == 2
        assert all(item["subshape_kind"] == "sketch-multiwire-cut"
                   and item["model_size"] == pytest.approx((10, 18)) for item in circle_lengths)
        multiwire_radius_pages = [item for item in projection_pages
                                  if item["annotation"]["annotation_id"] == "four-cnc-multiwire-radius"]
        assert len(multiwire_radius_pages) == 2
        assert all(item["subshape_kind"] == "sketch-arc-radius"
                   and item["radius_geometry"][2] == pytest.approx(2)
                   for item in multiwire_radius_pages)
        multiwire_circle_radius_pages = [item for item in projection_pages
                                         if item["annotation"]["annotation_id"]
                                         == "four-cnc-multiwire-circle-radius"]
        assert len(multiwire_circle_radius_pages) == 2
        multiwire_right_circle_radius_pages = [item for item in projection_pages
                                               if item["annotation"]["annotation_id"]
                                               == "four-cnc-multiwire-right-circle-radius"]
        assert len(multiwire_right_circle_radius_pages) == 2
        all_instances = {item["instance_id"]: item for item in project["instances"]}
        cnc_instances = {key: item for key, item in all_instances.items()
                         if item["definition_id"] == cnc["definition_id"]}
        for pages, entity_id, local_center in (
                (multiwire_circle_radius_pages, "left-circle", (-12, -3, 0)),
                (multiwire_right_circle_radius_pages, "right-circle", (12, 3, 0))):
            assert all(item["subshape_kind"] == "sketch-hole-radius"
                       and item["radius_geometry"][2] == pytest.approx(1.5) for item in pages)
            for item in pages:
                transform = _instance_transform(cnc_instances[item["part"]["part_id"]], all_instances)
                expected_center = _instance_point(local_center, transform)
                assert item["radius_geometry"][:2] == pytest.approx(expected_center[:2])
                cylinder = item["shape"]._geomAdaptor().Cylinder()
                center = cylinder.Axis().Location()
                assert (center.X(), center.Y(), cylinder.Radius()) == pytest.approx(
                    (*expected_center[:2], 1.5))
        multiwire_angle_pages = [item for item in projection_pages
                                 if item["annotation"]["annotation_id"] == "four-cnc-multiwire-arc-angle"]
        assert len(multiwire_angle_pages) == 2
        assert all(item["subshape_kind"] == "sketch-arc-angle"
                   and abs(math.degrees(item["arc_geometry"][4])) == pytest.approx(180)
                   for item in multiwire_angle_pages)
        multiwire_line_pages = [item for item in projection_pages
                                if item["annotation"]["annotation_id"] == "four-cnc-multiwire-triangle-length"]
        assert len(multiwire_line_pages) == 2
        assert all(item["subshape_kind"] == "sketch-polygon-line-length"
                   and item["model_size"] == pytest.approx((10, 3))
                   for item in multiwire_line_pages)
        multiwire_orientation_pages = [item for item in projection_pages
                                       if item["annotation"]["annotation_id"]
                                       == "four-cnc-multiwire-triangle-orientation"]
        assert len(multiwire_orientation_pages) == 2
        assert all(item["subshape_kind"] == "sketch-polygon-orientation"
                   and item["orientation_geometry"][4] == pytest.approx(0)
                   for item in multiwire_orientation_pages)
        multiwire_distance_pages = [item for item in projection_pages
                                    if item["annotation"]["annotation_id"] == "four-cnc-multiwire-triangle-distance"]
        assert len(multiwire_distance_pages) == 2
        assert all(item["subshape_kind"] == "sketch-polygon-distance"
                   and math.dist(*item["constraint_points"]) == pytest.approx(math.sqrt(2.8125))
                   for item in multiwire_distance_pages)
        multiwire_angle_pages = [item for item in projection_pages
                                 if item["annotation"]["annotation_id"] == "four-cnc-multiwire-triangle-angle"]
        assert len(multiwire_angle_pages) == 2
        assert all(item["subshape_kind"] == "sketch-polygon-angle"
                   and item["angle_geometry"][3] == pytest.approx(63.43494882292201)
                   for item in multiwire_angle_pages)
        capsule_fig = _draw_step_dimension_page(capsule_lengths[1], _font(), project, "a" * 64)
        try:
            capsule_fig.canvas.draw()
            labels = [item.get_text() for item in capsule_fig.axes[0].texts]
            assert "CNC 胶囊槽.length 10 ±0.1 mm" in labels
            assert "STEP 切削宽度 4 mm" in labels
        finally:
            plt.close(capsule_fig)
        constraint_projections = [item for item in projection_pages
                                  if (item.get("sketch_constraint") or {}).get("constraint_id")
                                  in ("rect-width", "rect-height")]
        assert len(constraint_projections) == 4
        assert len([item for item in constraint_projections
                    if item["subshape_kind"] == "sketch-rect-profile"]) == 2
        diagonal_lengths = [item for item in constraint_projections
                            if item["subshape_kind"] == "sketch-rect-length"]
        assert len(diagonal_lengths) == 2
        assert all(item["model_size"] == pytest.approx((9 / math.sqrt(2), 9 / math.sqrt(2)))
                   for item in diagonal_lengths)
        assert {round(math.dist(*item["constraint_points"]), 6) for item in diagonal_lengths} == {4, 5}
        annotation_rows = _drawing_annotation_rows(project, projection_status)
        assert any("multiwire-arc-angle" in row[0] and "圆弧角 180 °" in " ".join(row[0].split())
                   for row in annotation_rows)
        assert any("圆弧角 120 °" in " ".join(row[0].split()) for row in annotation_rows)
        orientation_row = next(row for row in annotation_rows
                               if "方向角 180 °" in " ".join(row[0].split()))

        timestamp = "2026-10-21T12:00:00+00:00"

        def store_completed_run(analysis_type, request, result):
            run_id = str(uuid4())
            store.create_analysis_run({
                "run_id": run_id, "project_id": project["id"], "design_version": project["current_version"],
                "status": "running", "request": request, "input_sha256": "a" * 64,
                "material_revisions": {}, "created_at": timestamp, "updated_at": timestamp,
                "analysis_type": analysis_type,
            }, user["id"])
            return store.update_analysis_run(project["id"], run_id, {
                "status": "completed", "input_sha256": "a" * 64, "material_revisions": {},
                "result": result, "error": None, "stale": False, "updated_at": timestamp,
                "analysis_type": analysis_type,
            })

        dynamics = store_completed_run("dynamics", {"duration_s": 0.2, "time_step_s": 0.01}, {
            "trajectory": {"status": "clear", "coverage_complete": True},
        })
        static = store_completed_run("static", {"instance_id": cnc_instance["instance_id"],
                                                  "target_element_size_mm": 4,
                                                  "boundaries": [{"kind": "fixed", "region_id": "support"}]}, {
            "maximum_von_mises_mpa": 2.5, "safety_factor": None,
        })
        assert _same_version_analysis(store, project["id"], project["current_version"], "dynamics")["run_id"] == dynamics["run_id"]
        assert _same_version_analysis(store, project["id"], project["current_version"], "static")["run_id"] == static["run_id"]

        drawing = client.get(f"/api/v1/projects/{project['id']}/export/pdf?version={project['current_version']}&tolerance_mm=0.2")
        assert drawing.status_code == 200, drawing.text
        assert drawing.content.startswith(b"%PDF-")
        (tmp_path / "four-process-arc-radius.pdf").write_bytes(drawing.content)
        dimension_rows, datum_rows = _drawing_schedules(project)
        material_pages = math.ceil(max(0, len(project["geometry"]["parts"]) - 12) / 32)
        expected_pages = (1 + len(details) + len(projection_pages)
                          + max(1, (len(dimension_rows) + 35) // 36)
                          + max(1, (len(datum_rows) + 35) // 36) + material_pages
                          + math.ceil(len(annotation_rows) / 6))
        assert len(re.findall(rb"/Type\s*/Page\b", drawing.content)) == expected_pages


def test_declared_units_override_assumption_and_imported_parts_accept_real_cut_features(tmp_path):
    source_path = tmp_path / "inch.step"
    cq.exporters.export(cq.Workplane("XY").box(25.4, 25.4, 25.4).val(), str(source_path),
                        exportType="STEP", unit="INCH")
    source = source_path.read_bytes()

    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        response = _upload(client, source, "inch.step", unit="FT")
        assert response.status_code == 200, response.text
        project = response.json()
        imported = project["step_imports"][0]
        assert imported["assumed_unit"] == "FT"
        assert imported["source_units"] == ["INCH"]
        assert imported["unit_assumed"] is False
        part = next(item for item in project["part_definitions"] if item["source_has_geometry"])
        box = project["geometry"]["parts"][0]["bbox"]
        assert box["min"] == pytest.approx([-12.7, -12.7, -12.7])
        assert box["max"] == pytest.approx([12.7, 12.7, 12.7])

        sketch = {
            "sketch_id": "through-hole", "name": "通孔", "plane": "XY", "origin": [0, 0, -12.7],
            "entities": [{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": 2,
                          "construction": False}], "constraints": [],
        }
        created = _tool(client, project["id"], "apply_design_changes", 1, {
            "idempotency_key": "add-imported-through-hole",
            "changes": [
                {"tool": "create_sketch", "arguments": {"sketch": sketch}},
                {"tool": "create_feature", "arguments": {"feature": {
                    "feature_id": "through-cut", "name": "贯穿切除", "type": "cut",
                    "parameters": {"sketch_id": "through-hole", "length": 25.4, "reverse": False},
                    "depends_on": [], "target_definition_id": part["definition_id"],
                }}},
            ],
        })
        assert created.status_code == 200, created.text
        updated = created.json()["project"]
        assert updated["current_version"] == 2
        assert updated["geometry"]["exact"]["volume_mm3"] == pytest.approx(
            project["geometry"]["exact"]["volume_mm3"] - 3.141592653589793 * 4 * 25.4, rel=1e-7
        )
        imported_part = next(item for item in updated["geometry"]["parts"] if item["kind"] == "purchased")
        assert "through-cut" in imported_part["feature_ids"]

        entities = []
        for prefix, left, bottom in (("inside", 4, 4), ("outside", 20, 20)):
            points = [[left, bottom], [left + 4, bottom], [left + 4, bottom + 4], [left, bottom + 4]]
            entities.extend({"entity_id": f"{prefix}-{index}", "type": "line",
                             "start": points[index], "end": points[(index + 1) % len(points)]}
                            for index in range(len(points)))
        partial_cut = _tool(client, project["id"], "apply_design_changes", 2, {
            "idempotency_key": "reject-imported-multiwire-cut",
            "changes": [
                {"tool": "create_sketch", "arguments": {"sketch": {
                    "sketch_id": "partial-multi-cut", "name": "部分落在实体外", "plane": "XY",
                    "origin": [0, 0, -12.7], "entities": entities, "constraints": [],
                }}},
                {"tool": "create_feature", "arguments": {"feature": {
                    "feature_id": "partial-multiwire-cut", "name": "双轮廓切除", "type": "cut",
                    "parameters": {"sketch_id": "partial-multi-cut", "length": 25.4, "reverse": False},
                    "depends_on": [], "target_definition_id": part["definition_id"],
                }}},
            ],
        })
        assert partial_cut.status_code == 422, partial_cut.text
        assert partial_cut.json()["detail"]["code"] == "geometry_failure"
        assert client.get(f"/api/v1/projects/{project['id']}").json()["current_version"] == 2


def test_appending_step_creates_one_revision_and_bad_input_keeps_current_version(tmp_path):
    source = _assembly_file(tmp_path / "append.step")
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={}).json()
        store = client.app.state.service.store
        previous_step = (store.artifact_dir(project["id"], 1) / "model.step").read_bytes()

        response = client.post(f"/api/v1/projects/{project['id']}/imports/step?expected_version=1&filename=append.step",
                               content=source, headers={"Content-Type": "application/step"})
        assert response.status_code == 200, response.text
        project = response.json()["project"]
        assert project["current_version"] == 2
        assert project["step_imports"][0]["source_version"] == 2
        assert len(project["geometry"]["parts"]) == 6
        assert (store.artifact_dir(project["id"], 1) / "model.step").read_bytes() == previous_step
        assert (store.artifact_dir(project["id"], 2) / project["step_imports"][0]["file_name"]).read_bytes() == source

        failed = client.post(f"/api/v1/projects/{project['id']}/imports/step?expected_version=2&filename=broken.step",
                            content=b"not a STEP file", headers={"Content-Type": "application/step"})
        assert failed.status_code == 422
        assert client.get(f"/api/v1/projects/{project['id']}").json()["current_version"] == 2
        assert (store.artifact_dir(project["id"], 2) / "model.step").read_bytes() != previous_step


def test_step_upload_and_assembly_resource_limits_are_enforced(tmp_path, monkeypatch):
    async def too_large():
        block = b"x" * (1024 * 1024)
        for _ in range(MAX_STEP_IMPORT_BYTES // len(block) + 1):
            yield block

    with pytest.raises(DesignError, match="最多 50 MB"):
        asyncio.run(_write_step_upload("large.step", too_large(), tmp_path))

    assembly = cq.Assembly(name="Large assembly")
    for index in range(129):
        assembly.add(cq.Workplane("XY").box(1, 1, 1).val(), name=f"Part {index}",
                     loc=cq.Location(cq.Vector(index * 2, 0, 0)))
    with pytest.raises(GeometryFailure, match="at most 128 nodes"):
        _step_nodes(assembly, "too-many")

    monkeypatch.setattr("app.cad._STEP_MAX_FACES", 5)
    one_box = cq.Assembly(name="One box")
    one_box.add(cq.Workplane("XY").box(1, 1, 1).val(), name="Box")
    with pytest.raises(GeometryFailure, match="face count exceeds"):
        _step_nodes(one_box, "too-many-faces")

    root = cq.Assembly(name="Deep leaf")
    root.add(cq.Workplane("XY").box(1, 1, 1).val(), name="Deep part")
    for index in range(33):
        parent = cq.Assembly(name=f"Level {index}")
        parent.add(root)
        root = parent
    with pytest.raises(GeometryFailure, match="nesting exceeds 32 levels"):
        _step_nodes(root, "too-deep")

