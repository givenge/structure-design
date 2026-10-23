import math
import re

import cadquery as cq
import pytest
from fastapi.testclient import TestClient

from app.artifact_files import file_record
from app.drawing import (_draw_feature_detail, _draw_step_dimension_page, _drawing_annotation_rows,
                         _drawing_schedules, _feature_detail_pages, _font, _sketch_angle_geometry,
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
        .fuse(cq.Solid.makeCylinder(1.5, 5, cq.Vector(24, 24, 0))).fuse(triangle))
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
                         {"entity_id": "right", "type": "circle", "center": [24, 24], "radius": 1.5},
                         {"entity_id": "triangle-bottom", "type": "line", "start": list(triangle_points[0]),
                          "end": list(triangle_points[1])},
                         {"entity_id": "triangle-right", "type": "line", "start": list(triangle_points[1]),
                          "end": list(triangle_points[2])},
                         {"entity_id": "triangle-left", "type": "line", "start": list(triangle_points[2]),
                          "end": list(triangle_points[0])}],
            "constraints": [{"constraint_id": "left-radius", "kind": "radius",
                             "entity_ids": ["left"], "value": 1.5},
                            {"constraint_id": "triangle-bottom-length", "kind": "length",
                             "entity_ids": ["triangle-bottom"], "value": 10}]}],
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
        "drawing_annotations": [
            {"annotation_id": "left-radius", "sketch_id": "multiwire",
             "constraint_id": "left-radius", "kind": "linear", "value": 0.1,
             "source_kind": "user_instruction", "source_reference": "测试尺寸"},
            {"annotation_id": "triangle-length", "sketch_id": "multiwire",
             "constraint_id": "triangle-bottom-length", "kind": "linear", "value": 0.1,
             "source_kind": "user_instruction", "source_reference": "测试尺寸"},
        ],
    }

    projections, statuses = _step_dimension_annotations(project, cq.Compound.makeCompound([root, tilted]))

    assert len(projections) == 4, statuses
    assert statuses == {"left-radius": "已唯一映射 2 个同版 STEP 子形状",
                        "triangle-length": "已唯一映射 2 个同版 STEP 子形状"}
    for projection in projections:
        tilted_instance = projection["part"]["part_id"] == "cnc-tilted"
        if projection["annotation"]["annotation_id"] == "left-radius":
            assert projection["view_name"] == ("沿切削轴 / XY 草图圆半径" if tilted_instance
                                                else "俯视 / XY 草图圆半径")
            assert projection["radius_geometry"][2] == pytest.approx(1.5)
            axis = projection["shape"]._geomAdaptor().Cylinder().Axis()
            center = axis.Location()
            direction = axis.Direction().Coord()
            expected_center = ((52 + 2 * q ** 2, 3 - 2 * q ** 2, 2 * q * w)
                               if tilted_instance else (2, 3, 0))
            delta = tuple(a - b for a, b in zip(expected_center, (center.X(), center.Y(), center.Z())))
            axial = sum(a * b for a, b in zip(delta, direction))
            radial = math.sqrt(max(0, sum(value * value for value in delta) - axial ** 2))
            assert radial == pytest.approx(0, abs=1e-4)
        else:
            assert projection["subshape_kind"] == "sketch-polygon-line-length"
            assert projection["view_name"] == ("倾斜侧视 / STEP 多边形直壁长度" if tilted_instance
                                                else "侧视 / STEP 多边形直壁长度")
            assert projection["model_size"] == pytest.approx((5, 10))
            assert projection["shape"].geomType() == "PLANE"
            assert projection["shape"].Area() == pytest.approx(50)
        fig = _draw_step_dimension_page(projection, _font(), project, "a" * 64)
        try:
            fig.canvas.draw()
            fig.savefig(tmp_path / f"{projection['part']['part_id']}.png")
            label = "R1.5 ±0.1 mm" if projection["annotation"]["annotation_id"] == "left-radius" else "10 ±0.1 mm"
            assert any(label in item.get_text() for item in fig.axes[0].texts)
            if projection["annotation"]["annotation_id"] == "left-radius":
                assert any(getattr(item, "arrow_patch", None) is not None for item in fig.axes[0].texts)
            else:
                assert any(item.get_text() == "" and getattr(item, "arrow_patch", None) is not None
                           for item in fig.axes[0].texts)
        finally:
            plt.close(fig)


