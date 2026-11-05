import copy
import hashlib
import math
import os
from pathlib import Path
import shutil
import subprocess

import cadquery as cq
from fastapi.testclient import TestClient
import matplotlib.pyplot as plt
import pytest

from app.artifact_files import file_record
from app.cad import build_geometry
from app.drawing import (_draw_step_dimension_page, _drawing_annotation_rows, _drawing_schedules,
                         _font, _sketch_distance_geometry, _sketch_polygon_distance_faces,
                         _step_dimension_annotations)
from app.main import create_app
from auth_helpers import login
from test_step_import import _upload
from test_sketch_diameter_drawing import tool


def axis_profile(length=20, width=10, fixed=True):
    points = [(5, 5), (5 + length, 5), (5 + length, 5 + width), (5, 5 + width)]
    ids = ["bottom", "right", "top", "left"]
    entities = [{"entity_id": name, "type": "line", "start": list(points[index]),
                 "end": list(points[(index + 1) % 4])} for index, name in enumerate(ids)]
    constraints = ([{"constraint_id": f"fixed-{name}", "kind": "fixed", "entity_ids": [name]} for name in ids]
                   if fixed else [
                       *[{"constraint_id": f"join-{name}", "kind": "coincident",
                          "entity_ids": [name, ids[(index + 1) % 4]]} for index, name in enumerate(ids)],
                       *[{"constraint_id": f"direction-{name}", "kind": "horizontal" if index % 2 == 0 else "vertical",
                          "entity_ids": [name]} for index, name in enumerate(ids)],
                       {"constraint_id": "origin", "kind": "fixed_point", "entity_ids": ["bottom"], "value": 0},
                   ])
    constraints.extend([
        {"constraint_id": "dx", "kind": "horizontal_distance", "entity_ids": ["bottom", "top"], "positions": [0, 0], "value": length},
        {"constraint_id": "dy", "kind": "vertical_distance", "entity_ids": ["bottom", "top"], "positions": [0, 0], "value": width},
        {"constraint_id": "dx-negative", "kind": "horizontal_distance", "entity_ids": ["top", "bottom"], "positions": [0, 0], "value": -length},
        {"constraint_id": "dy-negative", "kind": "vertical_distance", "entity_ids": ["top", "bottom"], "positions": [0, 0], "value": -width},
        {"constraint_id": "dx-zero", "kind": "horizontal_distance", "entity_ids": ["bottom", "right"], "value": 0},
    ])
    return {"sketch_id": "axis-profile", "name": "轴距轮廓", "plane": "XY", "origin": [0, 0, 0],
            "entities": entities, "constraints": constraints}


