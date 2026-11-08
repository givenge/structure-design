"""Real STEP import, hierarchy, unit and versioned-source regressions."""
from sketch_fixtures import authored_arc

import asyncio
import csv
import hashlib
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
from app.drawing import (_arc_bounds, _draw_step_dimension_page, _drawing_annotation_rows,
                         _drawing_schedule_pages, _drawing_schedules,
                         create_drawing_pdf,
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


@pytest.mark.parametrize("feature_type", ["cut", "hole"])
def test_imported_descendant_cut_detail_restores_parent_and_child_poses(tmp_path, feature_type):
    source = _assembly_file(tmp_path / "nested.step", names=("总装", "传动组件", "齿轮", "轴"))
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        uploaded = _upload(client, source, "nested.step")
        assert uploaded.status_code == 200, uploaded.text
        project = uploaded.json()
        definitions = {item["name"]: item for item in project["part_definitions"]}
        instances = {item["name"]: item for item in project["instances"]}
        gear = definitions["齿轮"]
        feature_id = f"nested-through-{feature_type}"
        length_annotation_id = f"nested-{feature_type}-length"
        radius_annotation_id = f"nested-{feature_type}-radius"
        cnc_material = next(item for item in client.get("/api/v1/catalog/materials").json()
                           if item["process"] == "cnc")
        assigned = _tool(client, project["id"], "update_part_manufacturing", project["current_version"], {
            "definition_id": gear["definition_id"], "material_id": cnc_material["material_id"],
        })
        assert assigned.status_code == 200, assigned.text
        project = assigned.json()["project"]
        created = _tool(client, project["id"], "apply_design_changes", project["current_version"], {
            "idempotency_key": "add-nested-through-hole",
            "changes": [
                {"tool": "create_sketch", "arguments": {"sketch": {
                    "sketch_id": "nested-through-hole", "name": "轴孔", "plane": "XY",
                    "origin": [0, 0, -15], "entities": [
                        {"entity_id": "hole", "type": "circle", "center": [0, 0], "radius": 2}],
                    "constraints": [{"constraint_id": "hole-radius", "kind": "radius",
                                     "entity_ids": ["hole"], "value": 2}],
                }}},
                {"tool": "create_feature", "arguments": {"feature": {
                    "feature_id": feature_id, "name": "齿轮轴孔", "type": feature_type,
                    "parameters": {"sketch_id": "nested-through-hole", "length": 30, "reverse": False},
                    "depends_on": [], "target_definition_id": gear["definition_id"],
                }}},
            ],
        })
        assert created.status_code == 200, created.text
        project = created.json()["project"]
        annotation = client.post(f"/api/v1/projects/{project['id']}/drawing-annotations", json={
            "expected_version": project["current_version"],
            "annotation": {"annotation_id": length_annotation_id, "feature_id": feature_id,
                           "parameter": "length", "kind": "linear", "value": 0.1,
                           "source_kind": "user_instruction", "source_reference": "导入件孔深"},
        })
        assert annotation.status_code == 200, annotation.text
        project = annotation.json()
        radius_annotation = client.post(f"/api/v1/projects/{project['id']}/drawing-annotations", json={
            "expected_version": project["current_version"],
            "annotation": {"annotation_id": radius_annotation_id, "sketch_id": "nested-through-hole",
                           "constraint_id": "hole-radius", "kind": "linear", "value": 0.1,
                           "source_kind": "user_instruction", "source_reference": "导入件孔半径"},
        })
        assert radius_annotation.status_code == 200, radius_annotation.text
        project = radius_annotation.json()
        store = client.app.state.service.store
        step_path = store.artifact_dir(project["id"], project["current_version"]) / "model.step"
        shape = cq.importers.importStep(str(step_path)).val()
        assert shape.isValid() and len(shape.Solids()) == 2
        original = next(item for item in _feature_detail_pages(project, shape)
                        if item["feature_id"] == feature_id)
        assert [(view["width"], view["height"]) for view in original["views"]] == pytest.approx(
            [(10, 20), (10, 30)], abs=1e-4)

        parent = _tool(client, project["id"], "update_part_instance_pose", project["current_version"], {
            "instance_id": instances["传动组件"]["instance_id"],
            "pose": {"translation_mm": [100, 0, 0],
                     "rotation_xyzw": [0, 0, math.sin(math.pi / 24), math.cos(math.pi / 24)]},
        })
        assert parent.status_code == 200, parent.text
        parent_project = parent.json()["project"]
        q = math.sin(math.pi / 12) / math.sqrt(2)
        child = _tool(client, project["id"], "update_part_instance_pose", parent_project["current_version"], {
            "instance_id": instances["齿轮"]["instance_id"],
            "pose": {"translation_mm": [8, 3, 4], "rotation_xyzw": [q, q, 0, math.cos(math.pi / 12)]},
        })
        assert child.status_code == 200, child.text
        project = child.json()["project"]
        tilted_path = store.artifact_dir(project["id"], project["current_version"]) / "model.step"
        tilted_shape = cq.importers.importStep(str(tilted_path)).val()
        assert tilted_shape.isValid() and len(tilted_shape.Solids()) == 2
        tilted = next(item for item in _feature_detail_pages(project, tilted_shape)
                      if item["feature_id"] == feature_id)
        assert tilted["location"] == original["location"]
        for original_view, tilted_view in zip(original["views"], tilted["views"]):
            assert (tilted_view["width"], tilted_view["height"]) == pytest.approx(
                (original_view["width"], original_view["height"]), abs=1e-4)
            for axis in (0, 1):
                points = [point[axis] for path in tilted_view["data"]["paths"] for point in path]
                source_points = [point[axis] for path in original_view["data"]["paths"] for point in path]
                assert (min(points), max(points)) == pytest.approx(
                    (min(source_points), max(source_points)), abs=1e-4)
        projections, statuses = _step_dimension_annotations(project, tilted_shape)
        assert statuses == {length_annotation_id: "已唯一映射 1 个同版 STEP 子形状",
                            radius_annotation_id: "已唯一映射 1 个同版 STEP 子形状"}
        assert len(projections) == 2
        by_annotation = {item["annotation"]["annotation_id"]: item for item in projections}
        length_projection = by_annotation[length_annotation_id]
        assert length_projection["subshape_kind"] == "sketch-hole-wall"
        assert length_projection["view_name"].startswith("零件局部坐标 / ")
        assert length_projection["model_size"] == pytest.approx((30, 4), abs=1e-4)
        radius_projection = by_annotation[radius_annotation_id]
        assert radius_projection["subshape_kind"] == "sketch-hole-radius"
        assert radius_projection["view_name"].startswith("零件局部坐标 / ")
        cylinder_faces = [face for face in radius_projection["shape"].Faces()
                          if face.geomType() == "CYLINDER"]
        assert len(cylinder_faces) == 1
        assert cylinder_faces[0]._geomAdaptor().Cylinder().Radius() == pytest.approx(2, abs=1e-4)
        radius_page = _draw_step_dimension_page(
            radius_projection, _font(), project, "a" * 64)
        assert "R2 ±0.1 mm" in [item.get_text() for item in radius_page.axes[0].texts]
        assert any(item.arrow_patch is not None for item in radius_page.axes[0].texts)
        plt.close(radius_page)
        valid_drawing = client.get(
            f"/api/v1/projects/{project['id']}/export/pdf?version={project['current_version']}&tolerance_mm=0.2")
        assert valid_drawing.status_code == 200, valid_drawing.text
        assert valid_drawing.content.startswith(b"%PDF-")
        (tmp_path / f"nested-tilted-{feature_type}-valid-hole.pdf").write_bytes(valid_drawing.content)

        from app.cad import _pose_location
        local_gear = cq.Solid.makeBox(10, 20, 30, cq.Vector(-5, -10, -15)).cut(
            cq.Solid.makeCylinder(2, 30, cq.Vector(0, 0, -15))).clean()
        local_gear = local_gear.cut(cq.Solid.makeCylinder(0.5, 30, cq.Vector(1.8, 0, -15))).clean()
        assert local_gear.isValid() and len(local_gear.Solids()) == 1
        parent_instance = next(item for item in project["instances"]
                               if item["instance_id"] == instances["传动组件"]["instance_id"])
        gear_instance = next(item for item in project["instances"]
                             if item["instance_id"] == instances["齿轮"]["instance_id"])
        gear_location = _pose_location(parent_instance["pose"]) * _pose_location(gear_instance["pose"])
        other_solid = next(solid for solid in tilted_shape.Solids()
                           if solid.Volume() < local_gear.Volume())
        damaged_shape = cq.Compound.makeCompound([local_gear.moved(gear_location), other_solid])
        damaged_step_path = tmp_path / f"nested-tilted-{feature_type}-damaged-hole-wall.step"
        cq.exporters.export(damaged_shape, str(damaged_step_path))
        damaged_step = cq.importers.importStep(str(damaged_step_path)).val()
        assert damaged_step.isValid() and len(damaged_step.Solids()) == 2
        damaged_bbox = local_gear.BoundingBox()
        damaged_step_bbox = damaged_step.BoundingBox()
        damaged_project = {**project, "geometry": {
            **project["geometry"],
            "bounding_box": {"min": [damaged_step_bbox.xmin, damaged_step_bbox.ymin,
                                      damaged_step_bbox.zmin],
                             "max": [damaged_step_bbox.xmax, damaged_step_bbox.ymax,
                                     damaged_step_bbox.zmax]},
            "exact": {**project["geometry"]["exact"], "valid": True,
                      "solid_count": len(damaged_step.Solids()),
                      "volume_mm3": damaged_step.Volume()},
            "parts": [
            ({**part, "volume_mm3": local_gear.Volume(),
             "local_bbox": {"min": [damaged_bbox.xmin, damaged_bbox.ymin, damaged_bbox.zmin],
                            "max": [damaged_bbox.xmax, damaged_bbox.ymax, damaged_bbox.zmax]}}
             if part["part_id"] == instances["齿轮"]["instance_id"] else part)
            for part in project["geometry"]["parts"]
        ]}}
        damaged_projections, damaged_statuses = _step_dimension_annotations(damaged_project, damaged_step)
        assert damaged_projections == []
        assert damaged_statuses == {
            length_annotation_id: "仅参数索引：草图切削不能唯一映射到 STEP 圆柱或多边形直壁",
            radius_annotation_id: "仅参数索引：圆半径、位置和轴向范围不能唯一匹配 STEP 圆柱",
        }
        damaged_pdf = create_drawing_pdf(
            damaged_project, damaged_step_path,
            hashlib.sha256(damaged_step_path.read_bytes()).hexdigest(), 0.2, None, None)
        assert damaged_pdf.startswith(b"%PDF-")
        (tmp_path / f"nested-tilted-{feature_type}-damaged-hole-wall.pdf").write_bytes(damaged_pdf)

        copied = _tool(client, project["id"], "create_part_instance", project["current_version"], {
            "instance_id": "gear-copy", "definition_id": gear["definition_id"], "name": "齿轮副本",
            "parent_instance_id": instances["传动组件"]["instance_id"],
            "pose": {"translation_mm": [35, 3, 4], "rotation_xyzw": [q, q, 0, math.cos(math.pi / 12)]},
        })
        assert copied.status_code == 200, copied.text
        project = copied.json()["project"]
        copied_path = store.artifact_dir(project["id"], project["current_version"]) / "model.step"
        copied_shape = cq.importers.importStep(str(copied_path)).val()
        assert copied_shape.isValid() and len(copied_shape.Solids()) == 3
        copied_projections, copied_statuses = _step_dimension_annotations(project, copied_shape)
        assert copied_statuses == {length_annotation_id: "已唯一映射 2 个同版 STEP 子形状",
                                   radius_annotation_id: "已唯一映射 2 个同版 STEP 子形状"}
        assert len(copied_projections) == 4
        for annotation_id in (length_annotation_id, radius_annotation_id):
            assert {item["part"]["part_id"] for item in copied_projections
                    if item["annotation"]["annotation_id"] == annotation_id} == {
                instances["齿轮"]["instance_id"], "gear-copy",
            }
        assert all(item["view_name"].startswith("零件局部坐标 / ") for item in copied_projections)

        overlap = _tool(client, project["id"], "create_part_instance", project["current_version"], {
            "instance_id": "gear-overlap", "definition_id": gear["definition_id"], "name": "重合齿轮",
            "parent_instance_id": instances["传动组件"]["instance_id"],
            "pose": {"translation_mm": [8, 3, 4], "rotation_xyzw": [q, q, 0, math.cos(math.pi / 12)]},
        })
        assert overlap.status_code == 200, overlap.text
        project = overlap.json()["project"]
        overlap_path = store.artifact_dir(project["id"], project["current_version"]) / "model.step"
        overlap_shape = cq.importers.importStep(str(overlap_path)).val()
        assert overlap_shape.isValid() and len(overlap_shape.Solids()) == 4
        overlap_projections, overlap_statuses = _step_dimension_annotations(project, overlap_shape)
        assert overlap_projections == []
        assert overlap_statuses == {length_annotation_id: "仅参数索引：STEP 子形状匹配不唯一",
                                    radius_annotation_id: "仅参数索引：STEP 子形状匹配不唯一"}
        drawing = client.get(
            f"/api/v1/projects/{project['id']}/export/pdf?version={project['current_version']}&tolerance_mm=0.2")
        assert drawing.status_code == 200, drawing.text
        assert drawing.content.startswith(b"%PDF-")
        (tmp_path / "nested-tilted-local-detail.pdf").write_bytes(drawing.content)


@pytest.mark.parametrize(("feature_type", "profile_kind"), [
    ("cut", "circle"), ("hole", "circle"), ("cut", "arc_chord"), ("cut", "polygon"),
    ("cut", "capsule"), ("cut", "multi_circle"), ("cut", "mixed_multiwire"),
    ("cut", "multiwire_arc"), ("cut", "multiwire_double_arc"),
    ("cut", "multiwire_coaxial_arc"), ("cut", "multiwire_near_coaxial_arc"),
    ("cut", "multiwire_near_planar_walls"),
    ("cut", "multiwire_ambiguous_trim"),
    ("cut", "multiwire_segmented_arc"),
    ("cut", "shared_arc_connected_wire"),
])
@pytest.mark.parametrize("plane", ["XZ", "YZ"])
def test_non_xy_sketch_dimensions_map_to_step_faces(
        tmp_path, feature_type, profile_kind, plane):
    source = _assembly_file(tmp_path / "xz-sketch.step", names=("总装", "传动组件", "齿轮", "轴"))
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        user = login(client)
        uploaded = _upload(client, source, "xz-sketch.step")
        assert uploaded.status_code == 200, uploaded.text
        project = uploaded.json()
        gear = next(item for item in project["part_definitions"] if item["name"] == "齿轮")
        cnc_material = next(item for item in client.get("/api/v1/catalog/materials").json()
                            if item["process"] == "cnc")
        assigned = _tool(client, project["id"], "update_part_manufacturing", project["current_version"], {
            "definition_id": gear["definition_id"], "material_id": cnc_material["material_id"],
        })
        assert assigned.status_code == 200, assigned.text
        project = assigned.json()["project"]
        volume_before_feature = project["geometry"]["exact"]["volume_mm3"]
        feature_id = f"{plane.lower()}-{profile_kind}-{feature_type}"
        sketch_id = f"{feature_id}-profile"
        origin, cut_length = ([0, 10, 0], 20) if plane == "XZ" else ([-5, 0, 0], 10)
        if profile_kind == "circle":
            entities = [{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": 2}]
            constraints = [{"constraint_id": "xz-circle-radius", "kind": "radius",
                            "entity_ids": ["circle"], "value": 2}]
            dimension_annotations = [{"annotation_id": "xz-circle-radius", "sketch_id": sketch_id,
                                      "constraint_id": "xz-circle-radius", "kind": "linear", "value": 0.1,
                                      "source_kind": "user_instruction", "source_reference": f"{plane} 孔半径"}]
        elif profile_kind == "arc_chord":
            half_chord = 3 * math.cos(math.pi / 6)
            entities = [
                authored_arc({"entity_id": "arc", "type": "arc", "start": [half_chord, 1.5],
                 "through": [0, 3], "end": [-half_chord, 1.5]}),
                {"entity_id": "chord", "type": "line", "start": [-half_chord, 1.5],
                 "end": [half_chord, 1.5]},
            ]
            constraints = [
                {"constraint_id": "xz-arc-radius", "kind": "radius", "entity_ids": ["arc"], "value": 3},
                {"constraint_id": "xz-arc-angle", "kind": "arc_angle", "entity_ids": ["arc"], "value": 120},
                {"constraint_id": "xz-join-a", "kind": "coincident", "entity_ids": ["arc", "chord"]},
                {"constraint_id": "xz-join-b", "kind": "coincident", "entity_ids": ["chord", "arc"]},
            ]
            dimension_annotations = [
                {"annotation_id": "xz-arc-radius", "sketch_id": sketch_id,
                 "constraint_id": "xz-arc-radius", "kind": "linear", "value": 0.1,
                 "source_kind": "user_instruction", "source_reference": f"{plane} 圆弧半径"},
                {"annotation_id": "xz-arc-angle", "sketch_id": sketch_id,
                 "constraint_id": "xz-arc-angle", "kind": "angular", "value": 1,
                 "source_kind": "user_instruction", "source_reference": f"{plane} 圆弧角"},
            ]
        elif profile_kind == "capsule":
            entities = [
                {"entity_id": "capsule-top", "type": "line", "start": [-1, -5], "end": [1, -5]},
                authored_arc({"entity_id": "capsule-right", "type": "arc", "start": [1, -5],
                 "through": [3, -7], "end": [1, -9]}),
                {"entity_id": "capsule-bottom", "type": "line", "start": [1, -9], "end": [-1, -9]},
                authored_arc({"entity_id": "capsule-left", "type": "arc", "start": [-1, -9],
                 "through": [-3, -7], "end": [-1, -5]}),
            ]
            constraints = [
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
            ]
            dimension_annotations = []
        elif profile_kind == "multi_circle":
            entities = [{"entity_id": f"circle-{index}", "type": "circle",
                         "center": [x, 0], "radius": 1}
                        for index, x in enumerate((-2, 2))]
            constraints = []
            dimension_annotations = []
        elif profile_kind == "multiwire_arc":
            half_chord = 3 * math.cos(math.pi / 6)
            entities = [
                authored_arc({"entity_id": "arc", "type": "arc", "start": [half_chord, 1.5],
                 "through": [0, 3], "end": [-half_chord, 1.5]}),
                {"entity_id": "chord", "type": "line", "start": [-half_chord, 1.5],
                 "end": [half_chord, 1.5]},
                {"entity_id": "circle", "type": "circle", "center": [0, -3], "radius": 1},
            ]
            constraints = [
                {"constraint_id": "arc-radius", "kind": "radius", "entity_ids": ["arc"], "value": 3},
                {"constraint_id": "arc-angle", "kind": "arc_angle", "entity_ids": ["arc"], "value": 120},
                {"constraint_id": "arc-chord-start", "kind": "coincident",
                 "entity_ids": ["arc", "chord"]},
                {"constraint_id": "arc-chord-end", "kind": "coincident",
                 "entity_ids": ["chord", "arc"]},
            ]
            dimension_annotations = [
                {"annotation_id": f"{plane.lower()}-multiwire-arc-radius", "sketch_id": sketch_id,
                 "constraint_id": "arc-radius", "kind": "linear", "value": 0.1,
                 "source_kind": "user_instruction", "source_reference": f"{plane} 多 wire 圆弧半径"},
                {"annotation_id": f"{plane.lower()}-multiwire-arc-angle", "sketch_id": sketch_id,
                 "constraint_id": "arc-angle", "kind": "angular", "value": 1,
                 "source_kind": "user_instruction", "source_reference": f"{plane} 多 wire 圆弧角"},
            ]
        elif profile_kind == "multiwire_double_arc":
            radius = 2.5
            half_chord = radius * math.cos(math.pi / 6)
            entities, constraints = [], []
            for index, center_x in enumerate((-2.55, 2.55)):
                arc_id, chord_id = f"arc-{index}", f"chord-{index}"
                entities.extend([
                    authored_arc({"entity_id": arc_id, "type": "arc",
                     "start": [center_x + half_chord, radius / 2],
                     "through": [center_x, radius],
                     "end": [center_x - half_chord, radius / 2]}),
                    {"entity_id": chord_id, "type": "line",
                     "start": [center_x - half_chord, radius / 2],
                     "end": [center_x + half_chord, radius / 2]},
                ])
                constraints.extend([
                    {"constraint_id": f"{arc_id}-radius", "kind": "radius",
                     "entity_ids": [arc_id], "value": radius},
                    {"constraint_id": f"{arc_id}-angle", "kind": "arc_angle",
                     "entity_ids": [arc_id], "value": 120},
                    {"constraint_id": f"{arc_id}-start", "kind": "coincident",
                     "entity_ids": [arc_id, chord_id]},
                    {"constraint_id": f"{arc_id}-end", "kind": "coincident",
                     "entity_ids": [chord_id, arc_id]},
                ])
            dimension_annotations = []
        elif profile_kind == "multiwire_coaxial_arc":
            def point(degrees):
                angle = math.radians(degrees)
                return [3 * math.cos(angle), 3 * math.sin(angle)]

            entities, constraints = [], []
            for index, start_degrees in enumerate((30, 150)):
                arc_id, chord_id = f"arc-{index}", f"chord-{index}"
                entities.extend([
                    authored_arc({"entity_id": arc_id, "type": "arc", "start": point(start_degrees),
                     "through": point(start_degrees + 30), "end": point(start_degrees + 60)}),
                    {"entity_id": chord_id, "type": "line", "start": point(start_degrees + 60),
                     "end": point(start_degrees)},
                ])
                constraints.extend([
                    {"constraint_id": f"fixed-{arc_id}", "kind": "fixed", "entity_ids": [arc_id]},
                    {"constraint_id": f"fixed-{chord_id}", "kind": "fixed", "entity_ids": [chord_id]},
                ])
            dimension_annotations = []
        elif profile_kind == "multiwire_near_coaxial_arc":
            def point(degrees, radius):
                angle = math.radians(degrees)
                return [radius * math.cos(angle), radius * math.sin(angle)]

            entities, constraints = [], []
            for index, (start_degrees, radius) in enumerate(((30, 3), (150, 3.000001))):
                arc_id, chord_id = f"near-arc-{index}", f"near-chord-{index}"
                entities.extend([
                    authored_arc({"entity_id": arc_id, "type": "arc", "start": point(start_degrees, radius),
                     "through": point(start_degrees + 30, radius),
                     "end": point(start_degrees + 60, radius)}),
                    {"entity_id": chord_id, "type": "line",
                     "start": point(start_degrees + 60, radius),
                     "end": point(start_degrees, radius)},
                ])
                constraints.extend([
                    {"constraint_id": f"fixed-{arc_id}", "kind": "fixed", "entity_ids": [arc_id]},
                    {"constraint_id": f"fixed-{chord_id}", "kind": "fixed", "entity_ids": [chord_id]},
                ])
            dimension_annotations = []
        elif profile_kind == "multiwire_near_planar_walls":
            width, height, gap = 2.0, 5e-5, 2e-5
            entities, constraints = [], []
            for index, bottom in enumerate((0.0, height + gap)):
                points = ((0, bottom), (width, bottom), (width, bottom + height),
                          (0, bottom + height))
                for edge_index, start_point in enumerate(points):
                    entity_id = f"wire-{index}-edge-{edge_index}"
                    entities.append({"entity_id": entity_id, "type": "line",
                                     "start": list(start_point),
                                     "end": list(points[(edge_index + 1) % len(points)])})
                    constraints.append({"constraint_id": f"fixed-{entity_id}", "kind": "fixed",
                                       "entity_ids": [entity_id]})
            dimension_annotations = []
        elif profile_kind == "multiwire_ambiguous_trim":
            start, sweep = 0.3, 0.05

            def point(angle, radius):
                return [radius * math.cos(angle), radius * math.sin(angle)]

            entities, constraints = [], []
            for index, (inner_radius, outer_radius) in enumerate(
                    ((1.0, 1.00003), (1.000032, 1.000062))):
                inner, outer = f"inner-{index}", f"outer-{index}"
                end, beginning = f"end-{index}", f"beginning-{index}"
                entities.extend([
                    authored_arc({"entity_id": inner, "type": "arc", "start": point(start, inner_radius),
                     "through": point(start + sweep / 2, inner_radius),
                     "end": point(start + sweep, inner_radius)}),
                    authored_arc({"entity_id": outer, "type": "arc", "start": point(start + sweep, outer_radius),
                     "through": point(start + sweep / 2, outer_radius), "end": point(start, outer_radius)}),
                    {"entity_id": end, "type": "line", "start": point(start + sweep, inner_radius),
                     "end": point(start + sweep, outer_radius)},
                    {"entity_id": beginning, "type": "line", "start": point(start, outer_radius),
                     "end": point(start, inner_radius)},
                ])
                constraints.extend({"constraint_id": f"fixed-{entity['entity_id']}", "kind": "fixed",
                                    "entity_ids": [entity["entity_id"]]} for entity in entities[-4:])
            dimension_annotations = []
        elif profile_kind == "multiwire_segmented_arc":
            def point(degrees, radius=3):
                angle = math.radians(degrees)
                return [radius * math.cos(angle), radius * math.sin(angle)]

            entities = [
                authored_arc({"entity_id": "arc-first", "type": "arc", "start": point(30),
                 "through": point(60), "end": point(90)}),
                authored_arc({"entity_id": "arc-second", "type": "arc", "start": point(90),
                 "through": point(120), "end": point(150)}),
                {"entity_id": "chord", "type": "line", "start": point(150), "end": point(30)},
                {"entity_id": "circle", "type": "circle", "center": [0, -3], "radius": 1},
            ]
            constraints = [{"constraint_id": f"fixed-{entity['entity_id']}", "kind": "fixed",
                            "entity_ids": [entity["entity_id"]]} for entity in entities]
            dimension_annotations = []
        elif profile_kind == "shared_arc_connected_wire":
            def point(degrees, radius):
                angle = math.radians(degrees)
                return [radius * math.cos(angle), radius * math.sin(angle)]

            entities = [
                authored_arc({"entity_id": "inner-a", "type": "arc", "start": point(30, 3),
                 "through": point(90, 3), "end": point(150, 3)}),
                {"entity_id": "chord-a", "type": "line", "start": point(150, 3),
                 "end": point(30, 3)},
                authored_arc({"entity_id": "inner-b", "type": "arc", "start": point(150, 3),
                 "through": point(90, 3), "end": point(30, 3)}),
                {"entity_id": "radial-start", "type": "line", "start": point(30, 3),
                 "end": point(30, 5)},
                authored_arc({"entity_id": "outer-b", "type": "arc", "start": point(30, 5),
                 "through": point(90, 5), "end": point(150, 5)}),
                {"entity_id": "radial-end", "type": "line", "start": point(150, 5),
                 "end": point(150, 3)},
            ]
            constraints = [{"constraint_id": f"fixed-{entity['entity_id']}", "kind": "fixed",
                            "entity_ids": [entity["entity_id"]]} for entity in entities]
            dimension_annotations = []
        elif profile_kind == "mixed_multiwire":
            points = [(2, -1), (4, -1), (3, 1)]
            entities = [{"entity_id": "circle", "type": "circle", "center": [-2, 0], "radius": 1}]
            entities.extend({"entity_id": f"edge-{index}", "type": "line",
                             "start": list(points[index]), "end": list(points[(index + 1) % len(points)])}
                            for index in range(len(points)))
            constraints = [{"constraint_id": f"fixed-{entity['entity_id']}", "kind": "fixed",
                            "entity_ids": [entity["entity_id"]]} for entity in entities]
            constraints.append({"constraint_id": "triangle-edge-length", "kind": "length",
                                "entity_ids": ["edge-0"], "value": 2})
            constraints.append({"constraint_id": "triangle-edge-orientation", "kind": "orientation",
                                "entity_ids": ["edge-0"], "value": 0})
            dimension_annotations = [{"annotation_id": f"{plane.lower()}-multiwire-line-length",
                                      "sketch_id": sketch_id, "constraint_id": "triangle-edge-length",
                                      "kind": "linear", "value": 0.1,
                                      "source_kind": "user_instruction",
                                      "source_reference": f"{plane} 多 wire 直边长度"}]
            dimension_annotations.append({"annotation_id": f"{plane.lower()}-multiwire-line-orientation",
                                          "sketch_id": sketch_id,
                                          "constraint_id": "triangle-edge-orientation",
                                          "kind": "angular", "value": 1,
                                          "source_kind": "user_instruction",
                                          "source_reference": f"{plane} 多 wire 直边方向角"})
        else:
            points = [(-3, -3), (3, -3), (0, 3)]
            entities = [{"entity_id": f"edge-{index}", "type": "line",
                         "start": list(points[index]), "end": list(points[(index + 1) % len(points)])}
                        for index in range(len(points))]
            constraints = [{"constraint_id": "non-xy-edge-length", "kind": "length",
                            "entity_ids": ["edge-0"], "value": 6}]
            dimension_annotations = [{"annotation_id": f"{plane.lower()}-edge-length",
                                      "sketch_id": sketch_id, "constraint_id": "non-xy-edge-length",
                                      "kind": "linear", "value": 0.1,
                                      "source_kind": "user_instruction",
                                      "source_reference": f"{plane} 三角形单边长度"}]
        depth_annotation = {"annotation_id": f"{feature_id}-depth", "feature_id": feature_id,
                            "parameter": "length", "kind": "linear", "value": 0.1,
                            "source_kind": "user_instruction", "source_reference": f"{plane} 孔深"}
        dimension_annotations.insert(0, depth_annotation)
        created = _tool(client, project["id"], "apply_design_changes", project["current_version"], {
            "idempotency_key": f"add-{feature_id}",
            "changes": [
                {"tool": "create_sketch", "arguments": {"sketch": {
                    "sketch_id": sketch_id, "name": f"{plane} 草图", "plane": plane,
                    "origin": origin, "entities": entities, "constraints": constraints,
                }}},
                {"tool": "create_feature", "arguments": {"feature": {
                    "feature_id": feature_id, "name": f"{plane} 草图切削", "type": feature_type,
                    "parameters": {"sketch_id": sketch_id, "length": cut_length, "reverse": False},
                    "depends_on": [], "target_definition_id": gear["definition_id"],
                }}},
            ],
        })
        assert created.status_code == 200, created.text
        project = created.json()["project"]
        if profile_kind == "multiwire_near_planar_walls":
            assert project["geometry"]["exact"]["volume_mm3"] < volume_before_feature
        if profile_kind == "shared_arc_connected_wire":
            from app.sketch_solver import solve_sketch
            sketch = next(item for item in project["sketches"] if item["sketch_id"] == sketch_id)
            report, wires = solve_sketch(sketch, return_wires=True)
            assert report["closed_wire_count"] == len(wires) == 1, report
        for annotation in dimension_annotations:
            response = client.post(f"/api/v1/projects/{project['id']}/drawing-annotations", json={
                "expected_version": project["current_version"], "annotation": annotation,
            })
            assert response.status_code == 200, response.text
            project = response.json()
        if profile_kind in ("circle", "arc_chord", "polygon", "capsule", "multi_circle",
                            "mixed_multiwire", "multiwire_arc", "multiwire_near_planar_walls",
                            "multiwire_segmented_arc", "rectangle"):
            gear_instance = next(item for item in project["instances"]
                                 if item["definition_id"] == gear["definition_id"])
            child_angle = math.pi / 6
            if plane == "YZ" and profile_kind == "arc_chord":
                parent_instance = next(item for item in project["instances"]
                                       if item["instance_id"] == gear_instance["parent_instance_id"])
                parent_rotation = math.sin(math.pi / 24)
                rotated_parent = _tool(client, project["id"], "update_part_instance_pose",
                                       project["current_version"], {
                    "instance_id": parent_instance["instance_id"],
                    "pose": {"translation_mm": parent_instance["pose"]["translation_mm"],
                             "rotation_xyzw": [0, 0, parent_rotation, math.cos(math.pi / 24)]},
                })
                assert rotated_parent.status_code == 200, rotated_parent.text
                project = rotated_parent.json()["project"]
                gear_instance = next(item for item in project["instances"]
                                     if item["definition_id"] == gear["definition_id"])
                child_angle = math.pi / 12
            q = math.sin(child_angle / 2)
            rotated = _tool(client, project["id"], "update_part_instance_pose", project["current_version"], {
                "instance_id": gear_instance["instance_id"],
                "pose": {"translation_mm": gear_instance["pose"]["translation_mm"],
                         "rotation_xyzw": [0, 0, q, math.cos(child_angle / 2)]},
            })
            assert rotated.status_code == 200, rotated.text
            project = rotated.json()["project"]

        store = client.app.state.service.store
        step_path = store.artifact_dir(project["id"], project["current_version"]) / "model.step"
        step_shape = cq.importers.importStep(str(step_path)).val()
        assert step_shape.isValid() and len(step_shape.Solids()) == 2
        if profile_kind == "multiwire_near_planar_walls":
            wall_faces = [face for face in step_shape.Faces()
                          if face.geomType() == "PLANE"
                          and math.isclose(face.Area(), cut_length * 2, rel_tol=1e-7, abs_tol=1e-4)
                          and face.BoundingBox().zmax - face.BoundingBox().zmin < 1e-6]
            levels = [face.BoundingBox().zmin for face in wall_faces]
            assert len(levels) >= 3
            assert max(sum(abs(level - candidate) < 1e-4 for candidate in levels)
                       for level in levels) >= 2
            bounds = [(box.xmin, box.ymin, box.zmin, box.xmax, box.ymax, box.zmax)
                      for box in (face.BoundingBox() for face in wall_faces)]
            normals = [face.normalAt().toTuple() for face in wall_faces]
            assert any(all(abs(a - b) < 1e-4 for a, b in zip(bounds[first], bounds[second]))
                       and abs(abs(sum(a * b for a, b in zip(normals[first], normals[second]))) - 1) < 1e-7
                       for first in range(len(wall_faces)) for second in range(first + 1, len(wall_faces)))
        if profile_kind == "multiwire_ambiguous_trim":
            arc_faces = [face for face in step_shape.Faces()
                         if face.geomType() == "CYLINDER"
                         and 0.9999 <= face._geomAdaptor().Cylinder().Radius() <= 1.0001]
            radii = [face._geomAdaptor().Cylinder().Radius() for face in arc_faces]
            assert len(arc_faces) == 4
            assert max(radii) - min(radii) < 1e-4
            assert max(face.Area() for face in arc_faces) - min(face.Area() for face in arc_faces) < 1e-4
            boxes = [face.BoundingBox() for face in arc_faces]
            bounds = [(box.xmin, box.ymin, box.zmin, box.xmax, box.ymax, box.zmax) for box in boxes]
            assert all(max(values) - min(values) < 1e-4 for values in zip(*bounds))
            cylinders = [face._geomAdaptor().Cylinder() for face in arc_faces]
            axis = cylinders[0].Axis().Direction().Coord()
            assert all(abs(abs(sum(a * b for a, b in zip(axis, cylinder.Axis().Direction().Coord()))) - 1)
                       < 1e-7 for cylinder in cylinders)
            locations = [cylinder.Axis().Location().Coord() for cylinder in cylinders]
            for location in locations[1:]:
                delta = tuple(value - origin for value, origin in zip(location, locations[0]))
                axial = sum(a * b for a, b in zip(delta, axis))
                assert math.sqrt(max(0, sum(value * value for value in delta) - axial * axial)) < 1e-4
        projections, statuses = _step_dimension_annotations(project, step_shape)
        annotation_ids = {item["annotation_id"] for item in dimension_annotations}
        assert set(statuses) == annotation_ids
        if profile_kind == "circle":
            assert len(projections) == 2, statuses
            assert set(statuses.values()) == {"已唯一映射 1 个同版 STEP 子形状"}
            by_annotation = {item["annotation"]["annotation_id"]: item for item in projections}
            assert by_annotation[depth_annotation["annotation_id"]]["subshape_kind"] == "sketch-hole-wall"
            assert by_annotation[depth_annotation["annotation_id"]]["model_size"] == pytest.approx(
                (cut_length, 4))
            radius_projection = by_annotation[dimension_annotations[1]["annotation_id"]]
            assert radius_projection["subshape_kind"] == "sketch-hole-radius"
            assert radius_projection["model_size"] == pytest.approx((4, 4))
            assert radius_projection["view_name"].startswith("沿切削轴 / ")
        elif profile_kind == "arc_chord":
            assert len(projections) == 3, statuses
            assert set(statuses.values()) == {"已唯一映射 1 个同版 STEP 子形状"}
            by_annotation = {item["annotation"]["annotation_id"]: item for item in projections}
            depth_projection = by_annotation[depth_annotation["annotation_id"]]
            assert depth_projection["subshape_kind"] == "sketch-arc-cut"
            radius_projection = by_annotation[dimension_annotations[1]["annotation_id"]]
            assert radius_projection["subshape_kind"] == "sketch-arc-radius"
            arc_geometry = by_annotation[dimension_annotations[2]["annotation_id"]]["arc_geometry"]
            bounds = _arc_bounds(*arc_geometry)
            arc_size = (bounds[2] - bounds[0], bounds[3] - bounds[1])
            assert radius_projection["model_size"] == pytest.approx(arc_size)
            assert depth_projection["model_size"] == pytest.approx((cut_length, arc_size[1]))
            assert radius_projection["view_name"] == f"沿切削轴 / {plane} 草图圆弧半径"
            angle_projection = by_annotation[dimension_annotations[2]["annotation_id"]]
            assert angle_projection["subshape_kind"] == "sketch-arc-angle"
            assert angle_projection["view_name"] == f"沿切削轴 / {plane} 草图圆弧角度"
        elif profile_kind == "polygon":
            assert len(projections) == 2, statuses
            assert set(statuses.values()) == {"已唯一映射 1 个同版 STEP 子形状"}
            by_annotation = {item["annotation"]["annotation_id"]: item for item in projections}
            depth_projection = by_annotation[depth_annotation["annotation_id"]]
            assert depth_projection["subshape_kind"] == "sketch-polygon-cut"
            assert depth_projection["model_size"] == pytest.approx((cut_length, 6))
            assert depth_projection["view_name"] == f"沿切削轴 / {plane} 多边形切削壁"
            edge_projection = by_annotation[f"{plane.lower()}-edge-length"]
            assert edge_projection["subshape_kind"] == "sketch-polygon-line-length"
            assert edge_projection["model_size"] == pytest.approx((cut_length, 6))
            assert edge_projection["view_name"] == f"沿切削轴 / {plane} 多边形单边长度"
        elif profile_kind == "multi_circle":
            assert len(projections) == 1, statuses
            assert set(statuses.values()) == {"已唯一映射 1 个同版 STEP 子形状"}
            assert projections[0]["subshape_kind"] == "sketch-multiwire-cut"
            assert projections[0]["model_size"] == pytest.approx((cut_length, 6))
            assert projections[0]["view_name"] == f"沿切削轴 / {plane} 多轮廓切削壁"
            assert len(projections[0]["shape"].Faces()) == 2
            assert all(face.geomType() == "CYLINDER" for face in projections[0]["shape"].Faces())
        elif profile_kind == "multiwire_arc":
            assert len(projections) == 3, statuses
            assert set(statuses.values()) == {"已唯一映射 1 个同版 STEP 子形状"}
            by_annotation = {item["annotation"]["annotation_id"]: item for item in projections}
            depth_projection = by_annotation[depth_annotation["annotation_id"]]
            assert depth_projection["subshape_kind"] == "sketch-multiwire-cut"
            assert depth_projection["model_size"] == pytest.approx((cut_length, 7), abs=1e-3)
            assert depth_projection["view_name"] == f"沿切削轴 / {plane} 多轮廓切削壁"
            radius_projection = by_annotation[f"{plane.lower()}-multiwire-arc-radius"]
            assert radius_projection["subshape_kind"] == "sketch-arc-radius"
            assert radius_projection["radius_geometry"][2] == pytest.approx(3)
            assert radius_projection["view_name"] == f"沿切削轴 / {plane} 草图圆弧半径"
            angle_projection = by_annotation[f"{plane.lower()}-multiwire-arc-angle"]
            assert angle_projection["subshape_kind"] == "sketch-arc-angle"
            assert abs(math.degrees(angle_projection["arc_geometry"][4])) == pytest.approx(120)
            assert angle_projection["view_name"] == f"沿切削轴 / {plane} 草图圆弧角度"
            faces = depth_projection["shape"].Faces()
            assert len(faces) == 3
            assert sum(face.geomType() == "CYLINDER" for face in faces) == 2
            assert sum(face.geomType() == "PLANE" for face in faces) == 1
        elif profile_kind == "multiwire_double_arc":
            assert len(projections) == 1, statuses
            assert set(statuses.values()) == {"已唯一映射 1 个同版 STEP 子形状"}
            assert projections[0]["subshape_kind"] == "sketch-multiwire-cut"
            expected_width = 5.1 + 2 * 2.5 * math.cos(math.pi / 6)
            assert projections[0]["model_size"] == pytest.approx((cut_length, expected_width), abs=0.05)
            assert projections[0]["view_name"] == f"沿切削轴 / {plane} 多轮廓切削壁"
            faces = projections[0]["shape"].Faces()
            assert len(faces) == 4
            assert sum(face.geomType() == "CYLINDER" for face in faces) == 2
            assert sum(face.geomType() == "PLANE" for face in faces) == 2
        elif profile_kind == "multiwire_coaxial_arc":
            assert len(projections) == 1, statuses
            assert set(statuses.values()) == {"已唯一映射 1 个同版 STEP 子形状"}
            assert projections[0]["subshape_kind"] == "sketch-multiwire-cut"
            assert projections[0]["model_size"] == pytest.approx(
                (cut_length, 3 * (1 + math.cos(math.pi / 6))), abs=0.05)
            assert projections[0]["view_name"] == f"沿切削轴 / {plane} 多轮廓切削壁"
            faces = projections[0]["shape"].Faces()
            cylinders = [face for face in faces if face.geomType() == "CYLINDER"]
            assert len(faces) == 4 and len(cylinders) == 2
            assert sum(face.geomType() == "PLANE" for face in faces) == 2
            cylinder_data = [face._geomAdaptor().Cylinder() for face in cylinders]
            assert [item.Radius() for item in cylinder_data] == pytest.approx((3, 3), abs=1e-4)
            first_axis, second_axis = (item.Axis() for item in cylinder_data)
            direction = first_axis.Direction().Coord()
            assert abs(sum(a * b for a, b in zip(direction, second_axis.Direction().Coord()))) == pytest.approx(1)
            offset = tuple(b - a for a, b in zip(first_axis.Location().Coord(), second_axis.Location().Coord()))
            axial = sum(a * b for a, b in zip(offset, direction))
            radial = math.sqrt(max(0, sum(value * value for value in offset) - axial * axial))
            assert radial <= 1e-4
            assert [face.Area() for face in cylinders] == pytest.approx((math.pi * cut_length,) * 2, abs=1e-3)
        elif profile_kind == "multiwire_near_coaxial_arc":
            cylinders = [face for face in step_shape.Faces()
                         if face.geomType() == "CYLINDER"
                         and 2.9999 <= face._geomAdaptor().Cylinder().Radius() <= 3.0001]
            assert len(cylinders) == 2
            assert abs(cylinders[0]._geomAdaptor().Cylinder().Radius()
                       - cylinders[1]._geomAdaptor().Cylinder().Radius()) == pytest.approx(1e-6, abs=2e-7)
            assert abs(cylinders[0].Area() - cylinders[1].Area()) < 1e-4
            assert len(projections) == 1, statuses
            assert statuses == {depth_annotation["annotation_id"]: "已唯一映射 1 个同版 STEP 子形状"}
            assert projections[0]["subshape_kind"] == "sketch-multiwire-cut"
            assert len(projections[0]["shape"].Faces()) == 4
            assert sum(face.geomType() == "CYLINDER" for face in projections[0]["shape"].Faces()) == 2
            assert sum(face.geomType() == "PLANE" for face in projections[0]["shape"].Faces()) == 2
        elif profile_kind == "multiwire_ambiguous_trim":
            assert projections == [], statuses
            assert statuses == {depth_annotation["annotation_id"]:
                                "仅参数索引：多 wire 轮廓不能逐边唯一映射到 STEP 侧壁"}
        elif profile_kind == "multiwire_near_planar_walls":
            assert projections == [], statuses
            assert statuses == {depth_annotation["annotation_id"]:
                                "仅参数索引：多 wire 轮廓不能逐边唯一映射到 STEP 侧壁"}
        elif profile_kind == "multiwire_segmented_arc":
            assert len(projections) == 1, statuses
            assert set(statuses.values()) == {"已唯一映射 1 个同版 STEP 子形状"}
            assert projections[0]["subshape_kind"] == "sketch-multiwire-cut"
            assert projections[0]["model_size"] == pytest.approx((cut_length, 7), abs=1e-3)
            assert projections[0]["view_name"] == f"沿切削轴 / {plane} 多轮廓切削壁"
            faces = projections[0]["shape"].Faces()
            assert len(faces) == 3
            assert sum(face.geomType() == "CYLINDER" for face in faces) == 2
            assert sum(face.geomType() == "PLANE" for face in faces) == 1
        elif profile_kind == "shared_arc_connected_wire":
            assert projections == [], statuses
            assert statuses == {depth_annotation["annotation_id"]:
                                "仅参数索引：圆弧和弦线不能唯一映射到 STEP 切削侧壁"}
        elif profile_kind == "mixed_multiwire":
            assert len(projections) == 2, statuses
            by_annotation = {item["annotation"]["annotation_id"]: item for item in projections}
            orientation_id = f"{plane.lower()}-multiwire-line-orientation"
            assert statuses[orientation_id] == "仅参数索引：多边形方向线不能唯一匹配 solver 边和 STEP 侧壁"
            assert {key: value for key, value in statuses.items() if key != orientation_id} == {
                annotation_id: "已唯一映射 1 个同版 STEP 子形状"
                for annotation_id in (depth_annotation["annotation_id"],
                                      f"{plane.lower()}-multiwire-line-length")}
            depth_projection = by_annotation[depth_annotation["annotation_id"]]
            assert depth_projection["subshape_kind"] == "sketch-multiwire-cut"
            assert depth_projection["model_size"] == pytest.approx((cut_length, 7))
            assert depth_projection["view_name"] == f"沿切削轴 / {plane} 多轮廓切削壁"
            line_projection = by_annotation[f"{plane.lower()}-multiwire-line-length"]
            assert line_projection["subshape_kind"] == "sketch-polygon-line-length"
            assert line_projection["model_size"] == pytest.approx((cut_length, 2))
            faces = depth_projection["shape"].Faces()
            assert len(faces) == 4
            assert sum(face.geomType() == "CYLINDER" for face in faces) == 1
            assert sum(face.geomType() == "PLANE" for face in faces) == 3
        else:
            assert len(projections) == 1, statuses
            assert set(statuses.values()) == {"已唯一映射 1 个同版 STEP 子形状"}
            assert projections[0]["subshape_kind"] == "sketch-capsule-cut"
            assert projections[0]["model_size"] == pytest.approx((cut_length, 4))
            assert projections[0]["view_name"] == f"沿切削轴 / {plane} 胶囊槽切削壁"
        drawing_url = (f"/api/v1/projects/{project['id']}/export/pdf?"
                       f"version={project['current_version']}&tolerance_mm=0.2")
        drawing = client.get(drawing_url)
        assert drawing.status_code == 200, drawing.text
        pdf_path = tmp_path / f"{plane.lower()}-{profile_kind}-{feature_type}.pdf"
        pdf_path.write_bytes(drawing.content)
        import shutil
        import subprocess
        pdftotext = shutil.which("pdftotext")
        if pdftotext:
            extracted = subprocess.run([pdftotext, "-raw", str(pdf_path), "-"],
                                       check=True, capture_output=True, text=True).stdout
            compact = "".join(extracted.split())
            assert f"{feature_id}.length" in compact
            assert all(annotation["source_reference"].replace(" ", "") in compact
                       for annotation in dimension_annotations)
            if profile_kind == "circle":
                assert compact.count("已唯一映射1个同版STEP子形状") == 2
                assert "R2±0.1mm" in compact
                assert f"{cut_length}±0.1mm" in compact
            elif profile_kind == "arc_chord":
                assert compact.count("已唯一映射1个同版STEP子形状") == 3
                assert "R3±0.1mm" in compact
                assert "120°±1°" in compact
                assert f"{cut_length}±0.1mm" in compact
            elif profile_kind == "polygon":
                assert compact.count("已唯一映射1个同版STEP子形状") == 2
                assert f"{cut_length}±0.1mm" in compact
                assert "6±0.1mm" in compact
            elif profile_kind == "multi_circle":
                assert compact.count("已唯一映射1个同版STEP子形状") == 1
                assert f"{cut_length}±0.1mm" in compact
            elif profile_kind == "multiwire_arc":
                assert compact.count("已唯一映射1个同版STEP子形状") == 3
                assert f"{cut_length}±0.1mm" in compact
                assert "R3±0.1mm" in compact
                assert "120°±1°" in compact
            elif profile_kind == "multiwire_double_arc":
                assert compact.count("已唯一映射1个同版STEP子形状") == 1
                assert f"{cut_length}±0.1mm" in compact
            elif profile_kind == "multiwire_coaxial_arc":
                assert compact.count("已唯一映射1个同版STEP子形状") == 1
                assert f"{cut_length}±0.1mm" in compact
            elif profile_kind == "multiwire_near_coaxial_arc":
                assert compact.count("已唯一映射1个同版STEP子形状") == 1
                assert f"{cut_length}±0.1mm" in compact
            elif profile_kind == "multiwire_ambiguous_trim":
                assert "已唯一映射" not in compact
                assert "多wire轮廓不能逐边唯一映射到STEP侧壁" in compact
            elif profile_kind == "multiwire_near_planar_walls":
                assert "已唯一映射" not in compact
                assert "多wire轮廓不能逐边唯一映射到STEP侧壁" in compact
            elif profile_kind == "multiwire_segmented_arc":
                assert compact.count("已唯一映射1个同版STEP子形状") == 1
                assert f"{cut_length}±0.1mm" in compact
            elif profile_kind == "shared_arc_connected_wire":
                assert "圆弧和弦线不能唯一映射到STEP切削侧壁" in compact
            elif profile_kind == "mixed_multiwire":
                assert compact.count("已唯一映射1个同版STEP子形状") == 2
                assert f"{cut_length}±0.1mm" in compact
                assert "2±0.1mm" in compact
                assert "多边形方向线不能唯一匹配solver边和STEP侧壁" in compact
            else:
                assert compact.count("已唯一映射1个同版STEP子形状") == 1
                assert f"{cut_length}±0.1mm" in compact
        if plane == "XZ" and profile_kind == "circle" and feature_type == "cut":
            drawing_sha256 = drawing.headers["x-drawing-content-sha256"]
            approved = client.post(
                f"/api/v1/projects/{project['id']}/drawings/{project['current_version']}/approval",
                json={"drawing_sha256": drawing_sha256, "tolerance_mm": 0.2, "confirmed": True},
            )
            assert approved.status_code == 200, approved.text
            approval = approved.json()
            assert approval["actor"] == user["username"]
            assert approval["design_version"] == project["current_version"]
            assert approval["drawing_sha256"] == drawing_sha256
            assert approval["step_sha256"] == hashlib.sha256(step_path.read_bytes()).hexdigest()
            signed = client.get(drawing_url)
            assert signed.status_code == 200, signed.text
            assert signed.headers["x-drawing-content-sha256"] == drawing_sha256
            assert signed.content != drawing.content
            if pdftotext:
                signed_path = tmp_path / f"{plane.lower()}-approved-dimensions.pdf"
                signed_path.write_bytes(signed.content)
                signed_text = subprocess.run([pdftotext, "-raw", str(signed_path), "-"],
                                             check=True, capture_output=True, text=True).stdout
                signed_compact = "".join(signed_text.split())
                assert "设计评审批准记录" in signed_compact
                assert user["username"] in signed_compact
                assert drawing_sha256 in signed_compact
                assert "xz-circle-cut.length" in signed_compact
                assert signed_compact.count("已唯一映射1个同版STEP子形状") == 2

            changed = client.delete(
                f"/api/v1/projects/{project['id']}/drawing-annotations/{feature_id}-depth"
                f"?expected_version={project['current_version']}"
            )
            assert changed.status_code == 200, changed.text
            changed_project = changed.json()
            assert changed_project["current_version"] == project["current_version"] + 1
            changed_drawing = client.get(
                f"/api/v1/projects/{project['id']}/export/pdf?"
                f"version={changed_project['current_version']}&tolerance_mm=0.2"
            )
            assert changed_drawing.status_code == 200, changed_drawing.text
            assert changed_drawing.headers["x-drawing-content-sha256"] != drawing_sha256
            if pdftotext:
                changed_path = tmp_path / "changed-dimensions.pdf"
                changed_path.write_bytes(changed_drawing.content)
                changed_text = subprocess.run([pdftotext, "-raw", str(changed_path), "-"],
                                              check=True, capture_output=True, text=True).stdout
                changed_compact = "".join(changed_text.split())
                assert "设计评审批准记录" not in changed_compact
                assert drawing_sha256 not in changed_compact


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
                authored_arc({"entity_id": "profile-arc", "type": "arc", "start": [12, -4],
                 "through": [10, -2], "end": [8, -4]}),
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
                authored_arc({"entity_id": "arc", "type": "arc", "start": [-12, 1],
                 "through": [-10, 3], "end": [-12, 5]}),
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
                authored_arc({"entity_id": "capsule-right", "type": "arc", "start": [1, -5],
                 "through": [3, -7], "end": [1, -9]}),
                {"entity_id": "capsule-bottom", "type": "line", "start": [1, -9], "end": [-1, -9]},
                authored_arc({"entity_id": "capsule-left", "type": "arc", "start": [-1, -9],
                 "through": [-3, -7], "end": [-1, -5]}),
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
            {"annotation_id": "four-sheet-cutout-x", "feature_id": "four-sheet-cutout",
             "parameter": "x", "kind": "linear", "value": 0.1,
             "symbol": None, "datum_ids": [], "source_kind": "user_instruction",
             "source_reference": "集成回归 ±0.1 mm"},
            {"annotation_id": "four-sheet-cutout-y", "feature_id": "four-sheet-cutout",
             "parameter": "y", "kind": "linear", "value": 0.1,
             "symbol": None, "datum_ids": [], "source_kind": "user_instruction",
             "source_reference": "集成回归 ±0.1 mm"},
            {"annotation_id": "four-sheet-cutout-length", "feature_id": "four-sheet-cutout",
             "parameter": "length", "kind": "linear", "value": 0.1,
             "symbol": None, "datum_ids": [], "source_kind": "user_instruction",
             "source_reference": "集成回归孔径 ±0.1 mm"},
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
        assert len(projection_pages) == 67, projection_status
        cnc_instance_ids = {
            item["instance_id"] for item in project["instances"]
            if item["definition_id"] == cnc["definition_id"]
        }
        assert {item["part"]["part_id"] for item in projection_pages} == (
            cnc_instance_ids | {sheet_instance["instance_id"]})
        assert {item["feature"]["feature_id"] for item in projection_pages} == {
            "four-cnc-pocket", "four-cnc-counterbore", "four-cnc-sketch-hole",
            "four-cnc-rectangle-cut", "four-cnc-d-profile-cut", "four-cnc-triangle-cut",
            "four-cnc-capsule-cut", "four-cnc-polygon-angle-cut", "four-cnc-multiwire-cut",
            "four-sheet-cutout",
        }
        assert projection_status["four-sheet-cutout-x"] == "已唯一映射 1 个同版 STEP 子形状"
        assert projection_status["four-sheet-cutout-y"] == "已唯一映射 1 个同版 STEP 子形状"
        assert projection_status["four-sheet-cutout-length"] == "已唯一映射 1 个同版 STEP 子形状"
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
                          + len(_drawing_schedule_pages(dimension_rows, [0.14, 0.18, 0.24, 0.23, 0.21]))
                          + len(_drawing_schedule_pages(datum_rows, [0.14, 0.18, 0.17, 0.15, 0.36])) + material_pages
                          + len(_drawing_schedule_pages(annotation_rows, [0.28, 0.12, 0.16, 0.27, 0.17])))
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

        store = client.app.state.service.store
        step_path = store.artifact_dir(project["id"], updated["current_version"]) / "model.step"
        step_shape = cq.importers.importStep(str(step_path)).val()
        detail = next(item for item in _feature_detail_pages(updated, step_shape)
                      if item["feature_id"] == "through-cut")
        assert detail["location"] == "所属零件的最终 STEP 局部视图与外形尺寸；不是特征中间状态，也不推断曲面尺寸。"
        original_views = detail["views"]
        assert [(view["width"], view["height"]) for view in original_views] == pytest.approx(
            [(25.4, 25.4), (25.4, 25.4)], abs=1e-4)

        instance_id = next(item["instance_id"] for item in updated["instances"]
                           if item["definition_id"] == part["definition_id"])
        q = math.sin(math.pi / 12) / math.sqrt(2)
        tilted = _tool(client, project["id"], "update_part_instance_pose", updated["current_version"], {
            "instance_id": instance_id,
            "pose": {"translation_mm": [20, -5, 12], "rotation_xyzw": [q, q, 0, math.cos(math.pi / 12)]},
        })
        assert tilted.status_code == 200, tilted.text
        tilted_project = tilted.json()["project"]
        tilted_path = store.artifact_dir(project["id"], tilted_project["current_version"]) / "model.step"
        tilted_shape = cq.importers.importStep(str(tilted_path)).val()
        assert tilted_shape.isValid() and len(tilted_shape.Solids()) == 1
        tilted_detail = next(item for item in _feature_detail_pages(tilted_project, tilted_shape)
                             if item["feature_id"] == "through-cut")
        assert tilted_detail["location"] == detail["location"]
        for original_view, tilted_view in zip(original_views, tilted_detail["views"]):
            assert (tilted_view["width"], tilted_view["height"]) == pytest.approx(
                (original_view["width"], original_view["height"]), abs=1e-4)
            for axis in (0, 1):
                points = [point[axis] for path in tilted_view["data"]["paths"] for point in path]
                original_points = [point[axis] for path in original_view["data"]["paths"] for point in path]
                assert (min(points), max(points)) == pytest.approx(
                    (min(original_points), max(original_points)), abs=1e-4)
        drawing = client.get(
            f"/api/v1/projects/{project['id']}/export/pdf?version={tilted_project['current_version']}&tolerance_mm=0.2")
        assert drawing.status_code == 200, drawing.text
        assert drawing.content.startswith(b"%PDF-")
        (tmp_path / "imported-tilted-detail.pdf").write_bytes(drawing.content)

        entities = []
        for prefix, left, bottom in (("inside", 4, 4), ("outside", 20, 20)):
            points = [[left, bottom], [left + 4, bottom], [left + 4, bottom + 4], [left, bottom + 4]]
            entities.extend({"entity_id": f"{prefix}-{index}", "type": "line",
                             "start": points[index], "end": points[(index + 1) % len(points)]}
                            for index in range(len(points)))
        partial_cut = _tool(client, project["id"], "apply_design_changes", tilted_project["current_version"], {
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
        assert client.get(f"/api/v1/projects/{project['id']}").json()["current_version"] == tilted_project["current_version"]


def test_appending_step_creates_one_revision_and_bad_input_keeps_current_version(tmp_path):
    source = _assembly_file(tmp_path / "append.step")
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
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

