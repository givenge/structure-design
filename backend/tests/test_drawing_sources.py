from sketch_fixtures import authored_arc
import math
import re

import cadquery as cq
import matplotlib.pyplot as plt
import pytest
from fastapi.testclient import TestClient

from app.cad import build_geometry
from app.drawing import (DETAIL_SCALES, _draw_feature_detail_page, _drawing_schedule_pages, _drawing_schedules,
                         _feature_detail_pages, _font)
from app.main import create_app
from auth_helpers import login


def _tool(client, url, version, tool, arguments):
    response = client.post(f"{url}/tools", json={
        "tool": tool, "expected_version": version, "arguments": arguments,
    })
    assert response.status_code == 200, response.text
    return response.json()["project"]


def _rectangle(sketch_id, origin, width, height):
    points = ([0, 0], [width, 0], [width, height], [0, height])
    ids = ("bottom", "right", "top", "left")
    return {
        "sketch_id": sketch_id, "name": f"截面 {sketch_id}", "plane": "XY", "origin": origin,
        "entities": [{"entity_id": key, "type": "line", "start": points[index],
                      "end": points[(index + 1) % 4]} for index, key in enumerate(ids)],
        "constraints": [{"constraint_id": f"fixed-{key}", "kind": "fixed", "entity_ids": [key]}
                        for key in ids],
    }


