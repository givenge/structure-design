import math
import re

import pytest
from fastapi.testclient import TestClient

from app.artifact_files import file_record
from app.drawing import (_draw_feature_detail, _drawing_annotation_rows, _drawing_schedules, _feature_detail_pages,
                         create_drawing_pdf)
import matplotlib.pyplot as plt
from matplotlib.font_manager import FontProperties
from app.main import create_app
from auth_helpers import login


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
        assert project["drawing_annotations"] == [annotation]
        rows = _drawing_annotation_rows(project)
        assert rows[0][1:] == ["±0.1 mm", "—", "标准：ISO 2768-1:1989，f 级，表1"]

        response = client.get(f"/api/v1/projects/{project['id']}/export/pdf?version=2")
        assert response.status_code == 200, response.text
        dimensions, datums = _drawing_schedules(project)
        expected_pages = (1 + len(_feature_detail_pages(project)) + max(1, (len(dimensions) + 35) // 36)
                          + max(1, (len(datums) + 35) // 36) + math.ceil(len(rows) / 6))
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
