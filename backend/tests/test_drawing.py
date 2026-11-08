from sketch_fixtures import authored_arc
import math
import re

import cadquery as cq
import pytest
from fastapi.testclient import TestClient

from app.artifact_files import file_record
from app.drawing import (_draw_feature_detail, _draw_step_dimension_page, _drawing_annotation_rows,
                         _drawing_schedule_pages, _drawing_schedules, _feature_detail_pages, _font, _sketch_angle_geometry,
                         _sketch_arc_constraint_geometry, _sketch_distance_points,
                         _sketch_orientation_geometry, _orientation_dimension,
                         _instance_point, _instance_transform,
                         _step_dimension_annotations, create_drawing_pdf)
import matplotlib.pyplot as plt
from matplotlib.font_manager import FontProperties
from app.main import create_app
from auth_helpers import login


def test_sketch_distance_projection_only_accepts_axis_aligned_rectangle_points():
    sketch = {"entities": [
        {"entity_id": "left", "type": "line", "start": [0, 0], "end": [0, 4]},
        {"entity_id": "right", "type": "line", "start": [5, 0], "end": [5, 4]},
    ]}
    assert _sketch_distance_points(sketch, {
        "kind": "distance", "entity_ids": ["left", "right"], "value": 5, "positions": [0.5, 0.5],
    }) == ((0.0, 2.0), (5.0, 2.0))
    assert _sketch_distance_points(sketch, {
        "kind": "distance", "entity_ids": ["left", "right"], "value": math.sqrt(41), "positions": [0, 1],
    }) is None


def test_component_envelope_dimensions_remain_in_parameter_index():
    feature = {"feature_id": "device-envelope", "name": "器件包络", "type": "component",
               "parameters": {"x": 10, "y": 20, "z": 30,
                              "length": 40, "width": 25, "height": 8}}
    annotations = [{"annotation_id": f"component-{parameter}", "feature_id": "device-envelope",
                    "parameter": parameter, "kind": "linear", "value": 0.1,
                    "source_kind": "user_instruction", "source_reference": "器件外形"}
                   for parameter in ("length", "width", "height")]
    project = {"features": [feature], "instances": [], "part_definitions": [],
               "geometry": {"parts": [{"part_id": "device-envelope",
                                        "feature_ids": ["device-envelope"],
                                        "name": "器件包络", "kind": "envelope"}]},
               "drawing_annotations": annotations}

    projections, statuses = _step_dimension_annotations(project, cq.Solid.makeBox(100, 80, 30))

    assert projections == []
    assert statuses == {f"component-{parameter}":
                        "仅参数索引：component 是器件包络，不包含在最终物理 STEP"
                        for parameter in ("length", "width", "height")}
    rows = _drawing_annotation_rows(project, statuses)
    assert all("最终物理 STEP" in row[4] for row in rows)


def test_sketch_angle_projection_uses_the_solver_direction_and_shared_corner():
    sketch = {"entities": [
        {"entity_id": "bottom", "type": "line", "start": [0, 0], "end": [5, 0]},
        {"entity_id": "right", "type": "line", "start": [5, 0], "end": [5, 4]},
    ]}
    geometry = _sketch_angle_geometry(sketch, {
        "kind": "angle", "entity_ids": ["bottom", "right"], "value": -90,
    })
    assert geometry is not None
    assert tuple(tuple(point) for point in geometry[:3]) == ((5, 0), (0, 0), (5, 4))
    assert geometry[3] == pytest.approx(90)
    assert _sketch_angle_geometry(sketch, {
        "kind": "angle", "entity_ids": ["bottom", "right"], "value": 90,
    }) is None


def test_rectangle_orientation_requires_the_directed_line_angle():
    sketch = {"entities": [
        {"entity_id": "bottom", "type": "line", "start": [0, 0], "end": [5, 0]},
        {"entity_id": "right", "type": "line", "start": [5, 0], "end": [5, 4]},
        {"entity_id": "top", "type": "line", "start": [5, 4], "end": [0, 4]},
        {"entity_id": "left", "type": "line", "start": [0, 4], "end": [0, 0]},
    ]}
    constraint = {"kind": "orientation", "entity_ids": ["top"], "value": 180}
    geometry = _sketch_orientation_geometry(sketch, constraint)
    assert tuple(tuple(point) for point in geometry[:2]) == ((5, 4), (0, 4))
    assert geometry[2] == 180
    assert _sketch_orientation_geometry(sketch, {
        "kind": "orientation", "entity_ids": ["bottom"], "value": 0,
    }) is not None
    assert _sketch_orientation_geometry(sketch, {
        "kind": "orientation", "entity_ids": ["bottom"], "value": 360,
    }) is None
    figure, axis = plt.subplots()
    try:
        _orientation_dimension(axis, [[(0, 0), (5, 0), (5, 4), (0, 4), (0, 0)]],
                              (0, 0, 1.5, 0, 0), "0° ±1°", _font())
        assert [item.get_text() for item in axis.texts] == ["0° ±1°"]
    finally:
        plt.close(figure)


def test_instance_transform_composes_planar_yaw_ancestors_and_rejects_tilts():
    half = math.sqrt(0.5)
    instances = {
        "root": {"instance_id": "root", "parent_instance_id": None,
                 "pose": {"translation_mm": [10, 0, 0], "rotation_xyzw": [0, 0, half, half]}},
        "child": {"instance_id": "child", "parent_instance_id": "root",
                  "pose": {"translation_mm": [2, 0, 0], "rotation_xyzw": [0, 0, half, half]}},
    }
    transform = _instance_transform(instances["child"], instances)
    assert transform == pytest.approx((math.pi, 10, 2, 0))
    assert _instance_point((1, 0, 5), transform) == pytest.approx((9, 2, 5))
    instances["child"]["pose"]["rotation_xyzw"] = [0, 0, math.sin(math.pi / 8), math.cos(math.pi / 8)]
    transform = _instance_transform(instances["child"], instances)
    assert transform == pytest.approx((3 * math.pi / 4, 10, 2, 0))
    assert _instance_point((1, 0, 5), transform) == pytest.approx((10 - math.sqrt(0.5), 2 + math.sqrt(0.5), 5))
    instances["child"]["pose"]["rotation_xyzw"] = [math.sin(math.pi / 8), 0, 0, math.cos(math.pi / 8)]
    assert _instance_transform(instances["child"], instances) is None


def test_tilted_multiwire_circle_and_line_dimensions_project_step_walls(tmp_path):
    triangle_points = ((10, 8), (20, 8), (15, 18))
    triangle = cq.Workplane("XY").polyline(triangle_points).close().extrude(5).val()
    root = cq.Solid.makeBox(30, 30, 5).cut(
        cq.Solid.makeCylinder(1.5, 5, cq.Vector(2, 3, 0))
        .fuse(cq.Solid.makeCylinder(2.5, 5, cq.Vector(24, 24, 0))).fuse(triangle))
    q = math.sin(math.pi / 12) / math.sqrt(2)
    w = math.cos(math.pi / 12)
    tilted = root.rotate((0, 0, 0), (1, 1, 0), 30).translate((50, 0, 0))
    instances = (("cnc-root", root, [0, 0, 0], [0, 0, 0, 1]),
                 ("cnc-tilted", tilted, [50, 0, 0], [q, q, 0, w]))
    project = {
        "current_version": 1,
        "features": [{"feature_id": "multiwire-cut", "name": "多圆切削", "type": "cut",
            "target_definition_id": "cnc", "parameters": {"sketch_id": "multiwire", "length": 5}}],
        "sketches": [{"sketch_id": "multiwire", "name": "多圆", "plane": "XY", "origin": [0, 0, 0],
            "entities": [{"entity_id": "left", "type": "circle", "center": [2, 3], "radius": 1.5},
                         {"entity_id": "right", "type": "circle", "center": [24, 24], "radius": 2.5},
                         {"entity_id": "triangle-bottom", "type": "line", "start": list(triangle_points[0]),
                          "end": list(triangle_points[1])},
                         {"entity_id": "triangle-right", "type": "line", "start": list(triangle_points[1]),
                          "end": list(triangle_points[2])},
                         {"entity_id": "triangle-left", "type": "line", "start": list(triangle_points[2]),
                          "end": list(triangle_points[0])}],
            "constraints": [{"constraint_id": "left-radius", "kind": "radius",
                             "entity_ids": ["left"], "value": 1.5},
                            {"constraint_id": "right-radius", "kind": "radius",
                             "entity_ids": ["right"], "value": 2.5},
                            {"constraint_id": "triangle-bottom-length", "kind": "length",
                             "entity_ids": ["triangle-bottom"], "value": 10}]}],
        "instances": [{"instance_id": instance_id, "definition_id": "cnc", "name": instance_id, "pose": {
            "translation_mm": translation, "rotation_xyzw": rotation}
            } for instance_id, _, translation, rotation in instances],
        "part_definitions": [{"definition_id": "cnc", "name": "CNC 件",
                               "manufacturing": {"process": "cnc"}}],
        "geometry": {"parts": [{
            "part_id": instance_id, "feature_ids": ["multiwire-cut"], "name": instance_id,
            "kind": "manufactured", "bbox": {
                "min": [box.xmin, box.ymin, box.zmin], "max": [box.xmax, box.ymax, box.zmax]},
            "volume_mm3": solid.Volume(), "solid_count": 1,
        } for instance_id, solid, _, _ in instances
            for box in (solid.BoundingBox(),)]},
        "drawing_annotations": [
            {"annotation_id": "left-radius", "sketch_id": "multiwire",
             "constraint_id": "left-radius", "kind": "linear", "value": 0.1,
             "source_kind": "user_instruction", "source_reference": "测试尺寸"},
            {"annotation_id": "right-radius", "sketch_id": "multiwire",
             "constraint_id": "right-radius", "kind": "linear", "value": 0.1,
             "source_kind": "user_instruction", "source_reference": "测试尺寸"},
            {"annotation_id": "triangle-length", "sketch_id": "multiwire",
             "constraint_id": "triangle-bottom-length", "kind": "linear", "value": 0.1,
             "source_kind": "user_instruction", "source_reference": "测试尺寸"},
        ],
    }

    step_path = tmp_path / "tilted-circles-and-line.step"
    cq.exporters.export(cq.Compound.makeCompound([root, tilted]), str(step_path))
    step_shape = cq.importers.importStep(str(step_path)).val()
    step_box = step_shape.BoundingBox()
    project.update({"id": "tilted-multiwire-circle-line", "name": "倾斜多圆与直边尺寸",
                    "created_at": "2026-10-27T00:00:00+00:00",
                    "history": [{"at": "2026-10-27T00:00:00+00:00"}], "checks": []})
    project["geometry"].update({
        "exact": {"valid": True, "volume_mm3": step_shape.Volume(), "solid_count": 2},
        "bounding_box": {"min": [step_box.xmin, step_box.ymin, step_box.zmin],
                         "max": [step_box.xmax, step_box.ymax, step_box.zmax]},
    })
    projections, statuses = _step_dimension_annotations(project, step_shape)

    assert len(projections) == 6, statuses
    assert statuses == {"left-radius": "已唯一映射 2 个同版 STEP 子形状",
                        "right-radius": "已唯一映射 2 个同版 STEP 子形状",
                        "triangle-length": "已唯一映射 2 个同版 STEP 子形状"}
    for projection in projections:
        tilted_instance = projection["part"]["part_id"] == "cnc-tilted"
        annotation_id = projection["annotation"]["annotation_id"]
        if annotation_id in ("left-radius", "right-radius"):
            assert projection["view_name"] == ("零件局部坐标 / 俯视 / XY 草图圆半径" if tilted_instance
                                                else "俯视 / XY 草图圆半径")
            expected_radius = 1.5 if annotation_id == "left-radius" else 2.5
            expected_center = (2, 3, 0) if annotation_id == "left-radius" else (24, 24, 0)
            assert projection["radius_geometry"][2] == pytest.approx(expected_radius)
            axis = projection["shape"]._geomAdaptor().Cylinder().Axis()
            center = axis.Location()
            direction = axis.Direction().Coord()
            delta = tuple(a - b for a, b in zip(expected_center, (center.X(), center.Y(), center.Z())))
            axial = sum(a * b for a, b in zip(delta, direction))
            radial = math.sqrt(max(0, sum(value * value for value in delta) - axial ** 2))
            assert radial == pytest.approx(0, abs=1e-4)
        else:
            assert projection["subshape_kind"] == "sketch-polygon-line-length"
            assert projection["view_name"] == ("零件局部坐标 / 侧视 / STEP 多边形直壁长度" if tilted_instance
                                                else "侧视 / STEP 多边形直壁长度")
            assert projection["model_size"] == pytest.approx((5, 10))
            assert projection["shape"].geomType() == "PLANE"
            assert projection["shape"].Area() == pytest.approx(50)
        fig = _draw_step_dimension_page(projection, _font(), project, "a" * 64)
        try:
            fig.canvas.draw()
            fig.savefig(tmp_path / f"{projection['part']['part_id']}.png")
            label = ("R1.5 ±0.1 mm" if annotation_id == "left-radius" else
                     "R2.5 ±0.1 mm" if annotation_id == "right-radius" else "10 ±0.1 mm")
            assert any(label in item.get_text() for item in fig.axes[0].texts)
            if annotation_id in ("left-radius", "right-radius"):
                assert any(getattr(item, "arrow_patch", None) is not None for item in fig.axes[0].texts)
            else:
                assert any(item.get_text() == "" and getattr(item, "arrow_patch", None) is not None
                           for item in fig.axes[0].texts)
        finally:
            plt.close(fig)

    pdf = create_drawing_pdf(project, step_path, file_record(step_path)["sha256"], 0.2, None, None)
    assert pdf.startswith(b"%PDF-")
    pdf_path = tmp_path / "tilted-multiwire-circle-line-dimensions.pdf"
    pdf_path.write_bytes(pdf)
    import shutil
    import subprocess
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        text = subprocess.run([pdftotext, "-raw", str(pdf_path), "-"],
                              check=True, capture_output=True, text=True).stdout
        compact = "".join(text.split())
        assert all(item in compact for item in ("left-radius", "right-radius", "triangle-bottom-length",
                                                "R1.5±0.1mm", "R2.5±0.1mm"))


def test_tilted_generated_part_restores_nonzero_source_bbox_for_drawing(tmp_path):
    from app.cad import _instance_shape

    source = cq.Solid.makeBox(30, 30, 5, cq.Vector(10, 20, 0)).cut(
        cq.Solid.makeCylinder(2, 5, cq.Vector(22, 32, 0))).clean()
    q = math.sin(math.pi / 12) / math.sqrt(2)
    instance = {"instance_id": "cnc-tilted", "definition_id": "cnc", "name": "偏置源零件", "pose": {
        "translation_mm": [50, -10, 8], "rotation_xyzw": [q, q, 0, math.cos(math.pi / 12)]}}
    placed = _instance_shape(source.copy(), instance)
    path = tmp_path / "offset-tilted-source.step"
    cq.exporters.export(placed, str(path))
    step_shape = cq.importers.importStep(str(path)).val()
    bounds = placed.BoundingBox()
    source_bounds = source.BoundingBox()
    project = {
        "current_version": 1,
        "features": [{"feature_id": "cut", "name": "偏置圆孔", "type": "cut",
                      "target_definition_id": "cnc", "parameters": {"sketch_id": "hole", "length": 5}}],
        "sketches": [{"sketch_id": "hole", "name": "圆孔", "plane": "XY", "origin": [0, 0, 0],
                       "entities": [{"entity_id": "circle", "type": "circle",
                                     "center": [22, 32], "radius": 2}],
                       "constraints": [{"constraint_id": "radius", "kind": "radius",
                                        "entity_ids": ["circle"], "value": 2}]}],
        "instances": [instance],
        "part_definitions": [{"definition_id": "cnc", "source_part_id": "cut",
                               "source_feature_ids": ["cut"],
                               "manufacturing": {"process": "cnc"}}],
        "geometry": {"parts": [{"part_id": "cnc-tilted", "feature_ids": ["cut"],
            "name": "偏置源零件", "kind": "manufactured", "volume_mm3": source.Volume(),
            "solid_count": 1, "bbox": {"min": [bounds.xmin, bounds.ymin, bounds.zmin],
                                        "max": [bounds.xmax, bounds.ymax, bounds.zmax]},
            "local_bbox": {"min": [source_bounds.xmin, source_bounds.ymin, source_bounds.zmin],
                           "max": [source_bounds.xmax, source_bounds.ymax, source_bounds.zmax]}}]},
        "drawing_annotations": [{"annotation_id": "radius", "sketch_id": "hole", "constraint_id": "radius",
            "kind": "linear", "value": 0.1, "source_kind": "user_instruction", "source_reference": "偏置零件"}],
    }

    projections, statuses = _step_dimension_annotations(project, step_shape)

    assert statuses == {"radius": "已唯一映射 1 个同版 STEP 子形状"}
    assert len(projections) == 1
    assert projections[0]["subshape_kind"] == "sketch-hole-radius"
    assert projections[0]["shape"].Area() == pytest.approx(2 * math.pi * 2 * 5)
    assert projections[0]["view_name"].startswith("零件局部坐标 / ")


def test_tilted_multiwire_orientation_uses_unique_step_sidewalls(tmp_path):
    triangles = {
        "a": ((5, 5), (5 + 10 * math.cos(math.pi / 6), 10), (8, 18)),
        "b": ((24, 4), (34, 4), (29, 14)),
    }
    cutters = [cq.Workplane("XY").polyline(points).close().extrude(5).val()
               for points in triangles.values()]
    root = cq.Solid.makeBox(40, 30, 5).cut(cutters[0].fuse(cutters[1]))
    q = math.sin(math.pi / 12) / math.sqrt(2)
    w = math.cos(math.pi / 12)
    tilted = root.rotate((0, 0, 0), (1, 1, 0), 30).translate((50, 0, 0))
    instances = (("cnc-root", root, [0, 0, 0], [0, 0, 0, 1]),
                 ("cnc-tilted", tilted, [50, 0, 0], [q, q, 0, w]))
    entities = [{"entity_id": f"{name}-side-{index}", "type": "line",
                 "start": list(points[index]), "end": list(points[(index + 1) % 3])}
                for name, points in triangles.items() for index in range(3)]
    project = {
        "current_version": 1,
        "features": [{"feature_id": "multiwire-cut", "name": "双三角切削", "type": "cut",
            "target_definition_id": "cnc", "parameters": {"sketch_id": "multiwire", "length": 5}}],
        "sketches": [{"sketch_id": "multiwire", "name": "双三角", "plane": "XY",
            "origin": [0, 0, 0], "entities": entities, "constraints": [
                {"constraint_id": "a-orientation", "kind": "orientation",
                 "entity_ids": ["a-side-0"], "value": 30}]}],
        "instances": [{"instance_id": instance_id, "definition_id": "cnc", "pose": {
            "translation_mm": translation, "rotation_xyzw": rotation}
            } for instance_id, _, translation, rotation in instances],
        "part_definitions": [{"definition_id": "cnc", "manufacturing": {"process": "cnc"}}],
        "geometry": {"parts": [{
            "part_id": instance_id, "feature_ids": ["multiwire-cut"], "name": instance_id,
            "kind": "manufactured", "bbox": {
                "min": [box.xmin, box.ymin, box.zmin], "max": [box.xmax, box.ymax, box.zmax]},
            "volume_mm3": solid.Volume(), "solid_count": 1,
        } for instance_id, solid, _, _ in instances
            for box in (solid.BoundingBox(),)]},
        "drawing_annotations": [{"annotation_id": "a-orientation", "sketch_id": "multiwire",
            "constraint_id": "a-orientation", "kind": "angular", "value": 1,
            "source_kind": "user_instruction", "source_reference": "测试尺寸"}],
    }

    step_path = tmp_path / "tilted-multiwire-orientation.step"
    cq.exporters.export(cq.Compound.makeCompound([root, tilted]), str(step_path))
    step_shape = cq.importers.importStep(str(step_path)).val()
    projections, statuses = _step_dimension_annotations(project, step_shape)

    assert len(projections) == 2, statuses
    assert statuses == {"a-orientation": "已唯一映射 2 个同版 STEP 子形状"}
    for projection in projections:
        tilted_instance = projection["part"]["part_id"] == "cnc-tilted"
        assert projection["subshape_kind"] == "sketch-polygon-orientation"
        assert projection["view_name"] == ("零件局部坐标 / 俯视 / XY 多边形方向角" if tilted_instance
                                            else "俯视 / XY 草图方向角")
        assert projection["orientation_geometry"][4] == pytest.approx(math.radians(30))
        fig = _draw_step_dimension_page(projection, _font(), project, "a" * 64)
        try:
            fig.canvas.draw()
            fig.savefig(tmp_path / f"{projection['part']['part_id']}.png")
            assert any("30° ±1°" in item.get_text() for item in fig.axes[0].texts)
        finally:
            plt.close(fig)


def test_tilted_singlewire_orientation_uses_unique_step_sidewalls(tmp_path):
    from app.cad import _pose_location
    from app.drawing import _instance_transform
    from app.sketch_solver import solve_sketch

    points = ((5, 5), (5 + 10 * math.cos(math.pi / 6), 10), (8, 18))
    sketch = {"sketch_id": "triangle", "name": "单三角轮廓", "plane": "XY", "origin": [0, 0, 0],
              "entities": [{"entity_id": f"side-{index}", "type": "line",
                            "start": list(points[index]), "end": list(points[(index + 1) % 3])}
                           for index in range(3)],
              "constraints": [{"constraint_id": "orientation", "kind": "orientation",
                               "entity_ids": ["side-0"], "value": 30}]}
    report, wires = solve_sketch(sketch, return_wires=True)
    assert report["closed_wire_count"] == len(wires) == 1
    root = cq.Solid.makeBox(40, 30, 5).cut(cq.Solid.extrudeLinear(wires[0], [], cq.Vector(0, 0, 5))).clean()
    q, w = math.sin(math.pi / 12) / math.sqrt(2), math.cos(math.pi / 12)
    pose = {"translation_mm": [50, 0, 0], "rotation_xyzw": [q, q, 0, w]}
    tilted = root.moved(_pose_location(pose))
    instances = [
        {"instance_id": "cnc-root", "definition_id": "cnc",
         "pose": {"translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}},
        {"instance_id": "cnc-tilted", "definition_id": "cnc", "pose": pose},
    ]
    assert _instance_transform(instances[1], {item["instance_id"]: item for item in instances}) is None
    project = {
        "current_version": 1,
        "features": [{"feature_id": "cut", "name": "单三角切削", "type": "cut",
                      "target_definition_id": "cnc", "parameters": {"sketch_id": "triangle", "length": 5}}],
        "sketches": [sketch], "instances": instances,
        "part_definitions": [{"definition_id": "cnc", "manufacturing": {"process": "cnc"}}],
        "geometry": {"parts": [
            {"part_id": instance_id, "feature_ids": ["cut"], "name": instance_id,
             "kind": "manufactured", "bbox": {
                 "min": [solid.BoundingBox().xmin, solid.BoundingBox().ymin, solid.BoundingBox().zmin],
                 "max": [solid.BoundingBox().xmax, solid.BoundingBox().ymax, solid.BoundingBox().zmax]},
             "volume_mm3": solid.Volume(), "solid_count": 1}
            for instance_id, solid in (("cnc-root", root), ("cnc-tilted", tilted))]},
        "drawing_annotations": [{"annotation_id": "orientation", "sketch_id": "triangle",
                                 "constraint_id": "orientation", "kind": "angular", "value": 1,
                                 "source_kind": "user_instruction", "source_reference": "三角边方向"}],
    }
    step_path = tmp_path / "tilted-singlewire-orientation.step"
    cq.exporters.export(cq.Compound.makeCompound([root, tilted]), str(step_path))
    step_shape = cq.importers.importStep(str(step_path)).val()

    projections, statuses = _step_dimension_annotations(project, step_shape)

    assert statuses == {"orientation": "已唯一映射 2 个同版 STEP 子形状"}
    assert len(projections) == 2
    projection = next(item for item in projections if item["part"]["part_id"] == "cnc-tilted")
    assert projection["view_name"] == "零件局部坐标 / 俯视 / XY 多边形方向角"
    fig = _draw_step_dimension_page(projection, _font(), project, file_record(step_path)["sha256"])
    try:
        fig.canvas.draw()
        assert any("30° ±1°" in item.get_text() for item in fig.axes[0].texts)
        fig.savefig(tmp_path / "tilted-singlewire-orientation.pdf")
    finally:
        plt.close(fig)


def test_tilted_mixedwire_orientation_maps_arc_walls_and_rejects_missing_wall(tmp_path):
    from app.cad import _pose_location
    from app.sketch_solver import solve_sketch

    entities = [
        {"entity_id": "triangle-bottom", "type": "line", "start": [0, 0],
         "end": [10 * math.cos(math.pi / 6), 5]},
        {"entity_id": "triangle-right", "type": "line", "start": [10 * math.cos(math.pi / 6), 5], "end": [4, 13]},
        {"entity_id": "triangle-slope", "type": "line", "start": [4, 13], "end": [0, 0]},
        authored_arc({"entity_id": "arc", "type": "arc", "start": [18, 0], "through": [22, 4], "end": [18, 8]}),
        {"entity_id": "chord", "type": "line", "start": [18, 8], "end": [18, 0]},
        {"entity_id": "circle", "type": "circle", "center": [28, 10], "radius": 2},
    ]
    sketch = {"sketch_id": "mixedwire", "name": "三角形与弧线", "plane": "XY",
              "origin": [0, 0, 0], "entities": entities, "constraints": [
                  {"constraint_id": "triangle-orientation", "kind": "orientation",
                   "entity_ids": ["triangle-bottom"], "value": 30},
                  {"constraint_id": "arc-radius", "kind": "radius", "entity_ids": ["arc"], "value": 4},
                  {"constraint_id": "arc-angle", "kind": "arc_angle", "entity_ids": ["arc"], "value": 180},
                  {"constraint_id": "arc-chord", "kind": "coincident", "entity_ids": ["arc", "chord"]},
                  {"constraint_id": "chord-arc", "kind": "coincident", "entity_ids": ["chord", "arc"]},
                  {"constraint_id": "circle-radius", "kind": "radius",
                   "entity_ids": ["circle"], "value": 2},
              ]}
    report, wires = solve_sketch(sketch, return_wires=True)
    assert report["closed_wire_count"] == len(wires) == 3
    stock = cq.Solid.makeBox(35, 20, 5, cq.Vector(-4, -4, 0))
    cutters = [cq.Solid.extrudeLinear(wire, [], cq.Vector(0, 0, 5)) for wire in wires]
    root = stock.cut(cq.Compound.makeCompound(cutters)).clean()
    q = math.sin(math.pi / 12) / math.sqrt(2)
    pose = {"translation_mm": [37, 19, 12],
            "rotation_xyzw": [q, q, 0, math.cos(math.pi / 12)]}
    sideways_pose = {"translation_mm": [80, 0, 12],
                     "rotation_xyzw": [math.sin(math.pi / 4), 0, 0, math.cos(math.pi / 4)]}
    parent_pose = {"translation_mm": [120, 0, 0],
                   "rotation_xyzw": [q, q, 0, math.cos(math.pi / 12)]}
    child_pose = {"translation_mm": [4, 2, 1],
                  "rotation_xyzw": [0, 0, math.sin(math.pi / 18), math.cos(math.pi / 18)]}
    instances = [
        {"instance_id": "cnc-root", "definition_id": "cnc",
         "pose": {"translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}},
        {"instance_id": "cnc-tilted", "definition_id": "cnc", "pose": pose},
        {"instance_id": "cnc-sideways", "definition_id": "cnc", "pose": sideways_pose},
        {"instance_id": "fixture", "definition_id": "fixture", "pose": parent_pose},
        {"instance_id": "cnc-parented", "definition_id": "cnc", "parent_instance_id": "fixture",
         "pose": child_pose},
    ]
    solid = root.moved(_pose_location(pose))
    sideways = root.moved(_pose_location(sideways_pose))
    parented = root.moved(_pose_location(parent_pose) * _pose_location(child_pose))
    solids = [("cnc-root", root), ("cnc-tilted", solid), ("cnc-sideways", sideways),
              ("cnc-parented", parented)]
    step_path = tmp_path / "tilted-mixedwire-orientation.step"
    cq.exporters.export(cq.Compound.makeCompound([shape for _, shape in solids]), str(step_path))
    step_shape = cq.importers.importStep(str(step_path)).val()
    feature = {"feature_id": "mixedwire-cut", "name": "混合轮廓切削", "type": "cut",
               "target_definition_id": "cnc",
               "parameters": {"sketch_id": "mixedwire", "length": 5}}
    project = {
        "current_version": 1,
        "features": [feature], "sketches": [sketch], "instances": instances,
        "part_definitions": [{"definition_id": "cnc", "name": "CNC 件",
                               "manufacturing": {"process": "cnc"}}],
        "geometry": {"parts": [{"part_id": instance_id, "feature_ids": [feature["feature_id"]],
            "name": instance_id, "kind": "manufactured",
            "bbox": {"min": [shape.BoundingBox().xmin, shape.BoundingBox().ymin, shape.BoundingBox().zmin],
                     "max": [shape.BoundingBox().xmax, shape.BoundingBox().ymax, shape.BoundingBox().zmax]},
            "volume_mm3": shape.Volume(), "solid_count": 1} for instance_id, shape in solids]},
        "drawing_annotations": [
            {"annotation_id": "cut-length", "feature_id": "mixedwire-cut", "parameter": "length",
             "kind": "linear", "value": 0.1, "source_kind": "user_instruction",
             "source_reference": "切削深度"},
            {"annotation_id": "triangle-orientation", "sketch_id": "mixedwire",
             "constraint_id": "triangle-orientation", "kind": "angular", "value": 1,
             "source_kind": "user_instruction", "source_reference": "三角边方向"},
        ],
    }

    projections, statuses = _step_dimension_annotations(project, step_shape)

    assert len(projections) == 8, statuses
    cut_pages = [item for item in projections if item["annotation"]["annotation_id"] == "cut-length"]
    orientation_pages = [item for item in projections
                         if item["annotation"]["annotation_id"] == "triangle-orientation"]
    expected_instances = {"cnc-root", "cnc-tilted", "cnc-sideways", "cnc-parented"}
    assert {item["part"]["part_id"] for item in cut_pages} == expected_instances
    assert all(item["subshape_kind"] == "sketch-multiwire-cut" for item in cut_pages)
    assert {item["part"]["part_id"] for item in orientation_pages} == expected_instances
    assert all(item["subshape_kind"] == "sketch-polygon-orientation" for item in orientation_pages)
    assert statuses == {
        "cut-length": "已唯一映射 4 个同版 STEP 子形状",
        "triangle-orientation": "已唯一映射 4 个同版 STEP 子形状",
    }
    annotation_rows = _drawing_annotation_rows(project, statuses)
    assert annotation_rows[0][-1] == statuses["cut-length"]
    assert annotation_rows[1][-1] == statuses["triangle-orientation"]
    for projection in cut_pages:
        fig = _draw_step_dimension_page(projection, _font(), project, "a" * 64)
        try:
            labels = [item.get_text() for item in fig.axes[0].texts]
            assert "混合轮廓切削.length 5 ±0.1 mm" in labels
            fig.savefig(tmp_path / f"{projection['part']['part_id']}.png")
        finally:
            plt.close(fig)
    for projection in orientation_pages:
        tilted_instance = projection["part"]["part_id"] != "cnc-root"
        assert projection["view_name"] == (
            "零件局部坐标 / 俯视 / XY 多边形方向角" if tilted_instance
            else "俯视 / XY 草图方向角")
        assert projection["orientation_geometry"][4] == pytest.approx(math.radians(30))
        assert any(len(path) > 2 for path in projection["paths"])
        fig = _draw_step_dimension_page(projection, _font(), project, "a" * 64)
        try:
            fig.canvas.draw()
            labels = [item.get_text() for item in fig.axes[0].texts]
            assert any("30° ±1°" in label for label in labels)
            fig.savefig(tmp_path / f"{projection['part']['part_id']}-orientation.png")
            fig.savefig(tmp_path / f"{projection['part']['part_id']}-orientation.pdf")
        finally:
            plt.close(fig)

    project["instances"] = project["instances"][:2]
    project["geometry"]["parts"] = project["geometry"]["parts"][:2]
    damaged = root.cut(cq.Solid.makeCylinder(0.8, 5,
                                             cq.Vector(5 * math.cos(math.pi / 6), 2.5, 0))).clean()
    damaged = damaged.moved(_pose_location(pose))
    damaged_path = tmp_path / "tilted-mixedwire-cut-length-missing-wall.step"
    cq.exporters.export(cq.Compound.makeCompound([root, damaged]), str(damaged_path))
    damaged_step = cq.importers.importStep(str(damaged_path)).val()
    damaged_box = damaged.BoundingBox()
    project["geometry"]["parts"][1].update({
        "bbox": {"min": [damaged_box.xmin, damaged_box.ymin, damaged_box.zmin],
                 "max": [damaged_box.xmax, damaged_box.ymax, damaged_box.zmax]},
        "volume_mm3": damaged.Volume(),
    })
    projections, statuses = _step_dimension_annotations(project, damaged_step)
    assert not projections
    assert statuses["cut-length"] == "仅参数索引：多 wire 轮廓不能逐边唯一映射到 STEP 侧壁"
    assert statuses["triangle-orientation"] == "仅参数索引：多边形方向线不能唯一匹配 solver 边和 STEP 侧壁"
    assert _drawing_annotation_rows(project, statuses)[0][-1].replace("\n", " ") == statuses["cut-length"]

    damaged_circle = root.cut(cq.Solid.makeCylinder(0.6, 5, cq.Vector(29.8, 10, 0))).clean()
    damaged_circle = damaged_circle.moved(_pose_location(pose))
    damaged_circle_path = tmp_path / "tilted-mixedwire-cut-length-missing-circle-wall.step"
    cq.exporters.export(cq.Compound.makeCompound([root, damaged_circle]), str(damaged_circle_path))
    damaged_circle_step = cq.importers.importStep(str(damaged_circle_path)).val()
    damaged_box = damaged_circle.BoundingBox()
    project["geometry"]["parts"][1].update({
        "bbox": {"min": [damaged_box.xmin, damaged_box.ymin, damaged_box.zmin],
                 "max": [damaged_box.xmax, damaged_box.ymax, damaged_box.zmax]},
        "volume_mm3": damaged_circle.Volume(),
    })
    projections, statuses = _step_dimension_annotations(project, damaged_circle_step)
    assert not projections
    assert statuses["cut-length"] == "仅参数索引：多 wire 轮廓不能逐边唯一映射到 STEP 侧壁"
    assert statuses["triangle-orientation"] == "仅参数索引：多边形方向线不能唯一匹配 solver 边和 STEP 侧壁"

    duplicate_path = tmp_path / "tilted-mixedwire-cut-length-duplicate-solid.step"
    cq.exporters.export(cq.Compound.makeCompound([root, solid, solid.copy()]), str(duplicate_path))
    duplicate_step = cq.importers.importStep(str(duplicate_path)).val()
    projections, statuses = _step_dimension_annotations(project, duplicate_step)
    assert not projections
    assert statuses == {
        "cut-length": "仅参数索引：STEP 子形状匹配不唯一",
        "triangle-orientation": "仅参数索引：STEP 子形状匹配不唯一",
    }


def test_tilted_orientation_maps_when_step_preserves_collinear_entity_wall(tmp_path):
    from app.cad import _pose_location
    from app.sketch_solver import solve_sketch

    middle = (5 * math.cos(math.pi / 6), 2.5)
    end = (10 * math.cos(math.pi / 6), 5)
    entities = [
        {"entity_id": "bottom", "type": "line", "start": [0, 0], "end": list(middle)},
        {"entity_id": "bottom-extension", "type": "line", "start": list(middle), "end": list(end)},
        {"entity_id": "right", "type": "line", "start": list(end), "end": [4, 13]},
        {"entity_id": "slope", "type": "line", "start": [4, 13], "end": [0, 0]},
        {"entity_id": "circle", "type": "circle", "center": [28, 10], "radius": 2},
    ]
    sketch = {"sketch_id": "split-wall", "name": "共线合并边", "plane": "XY",
        "origin": [0, 0, 0], "entities": entities, "constraints": [
            {"constraint_id": "orientation", "kind": "orientation", "entity_ids": ["bottom"], "value": 30},
            {"constraint_id": "join-extension", "kind": "coincident",
             "entity_ids": ["bottom", "bottom-extension"]},
            {"constraint_id": "join-right", "kind": "coincident",
             "entity_ids": ["bottom-extension", "right"]},
            {"constraint_id": "join-slope", "kind": "coincident", "entity_ids": ["right", "slope"]},
            {"constraint_id": "join-bottom", "kind": "coincident", "entity_ids": ["slope", "bottom"]},
            {"constraint_id": "circle-radius", "kind": "radius", "entity_ids": ["circle"], "value": 2},
        ]}
    report, wires = solve_sketch(sketch, return_wires=True)
    assert report["closed_wire_count"] == len(wires) == 2
    stock = cq.Solid.makeBox(35, 20, 5, cq.Vector(-4, -4, 0))
    cutters = [cq.Solid.extrudeLinear(wire, [], cq.Vector(0, 0, 5)) for wire in wires]
    root = stock.cut(cq.Compound.makeCompound(cutters)).clean()
    q = math.sin(math.pi / 12) / math.sqrt(2)
    pose = {"translation_mm": [37, 19, 12],
            "rotation_xyzw": [q, q, 0, math.cos(math.pi / 12)]}
    solid = root.moved(_pose_location(pose))
    path = tmp_path / "tilted-collinear-merged-wall.step"
    cq.exporters.export(solid, str(path))
    step_shape = cq.importers.importStep(str(path)).val()
    box = solid.BoundingBox()
    feature = {"feature_id": "cut", "name": "多 wire 切削", "type": "cut",
               "target_definition_id": "cnc", "parameters": {"sketch_id": "split-wall", "length": 5}}
    project = {
        "current_version": 1, "features": [feature], "sketches": [sketch],
        "instances": [{"instance_id": "cnc-tilted", "definition_id": "cnc", "pose": pose}],
        "part_definitions": [{"definition_id": "cnc", "manufacturing": {"process": "cnc"}}],
        "geometry": {"parts": [{"part_id": "cnc-tilted", "feature_ids": ["cut"],
            "name": "倾斜 CNC 件", "kind": "manufactured",
            "bbox": {"min": [box.xmin, box.ymin, box.zmin], "max": [box.xmax, box.ymax, box.zmax]},
            "volume_mm3": solid.Volume(), "solid_count": 1}]},
        "drawing_annotations": [
            {"annotation_id": "cut-length", "feature_id": "cut", "parameter": "length",
             "kind": "linear", "value": 0.1},
            {"annotation_id": "orientation", "sketch_id": "split-wall", "constraint_id": "orientation",
             "kind": "angular", "value": 1},
        ],
    }

    projections, statuses = _step_dimension_annotations(project, step_shape)
    assert statuses == {annotation["annotation_id"]: "已唯一映射 1 个同版 STEP 子形状"
                        for annotation in project["drawing_annotations"]}
    by_id = {item["annotation"]["annotation_id"]: item for item in projections}
    assert set(by_id) == {"cut-length", "orientation"}
    assert by_id["cut-length"]["subshape_kind"] == "sketch-multiwire-cut"
    assert by_id["orientation"]["subshape_kind"] == "sketch-polygon-orientation"
    assert math.degrees(by_id["orientation"]["orientation_geometry"][4]) == pytest.approx(30, abs=1e-5)


@pytest.mark.parametrize("reverse, positions", [(False, [0.25, 0.75]), (True, None)])
@pytest.mark.parametrize("fixed_kind", ["fixed", "fixed_point"])
def test_tilted_mixedwire_distance_and_angle_use_solved_points_and_reject_missing_wall(
        tmp_path, reverse, positions, fixed_kind):
    from app.sketch_solver import solve_sketch

    origin = [2, -3, 5 if reverse else 0]
    measured_positions = positions or (1, 0)
    value = math.hypot(7 * (1 - measured_positions[1]), 6 * measured_positions[0])
    bottom_end = (6 + 7 * math.cos(math.radians(30)), 6 + 7 * math.sin(math.radians(30)))
    distance = {"constraint_id": "triangle-distance", "kind": "distance",
                "entity_ids": ["triangle-right", "triangle-bottom"], "value": value}
    if positions is not None:
        distance["positions"] = positions
    entities = [
        {"entity_id": "triangle-bottom", "type": "line", "start": [6, 6], "end": list(bottom_end)},
        {"entity_id": "triangle-right", "type": "line", "start": list(bottom_end), "end": [12, 12]},
        {"entity_id": "triangle-slope", "type": "line", "start": [12, 12], "end": [6, 6]},
        {"entity_id": "circle", "type": "circle", "center": [-7, -6], "radius": 1.5},
        authored_arc({"entity_id": "arc", "type": "arc", "start": [18, 6], "through": [20, 8], "end": [18, 10]}),
        {"entity_id": "chord", "type": "line", "start": [18, 10], "end": [18, 6]},
    ]
    line_anchor = {"constraint_id": "triangle-anchor", "kind": fixed_kind,
                   "entity_ids": ["triangle-bottom"]}
    if fixed_kind == "fixed_point":
        line_anchor["value"] = 0.5
    sketch = {"sketch_id": "mixedwire", "name": "混合多轮廓定位", "plane": "XY",
              "origin": origin, "entities": entities, "constraints": [
                  {"constraint_id": "bottom-length", "kind": "length", "entity_ids": ["triangle-bottom"], "value": 7},
                  {"constraint_id": "right-length", "kind": "length", "entity_ids": ["triangle-right"], "value": 6},
                  {"constraint_id": "right-angle", "kind": "angle", "entity_ids": ["triangle-bottom", "triangle-right"], "value": -90},
                  {"constraint_id": "bottom-orientation", "kind": "orientation", "entity_ids": ["triangle-bottom"], "value": 30},
                  line_anchor,
                  {"constraint_id": "bottom-right", "kind": "coincident", "entity_ids": ["triangle-bottom", "triangle-right"]},
                  {"constraint_id": "right-slope", "kind": "coincident", "entity_ids": ["triangle-right", "triangle-slope"]},
                  {"constraint_id": "slope-bottom", "kind": "coincident", "entity_ids": ["triangle-slope", "triangle-bottom"]},
                  {"constraint_id": "circle-fixed", "kind": "fixed", "entity_ids": ["circle"]},
                  {"constraint_id": "arc-radius", "kind": "radius", "entity_ids": ["arc"], "value": 2},
                  {"constraint_id": "arc-angle", "kind": "arc_angle", "entity_ids": ["arc"], "value": 180},
                  {"constraint_id": "arc-chord", "kind": "coincident", "entity_ids": ["arc", "chord"]},
                  {"constraint_id": "chord-arc", "kind": "coincident", "entity_ids": ["chord", "arc"]},
                  distance,
              ]}
    report, wires, solved_edges = solve_sketch(sketch, return_entity_edges=True)
    assert report["closed_wire_count"] == len(wires) == 3, report
    assert solved_edges["triangle-bottom"].Length() == pytest.approx(7, abs=1e-4)
    assert solved_edges["triangle-bottom"].startPoint().toTuple()[:2] == pytest.approx((6, 6), abs=1e-4)
    if fixed_kind == "fixed_point":
        assert solved_edges["triangle-bottom"].positionAt(0.5).toTuple()[:2] == pytest.approx(
            ((6 + bottom_end[0]) / 2, (6 + bottom_end[1]) / 2), abs=1e-4)
    target_edges = [solved_edges[entity_id] for entity_id in distance["entity_ids"]]
    expected_points = tuple((origin[0] + point.x, origin[1] + point.y)
                            for edge, position in zip(target_edges, measured_positions)
                            for point in (edge.positionAt(position),))
    raw_lines = {item["entity_id"]: item for item in entities if item["type"] == "line"}
    raw_points = [tuple(line["start"][axis] + position * (line["end"][axis] - line["start"][axis])
                        for axis in range(2))
                  for entity_id, position in zip(distance["entity_ids"], measured_positions)
                  for line in (raw_lines[entity_id],)]
    assert math.dist(*raw_points) != pytest.approx(value, abs=0.1)
    assert math.dist(*expected_points) == pytest.approx(value, abs=1e-4)
    expected_angle_points = tuple((origin[0] + point.x, origin[1] + point.y)
                                  for point in (solved_edges["triangle-bottom"].endPoint(),
                                                solved_edges["triangle-bottom"].startPoint(),
                                                solved_edges["triangle-right"].endPoint()))
    assert math.dist(expected_angle_points[0], expected_angle_points[1]) == pytest.approx(7, abs=1e-4)
    assert math.dist(expected_angle_points[0], expected_angle_points[2]) == pytest.approx(6, abs=1e-4)

    cutters = [cq.Solid.extrudeLinear(wire, [], cq.Vector(0, 0, -5 if reverse else 5)).translate(origin)
               for wire in wires]
    stock = cq.Solid.makeBox(44, 44, 5, cq.Vector(-12, -12, 0))
    root = stock.cut(cq.Compound.makeCompound(cutters)).clean()

    def tilted_shape(solid):
        return (solid.rotate((0, 0, 0), (0, 0, 1), 20).translate((4, 2, 1))
                .rotate((0, 0, 0), (1, 1, 0), 30).translate((60, -10, 8)))

    tilted = tilted_shape(root)
    q = math.sin(math.pi / 12) / math.sqrt(2)
    project = {
        "current_version": 1,
        "features": [{"feature_id": "mixedwire-cut", "name": "混合多轮廓切削", "type": "cut",
            "target_definition_id": "cnc", "parameters": {"sketch_id": "mixedwire", "length": 5, "reverse": reverse}}],
        "sketches": [sketch],
        "instances": [
            {"instance_id": "cnc-root", "definition_id": "cnc", "pose": {
                "translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}},
            {"instance_id": "tilted-parent", "definition_id": "fixture", "pose": {
                "translation_mm": [60, -10, 8], "rotation_xyzw": [q, q, 0, math.cos(math.pi / 12)]}},
            {"instance_id": "cnc-tilted", "definition_id": "cnc", "parent_instance_id": "tilted-parent", "pose": {
                "translation_mm": [4, 2, 1], "rotation_xyzw": [0, 0, math.sin(math.pi / 18), math.cos(math.pi / 18)]}},
        ],
        "part_definitions": [{"definition_id": "cnc", "manufacturing": {"process": "cnc"}}],
        "drawing_annotations": [{"annotation_id": "triangle-distance", "sketch_id": "mixedwire",
            "constraint_id": "triangle-distance", "kind": "linear", "value": 0.1,
            "source_kind": "user_instruction", "source_reference": "测试尺寸"},
            {"annotation_id": "triangle-angle", "sketch_id": "mixedwire",
             "constraint_id": "right-angle", "kind": "angular", "value": 1,
             "source_kind": "user_instruction", "source_reference": "测试角度"}],
    }

    def read_step(tilted_solid, name):
        solids = (("cnc-root", root), ("cnc-tilted", tilted_solid))
        project["geometry"] = {"parts": [{
            "part_id": instance_id, "feature_ids": ["mixedwire-cut"], "name": instance_id,
            "kind": "manufactured", "bbox": {
                "min": [box.xmin, box.ymin, box.zmin], "max": [box.xmax, box.ymax, box.zmax]},
            "volume_mm3": solid.Volume(), "solid_count": 1,
        } for instance_id, solid in solids for box in (solid.BoundingBox(),)]}
        path = tmp_path / f"{name}.step"
        cq.exporters.export(cq.Compound.makeCompound([solid for _, solid in solids]), str(path))
        readback = cq.importers.importStep(str(path)).val()
        assert readback.isValid() and len(readback.Solids()) == 2
        return readback

    distance_step = read_step(tilted, "tilted-distance")
    from app.drawing import _instance_location, _sketch_arc_cylinder_face, _step_solid_matches_part
    tilted_instance = next(item for item in project["instances"] if item["instance_id"] == "cnc-tilted")
    tilted_instances = {item["instance_id"]: item for item in project["instances"]}
    tilted_part = next(item for item in project["geometry"]["parts"] if item["part_id"] == "cnc-tilted")
    tilted_solid = next(solid for solid in distance_step.Solids() if _step_solid_matches_part(solid, tilted_part))
    tilted_local_solid = tilted_solid.moved(_instance_location(tilted_instance, tilted_instances).inverse)
    feature = project["features"][0]
    for constraint in sketch["constraints"]:
        if constraint["constraint_id"] in ("arc-radius", "arc-angle"):
            assert _sketch_arc_cylinder_face(tilted_local_solid, feature, sketch, {}, {}, constraint) is not None
    projections, statuses = _step_dimension_annotations(project, distance_step)
    step_sha256 = file_record(tmp_path / "tilted-distance.step")["sha256"]
    assert statuses == {annotation_id: "已唯一映射 2 个同版 STEP 子形状"
                        for annotation_id in ("triangle-distance", "triangle-angle")}
    assert len(projections) == 4
    local_endpoints = [(origin[0] + point.x, origin[1] + point.y)
                       for edge in target_edges for point in (edge.startPoint(), edge.endPoint())]
    expected_bounds = tuple((min(point[axis] for point in local_endpoints),
                             max(point[axis] for point in local_endpoints)) for axis in range(2))
    for projection in projections:
        is_distance = projection["annotation"]["annotation_id"] == "triangle-distance"
        tilted_instance = projection["part"]["part_id"] == "cnc-tilted"
        if is_distance:
            assert projection["subshape_kind"] == "sketch-polygon-distance"
            assert projection["view_name"] == (("零件局部坐标 / 俯视 / XY 多边形定位间距"
                                                  if tilted_instance else "俯视 / XY 多边形定位间距"))
            for actual, expected in zip(projection["constraint_points"], expected_points):
                assert actual == pytest.approx(expected, abs=1e-4)
            assert math.dist(*projection["constraint_points"]) == pytest.approx(value, abs=1e-4)
            label = f"{value:g} ±0.1 mm"
        else:
            assert projection["subshape_kind"] == "sketch-polygon-angle"
            assert projection["view_name"] == (("零件局部坐标 / 俯视 / XY 草图角度"
                                                  if tilted_instance else "俯视 / XY 草图角度"))
            for actual, expected in zip(projection["angle_geometry"][:3], expected_angle_points):
                assert actual == pytest.approx(expected, abs=1e-4)
            assert projection["angle_geometry"][3] == pytest.approx(90)
            assert projection["sketch_constraint"]["value"] == -90
            label = "90° ±1°"
        assert sorted(face.Area() for face in projection["shape"].Faces()) == pytest.approx([30, 35], abs=1e-4)
        for axis in range(2):
            coordinates = [point[axis] for path in projection["paths"] for point in path]
            assert (min(coordinates), max(coordinates)) == pytest.approx(expected_bounds[axis], abs=1e-4)
        fig = _draw_step_dimension_page(projection, _font(), project, step_sha256)
        try:
            fig.canvas.draw()
            for extension in ("png", "pdf"):
                fig.savefig(tmp_path / f"{projection['annotation']['annotation_id']}-{projection['part']['part_id']}.{extension}")
            assert any(label in item.get_text() for item in fig.axes[0].texts)
            assert any(item.get_text() == "" and getattr(item, "arrow_patch", None) is not None
                       for item in fig.axes[0].texts)
        finally:
            plt.close(fig)

    for annotation_id, constraint_id, kind, tolerance in (
            ("arc-radius", "arc-radius", "linear", 0.1),
            ("arc-angle", "arc-angle", "angular", 1),
            ("triangle-orientation", "bottom-orientation", "angular", 1)):
        project["drawing_annotations"].append({
            "annotation_id": annotation_id, "sketch_id": "mixedwire", "constraint_id": constraint_id,
            "kind": kind, "value": tolerance, "source_kind": "user_instruction", "source_reference": "倾斜来源局部尺寸"})
    project["drawing_annotations"].append({
        "annotation_id": "cut-depth", "feature_id": "mixedwire-cut", "parameter": "length",
        "kind": "linear", "value": 0.1, "source_kind": "user_instruction", "source_reference": "实际切深"})
    projections, statuses = _step_dimension_annotations(project, read_step(tilted, "tilted-all-targets"))
    assert statuses == {annotation_id: "已唯一映射 2 个同版 STEP 子形状"
                        for annotation_id in ("triangle-distance", "triangle-angle", "arc-radius", "arc-angle",
                                              "triangle-orientation", "cut-depth")}, statuses
    assert len(projections) == 12, statuses
    kinds = {"arc-radius": "sketch-arc-radius", "arc-angle": "sketch-arc-angle",
             "triangle-orientation": "sketch-polygon-orientation",
             "cut-depth": "sketch-multiwire-cut"}
    for annotation_id, subshape_kind in kinds.items():
        pages = [item for item in projections if item["annotation"]["annotation_id"] == annotation_id]
        assert len(pages) == 2 and all(item["subshape_kind"] == subshape_kind for item in pages)
        original = next(item for item in pages if item["part"]["part_id"] == "cnc-root")
        local = next(item for item in pages if item["part"]["part_id"] == "cnc-tilted")
        assert local["view_name"].startswith("零件局部坐标 / ")
        assert local["model_size"] == pytest.approx(original["model_size"], abs=1e-4)
        if annotation_id == "triangle-orientation":
            assert local["orientation_geometry"][4] == pytest.approx(math.radians(30))
        for key in ("radius_geometry", "arc_geometry", "orientation_geometry", "constraint_points"):
            if original.get(key) is not None:
                if key == "orientation_geometry":
                    assert local[key][2] == pytest.approx(original[key][2], abs=1e-4)
                    assert local[key][4] == pytest.approx(original[key][4], abs=1e-4)
                else:
                    for actual, expected in zip(local[key], original[key]):
                        assert actual == pytest.approx(expected, abs=1e-4)
        fig = _draw_step_dimension_page(local, _font(), project, step_sha256)
        try:
            fig.canvas.draw()
            if annotation_id == "triangle-orientation":
                assert any("30° ±1°" in item.get_text() for item in fig.axes[0].texts)
            fig.savefig(tmp_path / f"{annotation_id}-cnc-tilted.pdf")
        finally:
            plt.close(fig)

    midpoint = target_edges[0].positionAt(0.5)
    missing_wall = root.cut(cq.Solid.makeCylinder(
        0.4, 5, cq.Vector(origin[0] + midpoint.x, origin[1] + midpoint.y, 0))).clean()
    projections, statuses = _step_dimension_annotations(
        project, read_step(tilted_shape(missing_wall), "tilted-distance-missing-wall"))
    assert {item["annotation"]["annotation_id"] for item in projections} == {"arc-radius", "arc-angle"}
    for annotation_id in ("triangle-distance", "triangle-angle", "triangle-orientation", "cut-depth"):
        assert statuses[annotation_id].startswith("仅参数索引：")
    assert statuses["arc-radius"] == statuses["arc-angle"] == "已唯一映射 2 个同版 STEP 子形状"


def test_tilted_single_arc_chord_profile_maps_final_step_radius_angle_and_depth(tmp_path):
    from app.cad import _pose_location
    from app.sketch_solver import solve_sketch

    half_chord = 3 * math.cos(math.pi / 6)
    sketch = {"sketch_id": "d-profile", "name": "圆弧加弦", "plane": "XY", "origin": [0, 0, 0],
              "entities": [
                  authored_arc({"entity_id": "arc", "type": "arc", "start": [half_chord, 1.5],
                   "through": [0, 3], "end": [-half_chord, 1.5]}),
                  {"entity_id": "chord", "type": "line", "start": [-half_chord, 1.5],
                   "end": [half_chord, 1.5]},
              ], "constraints": [
                  {"constraint_id": "arc-radius", "kind": "radius", "entity_ids": ["arc"], "value": 3},
                  {"constraint_id": "arc-angle", "kind": "arc_angle", "entity_ids": ["arc"], "value": 120},
                  {"constraint_id": "arc-chord-a", "kind": "coincident", "entity_ids": ["arc", "chord"]},
                  {"constraint_id": "arc-chord-b", "kind": "coincident", "entity_ids": ["chord", "arc"]},
              ]}
    report, wires, entity_edges = solve_sketch(sketch, return_entity_edges=True)
    assert report["closed_wire_count"] == len(wires) == 1, report
    chord = entity_edges["chord"]
    chord_start = [chord.startPoint().x, chord.startPoint().y]
    chord_end = [chord.endPoint().x, chord.endPoint().y]
    chord_length = chord.Length()
    stock = cq.Solid.makeBox(20, 20, 6, cq.Vector(-10, -10, 0))
    local_shape = stock.cut(cq.Solid.extrudeLinear(wires[0], [], cq.Vector(0, 0, 6))).clean()
    assert local_shape.isValid() and len(local_shape.Solids()) == 1

    q = math.sin(math.pi / 12) / math.sqrt(2)
    pose = {"translation_mm": [40, 30, 15], "rotation_xyzw": [q, q, 0, math.cos(math.pi / 12)]}
    tilted_shape = local_shape.moved(_pose_location(pose))
    step_path = tmp_path / "tilted-single-d-profile.step"
    cq.exporters.export(tilted_shape, str(step_path))
    step_shape = cq.importers.importStep(str(step_path)).val()
    assert step_shape.isValid() and len(step_shape.Solids()) == 1
    box = tilted_shape.BoundingBox()
    feature = {"feature_id": "d-cut", "name": "D形切削", "type": "cut", "depends_on": [],
               "target_definition_id": "cnc", "parameters": {"sketch_id": "d-profile", "length": 6}}
    part = {"part_id": "cnc-tilted", "feature_ids": ["d-cut"], "name": "倾斜 CNC 件",
            "kind": "manufactured", "volume_mm3": local_shape.Volume(), "solid_count": 1,
            "bbox": {"min": [box.xmin, box.ymin, box.zmin], "max": [box.xmax, box.ymax, box.zmax]}}
    project = {
        "id": "tilted-d-profile", "name": "倾斜 D 形切削", "current_version": 1,
        "created_at": "2026-10-26T00:00:00+00:00", "history": [{"at": "2026-10-26T00:00:00+00:00"}],
        "features": [feature], "sketches": [sketch],
        "instances": [{"instance_id": "cnc-tilted", "definition_id": "cnc", "name": "倾斜 CNC 件",
                        "pose": pose}],
        "part_definitions": [{"definition_id": "cnc", "name": "CNC 件",
                               "manufacturing": {"process": "cnc"}}],
        "geometry": {"exact": {"valid": True, "volume_mm3": tilted_shape.Volume(), "solid_count": 1},
                     "bounding_box": {"min": [box.xmin, box.ymin, box.zmin],
                                      "max": [box.xmax, box.ymax, box.zmax]},
                     "parts": [part]},
        "drawing_annotations": [
            {"annotation_id": "d-cut-length", "feature_id": "d-cut", "parameter": "length",
             "kind": "linear", "value": 0.1, "source_kind": "user_instruction", "source_reference": "D形切深"},
            {"annotation_id": "d-radius", "sketch_id": "d-profile", "constraint_id": "arc-radius",
             "kind": "linear", "value": 0.1, "source_kind": "user_instruction", "source_reference": "D形圆弧半径"},
            {"annotation_id": "d-arc-angle", "sketch_id": "d-profile", "constraint_id": "arc-angle",
             "kind": "angular", "value": 1, "source_kind": "user_instruction", "source_reference": "D形圆弧角"},
        ], "checks": [],
    }

    projections, statuses = _step_dimension_annotations(project, step_shape)
    assert statuses == {key: "已唯一映射 1 个同版 STEP 子形状"
                        for key in ("d-cut-length", "d-radius", "d-arc-angle")}
    assert len(projections) == 3, statuses
    by_id = {item["annotation"]["annotation_id"]: item for item in projections}
    assert by_id["d-cut-length"]["subshape_kind"] == "sketch-arc-cut"
    assert by_id["d-radius"]["subshape_kind"] == "sketch-arc-radius"
    assert by_id["d-radius"]["radius_geometry"][2] == pytest.approx(3, abs=1e-4)
    assert by_id["d-arc-angle"]["subshape_kind"] == "sketch-arc-angle"
    assert by_id["d-arc-angle"]["arc_geometry"][2] == pytest.approx(3, abs=1e-4)
    assert abs(math.degrees(by_id["d-arc-angle"]["arc_geometry"][4])) == pytest.approx(120, abs=1e-3)
    for projection in projections:
        assert projection["view_name"].startswith(("零件局部坐标 / ", "沿切削轴 / "))
        figure = _draw_step_dimension_page(projection, _font(), project, file_record(step_path)["sha256"])
        try:
            figure.canvas.draw()
            assert figure.axes[0].lines
            figure.savefig(tmp_path / f"{projection['annotation']['annotation_id']}.png")
        finally:
            plt.close(figure)

    pdf = create_drawing_pdf(project, step_path, file_record(step_path)["sha256"], 0.2, None, None)
    assert pdf.startswith(b"%PDF-")
    (tmp_path / "tilted-single-d-profile.pdf").write_bytes(pdf)

    duplicate_entities = []
    for item in sketch["entities"]:
        duplicate = {**item, "entity_id": f"{item['entity_id']}-copy"}
        for key in ("start", "through", "end"):
            if key in item:
                duplicate[key] = [item[key][0] - 10, item[key][1]]
        if item["type"] == "arc":
            duplicate["support_circle"] = {
                "center_mm": [item["support_circle"]["center_mm"][0] - 10, item["support_circle"]["center_mm"][1]],
                "radius_mm": item["support_circle"]["radius_mm"],
            }
        duplicate_entities.append(duplicate)
    duplicate_sketch = {
        **sketch, "sketch_id": "d-profile-copy", "name": "圆弧加弦副本", "origin": [10, 0, 0],
        "entities": duplicate_entities,
        "constraints": [{**item, "constraint_id": f"{item['constraint_id']}-copy",
                         "entity_ids": [f"{entity_id}-copy" for entity_id in item["entity_ids"]]}
                        for item in sketch["constraints"]],
    }
    duplicate_feature = {**feature, "feature_id": "d-cut-copy", "name": "D形切削副本",
                         "parameters": {**feature["parameters"], "sketch_id": "d-profile-copy"}}
    duplicate_annotations = [
        {**project["drawing_annotations"][0], "annotation_id": "d-cut-copy-length",
         "feature_id": "d-cut-copy"},
        {**project["drawing_annotations"][1], "annotation_id": "d-copy-radius",
         "sketch_id": "d-profile-copy", "constraint_id": "arc-radius-copy"},
        {**project["drawing_annotations"][2], "annotation_id": "d-copy-arc-angle",
         "sketch_id": "d-profile-copy", "constraint_id": "arc-angle-copy"},
    ]
    duplicate_project = {**project, "features": [feature, duplicate_feature],
                         "sketches": [sketch, duplicate_sketch],
                         "geometry": {**project["geometry"], "parts": [
                             {**part, "feature_ids": ["d-cut", "d-cut-copy"]}]},
                         "drawing_annotations": [*project["drawing_annotations"], *duplicate_annotations]}
    from app.drawing import _duplicate_profile_feature
    shifted_sketch = {**duplicate_sketch, "origin": [10.001, 0, 0]}
    assert not _duplicate_profile_feature(
        [feature], {"d-profile": sketch, "d-profile-copy": shifted_sketch}, duplicate_feature)
    duplicate_projections, duplicate_statuses = _step_dimension_annotations(duplicate_project, step_shape)
    duplicate_annotation_ids = {item["annotation_id"] for item in duplicate_project["drawing_annotations"]}
    assert duplicate_projections == []
    assert duplicate_statuses == {
        annotation_id: "仅参数索引：不同草图引用同一 STEP 侧壁"
        for annotation_id in duplicate_annotation_ids
    }
    duplicate_pdf = create_drawing_pdf(
        duplicate_project, step_path, file_record(step_path)["sha256"], 0.2, None, None)
    assert duplicate_pdf.startswith(b"%PDF-")
    (tmp_path / "duplicate-d-profile-source-only.pdf").write_bytes(duplicate_pdf)

    shared_arc_sketch = {
        "sketch_id": "d-profile-shared-arc", "name": "共享圆弧不同闭合轮廓", "plane": "XY",
        "origin": [0, 0, 0],
        "entities": [
            {**sketch["entities"][0], "entity_id": "shared-arc"},
            {"entity_id": "left-leg", "type": "line", "start": [-half_chord, 1.5], "end": [0, -2]},
            {"entity_id": "right-leg", "type": "line", "start": [0, -2], "end": [half_chord, 1.5]},
        ],
        "constraints": [
            {"constraint_id": "shared-radius", "kind": "radius", "entity_ids": ["shared-arc"], "value": 3},
            {"constraint_id": "shared-angle", "kind": "arc_angle", "entity_ids": ["shared-arc"], "value": 120},
            {"constraint_id": "shared-left", "kind": "coincident", "entity_ids": ["shared-arc", "left-leg"]},
            {"constraint_id": "shared-bottom", "kind": "coincident", "entity_ids": ["left-leg", "right-leg"]},
            {"constraint_id": "shared-right", "kind": "coincident", "entity_ids": ["right-leg", "shared-arc"]},
        ],
    }
    shared_report, shared_wires = solve_sketch(shared_arc_sketch, return_wires=True)
    assert shared_report["closed_wire_count"] == len(shared_wires) == 1, shared_report
    shared_feature = {**feature, "feature_id": "d-cut-shared-arc", "name": "共享圆弧切削",
                      "parameters": {**feature["parameters"], "sketch_id": "d-profile-shared-arc"}}
    shared_annotations = [
        {**project["drawing_annotations"][0], "annotation_id": "shared-arc-length",
         "feature_id": "d-cut-shared-arc"},
        {**project["drawing_annotations"][1], "annotation_id": "shared-arc-radius",
         "sketch_id": "d-profile-shared-arc", "constraint_id": "shared-radius"},
        {**project["drawing_annotations"][2], "annotation_id": "shared-arc-angle",
         "sketch_id": "d-profile-shared-arc", "constraint_id": "shared-angle"},
    ]
    shared_project = {**project, "features": [feature, shared_feature],
                      "sketches": [sketch, shared_arc_sketch],
                      "geometry": {**project["geometry"], "parts": [
                          {**part, "feature_ids": ["d-cut", "d-cut-shared-arc"]}]},
                      "drawing_annotations": [*project["drawing_annotations"], *shared_annotations]}
    shared_projections, shared_statuses = _step_dimension_annotations(shared_project, step_shape)
    shared_annotation_ids = {item["annotation_id"] for item in shared_project["drawing_annotations"]}
    assert shared_projections == []
    assert shared_statuses == {
        annotation_id: "仅参数索引：不同草图引用同一 STEP 侧壁"
        for annotation_id in shared_annotation_ids
    }
    shared_pdf = create_drawing_pdf(
        shared_project, step_path, file_record(step_path)["sha256"], 0.2, None, None)
    assert shared_pdf.startswith(b"%PDF-")
    (tmp_path / "shared-arc-wall-source-only.pdf").write_bytes(shared_pdf)

    shared_start = [chord_start[0] - 10, chord_start[1]]
    shared_end = [chord_end[0] - 10, chord_end[1]]
    shared_apex = [-10, 3]
    shared_line_sketch = {
        "sketch_id": "d-profile-shared-line", "name": "共享直线不同闭合轮廓", "plane": "XY",
        "origin": [10, 0, 0],
        "entities": [
            {"entity_id": "shared-chord", "type": "line",
             "start": shared_end, "end": shared_start},
            {"entity_id": "shared-left", "type": "line",
             "start": shared_start, "end": shared_apex},
            {"entity_id": "shared-right", "type": "line",
             "start": shared_apex, "end": shared_end},
        ],
        "constraints": [
            {"constraint_id": "shared-chord-fixed", "kind": "fixed", "entity_ids": ["shared-chord"]},
            {"constraint_id": "shared-left-fixed", "kind": "fixed", "entity_ids": ["shared-left"]},
            {"constraint_id": "shared-right-fixed", "kind": "fixed", "entity_ids": ["shared-right"]},
        ],
    }
    shared_line_report, shared_line_wires = solve_sketch(shared_line_sketch, return_wires=True)
    assert shared_line_report["closed_wire_count"] == len(shared_line_wires) == 1, shared_line_report
    shared_line_sketch["constraints"].append({
        "constraint_id": "shared-chord-length", "kind": "length",
        "entity_ids": ["shared-chord"], "value": chord_length,
    })
    shared_line_cutter = cq.Solid.extrudeLinear(
        shared_line_wires[0].translate((10, 0, 0)), [], cq.Vector(0, 0, 6))
    shared_line_shape = local_shape.cut(shared_line_cutter).clean()
    assert shared_line_shape.isValid() and len(shared_line_shape.Solids()) == 1
    assert shared_line_shape.Volume() == pytest.approx(local_shape.Volume(), abs=1e-4)
    shared_line_tilted = shared_line_shape.moved(_pose_location(pose))
    shared_line_step_path = tmp_path / "tilted-shared-line-wall.step"
    cq.exporters.export(shared_line_tilted, str(shared_line_step_path))
    shared_line_step_shape = cq.importers.importStep(str(shared_line_step_path)).val()
    assert shared_line_step_shape.isValid() and len(shared_line_step_shape.Solids()) == 1
    shared_line_feature = {**feature, "feature_id": "d-cut-shared-line", "name": "共享直线切削",
                           "parameters": {**feature["parameters"], "sketch_id": "d-profile-shared-line"}}
    shared_line_annotations = [
        {**project["drawing_annotations"][0], "annotation_id": "shared-line-depth",
         "feature_id": "d-cut-shared-line"},
        {"annotation_id": "shared-line-length", "sketch_id": "d-profile-shared-line",
         "constraint_id": "shared-chord-length", "kind": "linear", "value": 0.1,
         "source_kind": "user_instruction", "source_reference": "共享弦长"},
    ]
    shared_line_project = {**project, "features": [feature, shared_line_feature],
                           "sketches": [sketch, shared_line_sketch],
                           "geometry": {**project["geometry"], "parts": [
                               {**part, "feature_ids": ["d-cut", "d-cut-shared-line"]}]},
                           "drawing_annotations": [*project["drawing_annotations"], *shared_line_annotations]}
    shared_line_projections, shared_line_statuses = _step_dimension_annotations(
        shared_line_project, shared_line_step_shape)
    shared_line_annotation_ids = {item["annotation_id"] for item in shared_line_project["drawing_annotations"]}
    assert shared_line_projections == [], shared_line_statuses
    assert shared_line_statuses == {
        "d-cut-length": "仅参数索引：不同草图引用同一 STEP 侧壁",
        "d-radius": "仅参数索引：不同草图引用同一 STEP 侧壁",
        "d-arc-angle": "仅参数索引：不同草图引用同一 STEP 侧壁",
        "shared-line-depth": "仅参数索引：不同草图引用同一 STEP 多边形切削侧壁",
        "shared-line-length": "仅参数索引：不同草图引用同一 STEP 多边形侧壁",
    }
    shared_line_pdf = create_drawing_pdf(
        shared_line_project, shared_line_step_path, file_record(shared_line_step_path)["sha256"],
        0.2, None, None)
    assert shared_line_pdf.startswith(b"%PDF-")
    shared_line_pdf_path = tmp_path / "shared-line-wall-source-only.pdf"
    shared_line_pdf_path.write_bytes(shared_line_pdf)
    import shutil
    import subprocess
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        text = subprocess.run([pdftotext, "-raw", str(shared_line_pdf_path), "-"],
                              check=True, capture_output=True, text=True).stdout
        compact = "".join(text.split())
        assert all(item["source_reference"].replace(" ", "") in compact
                   for item in shared_line_annotations)
        assert compact.count("仅参数索引") >= len(shared_line_annotation_ids)

    damaged = local_shape.cut(cq.Solid.makeCylinder(0.6, 6, cq.Vector(0, 3, 0))).clean()
    assert damaged.isValid() and len(damaged.Solids()) == 1
    damaged_tilted = damaged.moved(_pose_location(pose))
    damaged_path = tmp_path / "tilted-single-d-profile-missing-wall.step"
    cq.exporters.export(damaged_tilted, str(damaged_path))
    damaged_step = cq.importers.importStep(str(damaged_path)).val()
    damaged_box = damaged_tilted.BoundingBox()
    project["geometry"]["exact"]["volume_mm3"] = damaged_tilted.Volume()
    project["geometry"]["bounding_box"] = {
        "min": [damaged_box.xmin, damaged_box.ymin, damaged_box.zmin],
        "max": [damaged_box.xmax, damaged_box.ymax, damaged_box.zmax],
    }
    project["geometry"]["parts"][0].update(
        volume_mm3=damaged.Volume(),
        bbox={"min": [damaged_box.xmin, damaged_box.ymin, damaged_box.zmin],
              "max": [damaged_box.xmax, damaged_box.ymax, damaged_box.zmax]},
    )
    damaged_projections, damaged_statuses = _step_dimension_annotations(project, damaged_step)
    assert damaged_projections == []
    assert all(status.startswith("仅参数索引：") for status in damaged_statuses.values())


def test_tilted_single_rectangle_maps_entity_dimensions_and_rejects_missing_wall(tmp_path):
    from app.cad import _pose_location
    from app.sketch_solver import solve_sketch

    points = ((0, 0), (10, 0), (10, 6), (0, 6))
    entity_ids = ("bottom", "right", "top", "left")
    sketch = {"sketch_id": "rect-profile", "name": "受约束矩形", "plane": "XY", "origin": [0, 0, 0],
              "entities": [{"entity_id": key, "type": "line", "start": list(points[index]),
                            "end": list(points[(index + 1) % 4])} for index, key in enumerate(entity_ids)],
              "constraints": [
                  {"constraint_id": "bottom-length", "kind": "length", "entity_ids": ["bottom"], "value": 10},
                  {"constraint_id": "right-length", "kind": "length", "entity_ids": ["right"], "value": 6},
                  {"constraint_id": "bottom-orientation", "kind": "orientation", "entity_ids": ["bottom"], "value": 0},
                  {"constraint_id": "bottom-top-distance", "kind": "distance", "entity_ids": ["bottom", "top"],
                   "positions": [0.5, 0.5], "value": 6},
                  {"constraint_id": "bottom-right-angle", "kind": "angle", "entity_ids": ["bottom", "right"],
                   "value": -90},
                  {"constraint_id": "bottom-right-join", "kind": "coincident", "entity_ids": ["bottom", "right"]},
                  {"constraint_id": "right-top-join", "kind": "coincident", "entity_ids": ["right", "top"]},
                  {"constraint_id": "top-left-join", "kind": "coincident", "entity_ids": ["top", "left"]},
                  {"constraint_id": "left-bottom-join", "kind": "coincident", "entity_ids": ["left", "bottom"]},
              ]}
    report, wires, solved_edges = solve_sketch(sketch, return_entity_edges=True)
    assert report["closed_wire_count"] == len(wires) == 1, report
    assert solved_edges["bottom"].Length() == pytest.approx(10, abs=1e-4)
    stock = cq.Solid.makeBox(30, 25, 5, cq.Vector(-5, -5, 0))
    local_shape = stock.cut(cq.Solid.extrudeLinear(wires[0], [], cq.Vector(0, 0, 5))).clean()
    assert local_shape.isValid() and len(local_shape.Solids()) == 1

    q = math.sin(math.pi / 12) / math.sqrt(2)
    pose = {"translation_mm": [40, 30, 15], "rotation_xyzw": [q, q, 0, math.cos(math.pi / 12)]}
    tilted_shape = local_shape.moved(_pose_location(pose))
    step_path = tmp_path / "tilted-single-rectangle.step"
    cq.exporters.export(tilted_shape, str(step_path))
    step_shape = cq.importers.importStep(str(step_path)).val()
    assert step_shape.isValid() and len(step_shape.Solids()) == 1
    box = tilted_shape.BoundingBox()
    feature = {"feature_id": "rect-cut", "name": "矩形切削", "type": "cut", "depends_on": [],
               "target_definition_id": "cnc", "parameters": {"sketch_id": "rect-profile", "length": 5}}
    project = {
        "id": "tilted-rectangle", "name": "倾斜矩形切削", "current_version": 1,
        "created_at": "2026-10-26T00:00:00+00:00", "history": [{"at": "2026-10-26T00:00:00+00:00"}],
        "features": [feature], "sketches": [sketch],
        "instances": [{"instance_id": "cnc-tilted", "definition_id": "cnc", "name": "倾斜 CNC 件",
                        "pose": pose}],
        "part_definitions": [{"definition_id": "cnc", "name": "CNC 件",
                               "manufacturing": {"process": "cnc"}}],
        "geometry": {"exact": {"valid": True, "volume_mm3": tilted_shape.Volume(), "solid_count": 1},
                     "bounding_box": {"min": [box.xmin, box.ymin, box.zmin],
                                      "max": [box.xmax, box.ymax, box.zmax]},
                     "parts": [{"part_id": "cnc-tilted", "feature_ids": ["rect-cut"], "name": "倾斜 CNC 件",
                                "kind": "manufactured", "volume_mm3": local_shape.Volume(), "solid_count": 1,
                                "bbox": {"min": [box.xmin, box.ymin, box.zmin],
                                         "max": [box.xmax, box.ymax, box.zmax]}}]},
        "drawing_annotations": [
            {"annotation_id": "rect-cut-depth", "feature_id": "rect-cut", "parameter": "length",
             "kind": "linear", "value": 0.1, "source_kind": "user_instruction", "source_reference": "矩形切深"},
            {"annotation_id": "rect-length", "sketch_id": "rect-profile", "constraint_id": "bottom-length",
             "kind": "linear", "value": 0.1, "source_kind": "user_instruction", "source_reference": "矩形边长"},
            {"annotation_id": "rect-distance", "sketch_id": "rect-profile", "constraint_id": "bottom-top-distance",
             "kind": "linear", "value": 0.1, "source_kind": "user_instruction", "source_reference": "矩形定位"},
            {"annotation_id": "rect-angle", "sketch_id": "rect-profile", "constraint_id": "bottom-right-angle",
             "kind": "angular", "value": 1, "source_kind": "user_instruction", "source_reference": "矩形夹角"},
            {"annotation_id": "rect-orientation", "sketch_id": "rect-profile", "constraint_id": "bottom-orientation",
             "kind": "angular", "value": 1, "source_kind": "user_instruction", "source_reference": "矩形方向"},
        ], "checks": [],
    }
    projections, statuses = _step_dimension_annotations(project, step_shape)
    assert statuses == {key: "已唯一映射 1 个同版 STEP 子形状"
                        for key in ("rect-cut-depth", "rect-length", "rect-distance", "rect-angle", "rect-orientation")}
    assert len(projections) == 5
    by_id = {item["annotation"]["annotation_id"]: item for item in projections}
    assert by_id["rect-cut-depth"]["subshape_kind"] == "sketch-polygon-cut"
    assert by_id["rect-cut-depth"]["model_size"] == pytest.approx((5, 6), abs=1e-4)
    assert by_id["rect-length"]["subshape_kind"] == "sketch-polygon-line-length"
    assert by_id["rect-distance"]["subshape_kind"] == "sketch-polygon-distance"
    assert math.dist(*by_id["rect-distance"]["constraint_points"]) == pytest.approx(6, abs=1e-4)
    assert by_id["rect-angle"]["subshape_kind"] == "sketch-polygon-angle"
    assert by_id["rect-angle"]["angle_geometry"][3] == pytest.approx(90, abs=1e-4)
    assert by_id["rect-orientation"]["subshape_kind"] == "sketch-polygon-orientation"
    for projection in projections:
        figure = _draw_step_dimension_page(projection, _font(), project, file_record(step_path)["sha256"])
        try:
            figure.canvas.draw()
            assert figure.axes[0].lines
            figure.savefig(tmp_path / f"{projection['annotation']['annotation_id']}.png")
        finally:
            plt.close(figure)
    pdf = create_drawing_pdf(project, step_path, file_record(step_path)["sha256"], 0.2, None, None)
    assert pdf.startswith(b"%PDF-")
    (tmp_path / "tilted-single-rectangle.pdf").write_bytes(pdf)

    damaged = local_shape.cut(cq.Solid.makeCylinder(0.6, 5, cq.Vector(5, 0, 0))).clean()
    assert damaged.isValid() and len(damaged.Solids()) == 1
    damaged_tilted = damaged.moved(_pose_location(pose))
    damaged_path = tmp_path / "tilted-single-rectangle-missing-wall.step"
    cq.exporters.export(damaged_tilted, str(damaged_path))
    damaged_step = cq.importers.importStep(str(damaged_path)).val()
    damaged_box = damaged_tilted.BoundingBox()
    project["geometry"]["exact"]["volume_mm3"] = damaged_tilted.Volume()
    project["geometry"]["bounding_box"] = {
        "min": [damaged_box.xmin, damaged_box.ymin, damaged_box.zmin],
        "max": [damaged_box.xmax, damaged_box.ymax, damaged_box.zmax],
    }
    project["geometry"]["parts"][0].update(
        volume_mm3=damaged.Volume(),
        bbox={"min": [damaged_box.xmin, damaged_box.ymin, damaged_box.zmin],
              "max": [damaged_box.xmax, damaged_box.ymax, damaged_box.zmax]},
    )
    damaged_projections, damaged_statuses = _step_dimension_annotations(project, damaged_step)
    assert damaged_projections == []
    assert damaged_statuses["rect-cut-depth"] == "仅参数索引：草图切削不能唯一映射到 STEP 圆柱或多边形直壁"
    assert all(status.startswith("仅参数索引：") for status in damaged_statuses.values())


def test_overlapping_curve_profiles_do_not_double_claim_step_walls(tmp_path):
    from app.sketch_solver import solve_sketch

    radius, depth = 3, 6
    half_chord = radius * math.cos(math.pi / 6)
    circle_sketch = {
        "sketch_id": "full-circle", "name": "整圆切削", "plane": "XY", "origin": [0, 0, 0],
        "entities": [{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": radius}],
        "constraints": [{"constraint_id": "circle-radius", "kind": "radius",
                          "entity_ids": ["circle"], "value": radius}],
    }
    arc_sketch = {
        "sketch_id": "arc-chord", "name": "圆弧加弦切削", "plane": "XY", "origin": [0, 0, 0],
        "entities": [
            authored_arc({"entity_id": "arc", "type": "arc", "start": [half_chord, 1.5],
             "through": [0, 3], "end": [-half_chord, 1.5]}),
            {"entity_id": "chord", "type": "line", "start": [-half_chord, 1.5],
             "end": [half_chord, 1.5]},
        ],
        "constraints": [
            {"constraint_id": "arc-radius", "kind": "radius", "entity_ids": ["arc"], "value": radius},
            {"constraint_id": "arc-angle", "kind": "arc_angle", "entity_ids": ["arc"], "value": 120},
            {"constraint_id": "arc-chord-a", "kind": "coincident", "entity_ids": ["arc", "chord"]},
            {"constraint_id": "arc-chord-b", "kind": "coincident", "entity_ids": ["chord", "arc"]},
        ],
    }
    report, arc_wires, arc_entity_edges = solve_sketch(arc_sketch, return_entity_edges=True)
    assert report["closed_wire_count"] == len(arc_wires) == 1, report
    circle = arc_entity_edges["arc"]._geomAdaptor().Circle()
    circle_center = [circle.Location().X(), circle.Location().Y()]
    circle_sketch["entities"][0]["center"] = circle_center
    stock = cq.Solid.makeBox(20, 20, depth, cq.Vector(-10, -10, 0))
    circle_cut = cq.Solid.makeCylinder(radius, depth, cq.Vector(*circle_center, 0))
    arc_cut = cq.Solid.extrudeLinear(arc_wires[0], [], cq.Vector(0, 0, depth))
    final_shape = stock.cut(circle_cut).cut(arc_cut).clean()
    circle_only_shape = stock.cut(circle_cut).clean()
    assert final_shape.isValid() and len(final_shape.Solids()) == 1
    assert final_shape.Volume() == pytest.approx(circle_only_shape.Volume(), abs=1e-4)
    step_path = tmp_path / "full-circle-and-arc-shared-wall.step"
    cq.exporters.export(final_shape, str(step_path))
    step_shape = cq.importers.importStep(str(step_path)).val()
    assert step_shape.isValid() and len(step_shape.Solids()) == 1
    box = step_shape.BoundingBox()

    circle_feature = {"feature_id": "circle-cut", "name": "整圆切削", "type": "cut",
                      "target_definition_id": "cnc",
                      "parameters": {"sketch_id": "full-circle", "length": depth, "reverse": False}}
    arc_feature = {"feature_id": "arc-cut", "name": "圆弧切削", "type": "cut",
                   "target_definition_id": "cnc",
                   "parameters": {"sketch_id": "arc-chord", "length": depth, "reverse": False}}
    project = {
        "id": "full-circle-arc-shared-wall", "name": "整圆与圆弧共壁", "current_version": 1,
        "created_at": "2026-10-26T00:00:00+00:00", "history": [{"at": "2026-10-26T00:00:00+00:00"}],
        "features": [circle_feature, arc_feature], "sketches": [circle_sketch, arc_sketch],
        "instances": [{"instance_id": "cnc", "definition_id": "cnc", "name": "CNC 件",
                        "pose": {"translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}}],
        "part_definitions": [{"definition_id": "cnc", "name": "CNC 件",
                               "manufacturing": {"process": "cnc"}}],
        "geometry": {
            "exact": {"valid": True, "volume_mm3": step_shape.Volume(), "solid_count": 1},
            "bounding_box": {"min": [box.xmin, box.ymin, box.zmin],
                             "max": [box.xmax, box.ymax, box.zmax]},
            "parts": [{"part_id": "cnc", "feature_ids": ["circle-cut", "arc-cut"],
                       "name": "CNC 件", "kind": "manufactured", "volume_mm3": step_shape.Volume(),
                       "solid_count": 1,
                       "bbox": {"min": [box.xmin, box.ymin, box.zmin],
                                "max": [box.xmax, box.ymax, box.zmax]}}],
        },
        "drawing_annotations": [
            {"annotation_id": "circle-depth", "feature_id": "circle-cut", "parameter": "length",
             "kind": "linear", "value": 0.1, "source_kind": "user_instruction", "source_reference": "整圆切深"},
            {"annotation_id": "circle-radius", "sketch_id": "full-circle", "constraint_id": "circle-radius",
             "kind": "linear", "value": 0.1, "source_kind": "user_instruction", "source_reference": "整圆半径"},
            {"annotation_id": "arc-depth", "feature_id": "arc-cut", "parameter": "length",
             "kind": "linear", "value": 0.1, "source_kind": "user_instruction", "source_reference": "圆弧切深"},
            {"annotation_id": "arc-radius", "sketch_id": "arc-chord", "constraint_id": "arc-radius",
             "kind": "linear", "value": 0.1, "source_kind": "user_instruction", "source_reference": "圆弧半径"},
            {"annotation_id": "arc-angle", "sketch_id": "arc-chord", "constraint_id": "arc-angle",
             "kind": "angular", "value": 1, "source_kind": "user_instruction", "source_reference": "圆弧角度"},
        ],
        "checks": [],
    }
    projections, statuses = _step_dimension_annotations(project, step_shape)
    assert {item["annotation"]["annotation_id"] for item in projections} == {"arc-radius", "arc-angle"}, statuses
    assert statuses == {
        "circle-depth": "仅参数索引：草图切削不能唯一映射到 STEP 圆柱或多边形直壁",
        "circle-radius": "仅参数索引：圆半径、位置和轴向范围不能唯一匹配 STEP 圆柱",
        "arc-depth": "仅参数索引：圆弧和弦线不能唯一映射到 STEP 切削侧壁",
        "arc-radius": "已唯一映射 1 个同版 STEP 子形状",
        "arc-angle": "已唯一映射 1 个同版 STEP 子形状",
    }
    pdf = create_drawing_pdf(project, step_path, file_record(step_path)["sha256"], 0.2, None, None)
    assert pdf.startswith(b"%PDF-")
    pdf_path = tmp_path / "full-circle-and-arc-shared-wall.pdf"
    pdf_path.write_bytes(pdf)
    import shutil
    import subprocess
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        text = subprocess.run([pdftotext, "-raw", str(pdf_path), "-"],
                              check=True, capture_output=True, text=True).stdout
        compact = "".join(text.split())
        assert all(reference in compact for reference in ("整圆切深", "整圆半径", "圆弧切深", "圆弧半径", "圆弧角度"))
        assert compact.count("仅参数索引") >= 3

    from app.drawing import _sketch_arc_edge_geometry
    cx, cy, arc_radius, arc_start, arc_sweep = _sketch_arc_edge_geometry(arc_entity_edges["arc"])
    def point_at(fraction, radial=arc_radius):
        angle = arc_start + arc_sweep * fraction
        return [cx + radial * math.cos(angle), cy + radial * math.sin(angle)]

    arc_start_point, arc_middle, arc_end_point = point_at(0), point_at(0.5), point_at(1)
    inner_apex = point_at(0.5, arc_radius - 0.5)
    split_entities = [
        authored_arc({"entity_id": "arc-a", "type": "arc", "start": arc_start_point,
         "through": point_at(0.25), "end": arc_middle}),
        authored_arc({"entity_id": "arc-b", "type": "arc", "start": arc_middle,
         "through": point_at(0.75), "end": arc_end_point}),
        {"entity_id": "leg-a", "type": "line", "start": arc_end_point, "end": inner_apex},
        {"entity_id": "leg-b", "type": "line", "start": inner_apex, "end": arc_start_point},
    ]
    split_sketch = {"sketch_id": "split-arc-profile", "name": "双弧分段轮廓", "plane": "XY",
                    "origin": [0, 0, 0], "entities": split_entities, "constraints": []}
    split_report, split_wires = solve_sketch(split_sketch, return_wires=True)
    assert split_report["closed_wire_count"] == len(split_wires) == 1, split_report
    arc_only_shape = stock.cut(arc_cut).clean()
    split_cut = cq.Solid.extrudeLinear(split_wires[0], [], cq.Vector(0, 0, depth))
    segmented_shape = arc_only_shape.cut(split_cut).clean()
    assert segmented_shape.isValid() and len(segmented_shape.Solids()) == 1
    assert segmented_shape.Volume() == pytest.approx(arc_only_shape.Volume(), abs=1e-4)
    segmented_step_path = tmp_path / "single-and-split-arc-shared-wall.step"
    cq.exporters.export(segmented_shape, str(segmented_step_path))
    segmented_step = cq.importers.importStep(str(segmented_step_path)).val()
    assert segmented_step.isValid() and len(segmented_step.Solids()) == 1
    segmented_box = segmented_step.BoundingBox()
    split_feature = {**arc_feature, "feature_id": "split-arc-cut", "name": "双弧分段切削",
                     "parameters": {**arc_feature["parameters"], "sketch_id": "split-arc-profile"}}
    segmented_project = {
        **project, "id": "single-and-split-arc-shared-wall",
        "features": [arc_feature, split_feature], "sketches": [arc_sketch, split_sketch],
        "geometry": {
            **project["geometry"],
            "exact": {"valid": True, "volume_mm3": segmented_step.Volume(), "solid_count": 1},
            "bounding_box": {"min": [segmented_box.xmin, segmented_box.ymin, segmented_box.zmin],
                             "max": [segmented_box.xmax, segmented_box.ymax, segmented_box.zmax]},
            "parts": [{**project["geometry"]["parts"][0],
                       "feature_ids": ["arc-cut", "split-arc-cut"],
                       "volume_mm3": segmented_step.Volume(),
                       "bbox": {"min": [segmented_box.xmin, segmented_box.ymin, segmented_box.zmin],
                                "max": [segmented_box.xmax, segmented_box.ymax, segmented_box.zmax]}}],
        },
        "drawing_annotations": [item for item in project["drawing_annotations"]
                                if item["annotation_id"] in ("arc-depth", "arc-radius", "arc-angle")]
        + [{"annotation_id": "split-arc-depth", "feature_id": "split-arc-cut", "parameter": "length",
            "kind": "linear", "value": 0.1, "source_kind": "user_instruction",
            "source_reference": "双弧切深"}],
    }
    from app.drawing import _duplicate_profile_feature
    assert not _duplicate_profile_feature(segmented_project["features"],
                                          {"arc-chord": arc_sketch, "split-arc-profile": split_sketch},
                                          split_feature)
    segmented_projections, segmented_statuses = _step_dimension_annotations(segmented_project, segmented_step)
    assert {item["annotation"]["annotation_id"] for item in segmented_projections} == {
        "arc-depth", "arc-radius", "arc-angle",
    }, segmented_statuses
    assert segmented_statuses["split-arc-depth"] == "仅参数索引：双弧双线曲线切削不能唯一映射到 STEP 侧壁"
    assert all(segmented_statuses[key] == "已唯一映射 1 个同版 STEP 子形状"
               for key in ("arc-depth", "arc-radius", "arc-angle"))
    segmented_pdf = create_drawing_pdf(
        segmented_project, segmented_step_path, file_record(segmented_step_path)["sha256"], 0.2, None, None)
    assert segmented_pdf.startswith(b"%PDF-")
    segmented_pdf_path = tmp_path / "single-and-split-arc-shared-wall.pdf"
    segmented_pdf_path.write_bytes(segmented_pdf)
    if pdftotext:
        text = subprocess.run([pdftotext, "-raw", str(segmented_pdf_path), "-"],
                              check=True, capture_output=True, text=True).stdout
        compact = "".join(text.split())
        assert "双弧切深" in compact and "仅参数索引" in compact


@pytest.mark.parametrize("plane", ["XY", "XZ", "YZ"])
@pytest.mark.parametrize("split_b_arc", [False, True])
@pytest.mark.parametrize("reverse_b", [False, True])
def test_partially_shared_arc_profiles_map_only_the_unique_step_arc(
        tmp_path, plane, split_b_arc, reverse_b):
    from app.sketch_solver import solve_sketch

    plane_axes = {"XY": ((1, 0, 0), (0, 1, 0), (0, 0, 1)),
                  "XZ": ((1, 0, 0), (0, 0, 1), (0, -1, 0)),
                  "YZ": ((0, 1, 0), (0, 0, 1), (1, 0, 0))}[plane]

    def arc_profile(sketch_id, prefix, start_degrees, origin, split_arc=False):
        def point(degrees):
            angle = math.radians(degrees)
            return [3 * math.cos(angle), 3 * math.sin(angle)]

        start, middle, end = (point(start_degrees), point(start_degrees + 60),
                              point(start_degrees + 120))
        if split_arc:
            quarter_a, quarter_b = point(start_degrees + 30), point(start_degrees + 90)
            arc_ids = (f"{prefix}-arc-a", f"{prefix}-arc-b")
            entities = [
                authored_arc({"entity_id": arc_ids[0], "type": "arc", "start": start,
                 "through": quarter_a, "end": middle}),
                authored_arc({"entity_id": arc_ids[1], "type": "arc", "start": middle,
                 "through": quarter_b, "end": end}),
                {"entity_id": f"{prefix}-chord", "type": "line", "start": end, "end": start},
            ]
            constraints = [{"constraint_id": f"{prefix}-fixed-{entity['entity_id']}", "kind": "fixed",
                            "entity_ids": [entity["entity_id"]]} for entity in entities]
        else:
            arc_ids = (f"{prefix}-arc",)
            entities = [
                authored_arc({"entity_id": arc_ids[0], "type": "arc", "start": start,
                 "through": middle, "end": end}),
                {"entity_id": f"{prefix}-chord", "type": "line", "start": end, "end": start},
            ]
            constraints = [
                {"constraint_id": f"{prefix}-radius", "kind": "radius",
                 "entity_ids": [arc_ids[0]], "value": 3},
                {"constraint_id": f"{prefix}-angle", "kind": "arc_angle",
                 "entity_ids": [arc_ids[0]], "value": 120},
                {"constraint_id": f"{prefix}-join-a", "kind": "coincident",
                 "entity_ids": [arc_ids[0], f"{prefix}-chord"]},
                {"constraint_id": f"{prefix}-join-b", "kind": "coincident",
                 "entity_ids": [f"{prefix}-chord", arc_ids[0]]},
            ]
        sketch = {
            "sketch_id": sketch_id, "name": f"{prefix} 圆弧加弦", "plane": plane, "origin": origin,
            "entities": entities,
            "constraints": constraints,
        }
        report, wires = solve_sketch(sketch, return_wires=True)
        assert report["closed_wire_count"] == len(wires) == 1, report
        return sketch, wires[0]

    origin_a = [0, 0, 0]
    origin_b = [6 * value if reverse_b else 0 for value in plane_axes[2]]
    sketch_a, wire_a = arc_profile("arc-a", "a", 30, origin_a)
    sketch_b, wire_b = arc_profile("arc-b", "b", 90, origin_b, split_arc=split_b_arc)

    def extrude(wire, origin, distance):
        workplane = cq.Plane(origin=cq.Vector(*origin), xDir=cq.Vector(*plane_axes[0]),
                             normal=cq.Vector(*plane_axes[2]))
        return cq.Solid.extrudeLinear(wire.moved(workplane.location), [], workplane.zDir * distance)

    stock = (cq.Solid.makeBox(20, 20, 6, cq.Vector(-10, -10, 0)) if plane == "XY"
             else cq.Solid.makeBox(20, 20, 20, cq.Vector(-10, -10, -10)))
    shape_a = stock.cut(extrude(wire_a, origin_a, 6)).clean()
    cutter_b = extrude(wire_b, origin_b, -6 if reverse_b else 6)
    shape = shape_a.cut(cutter_b).clean()
    assert shape.isValid() and len(shape.Solids()) == 1
    assert shape.Volume() < shape_a.Volume() - 1e-4
    step_path = tmp_path / "partially-shared-arc-profiles.step"
    cq.exporters.export(shape, str(step_path))
    step_shape = cq.importers.importStep(str(step_path)).val()
    assert step_shape.isValid() and len(step_shape.Solids()) == 1
    box = step_shape.BoundingBox()
    sketches = [sketch_a, sketch_b]
    features = [{"feature_id": f"cut-{suffix}", "name": f"{suffix} 弧切削", "type": "cut",
                 "target_definition_id": "cnc",
                 "parameters": {"sketch_id": f"arc-{suffix}", "length": 6,
                                "reverse": reverse_b and suffix == "b"}}
                for suffix in ("a", "b")]
    project = {
        "id": "partially-shared-arc-profiles", "name": f"{plane} 相邻圆弧侧壁", "current_version": 1,
        "created_at": "2026-10-27T00:00:00+00:00", "history": [{"at": "2026-10-27T00:00:00+00:00"}],
        "features": features, "sketches": sketches,
        "instances": [{"instance_id": "cnc", "definition_id": "cnc", "name": "CNC 件",
                        "pose": {"translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}}],
        "part_definitions": [{"definition_id": "cnc", "name": "CNC 件",
                               "manufacturing": {"process": "cnc"}}],
        "geometry": {
            "exact": {"valid": True, "volume_mm3": step_shape.Volume(), "solid_count": 1},
            "bounding_box": {"min": [box.xmin, box.ymin, box.zmin],
                             "max": [box.xmax, box.ymax, box.zmax]},
            "parts": [{"part_id": "cnc", "feature_ids": ["cut-a", "cut-b"], "name": "CNC 件",
                       "kind": "manufactured", "volume_mm3": step_shape.Volume(), "solid_count": 1,
                       "bbox": {"min": [box.xmin, box.ymin, box.zmin],
                                "max": [box.xmax, box.ymax, box.zmax]}}],
        },
        "drawing_annotations": [
            *[{"annotation_id": f"depth-{suffix}", "feature_id": f"cut-{suffix}", "parameter": "length",
               "kind": "linear", "value": 0.1, "source_kind": "user_instruction",
               "source_reference": f"{suffix} 轮廓切深"} for suffix in ("a", "b")],
            *[{"annotation_id": f"radius-{suffix}", "sketch_id": f"arc-{suffix}",
               "constraint_id": f"{suffix}-radius", "kind": "linear", "value": 0.1,
               "source_kind": "user_instruction", "source_reference": f"{suffix} 圆弧半径"
               } for suffix in (("a",) if split_b_arc else ("a", "b"))],
            *[{"annotation_id": f"angle-{suffix}", "sketch_id": f"arc-{suffix}",
               "constraint_id": f"{suffix}-angle", "kind": "angular", "value": 1,
               "source_kind": "user_instruction", "source_reference": f"{suffix} 圆弧角"
               } for suffix in (("a",) if split_b_arc else ("a", "b"))],
        ],
        "checks": [],
    }

    from app.drawing import _duplicate_profile_feature
    assert not _duplicate_profile_feature(features, {item["sketch_id"]: item for item in sketches}, features[1])
    projections, statuses = _step_dimension_annotations(project, step_shape)
    if split_b_arc:
        assert projections == [], statuses
        assert statuses == {
            "depth-a": "仅参数索引：圆弧和弦线不能唯一映射到 STEP 切削侧壁",
            "radius-a": "仅参数索引：圆弧中心、半径、扫角和轴向范围不能唯一匹配 STEP 圆柱面",
            "angle-a": "仅参数索引：圆弧端点、扫角、半径和轴向范围不能唯一匹配 STEP 圆柱面",
            "depth-b": "仅参数索引：双弧双线曲线切削不能唯一映射到 STEP 侧壁",
        }
    else:
        assert {item["annotation"]["annotation_id"] for item in projections} == {"radius-b", "angle-b"}
        assert statuses == {
            "depth-a": "仅参数索引：圆弧和弦线不能唯一映射到 STEP 切削侧壁",
            "radius-a": "仅参数索引：圆弧中心、半径、扫角和轴向范围不能唯一匹配 STEP 圆柱面",
            "angle-a": "仅参数索引：圆弧端点、扫角、半径和轴向范围不能唯一匹配 STEP 圆柱面",
            "depth-b": "仅参数索引：圆弧和弦线不能唯一映射到 STEP 切削侧壁",
            "radius-b": "已唯一映射 1 个同版 STEP 子形状",
            "angle-b": "已唯一映射 1 个同版 STEP 子形状",
        }
    pdf = create_drawing_pdf(project, step_path, file_record(step_path)["sha256"], 0.2, None, None)
    assert pdf.startswith(b"%PDF-")
    pdf_path = tmp_path / "partially-shared-arc-profiles.pdf"
    pdf_path.write_bytes(pdf)
    import shutil
    import subprocess
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        text = subprocess.run([pdftotext, "-raw", str(pdf_path), "-"],
                              check=True, capture_output=True, text=True).stdout
        assert all(value in text for value in ("a 轮廓切深", "b 轮廓切深", "仅参数索引"))
        if split_b_arc:
            assert "b 圆弧半径" not in text and "b 圆弧角" not in text
        else:
            assert "b 圆弧半径" in text and "b 圆弧角" in text


@pytest.mark.parametrize(("plane", "reverse_b"), [
    ("XZ", False), ("XZ", True), ("YZ", False), ("YZ", True),
])
def test_non_xy_duplicate_arc_profiles_do_not_double_claim_step_walls(tmp_path, plane, reverse_b):
    from app.drawing import _duplicate_profile_feature
    from app.sketch_solver import solve_sketch

    radius, depth = 3, 6
    axes = {"XZ": ((1, 0, 0), (0, 0, 1), (0, -1, 0)),
            "YZ": ((0, 1, 0), (0, 0, 1), (1, 0, 0))}[plane]

    def make_sketch(sketch_id, prefix, origin):
        def point(degrees):
            angle = math.radians(degrees)
            return [radius * math.cos(angle), radius * math.sin(angle)]

        start, middle, end = point(30), point(90), point(150)
        sketch = {
            "sketch_id": sketch_id, "name": f"{prefix} 圆弧加弦", "plane": plane, "origin": origin,
            "entities": [
                authored_arc({"entity_id": f"{prefix}-arc", "type": "arc", "start": start,
                 "through": middle, "end": end}),
                {"entity_id": f"{prefix}-chord", "type": "line", "start": end, "end": start},
            ],
            "constraints": [
                {"constraint_id": f"{prefix}-radius", "kind": "radius",
                 "entity_ids": [f"{prefix}-arc"], "value": radius},
                {"constraint_id": f"{prefix}-angle", "kind": "arc_angle",
                 "entity_ids": [f"{prefix}-arc"], "value": 120},
                {"constraint_id": f"{prefix}-join-a", "kind": "coincident",
                 "entity_ids": [f"{prefix}-arc", f"{prefix}-chord"]},
                {"constraint_id": f"{prefix}-join-b", "kind": "coincident",
                 "entity_ids": [f"{prefix}-chord", f"{prefix}-arc"]},
            ],
        }
        report, wires = solve_sketch(sketch, return_wires=True)
        assert report["closed_wire_count"] == len(wires) == 1, report
        return sketch, wires[0]

    origin_a = [0, 0, 0]
    origin_b = [depth * value if reverse_b else 0 for value in axes[2]]
    sketch_a, wire_a = make_sketch("arc-a", "a", origin_a)
    sketch_b, _ = make_sketch("arc-b", "b", origin_b)
    features = [{"feature_id": f"cut-{suffix}", "name": f"{suffix} 圆弧切削", "type": "cut",
                 "target_definition_id": "cnc",
                 "parameters": {"sketch_id": f"arc-{suffix}", "length": depth,
                                "reverse": reverse_b and suffix == "b"}}
                for suffix in ("a", "b")]
    sketches = {"arc-a": sketch_a, "arc-b": sketch_b}
    assert _duplicate_profile_feature(features, sketches, features[1])
    shifted = {**sketch_b, "origin": [origin_b[0] + 0.001, origin_b[1], origin_b[2]]}
    assert not _duplicate_profile_feature(features[:1], {**sketches, "arc-b": shifted}, features[1])

    plane_location = cq.Plane(origin=cq.Vector(*origin_a), xDir=cq.Vector(*axes[0]),
                              normal=cq.Vector(*axes[2]))
    world_wire = wire_a.moved(plane_location.location)
    stock = cq.Solid.makeBox(20, 20, 20, cq.Vector(-10, -10, -10))
    shape = stock.cut(cq.Solid.extrudeLinear(world_wire, [], plane_location.zDir * depth)).clean()
    assert shape.isValid() and len(shape.Solids()) == 1
    step_path = tmp_path / f"{plane.lower()}-duplicate-arc-profiles.step"
    cq.exporters.export(shape, str(step_path))
    step_shape = cq.importers.importStep(str(step_path)).val()
    assert step_shape.isValid() and len(step_shape.Solids()) == 1
    box = step_shape.BoundingBox()
    annotations = [
        {"annotation_id": f"depth-{suffix}", "feature_id": f"cut-{suffix}", "parameter": "length",
         "kind": "linear", "value": 0.1, "source_kind": "user_instruction",
         "source_reference": f"{suffix} 轮廓切深"}
        for suffix in ("a", "b")
    ]
    annotations.extend(
        {"annotation_id": f"{kind}-{suffix}", "sketch_id": f"arc-{suffix}",
         "constraint_id": f"{suffix}-{kind}", "kind": "angular" if kind == "angle" else "linear",
         "value": 1 if kind == "angle" else 0.1, "source_kind": "user_instruction",
         "source_reference": f"{suffix} 圆弧{kind}"}
        for suffix in ("a", "b") for kind in ("radius", "angle")
    )
    project = {
        "id": f"duplicate-{plane.lower()}-arc-profiles", "name": f"重复{plane}圆弧轮廓",
        "current_version": 1, "created_at": "2026-10-27T00:00:00+00:00",
        "history": [{"at": "2026-10-27T00:00:00+00:00"}],
        "features": features, "sketches": list(sketches.values()),
        "instances": [{"instance_id": "cnc", "definition_id": "cnc", "name": "CNC 件",
                        "pose": {"translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}}],
        "part_definitions": [{"definition_id": "cnc", "name": "CNC 件",
                               "manufacturing": {"process": "cnc"}}],
        "geometry": {
            "exact": {"valid": True, "volume_mm3": step_shape.Volume(), "solid_count": 1},
            "bounding_box": {"min": [box.xmin, box.ymin, box.zmin],
                             "max": [box.xmax, box.ymax, box.zmax]},
            "parts": [{"part_id": "cnc", "feature_ids": ["cut-a", "cut-b"],
                       "name": "CNC 件", "kind": "manufactured", "volume_mm3": step_shape.Volume(),
                       "solid_count": 1, "bbox": {"min": [box.xmin, box.ymin, box.zmin],
                                                    "max": [box.xmax, box.ymax, box.zmax]}}],
        },
        "drawing_annotations": annotations, "checks": [],
    }
    projections, statuses = _step_dimension_annotations(project, step_shape)
    assert projections == []
    assert statuses == {item["annotation_id"]: "仅参数索引：不同草图引用同一 STEP 侧壁"
                        for item in annotations}
    pdf = create_drawing_pdf(project, step_path, file_record(step_path)["sha256"], 0.2, None, None)
    assert pdf.startswith(b"%PDF-")
    pdf_path = tmp_path / f"{plane.lower()}-duplicate-arc-profiles-source-only.pdf"
    pdf_path.write_bytes(pdf)
    import shutil
    import subprocess
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        text = subprocess.run([pdftotext, "-layout", str(pdf_path), "-"],
                              check=True, capture_output=True, text=True).stdout
        compact = "".join(text.split())
        assert all(f"{suffix}轮廓切深" in compact for suffix in ("a", "b"))
        assert compact.count("仅参数索引") >= len(annotations)


@pytest.mark.parametrize("plane", ["XZ", "YZ"])
def test_non_xy_profiles_sharing_a_step_line_wall_stay_source_only(tmp_path, plane):
    from app.sketch_solver import solve_sketch

    axes = {"XZ": ((1, 0, 0), (0, 0, 1), (0, -1, 0)),
            "YZ": ((0, 1, 0), (0, 0, 1), (1, 0, 0))}[plane]
    rectangles = (((-4, -2), (0, -2), (0, 2), (-4, 2)),
                  ((0, -2), (4, -2), (4, 2), (0, 2)))
    sketches, features = [], []
    shape = cq.Solid.makeBox(20, 20, 20, cq.Vector(-10, -10, -10))
    workplane = cq.Plane(origin=cq.Vector(), xDir=cq.Vector(*axes[0]), normal=cq.Vector(*axes[2]))
    for index, points in enumerate(rectangles):
        suffix = "ab"[index]
        entities = [{"entity_id": f"{suffix}-edge-{edge}", "type": "line",
                     "start": list(points[edge]), "end": list(points[(edge + 1) % 4])}
                    for edge in range(4)]
        shared_edge = f"{suffix}-edge-{1 if suffix == 'a' else 3}"
        constraints = [{"constraint_id": f"fixed-{item['entity_id']}", "kind": "fixed",
                        "entity_ids": [item["entity_id"]]} for item in entities]
        constraints.append({"constraint_id": f"{suffix}-shared-length", "kind": "length",
                            "entity_ids": [shared_edge], "value": 4})
        sketch = {"sketch_id": f"sketch-{suffix}", "name": f"{plane} 相邻矩形 {suffix}",
                  "plane": plane, "origin": [0, 0, 0], "entities": entities,
                  "constraints": constraints}
        report, wires = solve_sketch(sketch, return_wires=True)
        assert report["closed_wire_count"] == len(wires) == 1, report
        cutter = cq.Solid.extrudeLinear(wires[0].moved(workplane.location), [], workplane.zDir * 5)
        shape = shape.cut(cutter).clean()
        sketches.append(sketch)
        features.append({"feature_id": f"cut-{suffix}", "name": f"相邻矩形切削 {suffix}",
                         "type": "cut", "target_definition_id": "cnc",
                         "parameters": {"sketch_id": f"sketch-{suffix}", "length": 5,
                                        "reverse": False}})

    assert shape.isValid() and len(shape.Solids()) == 1
    assert shape.Volume() == pytest.approx(7840, abs=1e-4)
    step_path = tmp_path / f"{plane.lower()}-shared-line-wall.step"
    cq.exporters.export(shape, str(step_path))
    step_shape = cq.importers.importStep(str(step_path)).val()
    assert step_shape.isValid() and len(step_shape.Solids()) == 1
    shared_bounds = ((0, -5, -2, 0, 0, 2) if plane == "XZ"
                     else (0, 0, -2, 5, 0, 2))
    assert not any(face.geomType() == "PLANE"
                   and all(math.isclose(actual, expected, abs_tol=1e-5)
                           for actual, expected in zip(
                               (face.BoundingBox().xmin, face.BoundingBox().ymin,
                                face.BoundingBox().zmin, face.BoundingBox().xmax,
                                face.BoundingBox().ymax, face.BoundingBox().zmax), shared_bounds))
                   for face in step_shape.Faces())

    box = step_shape.BoundingBox()
    annotations = [
        {"annotation_id": f"depth-{suffix}", "feature_id": f"cut-{suffix}",
         "parameter": "length", "kind": "linear", "value": 0.1,
         "source_kind": "user_instruction", "source_reference": f"{suffix} 切深"}
        for suffix in "ab"
    ] + [
        {"annotation_id": f"shared-length-{suffix}", "sketch_id": f"sketch-{suffix}",
         "constraint_id": f"{suffix}-shared-length", "kind": "linear", "value": 0.1,
         "source_kind": "user_instruction", "source_reference": f"{suffix} 共用直壁长度"}
        for suffix in "ab"
    ]
    project = {
        "id": f"{plane.lower()}-shared-line-wall", "name": f"{plane} 相邻切削共用直壁",
        "current_version": 1, "created_at": "2026-10-27T00:00:00+00:00",
        "history": [{"at": "2026-10-27T00:00:00+00:00"}],
        "features": features, "sketches": sketches,
        "instances": [{"instance_id": "cnc", "definition_id": "cnc", "name": "CNC 件",
                        "pose": {"translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}}],
        "part_definitions": [{"definition_id": "cnc", "name": "CNC 件",
                               "manufacturing": {"process": "cnc"}}],
        "geometry": {
            "exact": {"valid": True, "volume_mm3": step_shape.Volume(), "solid_count": 1},
            "bounding_box": {"min": [box.xmin, box.ymin, box.zmin],
                             "max": [box.xmax, box.ymax, box.zmax]},
            "parts": [{"part_id": "cnc", "feature_ids": [item["feature_id"] for item in features],
                       "name": "CNC 件", "kind": "manufactured", "volume_mm3": step_shape.Volume(),
                       "solid_count": 1, "bbox": {"min": [box.xmin, box.ymin, box.zmin],
                                                    "max": [box.xmax, box.ymax, box.zmax]}}],
        },
        "drawing_annotations": annotations, "checks": [],
    }
    projections, statuses = _step_dimension_annotations(project, step_shape)
    assert projections == []
    assert statuses == {
        "depth-a": "仅参数索引：不同草图引用同一 STEP 多边形切削侧壁",
        "depth-b": "仅参数索引：不同草图引用同一 STEP 多边形切削侧壁",
        "shared-length-a": "仅参数索引：不同草图引用同一 STEP 多边形侧壁",
        "shared-length-b": "仅参数索引：不同草图引用同一 STEP 多边形侧壁",
    }

    pdf_path = tmp_path / f"{plane.lower()}-shared-line-wall.pdf"
    pdf_path.write_bytes(create_drawing_pdf(
        project, step_path, file_record(step_path)["sha256"], 0.2, None, None))
    import shutil
    import subprocess
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        text = subprocess.run([pdftotext, "-layout", str(pdf_path), "-"],
                              check=True, capture_output=True, text=True).stdout
        compact = "".join(text.split())
        assert all(reference.replace(" ", "") in compact
                   for reference in ("a 共用直壁长度", "b 共用直壁长度"))
        assert compact.count("仅参数索引") == len(annotations)
        assert "已唯一映射" not in compact


def test_duplicate_profile_signatures_keep_shared_edges_on_different_planes_distinct():
    from app.drawing import _duplicate_profile_feature

    def square(sketch_id, plane):
        points = ((0, 0), (2, 0), (2, 2), (0, 2))
        return {"sketch_id": sketch_id, "name": sketch_id, "plane": plane, "origin": [0, 0, 0],
                "entities": [{"entity_id": f"{sketch_id}-{index}", "type": "line",
                              "start": list(points[index]), "end": list(points[(index + 1) % 4])}
                             for index in range(4)],
                "constraints": []}

    sketches = {"xy": square("xy", "XY"), "xz": square("xz", "XZ")}
    for reverse in (False, True):
        features = [
            {"feature_id": "cut-xy", "type": "cut", "target_definition_id": "cnc",
             "parameters": {"sketch_id": "xy", "length": 6, "reverse": False}},
            {"feature_id": "cut-xz", "type": "cut", "target_definition_id": "cnc",
             "parameters": {"sketch_id": "xz", "length": 6, "reverse": reverse}},
        ]
        assert not _duplicate_profile_feature(features, sketches, features[1])


@pytest.mark.parametrize("plane", ["XZ", "YZ"])
def test_multiwire_segmented_arc_faces_map_when_step_keeps_the_split(tmp_path, plane):
    from app.sketch_solver import solve_sketch

    def point(degrees, radius=3):
        angle = math.radians(degrees)
        return [radius * math.cos(angle), radius * math.sin(angle)]

    entities = [
        authored_arc({"entity_id": "arc-first", "type": "arc", "start": point(30),
         "through": point(60), "end": point(90)}),
        authored_arc({"entity_id": "arc-second", "type": "arc", "start": point(90),
         "through": point(120), "end": point(150)}),
        {"entity_id": "chord", "type": "line", "start": point(150), "end": point(30)},
        {"entity_id": "circle", "type": "circle", "center": [0, -4], "radius": 1},
    ]
    sketch = {"sketch_id": "segmented-multiwire", "name": "分段弧和圆", "plane": plane,
              "origin": [0, 0, 0], "entities": entities,
              "constraints": [{"constraint_id": f"fixed-{item['entity_id']}", "kind": "fixed",
                               "entity_ids": [item["entity_id"]]} for item in entities]}
    report, wires = solve_sketch(sketch, return_wires=True)
    assert report["closed_wire_count"] == len(wires) == 2, report

    axes = {"XZ": ((1, 0, 0), (0, 0, 1), (0, -1, 0)),
            "YZ": ((0, 1, 0), (0, 0, 1), (1, 0, 0))}[plane]
    workplane = cq.Plane(origin=cq.Vector(), xDir=cq.Vector(*axes[0]), normal=cq.Vector(*axes[2]))
    cutters = [cq.Solid.extrudeLinear(wire.moved(workplane.location), [], workplane.zDir * 6)
               for wire in wires]
    stock = cq.Solid.makeBox(20, 20, 20, cq.Vector(-10, -10, -10))
    shape = stock.cut(cq.Compound.makeCompound(cutters))
    assert shape.isValid() and len(shape.Solids()) == 1
    step_path = tmp_path / f"{plane.lower()}-segmented-multiwire-arcs.step"
    cq.exporters.export(shape, str(step_path))
    step_shape = cq.importers.importStep(str(step_path)).val()
    arc_faces = [face for face in step_shape.Faces()
                 if face.geomType() == "CYLINDER"
                 and math.isclose(face._geomAdaptor().Cylinder().Radius(), 3, abs_tol=1e-4)]
    assert step_shape.isValid() and len(step_shape.Solids()) == 1
    assert len(arc_faces) == 2
    assert [face.Area() for face in arc_faces] == pytest.approx((math.pi * 6,) * 2, abs=1e-3)

    feature = {"feature_id": "segmented-cut", "name": "分段弧切削", "type": "cut",
               "target_definition_id": "cnc",
               "parameters": {"sketch_id": sketch["sketch_id"], "length": 6, "reverse": False}}
    box = step_shape.BoundingBox()
    project = {
        "id": f"{plane.lower()}-segmented-multiwire-arcs", "name": f"{plane} 分段弧多轮廓",
        "current_version": 1, "created_at": "2026-10-27T00:00:00+00:00",
        "history": [{"at": "2026-10-27T00:00:00+00:00"}],
        "features": [feature], "sketches": [sketch],
        "instances": [{"instance_id": "cnc", "definition_id": "cnc", "name": "CNC 件",
                        "pose": {"translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}}],
        "part_definitions": [{"definition_id": "cnc", "name": "CNC 件",
                               "manufacturing": {"process": "cnc"}}],
        "geometry": {
            "exact": {"valid": True, "volume_mm3": step_shape.Volume(), "solid_count": 1},
            "bounding_box": {"min": [box.xmin, box.ymin, box.zmin],
                             "max": [box.xmax, box.ymax, box.zmax]},
            "parts": [{"part_id": "cnc", "feature_ids": [feature["feature_id"]],
                       "name": "CNC 件", "kind": "manufactured", "volume_mm3": step_shape.Volume(),
                       "solid_count": 1, "bbox": {"min": [box.xmin, box.ymin, box.zmin],
                                                    "max": [box.xmax, box.ymax, box.zmax]}}],
        },
        "drawing_annotations": [{"annotation_id": "segmented-cut-depth",
                                 "feature_id": feature["feature_id"], "parameter": "length",
                                 "kind": "linear", "value": 0.1, "source_kind": "user_instruction",
                                 "source_reference": f"{plane} multi-wire 分段弧切深"}],
        "checks": [],
    }
    projections, statuses = _step_dimension_annotations(project, step_shape)
    assert len(projections) == 1, statuses
    assert statuses == {"segmented-cut-depth": "已唯一映射 1 个同版 STEP 子形状"}
    assert projections[0]["subshape_kind"] == "sketch-multiwire-cut"
    assert projections[0]["model_size"] == pytest.approx((6, 8))
    faces = projections[0]["shape"].Faces()
    assert len(faces) == 4
    assert sum(face.geomType() == "CYLINDER" for face in faces) == 3
    assert sum(face.geomType() == "PLANE" for face in faces) == 1

    pdf = create_drawing_pdf(project, step_path, file_record(step_path)["sha256"], 0.2, None, None)
    pdf_path = tmp_path / f"{plane.lower()}-segmented-multiwire-arcs.pdf"
    pdf_path.write_bytes(pdf)
    import shutil
    import subprocess
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        text = subprocess.run([pdftotext, "-raw", str(pdf_path), "-"],
                              check=True, capture_output=True, text=True).stdout
        compact = "".join(text.split())
        assert "segmented-cut.length" in compact
        assert "已唯一映射1个同版STEP子形状" in compact
        assert "6±0.1mm" in compact


@pytest.mark.parametrize("plane", ["XZ", "YZ"])
@pytest.mark.parametrize(("start_degrees", "trim_radius"), [
    (30, 3), (30, 3.000001), (330, 3), (330, 3.000001),
])
def test_multiwire_circle_and_arc_shared_trim_stay_source_only(
        tmp_path, plane, start_degrees, trim_radius):
    from app.sketch_solver import solve_sketch

    def point(degrees, radius):
        angle = math.radians(degrees)
        return [radius * math.cos(angle), radius * math.sin(angle)]

    entities = [
        {"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": 3},
        authored_arc({"entity_id": "sector-outer", "type": "arc", "start": point(start_degrees, 5),
         "through": point(start_degrees + 30, 5), "end": point(start_degrees + 60, 5)}),
        {"entity_id": "sector-end", "type": "line", "start": point(start_degrees + 60, 5),
         "end": point(start_degrees + 60, trim_radius)},
        authored_arc({"entity_id": "sector-inner", "type": "arc", "start": point(start_degrees + 60, trim_radius),
         "through": point(start_degrees + 30, trim_radius), "end": point(start_degrees, trim_radius)}),
        {"entity_id": "sector-start", "type": "line", "start": point(start_degrees, trim_radius),
         "end": point(start_degrees, 5)},
    ]
    sketch = {"sketch_id": "shared-trim", "name": "整圆与扇区共用圆柱 trim", "plane": plane,
              "origin": [0, 0, 0], "entities": entities,
              "constraints": [{"constraint_id": f"fixed-{item['entity_id']}", "kind": "fixed",
                               "entity_ids": [item["entity_id"]]} for item in entities]}
    report, wires = solve_sketch(sketch, return_wires=True)
    assert report["closed_wire_count"] == len(wires) == 2, report

    plane_axes = {"XZ": ((1, 0, 0), (0, 0, 1), (0, -1, 0)),
                  "YZ": ((0, 1, 0), (0, 0, 1), (1, 0, 0))}[plane]
    workplane = cq.Plane(origin=cq.Vector(), xDir=cq.Vector(*plane_axes[0]),
                         normal=cq.Vector(*plane_axes[2]))
    cutters = [cq.Solid.extrudeLinear(wire.moved(workplane.location), [], workplane.zDir * 6)
               for wire in wires]
    stock = cq.Solid.makeBox(20, 20, 20, cq.Vector(-10, -10, -10))
    shape = stock.cut(cq.Compound.makeCompound(cutters)).clean()
    assert shape.isValid() and len(shape.Solids()) == 1
    step_path = tmp_path / f"{plane.lower()}-multiwire-circle-arc-shared-trim.step"
    cq.exporters.export(shape, str(step_path))
    step_shape = cq.importers.importStep(str(step_path)).val()
    shared_faces = [face for face in step_shape.Faces()
                    if face.geomType() == "CYLINDER"
                    and math.isclose(face._geomAdaptor().Cylinder().Radius(), 3, abs_tol=1e-4)]
    assert step_shape.isValid() and len(step_shape.Solids()) == 1
    assert sorted(face._geomAdaptor().Cylinder().Radius() for face in shared_faces) == pytest.approx(
        (3, trim_radius), abs=1e-7)
    assert sorted(face.Area() for face in shared_faces) == pytest.approx(
        (2 * math.pi * trim_radius, 36 * math.pi), abs=1e-3)
    whole_face = max(shared_faces, key=lambda face: face.Area())
    trimmed_face = min(shared_faces, key=lambda face: face.Area())
    assert all(getattr(trimmed_face.BoundingBox(), name) >= getattr(whole_face.BoundingBox(), name) - 1e-4
               for name in ("xmin", "ymin", "zmin"))
    assert all(getattr(trimmed_face.BoundingBox(), name) <= getattr(whole_face.BoundingBox(), name) + 1e-4
               for name in ("xmax", "ymax", "zmax"))

    feature = {"feature_id": "shared-cut", "name": "共享 trim 多 wire 切削", "type": "cut",
               "target_definition_id": "cnc",
               "parameters": {"sketch_id": sketch["sketch_id"], "length": 6, "reverse": False}}
    box = step_shape.BoundingBox()
    part = {"part_id": "cnc", "feature_ids": [feature["feature_id"]], "name": "CNC 件",
            "kind": "manufactured", "volume_mm3": step_shape.Volume(), "solid_count": 1,
            "bbox": {"min": [box.xmin, box.ymin, box.zmin], "max": [box.xmax, box.ymax, box.zmax]}}
    project = {
        "id": f"{plane.lower()}-circle-arc-shared-trim", "name": f"{plane} 整圆与弧线共壁",
        "current_version": 1, "created_at": "2026-10-27T00:00:00+00:00",
        "history": [{"at": "2026-10-27T00:00:00+00:00"}], "features": [feature], "sketches": [sketch],
        "instances": [{"instance_id": "cnc", "definition_id": "cnc", "name": "CNC 件",
                        "pose": {"translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}}],
        "part_definitions": [{"definition_id": "cnc", "name": "CNC 件",
                               "manufacturing": {"process": "cnc"}}],
        "geometry": {"exact": {"valid": True, "volume_mm3": step_shape.Volume(), "solid_count": 1},
                     "bounding_box": {"min": [box.xmin, box.ymin, box.zmin],
                                      "max": [box.xmax, box.ymax, box.zmax]},
                     "parts": [part]},
        "drawing_annotations": [{"annotation_id": "shared-cut-depth", "feature_id": "shared-cut",
                                 "parameter": "length", "kind": "linear", "value": 0.1,
                                 "source_kind": "user_instruction", "source_reference": f"{plane} 共用 trim 切深"}],
        "checks": [],
    }
    projections, statuses = _step_dimension_annotations(project, step_shape)
    assert projections == []
    assert statuses == {"shared-cut-depth": "仅参数索引：多 wire 轮廓不能逐边唯一映射到 STEP 侧壁"}

    pdf = create_drawing_pdf(project, step_path, file_record(step_path)["sha256"], 0.2, None, None)
    assert pdf.startswith(b"%PDF-")
    pdf_path = tmp_path / f"{plane.lower()}-multiwire-circle-arc-shared-trim.pdf"
    pdf_path.write_bytes(pdf)
    import shutil
    import subprocess
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        text = subprocess.run([pdftotext, "-raw", str(pdf_path), "-"],
                              check=True, capture_output=True, text=True).stdout
        compact = "".join(text.split())
        assert "仅参数索引：多wire轮廓不能逐边唯一映射到STEP侧壁" in compact
        assert "已唯一映射" not in compact


@pytest.mark.parametrize("plane", ["XY", "XZ", "YZ"])
def test_same_arc_chord_profile_with_different_arc_and_chord_segmentation_is_source_only(tmp_path, plane):
    from app.drawing import _sketch_arc_edge_geometry
    from app.sketch_solver import solve_sketch

    radius, depth = 3, 6
    plane_axes = {"XY": ((1, 0, 0), (0, 1, 0), (0, 0, 1)),
                  "XZ": ((1, 0, 0), (0, 0, 1), (0, -1, 0)),
                  "YZ": ((0, 1, 0), (0, 0, 1), (1, 0, 0))}[plane]

    def point(degrees):
        angle = math.radians(degrees)
        return [radius * math.cos(angle), radius * math.sin(angle)]

    single = {
        "sketch_id": "single-arc", "name": "单弧完整弦", "plane": plane, "origin": [0, 0, 0],
        "entities": [
            authored_arc({"entity_id": "arc-single", "type": "arc", "start": point(30),
             "through": point(90), "end": point(150)}),
            {"entity_id": "chord-single", "type": "line", "start": point(150), "end": point(30)},
        ],
        "constraints": [
            {"constraint_id": "radius-single", "kind": "radius",
             "entity_ids": ["arc-single"], "value": radius},
            {"constraint_id": "angle-single", "kind": "arc_angle",
             "entity_ids": ["arc-single"], "value": 120},
            {"constraint_id": "join-single-a", "kind": "coincident",
             "entity_ids": ["arc-single", "chord-single"]},
            {"constraint_id": "join-single-b", "kind": "coincident",
             "entity_ids": ["chord-single", "arc-single"]},
        ],
    }
    single_report, single_wires, single_edges = solve_sketch(single, return_entity_edges=True)
    assert single_report["closed_wire_count"] == len(single_wires) == 1
    arc_edge = single_edges["arc-single"]
    arc_x, arc_y, solved_radius, arc_start, arc_sweep = _sketch_arc_edge_geometry(arc_edge)

    def solved_point(fraction):
        angle = arc_start + arc_sweep * fraction
        return [arc_x + solved_radius * math.cos(angle), arc_y + solved_radius * math.sin(angle)]

    start, middle, end = solved_point(0), solved_point(0.5), solved_point(1)
    chord_middle = [(start[0] + end[0]) / 2, (start[1] + end[1]) / 2]
    segmented = {
        "sketch_id": "segmented-arc", "name": "双弧分段弦", "plane": plane, "origin": [0, 0, 0],
        "entities": [
            authored_arc({"entity_id": "arc-first", "type": "arc", "start": start,
             "through": solved_point(0.25), "end": middle}),
            authored_arc({"entity_id": "arc-second", "type": "arc", "start": middle,
             "through": solved_point(0.75), "end": end}),
            {"entity_id": "chord-first", "type": "line", "start": end, "end": chord_middle},
            {"entity_id": "chord-second", "type": "line", "start": chord_middle, "end": start},
        ],
        "constraints": [],
    }
    segmented_report, segmented_wires = solve_sketch(segmented, return_wires=True)
    assert segmented_report["closed_wire_count"] == len(segmented_wires) == 1
    assert len(single_wires[0].Edges()) == 2 and len(segmented_wires[0].Edges()) == 4
    assert single_wires[0].Area() == pytest.approx(segmented_wires[0].Area(), abs=1e-7)

    def extrude(wire):
        workplane = cq.Plane(origin=cq.Vector(0, 0, 0), xDir=cq.Vector(*plane_axes[0]),
                             normal=cq.Vector(*plane_axes[2]))
        return cq.Solid.extrudeLinear(wire.moved(workplane.location), [], workplane.zDir * depth)

    stock = (cq.Solid.makeBox(20, 20, depth, cq.Vector(-10, -10, 0)) if plane == "XY"
             else cq.Solid.makeBox(20, 20, 20, cq.Vector(-10, -10, -10)))
    shape = stock.cut(extrude(single_wires[0])).clean()
    segmented_shape = stock.cut(extrude(segmented_wires[0])).clean()
    assert shape.isValid() and len(shape.Solids()) == 1
    assert segmented_shape.Volume() == pytest.approx(shape.Volume(), abs=1e-4)
    step_path = tmp_path / "same-arc-chord-different-segmentation.step"
    cq.exporters.export(shape, str(step_path))
    step_shape = cq.importers.importStep(str(step_path)).val()
    assert step_shape.isValid() and len(step_shape.Solids()) == 1

    box = step_shape.BoundingBox()
    features = [{"feature_id": f"cut-{name}", "name": name, "type": "cut",
                 "target_definition_id": "cnc",
                 "parameters": {"sketch_id": sketch["sketch_id"], "length": depth, "reverse": False}}
                for name, sketch in (("single", single), ("segmented", segmented))]
    from app.drawing import _duplicate_profile_feature, _sketch_profile_signature
    assert _sketch_profile_signature(single, merge_arcs=True) == _sketch_profile_signature(
        segmented, merge_arcs=True)
    assert _duplicate_profile_feature(features, {item["sketch_id"]: item for item in (single, segmented)},
                                      features[1])
    project = {
        "id": "same-arc-chord-different-segmentation", "name": "弧弦分段重复轮廓",
        "current_version": 1, "created_at": "2026-10-27T00:00:00+00:00",
        "history": [{"at": "2026-10-27T00:00:00+00:00"}],
        "features": features, "sketches": [single, segmented],
        "instances": [{"instance_id": "cnc", "definition_id": "cnc", "name": "CNC 件",
                        "pose": {"translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}}],
        "part_definitions": [{"definition_id": "cnc", "name": "CNC 件",
                               "manufacturing": {"process": "cnc"}}],
        "geometry": {
            "exact": {"valid": True, "volume_mm3": step_shape.Volume(), "solid_count": 1},
            "bounding_box": {"min": [box.xmin, box.ymin, box.zmin],
                             "max": [box.xmax, box.ymax, box.zmax]},
            "parts": [{"part_id": "cnc", "feature_ids": ["cut-single", "cut-segmented"],
                       "name": "CNC 件", "kind": "manufactured", "volume_mm3": step_shape.Volume(),
                       "solid_count": 1,
                       "bbox": {"min": [box.xmin, box.ymin, box.zmin],
                                "max": [box.xmax, box.ymax, box.zmax]}}],
        },
        "drawing_annotations": [
            *[{"annotation_id": f"depth-{name}", "feature_id": f"cut-{name}", "parameter": "length",
               "kind": "linear", "value": 0.1, "source_kind": "user_instruction",
               "source_reference": f"{name} 轮廓切深"} for name in ("single", "segmented")],
            {"annotation_id": "radius-single", "sketch_id": "single-arc",
             "constraint_id": "radius-single", "kind": "linear", "value": 0.1,
             "source_kind": "user_instruction", "source_reference": "single 圆弧半径"},
            {"annotation_id": "angle-single", "sketch_id": "single-arc",
             "constraint_id": "angle-single", "kind": "angular", "value": 1,
             "source_kind": "user_instruction", "source_reference": "single 圆弧角"},
        ],
        "checks": [],
    }

    projections, statuses = _step_dimension_annotations(project, step_shape)

    assert projections == [], statuses
    assert len(statuses) == 4
    assert all(status.startswith("仅参数索引：不同草图引用同一 STEP") for status in statuses.values())
    pdf = create_drawing_pdf(project, step_path, file_record(step_path)["sha256"], 0.2, None, None)
    assert pdf.startswith(b"%PDF-")
    pdf_path = tmp_path / "same-arc-chord-different-segmentation-source-only.pdf"
    pdf_path.write_bytes(pdf)
    import shutil
    import subprocess
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        text = subprocess.run([pdftotext, "-layout", str(pdf_path), "-"],
                              check=True, capture_output=True, text=True).stdout
        compact = "".join(text.split())
        assert all(f"cut-{name}.length" in compact for name in ("single", "segmented"))
        assert "radius-single" in compact and "angle-single" in compact
        assert compact.count("仅参数索引") >= 4


def test_circle_and_two_semicircles_do_not_double_claim_the_same_step_hole(tmp_path):
    from app.drawing import _duplicate_profile_feature, _sketch_hole_face
    from app.sketch_solver import solve_sketch

    circle = {
        "sketch_id": "circle-profile", "name": "整圆轮廓", "plane": "XY", "origin": [0, 0, 0],
        "entities": [{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": 3}],
        "constraints": [{"constraint_id": "circle-radius", "kind": "radius",
                         "entity_ids": ["circle"], "value": 3}],
    }
    arcs = {
        "sketch_id": "arc-profile", "name": "双半圆轮廓", "plane": "XY", "origin": [0, 0, 0],
        "entities": [
            authored_arc({"entity_id": "arc-top", "type": "arc", "start": [3, 0],
             "through": [0, 3], "end": [-3, 0]}),
            authored_arc({"entity_id": "arc-bottom", "type": "arc", "start": [-3, 0],
             "through": [0, -3], "end": [3, 0]}),
        ],
        "constraints": [],
    }
    diagonal = 3 / math.sqrt(2)
    quadrant_arcs = {
        "sketch_id": "quadrant-profile", "name": "四象限圆弧轮廓", "plane": "XY", "origin": [0, 0, 0],
        "entities": [
            authored_arc({"entity_id": "arc-q1", "type": "arc", "start": [3, 0],
             "through": [diagonal, diagonal], "end": [0, 3]}),
            authored_arc({"entity_id": "arc-q2", "type": "arc", "start": [0, 3],
             "through": [-diagonal, diagonal], "end": [-3, 0]}),
            authored_arc({"entity_id": "arc-q3", "type": "arc", "start": [-3, 0],
             "through": [-diagonal, -diagonal], "end": [0, -3]}),
            authored_arc({"entity_id": "arc-q4", "type": "arc", "start": [0, -3],
             "through": [diagonal, -diagonal], "end": [3, 0]}),
        ],
        "constraints": [],
    }
    circle_report, circle_wires = solve_sketch(circle, return_wires=True)
    arc_report, arc_wires = solve_sketch(arcs, return_wires=True)
    quadrant_report, quadrant_wires = solve_sketch(quadrant_arcs, return_wires=True)
    assert circle_report["closed_wire_count"] == len(circle_wires) == 1
    assert arc_report["closed_wire_count"] == len(arc_wires) == 1
    assert quadrant_report["closed_wire_count"] == len(quadrant_wires) == 1
    assert [len(circle_wires[0].Edges()), len(arc_wires[0].Edges()),
            len(quadrant_wires[0].Edges())] == [1, 2, 4]
    assert circle_wires[0].Area() == pytest.approx(arc_wires[0].Area(), abs=1e-7)
    assert circle_wires[0].Area() == pytest.approx(quadrant_wires[0].Area(), abs=1e-7)

    depth = 6
    stock = cq.Solid.makeBox(20, 20, depth, cq.Vector(-10, -10, 0))
    shape = stock.cut(cq.Solid.makeCylinder(3, depth, cq.Vector(0, 0, 0))).clean()
    arc_shape = stock.cut(cq.Solid.extrudeLinear(arc_wires[0], [], cq.Vector(0, 0, depth))).clean()
    quadrant_shape = stock.cut(cq.Solid.extrudeLinear(quadrant_wires[0], [], cq.Vector(0, 0, depth))).clean()
    assert shape.isValid() and len(shape.Solids()) == 1
    assert arc_shape.Volume() == pytest.approx(shape.Volume(), abs=1e-4)
    assert quadrant_shape.Volume() == pytest.approx(shape.Volume(), abs=1e-4)
    step_path = tmp_path / "circle-and-segmented-arcs.step"
    cq.exporters.export(shape, str(step_path))
    step_shape = cq.importers.importStep(str(step_path)).val()
    assert step_shape.isValid() and len(step_shape.Solids()) == 1

    box = step_shape.BoundingBox()
    features = [
        {"feature_id": "cut-circle", "name": "整圆切削", "type": "cut",
         "target_definition_id": "cnc",
         "parameters": {"sketch_id": "circle-profile", "length": depth, "reverse": False}},
        {"feature_id": "cut-arcs", "name": "双半圆切削", "type": "cut",
         "target_definition_id": "cnc",
         "parameters": {"sketch_id": "arc-profile", "length": depth, "reverse": False}},
        {"feature_id": "cut-quadrants", "name": "四象限圆弧切削", "type": "cut",
         "target_definition_id": "cnc",
         "parameters": {"sketch_id": "quadrant-profile", "length": depth, "reverse": False}},
    ]
    sketches = [circle, arcs, quadrant_arcs]
    project = {
        "id": "circle-and-segmented-arcs", "name": "整圆与分段圆弧重复轮廓",
        "current_version": 1, "created_at": "2026-10-27T00:00:00+00:00",
        "history": [{"at": "2026-10-27T00:00:00+00:00"}],
        "features": features, "sketches": sketches,
        "instances": [{"instance_id": "cnc", "definition_id": "cnc", "name": "CNC 件",
                        "pose": {"translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}}],
        "part_definitions": [{"definition_id": "cnc", "name": "CNC 件",
                               "manufacturing": {"process": "cnc"}}],
        "geometry": {
            "exact": {"valid": True, "volume_mm3": step_shape.Volume(), "solid_count": 1},
            "bounding_box": {"min": [box.xmin, box.ymin, box.zmin],
                             "max": [box.xmax, box.ymax, box.zmax]},
            "parts": [{"part_id": "cnc", "feature_ids": ["cut-circle", "cut-arcs", "cut-quadrants"],
                       "name": "CNC 件", "kind": "manufactured", "volume_mm3": step_shape.Volume(),
                       "solid_count": 1,
                       "bbox": {"min": [box.xmin, box.ymin, box.zmin],
                                "max": [box.xmax, box.ymax, box.zmax]}}],
        },
        "drawing_annotations": [
            {"annotation_id": "depth-circle", "feature_id": "cut-circle", "parameter": "length",
             "kind": "linear", "value": 0.1, "source_kind": "user_instruction",
             "source_reference": "整圆切深"},
            {"annotation_id": "depth-arcs", "feature_id": "cut-arcs", "parameter": "length",
             "kind": "linear", "value": 0.1, "source_kind": "user_instruction",
             "source_reference": "双半圆切深"},
            {"annotation_id": "depth-quadrants", "feature_id": "cut-quadrants", "parameter": "length",
             "kind": "linear", "value": 0.1, "source_kind": "user_instruction",
             "source_reference": "四象限圆弧切深"},
            {"annotation_id": "radius-circle", "sketch_id": "circle-profile",
             "constraint_id": "circle-radius", "kind": "linear", "value": 0.1,
             "source_kind": "user_instruction", "source_reference": "整圆半径"},
        ],
        "checks": [],
    }
    instance = project["instances"][0]
    assert _sketch_hole_face(step_shape.Solids()[0], features[0], circle, instance,
                             {instance["instance_id"]: instance}) is not None
    sketch_map = {item["sketch_id"]: item for item in sketches}
    assert _duplicate_profile_feature(features, sketch_map, features[1])
    assert _duplicate_profile_feature(features, sketch_map, features[2])

    projections, statuses = _step_dimension_annotations(project, step_shape)

    assert projections == [], statuses
    assert set(statuses) == {"depth-circle", "depth-arcs", "depth-quadrants", "radius-circle"}
    assert all(status.startswith("仅参数索引：不同草图引用同一 STEP") for status in statuses.values())
    pdf = create_drawing_pdf(project, step_path, file_record(step_path)["sha256"], 0.2, None, None)
    assert pdf.startswith(b"%PDF-")
    pdf_path = tmp_path / "circle-and-segmented-arcs-source-only.pdf"
    pdf_path.write_bytes(pdf)
    import shutil
    import subprocess
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        text = subprocess.run([pdftotext, "-layout", str(pdf_path), "-"],
                              check=True, capture_output=True, text=True).stdout
        compact = "".join(text.split())
        assert all(f"{feature}.length" in compact
                   for feature in ("cut-circle", "cut-arcs", "cut-quadrants"))
        assert compact.count("仅参数索引") >= 4


def test_tilted_single_circle_cut_radius_maps_final_step_cylinder(tmp_path):
    from app.cad import _pose_location

    stock = cq.Solid.makeBox(24, 24, 6, cq.Vector(-12, -12, 0))
    local_shape = stock.cut(cq.Solid.makeCylinder(3, 6, cq.Vector(0, 0, 0))).clean()
    assert local_shape.isValid() and len(local_shape.Solids()) == 1
    q = math.sin(math.pi / 12) / math.sqrt(2)
    pose = {"translation_mm": [40, 30, 15], "rotation_xyzw": [q, q, 0, math.cos(math.pi / 12)]}
    tilted_shape = local_shape.moved(_pose_location(pose))
    step_path = tmp_path / "tilted-single-circle-cut.step"
    cq.exporters.export(tilted_shape, str(step_path))
    step_shape = cq.importers.importStep(str(step_path)).val()
    assert step_shape.isValid() and len(step_shape.Solids()) == 1
    box = tilted_shape.BoundingBox()
    sketch = {"sketch_id": "circle-profile", "name": "单圆轮廓", "plane": "XY", "origin": [0, 0, 0],
              "entities": [{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": 3}],
              "constraints": [{"constraint_id": "circle-radius", "kind": "radius",
                               "entity_ids": ["circle"], "value": 3}]}
    feature = {"feature_id": "circle-cut", "name": "圆孔切削", "type": "cut", "depends_on": [],
               "target_definition_id": "cnc", "parameters": {"sketch_id": "circle-profile", "length": 6}}
    project = {
        "id": "tilted-single-circle", "name": "倾斜单圆切削", "current_version": 1,
        "created_at": "2026-10-26T00:00:00+00:00", "history": [{"at": "2026-10-26T00:00:00+00:00"}],
        "features": [feature], "sketches": [sketch],
        "instances": [{"instance_id": "cnc-tilted", "definition_id": "cnc", "name": "倾斜 CNC 件",
                        "pose": pose}],
        "part_definitions": [{"definition_id": "cnc", "name": "CNC 件",
                               "manufacturing": {"process": "cnc"}}],
        "geometry": {"exact": {"valid": True, "volume_mm3": tilted_shape.Volume(), "solid_count": 1},
                     "bounding_box": {"min": [box.xmin, box.ymin, box.zmin],
                                      "max": [box.xmax, box.ymax, box.zmax]},
                     "parts": [{"part_id": "cnc-tilted", "feature_ids": ["circle-cut"],
                                "name": "倾斜 CNC 件", "kind": "manufactured",
                                "volume_mm3": local_shape.Volume(), "solid_count": 1,
                                "bbox": {"min": [box.xmin, box.ymin, box.zmin],
                                         "max": [box.xmax, box.ymax, box.zmax]}}]},
        "drawing_annotations": [
            {"annotation_id": "circle-cut-depth", "feature_id": "circle-cut", "parameter": "length",
             "kind": "linear", "value": 0.1, "source_kind": "user_instruction", "source_reference": "圆孔切深"},
            {"annotation_id": "circle-radius", "sketch_id": "circle-profile",
             "constraint_id": "circle-radius", "kind": "linear", "value": 0.1,
             "source_kind": "user_instruction", "source_reference": "圆孔半径"},
        ],
        "checks": [],
    }
    projections, statuses = _step_dimension_annotations(project, step_shape)
    assert statuses == {key: "已唯一映射 1 个同版 STEP 子形状"
                        for key in ("circle-cut-depth", "circle-radius")}
    assert len(projections) == 2
    by_id = {item["annotation"]["annotation_id"]: item for item in projections}
    assert by_id["circle-cut-depth"]["subshape_kind"] == "sketch-hole-wall"
    assert by_id["circle-cut-depth"]["model_size"] == pytest.approx((6, 6), abs=1e-4)
    assert by_id["circle-radius"]["subshape_kind"] == "sketch-hole-radius"
    assert by_id["circle-radius"]["view_name"].startswith("零件局部坐标 / ")
    for annotation_id, expected_label in (("circle-cut-depth", "圆孔切削.length 6 ±0.1 mm"),
                                          ("circle-radius", "R3 ±0.1 mm")):
        figure = _draw_step_dimension_page(
            by_id[annotation_id], _font(), project, file_record(step_path)["sha256"])
        try:
            figure.canvas.draw()
            assert expected_label in [item.get_text() for item in figure.axes[0].texts]
            figure.savefig(tmp_path / f"tilted-single-circle-{annotation_id}.png")
        finally:
            plt.close(figure)
    pdf = create_drawing_pdf(project, step_path, file_record(step_path)["sha256"], 0.2, None, None)
    assert pdf.startswith(b"%PDF-")
    (tmp_path / "tilted-single-circle.pdf").write_bytes(pdf)


def test_xz_arc_profile_does_not_claim_nonmatching_step_faces(tmp_path):
    origin = cq.Vector(0, 5, 0)
    point = lambda x, z: origin + cq.Vector(x, 0, z)
    half_chord = 3 * math.cos(math.pi / 6)
    arc = cq.Edge.makeThreePointArc(point(half_chord, 1.5), point(0, 3), point(-half_chord, 1.5))
    chord = cq.Edge.makeLine(point(-half_chord, 1.5), point(half_chord, 1.5))
    wire = cq.Wire.combine([arc, chord])[0]
    stock = cq.Solid.makeBox(20, 5, 20, cq.Vector(-10, 0, 0))
    solid = stock.cut(cq.Solid.extrudeLinear(wire, [], cq.Vector(0, -5, 0))).clean()
    assert solid.isValid() and len(solid.Solids()) == 1
    step_path = tmp_path / "xz-single-d-profile.step"
    cq.exporters.export(solid, str(step_path))
    step_shape = cq.importers.importStep(str(step_path)).val()
    assert step_shape.isValid() and len(step_shape.Solids()) == 1
    box = solid.BoundingBox()
    project = {
        "id": "xz-d-profile", "name": "XZ D 形切削", "current_version": 1,
        "created_at": "2026-10-26T00:00:00+00:00", "history": [{"at": "2026-10-26T00:00:00+00:00"}],
        "features": [{"feature_id": "xz-cut", "name": "XZ 圆弧切削", "type": "cut", "depends_on": [],
                      "target_definition_id": "cnc", "parameters": {"sketch_id": "xz-profile", "length": 5}}],
        "sketches": [{"sketch_id": "xz-profile", "name": "XZ 圆弧加弦", "plane": "XZ",
                       "origin": [0, 5, 0], "entities": [
                           authored_arc({"entity_id": "arc", "type": "arc", "start": [half_chord, 1.5],
                            "through": [0, 3], "end": [-half_chord, 1.5]}),
                           {"entity_id": "chord", "type": "line", "start": [-half_chord, 1.5],
                            "end": [half_chord, 1.5]},
                       ], "constraints": [
                           {"constraint_id": "xz-radius", "kind": "radius", "entity_ids": ["arc"], "value": 4},
                           {"constraint_id": "xz-angle", "kind": "arc_angle", "entity_ids": ["arc"], "value": 120},
                           {"constraint_id": "xz-join-a", "kind": "coincident", "entity_ids": ["arc", "chord"]},
                           {"constraint_id": "xz-join-b", "kind": "coincident", "entity_ids": ["chord", "arc"]},
                       ]}],
        "instances": [{"instance_id": "cnc", "definition_id": "cnc", "name": "CNC 件",
                       "pose": {"translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}}],
        "part_definitions": [{"definition_id": "cnc", "name": "CNC 件",
                               "manufacturing": {"process": "cnc"}}],
        "geometry": {"exact": {"valid": True, "volume_mm3": solid.Volume(), "solid_count": 1},
                     "bounding_box": {"min": [box.xmin, box.ymin, box.zmin],
                                      "max": [box.xmax, box.ymax, box.zmax]},
                     "parts": [{"part_id": "cnc", "feature_ids": ["xz-cut"], "name": "CNC 件",
                                "kind": "manufactured", "volume_mm3": solid.Volume(), "solid_count": 1,
                                "bbox": {"min": [box.xmin, box.ymin, box.zmin],
                                         "max": [box.xmax, box.ymax, box.zmax]}}]},
        "drawing_annotations": [
            {"annotation_id": "xz-length", "feature_id": "xz-cut", "parameter": "length", "kind": "linear",
             "value": 0.1, "source_kind": "user_instruction", "source_reference": "XZ 切深"},
            {"annotation_id": "xz-radius", "sketch_id": "xz-profile", "constraint_id": "xz-radius",
             "kind": "linear", "value": 0.1, "source_kind": "user_instruction", "source_reference": "XZ 半径"},
            {"annotation_id": "xz-angle", "sketch_id": "xz-profile", "constraint_id": "xz-angle",
             "kind": "angular", "value": 1, "source_kind": "user_instruction", "source_reference": "XZ 圆弧角"},
        ], "checks": [],
    }
    projections, statuses = _step_dimension_annotations(project, step_shape)
    assert projections == []
    assert set(statuses) == {"xz-length", "xz-radius", "xz-angle"}
    assert statuses == {
        "xz-length": "仅参数索引：圆弧和弦线不能唯一映射到 STEP 切削侧壁",
        "xz-radius": "仅参数索引：圆弧中心、半径、扫角和轴向范围不能唯一匹配 STEP 圆柱面",
        "xz-angle": "仅参数索引：圆弧端点、扫角、半径和轴向范围不能唯一匹配 STEP 圆柱面",
    }
    pdf = create_drawing_pdf(project, step_path, file_record(step_path)["sha256"], 0.2, None, None)
    assert pdf.startswith(b"%PDF-")
    (tmp_path / "xz-single-d-profile-step-mismatch.pdf").write_bytes(pdf)


def test_sketch_arc_dimensions_require_one_arc_chord_and_two_endpoint_joins():
    sketch = {"sketch_id": "arc-profile", "name": "圆弧轮廓", "plane": "XY", "entities": [
        authored_arc({"entity_id": "arc", "type": "arc", "start": [2, 0], "through": [0, 2], "end": [-2, 0]}),
        {"entity_id": "chord", "type": "line", "start": [-2, 0], "end": [2, 0]},
    ], "constraints": [
        {"constraint_id": "radius", "kind": "radius", "entity_ids": ["arc"], "value": 3},
        {"constraint_id": "join-a", "kind": "coincident", "entity_ids": ["arc", "chord"]},
        {"constraint_id": "join-b", "kind": "coincident", "entity_ids": ["chord", "arc"]},
    ]}
    assert _sketch_arc_constraint_geometry(sketch, sketch["constraints"][0]) == pytest.approx(
        (0, 0, 3, 0, math.pi))
    angle = {"constraint_id": "arc-angle", "kind": "arc_angle", "entity_ids": ["arc"], "value": 120}
    sketch["constraints"].append(angle)
    geometry = _sketch_arc_constraint_geometry(sketch, angle)
    assert geometry[2] == pytest.approx(3)
    assert abs(math.degrees(geometry[4])) == pytest.approx(120)
    sketch["constraints"].append({"constraint_id": "extra", "kind": "fixed", "entity_ids": ["arc"]})
    assert _sketch_arc_constraint_geometry(sketch, sketch["constraints"][0]) is None


def test_drawing_schedules_use_explicit_feature_sketch_and_part_datum_sources():
    dimensions, datums = _drawing_schedules({
        "geometry": {"parts": [{"name": "底座", "feature_ids": ["shell", "extrude"]}]},
        "features": [
            {"feature_id": "shell", "name": "壳体", "parameters": {"length": 150, "draft_angle": 1}},
            {"feature_id": "extrude", "name": "拉伸", "parameters": {"sketch_id": "profile", "length": 20}},
        ],
        "sketches": [{"sketch_id": "profile", "name": "轮廓", "constraints": [{
            "constraint_id": "dim-1", "kind": "length", "value": 18,
            "entity_ids": ["edge-1"],
        }]}],
        "part_definitions": [{"definition_id": "base", "name": "底座定义", "datums": [
            {"datum_id": "datum-a", "name": "基准 A", "kind": "plane", "status": "valid",
             "pose": {"translation_mm": [1, 2, 3], "rotation_xyzw": [0, 0, 0, 1]}},
            {"datum_id": "datum-invalid", "name": "失效基准", "kind": "axis", "status": "invalid",
             "invalid_reason": "来源边被删除后无法恢复"},
        ]}],
        "instances": [{"instance_id": "base-1", "definition_id": "base", "name": "底座实例"}],
    })
    assert ["底座", "壳体", "shell", "长度", "150 mm"] in dimensions
    assert ["底座", "拉伸", "profile:dim-1", "轮廓 · 线长 · edge-1", "18 mm"] in dimensions
    assert datums == [
        ["底座实例", "基准 A", "datum-a", "plane / valid",
         "局部位置 1, 2, 3 mm；局部姿态 xyzw 0, 0, 0, 1"],
        ["底座实例", "失效基准", "datum-invalid", "axis / invalid",
         "局部位置 0, 0, 0 mm；局部姿态 xyzw 0, 0, 0, 1；失效原因：来源边被删除后无法恢复"],
    ]


def test_drawing_schedule_pages_wrap_long_ids_and_preserve_every_row():
    rows = [["CNC Part 等2个实例", "CNC 混合多轮廓切削",
             "four-cnc-multiwire-sketch:multiwire-triangle-orientation",
             "CNC 混合多轮廓切削 · 方向角 · triangle-bottom", "0°"] for _ in range(90)]
    pages = _drawing_schedule_pages(rows, [0.14, 0.18, 0.24, 0.23, 0.21])

    assert [len(page) for page in pages] == [27, 27, 27, 9]
    assert all("\n" in row[2] for page in pages for row in page)
    assert sum(map(len, pages)) == len(rows)


def test_drawing_schedule_rejects_unbounded_datum_lists():
    definitions = [{
        "definition_id": f"part-{part_index}", "name": f"零件 {part_index}",
        "datums": [{"datum_id": f"datum-{part_index}-{index}", "name": "基准",
                    "kind": "point", "status": "valid"} for index in range(1000)],
    } for part_index in range(6)]
    with pytest.raises(ValueError, match="5000"):
        _drawing_schedules({"part_definitions": definitions})


def test_feature_detail_pages_use_source_dimensions_and_support_plain_counterbores():
    project = {
        "geometry": {"parts": [
            {"name": "基座", "feature_ids": ["shell", "boss"]},
            {"name": "基座副本", "feature_ids": ["shell", "boss"]},
        ]},
        "features": [
            {"feature_id": "shell", "name": "壳体", "type": "shell", "parameters": {
                "length": 100, "width": 80, "height": 30, "wall_thickness": 2,
                "floor_thickness": 2, "corner_radius": 4, "draft_angle": 1,
            }},
            {"feature_id": "boss", "name": "柱", "type": "boss", "parameters": {
                "x": 10, "y": 12, "height": 8, "outer_diameter": 7, "hole_diameter": 3,
            }},
        ],
    }
    details = _feature_detail_pages(project)
    boss = next(item for item in details if item["feature_id"] == "boss")
    assert boss["part_name"] == "基座"
    assert boss["instance_names"] == ["基座", "基座副本"]
    assert boss["views"][0]["data"]["circles"] == [(7, "外径 Ø7 mm"), (3, "孔径 Ø3 mm")]
    expected_top_diameter = 7 - 2 * 8 * math.tan(math.radians(1))
    assert boss["views"][1]["data"]["top_diameter"] == pytest.approx(expected_top_diameter)
    dimensions, _ = _drawing_schedules(project)
    assert ["基座 等2个实例", "壳体", "shell", "长度", "100 mm"] in dimensions

    figure, axis = plt.subplots()
    try:
        _draw_feature_detail(axis, {
            "kind": "counterbore-section", "width": 8, "height": 12,
            "horizontal": "Ø4 mm", "vertical": "深 12 mm",
            "data": {"hole_diameter": 4, "counterbore_diameter": 0,
                     "counterbore_depth": 0, "depth": 12},
        }, 1, FontProperties())
    finally:
        plt.close(figure)


def test_parameterized_feature_details_render_every_supported_feature_family(tmp_path):
    from matplotlib.backends.backend_pdf import PdfPages
    from app.drawing import DETAIL_SCALES, _draw_feature_detail_page

    feature_parameters = [
        ("shell", {"length": 100, "width": 80, "height": 30, "wall_thickness": 2,
                   "floor_thickness": 2, "corner_radius": 4, "draft_angle": 1}),
        ("component", {"x": 10, "y": 20, "z": 30, "length": 40, "width": 25, "height": 8}),
        ("boss", {"x": 10, "y": 12, "height": 8, "outer_diameter": 7, "hole_diameter": 3}),
        ("rib", {"x": 4, "y": 6, "length": 30, "thickness": 2, "height": 12, "axis": "x"}),
        ("opening", {"side": "front", "x": 8, "z": 4, "width": 12, "height": 7}),
        ("stock", {"length": 100, "width": 60, "height": 20}),
        ("sheet_blank", {"length": 100, "width": 60, "thickness": 2}),
        ("pocket", {"x": 10, "y": 12, "length": 25, "width": 15, "depth": 4, "corner_radius": 2}),
        ("counterbore", {"x": 10, "y": 12, "hole_diameter": 6, "depth": 10,
                         "counterbore_diameter": 0, "counterbore_depth": 0}),
        ("sheet_cutout", {"shape": "hole", "x": 12, "y": 14, "length": 6,
                          "width": 6, "corner_radius": 0, "min_edge_distance": 3}),
        ("sheet_cutout", {"shape": "slot", "x": 12, "y": 14, "length": 12,
                          "width": 5, "corner_radius": 2, "min_edge_distance": 3}),
    ]
    features = [{"feature_id": f"feature-{index}", "name": f"{kind}-{index}", "type": kind,
                 "target_definition_id": "part", "parameters": parameters}
                for index, (kind, parameters) in enumerate(feature_parameters)]
    project = {"name": "参数化特征详图验收", "current_version": 7, "features": features,
               "part_definitions": [{"definition_id": "part", "name": "测试零件"}],
               "geometry": {"parts": []}}
    details = _feature_detail_pages(project)
    assert len(details) == len(feature_parameters)
    assert {detail["feature_type"] for detail in details} == {
        "shell", "component", "boss", "rib", "opening", "stock", "sheet_blank",
        "pocket", "counterbore", "sheet_cutout",
    }
    with PdfPages(tmp_path / "parameterized-feature-details.pdf") as pdf:
        for detail in details:
            figure = _draw_feature_detail_page(detail, _font(), project, "a" * 64, 0.2, DETAIL_SCALES)
            try:
                figure.canvas.draw()
                assert len(figure.axes) == len(detail["views"])
                assert all(any(text.get_text().startswith("比例 ") for text in axis.texts)
                           for axis in figure.axes)
                pdf.savefig(figure)
            finally:
                plt.close(figure)


def test_drawing_pdf_uses_the_requested_design_revision_and_tolerance(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
        response = client.get(
            f"/api/v1/projects/{project['id']}/export/pdf?version=1&tolerance_mm=0.2"
        )
        assert response.status_code == 200, response.text
        assert response.headers["content-type"] == "application/pdf"
        assert response.headers["content-disposition"] == 'attachment; filename="design-v1.pdf"'
        assert response.content.startswith(b"%PDF-")
        assert len(response.content) > 10_000
        content_sha256 = response.headers["x-drawing-content-sha256"]
        assert re.fullmatch(r"[0-9a-f]{64}", content_sha256)
        repeated = client.get(f"/api/v1/projects/{project['id']}/export/pdf?version=1&tolerance_mm=0.2")
        assert repeated.headers["x-drawing-content-sha256"] == content_sha256
        assert repeated.content == response.content
        details = _feature_detail_pages(project)
        assert any(item["feature_type"] == "boss" and len(item["views"]) == 2 for item in details)
        dimension_rows, datum_rows = _drawing_schedules(project)
        expected_pages = (1 + len(details)
                          + len(_drawing_schedule_pages(dimension_rows, [0.14, 0.18, 0.24, 0.23, 0.21]))
                          + len(_drawing_schedule_pages(datum_rows, [0.14, 0.18, 0.17, 0.15, 0.36])))
        assert len(re.findall(rb"/Type\s*/Page\b", response.content)) == expected_pages
        assert client.get(f"/api/v1/projects/{project['id']}/export/pdf?version=1&tolerance_mm=0").status_code == 422


def test_source_tracked_drawing_annotation_is_versioned_and_listed_in_pdf(tmp_path):
    import shutil
    import subprocess

    with TestClient(create_app(tmp_path)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
        version_one_refs = {part["part_id"]: {item["reference_id"] for item in part["topology_refs"]}
                            for part in project["geometry"]["parts"]}
        assert all(item["design_version"] == 1 for part in project["geometry"]["parts"]
                   for item in part["topology_refs"])
        shell = next(item for item in project["features"] if item["type"] == "shell")
        source_reference = "引用依据" * 30
        assert len(source_reference) == 120
        annotation = {
            "annotation_id": "wall-tolerance", "feature_id": shell["feature_id"],
            "parameter": "wall_thickness", "kind": "linear", "value": 0.1,
            "symbol": None, "datum_ids": [], "source_kind": "standard",
            "source_reference": source_reference,
        }
        response = client.post(f"/api/v1/projects/{project['id']}/drawing-annotations", json={
            "expected_version": 1, "annotation": annotation,
        })
        assert response.status_code == 200, response.text
        project = response.json()
        assert project["current_version"] == 2
        assert project["geometry"]["design_version"] == 2
        version_two_refs = {part["part_id"]: {item["reference_id"] for item in part["topology_refs"]}
                            for part in project["geometry"]["parts"]}
        assert all(item["design_version"] == 2 for part in project["geometry"]["parts"]
                   for item in part["topology_refs"])
        assert all(version_one_refs[part_id].isdisjoint(references)
                   for part_id, references in version_two_refs.items())
        historical_refs = {part["part_id"]: {item["reference_id"] for item in part["topology_refs"]}
                           for part in client.get(f"/api/v1/projects/{project['id']}/versions/1").json()["geometry"]["parts"]}
        assert historical_refs == version_one_refs
        assert project["schema_version"] == "1.0"
        floor_annotation = {
            "annotation_id": "floor-tolerance", "feature_id": shell["feature_id"],
            "parameter": "floor_thickness", "kind": "linear", "value": 0.1,
            "symbol": None, "datum_ids": [], "source_kind": "standard",
            "source_reference": "底厚依据",
        }
        response = client.post(f"/api/v1/projects/{project['id']}/drawing-annotations", json={
            "expected_version": 2, "annotation": floor_annotation,
        })
        assert response.status_code == 200, response.text
        project = response.json()
        assert project["current_version"] == 3
        assert project["geometry"]["design_version"] == 3
        version_three_refs = {part["part_id"]: {item["reference_id"] for item in part["topology_refs"]}
                              for part in project["geometry"]["parts"]}
        assert all(item["design_version"] == 3 for part in project["geometry"]["parts"]
                   for item in part["topology_refs"])
        assert all(version_two_refs[part_id].isdisjoint(references)
                   for part_id, references in version_three_refs.items())
        assert project["drawing_annotations"] == [
            {**annotation, "sketch_id": None, "constraint_id": None,
             "brep_part_id": None, "brep_reference_id": None, "brep_design_version": None, "brep_source_key": None,
             "brep_point_role": None, "brep_endpoint_source_key": None, "topology_origin": None},
            {**floor_annotation, "sketch_id": None, "constraint_id": None,
             "brep_part_id": None, "brep_reference_id": None, "brep_design_version": None, "brep_source_key": None,
             "brep_point_role": None, "brep_endpoint_source_key": None, "topology_origin": None},
        ]
        store = client.app.state.service.store
        step_path = store.artifact_dir(project["id"], 3) / "model.step"
        step_shape = cq.importers.importStep(str(step_path)).val()
        projections, projection_status = _step_dimension_annotations(project, step_shape)
        assert {item["subshape_kind"] for item in projections} == {
            "shell-wall-thickness", "shell-floor-thickness",
        }
        assert len(projections) == 2
        assert projection_status == {
            "wall-tolerance": "已唯一映射 1 个同版 STEP 子形状",
            "floor-tolerance": "已唯一映射 1 个同版 STEP 子形状",
        }
        for projection in projections:
            assert math.dist(*projection["constraint_points"]) == pytest.approx(2)
            assert projection["model_size"] == pytest.approx((100, 40))
        rows = _drawing_annotation_rows(project, projection_status)
        assert rows[0][1:3] == ["±0.1 mm", "—"]
        assert rows[0][3].replace("\n", "") == f"标准：{source_reference}"
        assert "已唯一映射" in rows[0][4] and "已唯一映射" in rows[1][4]

        response = client.get(f"/api/v1/projects/{project['id']}/export/pdf?version=3")
        assert response.status_code == 200, response.text
        pdftotext = shutil.which("pdftotext")
        if pdftotext:
            pdf_path = tmp_path / "long-source-reference.pdf"
            pdf_path.write_bytes(response.content)
            extracted = subprocess.run([pdftotext, "-raw", str(pdf_path), "-"],
                                       check=True, capture_output=True, text=True).stdout
            compact = "".join(extracted.split())
            assert source_reference in compact
            assert "shell.wall_thickness" in compact
            assert "shell.floor_thickness" in compact
            assert compact.count("2±0.1mm") >= 2
            assert "已唯一映射1个同版" in compact
        dimensions, datums = _drawing_schedules(project)
        expected_pages = (1 + len(_feature_detail_pages(project)) + max(1, (len(dimensions) + 35) // 36)
                          + max(1, (len(datums) + 35) // 36)
                          + len(_drawing_schedule_pages(rows, [0.28, 0.12, 0.16, 0.27, 0.17]))
                          + len(projections))
        assert len(re.findall(rb"/Type\s*/Page\b", response.content)) == expected_pages

        duplicate = dict(annotation, annotation_id="duplicate-wall-tolerance")
        response = client.post(f"/api/v1/projects/{project['id']}/drawing-annotations", json={
            "expected_version": 3, "annotation": duplicate,
        })
        assert response.status_code == 422
        assert client.get(f"/api/v1/projects/{project['id']}").json()["current_version"] == 3

        invalid = dict(annotation, annotation_id="wrong-unit", kind="angular")
        response = client.post(f"/api/v1/projects/{project['id']}/drawing-annotations", json={
            "expected_version": 3, "annotation": invalid,
        })
        assert response.status_code == 422
        assert client.get(f"/api/v1/projects/{project['id']}").json()["current_version"] == 3
        response = client.delete(f"/api/v1/projects/{project['id']}/drawing-annotations/wall-tolerance?expected_version=1")
        assert response.status_code == 409
        response = client.delete(f"/api/v1/projects/{project['id']}/drawing-annotations/wall-tolerance?expected_version=3")
        assert response.status_code == 200
        assert response.json()["drawing_annotations"] == [{**floor_annotation,
                                                             "sketch_id": None,
                                                             "constraint_id": None,
                                                             "brep_part_id": None,
                                                             "brep_reference_id": None,
                                                             "brep_design_version": None,
                                                             "brep_source_key": None,
                                                             "brep_point_role": None,
                                                             "brep_endpoint_source_key": None,
                                                             "topology_origin": None}]
        assert response.json()["current_version"] == 4


def test_shell_corner_radius_requires_four_unique_step_cylinders(tmp_path):
    import json
    import shutil
    import subprocess
    from copy import deepcopy
    from pathlib import Path
    from app.cad import build_geometry

    project = json.loads((Path(__file__).parent / "fixtures" / "enclosure.json").read_text())
    project["features"] = [project["features"][0]]
    project["features"][0]["parameters"]["draft_angle"] = 0
    project["created_at"] = "2026-10-26T00:00:00+00:00"
    project["history"] = [{"at": project["created_at"]}]
    project["drawing_annotations"] = [{
        "annotation_id": "shell-corner-radius", "feature_id": "shell", "parameter": "corner_radius",
        "kind": "linear", "value": 0.1, "source_kind": "user_instruction",
        "source_reference": "外壳外圆角半径",
    }]
    geometry = build_geometry(project, tmp_path)
    assert geometry["status"] == "success", geometry["diagnostics"]
    step_path = tmp_path / "model.step"
    step = cq.importers.importStep(str(step_path)).val()
    assert step.isValid() and len(step.Solids()) == 1
    project["geometry"] = geometry
    project["instances"] = [{
        "instance_id": part["part_id"], "definition_id": part["part_id"], "name": part["name"],
        "pose": {"translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]},
    } for part in geometry["parts"]]
    projections, statuses = _step_dimension_annotations(project, step)
    assert statuses == {"shell-corner-radius": "已唯一映射 1 个同版 STEP 子形状"}
    assert len(projections) == 1
    projection = projections[0]
    assert projection["subshape_kind"] == "shell-corner-radius"
    assert projection["model_size"] == pytest.approx((150, 100))
    assert projection["radius_geometry"] == pytest.approx((4, 96, 4, math.radians(135)))
    faces = projection["shape"].Faces()
    assert len(faces) == 4
    for face in faces:
        cylinder = face._geomAdaptor().Cylinder()
        assert cylinder.Radius() == pytest.approx(4)
        assert face.Area() == pytest.approx(math.pi * 4 * 40 / 2)
    figure = _draw_step_dimension_page(projection, _font(), project, file_record(step_path)["sha256"])
    try:
        figure.canvas.draw()
        labels = [item.get_text() for item in figure.axes[0].texts]
        assert any("R4 ±0.1 mm" in label for label in labels)
        figure.savefig(tmp_path / "shell-corner-radius-projection.png")
    finally:
        plt.close(figure)
    pdf_path = tmp_path / "shell-corner-radius.pdf"
    pdf_path.write_bytes(create_drawing_pdf(
        project, step_path, file_record(step_path)["sha256"], 0.2, None, None))
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        text = subprocess.run([pdftotext, "-raw", str(pdf_path), "-"],
                              check=True, capture_output=True, text=True).stdout
        compact = "".join(text.split())
        assert "R4±0.1mm" in compact
        assert "已唯一映射1个同版" in compact

    square = deepcopy(project)
    square["id"] = "square-shell-no-corner-radius"
    square["name"] = "方角外壳"
    square["features"][0]["parameters"]["corner_radius"] = 0
    square_dir = tmp_path / "square-shell"
    square_dir.mkdir()
    square_geometry = build_geometry(square, square_dir)
    assert square_geometry["status"] == "success", square_geometry["diagnostics"]
    square_path = square_dir / "model.step"
    square_step = cq.importers.importStep(str(square_path)).val()
    assert square_step.isValid() and len(square_step.Solids()) == 1
    square["geometry"] = square_geometry
    square["instances"] = [{
        "instance_id": part["part_id"], "definition_id": part["part_id"], "name": part["name"],
        "pose": {"translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]},
    } for part in square_geometry["parts"]]
    square_projections, square_statuses = _step_dimension_annotations(square, square_step)
    assert square_projections == []
    assert square_statuses == {
        "shell-corner-radius": "仅参数索引：壳体外圆角不能唯一匹配 STEP 圆柱面",
    }
    square_pdf = tmp_path / "square-shell-corner-radius-source-only.pdf"
    square_pdf.write_bytes(create_drawing_pdf(
        square, square_path, file_record(square_path)["sha256"], 0.2, None, None))
    if pdftotext:
        square_text = subprocess.run([pdftotext, "-raw", str(square_pdf), "-"],
                                     check=True, capture_output=True, text=True).stdout
        square_compact = "".join(square_text.split())
        assert "shell.corner_radius" in square_compact
        assert "壳体外圆角不能唯一匹配STEP圆柱面" in square_compact

    drafted = deepcopy(project)
    drafted["features"][0]["parameters"]["draft_angle"] = 1
    drafted_dir = tmp_path / "drafted-shell"
    drafted_dir.mkdir()
    drafted_geometry = build_geometry(drafted, drafted_dir)
    assert drafted_geometry["status"] == "success", drafted_geometry["diagnostics"]
    drafted_path = drafted_dir / "model.step"
    drafted_step = cq.importers.importStep(str(drafted_path)).val()
    drafted["geometry"] = drafted_geometry
    drafted["instances"] = [{
        "instance_id": part["part_id"], "definition_id": part["part_id"], "name": part["name"],
        "pose": {"translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]},
    } for part in drafted_geometry["parts"]]
    drafted_projections, drafted_statuses = _step_dimension_annotations(drafted, drafted_step)
    assert drafted_projections == []
    assert drafted_statuses == {
        "shell-corner-radius": "仅参数索引：壳体拔模会使外圆角壁成为锥面",
    }
    drafted_pdf = tmp_path / "drafted-shell-corner-radius.pdf"
    drafted_pdf.write_bytes(create_drawing_pdf(
        drafted, drafted_path, file_record(drafted_path)["sha256"], 0.2, None, None))
    if pdftotext:
        text = subprocess.run([pdftotext, "-raw", str(drafted_pdf), "-"],
                              check=True, capture_output=True, text=True).stdout
        assert "仅参数索引：壳体拔模会使外圆角壁成为锥面" in "".join(text.split())


def test_shell_draft_angle_requires_unique_outer_walls_across_step_sections(tmp_path):
    import json
    import shutil
    import subprocess
    from copy import deepcopy
    from pathlib import Path
    from app.cad import build_geometry

    source = json.loads((Path(__file__).parent / "fixtures" / "enclosure.json").read_text())
    shell = source["features"][0]
    shell["parameters"]["draft_angle"] = 1
    source["features"] = [shell]
    source["created_at"] = "2026-10-26T00:00:00+00:00"
    source["history"] = [{"at": source["created_at"]}]
    source["drawing_annotations"] = [{
        "annotation_id": "shell-draft-angle", "feature_id": "shell", "parameter": "draft_angle",
        "kind": "angular", "value": 0.1, "source_kind": "user_instruction",
        "source_reference": "外壳拔模角要求",
    }]
    geometry = build_geometry(source, tmp_path)
    assert geometry["status"] == "success", geometry["diagnostics"]
    step_path = tmp_path / "model.step"
    step = cq.importers.importStep(str(step_path)).val()
    assert step.isValid() and len(step.Solids()) == 1
    source["geometry"] = geometry
    source["instances"] = [{
        "instance_id": part["part_id"], "definition_id": part["part_id"], "name": part["name"],
        "pose": {"translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]},
    } for part in geometry["parts"]]
    projections, statuses = _step_dimension_annotations(source, step)
    assert statuses == {"shell-draft-angle": "已唯一映射 1 个同版 STEP 子形状"}
    assert len(projections) == 1
    projection = projections[0]
    assert projection["subshape_kind"] == "shell-draft-angle"
    assert projection["model_size"] == pytest.approx((100, 40))
    assert projection["angle_geometry"][3] == pytest.approx(1)
    assert math.degrees(math.atan2(
        abs(projection["angle_geometry"][1][0] - projection["angle_geometry"][0][0]),
        abs(projection["angle_geometry"][1][1] - projection["angle_geometry"][0][1]))) == pytest.approx(1)
    figure = _draw_step_dimension_page(projection, _font(), source, file_record(step_path)["sha256"])
    try:
        figure.canvas.draw()
        labels = [item.get_text() for item in figure.axes[0].texts]
        assert any("1° ±0.1°" in label for label in labels), labels
        figure.savefig(tmp_path / "shell-draft-angle-projection.png")
    finally:
        plt.close(figure)
    pdf_path = tmp_path / "shell-draft-angle.pdf"
    pdf_path.write_bytes(create_drawing_pdf(
        source, step_path, file_record(step_path)["sha256"], 0.2, None, None))
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        text = subprocess.run([pdftotext, "-raw", str(pdf_path), "-"],
                              check=True, capture_output=True, text=True).stdout
        compact = "".join(text.split())
        assert "1°±0.1°" in compact
        assert "已唯一映射1个同版" in compact

    obstructed = deepcopy(source)
    opening = next(item for item in json.loads(
        (Path(__file__).parent / "fixtures" / "enclosure.json").read_text())["features"]
                   if item["type"] == "opening")
    opening["parameters"].update(x=5, z=2, width=140, height=36)
    obstructed["features"].append(opening)
    obstructed_dir = tmp_path / "obstructed-shell"
    obstructed_dir.mkdir()
    obstructed_geometry = build_geometry(obstructed, obstructed_dir)
    assert obstructed_geometry["status"] == "success", obstructed_geometry["diagnostics"]
    obstructed_path = obstructed_dir / "model.step"
    obstructed_step = cq.importers.importStep(str(obstructed_path)).val()
    obstructed["geometry"] = obstructed_geometry
    obstructed["instances"] = [{
        "instance_id": part["part_id"], "definition_id": part["part_id"], "name": part["name"],
        "pose": {"translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]},
    } for part in obstructed_geometry["parts"]]
    obstructed_projections, obstructed_statuses = _step_dimension_annotations(obstructed, obstructed_step)
    assert obstructed_projections == []
    assert obstructed_statuses == {
        "shell-draft-angle": "仅参数索引：最终 STEP 外壳斜线不能在多位置截面中唯一匹配",
    }
    obstructed_pdf = tmp_path / "obstructed-shell-draft-angle.pdf"
    obstructed_pdf.write_bytes(create_drawing_pdf(
        obstructed, obstructed_path, file_record(obstructed_path)["sha256"], 0.2, None, None))
    if pdftotext:
        text = subprocess.run([pdftotext, "-raw", str(obstructed_pdf), "-"],
                              check=True, capture_output=True, text=True).stdout
        assert "仅参数索引：最终STEP外壳斜线不能在多位置截面中唯一匹配" in "".join(text.split())


def test_shell_thickness_annotations_map_full_enclosure_step_sections(tmp_path):
    import json
    import shutil
    import subprocess
    from pathlib import Path
    from app.cad import build_geometry
    from app.drawing import PARAMETER_LABELS

    project = json.loads((Path(__file__).parent / "fixtures" / "enclosure.json").read_text())
    project["features"][0]["parameters"]["draft_angle"] = 1
    project["created_at"] = "2026-10-26T00:00:00+00:00"
    project["history"] = [{"at": project["created_at"]}]
    project["drawing_annotations"] = [
        {"annotation_id": parameter, "feature_id": "shell", "parameter": parameter,
         "kind": "linear", "value": 0.1, "source_kind": "user_instruction",
         "source_reference": PARAMETER_LABELS[parameter]}
        for parameter in ("wall_thickness", "floor_thickness")
    ]
    geometry = build_geometry(project, tmp_path)
    assert geometry["status"] == "success", geometry["diagnostics"]
    step_path = tmp_path / "model.step"
    step = cq.importers.importStep(str(step_path)).val()
    assert step.isValid() and len(step.Solids()) == 2
    project["geometry"] = geometry
    project["instances"] = [
        {"instance_id": part["part_id"], "definition_id": part["part_id"], "name": part["name"],
         "pose": {"translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}}
        for part in geometry["parts"]
    ]
    projections, statuses = _step_dimension_annotations(project, step)
    assert statuses == {
        "wall_thickness": "已唯一映射 1 个同版 STEP 子形状",
        "floor_thickness": "已唯一映射 1 个同版 STEP 子形状",
    }
    assert len(projections) == 2
    for projection in projections:
        assert projection["model_size"] == pytest.approx((100, 40))
        assert math.dist(*projection["constraint_points"]) == pytest.approx(2)
        figure = _draw_step_dimension_page(projection, _font(), project,
                                           file_record(step_path)["sha256"])
        try:
            figure.canvas.draw()
            assert any("2 ±0.1 mm" in item.get_text() for item in figure.axes[0].texts)
            figure.savefig(tmp_path / f"{projection['subshape_kind']}.png")
        finally:
            plt.close(figure)

    pdf_path = tmp_path / "shell-thickness-sections.pdf"
    pdf_path.write_bytes(create_drawing_pdf(project, step_path, file_record(step_path)["sha256"],
                                            0.2, None, None))
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        text = subprocess.run([pdftotext, "-raw", str(pdf_path), "-"],
                              check=True, capture_output=True, text=True).stdout
        compact = "".join(text.split())
        assert "wall_thickness" in compact and "floor_thickness" in compact
        assert compact.count("2±0.1mm") >= 2
        assert compact.count("已唯一映射1个同版") == 2

    obstructed = json.loads((Path(__file__).parent / "fixtures" / "enclosure.json").read_text())
    obstructed["features"][0]["parameters"]["draft_angle"] = 1
    obstructed["features"].append({
        "feature_id": "opening-wide", "name": "大开口", "type": "opening",
        "parameters": {"x": 5, "z": 2, "width": 140, "height": 36, "side": "front"},
        "depends_on": ["shell"],
    })
    obstructed["created_at"] = project["created_at"]
    obstructed["history"] = project["history"]
    obstructed["drawing_annotations"] = project["drawing_annotations"]
    obstructed_dir = tmp_path / "wall-obstructed"
    obstructed_dir.mkdir()
    obstructed_geometry = build_geometry(obstructed, obstructed_dir)
    assert obstructed_geometry["status"] == "success", obstructed_geometry["diagnostics"]
    obstructed_step_path = obstructed_dir / "model.step"
    obstructed_step = cq.importers.importStep(str(obstructed_step_path)).val()
    obstructed["geometry"] = obstructed_geometry
    obstructed["instances"] = [
        {"instance_id": part["part_id"], "definition_id": part["part_id"], "name": part["name"],
         "pose": {"translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}}
        for part in obstructed_geometry["parts"]
    ]
    obstructed_projections, obstructed_statuses = _step_dimension_annotations(obstructed, obstructed_step)
    assert obstructed_statuses == {
        "wall_thickness": "仅参数索引：最终 STEP 截面不能唯一匹配壳体壁厚",
        "floor_thickness": "已唯一映射 1 个同版 STEP 子形状",
    }
    assert [item["subshape_kind"] for item in obstructed_projections] == ["shell-floor-thickness"]
    obstructed_pdf = tmp_path / "wall-obstructed-source-index.pdf"
    obstructed_pdf.write_bytes(create_drawing_pdf(
        obstructed, obstructed_step_path, file_record(obstructed_step_path)["sha256"], 0.2, None, None))
    if pdftotext:
        text = subprocess.run([pdftotext, "-raw", str(obstructed_pdf), "-"],
                              check=True, capture_output=True, text=True).stdout
        compact = "".join(text.split())
        assert "最终STEP截面不能唯一匹配壳体壁厚" in compact
        assert "wall_thickness" in compact and "floor_thickness" in compact


def test_zero_draft_boss_diameters_map_step_cylinders_and_draft_stays_source_only(tmp_path):
    import shutil
    import subprocess

    with TestClient(create_app(tmp_path)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
        shell = next(item for item in project["features"] if item["type"] == "shell")
        changed = client.post(f"/api/v1/projects/{project['id']}/tools", json={
            "tool": "update_feature_parameters", "expected_version": project["current_version"],
            "arguments": {"feature_id": shell["feature_id"], "parameters": {"draft_angle": 0}},
        })
        assert changed.status_code == 200, changed.text
        project = changed.json()["project"]
        boss = next(item for item in project["features"] if item["feature_id"] == "boss-1")
        annotations = [
            {"annotation_id": "boss-1-outer-diameter", "feature_id": "boss-1",
             "parameter": "outer_diameter", "kind": "linear", "value": 0.1,
             "source_kind": "user_instruction", "source_reference": "零拔模螺丝柱外径"},
            {"annotation_id": "boss-1-hole-diameter", "feature_id": "boss-1",
             "parameter": "hole_diameter", "kind": "linear", "value": 0.1,
             "source_kind": "user_instruction", "source_reference": "零拔模螺丝柱孔径"},
            {"annotation_id": "boss-1-height", "feature_id": "boss-1",
             "parameter": "height", "kind": "linear", "value": 0.1,
             "source_kind": "user_instruction", "source_reference": "零拔模螺丝柱高度"},
            {"annotation_id": "boss-1-x", "feature_id": "boss-1",
             "parameter": "x", "kind": "linear", "value": 0.1,
             "source_kind": "user_instruction", "source_reference": "零拔模螺丝柱X定位"},
            {"annotation_id": "boss-1-y", "feature_id": "boss-1",
             "parameter": "y", "kind": "linear", "value": 0.1,
             "source_kind": "user_instruction", "source_reference": "零拔模螺丝柱Y定位"},
        ]
        for annotation in annotations:
            added = client.post(f"/api/v1/projects/{project['id']}/drawing-annotations", json={
                "expected_version": project["current_version"], "annotation": annotation,
            })
            assert added.status_code == 200, added.text
            project = added.json()
        store = client.app.state.service.store
        step_path = store.artifact_dir(project["id"], project["current_version"]) / "model.step"
        step_shape = cq.importers.importStep(str(step_path)).val()
        assert step_shape.isValid()
        projections, statuses = _step_dimension_annotations(project, step_shape)
        assert statuses == {item["annotation_id"]: "已唯一映射 1 个同版 STEP 子形状"
                            for item in annotations}
        assert len(projections) == 5
        by_parameter = {item["annotation"]["parameter"]: item for item in projections}
        assert by_parameter["outer_diameter"]["subshape_kind"] == "boss-outer-diameter"
        assert by_parameter["hole_diameter"]["subshape_kind"] == "boss-hole-diameter"
        assert by_parameter["height"]["subshape_kind"] == "boss-height"
        for parameter, expected_points in (
                ("x", ((0, boss["parameters"]["y"]), (boss["parameters"]["x"], boss["parameters"]["y"]))),
                ("y", ((boss["parameters"]["x"], 0), (boss["parameters"]["x"], boss["parameters"]["y"])) )):
            projection = by_parameter[parameter]
            assert projection["subshape_kind"] == f"boss-{parameter}-position"
            assert projection["model_size"] == pytest.approx((150, 100))
            assert projection["constraint_points"][0] == pytest.approx(expected_points[0])
            assert projection["constraint_points"][1] == pytest.approx(expected_points[1])
            assert math.dist(*projection["constraint_points"]) == pytest.approx(10)
            figure = _draw_step_dimension_page(projection, _font(), project,
                                               file_record(step_path)["sha256"])
            try:
                figure.canvas.draw()
                labels = [item.get_text() for item in figure.axes[0].texts]
                assert any("10 ±0.1 mm" in label for label in labels)
                figure.savefig(tmp_path / f"boss-{parameter}-position.png")
            finally:
                plt.close(figure)
        assert by_parameter["outer_diameter"]["model_size"] == pytest.approx(
            (boss["parameters"]["outer_diameter"], boss["parameters"]["height"]))
        assert by_parameter["hole_diameter"]["model_size"] == pytest.approx(
            (boss["parameters"]["hole_diameter"], boss["parameters"]["height"]))
        for parameter in ("outer_diameter", "hole_diameter"):
            face = by_parameter[parameter]["shape"].Faces()[0]
            cylinder = face._geomAdaptor().Cylinder()
            diameter = boss["parameters"][parameter]
            assert cylinder.Radius() == pytest.approx(diameter / 2)
            assert face.Area() == pytest.approx(math.pi * diameter * boss["parameters"]["height"])
            figure = _draw_step_dimension_page(by_parameter[parameter], _font(), project,
                                               file_record(step_path)["sha256"])
            try:
                figure.canvas.draw()
                labels = [item.get_text() for item in figure.axes[0].texts]
                assert any(f"Ø{diameter:g} ±0.1 mm" in label for label in labels)
                assert any("STEP 螺丝柱高度 9 mm" in label for label in labels)
                figure.savefig(tmp_path / f"boss-{parameter}-projection.png")
            finally:
                plt.close(figure)
        height_projection = by_parameter["height"]
        height_face = height_projection["shape"].Faces()[0]
        assert height_projection["model_size"] == pytest.approx((boss["parameters"]["outer_diameter"],
                                                                   boss["parameters"]["height"]))
        assert height_face.geomType() == "CYLINDER"
        assert height_face.Area() == pytest.approx(
            math.pi * boss["parameters"]["outer_diameter"] * boss["parameters"]["height"])
        figure = _draw_step_dimension_page(height_projection, _font(), project,
                                           file_record(step_path)["sha256"])
        try:
            figure.canvas.draw()
            labels = [item.get_text() for item in figure.axes[0].texts]
            assert any(f"{boss['name']}.height 9 ±0.1 mm" in label for label in labels)
            assert any("STEP 螺丝柱外径 Ø7 mm" in label for label in labels)
            figure.savefig(tmp_path / "boss-height-projection.png")
        finally:
            plt.close(figure)

        drawing = client.get(
            f"/api/v1/projects/{project['id']}/export/pdf?version={project['current_version']}&tolerance_mm=0.2")
        assert drawing.status_code == 200, drawing.text
        pdf_path = tmp_path / "boss-outer-diameter.pdf"
        pdf_path.write_bytes(drawing.content)
        pdftotext = shutil.which("pdftotext")
        if pdftotext:
            text = subprocess.run([pdftotext, "-raw", str(pdf_path), "-"],
                                  check=True, capture_output=True, text=True).stdout
            compact = "".join(text.split())
            assert "Ø7±0.1mm" in compact and "Ø3±0.1mm" in compact
            assert "STEP螺丝柱高度9mm" in compact
            assert f"{''.join(boss['name'].split())}.height9±0.1mm" in compact
            assert "STEP螺丝柱外径Ø7mm" in compact
            assert f"{''.join(boss['name'].split())}.x" in compact
            assert f"{''.join(boss['name'].split())}.y" in compact
            assert compact.count("已唯一映射1个同版") == 5

        # Coincident bosses require an open shell: the lid correctly rejects overlapping clearance holes.
        removed_lid = client.post(f"/api/v1/projects/{project['id']}/tools", json={
            "tool": "apply_design_changes", "expected_version": project["current_version"],
            "arguments": {"idempotency_key": "boss-drawing-open-shell", "changes": [
                {"tool": "delete_feature", "arguments": {"feature_id": feature_id, "confirm": True}}
                for feature_id in ("locator-front", "locator-back", "lid")
            ]},
        })
        assert removed_lid.status_code == 200, removed_lid.text
        project = removed_lid.json()["project"]
        duplicate = client.post(f"/api/v1/projects/{project['id']}/tools", json={
            "tool": "update_feature_parameters", "expected_version": project["current_version"],
            "arguments": {"feature_id": "boss-2", "parameters": {"x": boss["parameters"]["x"],
                                                                    "y": boss["parameters"]["y"]}},
        })
        assert duplicate.status_code == 200, duplicate.text
        duplicate_project = duplicate.json()["project"]
        duplicate_path = store.artifact_dir(
            duplicate_project["id"], duplicate_project["current_version"]) / "model.step"
        duplicate_step = cq.importers.importStep(str(duplicate_path)).val()
        duplicate_projections, duplicate_statuses = _step_dimension_annotations(duplicate_project, duplicate_step)
        assert duplicate_statuses["boss-1-x"] == "仅参数索引：重复螺丝柱位置不能唯一对应 STEP 圆柱壁"
        assert duplicate_statuses["boss-1-y"] == "仅参数索引：重复螺丝柱位置不能唯一对应 STEP 圆柱壁"
        assert not any(item["annotation"]["annotation_id"] in ("boss-1-x", "boss-1-y")
                       for item in duplicate_projections)
        duplicate_pdf = tmp_path / "duplicate-boss-position-source-only.pdf"
        duplicate_pdf.write_bytes(create_drawing_pdf(
            duplicate_project, duplicate_path, file_record(duplicate_path)["sha256"], 0.2, None, None))
        if pdftotext:
            duplicate_text = subprocess.run([pdftotext, "-raw", str(duplicate_pdf), "-"],
                                             check=True, capture_output=True, text=True).stdout
            assert "重复螺丝柱位置不能唯一对应STEP圆柱壁" in "".join(duplicate_text.split())

        restored = client.post(f"/api/v1/projects/{duplicate_project['id']}/tools", json={
            "tool": "update_feature_parameters", "expected_version": duplicate_project["current_version"],
            "arguments": {"feature_id": "boss-2", "parameters": {"x": 140, "y": 10}},
        })
        assert restored.status_code == 200, restored.text
        project = restored.json()["project"]
        updated = client.post(f"/api/v1/projects/{project['id']}/tools", json={
            "tool": "update_feature_parameters", "expected_version": project["current_version"],
            "arguments": {"feature_id": shell["feature_id"], "parameters": {"draft_angle": 1}},
        })
        assert updated.status_code == 200, updated.text
        drafted_project = updated.json()["project"]
        drafted_path = store.artifact_dir(drafted_project["id"], drafted_project["current_version"]) / "model.step"
        drafted_shape = cq.importers.importStep(str(drafted_path)).val()
        drafted_projections, drafted_statuses = _step_dimension_annotations(drafted_project, drafted_shape)
        assert drafted_projections == []
        assert drafted_statuses == {
            "boss-1-outer-diameter": "仅参数索引：壳体拔模会使螺丝柱内外圆柱壁成为锥面",
            "boss-1-hole-diameter": "仅参数索引：壳体拔模会使螺丝柱内外圆柱壁成为锥面",
            "boss-1-height": "仅参数索引：壳体拔模会使螺丝柱侧壁成为锥面",
            "boss-1-x": "仅参数索引：壳体拔模会使螺丝柱内外圆柱壁成为锥面",
            "boss-1-y": "仅参数索引：壳体拔模会使螺丝柱内外圆柱壁成为锥面",
        }
        drafted_pdf = client.get(
            f"/api/v1/projects/{drafted_project['id']}/export/pdf?"
            f"version={drafted_project['current_version']}&tolerance_mm=0.2")
        assert drafted_pdf.status_code == 200, drafted_pdf.text
        if pdftotext:
            drafted_path = tmp_path / "drafted-boss-outer-diameter.pdf"
            drafted_path.write_bytes(drafted_pdf.content)
            drafted_text = subprocess.run([pdftotext, "-raw", str(drafted_path), "-"],
                                          check=True, capture_output=True, text=True).stdout
            assert "仅参数索引：壳体拔模会使螺丝柱内外圆柱壁成为锥面" in "".join(drafted_text.split())


@pytest.mark.parametrize("axis", ["x", "y"])
def test_rib_dimensions_require_unique_step_walls_and_top_face(tmp_path, axis):
    import json
    import shutil
    import subprocess
    from pathlib import Path
    from app.cad import build_geometry

    source = json.loads((Path(__file__).parent / "fixtures" / "enclosure.json").read_text())
    shell, rib = source["features"][0], source["features"][8]
    shell["parameters"]["draft_angle"] = 0
    rib["parameters"].update(x=20, y=30 if axis == "x" else 10,
                              length=80, thickness=1.2, height=6, axis=axis)
    base = {**source, "features": [shell, rib], "current_version": 1,
            "created_at": "2026-10-26T00:00:00+00:00", "history": [{"at": "2026-10-26T00:00:00+00:00"}],
            "drawing_annotations": [
                {"annotation_id": "rib-length", "feature_id": "rib-1", "parameter": "length",
                 "kind": "linear", "value": 0.1, "source_kind": "user_instruction",
                 "source_reference": "筋肋长度"},
                {"annotation_id": "rib-height", "feature_id": "rib-1", "parameter": "height",
                 "kind": "linear", "value": 0.1, "source_kind": "user_instruction",
                 "source_reference": "筋肋高度"},
                {"annotation_id": "rib-thickness", "feature_id": "rib-1", "parameter": "thickness",
                 "kind": "linear", "value": 0.1, "source_kind": "user_instruction",
                 "source_reference": "筋肋厚度"},
                {"annotation_id": "rib-x", "feature_id": "rib-1", "parameter": "x",
                 "kind": "linear", "value": 0.1, "source_kind": "user_instruction",
                 "source_reference": "筋肋X定位"},
                {"annotation_id": "rib-y", "feature_id": "rib-1", "parameter": "y",
                 "kind": "linear", "value": 0.1, "source_kind": "user_instruction",
                 "source_reference": "筋肋Y定位"},
            ]}
    single_dir = tmp_path / "single-rib"
    single_dir.mkdir()
    single_geometry = build_geometry(base, single_dir)
    assert single_geometry["status"] == "success", single_geometry["diagnostics"]
    single_step_path = single_dir / "model.step"
    single_step = cq.importers.importStep(str(single_step_path)).val()
    assert single_step.isValid() and len(single_step.Solids()) == 1
    instance = {"instance_id": "shell", "definition_id": "shell", "name": "下壳",
                "pose": {"translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}}
    single_project = {**base, "geometry": single_geometry, "instances": [instance]}
    single_projections, single_statuses = _step_dimension_annotations(single_project, single_step)
    assert single_statuses == {
        "rib-length": "已唯一映射 1 个同版 STEP 子形状",
        "rib-height": "已唯一映射 1 个同版 STEP 子形状",
        "rib-thickness": "已唯一映射 1 个同版 STEP 子形状",
        "rib-x": "已唯一映射 1 个同版 STEP 子形状",
        "rib-y": "已唯一映射 1 个同版 STEP 子形状",
    }
    assert len(single_projections) == 5
    for projection in single_projections:
        parameter = projection["annotation"]["parameter"]
        if parameter in ("x", "y"):
            assert projection["subshape_kind"] == f"rib-{parameter}-position"
            assert projection["model_size"] == pytest.approx((150, 100))
            expected_x = ((0, 30.6), (20, 30.6)) if axis == "x" else ((0, 50), (20, 50))
            expected_y = ((60, 0), (60, 30)) if axis == "x" else ((20.6, 0), (20.6, 10))
            expected_points = expected_x if parameter == "x" else expected_y
            assert projection["constraint_points"][0] == pytest.approx(expected_points[0])
            assert projection["constraint_points"][1] == pytest.approx(expected_points[1])
            assert math.dist(*projection["constraint_points"]) == pytest.approx(
                20 if parameter == "x" else (30 if axis == "x" else 10))
        elif parameter == "thickness":
            expected_size = (80, 1.2) if axis == "x" else (1.2, 80)
            assert projection["subshape_kind"] == "rib-thickness"
            assert projection["model_size"] == pytest.approx(expected_size)
            assert projection["shape"].Area() == pytest.approx(96)
            assert projection["shape"].geomType() == "PLANE"
        else:
            assert projection["subshape_kind"] == f"rib-{parameter}"
            assert projection["model_size"] == pytest.approx((80, 6))
            faces = projection["shape"].Faces()
            assert len(faces) == 2
            assert all(face.geomType() == "PLANE" and face.Area() == pytest.approx(480) for face in faces)
        figure = _draw_step_dimension_page(projection, _font(), single_project,
                                           file_record(single_step_path)["sha256"])
        try:
            figure.canvas.draw()
            labels = [item.get_text() for item in figure.axes[0].texts]
            if parameter == "thickness":
                assert any("筋 1.thickness 1.2 ±0.1 mm" in label for label in labels)
                assert any("STEP 筋肋长度 80 mm" in label for label in labels)
            elif parameter == "length":
                assert any("筋 1.length 80 ±0.1 mm" in label for label in labels)
                assert any("STEP 筋肋高度 6 mm" in label for label in labels)
            elif parameter == "height":
                assert any("筋 1.height 6 ±0.1 mm" in label for label in labels)
                assert any("STEP 筋肋长度 80 mm" in label for label in labels)
            else:
                value = 20 if parameter == "x" else (30 if axis == "x" else 10)
                assert any(f"{value} ±0.1 mm" in label for label in labels)
            figure.savefig(tmp_path / f"rib-{parameter}-projection.png")
        finally:
            plt.close(figure)
    single_pdf = create_drawing_pdf(single_project, single_step_path,
                                    file_record(single_step_path)["sha256"], 0.2, None, None)
    single_pdf_path = tmp_path / "single-rib-length.pdf"
    single_pdf_path.write_bytes(single_pdf)
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        text = subprocess.run([pdftotext, "-raw", str(single_pdf_path), "-"],
                              check=True, capture_output=True, text=True).stdout
        compact = "".join(text.split())
        assert "筋1.length80±0.1mm" in compact
        assert "STEP筋肋高度6mm" in compact
        assert "筋1.height6±0.1mm" in compact
        assert "STEP筋肋长度80mm" in compact
        assert "筋1.thickness1.2±0.1mm" in compact
        assert "筋1.x" in compact and "20±0.1mm" in compact
        assert f"筋1.y" in compact
        assert f"{30 if axis == 'x' else 10}±0.1mm" in compact
        assert compact.count("已唯一映射1个同版") == 5

    touching_parameters = dict(rib["parameters"])
    touching_parameters["y" if axis == "x" else "x"] += rib["parameters"]["thickness"]
    touching = {**rib, "feature_id": "rib-2", "name": "共面筋肋",
                "parameters": touching_parameters}
    touching_project = {**base, "features": [shell, rib, touching],
                        "drawing_annotations": [*base["drawing_annotations"],
                                                {**base["drawing_annotations"][0],
                                                 "annotation_id": "rib-2-length", "feature_id": "rib-2",
                                                 "source_reference": "共面筋肋长度"},
                                                {**base["drawing_annotations"][2],
                                                 "annotation_id": "rib-2-thickness", "feature_id": "rib-2",
                                                 "source_reference": "共面筋肋厚度"},
                                                {**base["drawing_annotations"][3],
                                                 "annotation_id": "rib-2-x", "feature_id": "rib-2",
                                                 "source_reference": "共面筋肋X定位"},
                                                {**base["drawing_annotations"][4],
                                                 "annotation_id": "rib-2-y", "feature_id": "rib-2",
                                                 "source_reference": "共面筋肋Y定位"}]}
    touching_dir = tmp_path / "touching-ribs"
    touching_dir.mkdir()
    touching_geometry = build_geometry(touching_project, touching_dir)
    assert touching_geometry["status"] == "success", touching_geometry["diagnostics"]
    touching_path = touching_dir / "model.step"
    touching_step = cq.importers.importStep(str(touching_path)).val()
    assert touching_step.isValid() and len(touching_step.Solids()) == 1
    touching_project = {**touching_project, "geometry": touching_geometry, "instances": [instance]}
    touching_projections, touching_statuses = _step_dimension_annotations(touching_project, touching_step)
    assert touching_projections == []
    assert touching_statuses == {
        "rib-length": "仅参数索引：筋肋长度对应的 STEP 平面侧壁不能唯一匹配",
        "rib-height": "仅参数索引：筋肋高度对应的 STEP 平面侧壁不能唯一匹配",
        "rib-thickness": "仅参数索引：筋肋厚度对应的 STEP 平面侧壁不能唯一匹配",
        "rib-x": "仅参数索引：筋肋X 坐标对应的 STEP 顶面边界不能唯一匹配",
        "rib-y": "仅参数索引：筋肋Y 坐标对应的 STEP 顶面边界不能唯一匹配",
        "rib-2-length": "仅参数索引：筋肋长度对应的 STEP 平面侧壁不能唯一匹配",
        "rib-2-thickness": "仅参数索引：筋肋厚度对应的 STEP 平面侧壁不能唯一匹配",
        "rib-2-x": "仅参数索引：筋肋X 坐标对应的 STEP 顶面边界不能唯一匹配",
        "rib-2-y": "仅参数索引：筋肋Y 坐标对应的 STEP 顶面边界不能唯一匹配",
    }
    touching_pdf = create_drawing_pdf(touching_project, touching_path,
                                      file_record(touching_path)["sha256"], 0.2, None, None)
    touching_pdf_path = tmp_path / "touching-ribs-source-only.pdf"
    touching_pdf_path.write_bytes(touching_pdf)
    if pdftotext:
        text = subprocess.run([pdftotext, "-raw", str(touching_pdf_path), "-"],
                              check=True, capture_output=True, text=True).stdout
        compact = "".join(text.split())
        assert "筋肋长度" in compact and "共面筋肋长度" in compact
        assert compact.count("仅参数索引") == 9


def test_opening_width_and_height_map_unique_step_walls_and_reject_shared_openings(tmp_path):
    import json
    import shutil
    import subprocess
    from pathlib import Path
    from app.cad import build_geometry

    source = json.loads((Path(__file__).parent / "fixtures" / "enclosure.json").read_text())
    shell, opening = source["features"][0], source["features"][9]
    shell["parameters"]["draft_angle"] = 1
    opening["parameters"].update(x=45, z=12, width=20, height=10)
    annotations = [
        {"annotation_id": "opening-width", "feature_id": "opening-1", "parameter": "width",
         "kind": "linear", "value": 0.1, "source_kind": "user_instruction", "source_reference": "开口宽度"},
        {"annotation_id": "opening-height", "feature_id": "opening-1", "parameter": "height",
         "kind": "linear", "value": 0.1, "source_kind": "user_instruction", "source_reference": "开口高度"},
        {"annotation_id": "opening-x", "feature_id": "opening-1", "parameter": "x",
         "kind": "linear", "value": 0.1, "source_kind": "user_instruction", "source_reference": "开口X定位"},
        {"annotation_id": "opening-z", "feature_id": "opening-1", "parameter": "z",
         "kind": "linear", "value": 0.1, "source_kind": "user_instruction", "source_reference": "开口Z定位"},
    ]
    instance = {"instance_id": "shell", "definition_id": "shell", "name": "下壳",
                "pose": {"translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}}
    for side in ("front", "back"):
        opening["parameters"]["side"] = side
        base = {**source, "features": [shell, opening], "current_version": 1,
                "created_at": "2026-10-26T00:00:00+00:00",
                "history": [{"at": "2026-10-26T00:00:00+00:00"}],
                "drawing_annotations": annotations}
        out = tmp_path / f"opening-{side}"
        out.mkdir()
        geometry = build_geometry(base, out)
        assert geometry["status"] == "success", geometry["diagnostics"]
        step_path = out / "model.step"
        step = cq.importers.importStep(str(step_path)).val()
        assert step.isValid() and len(step.Solids()) == 1
        project = {**base, "geometry": geometry, "instances": [instance]}
        projections, statuses = _step_dimension_annotations(project, step)
        assert statuses == {
            "opening-width": "已唯一映射 1 个同版 STEP 子形状",
            "opening-height": "已唯一映射 1 个同版 STEP 子形状",
            "opening-x": "已唯一映射 1 个同版 STEP 子形状",
            "opening-z": "已唯一映射 1 个同版 STEP 子形状",
        }
        assert len(projections) == 4
        for projection in projections:
            parameter = projection["annotation"]["parameter"]
            if parameter in ("width", "height"):
                assert projection["subshape_kind"] == f"opening-{parameter}"
                assert projection["model_size"] == pytest.approx((20, 10))
                faces = projection["shape"].Faces()
                assert len(faces) == 4
                assert all(face.geomType() == "PLANE" for face in faces)
                assert sorted(face.Area() for face in faces) == pytest.approx([20, 20, 40, 40])
            else:
                assert projection["subshape_kind"] == f"opening-{parameter}-position"
                assert projection["model_size"] == pytest.approx((150, 40))
                if parameter == "x":
                    assert projection["constraint_points"][0] == pytest.approx((0, 12))
                    assert projection["constraint_points"][1] == pytest.approx((45, 12))
                    assert math.dist(*projection["constraint_points"]) == pytest.approx(45)
                else:
                    assert projection["constraint_points"][0] == pytest.approx((55, 0))
                    assert projection["constraint_points"][1] == pytest.approx((55, 12))
                    assert math.dist(*projection["constraint_points"]) == pytest.approx(12)
            figure = _draw_step_dimension_page(projection, _font(), project,
                                               file_record(step_path)["sha256"])
            try:
                figure.canvas.draw()
                labels = [item.get_text() for item in figure.axes[0].texts]
                if parameter == "width":
                    assert any("连接器开孔.宽度 20 ±0.1 mm" in label for label in labels)
                    assert any("STEP 开口高度 10 mm" in label for label in labels)
                elif parameter == "height":
                    assert any("连接器开孔.高度 10 ±0.1 mm" in label for label in labels)
                    assert any("STEP 开口宽度 20 mm" in label for label in labels)
                else:
                    assert any(f"{45 if parameter == 'x' else 12} ±0.1 mm" in label for label in labels)
                figure.savefig(tmp_path / f"opening-{side}-{parameter}.png")
            finally:
                plt.close(figure)
        pdf_path = tmp_path / f"opening-{side}.pdf"
        pdf_path.write_bytes(create_drawing_pdf(project, step_path,
                                                file_record(step_path)["sha256"], 0.2, None, None))
        pdftotext = shutil.which("pdftotext")
        if pdftotext:
            text = subprocess.run([pdftotext, "-raw", str(pdf_path), "-"],
                                  check=True, capture_output=True, text=True).stdout
            compact = "".join(text.split())
            assert "连接器开孔.宽度20±0.1mm" in compact
            assert "连接器开孔.高度10±0.1mm" in compact
            assert "45±0.1mm" in compact and "12±0.1mm" in compact
            assert compact.count("已唯一映射1个同版") == 4

    opening["parameters"]["side"] = "front"
    touching = {**opening, "feature_id": "opening-2", "name": "相邻开口",
                "parameters": {**opening["parameters"], "x": 65}}
    touching_annotations = [*annotations,
                            {**annotations[0], "annotation_id": "opening-2-width",
                             "feature_id": "opening-2", "source_reference": "相邻开口宽度"},
                            {**annotations[1], "annotation_id": "opening-2-height",
                             "feature_id": "opening-2", "source_reference": "相邻开口高度"},
                            {**annotations[2], "annotation_id": "opening-2-x",
                             "feature_id": "opening-2", "source_reference": "相邻开口X定位"},
                            {**annotations[3], "annotation_id": "opening-2-z",
                             "feature_id": "opening-2", "source_reference": "相邻开口Z定位"}]
    touching_base = {**source, "features": [shell, opening, touching], "current_version": 1,
                     "created_at": "2026-10-26T00:00:00+00:00",
                     "history": [{"at": "2026-10-26T00:00:00+00:00"}],
                     "drawing_annotations": touching_annotations}
    touching_dir = tmp_path / "touching-openings"
    touching_dir.mkdir()
    touching_geometry = build_geometry(touching_base, touching_dir)
    assert touching_geometry["status"] == "success", touching_geometry["diagnostics"]
    touching_path = touching_dir / "model.step"
    touching_step = cq.importers.importStep(str(touching_path)).val()
    assert touching_step.isValid() and len(touching_step.Solids()) == 1
    touching_project = {**touching_base, "geometry": touching_geometry, "instances": [instance]}
    projections, statuses = _step_dimension_annotations(touching_project, touching_step)
    assert projections == []
    assert statuses == {
        "opening-width": "仅参数索引：开口宽度对应的 STEP 平面侧壁不能唯一匹配",
        "opening-height": "仅参数索引：开口高度对应的 STEP 平面侧壁不能唯一匹配",
        "opening-x": "仅参数索引：开口X 坐标对应的 STEP 边界不能唯一匹配",
        "opening-z": "仅参数索引：开口Z 坐标对应的 STEP 边界不能唯一匹配",
        "opening-2-width": "仅参数索引：开口宽度对应的 STEP 平面侧壁不能唯一匹配",
        "opening-2-height": "仅参数索引：开口高度对应的 STEP 平面侧壁不能唯一匹配",
        "opening-2-x": "仅参数索引：开口X 坐标对应的 STEP 边界不能唯一匹配",
        "opening-2-z": "仅参数索引：开口Z 坐标对应的 STEP 边界不能唯一匹配",
    }
    touching_pdf = tmp_path / "touching-openings-source-only.pdf"
    touching_pdf.write_bytes(create_drawing_pdf(touching_project, touching_path,
                                               file_record(touching_path)["sha256"], 0.2, None, None))
    if pdftotext:
        text = subprocess.run([pdftotext, "-raw", str(touching_pdf), "-"],
                              check=True, capture_output=True, text=True).stdout
        compact = "".join(text.split())
        assert "相邻开口宽度" in compact and "相邻开口高度" in compact
        assert "相邻开口X定位" in compact and "相邻开口Z定位" in compact
        assert compact.count("仅参数索引") == 8


def test_drawing_pdf_wraps_a_maximum_length_feature_name(tmp_path):
    import shutil
    import subprocess

    with TestClient(create_app(tmp_path)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
        feature_name = "长" * 100
        assert len(feature_name) == 100
        project["features"][0]["name"] = feature_name
        store = client.app.state.service.store
        step_path = store.artifact_dir(project["id"], 1) / "model.step"
        pdf = create_drawing_pdf(project, step_path, file_record(step_path)["sha256"], 0.2, None, None)
        pdftotext = shutil.which("pdftotext")
        if pdftotext:
            pdf_path = tmp_path / "long-feature-name.pdf"
            pdf_path.write_bytes(pdf)
            extracted = subprocess.run([pdftotext, "-raw", str(pdf_path), "-"],
                                       check=True, capture_output=True, text=True).stdout
            assert "".join(extracted.split()).count(feature_name) >= 2


def test_drawing_pdf_wraps_project_title_and_keeps_full_long_material_names(tmp_path):
    import shutil
    import subprocess

    with TestClient(create_app(tmp_path)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
        project_name, part_name = "项目" * 50, "零件" * 50
        assert len(project_name) == len(part_name) == 100
        project["name"] = project_name
        project["geometry"]["parts"][0]["name"] = part_name
        step_path = client.app.state.service.store.artifact_dir(project["id"], 1) / "model.step"
        pdf = create_drawing_pdf(project, step_path, file_record(step_path)["sha256"], 0.2, None, None)
        pdftotext = shutil.which("pdftotext")
        if pdftotext:
            pdf_path = tmp_path / "long-project-and-part-names.pdf"
            pdf_path.write_bytes(pdf)
            first_page = subprocess.run([pdftotext, "-raw", "-f", "1", "-l", "1", str(pdf_path), "-"],
                                        check=True, capture_output=True, text=True).stdout
            whole_pdf = subprocess.run([pdftotext, "-raw", str(pdf_path), "-"],
                                       check=True, capture_output=True, text=True).stdout
            assert project_name in "".join(first_page.split())
            assert f"{part_name[:15]}…" in "".join(first_page.split())
            assert part_name in "".join(whole_pdf.split())


def test_linear_overall_dimension_uses_a_unique_step_solid_and_adds_a_projection_page(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
        shell = next(item for item in project["features"] if item["type"] == "shell")
        annotation = {
            "annotation_id": "shell-length-tolerance", "feature_id": shell["feature_id"],
            "parameter": "length", "kind": "linear", "value": 0.2,
            "symbol": None, "datum_ids": [], "source_kind": "user_instruction",
            "source_reference": "用户明确指定 ±0.2 mm",
        }
        project = client.post(f"/api/v1/projects/{project['id']}/drawing-annotations", json={
            "expected_version": 1, "annotation": annotation,
        }).json()
        store = client.app.state.service.store
        step_path = store.artifact_dir(project["id"], 2) / "model.step"
        step_shape = cq.importers.importStep(str(step_path)).val()
        projections, projection_status = _step_dimension_annotations(project, step_shape)
        assert len(projections) == 1
        assert projections[0]["axis"] == 0
        assert projections[0]["part"]["part_id"] == "shell"
        assert projection_status[annotation["annotation_id"]] == "已唯一映射 1 个同版 STEP 子形状"

        response = client.get(f"/api/v1/projects/{project['id']}/export/pdf?version=2")
        assert response.status_code == 200, response.text
        dimensions, datums = _drawing_schedules(project)
        annotation_rows = _drawing_annotation_rows(project, projection_status)
        expected_pages = (1 + len(_feature_detail_pages(project)) + len(projections)
                          + max(1, (len(dimensions) + 35) // 36) + max(1, (len(datums) + 35) // 36)
                          + len(_drawing_schedule_pages(annotation_rows, [0.28, 0.12, 0.16, 0.27, 0.17])))
        assert len(re.findall(rb"/Type\s*/Page\b", response.content)) == expected_pages


def test_duplicate_step_solids_refuse_to_select_an_annotation_target():
    solid = cq.Solid.makeBox(100, 80, 30)
    shape = cq.Compound.makeCompound([solid, solid.copy()])
    part = {
        "part_id": "stock-instance", "feature_ids": ["stock"], "name": "CNC 毛坯",
        "kind": "manufactured", "bbox": {"min": [0, 0, 0], "max": [100, 80, 30]},
        "volume_mm3": solid.Volume(), "solid_count": 1,
    }
    project = {
        "features": [{"feature_id": "stock", "name": "毛坯", "type": "stock",
                      "target_definition_id": None, "parameters": {"length": 100.0}}],
        "instances": [], "geometry": {"parts": [part, {**part, "part_id": "stock-copy"}]},
        "drawing_annotations": [{
            "annotation_id": "stock-length", "feature_id": "stock", "parameter": "length",
            "kind": "linear", "value": 0.2,
        }],
    }
    projections, statuses = _step_dimension_annotations(project, shape)
    assert projections == []
    assert statuses["stock-length"] == "仅参数索引：STEP 子形状匹配不唯一"


def test_rotated_stock_overall_dimensions_use_local_step_spans(tmp_path):
    from app.cad import _pose_location

    source = cq.Solid.makeBox(40, 25, 10)
    q = math.sin(math.pi / 12) / math.sqrt(2)
    pose = {"translation_mm": [100, 200, 50],
            "rotation_xyzw": [q, q, 0, math.cos(math.pi / 12)]}
    placed = source.moved(_pose_location(pose))
    step_path = tmp_path / "rotated-stock.step"
    cq.exporters.export(placed, str(step_path))
    step_shape = cq.importers.importStep(str(step_path)).val()
    box = placed.BoundingBox()
    project = {
        "current_version": 3,
        "features": [{"feature_id": "stock", "name": "毛坯", "type": "stock",
                      "parameters": {"length": 40, "width": 25, "height": 10}}],
        "instances": [{"instance_id": "stock-instance", "definition_id": "stock-definition",
                       "pose": pose}],
        "geometry": {"parts": [{"part_id": "stock-instance", "feature_ids": ["stock"],
            "name": "旋转毛坯", "kind": "manufactured",
            "bbox": {"min": [box.xmin, box.ymin, box.zmin],
                     "max": [box.xmax, box.ymax, box.zmax]},
            "volume_mm3": placed.Volume(), "solid_count": 1}]},
        "drawing_annotations": [{"annotation_id": f"stock-{parameter}", "feature_id": "stock",
            "parameter": parameter, "kind": "linear", "value": 0.2,
            "source_kind": "user_instruction", "source_reference": "毛坯外形"}
            for parameter in ("length", "width", "height")],
    }

    projections, statuses = _step_dimension_annotations(project, step_shape)

    assert len(projections) == 3, statuses
    assert [item["axis"] for item in projections] == [0, 1, 2]
    assert all(item["model_size"] == pytest.approx(expected) for item, expected in zip(
        projections, ((40, 25), (40, 25), (40, 10))))
    assert all(item["view_name"].startswith("零件局部坐标 / ") for item in projections)
    assert set(statuses.values()) == {"已唯一映射 1 个同版 STEP 子形状"}
    for projection in projections:
        fig = _draw_step_dimension_page(projection, _font(), project, "a" * 64)
        try:
            parameter = projection["annotation"]["parameter"]
            value = projection["feature"]["parameters"][parameter]
            assert f"毛坯.{parameter} {value:g} ±0.2 mm" in [item.get_text() for item in fig.axes[0].texts]
            fig.savefig(tmp_path / f"{parameter}.png")
        finally:
            plt.close(fig)

    square = cq.Solid.makeBox(40, 40, 10).moved(_pose_location(pose))
    square_path = tmp_path / "rotated-square-stock.step"
    cq.exporters.export(square, str(square_path))
    square_step = cq.importers.importStep(str(square_path)).val()
    box = square.BoundingBox()
    project["features"][0]["parameters"]["width"] = 40
    project["geometry"]["parts"][0].update({
        "bbox": {"min": [box.xmin, box.ymin, box.zmin],
                 "max": [box.xmax, box.ymax, box.zmax]},
        "volume_mm3": square.Volume(),
    })
    projections, statuses = _step_dimension_annotations(project, square_step)
    assert [item["annotation"]["annotation_id"] for item in projections] == ["stock-height"]
    assert statuses == {
        "stock-length": "仅参数索引：参数值与 STEP 外形尺寸不唯一匹配",
        "stock-width": "仅参数索引：参数值与 STEP 外形尺寸不唯一匹配",
        "stock-height": "已唯一映射 1 个同版 STEP 子形状",
    }


def test_imported_sheet_blank_dimensions_map_unique_local_step_axes(tmp_path):
    import shutil
    import subprocess
    from app.cad import _instance_shape

    source = cq.Solid.makeBox(100, 60, 2)
    q = math.sin(math.pi / 12) / math.sqrt(2)
    instance = {"instance_id": "sheet-instance", "definition_id": "sheet-definition",
                "name": "显式平板", "pose": {
                    "translation_mm": [100, 200, 50],
                    "rotation_xyzw": [q, q, 0, math.cos(math.pi / 12)]}}
    placed = _instance_shape(source.copy(), instance)
    step_path = tmp_path / "imported-sheet-blank.step"
    cq.exporters.export(placed, str(step_path))
    step = cq.importers.importStep(str(step_path)).val()
    solid = step.Solids()[0]
    box = placed.BoundingBox()
    params = {"length": 100, "width": 60, "thickness": 2}
    feature = {"feature_id": "sheet-blank", "name": "显式平板", "type": "sheet_blank",
               "target_definition_id": "sheet-definition", "parameters": params}
    part = {"part_id": "sheet-instance", "feature_ids": ["sheet-blank"],
            "name": "显式平板", "kind": "manufactured",
            "bbox": {"min": [box.xmin, box.ymin, box.zmin],
                     "max": [box.xmax, box.ymax, box.zmax]},
            "local_bbox": {"min": [0, 0, 0], "max": [100, 60, 2]},
            "volume_mm3": solid.Volume(), "solid_count": 1}
    annotations = [{"annotation_id": f"sheet-blank-{parameter}", "feature_id": "sheet-blank",
                    "parameter": parameter, "kind": "linear", "value": 0.1,
                    "source_kind": "user_instruction", "source_reference": "平板尺寸"}
                   for parameter in ("length", "width", "thickness")]
    project = {"id": "sheet-blank-axis-test", "name": "导入件显式平板",
               "created_at": "2026-10-27T00:00:00+00:00", "current_version": 2,
               "history": [{"at": "2026-10-27T00:00:00+00:00"}],
               "features": [feature], "instances": [instance],
               "part_definitions": [{"definition_id": "sheet-definition", "name": "原始钣金件",
                                     "source_part_id": "imported-sheet", "source_has_geometry": True,
                                     "kind": "manufactured", "manufacturing": {"process": "sheet_metal"}}],
               "geometry": {"parts": [part]}, "drawing_annotations": annotations}
    bounds = {"min": [box.xmin, box.ymin, box.zmin], "max": [box.xmax, box.ymax, box.zmax]}
    project["geometry"].update({"bounding_box": bounds,
                                "exact": {"valid": True, "solid_count": 1,
                                          "volume_mm3": solid.Volume()}})

    projections, statuses = _step_dimension_annotations(project, step)

    assert [item["axis"] for item in projections] == [0, 1, 2]
    assert [item["model_size"] for item in projections] == [
        pytest.approx((100, 60)), pytest.approx((100, 60)), pytest.approx((100, 2))]
    assert all(item["view_name"].startswith("零件局部坐标 / ") for item in projections)
    assert set(statuses.values()) == {"已唯一映射 1 个同版 STEP 子形状"}
    pdf_path = tmp_path / "imported-sheet-blank.pdf"
    pdf_path.write_bytes(create_drawing_pdf(project, step_path, file_record(step_path)["sha256"],
                                            0.2, None, None))
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        text = subprocess.run([pdftotext, "-raw", str(pdf_path), "-"],
                              check=True, capture_output=True, text=True).stdout
        compact = "".join(text.split())
        assert "sheet-blank.length" in compact
        assert "sheet-blank.width" in compact
        assert "sheet-blank.thickness" in compact
        assert compact.count("已唯一映射1个同版") == 3

    ambiguous_source = cq.Solid.makeBox(60, 20, 20)
    ambiguous_placed = _instance_shape(ambiguous_source.copy(), instance)
    ambiguous_step_path = tmp_path / "ambiguous-sheet-blank.step"
    cq.exporters.export(ambiguous_placed, str(ambiguous_step_path))
    ambiguous_step = cq.importers.importStep(str(ambiguous_step_path)).val()
    ambiguous_solid = ambiguous_step.Solids()[0]
    ambiguous_box = ambiguous_placed.BoundingBox()
    ambiguous_params = {"length": 60, "width": 20, "thickness": 20}
    ambiguous_feature = {**feature, "parameters": ambiguous_params}
    ambiguous_part = {**part,
                      "bbox": {"min": [ambiguous_box.xmin, ambiguous_box.ymin, ambiguous_box.zmin],
                               "max": [ambiguous_box.xmax, ambiguous_box.ymax, ambiguous_box.zmax]},
                      "local_bbox": {"min": [0, 0, 0], "max": [60, 20, 20]},
                      "volume_mm3": ambiguous_solid.Volume()}
    ambiguous_project = {**project, "features": [ambiguous_feature],
                         "geometry": {**project["geometry"], "parts": [ambiguous_part],
                                      "exact": {"valid": True, "solid_count": 1,
                                                "volume_mm3": ambiguous_solid.Volume()},
                                      "bounding_box": {"min": [ambiguous_box.xmin,
                                                                 ambiguous_box.ymin, ambiguous_box.zmin],
                                                       "max": [ambiguous_box.xmax,
                                                                 ambiguous_box.ymax, ambiguous_box.zmax]}}}
    ambiguous_projections, ambiguous_statuses = _step_dimension_annotations(ambiguous_project, ambiguous_step)
    assert [item["annotation"]["annotation_id"] for item in ambiguous_projections] == ["sheet-blank-length"]
    assert ambiguous_statuses == {
        "sheet-blank-length": "已唯一映射 1 个同版 STEP 子形状",
        "sheet-blank-width": "仅参数索引：参数值与 STEP 外形尺寸不唯一匹配",
        "sheet-blank-thickness": "仅参数索引：参数值与 STEP 外形尺寸不唯一匹配",
    }
    ambiguous_pdf_path = tmp_path / "ambiguous-sheet-blank-source-only.pdf"
    ambiguous_pdf_path.write_bytes(create_drawing_pdf(
        ambiguous_project, ambiguous_step_path, file_record(ambiguous_step_path)["sha256"], 0.2, None, None))
    if pdftotext:
        text = subprocess.run([pdftotext, "-raw", str(ambiguous_pdf_path), "-"],
                              check=True, capture_output=True, text=True).stdout
        compact = "".join(text.split())
        assert "STEP外形尺寸不唯一匹配" in compact
        assert compact.count("已唯一映射1个同版") == 1


def test_root_sheet_blank_dimensions_map_unique_step_axes(tmp_path):
    import shutil
    import subprocess
    from app.cad import _instance_shape

    source = cq.Solid.makeBox(100, 60, 2)
    q = math.sin(math.pi / 12) / math.sqrt(2)
    instance = {"instance_id": "root-sheet-instance", "definition_id": "root-sheet-definition",
                "name": "空白钣金", "pose": {
                    "translation_mm": [80, 120, 40],
                    "rotation_xyzw": [q, q, 0, math.cos(math.pi / 12)]}}
    placed = _instance_shape(source.copy(), instance)
    step_path = tmp_path / "root-sheet-blank.step"
    cq.exporters.export(placed, str(step_path))
    step = cq.importers.importStep(str(step_path)).val()
    solid = step.Solids()[0]
    box = placed.BoundingBox()
    parameters = {"length": 100, "width": 60, "thickness": 2}
    feature = {"feature_id": "root-sheet-blank", "name": "空白钣金", "type": "sheet_blank",
               "parameters": parameters}
    part = {"part_id": "root-sheet-instance", "feature_ids": ["root-sheet-blank"],
            "name": "空白钣金", "kind": "manufactured",
            "bbox": {"min": [box.xmin, box.ymin, box.zmin],
                     "max": [box.xmax, box.ymax, box.zmax]},
            "local_bbox": {"min": [0, 0, 0], "max": [100, 60, 2]},
            "volume_mm3": solid.Volume(), "solid_count": 1}
    annotations = [{"annotation_id": f"root-sheet-{parameter}",
                    "feature_id": "root-sheet-blank", "parameter": parameter,
                    "kind": "linear", "value": 0.1,
                    "source_kind": "user_instruction", "source_reference": "平板尺寸"}
                   for parameter in ("length", "width", "thickness")]
    project = {"id": "root-sheet-blank-test", "name": "空白钣金尺寸",
               "created_at": "2026-10-27T00:00:00+00:00", "current_version": 2,
               "history": [{"at": "2026-10-27T00:00:00+00:00"}],
               "spec": {"process": "sheet_metal"}, "features": [feature], "instances": [instance],
               "part_definitions": [{"definition_id": "root-sheet-definition", "name": "空白钣金"}],
               "geometry": {"parts": [part]}, "drawing_annotations": annotations}
    project["geometry"].update({"bounding_box": {"min": [box.xmin, box.ymin, box.zmin],
                                                 "max": [box.xmax, box.ymax, box.zmax]},
                                "exact": {"valid": True, "solid_count": 1,
                                          "volume_mm3": solid.Volume()}})

    projections, statuses = _step_dimension_annotations(project, step)

    assert [item["axis"] for item in projections] == [0, 1, 2]
    assert [item["model_size"] for item in projections] == [
        pytest.approx((100, 60)), pytest.approx((100, 60)), pytest.approx((100, 2))]
    assert all(item["view_name"].startswith("零件局部坐标 / ") for item in projections)
    assert set(statuses.values()) == {"已唯一映射 1 个同版 STEP 子形状"}
    pdf_path = tmp_path / "root-sheet-blank.pdf"
    pdf_path.write_bytes(create_drawing_pdf(project, step_path, file_record(step_path)["sha256"],
                                            0.2, None, None))
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        text = subprocess.run([pdftotext, "-raw", str(pdf_path), "-"],
                              check=True, capture_output=True, text=True).stdout
        compact = "".join(text.split())
        assert all(f"root-sheet-blank.{parameter}" in compact
                   for parameter in ("length", "width", "thickness"))
        assert compact.count("已唯一映射1个同版") == 3


def test_sheet_cutout_positions_map_unique_hole_and_slot_walls(tmp_path):
    import shutil
    import subprocess
    from app.cad import _instance_shape, _rounded_wire

    thickness = 2
    blank = cq.Solid.makeBox(100, 60, thickness)
    hole_parameters = {"shape": "hole", "x": 20, "y": 15, "length": 8,
                       "width": 8, "corner_radius": 0, "min_edge_distance": 3}
    slot_parameters = {"shape": "slot", "x": 50, "y": 30, "length": 24,
                       "width": 10, "corner_radius": 2, "min_edge_distance": 3}
    hole = cq.Solid.makeCylinder(4, thickness + 0.02, cq.Vector(20, 15, -0.01))
    slot_wire = _rounded_wire(24, 10, 2, -0.01, 50, 30)
    slot = cq.Solid.extrudeLinear(slot_wire, [], cq.Vector(0, 0, thickness + 0.02))
    source = blank.cut(hole).cut(slot).clean()
    q = math.sin(math.pi / 12) / math.sqrt(2)
    instance = {"instance_id": "sheet-instance", "definition_id": "sheet-definition",
                "name": "钣金件", "pose": {
                    "translation_mm": [100, 200, 50],
                    "rotation_xyzw": [q, q, 0, math.cos(math.pi / 12)]}}
    placed = _instance_shape(source.copy(), instance)
    step_path = tmp_path / "sheet-cutout.step"
    cq.exporters.export(placed, str(step_path))
    step = cq.importers.importStep(str(step_path)).val()
    solid = step.Solids()[0]
    box = placed.BoundingBox()
    blank_feature = {"feature_id": "sheet-blank", "name": "显式平板", "type": "sheet_blank",
                     "target_definition_id": "sheet-definition",
                     "parameters": {"length": 100, "width": 60, "thickness": thickness}}
    features = [blank_feature,
                {"feature_id": "sheet-hole", "name": "安装孔", "type": "sheet_cutout",
                 "target_definition_id": "sheet-definition", "parameters": hole_parameters},
                {"feature_id": "sheet-slot", "name": "圆角槽", "type": "sheet_cutout",
                 "target_definition_id": "sheet-definition", "parameters": slot_parameters}]
    part = {"part_id": "sheet-instance", "feature_ids": [item["feature_id"] for item in features],
            "name": "钣金件", "kind": "manufactured",
            "bbox": {"min": [box.xmin, box.ymin, box.zmin],
                     "max": [box.xmax, box.ymax, box.zmax]},
            "local_bbox": {"min": [0, 0, 0], "max": [100, 60, thickness]},
            "volume_mm3": solid.Volume(), "solid_count": 1}
    annotation_targets = [(feature_id, parameter)
                          for feature_id in ("sheet-hole", "sheet-slot") for parameter in ("x", "y")]
    annotation_targets.extend((("sheet-hole", "length"), ("sheet-slot", "length"),
                               ("sheet-slot", "width"), ("sheet-slot", "corner_radius")))
    annotations = [{"annotation_id": f"{feature_id}-{parameter}", "feature_id": feature_id,
                    "parameter": parameter, "kind": "linear", "value": 0.1,
                    "source_kind": "user_instruction", "source_reference": "钣金孔槽尺寸"}
                   for feature_id, parameter in annotation_targets]
    project = {"id": "sheet-cutout-position-test", "name": "钣金孔槽位置",
               "created_at": "2026-10-27T00:00:00+00:00", "current_version": 2,
               "history": [{"at": "2026-10-27T00:00:00+00:00"}], "features": features,
               "instances": [instance],
               "part_definitions": [{"definition_id": "sheet-definition", "name": "钣金件",
                                     "source_part_id": "imported-sheet", "source_has_geometry": True,
                                     "kind": "manufactured", "manufacturing": {"process": "sheet_metal"}}],
               "geometry": {"parts": [part]}, "drawing_annotations": annotations}
    project["geometry"].update({"bounding_box": {"min": [box.xmin, box.ymin, box.zmin],
                                                 "max": [box.xmax, box.ymax, box.zmax]},
                                "exact": {"valid": True, "solid_count": 1,
                                          "volume_mm3": solid.Volume()}})

    projections, statuses = _step_dimension_annotations(project, step)
    assert [item["annotation"]["annotation_id"] for item in projections] == [
        "sheet-hole-x", "sheet-hole-y", "sheet-slot-x", "sheet-slot-y",
        "sheet-hole-length", "sheet-slot-length", "sheet-slot-width", "sheet-slot-corner_radius"]
    assert set(statuses.values()) == {"已唯一映射 1 个同版 STEP 子形状"}
    assert all(item["view_name"].startswith("零件局部坐标 / ") for item in projections)
    assert projections[2]["constraint_points"] == ((0, 35), (50, 35))
    assert projections[3]["constraint_points"] == ((62, 0), (62, 30))
    assert projections[4]["constraint_points"] == ((16, 15), (24, 15))
    assert projections[5]["constraint_points"] == ((50, 35), (74, 35))
    assert projections[6]["constraint_points"] == ((62, 30), (62, 40))
    assert projections[7]["radius_geometry"][2] == pytest.approx(2)
    pdf_path = tmp_path / "sheet-cutout.pdf"
    pdf_path.write_bytes(create_drawing_pdf(project, step_path, file_record(step_path)["sha256"],
                                            0.2, None, None))
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        text = subprocess.run([pdftotext, "-raw", str(pdf_path), "-"],
                              check=True, capture_output=True, text=True).stdout
        compact = "".join(text.split())
        assert all(f"sheet-{shape}.{axis}" in compact
                   for shape in ("hole", "slot") for axis in ("x", "y"))
        assert "安装孔.length" in compact and "Ø8±0.1mm" in compact
        assert "sheet-slot.length" in compact and "sheet-slot.width" in compact
        assert "R2±0.1mm" in compact
        assert compact.count("已唯一映射1个同版") == 8

    first = cq.Solid.makeBox(12, 8, thickness, cq.Vector(20, 20, 0))
    second = cq.Solid.makeBox(12, 8, thickness, cq.Vector(32, 20, 0))
    touching_source = blank.cut(first).cut(second).clean()
    touching_placed = _instance_shape(touching_source.copy(), instance)
    touching_step_path = tmp_path / "touching-sheet-cutouts.step"
    cq.exporters.export(touching_placed, str(touching_step_path))
    touching_step = cq.importers.importStep(str(touching_step_path)).val()
    touching_solid = touching_step.Solids()[0]
    touching_box = touching_placed.BoundingBox()
    touching_features = [blank_feature,
                         {"feature_id": "slot-a", "name": "相邻槽A", "type": "sheet_cutout",
                          "target_definition_id": "sheet-definition",
                          "parameters": {"shape": "slot", "x": 20, "y": 20, "length": 12,
                                         "width": 8, "corner_radius": 0, "min_edge_distance": 2}},
                         {"feature_id": "slot-b", "name": "相邻槽B", "type": "sheet_cutout",
                          "target_definition_id": "sheet-definition",
                          "parameters": {"shape": "slot", "x": 32, "y": 20, "length": 12,
                                         "width": 8, "corner_radius": 0, "min_edge_distance": 2}}]
    touching_part = {**part, "feature_ids": [item["feature_id"] for item in touching_features],
                     "bbox": {"min": [touching_box.xmin, touching_box.ymin, touching_box.zmin],
                              "max": [touching_box.xmax, touching_box.ymax, touching_box.zmax]},
                     "local_bbox": {"min": [0, 0, 0], "max": [100, 60, thickness]},
                     "volume_mm3": touching_solid.Volume()}
    touching_annotations = [{"annotation_id": f"{feature_id}-{parameter}", "feature_id": feature_id,
                             "parameter": parameter, "kind": "linear", "value": 0.1,
                             "source_kind": "user_instruction", "source_reference": "相邻槽尺寸"}
                            for feature_id in ("slot-a", "slot-b")
                            for parameter in ("x", "y", "length", "width", "corner_radius")]
    touching_project = {**project, "features": touching_features,
                        "drawing_annotations": touching_annotations,
                        "geometry": {"parts": [touching_part],
                                     "bounding_box": {"min": [touching_box.xmin, touching_box.ymin,
                                                                 touching_box.zmin],
                                                      "max": [touching_box.xmax, touching_box.ymax,
                                                                 touching_box.zmax]},
                                     "exact": {"valid": True, "solid_count": 1,
                                               "volume_mm3": touching_solid.Volume()}}}
    touching_projections, touching_statuses = _step_dimension_annotations(touching_project, touching_step)
    assert touching_projections == []
    assert len(touching_statuses) == 10
    assert set(touching_statuses.values()) == {
        "仅参数索引：钣金孔/槽边界不能唯一匹配 STEP 圆柱/平面壁"}
    touching_pdf_path = tmp_path / "touching-sheet-cutouts-source-only.pdf"
    touching_pdf_path.write_bytes(create_drawing_pdf(
        touching_project, touching_step_path, file_record(touching_step_path)["sha256"],
        0.2, None, None))
    if pdftotext:
        text = subprocess.run([pdftotext, "-raw", str(touching_pdf_path), "-"],
                              check=True, capture_output=True, text=True).stdout
        compact = "".join(text.split())
        assert "STEP圆柱/平面壁" in compact
        assert compact.count("slot-a.x") == 1
        assert compact.count("slot-b.y") == 1
        assert "已唯一映射" not in compact


def test_square_sheet_slot_maps_planar_dimensions_but_not_zero_radius(tmp_path):
    import shutil
    import subprocess

    thickness = 2
    blank = cq.Solid.makeBox(100, 60, thickness)
    parameters = {"shape": "slot", "x": 12, "y": 18, "length": 20,
                  "width": 8, "corner_radius": 0, "min_edge_distance": 2}
    cutter = cq.Solid.makeBox(parameters["length"], parameters["width"], thickness + 0.02,
                              cq.Vector(parameters["x"], parameters["y"], -0.01))
    source = blank.cut(cutter).clean()
    step_path = tmp_path / "square-sheet-slot.step"
    cq.exporters.export(source, str(step_path))
    step = cq.importers.importStep(str(step_path)).val()
    solid = step.Solids()[0]
    assert solid.isValid()

    feature = {"feature_id": "square-slot", "name": "方槽", "type": "sheet_cutout",
               "target_definition_id": "sheet-definition", "parameters": parameters}
    blank_feature = {"feature_id": "sheet-blank", "name": "平板", "type": "sheet_blank",
                     "target_definition_id": "sheet-definition",
                     "parameters": {"length": 100, "width": 60, "thickness": thickness}}
    instance = {"instance_id": "sheet-instance", "definition_id": "sheet-definition",
                "name": "钣金件", "pose": {"translation_mm": [0, 0, 0],
                                                  "rotation_xyzw": [0, 0, 0, 1]}}
    box = solid.BoundingBox()
    part = {"part_id": "sheet-instance", "feature_ids": ["sheet-blank", "square-slot"],
            "name": "钣金件", "kind": "manufactured",
            "bbox": {"min": [box.xmin, box.ymin, box.zmin],
                     "max": [box.xmax, box.ymax, box.zmax]},
            "local_bbox": {"min": [0, 0, 0], "max": [100, 60, thickness]},
            "volume_mm3": solid.Volume(), "solid_count": 1}
    annotations = [{"annotation_id": f"square-slot-{parameter}", "feature_id": "square-slot",
                    "parameter": parameter, "kind": "linear", "value": 0.1,
                    "source_kind": "user_instruction", "source_reference": "矩形槽尺寸"}
                   for parameter in ("x", "y", "length", "width", "corner_radius")]
    project = {"id": "square-sheet-slot", "name": "方槽工程图", "current_version": 1,
               "history": [{"at": "2026-10-27T00:00:00+00:00"}],
               "features": [blank_feature, feature], "instances": [instance],
               "part_definitions": [{"definition_id": "sheet-definition", "name": "钣金件",
                                     "source_part_id": "sheet-source", "source_has_geometry": True,
                                     "kind": "manufactured",
                                     "manufacturing": {"process": "sheet_metal"}}],
               "geometry": {"parts": [part], "bounding_box": {
                   "min": [box.xmin, box.ymin, box.zmin], "max": [box.xmax, box.ymax, box.zmax]},
                   "exact": {"valid": True, "solid_count": 1, "volume_mm3": solid.Volume()}},
               "drawing_annotations": annotations}

    projections, statuses = _step_dimension_annotations(project, step)
    assert [item["annotation"]["parameter"] for item in projections] == ["x", "y", "length", "width"]
    assert [item["parameter"] for item in annotations
            if statuses[item["annotation_id"]] == "已唯一映射 1 个同版 STEP 子形状"] == [
                "x", "y", "length", "width"]
    assert [item["subshape_kind"] for item in projections] == [
        "sheet-cutout-x-position", "sheet-cutout-y-position", "sheet-cutout-length", "sheet-cutout-width"]
    assert projections[0]["constraint_points"] == ((0, 22), (12, 22))
    assert projections[1]["constraint_points"] == ((22, 0), (22, 18))
    assert projections[2]["constraint_points"] == ((12, 22), (32, 22))
    assert projections[3]["constraint_points"] == ((22, 18), (22, 26))
    assert all(face.geomType() == "PLANE" for face in projections[2]["shape"].Faces())
    assert statuses["square-slot-corner_radius"] == (
        "仅参数索引：钣金槽圆角不能唯一匹配 STEP 圆柱侧壁")

    pdf_path = tmp_path / "square-sheet-slot.pdf"
    pdf_path.write_bytes(create_drawing_pdf(
        project, step_path, file_record(step_path)["sha256"], 0.2, None, None))
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        text = subprocess.run([pdftotext, "-raw", str(pdf_path), "-"],
                              check=True, capture_output=True, text=True).stdout
        compact = "".join(text.split())
        assert all(f"square-slot.{parameter}" in compact
                   for parameter in ("x", "y", "length", "width", "corner_radius"))
        assert "方槽.length" in compact and "方槽.width" in compact
        assert "20±0.1mm" in compact and "8±0.1mm" in compact
        assert "R0±0.1mm" not in compact
        assert "仅参数索引：钣金槽圆角不能唯一匹配STEP圆柱侧壁" in compact
        assert compact.count("已唯一映射1个同版") == 4


def test_cnc_rounded_pocket_dimensions_map_to_unique_step_faces(tmp_path):
    import shutil
    import subprocess
    from app.cad import _rounded_wire

    stock = cq.Solid.makeBox(50, 40, 20, cq.Vector(10, 20, 30))
    cutter = cq.Solid.extrudeLinear(_rounded_wire(8, 8, 2, 47, 11, 22), [], cq.Vector(0, 0, 3.001))
    step_path = tmp_path / "pocket.step"
    cq.exporters.export(stock.cut(cutter).clean(), str(step_path))
    step_shape = cq.importers.importStep(str(step_path)).val()
    source_step_shape = step_shape.copy()
    solid = step_shape.Solids()[0]
    part = {
        "part_id": "cnc-1", "feature_ids": ["pocket"], "name": "CNC 件",
        "kind": "manufactured", "bbox": {
            "min": [10, 20, 30], "max": [60, 60, 50],
        }, "local_bbox": {"min": [10, 20, 30], "max": [60, 60, 50]},
        "volume_mm3": solid.Volume(), "solid_count": 1,
    }
    pocket = {
        "feature_id": "pocket", "name": "顶面腔槽", "type": "pocket",
        "target_definition_id": "cnc-definition",
        "parameters": {"x": 1, "y": 2, "length": 8, "width": 8,
                       "depth": 3, "corner_radius": 2},
    }
    annotations = [{
        "annotation_id": f"pocket-{parameter}", "feature_id": "pocket",
        "parameter": parameter, "kind": "linear", "value": 0.1,
        "source_kind": "user_instruction", "source_reference": "测试尺寸",
    } for parameter in ("length", "width", "corner_radius", "x", "y")]
    project = {
        "id": "pocket-position-test", "name": "腔槽定位测试",
        "created_at": "2026-10-27T00:00:00+00:00",
        "current_version": 2, "features": [pocket],
        "history": [{"at": "2026-10-27T00:00:00+00:00"}],
        "instances": [{"instance_id": "assembly-root", "definition_id": "assembly-root", "name": "装配根件", "pose": {
            "translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}},
            {"instance_id": "cnc-1", "definition_id": "cnc-definition", "name": "CNC 件",
             "parent_instance_id": "assembly-root", "pose": {"translation_mm": [0, 0, 0],
             "rotation_xyzw": [0, 0, 0, 1]}}],
        "part_definitions": [{"definition_id": "cnc-definition", "name": "CNC 件",
            "manufacturing": {"process": "cnc"}}],
        "geometry": {"parts": [part]}, "drawing_annotations": annotations,
    }
    box = step_shape.BoundingBox()
    project["geometry"].update({
        "bounding_box": {"min": [box.xmin, box.ymin, box.zmin],
                         "max": [box.xmax, box.ymax, box.zmax]},
        "exact": {"valid": True, "solid_count": 1, "volume_mm3": solid.Volume()},
    })

    projections, statuses = _step_dimension_annotations(project, step_shape)

    assert [item["axis"] for item in projections] == [0, 1, 0, 0, 0]
    assert [item["subshape_kind"] for item in projections] == [
        "pocket-bottom", "pocket-bottom", "pocket-corner-radius",
        "pocket-x-position", "pocket-y-position"]
    assert all(item["shape"].geomType() == "PLANE" for item in projections[:2])
    assert all(item["model_size"] == (8, 8) for item in projections[:2])
    assert projections[2]["radius_geometry"][2] == pytest.approx(2)
    assert projections[3]["model_size"] == pytest.approx((50, 40))
    assert projections[3]["constraint_points"][0] == pytest.approx((10, 22))
    assert projections[3]["constraint_points"][1] == pytest.approx((11, 22))
    assert projections[4]["constraint_points"][0] == pytest.approx((11, 20))
    assert projections[4]["constraint_points"][1] == pytest.approx((11, 22))
    expected_status = "已唯一映射 1 个同版 STEP 子形状"
    assert statuses == {"pocket-length": expected_status,
                        "pocket-width": expected_status,
                        "pocket-corner_radius": expected_status,
                        "pocket-x": expected_status,
                        "pocket-y": expected_status}
    fig = _draw_step_dimension_page(projections[0], _font(), project, "a" * 64)
    try:
        pdf_path = tmp_path / "pocket-projection.pdf"
        fig.savefig(pdf_path)
        assert pdf_path.read_bytes().startswith(b"%PDF-")
    finally:
        plt.close(fig)
    for projection in projections[3:]:
        fig = _draw_step_dimension_page(projection, _font(), project, "a" * 64)
        try:
            fig.canvas.draw()
            assert any("1 ±0.1 mm" in item.get_text() for item in fig.axes[0].texts) \
                if projection["annotation"]["parameter"] == "x" else \
                any("2 ±0.1 mm" in item.get_text() for item in fig.axes[0].texts)
            fig.savefig(tmp_path / f"pocket-{projection['annotation']['parameter']}-position.png")
        finally:
            plt.close(fig)
    pdf_path = tmp_path / "pocket-position.pdf"
    pdf_path.write_bytes(create_drawing_pdf(
        project, step_path, file_record(step_path)["sha256"], 0.2, None, None))
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        text = subprocess.run([pdftotext, "-raw", str(pdf_path), "-"],
                              check=True, capture_output=True, text=True).stdout
        compact = "".join(text.split())
        assert "顶面腔槽.x" in compact and "顶面腔槽.y" in compact
        assert "1±0.1mm" in compact and "2±0.1mm" in compact
        assert compact.count("已唯一映射1个同版") == 5
    square_cutter = cq.Solid.extrudeLinear(
        _rounded_wire(8, 8, 0, 47, 11, 22), [], cq.Vector(0, 0, 3.001))
    zero_path = tmp_path / "square-pocket.step"
    cq.exporters.export(stock.cut(square_cutter).clean(), str(zero_path))
    zero_shape = cq.importers.importStep(str(zero_path)).val()
    zero_solid = zero_shape.Solids()[0]
    zero_box = zero_shape.BoundingBox()
    import copy
    zero_project = copy.deepcopy(project)
    zero_project["features"][0]["parameters"]["corner_radius"] = 0
    zero_project["geometry"]["exact"] = {
        "valid": True, "solid_count": 1, "volume_mm3": zero_solid.Volume()}
    zero_project["geometry"]["bounding_box"] = {
        "min": [zero_box.xmin, zero_box.ymin, zero_box.zmin],
        "max": [zero_box.xmax, zero_box.ymax, zero_box.zmax]}
    zero_project["geometry"]["parts"][0].update({
        "volume_mm3": zero_solid.Volume(),
        "bbox": {"min": [zero_box.xmin, zero_box.ymin, zero_box.zmin],
                 "max": [zero_box.xmax, zero_box.ymax, zero_box.zmax]},
    })
    zero_projections, zero_statuses = _step_dimension_annotations(zero_project, zero_shape)
    assert {item["annotation"]["parameter"] for item in zero_projections} == {
        "length", "width", "x", "y",
    }, zero_statuses
    assert zero_statuses["pocket-corner_radius"] == "仅参数索引：腔槽圆角不能唯一映射到 STEP 圆柱侧壁"
    zero_pdf_path = tmp_path / "square-pocket-source-only-corner.pdf"
    zero_pdf_path.write_bytes(create_drawing_pdf(
        zero_project, zero_path, file_record(zero_path)["sha256"], 0.2, None, None))
    if pdftotext:
        zero_text = subprocess.run([pdftotext, "-raw", str(zero_pdf_path), "-"],
                                   check=True, capture_output=True, text=True).stdout
        zero_compact = "".join(zero_text.split())
        assert zero_compact.count("已唯一映射1个同版") == 4
        assert "pocket.corner_radius" in zero_compact
        assert "腔槽圆角不能唯一映射到STEP圆柱侧壁" in zero_compact
    edge_cutter = cq.Solid.extrudeLinear(
        _rounded_wire(8, 8, 2, 47, 10, 20), [], cq.Vector(0, 0, 3.001))
    edge_path = tmp_path / "edge-origin-pocket.step"
    cq.exporters.export(stock.cut(edge_cutter).clean(), str(edge_path))
    edge_shape = cq.importers.importStep(str(edge_path)).val()
    edge_solid = edge_shape.Solids()[0]
    edge_box = edge_shape.BoundingBox()
    edge_project = copy.deepcopy(project)
    edge_project["id"] = "edge-origin-pocket"
    edge_project["features"][0]["parameters"].update({"x": 0, "y": 0})
    edge_project["geometry"]["exact"] = {
        "valid": True, "solid_count": 1, "volume_mm3": edge_solid.Volume()}
    edge_project["geometry"]["bounding_box"] = {
        "min": [edge_box.xmin, edge_box.ymin, edge_box.zmin],
        "max": [edge_box.xmax, edge_box.ymax, edge_box.zmax]}
    edge_project["geometry"]["parts"][0].update({
        "volume_mm3": edge_solid.Volume(),
        "bbox": {"min": [edge_box.xmin, edge_box.ymin, edge_box.zmin],
                 "max": [edge_box.xmax, edge_box.ymax, edge_box.zmax]},
    })
    edge_projections, edge_statuses = _step_dimension_annotations(edge_project, edge_shape)
    assert {item["annotation"]["parameter"] for item in edge_projections} == {
        "length", "width", "corner_radius",
    }, edge_statuses
    assert edge_statuses["pocket-x"] == "仅参数索引：腔槽位置尺寸不能与零件局部原点区分"
    assert edge_statuses["pocket-y"] == "仅参数索引：腔槽位置尺寸不能与零件局部原点区分"
    edge_pdf_path = tmp_path / "edge-origin-pocket-source-only-position.pdf"
    edge_pdf_path.write_bytes(create_drawing_pdf(
        edge_project, edge_path, file_record(edge_path)["sha256"], 0.2, None, None))
    if pdftotext:
        edge_text = subprocess.run([pdftotext, "-raw", str(edge_pdf_path), "-"],
                                   check=True, capture_output=True, text=True).stdout
        edge_compact = "".join(edge_text.split())
        assert edge_compact.count("已唯一映射1个同版") == 3
        assert edge_compact.count("腔槽位置尺寸不能与零件局部原点区分") == 2
    duplicate_feature = {**pocket, "feature_id": "duplicate-pocket", "name": "重复腔槽"}
    duplicate_project = {**project, "features": [pocket, duplicate_feature],
                         "geometry": {**project["geometry"], "parts": [{
                             **part, "feature_ids": ["pocket", "duplicate-pocket"]}]}}
    duplicate_projections, duplicate_statuses = _step_dimension_annotations(duplicate_project, step_shape)
    assert duplicate_projections == []
    assert duplicate_statuses["pocket-x"] == "仅参数索引：多个腔槽特征对应同一 STEP 底面"
    assert duplicate_statuses["pocket-y"] == "仅参数索引：多个腔槽特征对应同一 STEP 底面"
    duplicate_pdf = tmp_path / "duplicate-pocket-position-source-only.pdf"
    duplicate_pdf.write_bytes(create_drawing_pdf(
        duplicate_project, step_path, file_record(step_path)["sha256"], 0.2, None, None))
    if pdftotext:
        duplicate_text = subprocess.run([pdftotext, "-raw", str(duplicate_pdf), "-"],
                                        check=True, capture_output=True, text=True).stdout
        duplicate_compact = "".join(duplicate_text.split())
        assert "pocket.x" in duplicate_compact and "pocket.y" in duplicate_compact
        assert duplicate_compact.count("多个腔槽特征对应同一STEP底面") >= 4
    project["instances"][0]["pose"]["rotation_xyzw"] = [0, 0, math.sin(math.pi / 8), math.cos(math.pi / 8)]
    step_shape = step_shape.rotate((0, 0, 0), (0, 0, 1), 45)
    rotated = step_shape.Solids()[0]
    box = rotated.BoundingBox()
    part["bbox"] = {"min": [box.xmin, box.ymin, box.zmin],
                    "max": [box.xmax, box.ymax, box.zmax]}
    projections, statuses = _step_dimension_annotations(project, step_shape)
    assert len(projections) == 5, statuses
    assert projections[0]["model_size"] == pytest.approx(projections[1]["model_size"])
    assert all(size > 8 for size in projections[0]["model_size"])
    assert {round(math.dist(*item["constraint_points"])) for item in projections[:2]} == {8}
    assert projections[3]["model_size"] == pytest.approx((50, 40))
    assert projections[3]["constraint_points"][0] == pytest.approx((10, 22))
    assert projections[3]["constraint_points"][1] == pytest.approx((11, 22))
    assert projections[4]["constraint_points"][0] == pytest.approx((11, 20))
    assert projections[4]["constraint_points"][1] == pytest.approx((11, 22))
    assert set(statuses.values()) == {"已唯一映射 1 个同版 STEP 子形状"}

    from app.cad import _pose_location
    pose = {"translation_mm": [100, 200, 5],
            "rotation_xyzw": [math.sin(math.pi / 12) / math.sqrt(2),
                              math.sin(math.pi / 12) / math.sqrt(2), 0, math.cos(math.pi / 12)]}
    project["instances"][0]["pose"] = pose
    step_shape = source_step_shape.moved(_pose_location(pose))
    tilted = step_shape.Solids()[0]
    box = tilted.BoundingBox()
    part["bbox"] = {"min": [box.xmin, box.ymin, box.zmin],
                    "max": [box.xmax, box.ymax, box.zmax]}
    projections, statuses = _step_dimension_annotations(project, step_shape)
    assert len(projections) == 5, statuses
    assert all(item["model_size"] == (8, 8) for item in projections[:2])
    assert {round(math.dist(*item["constraint_points"])) for item in projections[:2]} == {8}
    assert all(item["model_size"] == pytest.approx((50, 40)) for item in projections[3:])
    assert projections[3]["constraint_points"][0] == pytest.approx((10, 22))
    assert projections[3]["constraint_points"][1] == pytest.approx((11, 22))
    assert projections[4]["constraint_points"][0] == pytest.approx((11, 20))
    assert projections[4]["constraint_points"][1] == pytest.approx((11, 22))
    assert set(statuses.values()) == {"已唯一映射 1 个同版 STEP 子形状"}
    radius = projections[2]
    assert radius["subshape_kind"] == "pocket-corner-radius"
    fig = _draw_step_dimension_page(radius, _font(), project, "a" * 64)
    try:
        fig.canvas.draw()
        assert any(item.get_text() == "R2 ±0.1 mm" for item in fig.axes[0].texts)
        fig.savefig(tmp_path / "tilted-pocket-radius.png")
    finally:
        plt.close(fig)
    part.pop("local_bbox")
    projections, statuses = _step_dimension_annotations(project, step_shape)
    assert projections == []
    assert set(statuses.values()) == {"仅参数索引：同版 STEP 零件没有局部加工边界"}


def test_duplicate_pocket_features_refuse_to_claim_the_same_step_bottom_face():
    stock = cq.Solid.makeBox(50, 40, 20)
    shape = stock.cut(cq.Solid.makeBox(8, 8, 3, cq.Vector(1, 2, 17))).clean()
    solid = shape.Solids()[0]
    parameters = {"x": 1, "y": 2, "length": 8, "width": 8,
                  "depth": 3, "corner_radius": 0}
    project = {
        "features": [{"feature_id": feature_id, "name": feature_id, "type": "pocket",
            "target_definition_id": "cnc-definition", "parameters": dict(parameters)}
            for feature_id in ("pocket-a", "pocket-b")],
        "instances": [{"instance_id": "cnc-1", "definition_id": "cnc-definition",
            "pose": {"translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}}],
        "part_definitions": [{"definition_id": "cnc-definition",
            "manufacturing": {"process": "cnc"}}],
        "geometry": {"parts": [{"part_id": "cnc-1", "feature_ids": ["pocket-a", "pocket-b"],
            "name": "CNC 件", "kind": "manufactured", "bbox": {
                "min": [0, 0, 0], "max": [50, 40, 20]},
            "local_bbox": {"min": [0, 0, 0], "max": [50, 40, 20]},
            "volume_mm3": solid.Volume(), "solid_count": 1}]},
        "drawing_annotations": [
            {"annotation_id": "pocket-a-length", "feature_id": "pocket-a",
             "parameter": "length", "kind": "linear", "value": 0.1},
            {"annotation_id": "pocket-a-corner-radius", "feature_id": "pocket-a",
             "parameter": "corner_radius", "kind": "linear", "value": 0.1},
            {"annotation_id": "pocket-a-x", "feature_id": "pocket-a",
             "parameter": "x", "kind": "linear", "value": 0.1},
            {"annotation_id": "pocket-a-y", "feature_id": "pocket-a",
             "parameter": "y", "kind": "linear", "value": 0.1},
        ],
    }

    projections, statuses = _step_dimension_annotations(project, shape)

    assert projections == []
    assert statuses["pocket-a-length"] == "仅参数索引：多个腔槽特征对应同一 STEP 底面"
    assert statuses["pocket-a-corner-radius"] == "仅参数索引：多个腔槽特征对应同一 STEP 圆角侧壁"
    assert statuses["pocket-a-x"] == "仅参数索引：多个腔槽特征对应同一 STEP 底面"
    assert statuses["pocket-a-y"] == "仅参数索引：多个腔槽特征对应同一 STEP 底面"


def test_duplicate_polygon_sketch_features_refuse_to_claim_the_same_step_faces(tmp_path):
    stock = cq.Solid.makeBox(30, 30, 10, cq.Vector(-15, -15, -5))
    points = [(-12, 8), (-6, 8), (-6, 14)]
    entities = [
        {"entity_id": "bottom", "type": "line", "start": list(points[0]), "end": list(points[1])},
        {"entity_id": "right", "type": "line", "start": list(points[1]), "end": list(points[2])},
        {"entity_id": "slope", "type": "line", "start": list(points[2]), "end": list(points[0])},
    ]
    constraints = [
        {"constraint_id": "bottom-length", "kind": "length", "entity_ids": ["bottom"], "value": 7},
        {"constraint_id": "join-right", "kind": "coincident", "entity_ids": ["bottom", "right"]},
        {"constraint_id": "join-slope", "kind": "coincident", "entity_ids": ["right", "slope"]},
        {"constraint_id": "join-bottom", "kind": "coincident", "entity_ids": ["slope", "bottom"]},
        {"constraint_id": "polygon-position", "kind": "distance", "entity_ids": ["bottom", "right"],
         "positions": [0.5, 0.5], "value": 4.5},
    ]
    sketch = {"sketch_id": "sketch-a", "name": "带约束三角切口", "plane": "XY",
              "origin": [0, 0, -5], "entities": entities, "constraints": constraints}
    from app.sketch_solver import solve_sketch
    report, wires = solve_sketch(sketch, return_wires=True)
    assert report["closed_wire_count"] == 1
    cutter = cq.Solid.extrudeLinear(wires[0], [], cq.Vector(0, 0, 10)).translate((0, 0, -5))
    shape = stock.cut(cutter).clean()
    solid = shape.Solids()[0]
    project = {
        "current_version": 1,
        "features": [{"feature_id": feature_id, "name": feature_id, "type": "cut",
                      "target_definition_id": "cnc-definition",
                      "parameters": {"sketch_id": sketch_id, "length": 10, "reverse": False}}
                     for feature_id, sketch_id in (("cut-a", "sketch-a"), ("cut-b", "sketch-b"))],
        "sketches": [sketch, {**sketch, "sketch_id": "sketch-b", "name": "重复带约束三角切口"}],
        "instances": [{"instance_id": "cnc-1", "definition_id": "cnc-definition",
                       "pose": {"translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}}],
        "part_definitions": [{"definition_id": "cnc-definition", "manufacturing": {"process": "cnc"}}],
        "geometry": {"parts": [{"part_id": "cnc-1", "feature_ids": ["cut-a", "cut-b"],
            "name": "CNC 件", "kind": "manufactured", "bbox": {
                "min": [-15, -15, -5], "max": [15, 15, 5]},
            "volume_mm3": solid.Volume(), "solid_count": 1}]},
        "drawing_annotations": [
            {"annotation_id": "triangle-length", "feature_id": "cut-a",
             "parameter": "length", "kind": "linear", "value": 0.1,
             "source_kind": "user_instruction", "source_reference": "测试尺寸"},
            {"annotation_id": "triangle-bottom-dimension", "sketch_id": "sketch-a",
             "constraint_id": "bottom-length", "kind": "linear", "value": 0.1,
             "source_kind": "user_instruction", "source_reference": "测试尺寸"},
            {"annotation_id": "triangle-position", "sketch_id": "sketch-a",
             "constraint_id": "polygon-position", "kind": "linear", "value": 0.1,
             "source_kind": "user_instruction", "source_reference": "测试尺寸"},
        ],
    }
    duplicate_feature = project["features"].pop()
    duplicate_sketch = project["sketches"].pop()

    projections, statuses = _step_dimension_annotations(project, shape)

    assert len(projections) == 3, statuses
    polygon_length = next(item for item in projections
                          if item["annotation"]["annotation_id"] == "triangle-length")
    bottom_length = next(item for item in projections
                         if item["annotation"]["annotation_id"] == "triangle-bottom-dimension")
    distance = next(item for item in projections
                    if item["annotation"]["annotation_id"] == "triangle-position")
    assert polygon_length["subshape_kind"] == "sketch-polygon-cut"
    assert bottom_length["subshape_kind"] == "sketch-polygon-line-length"
    assert bottom_length["model_size"] == pytest.approx((10, 7))
    assert distance["subshape_kind"] == "sketch-polygon-distance"
    assert math.dist(*distance["constraint_points"]) == pytest.approx(4.5, abs=1e-4)
    assert statuses["triangle-length"] == "已唯一映射 1 个同版 STEP 子形状"
    assert statuses["triangle-bottom-dimension"] == "已唯一映射 1 个同版 STEP 子形状"
    assert statuses["triangle-position"] == "已唯一映射 1 个同版 STEP 子形状"
    fig = _draw_step_dimension_page(bottom_length, _font(), project, "a" * 64)
    try:
        fig.canvas.draw()
        labels = [item.get_text() for item in fig.axes[0].texts]
        assert "带约束三角切口.bottom-length · bottom 长度 7 ±0.1 mm" in labels
        assert "STEP 切削深度 10 mm" in labels
    finally:
        plt.close(fig)

    project["features"].append(duplicate_feature)
    project["sketches"].append(duplicate_sketch)

    projections, statuses = _step_dimension_annotations(project, shape)

    assert projections == []
    assert statuses["triangle-length"] == "仅参数索引：不同草图引用同一 STEP 多边形切削侧壁"
    assert statuses["triangle-bottom-dimension"] == "仅参数索引：不同草图引用同一 STEP 多边形侧壁"
    assert statuses["triangle-position"] == "仅参数索引：不同草图引用同一 STEP 多边形定位轮廓"

    for item in project["sketches"]:
        item["constraints"] = [*item["constraints"], {
            "constraint_id": "bottom-orientation", "kind": "orientation",
            "entity_ids": ["bottom"], "value": 0,
        }]
    project["drawing_annotations"].append({
        "annotation_id": "tilted-orientation", "sketch_id": "sketch-a",
        "constraint_id": "bottom-orientation", "kind": "angular", "value": 1,
        "source_kind": "user_instruction", "source_reference": "倾斜测试尺寸",
    })
    from app.cad import _pose_location
    q = math.sin(math.pi / 12) / math.sqrt(2)
    pose = {"translation_mm": [55, 0, 15],
            "rotation_xyzw": [q, q, 0, math.cos(math.pi / 12)]}
    tilted = solid.moved(_pose_location(pose))
    path = tmp_path / "duplicate-tilted-profile.step"
    cq.exporters.export(tilted, str(path))
    step_shape = cq.importers.importStep(str(path)).val()
    box = tilted.BoundingBox()
    project["instances"] = [{"instance_id": "cnc-tilted", "definition_id": "cnc-definition",
                             "pose": pose}]
    project["geometry"]["parts"] = [{
        "part_id": "cnc-tilted", "feature_ids": ["cut-a", "cut-b"], "name": "倾斜 CNC 件",
        "kind": "manufactured", "bbox": {"min": [box.xmin, box.ymin, box.zmin],
                                            "max": [box.xmax, box.ymax, box.zmax]},
        "volume_mm3": tilted.Volume(), "solid_count": 1,
    }]
    projections, statuses = _step_dimension_annotations(project, step_shape)
    assert projections == []
    assert statuses["tilted-orientation"] == "仅参数索引：不同草图引用同一 STEP 多边形方向轮廓"


def test_duplicate_multi_circle_profiles_refuse_to_claim_the_same_step_faces():
    from app.drawing import _duplicate_profile_feature

    first = {"sketch_id": "circles-a", "name": "双圆轮廓", "plane": "XY", "origin": [0, 0, 0], "entities": [
        {"entity_id": "left-a", "type": "circle", "center": [-3, 0], "radius": 1},
        {"entity_id": "right-a", "type": "circle", "center": [3, 0], "radius": 1},
    ], "constraints": []}
    second = {**first, "sketch_id": "circles-b", "entities": [
        {**first["entities"][0], "entity_id": "left-b"},
        {**first["entities"][1], "entity_id": "right-b"},
    ]}
    features = [{"feature_id": "cut-a", "type": "cut", "target_definition_id": "cnc",
                 "parameters": {"sketch_id": "circles-a", "length": 10, "reverse": False}}]
    feature = {"feature_id": "cut-b", "type": "cut", "target_definition_id": "cnc",
               "parameters": {"sketch_id": "circles-b", "length": 10, "reverse": False}}

    assert _duplicate_profile_feature(features, {"circles-a": first, "circles-b": second}, feature)
    long_features = [{**features[0], "parameters": {**features[0]["parameters"], "length": 10000}}]
    long_feature = {**feature, "parameters": {**feature["parameters"], "length": 10000.0005}}
    assert _duplicate_profile_feature(long_features, {"circles-a": first, "circles-b": second}, long_feature)
    outside_tolerance = {**long_feature, "parameters": {**long_feature["parameters"], "length": 10000.002}}
    assert not _duplicate_profile_feature(
        long_features, {"circles-a": first, "circles-b": second}, outside_tolerance)
    opposed_second = {**second, "origin": [0, 0, 10]}
    opposed_feature = {**feature, "parameters": {**feature["parameters"], "reverse": True}}
    sketches = {"circles-a": first, "circles-b": opposed_second}
    assert _duplicate_profile_feature([features[0]], sketches, opposed_feature)
    shifted_second = {**opposed_second, "origin": [0, 0, 9]}
    assert not _duplicate_profile_feature(
        [features[0]], {"circles-a": first, "circles-b": shifted_second}, opposed_feature)


def test_duplicate_multi_circle_profiles_with_reordered_entities_stay_source_only(tmp_path):
    from app.sketch_solver import solve_sketch

    first = {
        "sketch_id": "circles-a", "name": "双孔轮廓 A", "plane": "XY", "origin": [0, 0, 0],
        "entities": [
            {"entity_id": "left-a", "type": "circle", "center": [-5, 0], "radius": 2},
            {"entity_id": "right-a", "type": "circle", "center": [5, 0], "radius": 2},
        ],
        "constraints": [
            {"constraint_id": "radius-left-a", "kind": "radius", "entity_ids": ["left-a"], "value": 2},
            {"constraint_id": "radius-right-a", "kind": "radius", "entity_ids": ["right-a"], "value": 2},
        ],
    }
    second = {
        "sketch_id": "circles-b", "name": "双孔轮廓 B", "plane": "XY", "origin": [10, 0, 0],
        "entities": [
            {"entity_id": "right-b", "type": "circle", "center": [-5, 0], "radius": 2},
            {"entity_id": "left-b", "type": "circle", "center": [-15, 0], "radius": 2},
        ],
        "constraints": [
            {"constraint_id": "radius-right-b", "kind": "radius", "entity_ids": ["right-b"], "value": 2},
            {"constraint_id": "radius-left-b", "kind": "radius", "entity_ids": ["left-b"], "value": 2},
        ],
    }
    for sketch in (first, second):
        report, wires = solve_sketch(sketch, return_wires=True)
        assert report["closed_wire_count"] == len(wires) == 2, report

    stock = cq.Solid.makeBox(30, 20, 5, cq.Vector(-15, -10, 0))
    shape = stock.cut(cq.Solid.makeCylinder(2, 5, cq.Vector(-5, 0, 0)))
    shape = shape.cut(cq.Solid.makeCylinder(2, 5, cq.Vector(5, 0, 0))).clean()
    step_path = tmp_path / "duplicate-reordered-multi-circle-profiles.step"
    cq.exporters.export(shape, str(step_path))
    step_shape = cq.importers.importStep(str(step_path)).val()
    assert step_shape.isValid() and len(step_shape.Solids()) == 1

    box = step_shape.BoundingBox()
    features = [{"feature_id": f"cut-{suffix}", "name": f"双孔切削 {suffix}", "type": "cut",
                 "target_definition_id": "cnc",
                 "parameters": {"sketch_id": f"circles-{suffix}", "length": 5, "reverse": False}}
                for suffix in ("a", "b")]
    project = {
        "id": "duplicate-reordered-multi-circle-profiles", "name": "双孔重复轮廓来源",
        "current_version": 1, "created_at": "2026-10-27T00:00:00+00:00",
        "history": [{"at": "2026-10-27T00:00:00+00:00"}],
        "features": features, "sketches": [first, second],
        "instances": [{"instance_id": "cnc", "definition_id": "cnc", "name": "CNC 件",
                        "pose": {"translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}}],
        "part_definitions": [{"definition_id": "cnc", "name": "CNC 件",
                               "manufacturing": {"process": "cnc"}}],
        "geometry": {
            "exact": {"valid": True, "volume_mm3": step_shape.Volume(), "solid_count": 1},
            "bounding_box": {"min": [box.xmin, box.ymin, box.zmin],
                             "max": [box.xmax, box.ymax, box.zmax]},
            "parts": [{"part_id": "cnc", "feature_ids": ["cut-a", "cut-b"], "name": "CNC 件",
                       "kind": "manufactured", "volume_mm3": step_shape.Volume(), "solid_count": 1,
                       "bbox": {"min": [box.xmin, box.ymin, box.zmin],
                                "max": [box.xmax, box.ymax, box.zmax]}}],
        },
        "drawing_annotations": [
            *[{"annotation_id": f"depth-{suffix}", "feature_id": f"cut-{suffix}",
               "parameter": "length", "kind": "linear", "value": 0.1,
               "source_kind": "user_instruction", "source_reference": f"{suffix} 双孔切深"}
              for suffix in ("a", "b")],
            *[{"annotation_id": constraint["constraint_id"], "sketch_id": sketch["sketch_id"],
               "constraint_id": constraint["constraint_id"], "kind": "linear", "value": 0.1,
               "source_kind": "user_instruction", "source_reference": "双孔半径"}
              for sketch in (first, second) for constraint in sketch["constraints"]],
        ],
        "checks": [],
    }

    projections, statuses = _step_dimension_annotations(project, step_shape)

    assert projections == [], statuses
    assert len(statuses) == 6
    assert all(status.startswith("仅参数索引：不同草图引用同一 STEP") for status in statuses.values())
    pdf = create_drawing_pdf(project, step_path, file_record(step_path)["sha256"], 0.2, None, None)
    assert pdf.startswith(b"%PDF-")
    pdf_path = tmp_path / "duplicate-reordered-multi-circle-profiles-source-only.pdf"
    pdf_path.write_bytes(pdf)
    import shutil
    import subprocess
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        text = subprocess.run([pdftotext, "-layout", str(pdf_path), "-"],
                              check=True, capture_output=True, text=True).stdout
        compact = "".join(text.split())
        assert all(f"cut-{suffix}.length" in compact for suffix in ("a", "b"))
        assert compact.count("仅参数索引") >= 6

    opposed_sketches = [first, {**second, "origin": [10, 0, 5]}]
    opposed_features = [{**feature, "parameters": {**feature["parameters"],
                                                      "reverse": feature["feature_id"] == "cut-b"}}
                        for feature in features]
    opposed_project = {**project, "id": "opposite-direction-reordered-multi-circle-profiles",
                       "features": opposed_features, "sketches": opposed_sketches}
    from app.drawing import _duplicate_profile_feature
    assert _duplicate_profile_feature(opposed_features,
                                      {item["sketch_id"]: item for item in opposed_sketches},
                                      opposed_features[1])
    opposed_projections, opposed_statuses = _step_dimension_annotations(opposed_project, step_shape)
    assert opposed_projections == [], opposed_statuses
    assert len(opposed_statuses) == 6
    assert all(status.startswith("仅参数索引：不同草图引用同一 STEP")
               for status in opposed_statuses.values())
    opposed_pdf = create_drawing_pdf(opposed_project, step_path,
                                     file_record(step_path)["sha256"], 0.2, None, None)
    opposed_pdf_path = tmp_path / "opposite-direction-reordered-multi-circle-profiles.pdf"
    opposed_pdf_path.write_bytes(opposed_pdf)
    if pdftotext:
        text = subprocess.run([pdftotext, "-layout", str(opposed_pdf_path), "-"],
                              check=True, capture_output=True, text=True).stdout
        compact = "".join(text.split())
        assert all(value in compact for value in ("cut-a.length", "cut-b.length",
                                                  "radius-left-a", "radius-right-a",
                                                  "radius-left-b", "radius-right-b"))
        assert compact.count("仅参数索引") >= 6


def test_cut_and_hole_features_do_not_double_claim_the_same_step_circle(tmp_path):
    sketches = [{
        "sketch_id": f"{kind}-profile", "name": f"圆孔 {kind}", "plane": "XY", "origin": [0, 0, 0],
        "entities": [{"entity_id": f"circle-{kind}", "type": "circle", "center": [0, 0], "radius": 2}],
        "constraints": [{"constraint_id": f"radius-{kind}", "kind": "radius",
                         "entity_ids": [f"circle-{kind}"], "value": 2}],
    } for kind in ("hole", "cut")]
    features = [{"feature_id": f"{kind}-feature", "name": f"圆孔 {kind}", "type": kind,
                 "target_definition_id": "cnc",
                 "parameters": {"sketch_id": f"{kind}-profile", "length": 5, "reverse": False}}
                for kind in ("hole", "cut")]
    stock = cq.Solid.makeBox(20, 20, 5, cq.Vector(-10, -10, 0))
    final_shape = stock.cut(cq.Solid.makeCylinder(2, 5, cq.Vector(0, 0, 0))).clean()
    step_path = tmp_path / "duplicate-cut-hole-circle.step"
    cq.exporters.export(final_shape, str(step_path))
    step_shape = cq.importers.importStep(str(step_path)).val()
    assert step_shape.isValid() and len(step_shape.Solids()) == 1

    box = step_shape.BoundingBox()
    project = {
        "id": "duplicate-cut-hole-circle", "name": "cut与hole重复圆孔", "current_version": 1,
        "created_at": "2026-10-27T00:00:00+00:00", "history": [{"at": "2026-10-27T00:00:00+00:00"}],
        "features": features, "sketches": sketches,
        "instances": [{"instance_id": "cnc", "definition_id": "cnc", "name": "CNC 件",
                        "pose": {"translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}}],
        "part_definitions": [{"definition_id": "cnc", "name": "CNC 件",
                               "manufacturing": {"process": "cnc"}}],
        "geometry": {
            "exact": {"valid": True, "volume_mm3": step_shape.Volume(), "solid_count": 1},
            "bounding_box": {"min": [box.xmin, box.ymin, box.zmin],
                             "max": [box.xmax, box.ymax, box.zmax]},
            "parts": [{"part_id": "cnc", "feature_ids": ["hole-feature", "cut-feature"],
                       "name": "CNC 件", "kind": "manufactured", "volume_mm3": step_shape.Volume(),
                       "solid_count": 1,
                       "bbox": {"min": [box.xmin, box.ymin, box.zmin],
                                "max": [box.xmax, box.ymax, box.zmax]}}],
        },
        "drawing_annotations": [
            *[{"annotation_id": f"length-{kind}", "feature_id": f"{kind}-feature",
               "parameter": "length", "kind": "linear", "value": 0.1,
               "source_kind": "user_instruction", "source_reference": f"{kind} 深度"}
              for kind in ("hole", "cut")],
            *[{"annotation_id": f"radius-{kind}", "sketch_id": f"{kind}-profile",
               "constraint_id": f"radius-{kind}", "kind": "linear", "value": 0.1,
               "source_kind": "user_instruction", "source_reference": f"{kind} 半径"}
              for kind in ("hole", "cut")],
        ],
        "checks": [],
    }
    instance = project["instances"][0]
    instances = {instance["instance_id"]: instance}
    solid = step_shape.Solids()[0]
    from app.drawing import _sketch_hole_face
    assert all(_sketch_hole_face(solid, feature, sketch, instance, instances) is not None
               for feature, sketch in zip(features, sketches))

    projections, statuses = _step_dimension_annotations(project, step_shape)

    assert projections == [], statuses
    assert set(statuses) == {"length-hole", "length-cut", "radius-hole", "radius-cut"}
    assert all(status == "仅参数索引：不同草图引用同一 STEP 圆孔切削侧壁"
               for status in statuses.values())
    pdf = create_drawing_pdf(project, step_path, file_record(step_path)["sha256"], 0.2, None, None)
    assert pdf.startswith(b"%PDF-")
    pdf_path = tmp_path / "duplicate-cut-hole-circle-source-only.pdf"
    pdf_path.write_bytes(pdf)
    import shutil
    import subprocess
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        text = subprocess.run([pdftotext, "-layout", str(pdf_path), "-"],
                              check=True, capture_output=True, text=True).stdout
        compact = "".join(text.split())
        assert all(f"{kind}-feature.length" in compact for kind in ("hole", "cut"))
        assert compact.count("仅参数索引") >= 4


def test_duplicate_single_circle_profiles_do_not_claim_the_same_step_hole(tmp_path):
    import shutil
    import subprocess

    sketches = [{
        "sketch_id": f"circle-{suffix}", "name": f"轴孔 {suffix}", "plane": "XY",
        "origin": [0 if suffix == "a" else 0.000005, 0, -15],
        "entities": [{"entity_id": "hole", "type": "circle", "center": [0, 0], "radius": 2}],
        "constraints": [{"constraint_id": f"radius-{suffix}", "kind": "radius",
                         "entity_ids": ["hole"], "value": 2}],
    } for suffix in ("a", "b")]
    features = [{"feature_id": f"cut-{suffix}", "name": f"轴孔 {suffix}", "type": "cut",
                 "target_definition_id": "cnc",
                 "parameters": {"sketch_id": f"circle-{suffix}",
                                "length": 30 if suffix == "a" else 30.000005,
                                "reverse": False}}
                for suffix in ("a", "b")]
    stock = cq.Solid.makeBox(10, 20, 30, cq.Vector(-5, -10, -15))
    final_shape = stock.cut(cq.Solid.makeCylinder(2, 30, cq.Vector(0, 0, -15))).clean()
    step_path = tmp_path / "duplicate-single-circle-hole.step"
    cq.exporters.export(final_shape, str(step_path))
    step_shape = cq.importers.importStep(str(step_path)).val()
    assert step_shape.isValid() and len(step_shape.Solids()) == 1

    box = step_shape.BoundingBox()
    project = {
        "id": "duplicate-single-circle-hole", "name": "重复圆孔来源", "current_version": 1,
        "created_at": "2026-10-26T00:00:00+00:00", "history": [{"at": "2026-10-26T00:00:00+00:00"}],
        "features": features, "sketches": sketches,
        "instances": [{"instance_id": "cnc-1", "definition_id": "cnc",
                        "name": "CNC 件", "pose": {"translation_mm": [0, 0, 0],
                                                         "rotation_xyzw": [0, 0, 0, 1]}}],
        "part_definitions": [{"definition_id": "cnc", "name": "CNC 件",
                               "manufacturing": {"process": "cnc"}}],
        "geometry": {
            "exact": {"valid": True, "volume_mm3": step_shape.Volume(), "solid_count": 1},
            "bounding_box": {"min": [box.xmin, box.ymin, box.zmin],
                             "max": [box.xmax, box.ymax, box.zmax]},
            "parts": [{"part_id": "cnc-1", "feature_ids": ["cut-a", "cut-b"],
                       "name": "CNC 件", "kind": "manufactured", "volume_mm3": step_shape.Volume(),
                       "solid_count": 1,
                       "bbox": {"min": [box.xmin, box.ymin, box.zmin],
                                "max": [box.xmax, box.ymax, box.zmax]},
                       "local_bbox": {"min": [-5, -10, -15], "max": [5, 10, 15]}}],
        },
        "drawing_annotations": [
            *[{"annotation_id": f"length-{suffix}", "feature_id": f"cut-{suffix}",
               "parameter": "length", "kind": "linear", "value": 0.1,
               "source_kind": "user_instruction", "source_reference": "孔深"}
              for suffix in ("a", "b")],
            *[{"annotation_id": f"radius-{suffix}", "sketch_id": f"circle-{suffix}",
               "constraint_id": f"radius-{suffix}", "kind": "linear", "value": 0.1,
               "source_kind": "user_instruction", "source_reference": "孔半径"}
              for suffix in ("a", "b")],
        ],
        "checks": [],
    }
    from app.drawing import _sketch_hole_face
    instance = project["instances"][0]
    instances = {instance["instance_id"]: instance}
    solid = step_shape.Solids()[0]
    assert all(_sketch_hole_face(solid, feature, sketch, instance, instances) is not None
               for feature, sketch in zip(features, sketches))

    projections, statuses = _step_dimension_annotations(project, step_shape)

    assert projections == [], statuses
    assert statuses == {
        "length-a": "仅参数索引：不同草图引用同一 STEP 圆孔切削侧壁",
        "length-b": "仅参数索引：不同草图引用同一 STEP 圆孔切削侧壁",
        "radius-a": "仅参数索引：不同草图引用同一 STEP 圆孔切削侧壁",
        "radius-b": "仅参数索引：不同草图引用同一 STEP 圆孔切削侧壁",
    }
    pdf = create_drawing_pdf(project, step_path, file_record(step_path)["sha256"], 0.2, None, None)
    assert pdf.startswith(b"%PDF-")
    pdf_path = tmp_path / "duplicate-single-circle-hole-source-only.pdf"
    pdf_path.write_bytes(pdf)

    depth_sketches = [{**sketch, "origin": [0, 0, 0]} for sketch in sketches]
    depth_features = [{**feature, "parameters": {**feature["parameters"],
                                                  "length": 6 if feature["feature_id"] == "cut-a" else 10}}
                      for feature in features]
    stock = cq.Solid.makeBox(10, 20, 10, cq.Vector(-5, -10, 0))
    short_cut = cq.Solid.makeCylinder(2, 6, cq.Vector(0, 0, 0))
    long_cut = cq.Solid.makeCylinder(2, 10, cq.Vector(0, 0, 0))
    long_only_shape = stock.cut(long_cut).clean()
    depth_shape = stock.cut(short_cut).cut(long_cut).clean()
    assert depth_shape.isValid() and len(depth_shape.Solids()) == 1
    assert depth_shape.Volume() == pytest.approx(long_only_shape.Volume(), abs=1e-4)
    depth_step_path = tmp_path / "same-circle-different-cut-depths.step"
    cq.exporters.export(depth_shape, str(depth_step_path))
    depth_step = cq.importers.importStep(str(depth_step_path)).val()
    assert depth_step.isValid() and len(depth_step.Solids()) == 1
    depth_box = depth_step.BoundingBox()
    depth_project = {
        **project, "id": "same-circle-different-cut-depths", "name": "同圆轮廓不同切深",
        "features": depth_features, "sketches": depth_sketches,
        "geometry": {
            **project["geometry"],
            "exact": {"valid": True, "volume_mm3": depth_step.Volume(), "solid_count": 1},
            "bounding_box": {"min": [depth_box.xmin, depth_box.ymin, depth_box.zmin],
                             "max": [depth_box.xmax, depth_box.ymax, depth_box.zmax]},
            "parts": [{**project["geometry"]["parts"][0], "volume_mm3": depth_step.Volume(),
                       "bbox": {"min": [depth_box.xmin, depth_box.ymin, depth_box.zmin],
                                "max": [depth_box.xmax, depth_box.ymax, depth_box.zmax]},
                       "local_bbox": {"min": [-5, -10, 0], "max": [5, 10, 10]}}],
        },
    }
    from app.drawing import _duplicate_profile_feature, _sketch_hole_face
    instance = depth_project["instances"][0]
    instances = {instance["instance_id"]: instance}
    solid = depth_step.Solids()[0]
    assert _duplicate_profile_feature(depth_features, {item["sketch_id"]: item for item in depth_sketches},
                                      depth_features[1]) is False
    assert _sketch_hole_face(solid, depth_features[0], depth_sketches[0], instance, instances) is None
    assert _sketch_hole_face(solid, depth_features[1], depth_sketches[1], instance, instances) is not None
    depth_projections, depth_statuses = _step_dimension_annotations(depth_project, depth_step)
    assert {item["annotation"]["annotation_id"] for item in depth_projections} == {"length-b", "radius-b"}, depth_statuses
    assert depth_statuses["length-a"].startswith("仅参数索引：")
    assert depth_statuses["radius-a"].startswith("仅参数索引：")
    assert depth_statuses["length-b"] == "已唯一映射 1 个同版 STEP 子形状"
    assert depth_statuses["radius-b"] == "已唯一映射 1 个同版 STEP 子形状"
    depth_pdf = create_drawing_pdf(depth_project, depth_step_path,
                                  file_record(depth_step_path)["sha256"], 0.2, None, None)
    assert depth_pdf.startswith(b"%PDF-")
    depth_pdf_path = tmp_path / "same-circle-different-cut-depths.pdf"
    depth_pdf_path.write_bytes(depth_pdf)
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        text = subprocess.run([pdftotext, "-raw", str(depth_pdf_path), "-"],
                              check=True, capture_output=True, text=True).stdout
        compact = "".join(text.split())
        assert all(value in compact for value in ("cut-a.length", "cut-b.length", "radius-a", "radius-b"))
        assert compact.count("仅参数索引") >= 2

    radius_sketches = [{
        **sketch,
        "entities": [{**entity, "radius": 2 if sketch["sketch_id"].endswith("a") else 2.000005}
                     for entity in sketch["entities"]],
        "constraints": [{**constraint, "value": 2 if sketch["sketch_id"].endswith("a") else 2.000005}
                        for constraint in sketch["constraints"]],
    } for sketch in depth_sketches]
    radius_features = [{**feature, "parameters": {**feature["parameters"], "length": 10}}
                       for feature in depth_features]
    radius_shape = stock.cut(cq.Solid.makeCylinder(2.000005, 10, cq.Vector(0, 0, 0))).clean()
    radius_step_path = tmp_path / "same-circle-near-equal-radii.step"
    cq.exporters.export(radius_shape, str(radius_step_path))
    radius_step = cq.importers.importStep(str(radius_step_path)).val()
    radius_box = radius_step.BoundingBox()
    radius_project = {
        **depth_project, "id": "same-circle-near-equal-radii", "name": "半径近似相同的重复圆孔",
        "features": radius_features, "sketches": radius_sketches,
        "geometry": {
            **depth_project["geometry"],
            "exact": {"valid": True, "volume_mm3": radius_step.Volume(), "solid_count": 1},
            "bounding_box": {"min": [radius_box.xmin, radius_box.ymin, radius_box.zmin],
                             "max": [radius_box.xmax, radius_box.ymax, radius_box.zmax]},
            "parts": [{**depth_project["geometry"]["parts"][0], "volume_mm3": radius_step.Volume(),
                       "bbox": {"min": [radius_box.xmin, radius_box.ymin, radius_box.zmin],
                                "max": [radius_box.xmax, radius_box.ymax, radius_box.zmax]}}],
        },
    }
    radius_sketch_map = {item["sketch_id"]: item for item in radius_sketches}
    assert _duplicate_profile_feature(radius_features, radius_sketch_map, radius_features[1])
    assert _sketch_hole_face(radius_step.Solids()[0], radius_features[0], radius_sketches[0],
                             instance, instances) is None
    assert _sketch_hole_face(radius_step.Solids()[0], radius_features[1], radius_sketches[1],
                             instance, instances) is not None
    radius_projections, radius_statuses = _step_dimension_annotations(radius_project, radius_step)
    assert radius_projections == [], radius_statuses
    assert len(radius_statuses) == 4
    assert all(status == "仅参数索引：不同草图引用同一 STEP 圆孔切削侧壁"
               for status in radius_statuses.values())
    radius_pdf = create_drawing_pdf(radius_project, radius_step_path,
                                    file_record(radius_step_path)["sha256"], 0.2, None, None)
    radius_pdf_path = tmp_path / "same-circle-near-equal-radii.pdf"
    radius_pdf_path.write_bytes(radius_pdf)
    if pdftotext:
        text = subprocess.run([pdftotext, "-raw", str(radius_pdf_path), "-"],
                              check=True, capture_output=True, text=True).stdout
        compact = "".join(text.split())
        assert all(value in compact for value in ("cut-a.length", "cut-b.length", "radius-a", "radius-b"))
        assert compact.count("仅参数索引") >= 4

    opposed_sketches = [{**sketch, "origin": [0, 0, -10 if sketch["sketch_id"].endswith("a") else 10]}
                        for sketch in depth_sketches]
    opposed_features = [{**feature, "parameters": {
        **feature["parameters"], "length": 20, "reverse": feature["feature_id"] == "cut-b"}}
        for feature in depth_features]
    opposed_stock = cq.Solid.makeBox(10, 20, 20, cq.Vector(-5, -10, -10))
    opposed_shape = opposed_stock.cut(cq.Solid.makeCylinder(2, 20, cq.Vector(0, 0, -10))).clean()
    opposed_step_path = tmp_path / "same-circle-opposite-direction-cuts.step"
    cq.exporters.export(opposed_shape, str(opposed_step_path))
    opposed_step = cq.importers.importStep(str(opposed_step_path)).val()
    opposed_box = opposed_step.BoundingBox()
    opposed_project = {
        **depth_project, "id": "same-circle-opposite-direction-cuts", "name": "相反方向重复圆孔",
        "features": opposed_features, "sketches": opposed_sketches,
        "geometry": {
            **depth_project["geometry"],
            "exact": {"valid": True, "volume_mm3": opposed_step.Volume(), "solid_count": 1},
            "bounding_box": {"min": [opposed_box.xmin, opposed_box.ymin, opposed_box.zmin],
                             "max": [opposed_box.xmax, opposed_box.ymax, opposed_box.zmax]},
            "parts": [{**depth_project["geometry"]["parts"][0], "volume_mm3": opposed_step.Volume(),
                       "bbox": {"min": [opposed_box.xmin, opposed_box.ymin, opposed_box.zmin],
                                "max": [opposed_box.xmax, opposed_box.ymax, opposed_box.zmax]},
                       "local_bbox": {"min": [-5, -10, -10], "max": [5, 10, 10]}}],
        },
    }
    opposed_sketch_map = {item["sketch_id"]: item for item in opposed_sketches}
    assert _duplicate_profile_feature(opposed_features, opposed_sketch_map, opposed_features[1])
    opposed_projections, opposed_statuses = _step_dimension_annotations(opposed_project, opposed_step)
    assert opposed_projections == [], opposed_statuses
    assert len(opposed_statuses) == 4
    assert all(status == "仅参数索引：不同草图引用同一 STEP 圆孔切削侧壁"
               for status in opposed_statuses.values())
    opposed_pdf = create_drawing_pdf(opposed_project, opposed_step_path,
                                     file_record(opposed_step_path)["sha256"], 0.2, None, None)
    opposed_pdf_path = tmp_path / "same-circle-opposite-direction-cuts.pdf"
    opposed_pdf_path.write_bytes(opposed_pdf)
    if pdftotext:
        text = subprocess.run([pdftotext, "-raw", str(opposed_pdf_path), "-"],
                              check=True, capture_output=True, text=True).stdout
        compact = "".join(text.split())
        assert all(value in compact for value in ("cut-a.length", "cut-b.length", "radius-a", "radius-b"))
        assert compact.count("仅参数索引") >= 4


@pytest.mark.parametrize("split_second_arc", [False, True])
def test_reversed_arc_chord_profiles_do_not_double_claim_step_walls(tmp_path, split_second_arc):
    from app.sketch_solver import solve_sketch

    radius, depth = 3, 20

    def point(degrees):
        angle = math.radians(degrees)
        return [radius * math.cos(angle), radius * math.sin(angle)]

    first_sketch = {
        "sketch_id": "arc-a", "name": "圆弧孔 a", "plane": "XY", "origin": [0, 0, -10],
        "entities": [
            authored_arc({"entity_id": "arc-a", "type": "arc", "start": point(30),
             "through": point(90), "end": point(150)}),
            {"entity_id": "chord-a", "type": "line", "start": point(150), "end": point(30)},
        ],
        "constraints": [
            {"constraint_id": "radius-a", "kind": "radius", "entity_ids": ["arc-a"], "value": radius},
            {"constraint_id": "angle-a", "kind": "arc_angle", "entity_ids": ["arc-a"], "value": 120},
            {"constraint_id": "join-a-a", "kind": "coincident", "entity_ids": ["arc-a", "chord-a"]},
            {"constraint_id": "join-a-b", "kind": "coincident", "entity_ids": ["chord-a", "arc-a"]},
        ],
    }
    first_report, _, first_edges = solve_sketch(first_sketch, return_entity_edges=True)
    assert first_report["closed_wire_count"] == 1, first_report
    from app.drawing import _sketch_arc_edge_geometry
    cx, cy, solved_radius, arc_start, arc_sweep = _sketch_arc_edge_geometry(first_edges["arc-a"])

    def solved_point(fraction):
        angle = arc_start + arc_sweep * fraction
        return [cx + solved_radius * math.cos(angle), cy + solved_radius * math.sin(angle)]

    second_entities = ([
        authored_arc({"entity_id": "arc-b-1", "type": "arc", "start": solved_point(0),
         "through": solved_point(0.25), "end": solved_point(0.5)}),
        authored_arc({"entity_id": "arc-b-2", "type": "arc", "start": solved_point(0.5),
         "through": solved_point(0.75), "end": solved_point(1)}),
        {"entity_id": "chord-b", "type": "line", "start": solved_point(1), "end": solved_point(0)},
    ] if split_second_arc else [
        authored_arc({"entity_id": "arc-b", "type": "arc", "start": solved_point(0),
         "through": solved_point(0.5), "end": solved_point(1)}),
        {"entity_id": "chord-b", "type": "line", "start": solved_point(1), "end": solved_point(0)},
    ])
    second_constraints = ([{"constraint_id": f"fixed-{entity['entity_id']}", "kind": "fixed",
                            "entity_ids": [entity["entity_id"]]} for entity in second_entities]
                         if split_second_arc else [
        {"constraint_id": "radius-b", "kind": "radius", "entity_ids": ["arc-b"], "value": radius},
        {"constraint_id": "angle-b", "kind": "arc_angle", "entity_ids": ["arc-b"], "value": 120},
        {"constraint_id": "join-b-a", "kind": "coincident", "entity_ids": ["arc-b", "chord-b"]},
        {"constraint_id": "join-b-b", "kind": "coincident", "entity_ids": ["chord-b", "arc-b"]},
    ])
    sketches = [first_sketch, {
        "sketch_id": "arc-b", "name": "圆弧孔 b", "plane": "XY", "origin": [0, 0, 10],
        "entities": second_entities, "constraints": second_constraints,
    }]
    wires = []
    for sketch in sketches:
        report, solved = solve_sketch(sketch, return_wires=True)
        assert report["closed_wire_count"] == len(solved) == 1, report
        wires.append(solved[0])

    stock = cq.Solid.makeBox(20, 20, depth, cq.Vector(-10, -10, -10))
    cut_a = cq.Solid.extrudeLinear(wires[0], [], cq.Vector(0, 0, depth)).translate((0, 0, -10))
    cut_b = cq.Solid.extrudeLinear(wires[1], [], cq.Vector(0, 0, -depth)).translate((0, 0, 10))
    shape = stock.cut(cut_a).cut(cut_b).clean()
    one_cut = stock.cut(cut_a).clean()
    assert shape.isValid() and len(shape.Solids()) == 1
    assert shape.Volume() == pytest.approx(one_cut.Volume(), abs=1e-4)
    step_path = tmp_path / "same-arc-chord-opposite-direction-cuts.step"
    cq.exporters.export(shape, str(step_path))
    step_shape = cq.importers.importStep(str(step_path)).val()
    assert step_shape.isValid() and len(step_shape.Solids()) == 1
    box = step_shape.BoundingBox()
    features = [{"feature_id": f"cut-{suffix}", "name": f"圆弧孔 {suffix}", "type": "cut",
                 "target_definition_id": "cnc",
                 "parameters": {"sketch_id": f"arc-{suffix}", "length": depth,
                                "reverse": suffix == "b"}}
                for suffix in ("a", "b")]
    project = {
        "id": "same-arc-chord-opposite-direction-cuts", "name": "相反方向的弧弦切削",
        "current_version": 1, "created_at": "2026-10-27T00:00:00+00:00",
        "history": [{"at": "2026-10-27T00:00:00+00:00"}],
        "features": features, "sketches": sketches,
        "instances": [{"instance_id": "cnc", "definition_id": "cnc", "name": "CNC 件",
                        "pose": {"translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}}],
        "part_definitions": [{"definition_id": "cnc", "name": "CNC 件",
                               "manufacturing": {"process": "cnc"}}],
        "geometry": {
            "exact": {"valid": True, "volume_mm3": step_shape.Volume(), "solid_count": 1},
            "bounding_box": {"min": [box.xmin, box.ymin, box.zmin],
                             "max": [box.xmax, box.ymax, box.zmax]},
            "parts": [{"part_id": "cnc", "feature_ids": ["cut-a", "cut-b"], "name": "CNC 件",
                       "kind": "manufactured", "volume_mm3": step_shape.Volume(), "solid_count": 1,
                       "bbox": {"min": [box.xmin, box.ymin, box.zmin],
                                "max": [box.xmax, box.ymax, box.zmax]}}],
        },
        "drawing_annotations": [
            *[{"annotation_id": f"{kind}-{suffix}", "feature_id": f"cut-{suffix}", "parameter": "length",
               "kind": "linear", "value": 0.1, "source_kind": "user_instruction",
               "source_reference": f"{kind} {suffix}"} for kind in ("depth",) for suffix in ("a", "b")],
            *[{"annotation_id": f"{kind}-{suffix}", "sketch_id": f"arc-{suffix}",
               "constraint_id": f"{kind}-{suffix}", "kind": "angular" if kind == "angle" else "linear",
               "value": 1 if kind == "angle" else 0.1,
               "source_kind": "user_instruction", "source_reference": f"{kind} {suffix}"
               } for kind in ("radius", "angle")
               for suffix in (("a",) if split_second_arc else ("a", "b"))],
        ],
        "checks": [],
    }
    from app.drawing import _duplicate_profile_feature
    assert _duplicate_profile_feature(features, {item["sketch_id"]: item for item in sketches}, features[1])
    projections, statuses = _step_dimension_annotations(project, step_shape)
    assert projections == [], statuses
    expected_count = 4 if split_second_arc else 6
    assert len(statuses) == expected_count
    assert all(status.startswith("仅参数索引：不同草图引用同一 STEP")
               for status in statuses.values()), statuses
    pdf = create_drawing_pdf(project, step_path, file_record(step_path)["sha256"], 0.2, None, None)
    pdf_path = tmp_path / "same-arc-chord-opposite-direction-cuts.pdf"
    pdf_path.write_bytes(pdf)
    import shutil
    import subprocess
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        text = subprocess.run([pdftotext, "-raw", str(pdf_path), "-"],
                              check=True, capture_output=True, text=True).stdout
        compact = "".join(text.split())
        expected_ids = ["cut-a.length", "cut-b.length", "radius-a", "angle-a"]
        if not split_second_arc:
            expected_ids.extend(("radius-b", "angle-b"))
        assert all(value in compact for value in expected_ids)
        assert compact.count("仅参数索引") >= expected_count


def test_cut_depth_maps_when_collinear_profile_edges_merge_in_step(tmp_path):
    from app.sketch_solver import solve_sketch

    segments = (((0, 0), (5, 0)), ((5, 0), (10, 0)),
                ((10, 0), (10, 3)), ((10, 3), (10, 6)),
                ((10, 6), (5, 6)), ((5, 6), (0, 6)),
                ((0, 6), (0, 3)), ((0, 3), (0, 0)))
    sketch = {
        "sketch_id": "segmented-rectangle", "name": "共线分段矩形", "plane": "XY", "origin": [0, 0, 0],
        "entities": [{"entity_id": f"edge-{index}", "type": "line",
                      "start": list(start), "end": list(end)}
                     for index, (start, end) in enumerate(segments)],
        "constraints": [],
    }
    report, wires = solve_sketch(sketch, return_wires=True)
    assert report["closed_wire_count"] == len(wires) == 1
    assert len(wires[0].Edges()) == 8
    assert len(wires[0].clean().Edges()) == 4
    stock = cq.Solid.makeBox(30, 20, 5, cq.Vector(-5, -5, 0))
    shape = stock.cut(cq.Solid.extrudeLinear(wires[0], [], cq.Vector(0, 0, 5))).clean()
    step_path = tmp_path / "segmented-rectangle-cut.step"
    cq.exporters.export(shape, str(step_path))
    step_shape = cq.importers.importStep(str(step_path)).val()
    assert step_shape.isValid() and len(step_shape.Solids()) == 1

    box = step_shape.BoundingBox()
    project = {
        "id": "segmented-rectangle-cut", "name": "共线分段矩形切深", "current_version": 1,
        "created_at": "2026-10-27T00:00:00+00:00", "history": [{"at": "2026-10-27T00:00:00+00:00"}],
        "features": [{"feature_id": "cut-segmented", "name": "共线分段矩形切削", "type": "cut",
                      "target_definition_id": "cnc",
                      "parameters": {"sketch_id": "segmented-rectangle", "length": 5, "reverse": False}}],
        "sketches": [sketch],
        "instances": [{"instance_id": "cnc", "definition_id": "cnc", "name": "CNC 件",
                        "pose": {"translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}}],
        "part_definitions": [{"definition_id": "cnc", "name": "CNC 件",
                               "manufacturing": {"process": "cnc"}}],
        "geometry": {
            "exact": {"valid": True, "volume_mm3": step_shape.Volume(), "solid_count": 1},
            "bounding_box": {"min": [box.xmin, box.ymin, box.zmin],
                             "max": [box.xmax, box.ymax, box.zmax]},
            "parts": [{"part_id": "cnc", "feature_ids": ["cut-segmented"], "name": "CNC 件",
                       "kind": "manufactured", "volume_mm3": step_shape.Volume(), "solid_count": 1,
                       "bbox": {"min": [box.xmin, box.ymin, box.zmin],
                                "max": [box.xmax, box.ymax, box.zmax]}}],
        },
        "drawing_annotations": [{"annotation_id": "segmented-cut-depth", "feature_id": "cut-segmented",
                                 "parameter": "length", "kind": "linear", "value": 0.1,
                                 "source_kind": "user_instruction", "source_reference": "8段矩形切深"}],
        "checks": [],
    }

    projections, statuses = _step_dimension_annotations(project, step_shape)

    assert len(projections) == 1, statuses
    assert statuses["segmented-cut-depth"] == "已唯一映射 1 个同版 STEP 子形状"
    assert projections[0]["subshape_kind"] == "sketch-polygon-cut"
    assert projections[0]["model_size"] == pytest.approx((5, 6), abs=1e-4)
    pdf = create_drawing_pdf(project, step_path, file_record(step_path)["sha256"], 0.2, None, None)
    assert pdf.startswith(b"%PDF-")
    pdf_path = tmp_path / "segmented-rectangle-cut.pdf"
    pdf_path.write_bytes(pdf)
    import shutil
    import subprocess
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        text = subprocess.run([pdftotext, "-layout", str(pdf_path), "-"],
                              check=True, capture_output=True, text=True).stdout
        assert "cut-segmented.length" in "".join(text.split())


def test_multiwire_cut_depth_maps_when_collinear_edges_merge_in_step(tmp_path):
    from app.sketch_solver import solve_sketch

    entities = [
        *[{"entity_id": f"a-{index}", "type": "line", "start": list(start), "end": list(end)}
          for index, (start, end) in enumerate((((0, 0), (10, 0)), ((10, 0), (10, 6)),
                                                 ((10, 6), (0, 6)), ((0, 6), (0, 0))))],
        *[{"entity_id": f"b-{index}", "type": "line", "start": list(start), "end": list(end)}
          for index, (start, end) in enumerate((((15, 0), (20, 0)), ((20, 0), (25, 0)),
                                                 ((25, 0), (25, 3)), ((25, 3), (25, 6)),
                                                 ((25, 6), (20, 6)), ((20, 6), (15, 6)),
                                                 ((15, 6), (15, 3)), ((15, 3), (15, 0))))],
    ]
    sketch = {"sketch_id": "multiwire-segmented", "name": "多轮廓分段矩形", "plane": "XY",
              "origin": [0, 0, 0], "entities": entities, "constraints": []}
    report, wires = solve_sketch(sketch, return_wires=True)
    assert report["closed_wire_count"] == len(wires) == 2
    assert sorted(len(wire.Edges()) for wire in wires) == [4, 8]
    stock = cq.Solid.makeBox(35, 20, 5, cq.Vector(-5, -5, 0))
    shape = stock
    for wire in wires:
        shape = shape.cut(cq.Solid.extrudeLinear(wire, [], cq.Vector(0, 0, 5)))
    shape = shape.clean()
    step_path = tmp_path / "multiwire-segmented-rectangle-cut.step"
    cq.exporters.export(shape, str(step_path))
    step_shape = cq.importers.importStep(str(step_path)).val()
    assert step_shape.isValid() and len(step_shape.Solids()) == 1

    box = step_shape.BoundingBox()
    project = {
        "id": "multiwire-segmented-rectangle-cut", "name": "多轮廓分段矩形切深", "current_version": 1,
        "created_at": "2026-10-27T00:00:00+00:00", "history": [{"at": "2026-10-27T00:00:00+00:00"}],
        "features": [{"feature_id": "cut-multiwire", "name": "多轮廓矩形切削", "type": "cut",
                      "target_definition_id": "cnc",
                      "parameters": {"sketch_id": "multiwire-segmented", "length": 5, "reverse": False}}],
        "sketches": [sketch],
        "instances": [{"instance_id": "cnc", "definition_id": "cnc", "name": "CNC 件",
                        "pose": {"translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}}],
        "part_definitions": [{"definition_id": "cnc", "name": "CNC 件",
                               "manufacturing": {"process": "cnc"}}],
        "geometry": {
            "exact": {"valid": True, "volume_mm3": step_shape.Volume(), "solid_count": 1},
            "bounding_box": {"min": [box.xmin, box.ymin, box.zmin],
                             "max": [box.xmax, box.ymax, box.zmax]},
            "parts": [{"part_id": "cnc", "feature_ids": ["cut-multiwire"], "name": "CNC 件",
                       "kind": "manufactured", "volume_mm3": step_shape.Volume(), "solid_count": 1,
                       "bbox": {"min": [box.xmin, box.ymin, box.zmin],
                                "max": [box.xmax, box.ymax, box.zmax]}}],
        },
        "drawing_annotations": [{"annotation_id": "multiwire-depth", "feature_id": "cut-multiwire",
                                 "parameter": "length", "kind": "linear", "value": 0.1,
                                 "source_kind": "user_instruction", "source_reference": "多轮廓切深"}],
        "checks": [],
    }

    projections, statuses = _step_dimension_annotations(project, step_shape)

    assert len(projections) == 1, statuses
    assert statuses["multiwire-depth"] == "已唯一映射 1 个同版 STEP 子形状"
    assert projections[0]["subshape_kind"] == "sketch-polygon-cut"
    assert projections[0]["model_size"] == pytest.approx((5, 6), abs=1e-4)
    pdf = create_drawing_pdf(project, step_path, file_record(step_path)["sha256"], 0.2, None, None)
    assert pdf.startswith(b"%PDF-")
    pdf_path = tmp_path / "multiwire-segmented-rectangle-cut.pdf"
    pdf_path.write_bytes(pdf)
    import shutil
    import subprocess
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        text = subprocess.run([pdftotext, "-layout", str(pdf_path), "-"],
                              check=True, capture_output=True, text=True).stdout
        assert "cut-multiwire.length" in "".join(text.split())


@pytest.mark.parametrize("plane", ["XZ", "YZ"])
def test_non_xy_multiwire_cut_and_entity_lengths_map_after_step_merges_collinear_edges(tmp_path, plane):
    from app.sketch_solver import solve_sketch

    axes = {"XZ": ((1, 0, 0), (0, 0, 1), (0, -1, 0)),
            "YZ": ((0, 1, 0), (0, 0, 1), (1, 0, 0))}[plane]
    segments = (((-8, -4), (-2, -4)), ((-2, -4), (-2, 4)),
                ((-2, 4), (-8, 4)), ((-8, 4), (-8, -4)),
                ((2, -4), (5, -4)), ((5, -4), (8, -4)),
                ((8, -4), (8, 4)), ((8, 4), (2, 4)), ((2, 4), (2, -4)))
    entities = [{"entity_id": f"edge-{index}", "type": "line",
                 "start": list(start), "end": list(end)}
                for index, (start, end) in enumerate(segments)]
    constraints = [{"constraint_id": f"fixed-{item['entity_id']}", "kind": "fixed",
                    "entity_ids": [item["entity_id"]]} for item in entities]
    constraints.extend([
        {"constraint_id": "left-bottom-length", "kind": "length",
         "entity_ids": ["edge-0"], "value": 6},
        {"constraint_id": "right-bottom-left-length", "kind": "length",
         "entity_ids": ["edge-4"], "value": 3},
        {"constraint_id": "right-bottom-right-length", "kind": "length",
         "entity_ids": ["edge-5"], "value": 3},
    ])
    sketch = {"sketch_id": "multiwire", "name": f"{plane} 共线分段多轮廓",
              "plane": plane, "origin": [0, 0, 0], "entities": entities,
              "constraints": constraints}
    report, wires = solve_sketch(sketch, return_wires=True)
    assert report["closed_wire_count"] == len(wires) == 2, report
    assert sorted(len(wire.Edges()) for wire in wires) == [4, 5]
    assert len(wires[1].clean().Edges()) == 4

    workplane = cq.Plane(origin=cq.Vector(), xDir=cq.Vector(*axes[0]), normal=cq.Vector(*axes[2]))
    cutters = [cq.Solid.extrudeLinear(wire.moved(workplane.location), [], workplane.zDir * 5)
               for wire in wires]
    stock = cq.Solid.makeBox(20, 20, 20, cq.Vector(-10, -10, -10))
    shape = stock.cut(cq.Compound.makeCompound(cutters)).clean()
    assert shape.isValid() and len(shape.Solids()) == 1
    assert shape.Volume() == pytest.approx(7520, abs=1e-4)
    step_path = tmp_path / f"{plane.lower()}-multiwire-collinear-merge.step"
    cq.exporters.export(shape, str(step_path))
    step_shape = cq.importers.importStep(str(step_path)).val()
    assert step_shape.isValid() and len(step_shape.Solids()) == 1

    merged_bounds = ((2, -5, -4, 8, 0, -4) if plane == "XZ"
                     else (0, 2, -4, 5, 8, -4))
    split_bounds = (((2, -5, -4, 5, 0, -4), (5, -5, -4, 8, 0, -4)) if plane == "XZ"
                    else ((0, 2, -4, 5, 5, -4), (0, 5, -4, 5, 8, -4)))
    planar_faces = [face for face in step_shape.Faces() if face.geomType() == "PLANE"]
    assert sum(face.Area() == pytest.approx(30, abs=1e-4)
               and tuple(getattr(face.BoundingBox(), name) for name in
                         ("xmin", "ymin", "zmin", "xmax", "ymax", "zmax"))
               == pytest.approx(merged_bounds, abs=1e-5) for face in planar_faces) == 1
    for expected in split_bounds:
        assert not any(math.isclose(face.Area(), 15, abs_tol=1e-4)
                       and tuple(getattr(face.BoundingBox(), name) for name in
                                 ("xmin", "ymin", "zmin", "xmax", "ymax", "zmax"))
                       == pytest.approx(expected, abs=1e-5) for face in planar_faces)

    box = step_shape.BoundingBox()
    annotations = [{"annotation_id": "cut-depth", "feature_id": "cut", "parameter": "length",
                    "kind": "linear", "value": 0.1, "source_kind": "user_instruction",
                    "source_reference": f"{plane} 多 wire 切深"}, *[
        {"annotation_id": annotation_id, "sketch_id": "multiwire", "constraint_id": constraint_id,
         "kind": "linear", "value": 0.1, "source_kind": "user_instruction",
         "source_reference": source}
        for annotation_id, constraint_id, source in (
            ("left-bottom", "left-bottom-length", f"{plane} 未分段直边"),
            ("right-bottom-left", "right-bottom-left-length", f"{plane} 合并直边左段"),
            ("right-bottom-right", "right-bottom-right-length", f"{plane} 合并直边右段"),
        )]
    ]
    project = {
        "id": f"{plane.lower()}-multiwire-collinear-merge", "name": f"{plane} 多 wire 共线合并",
        "current_version": 1, "created_at": "2026-10-27T00:00:00+00:00",
        "history": [{"at": "2026-10-27T00:00:00+00:00"}],
        "features": [{"feature_id": "cut", "name": f"{plane} 多 wire 切削", "type": "cut",
                      "target_definition_id": "cnc",
                      "parameters": {"sketch_id": "multiwire", "length": 5, "reverse": False}}],
        "sketches": [sketch],
        "instances": [{"instance_id": "cnc", "definition_id": "cnc", "name": "CNC 件",
                        "pose": {"translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}}],
        "part_definitions": [{"definition_id": "cnc", "name": "CNC 件",
                               "manufacturing": {"process": "cnc"}}],
        "geometry": {
            "exact": {"valid": True, "volume_mm3": step_shape.Volume(), "solid_count": 1},
            "bounding_box": {"min": [box.xmin, box.ymin, box.zmin],
                             "max": [box.xmax, box.ymax, box.zmax]},
            "parts": [{"part_id": "cnc", "feature_ids": ["cut"], "name": "CNC 件",
                       "kind": "manufactured", "volume_mm3": step_shape.Volume(), "solid_count": 1,
                       "bbox": {"min": [box.xmin, box.ymin, box.zmin],
                                "max": [box.xmax, box.ymax, box.zmax]}}],
        },
        "drawing_annotations": annotations, "checks": [],
    }
    projections, statuses = _step_dimension_annotations(project, step_shape)
    assert statuses == {
        "cut-depth": "已唯一映射 1 个同版 STEP 子形状",
        "left-bottom": "已唯一映射 1 个同版 STEP 子形状",
        "right-bottom-left": "仅参数索引：多边形边长不能唯一映射到 STEP 直壁",
        "right-bottom-right": "仅参数索引：多边形边长不能唯一映射到 STEP 直壁",
    }
    by_id = {item["annotation"]["annotation_id"]: item for item in projections}
    assert set(by_id) == {"cut-depth", "left-bottom"}
    assert by_id["cut-depth"]["subshape_kind"] == "sketch-polygon-cut"
    assert len(by_id["cut-depth"]["shape"].Faces()) == 8
    assert by_id["left-bottom"]["subshape_kind"] == "sketch-polygon-line-length"
    assert by_id["left-bottom"]["model_size"] == pytest.approx((5, 6))

    pdf_path = tmp_path / f"{plane.lower()}-multiwire-collinear-merge.pdf"
    pdf_path.write_bytes(create_drawing_pdf(
        project, step_path, file_record(step_path)["sha256"], 0.2, None, None))
    import shutil
    import subprocess
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        text = subprocess.run([pdftotext, "-raw", str(pdf_path), "-"],
                              check=True, capture_output=True, text=True).stdout
        compact = "".join(text.split())
        assert all(f"{plane}{suffix}" in compact
                   for suffix in ("多wire切深", "未分段直边", "合并直边左段", "合并直边右段"))
        assert compact.count("仅参数索引") == 2
        assert "多边形边长不能唯一映射到STEP直壁" in compact


def test_mixed_arc_chord_cut_depth_maps_when_chord_segments_merge_in_step(tmp_path):
    from app.drawing import _sketch_arc_edge_geometry, _sketch_wire_edges_with_merged_lines
    from app.sketch_solver import solve_sketch

    radius, center_y = 3, 5
    start_angle, end_angle = math.radians(30), math.radians(150)
    start = (radius * math.cos(start_angle), center_y + radius * math.sin(start_angle))
    end = (radius * math.cos(end_angle), center_y + radius * math.sin(end_angle))
    middle = ((start[0] + end[0]) / 2, (start[1] + end[1]) / 2)
    sketch = {
        "sketch_id": "mixed-segmented", "name": "分段弦混合轮廓", "plane": "XY", "origin": [0, 0, 0],
        "entities": [
            authored_arc({"entity_id": "arc", "type": "arc", "start": list(start),
             "through": [0, center_y + radius], "end": list(end)}),
            {"entity_id": "chord-a", "type": "line", "start": list(end), "end": list(middle)},
            {"entity_id": "chord-b", "type": "line", "start": list(middle), "end": list(start)},
            {"entity_id": "hole", "type": "circle", "center": [12, 5], "radius": 1},
        ],
        "constraints": [],
    }
    report, wires = solve_sketch(sketch, return_wires=True)
    assert report["closed_wire_count"] == len(wires) == 2
    assert [len(wire.Edges()) for wire in wires] == [3, 1]
    mapped_edges = [_sketch_wire_edges_with_merged_lines(wire) for wire in wires]
    assert [len(edges) for edges in mapped_edges] == [2, 1]
    assert [edge.geomType() for edge in mapped_edges[0]] == ["CIRCLE", "LINE"]
    assert sum(abs(_sketch_arc_edge_geometry(edge)[4]) for edge in mapped_edges[0]
               if edge.geomType() == "CIRCLE") == pytest.approx(math.radians(120), abs=1e-7)

    stock = cq.Solid.makeBox(32, 20, 5, cq.Vector(-10, -5, 0))
    shape = stock
    for wire in wires:
        shape = shape.cut(cq.Solid.extrudeLinear(wire, [], cq.Vector(0, 0, 5)))
    shape = shape.clean()
    step_path = tmp_path / "mixed-arc-split-chord.step"
    cq.exporters.export(shape, str(step_path))
    step_shape = cq.importers.importStep(str(step_path)).val()
    assert step_shape.isValid() and len(step_shape.Solids()) == 1

    box = step_shape.BoundingBox()
    feature = {"feature_id": "cut-mixed", "name": "弧线与分段弦切削", "type": "cut",
               "target_definition_id": "cnc",
               "parameters": {"sketch_id": "mixed-segmented", "length": 5, "reverse": False}}
    project = {
        "id": "mixed-segmented-chord", "name": "混合轮廓分段弦切深", "current_version": 1,
        "created_at": "2026-10-27T00:00:00+00:00", "history": [{"at": "2026-10-27T00:00:00+00:00"}],
        "features": [feature], "sketches": [sketch],
        "instances": [{"instance_id": "cnc", "definition_id": "cnc", "name": "CNC 件",
                        "pose": {"translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}}],
        "part_definitions": [{"definition_id": "cnc", "name": "CNC 件",
                               "manufacturing": {"process": "cnc"}}],
        "geometry": {
            "exact": {"valid": True, "volume_mm3": step_shape.Volume(), "solid_count": 1},
            "bounding_box": {"min": [box.xmin, box.ymin, box.zmin],
                             "max": [box.xmax, box.ymax, box.zmax]},
            "parts": [{"part_id": "cnc", "feature_ids": ["cut-mixed"], "name": "CNC 件",
                       "kind": "manufactured", "volume_mm3": step_shape.Volume(), "solid_count": 1,
                       "bbox": {"min": [box.xmin, box.ymin, box.zmin],
                                "max": [box.xmax, box.ymax, box.zmax]}}],
        },
        "drawing_annotations": [{"annotation_id": "mixed-depth", "feature_id": "cut-mixed",
                                 "parameter": "length", "kind": "linear", "value": 0.1,
                                 "source_kind": "user_instruction", "source_reference": "混合轮廓切深"}],
        "checks": [],
    }

    projections, statuses = _step_dimension_annotations(project, step_shape)

    assert len(projections) == 1, statuses
    assert statuses["mixed-depth"] == "已唯一映射 1 个同版 STEP 子形状"
    assert projections[0]["subshape_kind"] == "sketch-multiwire-cut"
    assert projections[0]["model_size"] == pytest.approx((5, 4), abs=1e-4)
    pdf = create_drawing_pdf(project, step_path, file_record(step_path)["sha256"], 0.2, None, None)
    assert pdf.startswith(b"%PDF-")
    pdf_path = tmp_path / "mixed-arc-split-chord.pdf"
    pdf_path.write_bytes(pdf)
    import shutil
    import subprocess
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        text = subprocess.run([pdftotext, "-layout", str(pdf_path), "-"],
                              check=True, capture_output=True, text=True).stdout
        compact = "".join(text.split())
        assert "cut-mixed.length" in compact
        assert "已唯一映射1个同版" in compact and "STEP子形状" in compact


@pytest.mark.parametrize("reverse_b", [False, True])
def test_duplicate_rectangle_profiles_do_not_double_claim_step_walls(tmp_path, reverse_b):
    from app.sketch_solver import solve_sketch

    points = ((0, 0), (10, 0), (10, 6), (0, 6))
    sketches, wires = [], []
    for suffix in ("a", "b"):
        if suffix == "a":
            entities = [{"entity_id": f"a-{index}", "type": "line",
                         "start": list(points[index]), "end": list(points[(index + 1) % 4])}
                        for index in range(4)]
            bottom, opposite, right = "a-0", "a-2", "a-1"
            bottom_length = 10
        else:
            segments = (((0, 0), (5, 0)), ((5, 0), (10, 0)),
                        ((10, 0), (10, 3)), ((10, 3), (10, 6)),
                        ((10, 6), (5, 6)), ((5, 6), (0, 6)),
                        ((0, 6), (0, 3)), ((0, 3), (0, 0)))
            entities = [{"entity_id": f"b-{index}", "type": "line",
                         "start": list(start), "end": list(end)}
                        for index, (start, end) in enumerate(segments)]
            bottom, opposite, right = "b-1", "b-4", "b-2"
            bottom_length = 5
        sketch = {
            "sketch_id": f"rectangle-{suffix}", "name": f"矩形 {suffix}", "plane": "XY",
            "origin": [0, 0, 5 if suffix == "b" and reverse_b else 0],
            "entities": entities, "constraints": [
                {"constraint_id": f"{suffix}-bottom-length", "kind": "length",
                 "entity_ids": [bottom], "value": bottom_length},
                {"constraint_id": f"{suffix}-height", "kind": "distance",
                 "entity_ids": [bottom, opposite], "positions": [0.5, 0.5], "value": 6},
                {"constraint_id": f"{suffix}-orientation", "kind": "orientation",
                 "entity_ids": [bottom], "value": 0},
                {"constraint_id": f"{suffix}-corner", "kind": "angle",
                 "entity_ids": [bottom, right], "value": -90},
            ],
        }
        report, found = solve_sketch(sketch, return_wires=True)
        assert report["closed_wire_count"] == len(found) == 1, report
        sketches.append(sketch)
        wires.append(found[0])

    stock = cq.Solid.makeBox(30, 20, 5, cq.Vector(-5, -5, 0))
    cutter_a = cq.Solid.extrudeLinear(wires[0], [], cq.Vector(0, 0, 5))
    cutter_b = cq.Solid.extrudeLinear(wires[1], [], cq.Vector(0, 0, -5 if reverse_b else 5))
    if reverse_b:
        cutter_b = cutter_b.translate((0, 0, 5))
    shape = stock.cut(cutter_a).cut(cutter_b).clean()
    step_path = tmp_path / "duplicate-rectangle-profiles.step"
    cq.exporters.export(shape, str(step_path))
    step_shape = cq.importers.importStep(str(step_path)).val()
    assert step_shape.isValid() and len(step_shape.Solids()) == 1
    box = step_shape.BoundingBox()
    features = [{"feature_id": f"cut-{suffix}", "name": f"矩形切削 {suffix}", "type": "cut",
                 "target_definition_id": "cnc",
                 "parameters": {"sketch_id": f"rectangle-{suffix}", "length": 5,
                                "reverse": reverse_b and suffix == "b"}}
                for suffix in ("a", "b")]
    project = {
        "id": "duplicate-rectangle-profiles", "name": "重复矩形来源", "current_version": 1,
        "created_at": "2026-10-27T00:00:00+00:00", "history": [{"at": "2026-10-27T00:00:00+00:00"}],
        "features": features, "sketches": sketches,
        "instances": [{"instance_id": "cnc", "definition_id": "cnc", "name": "CNC 件",
                        "pose": {"translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}}],
        "part_definitions": [{"definition_id": "cnc", "name": "CNC 件",
                               "manufacturing": {"process": "cnc"}}],
        "geometry": {
            "exact": {"valid": True, "volume_mm3": step_shape.Volume(), "solid_count": 1},
            "bounding_box": {"min": [box.xmin, box.ymin, box.zmin],
                             "max": [box.xmax, box.ymax, box.zmax]},
            "parts": [{"part_id": "cnc", "feature_ids": ["cut-a", "cut-b"], "name": "CNC 件",
                       "kind": "manufactured", "volume_mm3": step_shape.Volume(), "solid_count": 1,
                       "bbox": {"min": [box.xmin, box.ymin, box.zmin],
                                "max": [box.xmax, box.ymax, box.zmax]}}],
        },
        "drawing_annotations": [
            *[{"annotation_id": f"depth-{suffix}", "feature_id": f"cut-{suffix}", "parameter": "length",
               "kind": "linear", "value": 0.1, "source_kind": "user_instruction",
               "source_reference": f"{suffix} 矩形切深"} for suffix in ("a", "b")],
            *[{"annotation_id": f"{kind}-{suffix}", "sketch_id": f"rectangle-{suffix}",
               "constraint_id": f"{suffix}-{constraint}", "kind": annotation_kind,
               "value": 1 if annotation_kind == "angular" else 0.1,
               "source_kind": "user_instruction", "source_reference": f"{suffix} {label}"}
              for suffix in ("a", "b")
              for kind, constraint, annotation_kind, label in (
                  ("length", "bottom-length", "linear", "矩形边长"),
                  ("distance", "height", "linear", "矩形高度"),
                  ("orientation", "orientation", "angular", "矩形方向"),
                  ("angle", "corner", "angular", "矩形夹角"),
              )],
        ],
        "checks": [],
    }

    projections, statuses = _step_dimension_annotations(project, step_shape)

    assert projections == [], statuses
    assert len(statuses) == 10
    assert all(status.startswith("仅参数索引：不同草图引用同一 STEP") for status in statuses.values())
    pdf = create_drawing_pdf(project, step_path, file_record(step_path)["sha256"], 0.2, None, None)
    assert pdf.startswith(b"%PDF-")
    pdf_path = tmp_path / "duplicate-rectangle-profiles-source-only.pdf"
    pdf_path.write_bytes(pdf)
    import shutil
    import subprocess
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        text = subprocess.run([pdftotext, "-layout", str(pdf_path), "-"],
                              check=True, capture_output=True, text=True).stdout
        compact = "".join(text.split())
        assert all(f"cut-{suffix}.length" in compact for suffix in ("a", "b"))
        assert compact.count("仅参数索引") >= 10


def test_polygon_edge_length_annotation_uses_entity_id_when_sides_share_a_length():
    height = 7 * math.sqrt(3) / 2
    points = [(-3.5, 0), (3.5, 0), (0, height)]
    wire = cq.Wire.combine([
        cq.Edge.makeLine(cq.Vector(*points[index], 0), cq.Vector(*points[(index + 1) % 3], 0))
        for index in range(3)
    ])[0]
    cutter = cq.Solid.extrudeLinear(wire, [], cq.Vector(0, 0, 10)).translate((0, 0, -5))
    stock = cq.Solid.makeBox(30, 30, 10, cq.Vector(-15, -15, -5))
    shape = stock.cut(cutter).clean()
    solid = shape.Solids()[0]
    entities = [{"entity_id": f"side-{index}", "type": "line",
                 "start": list(points[index]), "end": list(points[(index + 1) % 3])}
                for index in range(3)]
    project = {
        "current_version": 1,
        "features": [{"feature_id": "triangle-cut", "name": "等边三角切口", "type": "cut",
                      "target_definition_id": "cnc-definition",
                      "parameters": {"sketch_id": "triangle-sketch", "length": 10, "reverse": False}}],
        "sketches": [{"sketch_id": "triangle-sketch", "name": "等边三角切口", "plane": "XY",
                       "origin": [0, 0, -5], "entities": entities, "constraints": [
                           {"constraint_id": "side-length", "kind": "length",
                            "entity_ids": ["side-0"], "value": 7}]}],
        "instances": [{"instance_id": "cnc-1", "definition_id": "cnc-definition",
                       "pose": {"translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}}],
        "part_definitions": [{"definition_id": "cnc-definition", "manufacturing": {"process": "cnc"}}],
        "geometry": {"parts": [{"part_id": "cnc-1", "feature_ids": ["triangle-cut"],
            "name": "CNC 件", "kind": "manufactured", "bbox": {
                "min": [-15, -15, -5], "max": [15, 15, 5]},
            "volume_mm3": solid.Volume(), "solid_count": 1}]},
        "drawing_annotations": [{"annotation_id": "ambiguous-side-length", "sketch_id": "triangle-sketch",
            "constraint_id": "side-length", "kind": "linear", "value": 0.1,
            "source_kind": "user_instruction", "source_reference": "测试尺寸"}],
    }

    projections, statuses = _step_dimension_annotations(project, shape)

    assert len(projections) == 1
    assert projections[0]["subshape_kind"] == "sketch-polygon-line-length"
    assert statuses["ambiguous-side-length"] == "已唯一映射 1 个同版 STEP 子形状"


def test_polygon_angle_annotation_maps_unique_step_walls_and_vertex():
    stock = cq.Solid.makeBox(30, 30, 10, cq.Vector(-15, -15, -5))
    entities = [
        {"entity_id": "bottom", "type": "line", "start": [-3, 0], "end": [3, 0]},
        {"entity_id": "right", "type": "line", "start": [3, 0], "end": [3, 6]},
        {"entity_id": "slope", "type": "line", "start": [3, 6], "end": [-3, 0]},
    ]
    sketch = {"sketch_id": "angle-sketch", "name": "直角三角轮廓", "plane": "XY",
              "origin": [0, 0, -5], "entities": entities, "constraints": [
                  {"constraint_id": "bottom-length", "kind": "length",
                   "entity_ids": ["bottom"], "value": 7},
                  {"constraint_id": "right-angle", "kind": "angle",
                   "entity_ids": ["bottom", "right"], "value": -90},
                  {"constraint_id": "bottom-right-join", "kind": "coincident",
                   "entity_ids": ["bottom", "right"]},
                  {"constraint_id": "right-slope-join", "kind": "coincident",
                   "entity_ids": ["right", "slope"]},
                  {"constraint_id": "slope-bottom-join", "kind": "coincident",
                   "entity_ids": ["slope", "bottom"]},
                  {"constraint_id": "polygon-position", "kind": "distance",
                   "entity_ids": ["bottom", "right"], "positions": [0.5, 0.5], "value": 4.5},
                  {"constraint_id": "bottom-orientation", "kind": "orientation",
                   "entity_ids": ["bottom"], "value": 30}]}
    from app.sketch_solver import solve_sketch
    report, wires, entity_edges = solve_sketch(sketch, return_entity_edges=True)
    assert report["closed_wire_count"] == 1
    assert not math.isclose(entity_edges["bottom"].Length(), 6, rel_tol=1e-7, abs_tol=1e-4)
    assert entity_edges["bottom"].Length() == pytest.approx(7, abs=1e-4)
    cutter = cq.Solid.extrudeLinear(wires[0], [], cq.Vector(0, 0, 10)).translate((0, 0, -5))
    shape = stock.cut(cutter).clean()
    solid = shape.Solids()[0]
    project = {
        "current_version": 1,
        "features": [{"feature_id": "angle-cut", "name": "直角三角切口", "type": "cut",
                      "target_definition_id": "cnc-definition",
                      "parameters": {"sketch_id": "angle-sketch", "length": 10, "reverse": False}}],
        "sketches": [sketch],
        "instances": [{"instance_id": "cnc-1", "definition_id": "cnc-definition",
                       "pose": {"translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}}],
        "part_definitions": [{"definition_id": "cnc-definition", "manufacturing": {"process": "cnc"}}],
        "geometry": {"parts": [{"part_id": "cnc-1", "feature_ids": ["angle-cut"],
            "name": "CNC 件", "kind": "manufactured", "bbox": {
                "min": [-15, -15, -5], "max": [15, 15, 5]},
            "volume_mm3": solid.Volume(), "solid_count": 1}]},
        "drawing_annotations": [
            {"annotation_id": "triangle-angle", "sketch_id": "angle-sketch",
             "constraint_id": "right-angle", "kind": "angular", "value": 1,
             "source_kind": "user_instruction", "source_reference": "测试尺寸"},
            {"annotation_id": "triangle-bottom-length", "sketch_id": "angle-sketch",
             "constraint_id": "bottom-length", "kind": "linear", "value": 0.1,
             "source_kind": "user_instruction", "source_reference": "测试尺寸"},
            {"annotation_id": "triangle-position", "sketch_id": "angle-sketch",
             "constraint_id": "polygon-position", "kind": "linear", "value": 0.1,
             "source_kind": "user_instruction", "source_reference": "测试尺寸"},
            {"annotation_id": "triangle-orientation", "sketch_id": "angle-sketch",
             "constraint_id": "bottom-orientation", "kind": "angular", "value": 1,
             "source_kind": "user_instruction", "source_reference": "测试尺寸"},
        ],
    }

    projections, statuses = _step_dimension_annotations(project, shape)

    assert len(projections) == 4, statuses
    angle_projection = next(item for item in projections
                            if item["annotation"]["annotation_id"] == "triangle-angle")
    length_projection = next(item for item in projections
                              if item["annotation"]["annotation_id"] == "triangle-bottom-length")
    distance_projection = next(item for item in projections
                               if item["annotation"]["annotation_id"] == "triangle-position")
    orientation_projection = next(item for item in projections
                                  if item["annotation"]["annotation_id"] == "triangle-orientation")
    assert angle_projection["subshape_kind"] == "sketch-polygon-angle"
    assert angle_projection["angle_geometry"][3] == pytest.approx(90)
    assert length_projection["subshape_kind"] == "sketch-polygon-line-length"
    assert length_projection["model_size"][0] == pytest.approx(10, abs=1e-4)
    assert distance_projection["subshape_kind"] == "sketch-polygon-distance"
    assert math.dist(*distance_projection["constraint_points"]) == pytest.approx(4.5, abs=1e-4)
    assert orientation_projection["subshape_kind"] == "sketch-polygon-orientation"
    assert orientation_projection["orientation_geometry"][4] == pytest.approx(math.radians(30))
    assert statuses["triangle-angle"] == "已唯一映射 1 个同版 STEP 子形状"
    assert statuses["triangle-position"] == "已唯一映射 1 个同版 STEP 子形状"
    assert statuses["triangle-orientation"] == "已唯一映射 1 个同版 STEP 子形状"
    fig = _draw_step_dimension_page(angle_projection, _font(), project, "a" * 64)
    try:
        fig.canvas.draw()
        labels = [item.get_text() for item in fig.axes[0].texts]
        assert "90° ±1°" in labels
    finally:
        plt.close(fig)
    distance_fig = _draw_step_dimension_page(distance_projection, _font(), project, "a" * 64)
    try:
        distance_fig.canvas.draw()
        labels = [item.get_text() for item in distance_fig.axes[0].texts]
        assert "4.5 ±0.1 mm" in labels
        assert any(item.get_text() == "" and item.arrow_patch is not None
                   for item in distance_fig.axes[0].texts)
    finally:
        plt.close(distance_fig)
    orientation_fig = _draw_step_dimension_page(orientation_projection, _font(), project, "a" * 64)
    try:
        orientation_fig.canvas.draw()
        labels = [item.get_text() for item in orientation_fig.axes[0].texts]
        assert "30° ±1°" in labels
    finally:
        plt.close(orientation_fig)


def test_capsule_sketch_cut_maps_unique_step_faces_and_rejects_duplicate_profiles(tmp_path):
    stock = cq.Solid.makeBox(40, 30, 10, cq.Vector(-20, -15, -5))
    point = lambda x, y: cq.Vector(x, y, 0)
    wire = cq.Wire.combine([
        cq.Edge.makeLine(point(-6, 3), point(6, 3)),
        cq.Edge.makeThreePointArc(point(6, 3), point(9, 0), point(6, -3)),
        cq.Edge.makeLine(point(6, -3), point(-6, -3)),
        cq.Edge.makeThreePointArc(point(-6, -3), point(-9, 0), point(-6, 3)),
    ])[0]
    cutter = cq.Solid.extrudeLinear(wire, [], cq.Vector(0, 0, 10)).translate((0, 0, -5))
    shape = stock.cut(cutter).clean()
    solid = shape.Solids()[0]
    entities = [
        {"entity_id": "top", "type": "line", "start": [-6, 3], "end": [6, 3]},
        authored_arc({"entity_id": "right", "type": "arc", "start": [6, 3], "through": [9, 0], "end": [6, -3]}),
        {"entity_id": "bottom", "type": "line", "start": [6, -3], "end": [-6, -3]},
        authored_arc({"entity_id": "left", "type": "arc", "start": [-6, -3], "through": [-9, 0], "end": [-6, 3]}),
    ]
    features = [{"feature_id": "capsule-cut", "name": "胶囊槽", "type": "cut",
                 "target_definition_id": "cnc-definition",
                 "parameters": {"sketch_id": "capsule-sketch", "length": 10, "reverse": False}}]
    sketches = [{"sketch_id": "capsule-sketch", "name": "带约束胶囊槽", "plane": "XY", "origin": [0, 0, -5],
                 "entities": [dict(item) for item in entities], "constraints": [
                     {"constraint_id": "top-length", "kind": "length", "entity_ids": ["top"], "value": 12},
                     {"constraint_id": "right-radius", "kind": "radius", "entity_ids": ["right"], "value": 3},
                     {"constraint_id": "left-radius", "kind": "radius", "entity_ids": ["left"], "value": 3},
                     {"constraint_id": "join-right", "kind": "coincident", "entity_ids": ["top", "right"]},
                     {"constraint_id": "join-bottom", "kind": "coincident", "entity_ids": ["right", "bottom"]},
                     {"constraint_id": "join-left", "kind": "coincident", "entity_ids": ["bottom", "left"]},
                     {"constraint_id": "join-top", "kind": "coincident", "entity_ids": ["left", "top"]},
                 ]}]
    project = {
        "current_version": 1,
        "features": features,
        "sketches": sketches,
        "instances": [{"instance_id": "cnc-1", "definition_id": "cnc-definition",
                       "pose": {"translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}}],
        "part_definitions": [{"definition_id": "cnc-definition", "manufacturing": {"process": "cnc"}}],
        "geometry": {"parts": [{"part_id": "cnc-1", "feature_ids": ["capsule-cut"],
            "name": "CNC 件", "kind": "manufactured", "bbox": {
                "min": [-20, -15, -5], "max": [20, 15, 5]},
            "volume_mm3": solid.Volume(), "solid_count": 1}]},
        "drawing_annotations": [{"annotation_id": "capsule-length", "feature_id": "capsule-cut",
            "parameter": "length", "kind": "linear", "value": 0.1,
            "source_kind": "user_instruction", "source_reference": "测试尺寸"}],
    }
    projections, statuses = _step_dimension_annotations(project, shape)

    assert len(projections) == 1, statuses
    assert projections[0]["subshape_kind"] == "sketch-capsule-cut"
    assert projections[0]["model_size"] == pytest.approx((10, 6))
    assert {face.geomType() for face in projections[0]["shape"].Faces()} == {"CYLINDER", "PLANE"}
    assert statuses["capsule-length"] == "已唯一映射 1 个同版 STEP 子形状"
    fig = _draw_step_dimension_page(projections[0], _font(), project, "a" * 64)
    try:
        fig.canvas.draw()
        labels = [item.get_text() for item in fig.axes[0].texts]
        assert "胶囊槽.length 10 ±0.1 mm" in labels
        assert "STEP 切削宽度 6 mm" in labels
    finally:
        plt.close(fig)

    duplicate = {**features[0], "feature_id": "capsule-cut-copy",
                 "parameters": {**features[0]["parameters"], "sketch_id": "capsule-sketch-copy"}}
    duplicate_sketch = {**sketches[0], "sketch_id": "capsule-sketch-copy",
                        "entities": [dict(item) for item in entities]}
    project["features"].append(duplicate)
    project["sketches"].append(duplicate_sketch)
    project["geometry"]["parts"][0]["feature_ids"].append("capsule-cut-copy")
    projections, statuses = _step_dimension_annotations(project, shape)
    assert projections == []
    assert statuses["capsule-length"] == "仅参数索引：不同草图引用同一 STEP 双弧轮廓侧壁"

    from app.cad import _pose_location
    q = math.sin(math.pi / 12) / math.sqrt(2)
    pose = {"translation_mm": [45, 20, 12], "rotation_xyzw": [q, q, 0, math.cos(math.pi / 12)]}
    tilted = solid.moved(_pose_location(pose))
    path = tmp_path / "tilted-capsule-cut.step"
    cq.exporters.export(tilted, str(path))
    tilted_step = cq.importers.importStep(str(path)).val()
    box = tilted.BoundingBox()
    project["features"] = features[:1]
    project["sketches"] = sketches[:1]
    project["instances"] = [{"instance_id": "cnc-tilted", "definition_id": "cnc-definition",
                             "name": "倾斜 CNC 件", "pose": pose}]
    project["geometry"]["parts"] = [{**project["geometry"]["parts"][0], "part_id": "cnc-tilted",
        "feature_ids": ["capsule-cut"], "bbox": {"min": [box.xmin, box.ymin, box.zmin],
                                                    "max": [box.xmax, box.ymax, box.zmax]}}]
    projections, statuses = _step_dimension_annotations(project, tilted_step)
    assert len(projections) == 1, statuses
    assert statuses["capsule-length"] == "已唯一映射 1 个同版 STEP 子形状"
    assert projections[0]["subshape_kind"] == "sketch-capsule-cut"
    assert projections[0]["view_name"].startswith("零件局部坐标 / ")
    assert projections[0]["model_size"] == pytest.approx((10, 6))
    figure = _draw_step_dimension_page(projections[0], _font(), project, file_record(path)["sha256"])
    try:
        figure.canvas.draw()
        labels = [item.get_text() for item in figure.axes[0].texts]
        assert "胶囊槽.length 10 ±0.1 mm" in labels
        assert "STEP 切削宽度 6 mm" in labels
        figure.savefig(tmp_path / "tilted-capsule-cut.pdf")
    finally:
        plt.close(figure)


def test_cnc_counterbore_dimensions_map_to_unique_step_cylinder_faces(tmp_path):
    import shutil
    import subprocess

    stock = cq.Solid.makeBox(50, 40, 20, cq.Vector(10, 20, 30))
    drill = cq.Solid.makeCylinder(2, 12.001, cq.Vector(20, 30, 38))
    counterbore = cq.Solid.makeCylinder(5, 4.001, cq.Vector(20, 30, 46))
    step_path = tmp_path / "counterbore.step"
    cq.exporters.export(stock.cut(drill.fuse(counterbore).clean()).clean(), str(step_path))
    step_shape = cq.importers.importStep(str(step_path)).val()
    source_step_shape = step_shape.copy()
    solid = step_shape.Solids()[0]
    part = {
        "part_id": "cnc-1", "feature_ids": ["counterbore"], "name": "CNC 件",
        "kind": "manufactured", "bbox": {
            "min": [10, 20, 30], "max": [60, 60, 50],
        }, "local_bbox": {"min": [10, 20, 30], "max": [60, 60, 50]},
        "volume_mm3": solid.Volume(), "solid_count": 1,
    }
    feature = {
        "feature_id": "counterbore", "name": "安装沉孔", "type": "counterbore",
        "target_definition_id": "cnc-definition",
        "parameters": {"x": 10, "y": 10, "hole_diameter": 4, "depth": 12,
                       "counterbore_diameter": 10, "counterbore_depth": 4},
    }
    annotations = [{
        "annotation_id": f"counterbore-{parameter}", "feature_id": "counterbore",
        "parameter": parameter, "kind": "linear", "value": 0.1,
        "source_kind": "user_instruction", "source_reference": "测试尺寸",
    } for parameter in ("hole_diameter", "counterbore_diameter", "counterbore_depth", "depth", "x", "y")]
    project = {
        "id": "counterbore-position-test", "name": "沉孔定位测试",
        "created_at": "2026-10-27T00:00:00+00:00",
        "current_version": 2, "features": [feature],
        "history": [{"at": "2026-10-27T00:00:00+00:00"}],
        "instances": [{"instance_id": "cnc-1", "definition_id": "cnc-definition", "name": "CNC 件",
            "pose": {"translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}}],
        "part_definitions": [{"definition_id": "cnc-definition", "name": "CNC 件",
            "manufacturing": {"process": "cnc"}}],
        "geometry": {"parts": [part]}, "drawing_annotations": annotations,
    }
    box = step_shape.BoundingBox()
    project["geometry"].update({
        "bounding_box": {"min": [box.xmin, box.ymin, box.zmin],
                         "max": [box.xmax, box.ymax, box.zmax]},
        "exact": {"valid": True, "solid_count": 1, "volume_mm3": solid.Volume()},
    })

    projections, statuses = _step_dimension_annotations(project, step_shape)

    assert [item["axis"] for item in projections] == [1, 1, 0, 0, 0, 0]
    assert [item["model_size"] for item in projections] == [
        (8, 4), (4, 10), (4, 10), (12, 10), (50, 40), (50, 40)]
    assert all(item["subshape_kind"] == "counterbore-cylinder" for item in projections[:3])
    assert projections[3]["subshape_kind"] == "counterbore-depth"
    assert [item["subshape_kind"] for item in projections[4:]] == [
        "counterbore-x-position", "counterbore-y-position"]
    assert projections[4]["constraint_points"][0] == pytest.approx((10, 30))
    assert projections[4]["constraint_points"][1] == pytest.approx((20, 30))
    assert projections[5]["constraint_points"][0] == pytest.approx((20, 20))
    assert projections[5]["constraint_points"][1] == pytest.approx((20, 30))
    assert all(face.geomType() == "CYLINDER" for item in projections[:3] for face in item["shape"].Faces())
    assert all(face.geomType() == "CYLINDER" for face in projections[3]["shape"].Faces())
    assert set(statuses.values()) == {"已唯一映射 1 个同版 STEP 子形状"}
    fig = _draw_step_dimension_page(projections[3], _font(), project, "a" * 64)
    try:
        pdf_path = tmp_path / "counterbore-depth-projection.pdf"
        fig.savefig(pdf_path)
        assert pdf_path.read_bytes().startswith(b"%PDF-")
    finally:
        plt.close(fig)
    pdf_path.write_bytes(create_drawing_pdf(
        project, step_path, file_record(step_path)["sha256"], 0.2, None, None))
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        text = subprocess.run([pdftotext, "-raw", str(pdf_path), "-"],
                              check=True, capture_output=True, text=True).stdout
        compact = "".join(text.split())
        assert "安装沉孔.x" in compact and "安装沉孔.y" in compact
        assert "10±0.1mm" in compact
        assert compact.count("已唯一映射1个同版") == 6

    duplicate = {**feature, "feature_id": "counterbore-copy"}
    duplicate_project = {**project, "features": [feature, duplicate],
                         "geometry": {**project["geometry"], "parts": [{
                             **part, "feature_ids": ["counterbore", "counterbore-copy"]}]}}
    duplicate_projections, duplicate_statuses = _step_dimension_annotations(
        duplicate_project, source_step_shape)
    assert duplicate_projections == []
    assert duplicate_statuses["counterbore-x"] == "仅参数索引：多个沉孔特征对应同一 STEP 圆柱面"
    assert duplicate_statuses["counterbore-y"] == "仅参数索引：多个沉孔特征对应同一 STEP 圆柱面"
    duplicate_pdf = tmp_path / "duplicate-counterbore-position-source-only.pdf"
    duplicate_pdf.write_bytes(create_drawing_pdf(
        duplicate_project, step_path, file_record(step_path)["sha256"], 0.2, None, None))
    if pdftotext:
        duplicate_text = subprocess.run([pdftotext, "-raw", str(duplicate_pdf), "-"],
                                        check=True, capture_output=True, text=True).stdout
        duplicate_compact = "".join(duplicate_text.split())
        assert "counterbore.x" in duplicate_compact and "counterbore.y" in duplicate_compact
        assert duplicate_compact.count("多个沉孔特征对应同一STEP圆柱面") == 6

    project["instances"][0]["pose"] = {
        "translation_mm": [100, 200, 5],
        "rotation_xyzw": [0, 0, math.sin(math.pi / 8), math.cos(math.pi / 8)],
    }
    step_shape = step_shape.rotate((0, 0, 0), (0, 0, 1), 45).translate((100, 200, 5))
    rotated = step_shape.Solids()[0]
    box = rotated.BoundingBox()
    part["bbox"] = {"min": [box.xmin, box.ymin, box.zmin],
                    "max": [box.xmax, box.ymax, box.zmax]}
    projections, statuses = _step_dimension_annotations(project, step_shape)
    assert len(projections) == 6
    assert [item["model_size"] for item in projections] == [
        (8, 4), (4, 10), (4, 10), (12, 10), (50, 40), (50, 40)]
    assert all(item["subshape_kind"] == "counterbore-cylinder" for item in projections[:3])
    assert projections[3]["subshape_kind"] == "counterbore-depth"
    assert projections[4]["constraint_points"][0] == pytest.approx((10, 30))
    assert projections[4]["constraint_points"][1] == pytest.approx((20, 30))
    assert projections[5]["constraint_points"][0] == pytest.approx((20, 20))
    assert projections[5]["constraint_points"][1] == pytest.approx((20, 30))
    assert set(statuses.values()) == {"已唯一映射 1 个同版 STEP 子形状"}
    fig = _draw_step_dimension_page(projections[3], _font(), project, "a" * 64)
    try:
        fig.canvas.draw()
        assert any(item.get_text() == "安装沉孔.深度 12 ±0.1 mm" for item in fig.axes[0].texts)
    finally:
        plt.close(fig)

    from app.cad import _pose_location
    pose = {"translation_mm": [100, 200, 5],
            "rotation_xyzw": [math.sin(math.pi / 12) / math.sqrt(2),
                              math.sin(math.pi / 12) / math.sqrt(2), 0, math.cos(math.pi / 12)]}
    project["instances"][0]["pose"] = pose
    step_shape = source_step_shape.moved(_pose_location(pose))
    tilted = step_shape.Solids()[0]
    box = tilted.BoundingBox()
    part["bbox"] = {"min": [box.xmin, box.ymin, box.zmin],
                    "max": [box.xmax, box.ymax, box.zmax]}
    projections, statuses = _step_dimension_annotations(project, step_shape)
    assert len(projections) == 6, statuses
    assert [item["model_size"] for item in projections] == [
        (8, 4), (4, 10), (4, 10), (12, 10), (50, 40), (50, 40)]
    assert all(item["subshape_kind"] == "counterbore-cylinder" for item in projections[:3])
    assert projections[3]["subshape_kind"] == "counterbore-depth"
    assert projections[4]["constraint_points"][0] == pytest.approx((10, 30))
    assert projections[4]["constraint_points"][1] == pytest.approx((20, 30))
    assert projections[5]["constraint_points"][0] == pytest.approx((20, 20))
    assert projections[5]["constraint_points"][1] == pytest.approx((20, 30))
    assert set(statuses.values()) == {"已唯一映射 1 个同版 STEP 子形状"}
    fig = _draw_step_dimension_page(projections[3], _font(), project, "a" * 64)
    try:
        fig.canvas.draw()
        labels = [item.get_text() for item in fig.axes[0].texts]
        assert "安装沉孔.深度 12 ±0.1 mm" in labels
        fig.savefig(tmp_path / "tilted-counterbore-depth.png")
    finally:
        plt.close(fig)

    duplicate = {**feature, "feature_id": "counterbore-copy"}
    ambiguous = {**project, "features": [feature, duplicate],
                 "geometry": {"parts": [{**part, "feature_ids": ["counterbore", "counterbore-copy"]}]}}
    projections, statuses = _step_dimension_annotations(ambiguous, step_shape)
    assert projections == []
    assert statuses["counterbore-hole_diameter"] == "仅参数索引：多个沉孔特征对应同一 STEP 圆柱面"
    assert statuses["counterbore-x"] == "仅参数索引：多个沉孔特征对应同一 STEP 圆柱面"
    assert statuses["counterbore-y"] == "仅参数索引：多个沉孔特征对应同一 STEP 圆柱面"

    through_drill = cq.Solid.makeCylinder(2, 20.001, cq.Vector(20, 30, 30))
    through_counterbore = cq.Solid.makeCylinder(5, 4.001, cq.Vector(20, 30, 46))
    through_step_path = tmp_path / "through-counterbore.step"
    cq.exporters.export(stock.cut(through_drill.fuse(through_counterbore).clean()).clean(),
                        str(through_step_path))
    through_step = cq.importers.importStep(str(through_step_path)).val()
    through_solid = through_step.Solids()[0]
    through_box = through_solid.BoundingBox()
    assert len(through_step.Solids()) == 1 and through_solid.isValid()
    through_feature = {**feature, "parameters": {**feature["parameters"], "depth": 20}}
    through_part = {**part, "bbox": {"min": [through_box.xmin, through_box.ymin, through_box.zmin],
                                     "max": [through_box.xmax, through_box.ymax, through_box.zmax]},
                    "volume_mm3": through_solid.Volume()}
    through_project = {**project, "features": [through_feature],
                       "instances": [{"instance_id": "cnc-1", "definition_id": "cnc-definition",
                           "name": "CNC 件", "pose": {"translation_mm": [0, 0, 0],
                                                           "rotation_xyzw": [0, 0, 0, 1]}}],
                       "geometry": {**project["geometry"], "parts": [through_part],
                           "bounding_box": {"min": [through_box.xmin, through_box.ymin, through_box.zmin],
                                            "max": [through_box.xmax, through_box.ymax, through_box.zmax]},
                           "exact": {"valid": True, "solid_count": 1,
                                     "volume_mm3": through_solid.Volume()}}}
    through_projections, through_statuses = _step_dimension_annotations(through_project, through_step)
    assert set(through_statuses.values()) == {"已唯一映射 1 个同版 STEP 子形状"}
    by_parameter = {item["annotation"]["parameter"]: item for item in through_projections}
    assert by_parameter["depth"]["model_size"] == pytest.approx((20, 10))
    assert by_parameter["hole_diameter"]["model_size"] == pytest.approx((16, 4))
    assert by_parameter["counterbore_depth"]["model_size"] == pytest.approx((4, 10))
    assert {face.geomType() for face in by_parameter["depth"]["shape"].Faces()} == {"CYLINDER"}
    through_pdf = tmp_path / "through-counterbore.pdf"
    through_pdf.write_bytes(create_drawing_pdf(
        through_project, through_step_path, file_record(through_step_path)["sha256"],
        0.2, None, None))
    if pdftotext:
        through_text = subprocess.run([pdftotext, "-raw", str(through_pdf), "-"],
                                      check=True, capture_output=True, text=True).stdout
        through_compact = "".join(through_text.split())
        assert "安装沉孔.深度" in through_compact and "安装沉孔.孔径" in through_compact
        assert "20±0.1mm" in through_compact and "4±0.1mm" in through_compact
        assert through_compact.count("已唯一映射1个同版") == 6

    plain_drill = cq.Solid.makeCylinder(2, 20.001, cq.Vector(20, 30, 30))
    plain_step_path = tmp_path / "plain-through-hole.step"
    cq.exporters.export(stock.cut(plain_drill).clean(), str(plain_step_path))
    plain_step = cq.importers.importStep(str(plain_step_path)).val()
    plain_solid = plain_step.Solids()[0]
    assert len(plain_step.Solids()) == 1 and plain_solid.isValid()
    plain_feature = {**through_feature, "parameters": {
        **through_feature["parameters"], "counterbore_diameter": 0, "counterbore_depth": 0}}
    plain_box = plain_solid.BoundingBox()
    plain_part = {**through_part,
                  "bbox": {"min": [plain_box.xmin, plain_box.ymin, plain_box.zmin],
                           "max": [plain_box.xmax, plain_box.ymax, plain_box.zmax]},
                  "volume_mm3": plain_solid.Volume()}
    plain_project = {**through_project, "features": [plain_feature],
                     "geometry": {**through_project["geometry"], "parts": [plain_part],
                         "bounding_box": {"min": [plain_box.xmin, plain_box.ymin, plain_box.zmin],
                                          "max": [plain_box.xmax, plain_box.ymax, plain_box.zmax]},
                         "exact": {"valid": True, "solid_count": 1,
                                   "volume_mm3": plain_solid.Volume()}}}
    plain_projections, plain_statuses = _step_dimension_annotations(plain_project, plain_step)
    assert plain_statuses["counterbore-counterbore_diameter"] == (
        "仅参数索引：沉孔已关闭，没有对应 STEP 圆柱面")
    assert plain_statuses["counterbore-counterbore_depth"] == (
        "仅参数索引：沉孔已关闭，没有对应 STEP 圆柱面")
    assert sum(status == "已唯一映射 1 个同版 STEP 子形状"
               for status in plain_statuses.values()) == 4
    plain_by_parameter = {item["annotation"]["parameter"]: item for item in plain_projections}
    assert set(plain_by_parameter) == {"hole_diameter", "depth", "x", "y"}
    assert plain_by_parameter["hole_diameter"]["model_size"] == pytest.approx((20, 4))
    assert plain_by_parameter["depth"]["model_size"] == pytest.approx((20, 4))
    assert len(plain_by_parameter["depth"]["shape"].Faces()) == 1
    plain_pdf = tmp_path / "plain-through-hole.pdf"
    plain_pdf.write_bytes(create_drawing_pdf(
        plain_project, plain_step_path, file_record(plain_step_path)["sha256"],
        0.2, None, None))
    if pdftotext:
        plain_text = subprocess.run([pdftotext, "-raw", str(plain_pdf), "-"],
                                    check=True, capture_output=True, text=True).stdout
        plain_compact = "".join(plain_text.split())
        assert "counterbore.hole_diameter" in plain_compact
        assert "仅参数索引：沉孔已关闭，没有对应STEP圆柱面" in plain_compact
        assert plain_compact.count("已唯一映射1个同版") == 4
        assert "沉孔深度20" not in plain_compact


def test_drawing_pdf_requires_geometry(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "blank"}).json()
        response = client.get(f"/api/v1/projects/{project['id']}/export/pdf?version=1")
        assert response.status_code == 409
        assert response.json()["detail"]["code"] == "geometry_missing"


def test_drawing_approval_binds_the_exact_revision_pdf_and_is_shown_in_it(tmp_path):
    import shutil
    import subprocess

    with TestClient(create_app(tmp_path)) as client:
        user = login(client)
        project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
        path = f"/api/v1/projects/{project['id']}/export/pdf?version=1&tolerance_mm=0.2"
        preview = client.get(path)
        content_sha256 = preview.headers["x-drawing-content-sha256"]
        body = {"drawing_sha256": content_sha256, "tolerance_mm": 0.2, "confirmed": True}
        stale = client.post(f"/api/v1/projects/{project['id']}/drawings/1/approval", json={
            **body, "drawing_sha256": "0" * 64,
        })
        assert stale.status_code == 409
        response = client.post(f"/api/v1/projects/{project['id']}/drawings/1/approval", json=body)
        assert response.status_code == 200, response.text
        approval = response.json()
        assert approval["actor"] == user["username"] == "admin"
        assert approval["design_version"] == 1
        assert approval["scope"] == "design_review"
        assert approval["drawing_sha256"] == content_sha256
        assert approval["step_sha256"]
        repeated = client.post(f"/api/v1/projects/{project['id']}/drawings/1/approval", json=body)
        assert repeated.json() == approval

        signed = client.get(path)
        assert signed.status_code == 200
        assert signed.headers["x-drawing-content-sha256"] == content_sha256
        assert signed.content != preview.content
        base_pages = len(re.findall(rb"/Type\s*/Page\b", preview.content))
        assert len(re.findall(rb"/Type\s*/Page\b", signed.content)) == base_pages + 1
        pdftotext = shutil.which("pdftotext")
        if pdftotext:
            signed_path = tmp_path / "approved-drawing.pdf"
            signed_path.write_bytes(signed.content)
            extracted = subprocess.run([pdftotext, "-layout", str(signed_path), "-"],
                                       check=True, capture_output=True, text=True).stdout
            compact = "".join(extracted.split())
            assert "设计评审批准记录" in compact
            assert approval["actor"] in compact
            assert approval["drawing_sha256"][:32] in compact
            assert approval["drawing_sha256"][32:] in compact
            assert approval["step_sha256"][:32] in compact
            assert approval["step_sha256"][32:] in compact
            assert "不是数字签名或制造放行" in compact
        other_tolerance = client.get(f"/api/v1/projects/{project['id']}/export/pdf?version=1&tolerance_mm=0.3")
        assert other_tolerance.headers["x-drawing-content-sha256"] != content_sha256
        assert len(re.findall(rb"/Type\s*/Page\b", other_tolerance.content)) == base_pages
        operations = client.get(f"/api/v1/projects/{project['id']}/operations").json()
        assert any(item["tool"] == "drawing_approval" and item["actor"] == "admin" for item in operations)
        shell = next(item for item in project["features"] if item["type"] == "shell")
        changed = client.post(f"/api/v1/projects/{project['id']}/drawing-annotations", json={
            "expected_version": 1,
            "annotation": {
                "annotation_id": "advance-revision", "feature_id": shell["feature_id"],
                "parameter": "length", "kind": "linear", "value": 0.2,
                "symbol": None, "datum_ids": [], "source_kind": "user_instruction",
                "source_reference": "修订竞争边界",
            },
        })
        assert changed.status_code == 200, changed.text
        stale_revision = client.post(f"/api/v1/projects/{project['id']}/drawings/1/approval", json=body)
        assert stale_revision.status_code == 409
        assert stale_revision.json()["detail"]["code"] == "version_conflict"


def test_drawing_pdf_continues_long_material_lists_and_includes_analysis_conditions(tmp_path):
    import shutil
    import subprocess

    with TestClient(create_app(tmp_path)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
        url = f"/api/v1/projects/{project['id']}"
        response = client.post(f"{url}/tools", json={
            "tool": "create_sketch", "expected_version": 1, "arguments": {"sketch": {
                "sketch_id": "index-sketch", "name": "索引草图", "plane": "XY", "origin": [0, 0, 0],
                "entities": [{"entity_id": "index-line", "type": "line",
                              "start": [0, 0], "end": [10, 0]}],
                "constraints": [{"constraint_id": "fixed-line", "kind": "fixed",
                                 "entity_ids": ["index-line"]}],
            }},
        })
        assert response.status_code == 200, response.text
        project = response.json()["project"]
        response = client.post(f"{url}/tools", json={
            "tool": "create_feature", "expected_version": 2, "arguments": {"feature": {
                "feature_id": "edge-treatment", "name": "壳体边缘处理", "type": "fillet",
                "parameters": {"target_feature_id": "shell", "size": 0.25, "edge_set": "all"},
                "depends_on": ["shell"],
            }},
        })
        assert response.status_code == 200, response.text
        project = response.json()["project"]
        assert project["current_version"] == 3
        store = client.app.state.service.store
        project_model = store.load(project["id"], 3)
        snapshot = project_model.model_dump(mode="json")
        datums = [{
            "datum_id": f"drawing-datum-{index:02}", "name": f"基准面 {index:02}", "kind": "plane",
            "pose": {"translation_mm": [index, 0, 0], "rotation_xyzw": [0, 0, 0, 1]},
            "status": "valid", "invalid_reason": None,
        } for index in range(40)]
        long_invalid_reason = "来源已失效" * 200
        assert len(long_invalid_reason) == 1000
        datums[-1].update({"status": "invalid", "invalid_reason": long_invalid_reason})
        if snapshot["part_definitions"]:
            snapshot["part_definitions"][0]["datums"] = datums
        else:
            snapshot["part_definitions"].append({"definition_id": "drawing-definition",
                                                  "name": "基准测试零件", "datums": datums})
        parts = snapshot["geometry"]["parts"]
        while len(parts) <= 12:
            part = dict(parts[-1])
            part["part_id"] = f"drawing-part-{len(parts)}"
            part["name"] = f"Drawing part {len(parts)}"
            parts.append(part)
        step_path = store.artifact_dir(project["id"], 3) / "model.step"
        dynamics = {
            "status": "completed",
            "request": {"duration_s": 0.2, "time_step_s": 0.01},
            "result": {"trajectory": {"status": "clear", "coverage_complete": True}},
        }
        static = {
            "status": "completed",
            "request": {"instance_id": "shell", "target_element_size_mm": 4,
                        "boundaries": [{"kind": "fixed", "region_id": "support"}]},
            "result": {"maximum_von_mises_mpa": 2.5, "safety_factor": None},
        }
        pdf = create_drawing_pdf(snapshot, step_path, file_record(step_path)["sha256"], 0.2, dynamics, static)
        (tmp_path / "drawing-many-datums.pdf").write_bytes(pdf)
        dimension_rows, datum_rows = _drawing_schedules(snapshot)
        expected_pages = (1 + len(_feature_detail_pages(snapshot))
                          + len(_drawing_schedule_pages(dimension_rows, [0.14, 0.18, 0.24, 0.23, 0.21]))
                          + len(_drawing_schedule_pages(datum_rows, [0.14, 0.18, 0.17, 0.15, 0.36])) + 1)
        assert len(re.findall(rb"/Type\s*/Page\b", pdf)) == expected_pages
        assert len(datum_rows) == 40
        assert any(row[2] == "drawing-datum-39"
                   and "invalid" in row[3] and long_invalid_reason in row[4]
                   for row in datum_rows)
        assert pdf.startswith(b"%PDF-")
        pdftotext = shutil.which("pdftotext")
        if pdftotext:
            extracted = subprocess.run([pdftotext, "-raw", str(tmp_path / "drawing-many-datums.pdf"), "-"],
                                       check=True, capture_output=True, text=True).stdout
            compact = "".join(extracted.split())
            assert "Drawingpart12" in compact
            assert "其余1项零件与材料列在后续页" in compact
            assert all(f"drawing-datum-{index:02}" in compact for index in range(40))
            assert "".join(long_invalid_reason.split()) in compact
            assert "覆盖完整=True" in compact and "最大vonMises2.5MPa" in compact
            assert "edge-treatment" in compact and "size0.25mm" in compact and "depends_on[1]" in compact
            assert "index-sketch:fixed-line" in compact


def test_tilted_distance_collinear_walls_remain_source_index():
    from app.cad import _pose_location
    from app.drawing import _sketch_tilted_multiwire_line_face
    from app.sketch_solver import solve_sketch

    entities = []
    for prefix, x in (("left", -8), ("right", 3)):
        points = ((x, 0), (x + 4, 0), (x + 4, 4), (x, 4))
        entities.extend({"entity_id": f"{prefix}-{i}", "type": "line",
                         "start": list(points[i]), "end": list(points[(i + 1) % 4])}
                        for i in range(4))
    constraint = {"constraint_id": "collinear-distance", "kind": "distance",
                  "entity_ids": ["left-0", "right-0"], "positions": [0.5, 0.5], "value": 11}
    sketch = {"sketch_id": "collinear", "name": "共线定位", "plane": "XY", "origin": [0, 0, -5],
              "entities": entities, "constraints": [constraint]}
    report, wires, edges = solve_sketch(sketch, return_entity_edges=True)
    assert report["closed_wire_count"] == len(wires) == 2
    cutters = [cq.Solid.extrudeLinear(wire, [], cq.Vector(0, 0, 10)).translate((0, 0, -5))
               for wire in wires]
    root = cq.Solid.makeBox(30, 30, 10, cq.Vector(-15, -15, -5)).cut(
        cq.Compound.makeCompound(cutters)).clean()
    q = math.sin(math.pi / 12) / math.sqrt(2)
    instance = {"instance_id": "cnc-tilted", "definition_id": "cnc", "pose": {
        "rotation_xyzw": [q, q, 0, math.cos(math.pi / 12)], "translation_mm": [37, 19, 12]}}
    shape = root.moved(_pose_location(instance["pose"]))
    solid = shape.Solids()[0]
    box = solid.BoundingBox()
    feature = {"feature_id": "collinear-cut", "name": "共线多轮廓", "type": "cut",
               "target_definition_id": "cnc", "parameters": {"sketch_id": "collinear", "length": 10}}
    assert all(_sketch_tilted_multiwire_line_face(
        solid, feature, sketch, instance, {instance["instance_id"]: instance}, edges[entity_id]) is not None
        for entity_id in constraint["entity_ids"])
    project = {
        "features": [feature], "sketches": [sketch], "instances": [instance],
        "part_definitions": [{"definition_id": "cnc", "manufacturing": {"process": "cnc"}}],
        "geometry": {"parts": [{"part_id": instance["instance_id"], "feature_ids": [feature["feature_id"]],
            "name": "CNC 件", "kind": "manufactured", "bbox": {
                "min": [box.xmin, box.ymin, box.zmin], "max": [box.xmax, box.ymax, box.zmax]},
            "volume_mm3": solid.Volume(), "solid_count": 1}]},
        "drawing_annotations": [{"annotation_id": "collinear-distance", "sketch_id": "collinear",
            "constraint_id": "collinear-distance", "kind": "linear", "value": 0.1,
            "source_kind": "user_instruction", "source_reference": "测试尺寸"}],
    }

    projections, statuses = _step_dimension_annotations(project, shape)

    assert not projections
    assert statuses == {"collinear-distance": "仅参数索引：多边形定位点或 STEP 侧壁不能唯一映射"}
