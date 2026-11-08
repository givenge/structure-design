from sketch_fixtures import authored_arc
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
from app.drawing import (_drawing_schedules, _draw_step_dimension_page, _font,
                         _step_dimension_annotations)
from app.main import create_app
from auth_helpers import login
from test_step_import import _upload


def diameter_profile(profile_kind, diameter=10):
    radius = diameter / 2
    if profile_kind == "circle":
        entities = [{"entity_id": "curve", "type": "circle", "center": [10, 10], "radius": radius}]
    else:
        entities = [
            authored_arc({"entity_id": "curve", "type": "arc", "start": [10 + radius, 10],
             "through": [10, 10 + radius], "end": [10 - radius, 10]}),
            {"entity_id": "chord", "type": "line", "start": [10 - radius, 10], "end": [10 + radius, 10]},
        ]
    constraints = [{"constraint_id": "diameter", "kind": "diameter", "entity_ids": ["curve"], "value": diameter}]
    if profile_kind == "arc":
        constraints.extend([
            {"constraint_id": "angle", "kind": "arc_angle", "entity_ids": ["curve"], "value": -180},
            {"constraint_id": "join-a", "kind": "coincident", "entity_ids": ["curve", "chord"]},
            {"constraint_id": "join-b", "kind": "coincident", "entity_ids": ["chord", "curve"]},
        ])
    return {"sketch_id": "diameter-profile", "name": "直径轮廓", "plane": "XY", "origin": [0, 0, 0],
            "entities": entities, "constraints": constraints}