@pytest.mark.parametrize("kind", ["sweep", "loft"])
def test_real_sweep_and_loft_details_bind_final_step_and_complete_sources(tmp_path, kind):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
        url = f"/api/v1/projects/{project['id']}"
        initial_volume = project["geometry"]["exact"]["volume_mm3"]
        if kind == "sweep":
            sketches = [{
                "sketch_id": "sweep-profile", "name": "扫掠圆截面", "plane": "XY", "origin": [30, 30, 1],
                "entities": [{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": 3}],
                "constraints": [{"constraint_id": "circle-fixed", "kind": "fixed", "entity_ids": ["circle"]}],
            }, {
                "sketch_id": "sweep-path", "name": "扫掠四分之一圆路径", "plane": "XZ", "origin": [30, 30, 1],
                "entities": [authored_arc({"entity_id": "path-arc", "type": "arc", "start": [0, 0],
                              "through": [50 - 50 / math.sqrt(2), 50 / math.sqrt(2)], "end": [50, 50]})],
                "constraints": [{"constraint_id": "path-fixed", "kind": "fixed", "entity_ids": ["path-arc"]}],
            }]
            parameters = {"profile_sketch_id": "sweep-profile", "path_sketch_id": "sweep-path"}
        else:
            sketches = [_rectangle("section-z", [30, 20, 1], 10, 8),
                        _rectangle("section-a", [35, 22, 25], 18, 12),
                        _rectangle("section-m", [40, 24, 70], 6, 5)]
            parameters = {"section_sketch_ids": ["section-z", "section-a", "section-m"], "ruled": False}
        for sketch in sketches:
            project = _tool(client, url, project["current_version"], "create_sketch", {"sketch": sketch})
        project = _tool(client, url, project["current_version"], "create_feature", {"feature": {
            "feature_id": kind, "name": "弯曲扫掠" if kind == "sweep" else "三截面变截面放样",
            "type": kind, "parameters": parameters, "depends_on": ["shell"],
        }})
        version = project["current_version"]
        assert project["geometry"]["design_version"] == version
        assert project["geometry"]["exact"]["volume_mm3"] > initial_volume
        store = client.app.state.service.store
        step_path = store.artifact_dir(project["id"], version) / "model.step"
        step_bytes = step_path.read_bytes()
        shape = cq.importers.importStep(str(step_path)).val()
        assert shape.isValid() and len(shape.Solids()) == 2
        assert shape.Volume() == pytest.approx(project["geometry"]["exact"]["volume_mm3"], rel=1e-7)
        detail = next(item for item in _feature_detail_pages(project, shape) if item["feature_id"] == kind)
        assert detail["feature_id"] == kind
        assert detail["part_name"] == "下壳"
        box = next(solid.BoundingBox() for solid in shape.Solids()
                   if solid.BoundingBox().zmax > 50)
        assert box.zmax > 50
        assert "最终 STEP 局部视图" in detail["location"]
        assert "不推断曲面尺寸" in detail["location"]
        assert [view["kind"] for view in detail["views"]] == ["step", "step"]

        figure = _draw_feature_detail_page(detail, _font(), project, "a" * 64, 0.2, DETAIL_SCALES)
        try:
            figure.canvas.draw()
            for axis, spec in zip(figure.axes, detail["views"]):
                label = next(text.get_text() for text in axis.texts if text.get_text().startswith("比例 "))
                numerator, denominator = map(float, label.removeprefix("比例 ").split(":"))
                scale = numerator / denominator
                assert scale in DETAIL_SCALES
                start = axis.transData.transform((0, 0))
                end = axis.transData.transform((spec["width"] * scale, spec["height"] * scale))
                printed_mm = tuple((end[index] - start[index]) / figure.dpi * 25.4 for index in (0, 1))
                assert printed_mm == pytest.approx((spec["width"] * scale, spec["height"] * scale), abs=1e-6)
        finally:
            plt.close(figure)

        rows, datum_rows = _drawing_schedules(project)
        feature_rows = [row[3:] for row in rows if row[2] == kind]
        assert feature_rows[:2] == [["特征类型", kind], ["depends_on[1]", "shell"]]
        if kind == "sweep":
            assert feature_rows[2:] == [["profile_sketch_id", "sweep-profile"],
                                        ["path_sketch_id", "sweep-path"], ["operation", "add"]]
        else:
            assert feature_rows[2:] == [["section_sketch_ids[1]", "section-z"],
                                       ["section_sketch_ids[2]", "section-a"],
                                       ["section_sketch_ids[3]", "section-m"], ["ruled", "否"],
                                       ["operation", "add"]]
        assert ["target_feature_id", ""] not in feature_rows
        stored_sketches = {sketch["sketch_id"]: sketch for sketch in project["sketches"]}
        for source in sketches:
            sketch = stored_sketches[source["sketch_id"]]
            origin = ", ".join(f"{value:g}" for value in source["origin"])
            source_rows = [row for row in rows if row[2] == source["sketch_id"]]
            assert len(source_rows) == 1
            assert source_rows[0][3:] == ["草图平面 / 局部原点", f"{source['plane']} / ({origin}) mm"]
            constraint_rows = [row for row in rows if row[2].startswith(f"{source['sketch_id']}:")]
            assert [row[2] for row in constraint_rows] == [
                f"{sketch['sketch_id']}:{constraint['constraint_id']}" for constraint in sketch["constraints"]]
            assert all(row[1] == detail["feature_name"] and row[4] == "关系约束" for row in constraint_rows)
            for row, constraint in zip(constraint_rows, sketch["constraints"]):
                assert row[3].endswith(" · " + ",".join(constraint["entity_ids"]))

        response = client.get(f"{url}/export/pdf?version={version}&tolerance_mm=0.2")
        assert response.status_code == 200, response.text
        assert response.content.startswith(b"%PDF-")
        expected_pages = (1 + len(_feature_detail_pages(project, shape))
                          + len(_drawing_schedule_pages(rows, [0.14, 0.18, 0.24, 0.23, 0.21]))
                          + len(_drawing_schedule_pages(datum_rows, [0.14, 0.18, 0.17, 0.15, 0.36])))
        assert len(re.findall(rb"/Type\s*/Page\b", response.content)) == expected_pages
        (tmp_path / f"{kind}-sources-v{version}.pdf").write_bytes(response.content)
        assert step_path.read_bytes() == step_bytes
        assert client.get(url).json()["current_version"] == version

        q = math.sin(math.pi / 12) / math.sqrt(2)
        tilted = _tool(client, url, version, "update_part_instance_pose", {
            "instance_id": "shell",
            "pose": {"translation_mm": [20, -5, 12], "rotation_xyzw": [q, q, 0, math.cos(math.pi / 12)]},
        })
        tilted_version = tilted["current_version"]
        tilted_step_path = store.artifact_dir(project["id"], tilted_version) / "model.step"
        tilted_shape = cq.importers.importStep(str(tilted_step_path)).val()
        assert tilted_shape.isValid() and len(tilted_shape.Solids()) == 2
        tilted_detail = next(item for item in _feature_detail_pages(tilted, tilted_shape)
                             if item["feature_id"] == kind)
        assert tilted_detail["location"] == detail["location"]
        for original_view, tilted_view in zip(detail["views"], tilted_detail["views"]):
            assert tilted_view["kind"] == original_view["kind"]
            assert (tilted_view["width"], tilted_view["height"]) == pytest.approx(
                (original_view["width"], original_view["height"]), abs=1e-4)
            for axis in (0, 1):
                points = [point[axis] for path in tilted_view["data"]["paths"] for point in path]
                original_points = [point[axis] for path in original_view["data"]["paths"] for point in path]
                assert (min(points), max(points)) == pytest.approx(
                    (min(original_points), max(original_points)), abs=1e-4)
        tilted_pdf = client.get(f"{url}/export/pdf?version={tilted_version}&tolerance_mm=0.2")
        assert tilted_pdf.status_code == 200, tilted_pdf.text
        assert tilted_pdf.content.startswith(b"%PDF-")
        (tmp_path / f"{kind}-sources-tilted-v{tilted_version}.pdf").write_bytes(tilted_pdf.content)