def axis_drawing_fixture(tmp_path, length=20, width=10):
    sketch = axis_profile(length, width)
    shape = cq.Solid.makeBox(40, 30, 4).cut(cq.Solid.makeBox(length, width, 4, cq.Vector(5, 5, 0))).clean()
    path = tmp_path / "axis-distance.step"
    cq.exporters.export(shape, str(path))
    actual = cq.importers.importStep(str(path)).val()
    assert actual.isValid() and len(actual.Solids()) == 1
    assert actual.Volume() == pytest.approx(4800 - length * width * 4, abs=1e-4)
    assert actual.cut(shape).Volume() == pytest.approx(0, abs=1e-6)
    assert shape.cut(actual).Volume() == pytest.approx(0, abs=1e-6)
    project = {
        "id": "axis-drawing", "name": "轴距图纸", "current_version": 1,
        "created_at": "2026-11-04T00:00:00+00:00", "history": [{"at": "2026-11-04T00:00:00+00:00"}],
        "sketches": [sketch],
        "features": [{"feature_id": "cut", "name": "切削", "type": "cut", "depends_on": [],
                      "target_definition_id": "cnc", "parameters": {"sketch_id": sketch["sketch_id"], "length": 4}}],
        "part_definitions": [{"definition_id": "cnc", "name": "CNC件", "manufacturing": {"process": "cnc"}}],
        "instances": [{"instance_id": "cnc", "definition_id": "cnc", "name": "CNC件",
                       "pose": {"translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}}],
        "geometry": {"exact": {"valid": True, "volume_mm3": actual.Volume(), "solid_count": 1},
                     "bounding_box": {"min": [0, 0, 0], "max": [40, 30, 4]},
                     "parts": [{"part_id": "cnc", "name": "CNC件", "kind": "manufactured",
                                "feature_ids": ["cut"], "volume_mm3": actual.Volume(), "solid_count": 1,
                                "bbox": {"min": [0, 0, 0], "max": [40, 30, 4]}}]},
        "drawing_annotations": [{"annotation_id": item["constraint_id"], "sketch_id": sketch["sketch_id"],
                                 "constraint_id": item["constraint_id"], "kind": "linear", "value": 0.1,
                                 "source_kind": "user_instruction", "source_reference": "有符号轴距公差 ±0.1 mm"}
                                for item in sketch["constraints"] if item["kind"].endswith("distance")],
        "checks": [],
    }
    return project, actual, path


@pytest.mark.parametrize("kind,value,second", [
    ("horizontal_distance", 20, (20, 10)),
    ("horizontal_distance", -20, (-20, 10)),
    ("vertical_distance", 0, (20, 0)),
])
def test_axis_distance_geometry_uses_signed_component(kind, value, second):
    constraint = {"kind": kind, "value": value, "positions": [0, 0]}
    assert _sketch_distance_geometry((0, 0), (1, 0), second, (second[0] + 1, second[1]), constraint) == ((0, 0), second)
    constraint["value"] = value + 1
    assert _sketch_distance_geometry((0, 0), (1, 0), second, (second[0] + 1, second[1]), constraint) is None


def test_axis_distance_source_labels_keep_sign_and_positive_tolerance(tmp_path):
    project, _, _ = axis_drawing_fixture(tmp_path)
    dimensions, _ = _drawing_schedules(project)
    assert ["CNC件", "切削", "axis-profile:dx-negative", "轴距轮廓 · 水平距离 ΔX · top,bottom", "-20 mm；positions=0,0"] in dimensions
    assert ["CNC件", "切削", "axis-profile:dy-negative", "轴距轮廓 · 竖直距离 ΔY · top,bottom", "-10 mm；positions=0,0"] in dimensions
    rows = _drawing_annotation_rows(project)
    assert any("水平距离 ΔX -20 mm" in row[0] and row[1] == "±0.1 mm" for row in rows)
    assert any("竖直距离 ΔY -10 mm" in row[0] and row[1] == "±0.1 mm" for row in rows)


@pytest.mark.parametrize("constraint_id,symbol,value,axis", [
    ("dx", "ΔX", 20, 0), ("dy", "ΔY", 10, 1),
    ("dx-negative", "ΔX", -20, 0), ("dy-negative", "ΔY", -10, 1),
])
def test_axis_distance_maps_independent_step_walls_and_draws_axis_not_diagonal(tmp_path, constraint_id, symbol, value, axis):
    project, shape, path = axis_drawing_fixture(tmp_path)
    projections, statuses = _step_dimension_annotations(project, shape)
    assert statuses[constraint_id] == "已唯一映射 1 个同版 STEP 子形状"
    assert len(projections) == 4
    assert statuses["dx-zero"].startswith("仅参数索引：零跨度")
    detail = next(item for item in projections if item["annotation"]["annotation_id"] == constraint_id)
    assert detail["annotation"]["parameter"] == ("horizontal_distance" if axis == 0 else "vertical_distance")
    assert len(detail["shape"].Faces()) == 2
    assert all(face.geomType() == "PLANE" for face in detail["shape"].Faces())
    assert detail["shape"].Area() == pytest.approx(2 * 20 * 4, abs=1e-4)
    points = detail["constraint_points"]
    assert points[1][axis] - points[0][axis] == pytest.approx(value, abs=1e-4)
    assert math.dist(*points) == pytest.approx(math.sqrt(500), abs=1e-4)
    figure = _draw_step_dimension_page(detail, _font(), project, file_record(path)["sha256"])
    try:
        figure.canvas.draw()
        ax = figure.axes[0]
        assert f"{symbol} {value:g} ±0.1 mm" in [item.get_text() for item in ax.texts]
        arrows = [item for item in ax.texts if getattr(item, "arrow_patch", None) is not None]
        assert len(arrows) == 1
        first, second = (arrows[0].get_position(), arrows[0].xy)
        assert first[1 - axis] == pytest.approx(second[1 - axis])
        assert abs(second[axis] - first[axis]) == pytest.approx(abs(value), abs=1e-4)
        extensions = list(ax.lines)[-4:]
        assert len(extensions) == 4
        for line in extensions:
            assert line.get_xdata()[0] == pytest.approx(line.get_xdata()[1]) if axis == 0 else line.get_ydata()[0] == pytest.approx(line.get_ydata()[1])
    finally:
        plt.close(figure)


def test_axis_distance_internal_positions_and_reference_entities_use_actual_solver_points(tmp_path):
    project, shape, _ = axis_drawing_fixture(tmp_path)
    sketch = project["sketches"][0]
    sketch["entities"].append({"entity_id": "reference", "type": "point", "position": [8, 7], "construction": True})
    sketch["constraints"].append({"constraint_id": "reference-fixed", "kind": "fixed", "entity_ids": ["reference"]})
    constraint = sketch["constraints"][4]
    constraint.update(value=10, positions=[0.25, 0.25])
    mapped = _sketch_polygon_distance_faces(shape, project["features"][0], sketch, project["instances"][0], {"cnc": project["instances"][0]}, constraint)
    assert mapped is not None
    assert mapped[1][0] == pytest.approx((10, 5), abs=1e-4)
    assert mapped[1][1] == pytest.approx((20, 15), abs=1e-4)


def test_axis_distance_missing_duplicate_or_shifted_step_wall_stays_source_only(tmp_path):
    project, shape, _ = axis_drawing_fixture(tmp_path)
    for replacement in (cq.Solid.makeBox(40, 30, 4), cq.Solid.makeBox(40, 30, 4).cut(cq.Solid.makeBox(20, 10, 4, cq.Vector(6, 5, 0))).clean()):
        damaged = copy.deepcopy(project)
        damaged["geometry"]["parts"][0]["volume_mm3"] = replacement.Volume()
        projections, statuses = _step_dimension_annotations(damaged, replacement)
        assert projections == []
        assert statuses["dx"].startswith("仅参数索引：")
    duplicate = copy.deepcopy(project)
    duplicate["sketches"].append({**copy.deepcopy(project["sketches"][0]), "sketch_id": "duplicate"})
    duplicate["features"].append({**copy.deepcopy(project["features"][0]), "feature_id": "duplicate", "parameters": {"sketch_id": "duplicate", "length": 4}})
    projections, statuses = _step_dimension_annotations(duplicate, shape)
    assert projections == [] and statuses["dx"].startswith("仅参数索引：不同草图引用同一 STEP")
    sketch = project["sketches"][0]
    repeated_wall = cq.Compound.makeCompound([*shape.Faces(), *(face.copy() for face in shape.Faces())])
    assert _sketch_polygon_distance_faces(repeated_wall, project["features"][0], sketch, project["instances"][0], {"cnc": project["instances"][0]}, sketch["constraints"][4]) is None


@pytest.mark.parametrize("unsupported", ["non-XY", "multiwire", "point-target"])
def test_axis_distance_manufacturing_does_not_expand_other_topologies(tmp_path, unsupported):
    project, shape, _ = axis_drawing_fixture(tmp_path)
    sketch = project["sketches"][0]
    constraint = sketch["constraints"][4]
    if unsupported == "non-XY":
        sketch["plane"] = "XZ"
    elif unsupported == "multiwire":
        other = axis_profile(4, 3)
        for item in other["entities"]:
            item["entity_id"] = "other-" + item["entity_id"]
            item["start"] = [item["start"][0] + 30, item["start"][1] + 15]
            item["end"] = [item["end"][0] + 30, item["end"][1] + 15]
        sketch["entities"].extend(other["entities"])
        sketch["constraints"].extend({"constraint_id": "fixed-" + item["entity_id"], "kind": "fixed", "entity_ids": [item["entity_id"]]} for item in other["entities"])
    else:
        sketch["entities"].append({"entity_id": "reference", "type": "point", "position": [5, 5], "construction": True})
        constraint["entity_ids"][0] = "reference"
    assert _sketch_polygon_distance_faces(shape, project["features"][0], sketch, project["instances"][0], {"cnc": project["instances"][0]}, constraint) is None


def test_old_euclidean_distance_keeps_diagonal_nominal_and_positive_tolerance(tmp_path):
    project, shape, path = axis_drawing_fixture(tmp_path)
    constraint = project["sketches"][0]["constraints"][4]
    constraint.update(kind="distance", value=math.sqrt(500))
    project["drawing_annotations"] = [project["drawing_annotations"][0]]
    projections, statuses = _step_dimension_annotations(project, shape)
    assert statuses == {"dx": "已唯一映射 1 个同版 STEP 子形状"}
    figure = _draw_step_dimension_page(projections[0], _font(), project, file_record(path)["sha256"])
    try:
        arrow = next(item for item in figure.axes[0].texts if getattr(item, "arrow_patch", None) is not None)
        first, second = (arrow.get_position(), arrow.xy)
        assert abs(second[0] - first[0]) == pytest.approx(20, abs=1e-4)
        assert abs(second[1] - first[1]) == pytest.approx(10, abs=1e-4)
        assert not any("ΔX" in item.get_text() for item in figure.axes[0].texts)
    finally:
        plt.close(figure)


@pytest.mark.parametrize("tilt", [False, True])
def test_axis_distance_rotated_instances_use_verified_local_step_axes(tmp_path, tilt):
    from app.cad import _pose_location

    project, shape, path = axis_drawing_fixture(tmp_path)
    angle = math.pi / 6
    rotation = [math.sin(angle / 2), 0, 0, math.cos(angle / 2)] if tilt else [0, 0, math.sin(angle / 2), math.cos(angle / 2)]
    pose = {"translation_mm": [40, 30, 10], "rotation_xyzw": rotation}
    placed = shape.moved(_pose_location(pose))
    cq.exporters.export(placed, str(path))
    actual = cq.importers.importStep(str(path)).val()
    project["instances"][0]["pose"] = pose
    box = actual.BoundingBox()
    project["geometry"]["parts"][0]["bbox"] = {"min": [box.xmin, box.ymin, box.zmin], "max": [box.xmax, box.ymax, box.zmax]}
    projections, statuses = _step_dimension_annotations(project, actual)
    assert len(projections) == 4
    detail = next(item for item in projections if item["annotation"]["annotation_id"] == "dx")
    assert detail["view_name"].startswith("零件局部坐标 / ")
    assert detail["constraint_points"][0] == pytest.approx((5, 5), abs=1e-4)
    assert detail["constraint_points"][1] == pytest.approx((25, 15), abs=1e-4)
    assert detail["model_size"] == pytest.approx((20, 10), abs=1e-4)
    figure = _draw_step_dimension_page(detail, _font(), project, file_record(path)["sha256"])
    try:
        arrow = next(item for item in figure.axes[0].texts if getattr(item, "arrow_patch", None) is not None)
        assert arrow.get_position()[1] == pytest.approx(arrow.xy[1])
        assert abs(arrow.xy[0] - arrow.get_position()[0]) == pytest.approx(20, abs=1e-4)
    finally:
        plt.close(figure)


def test_http_axis_distance_pdf_follows_real_cut_and_retains_signed_historical_revision(tmp_path):
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        stock = cq.Solid.makeBox(40, 30, 4)
        stock_path = tmp_path / "stock.step"
        cq.exporters.export(stock, str(stock_path))
        uploaded = _upload(client, stock_path.read_bytes(), "stock.step")
        assert uploaded.status_code == 200, uploaded.text
        project = uploaded.json()
        url = f"/api/v1/projects/{project['id']}"
        definition_id = next(item["definition_id"] for item in project["part_definitions"] if item["source_has_geometry"])
        material = next(item for item in client.get("/api/v1/catalog/materials").json() if item["process"] == "cnc")
        project = tool(client, url, project, "update_part_manufacturing", {"definition_id": definition_id, "material_id": material["material_id"]})
        sketch = axis_profile(fixed=False)
        sketch["origin"] = [0, 0, 4]
        project = tool(client, url, project, "apply_design_changes", {"idempotency_key": "axis-cut", "changes": [
            {"tool": "create_sketch", "arguments": {"sketch": sketch}},
            {"tool": "create_feature", "arguments": {"feature": {"feature_id": "axis-cut", "name": "轴距切削", "type": "cut", "target_definition_id": definition_id,
                "parameters": {"sketch_id": sketch["sketch_id"], "length": 4, "reverse": True}, "depends_on": []}}},
        ]})
        for item in sketch["constraints"]:
            if not item["kind"].endswith("distance"):
                continue
            annotated = client.post(f"{url}/drawing-annotations", json={"expected_version": project["current_version"], "annotation": {
                "annotation_id": item["constraint_id"], "sketch_id": sketch["sketch_id"], "constraint_id": item["constraint_id"], "kind": "linear", "value": 0.1,
                "source_kind": "user_instruction", "source_reference": "明确有符号轴距公差 ±0.1 mm"}})
            assert annotated.status_code == 200, annotated.text
            project = annotated.json()
        old_version = project["current_version"]
        store = client.app.state.service.store
        old_path = store.artifact_dir(project["id"], old_version) / "model.step"
        old_bytes = old_path.read_bytes()
        artifact_dir = Path(os.environ.get("P95_AXIS_DRAWING_ARTIFACT_DIR", str(tmp_path / "pdf")))
        artifact_dir.mkdir(parents=True, exist_ok=True)
        for length, width in ((20, 10), (28, 14)):
            if length == 28:
                values = {"dx": 28, "dy": 14, "dx-negative": -28, "dy-negative": -14}
                for item in sketch["constraints"]:
                    if item["constraint_id"] in values:
                        item["value"] = values[item["constraint_id"]]
                project = tool(client, url, project, "update_sketch", {"sketch": sketch})
            version = project["current_version"]
            path = store.artifact_dir(project["id"], version) / "model.step"
            actual = cq.importers.importStep(str(path)).val()
            expected = stock.cut(cq.Solid.makeBox(length, width, 4, cq.Vector(5, 5, 0))).clean()
            assert actual.isValid() and len(actual.Solids()) == 1
            assert actual.Volume() == pytest.approx(4800 - 4 * length * width, abs=1e-4)
            assert actual.cut(expected).Volume() == pytest.approx(0, abs=1e-5)
            assert expected.cut(actual).Volume() == pytest.approx(0, abs=1e-5)
            projections, statuses = _step_dimension_annotations(project, actual)
            assert len(projections) == 4 and statuses["dx-zero"].startswith("仅参数索引：零跨度")
            assert all(statuses[name] == "已唯一映射 1 个同版 STEP 子形状" for name in ("dx", "dy", "dx-negative", "dy-negative"))
            response = client.get(f"{url}/export/pdf?version={version}")
            assert response.status_code == 200 and response.content.startswith(b"%PDF-")
            pdf = artifact_dir / f"axis-{length}x{width}-v{version}.pdf"
            pdf.write_bytes(response.content)
            shutil.copyfile(path, artifact_dir / f"axis-{length}x{width}-v{version}.step")
            assert shutil.which("pdftotext"), "Real PDF text acceptance requires Poppler"
            text = subprocess.run(["pdftotext", "-layout", str(pdf), "-"], check=True, capture_output=True, text=True).stdout
            assert f"ΔX {length}" in text and f"ΔX -{length}" in text and f"ΔY {width}" in text and f"ΔY -{width}" in text
            assert "零跨度" in text and "±0.1 mm" in text and file_record(path)["sha256"] in text
        assert old_path.read_bytes() == old_bytes
        historical = client.get(f"{url}/export/pdf?version={old_version}")
        assert historical.status_code == 200
        pdf = artifact_dir / "axis-20x10-history.pdf"
        pdf.write_bytes(historical.content)
        text = subprocess.run(["pdftotext", "-layout", str(pdf), "-"], check=True, capture_output=True, text=True).stdout
        assert "ΔX -20" in text and "ΔY -10" in text and "±0.1 mm" in text and hashlib.sha256(old_bytes).hexdigest() in text