def drawing_fixture(tmp_path, profile_kind, diameter=10):
    sketch = diameter_profile(profile_kind, diameter)
    radius = diameter / 2
    cutter = cq.Solid.makeCylinder(radius, 4, cq.Vector(10, 10, 0))
    if profile_kind == "arc":
        cutter = cutter.intersect(cq.Solid.makeBox(20, 10, 4, cq.Vector(0, 10, 0)))
    shape = cq.Solid.makeBox(20, 20, 4).cut(cutter).clean()
    path = tmp_path / f"{profile_kind}-{diameter}.step"
    cq.exporters.export(shape, str(path))
    step_shape = cq.importers.importStep(str(path)).val()
    assert step_shape.isValid() and len(step_shape.Solids()) == 1
    assert step_shape.Volume() == pytest.approx(1600 - 4 * math.pi * radius ** 2 / (2 if profile_kind == "arc" else 1))
    project = {
        "id": "diameter-drawing", "name": "直径图纸", "current_version": 1,
        "created_at": "2026-11-04T00:00:00+00:00", "history": [{"at": "2026-11-04T00:00:00+00:00"}],
        "sketches": [sketch],
        "features": [{"feature_id": "cut", "name": "切削", "type": "cut", "depends_on": [],
                      "target_definition_id": "cnc", "parameters": {"sketch_id": sketch["sketch_id"], "length": 4}}],
        "part_definitions": [{"definition_id": "cnc", "name": "CNC件", "manufacturing": {"process": "cnc"}}],
        "instances": [{"instance_id": "cnc", "definition_id": "cnc", "name": "CNC件",
                       "pose": {"translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}}],
        "geometry": {"exact": {"valid": True, "volume_mm3": shape.Volume(), "solid_count": 1},
                     "bounding_box": {"min": [0, 0, 0], "max": [20, 20, 4]},
                     "parts": [{"part_id": "cnc", "name": "CNC件", "kind": "manufactured",
                                "feature_ids": ["cut"], "volume_mm3": shape.Volume(), "solid_count": 1,
                                "bbox": {"min": [0, 0, 0], "max": [20, 20, 4]}}]},
        "drawing_annotations": [{"annotation_id": "diameter", "sketch_id": sketch["sketch_id"],
                                 "constraint_id": "diameter", "kind": "linear", "value": 0.1,
                                 "source_kind": "user_instruction", "source_reference": "直径公差 ±0.1 mm"}],
        "checks": [],
    }
    return project, step_shape, path


def test_diameter_and_concentric_source_index_keep_dimension_and_relation_semantics():
    sketch = diameter_profile("circle")
    sketch["constraints"].append({"constraint_id": "centers", "kind": "concentric", "entity_ids": ["curve", "reference"]})
    dimensions, _ = _drawing_schedules({"sketches": [sketch]})
    assert ["草图", "直径轮廓", "diameter-profile:diameter", "直径轮廓 · 直径 · curve", "10 mm"] in dimensions
    assert ["草图", "直径轮廓", "diameter-profile:centers", "直径轮廓 · 同心 · curve,reference", "关系约束"] in dimensions


@pytest.mark.parametrize("profile_kind", ["circle", "arc"])
@pytest.mark.parametrize("diameter", [10, 12])
def test_diameter_maps_independent_step_radius_and_labels_without_scaling_tolerance(tmp_path, profile_kind, diameter):
    project, shape, path = drawing_fixture(tmp_path, profile_kind, diameter)
    projections, statuses = _step_dimension_annotations(project, shape)
    assert statuses == {"diameter": "已唯一映射 1 个同版 STEP 子形状"}
    assert len(projections) == 1
    detail = projections[0]
    assert detail["subshape_kind"] == f"sketch-{'hole' if profile_kind == 'circle' else 'arc'}-diameter"
    assert detail["annotation"]["parameter"] == "diameter"
    assert detail["shape"].geomType() == "CYLINDER"
    assert detail["shape"]._geomAdaptor().Cylinder().Radius() == pytest.approx(diameter / 2, abs=1e-4)
    assert detail["shape"].Area() == pytest.approx(math.pi * diameter * 4 / (2 if profile_kind == "arc" else 1))
    figure = _draw_step_dimension_page(detail, _font(), project, file_record(path)["sha256"])
    try:
        figure.canvas.draw()
        assert f"Ø{diameter} ±0.1 mm" in [item.get_text() for item in figure.axes[0].texts]
        assert any(item.arrow_patch is not None for item in figure.axes[0].texts)
    finally:
        plt.close(figure)


@pytest.mark.parametrize("profile_kind", ["circle", "arc"])
def test_diameter_missing_or_duplicate_cut_wall_stays_source_only(tmp_path, profile_kind):
    project, shape, _ = drawing_fixture(tmp_path, profile_kind)
    missing = cq.Solid.makeBox(20, 20, 4)
    damaged = copy.deepcopy(project)
    damaged["geometry"]["parts"][0]["volume_mm3"] = missing.Volume()
    projections, statuses = _step_dimension_annotations(damaged, missing)
    assert projections == []
    assert statuses["diameter"].startswith("仅参数索引：")
    duplicate = copy.deepcopy(project)
    duplicate["sketches"].append({**copy.deepcopy(project["sketches"][0]), "sketch_id": "duplicate"})
    duplicate["features"].append({**copy.deepcopy(project["features"][0]), "feature_id": "duplicate",
                                  "parameters": {"sketch_id": "duplicate", "length": 4}})
    projections, statuses = _step_dimension_annotations(duplicate, shape)
    assert projections == []
    assert statuses["diameter"].startswith("仅参数索引：不同草图引用同一 STEP")


@pytest.mark.parametrize("profile_kind", ["circle", "arc"])
def test_diameter_construction_reference_is_not_implicitly_a_manufacturing_target(tmp_path, profile_kind):
    project, shape, _ = drawing_fixture(tmp_path, profile_kind)
    sketch = project["sketches"][0]
    sketch["entities"].append({"entity_id": "reference", "type": "circle", "center": [10, 10], "radius": 2, "construction": True})
    sketch["constraints"].extend([
        {"constraint_id": "reference-fixed", "kind": "fixed", "entity_ids": ["reference"]},
        {"constraint_id": "centers", "kind": "concentric", "entity_ids": ["curve", "reference"]},
    ])
    projections, statuses = _step_dimension_annotations(project, shape)
    assert projections == []
    assert statuses["diameter"].startswith("仅参数索引：")


@pytest.mark.parametrize("profile_kind", ["circle", "arc"])
def test_xy_diameter_keeps_real_tilted_step_instance_mapping(tmp_path, profile_kind):
    from app.cad import _pose_location

    project, shape, _ = drawing_fixture(tmp_path, profile_kind)
    q = math.sin(math.pi / 12) / math.sqrt(2)
    pose = {"translation_mm": [40, 30, 15], "rotation_xyzw": [q, q, 0, math.cos(math.pi / 12)]}
    tilted = shape.moved(_pose_location(pose))
    path = tmp_path / f"tilted-{profile_kind}-diameter.step"
    cq.exporters.export(tilted, str(path))
    actual = cq.importers.importStep(str(path)).val()
    assert actual.isValid() and len(actual.Solids()) == 1
    project["instances"][0]["pose"] = pose
    box = actual.BoundingBox()
    bbox = {"min": [box.xmin, box.ymin, box.zmin], "max": [box.xmax, box.ymax, box.zmax]}
    project["geometry"]["bounding_box"] = bbox
    project["geometry"]["parts"][0]["bbox"] = bbox
    projections, statuses = _step_dimension_annotations(project, actual)
    assert statuses == {"diameter": "已唯一映射 1 个同版 STEP 子形状"}
    assert len(projections) == 1
    assert projections[0]["view_name"].startswith("零件局部坐标 / ")
    assert projections[0]["shape"]._geomAdaptor().Cylinder().Radius() == pytest.approx(5, abs=1e-4)
    figure = _draw_step_dimension_page(projections[0], _font(), project, file_record(path)["sha256"])
    try:
        figure.canvas.draw()
        assert "Ø10 ±0.1 mm" in [item.get_text() for item in figure.axes[0].texts]
    finally:
        plt.close(figure)


def test_equivalent_circle_radius_and_diameter_keep_distinct_sources_but_arc_repeats_are_not_new_dimensions(tmp_path):
    for profile_kind in ("circle", "arc"):
        project, shape, _ = drawing_fixture(tmp_path, profile_kind)
        project["sketches"][0]["constraints"].append({"constraint_id": "radius", "kind": "radius", "entity_ids": ["curve"], "value": 5})
        projections, statuses = _step_dimension_annotations(project, shape)
        if profile_kind == "circle":
            assert len(projections) == 1 and statuses == {"diameter": "已唯一映射 1 个同版 STEP 子形状"}
        else:
            assert projections == [] and statuses["diameter"].startswith("仅参数索引：")


def tool(client, url, project, name, arguments):
    response = client.post(f"{url}/tools", json={"tool": name, "expected_version": project["current_version"], "arguments": arguments})
    assert response.status_code == 200, response.text
    return response.json()["project"]


@pytest.mark.parametrize("profile_kind", ["circle", "arc"])
def test_http_diameter_pdf_follows_twelve_mm_and_retains_old_ten_mm_revision(tmp_path, profile_kind):
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        stock_path = tmp_path / "stock.step"
        cq.exporters.export(cq.Solid.makeBox(20, 20, 20), str(stock_path))
        uploaded = _upload(client, stock_path.read_bytes(), "stock.step")
        assert uploaded.status_code == 200, uploaded.text
        project = uploaded.json()
        url = f"/api/v1/projects/{project['id']}"
        definition_id = next(item["definition_id"] for item in project["part_definitions"] if item["source_has_geometry"])
        material = next(item for item in client.get("/api/v1/catalog/materials").json() if item["process"] == "cnc")
        project = tool(client, url, project, "update_part_manufacturing", {"definition_id": definition_id, "material_id": material["material_id"]})
        sketch = diameter_profile(profile_kind)
        sketch["origin"] = [0, 0, 20]
        project = tool(client, url, project, "apply_design_changes", {"idempotency_key": "diameter-cut", "changes": [
            {"tool": "create_sketch", "arguments": {"sketch": sketch}},
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": "diameter-cut", "name": "直径切削", "type": "cut", "target_definition_id": definition_id,
                "parameters": {"sketch_id": sketch["sketch_id"], "length": 20, "reverse": True}, "depends_on": []}}},
        ]})
        annotated = client.post(f"{url}/drawing-annotations", json={"expected_version": project["current_version"], "annotation": {
            "annotation_id": "diameter", "sketch_id": sketch["sketch_id"], "constraint_id": "diameter", "kind": "linear", "value": 0.1,
            "source_kind": "user_instruction", "source_reference": "明确直径公差 ±0.1 mm"}})
        assert annotated.status_code == 200, annotated.text
        project = annotated.json()
        original_version = project["current_version"]
        store = client.app.state.service.store
        old_path = store.artifact_dir(project["id"], original_version) / "model.step"
        old_bytes = old_path.read_bytes()
        artifact_dir = Path(os.environ.get("P95_DRAWING_ARTIFACT_DIR", str(tmp_path / "pdf")))
        artifact_dir.mkdir(parents=True, exist_ok=True)
        for diameter in (10, 12):
            if diameter == 12:
                sketch["constraints"][0]["value"] = 12
                project = tool(client, url, project, "update_sketch", {"sketch": sketch})
            version = project["current_version"]
            path = store.artifact_dir(project["id"], version) / "model.step"
            shape = cq.importers.importStep(str(path)).val()
            assert shape.isValid() and len(shape.Solids()) == 1
            assert shape.Volume() == pytest.approx(8000 - 20 * math.pi * (diameter / 2) ** 2 / (2 if profile_kind == "arc" else 1), abs=1e-4)
            projections, statuses = _step_dimension_annotations(project, shape)
            assert statuses == {"diameter": "已唯一映射 1 个同版 STEP 子形状"}
            assert projections[0]["shape"]._geomAdaptor().Cylinder().Radius() == pytest.approx(diameter / 2, abs=1e-4)
            response = client.get(f"{url}/export/pdf?version={version}")
            assert response.status_code == 200 and response.content.startswith(b"%PDF-")
            pdf = artifact_dir / f"{profile_kind}-D{diameter}-v{version}.pdf"
            pdf.write_bytes(response.content)
            assert file_record(path)["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
            pdftotext = shutil.which("pdftotext")
            assert pdftotext, "Real PDF text acceptance requires Poppler"
            text = subprocess.run([pdftotext, "-layout", str(pdf), "-"], check=True, capture_output=True, text=True).stdout
            assert f"Ø{diameter}" in text and "±0.1 mm" in text
            assert file_record(path)["sha256"] in text
        assert old_path.read_bytes() == old_bytes
        historical = client.get(f"{url}/export/pdf?version={original_version}")
        assert historical.status_code == 200
        old_pdf = artifact_dir / f"{profile_kind}-D10-history.pdf"
        old_pdf.write_bytes(historical.content)
        text = subprocess.run([pdftotext, "-layout", str(old_pdf), "-"], check=True, capture_output=True, text=True).stdout
        assert "Ø10" in text and "±0.1 mm" in text and hashlib.sha256(old_bytes).hexdigest() in text