def test_sketch_arc_dimensions_require_one_arc_chord_and_two_endpoint_joins():
    sketch = {"sketch_id": "arc-profile", "name": "圆弧轮廓", "plane": "XY", "entities": [
        {"entity_id": "arc", "type": "arc", "start": [2, 0], "through": [0, 2], "end": [-2, 0]},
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
        "part_definitions": [{"definition_id": "base", "name": "底座定义", "datums": [{
            "datum_id": "datum-a", "name": "基准 A", "kind": "plane", "status": "valid",
            "pose": {"translation_mm": [1, 2, 3], "rotation_xyzw": [0, 0, 0, 1]},
        }]}],
        "instances": [{"instance_id": "base-1", "definition_id": "base", "name": "底座实例"}],
    })
    assert ["底座", "壳体", "shell", "长度", "150 mm"] in dimensions
    assert ["底座", "拉伸", "profile:dim-1", "轮廓 · 线长 · edge-1", "18 mm"] in dimensions
    assert datums == [["底座实例", "基准 A", "datum-a", "plane / valid",
                       "局部位置 1, 2, 3 mm；局部姿态 xyzw 0, 0, 0, 1"]]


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


def test_drawing_pdf_uses_the_requested_design_revision_and_tolerance(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={}).json()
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
        expected_pages = (1 + len(details) + max(1, (len(dimension_rows) + 35) // 36)
                          + max(1, (len(datum_rows) + 35) // 36))
        assert len(re.findall(rb"/Type\s*/Page\b", response.content)) == expected_pages
        assert client.get(f"/api/v1/projects/{project['id']}/export/pdf?version=1&tolerance_mm=0").status_code == 422


def test_source_tracked_drawing_annotation_is_versioned_and_listed_in_pdf(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={}).json()
        shell = next(item for item in project["features"] if item["type"] == "shell")
        annotation = {
            "annotation_id": "wall-tolerance", "feature_id": shell["feature_id"],
            "parameter": "wall_thickness", "kind": "linear", "value": 0.1,
            "symbol": None, "datum_ids": [], "source_kind": "standard",
            "source_reference": "ISO 2768-1:1989，f 级，表1",
        }
        response = client.post(f"/api/v1/projects/{project['id']}/drawing-annotations", json={
            "expected_version": 1, "annotation": annotation,
        })
        assert response.status_code == 200, response.text
        project = response.json()
        assert project["current_version"] == 2
        assert project["geometry"]["design_version"] == 2
        assert project["schema_version"] == "1.0"
        assert project["drawing_annotations"] == [{**annotation, "sketch_id": None, "constraint_id": None}]
        store = client.app.state.service.store
        step_path = store.artifact_dir(project["id"], 2) / "model.step"
        step_shape = cq.importers.importStep(str(step_path)).val()
        projections, projection_status = _step_dimension_annotations(project, step_shape)
        assert projections == []
        assert "没有该参数" in projection_status["wall-tolerance"]
        rows = _drawing_annotation_rows(project, projection_status)
        assert rows[0][1:4] == ["±0.1 mm", "—", "标准：ISO 2768-1:1989，f 级，表1"]
        assert "仅参数索引" in rows[0][4]

        response = client.get(f"/api/v1/projects/{project['id']}/export/pdf?version=2")
        assert response.status_code == 200, response.text
        dimensions, datums = _drawing_schedules(project)
        expected_pages = (1 + len(_feature_detail_pages(project)) + max(1, (len(dimensions) + 35) // 36)
                          + max(1, (len(datums) + 35) // 36) + math.ceil(len(rows) / 6) + len(projections))
        assert len(re.findall(rb"/Type\s*/Page\b", response.content)) == expected_pages

        duplicate = dict(annotation, annotation_id="duplicate-wall-tolerance")
        response = client.post(f"/api/v1/projects/{project['id']}/drawing-annotations", json={
            "expected_version": 2, "annotation": duplicate,
        })
        assert response.status_code == 422
        assert client.get(f"/api/v1/projects/{project['id']}").json()["current_version"] == 2

        invalid = dict(annotation, annotation_id="wrong-unit", kind="angular")
        response = client.post(f"/api/v1/projects/{project['id']}/drawing-annotations", json={
            "expected_version": 2, "annotation": invalid,
        })
        assert response.status_code == 422
        assert client.get(f"/api/v1/projects/{project['id']}").json()["current_version"] == 2
        response = client.delete(f"/api/v1/projects/{project['id']}/drawing-annotations/wall-tolerance?expected_version=1")
        assert response.status_code == 409
        response = client.delete(f"/api/v1/projects/{project['id']}/drawing-annotations/wall-tolerance?expected_version=2")
        assert response.status_code == 200
        assert response.json()["drawing_annotations"] == []
        assert response.json()["current_version"] == 3


def test_linear_overall_dimension_uses_a_unique_step_solid_and_adds_a_projection_page(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={}).json()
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
                          + math.ceil(len(annotation_rows) / 6))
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


def test_cnc_square_pocket_dimensions_map_to_the_unique_step_bottom_face(tmp_path):
    stock = cq.Solid.makeBox(50, 40, 20, cq.Vector(10, 20, 30))
    cutter = cq.Solid.makeBox(8, 8, 3, cq.Vector(11, 22, 47))
    step_path = tmp_path / "pocket.step"
    cq.exporters.export(stock.cut(cutter).clean(), str(step_path))
    step_shape = cq.importers.importStep(str(step_path)).val()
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
                       "depth": 3, "corner_radius": 0},
    }
    annotations = [{
        "annotation_id": f"pocket-{parameter}", "feature_id": "pocket",
        "parameter": parameter, "kind": "linear", "value": 0.1,
        "source_kind": "user_instruction", "source_reference": "测试尺寸",
    } for parameter in ("length", "width")]
    project = {
        "current_version": 2, "features": [pocket],
        "instances": [{"instance_id": "assembly-root", "pose": {
            "translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}},
            {"instance_id": "cnc-1", "definition_id": "cnc-definition",
             "parent_instance_id": "assembly-root", "pose": {"translation_mm": [0, 0, 0],
             "rotation_xyzw": [0, 0, 0, 1]}}],
        "part_definitions": [{"definition_id": "cnc-definition",
            "manufacturing": {"process": "cnc"}}],
        "geometry": {"parts": [part]}, "drawing_annotations": annotations,
    }

    projections, statuses = _step_dimension_annotations(project, step_shape)

    assert [item["axis"] for item in projections] == [0, 1]
    assert all(item["subshape_kind"] == "pocket-bottom" for item in projections)
    assert all(item["shape"].geomType() == "PLANE" for item in projections)
    assert all(item["model_size"] == (8, 8) for item in projections)
    assert statuses == {"pocket-length": "已唯一映射 1 个同版 STEP 子形状",
                        "pocket-width": "已唯一映射 1 个同版 STEP 子形状"}
    fig = _draw_step_dimension_page(projections[0], _font(), project, "a" * 64)
    try:
        pdf_path = tmp_path / "pocket-projection.pdf"
        fig.savefig(pdf_path)
        assert pdf_path.read_bytes().startswith(b"%PDF-")
    finally:
        plt.close(fig)
    project["instances"][0]["pose"]["rotation_xyzw"] = [0, 0, math.sin(math.pi / 8), math.cos(math.pi / 8)]
    step_shape = step_shape.rotate((0, 0, 0), (0, 0, 1), 45)
    rotated = step_shape.Solids()[0]
    box = rotated.BoundingBox()
    part["bbox"] = {"min": [box.xmin, box.ymin, box.zmin],
                    "max": [box.xmax, box.ymax, box.zmax]}
    projections, statuses = _step_dimension_annotations(project, step_shape)
    assert len(projections) == 2, statuses
    assert all(item["model_size"] == pytest.approx((8 * math.sqrt(2),) * 2) for item in projections)
    assert {round(math.dist(*item["constraint_points"])) for item in projections} == {8}
    assert set(statuses.values()) == {"已唯一映射 1 个同版 STEP 子形状"}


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
        ],
    }

    projections, statuses = _step_dimension_annotations(project, shape)

    assert projections == []
    assert statuses["pocket-a-length"] == "仅参数索引：多个腔槽特征对应同一 STEP 底面"
    assert statuses["pocket-a-corner-radius"] == "仅参数索引：多个腔槽特征对应同一 STEP 圆角侧壁"


def test_duplicate_polygon_sketch_features_refuse_to_claim_the_same_step_faces():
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


def test_capsule_sketch_cut_maps_unique_step_faces_and_rejects_duplicate_profiles():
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
        {"entity_id": "right", "type": "arc", "start": [6, 3], "through": [9, 0], "end": [6, -3]},
        {"entity_id": "bottom", "type": "line", "start": [6, -3], "end": [-6, -3]},
        {"entity_id": "left", "type": "arc", "start": [-6, -3], "through": [-9, 0], "end": [-6, 3]},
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
    assert statuses["capsule-length"] == "仅参数索引：不同草图引用同一 STEP 胶囊槽切削侧壁"


def test_cnc_counterbore_dimensions_map_to_unique_step_cylinder_faces(tmp_path):
    stock = cq.Solid.makeBox(50, 40, 20, cq.Vector(10, 20, 30))
    drill = cq.Solid.makeCylinder(2, 12.001, cq.Vector(20, 30, 38))
    counterbore = cq.Solid.makeCylinder(5, 4.001, cq.Vector(20, 30, 46))
    step_path = tmp_path / "counterbore.step"
    cq.exporters.export(stock.cut(drill.fuse(counterbore).clean()).clean(), str(step_path))
    step_shape = cq.importers.importStep(str(step_path)).val()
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
    } for parameter in ("hole_diameter", "counterbore_diameter", "counterbore_depth", "depth")]
    project = {
        "current_version": 2, "features": [feature],
        "instances": [{"instance_id": "cnc-1", "definition_id": "cnc-definition",
            "pose": {"translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}}],
        "part_definitions": [{"definition_id": "cnc-definition",
            "manufacturing": {"process": "cnc"}}],
        "geometry": {"parts": [part]}, "drawing_annotations": annotations,
    }

    projections, statuses = _step_dimension_annotations(project, step_shape)

    assert [item["axis"] for item in projections] == [1, 1, 0, 0]
    assert [item["model_size"] for item in projections] == [(8, 4), (4, 10), (4, 10), (12, 10)]
    assert all(item["subshape_kind"] == "counterbore-cylinder" for item in projections[:3])
    assert projections[3]["subshape_kind"] == "counterbore-depth"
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
    assert len(projections) == 4
    assert [item["model_size"] for item in projections] == [(8, 4), (4, 10), (4, 10), (12, 10)]
    assert all(item["subshape_kind"] == "counterbore-cylinder" for item in projections[:3])
    assert projections[3]["subshape_kind"] == "counterbore-depth"
    assert set(statuses.values()) == {"已唯一映射 1 个同版 STEP 子形状"}
    fig = _draw_step_dimension_page(projections[3], _font(), project, "a" * 64)
    try:
        fig.canvas.draw()
        assert any(item.get_text() == "安装沉孔.深度 12 ±0.1 mm" for item in fig.axes[0].texts)
    finally:
        plt.close(fig)

    duplicate = {**feature, "feature_id": "counterbore-copy"}
    ambiguous = {**project, "features": [feature, duplicate],
                 "geometry": {"parts": [{**part, "feature_ids": ["counterbore", "counterbore-copy"]}]}}
    projections, statuses = _step_dimension_annotations(ambiguous, step_shape)
    assert projections == []
    assert statuses["counterbore-hole_diameter"] == "仅参数索引：多个沉孔特征对应同一 STEP 圆柱面"


def test_drawing_pdf_requires_geometry(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "blank"}).json()
        response = client.get(f"/api/v1/projects/{project['id']}/export/pdf?version=1")
        assert response.status_code == 409
        assert response.json()["detail"]["code"] == "geometry_missing"


def test_drawing_approval_binds_the_exact_revision_pdf_and_is_shown_in_it(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        user = login(client)
        project = client.post("/api/v1/projects", json={}).json()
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
        other_tolerance = client.get(f"/api/v1/projects/{project['id']}/export/pdf?version=1&tolerance_mm=0.3")
        assert other_tolerance.headers["x-drawing-content-sha256"] != content_sha256
        assert len(re.findall(rb"/Type\s*/Page\b", other_tolerance.content)) == base_pages
        operations = client.get(f"/api/v1/projects/{project['id']}/operations").json()
        assert any(item["tool"] == "drawing_approval" and item["actor"] == "admin" for item in operations)


def test_drawing_pdf_continues_long_material_lists_and_includes_analysis_conditions(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={}).json()
        store = client.app.state.service.store
        project_model = store.load(project["id"], 1)
        snapshot = project_model.model_dump(mode="json")
        datum = {
            "datum_id": "drawing-datum-a", "name": "基准面 A", "kind": "plane",
            "pose": {"translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]},
            "status": "valid", "invalid_reason": None,
        }
        if snapshot["part_definitions"]:
            snapshot["part_definitions"][0]["datums"] = [datum]
        else:
            snapshot["part_definitions"].append({"definition_id": "drawing-definition",
                                                  "name": "基准测试零件", "datums": [datum]})
        parts = snapshot["geometry"]["parts"]
        while len(parts) <= 12:
            part = dict(parts[-1])
            part["part_id"] = f"drawing-part-{len(parts)}"
            part["name"] = f"Drawing part {len(parts)}"
            parts.append(part)
        step_path = store.artifact_dir(project["id"], 1) / "model.step"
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
        dimension_rows, datum_rows = _drawing_schedules(snapshot)
        expected_pages = (1 + len(_feature_detail_pages(snapshot)) + max(1, (len(dimension_rows) + 35) // 36)
                          + max(1, (len(datum_rows) + 35) // 36) + 1)
        assert len(re.findall(rb"/Type\s*/Page\b", pdf)) == expected_pages
        assert pdf.startswith(b"%PDF-")
