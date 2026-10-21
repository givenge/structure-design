import re

import pytest
from fastapi.testclient import TestClient

from app.artifact_files import file_record
from app.drawing import _drawing_schedules, create_drawing_pdf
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
        assert len(re.findall(rb"/Type\s*/Page\b", response.content)) >= 4
        assert client.get(f"/api/v1/projects/{project['id']}/export/pdf?version=1&tolerance_mm=0").status_code == 422


def test_drawing_pdf_requires_geometry(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "blank"}).json()
        response = client.get(f"/api/v1/projects/{project['id']}/export/pdf?version=1")
        assert response.status_code == 409
        assert response.json()["detail"]["code"] == "geometry_missing"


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
        assert len(re.findall(rb"/Type\s*/Page\b", pdf)) >= 5
        assert pdf.startswith(b"%PDF-")
