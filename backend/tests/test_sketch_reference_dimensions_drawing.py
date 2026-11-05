"""Reference dimensions use same-revision measurements and never become tolerances."""

import copy
import hashlib
import math
import os
from pathlib import Path
import shutil
import subprocess

import cadquery as cq
from fastapi.testclient import TestClient
import pytest

from app.cad import build_geometry
from app.drawing import _drawing_annotation_rows, _drawing_schedules, _step_dimension_annotations
from app.main import create_app
from app.sketch_solver import solve_sketch
from auth_helpers import login
from test_point_datum_references import artifact_bytes
from test_sketch_axis_distance_drawing import axis_drawing_fixture
from test_sketch_diameter_drawing import diameter_profile, drawing_fixture, tool
from test_sketch_points_tangent_references import preview
from test_step_import import _upload


def reference(kind, ids, positions=None):
    result = {"constraint_id": "ref-" + kind, "kind": kind, "entity_ids": ids,
              "driving": False, "value": None}
    if positions is not None:
        result["positions"] = positions
    return result


def schedule_project(kind="length", measured=12):
    return {"current_version": 3, "sketches": [{
        "sketch_id": "profile", "name": "参考轮廓", "plane": "XY",
        "entities": [{"entity_id": "curve", "type": "line"}],
        "constraints": [reference(kind, ["curve"])],
    }], "geometry": {"design_version": 3, "sketch_reports": [{
        "sketch_id": "profile", "status": "underconstrained",
        "reference_dimensions": [{"constraint_id": "ref-" + kind, "kind": kind, "value": measured}],
    }]}}


def reference_row(project):
    return next(row for row in _drawing_schedules(project)[0] if row[2].startswith("profile:ref-"))


@pytest.mark.parametrize("kind,measured,unit", [
    ("length", 12, "mm"), ("radius", 6, "mm"), ("diameter", 12, "mm"),
    ("distance", 0, "mm"), ("horizontal_distance", -12, "mm"),
    ("vertical_distance", 0, "mm"), ("angle", -90, "°"),
    ("orientation", -180, "°"), ("arc_angle", -180, "°"),
])
def test_reference_schedule_uses_measured_value_and_correct_unit(kind, measured, unit):
    row = reference_row(schedule_project(kind, measured))
    assert row[4] == f"参考尺寸（实测） {measured:g} {unit}"
    assert "关系约束" not in row[4]


@pytest.mark.parametrize("damage", ["missing", "stale", "failed", "wrong-id", "wrong-kind", "duplicate", "nonfinite", "duplicate-report"])
def test_reference_schedule_never_displays_stale_failed_or_unmatched_measurement(damage):
    project = schedule_project()
    report = project["geometry"]["sketch_reports"][0]
    if damage == "missing":
        project["geometry"] = None
    elif damage == "stale":
        project["geometry"]["design_version"] = 2
    elif damage == "failed":
        report["status"] = "contradictory"
    elif damage == "wrong-id":
        report["reference_dimensions"][0]["constraint_id"] = "different"
    elif damage == "wrong-kind":
        report["reference_dimensions"][0]["kind"] = "radius"
    elif damage == "duplicate":
        report["reference_dimensions"].append(copy.deepcopy(report["reference_dimensions"][0]))
    elif damage == "duplicate-report":
        project["geometry"]["sketch_reports"].append({**copy.deepcopy(report), "status": "contradictory"})
    else:
        report["reference_dimensions"][0]["value"] = math.inf
    assert reference_row(project)[4] == "参考尺寸（未求解）"


@pytest.mark.parametrize("profile_kind", ["circle", "arc"])
def test_reference_does_not_disable_existing_diameter_step_projection(tmp_path, profile_kind):
    project, shape, _ = drawing_fixture(tmp_path, profile_kind)
    project["sketches"][0]["constraints"].append(reference("radius", ["curve"]))
    projections, statuses = _step_dimension_annotations(project, shape)
    assert len(projections) == 1
    assert statuses == {"diameter": "已唯一映射 1 个同版 STEP 子形状"}


def test_reference_does_not_disable_existing_signed_axis_step_projection(tmp_path):
    project, shape, _ = axis_drawing_fixture(tmp_path)
    project["sketches"][0]["constraints"].append(reference("length", ["bottom"]))
    projections, statuses = _step_dimension_annotations(project, shape)
    assert len(projections) == 4
    assert statuses["dx"] == "已唯一映射 1 个同版 STEP 子形状"


def test_reference_annotation_stays_source_only_even_when_raw_project_contains_it(tmp_path):
    project, shape, _ = drawing_fixture(tmp_path, "circle")
    project["sketches"][0]["constraints"][0].update(driving=False, value=None)
    projections, statuses = _step_dimension_annotations(project, shape)
    assert projections == []
    assert statuses["diameter"] == "仅参数索引：参考尺寸不能作为制造公差目标"
    with pytest.raises(ValueError, match="参考尺寸不能作为制造公差目标"):
        _drawing_annotation_rows(project)


def profile_references(profile_kind):
    constraints = [reference(kind, ["curve"]) for kind in ("radius", "diameter", "length")]
    if profile_kind == "arc":
        constraints.extend([
            reference("arc_angle", ["curve"]), reference("orientation", ["chord"]),
            reference("angle", ["curve", "chord"]),
            reference("distance", ["curve", "chord"], [1, 0]),
            reference("horizontal_distance", ["curve", "chord"], [0, 0]),
            reference("vertical_distance", ["curve", "chord"], [0, 0]),
        ])
    return constraints


def assert_reference_values(project, profile_kind, diameter):
    report = project["geometry"]["sketch_reports"][0]
    plain = copy.deepcopy(project["sketches"][0])
    plain["constraints"] = [item for item in plain["constraints"] if item.get("driving", True)]
    plain_report, _, edges = solve_sketch(plain, return_entity_edges=True)
    assert report["degrees_of_freedom"] == plain_report["degrees_of_freedom"]
    assert report["redundant_constraints"] == plain_report["redundant_constraints"]
    values = {item["kind"]: item["value"] for item in report["reference_dimensions"]}
    assert len(values) == (9 if profile_kind == "arc" else 3)
    assert values["radius"] == pytest.approx(diameter / 2, abs=1e-5)
    assert values["diameter"] == pytest.approx(diameter, abs=1e-5)
    assert values["length"] == pytest.approx(math.pi * diameter / (2 if profile_kind == "arc" else 1), abs=1e-5)
    if profile_kind == "arc":
        assert values["arc_angle"] == pytest.approx(-180, abs=1e-5)
        arc, chord = edges["curve"], edges["chord"]
        delta = chord.startPoint() - arc.startPoint()
        assert values["distance"] == pytest.approx((chord.startPoint() - arc.endPoint()).Length, abs=1e-5)
        assert values["horizontal_distance"] == pytest.approx(delta.x, abs=1e-5)
        assert values["vertical_distance"] == pytest.approx(delta.y, abs=1e-5)
        direction = chord.endPoint() - chord.startPoint()
        orientation = (math.degrees(math.atan2(direction.y, direction.x)) + 180) % 360 - 180
        assert values["orientation"] == pytest.approx(orientation, abs=1e-5)
        assert values["angle"] == pytest.approx(-90, abs=1e-5)
    for row in _drawing_schedules(project)[0]:
        if ":ref-" in row[2]:
            assert row[4].startswith("参考尺寸（实测） ") and "关系约束" not in row[4]
    return report, edges


def assert_pdf_reference(pdf, step_bytes, diameter):
    assert shutil.which("pdftotext"), "Real reference PDF acceptance requires Poppler"
    text = subprocess.run(["pdftotext", "-raw", str(pdf), "-"], check=True, capture_output=True, text=True).stdout
    compact = "".join(text.split())
    assert "参考尺寸（实测）" in compact
    assert f"Ø{diameter}" in text and "±0.1 mm" in text
    assert hashlib.sha256(step_bytes).hexdigest() in compact
    return text


@pytest.mark.parametrize("profile_kind", ["circle", "arc"])
def test_http_reference_pdf_tracks_solved_material_history_json_and_keeps_driving_tolerance(tmp_path, profile_kind):
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        stock = cq.Solid.makeBox(20, 20, 20)
        path = tmp_path / "stock.step"
        cq.exporters.export(stock, str(path))
        uploaded = _upload(client, path.read_bytes(), "stock.step")
        assert uploaded.status_code == 200, uploaded.text
        project = uploaded.json()
        url = f"/api/v1/projects/{project['id']}"
        definition_id = next(item["definition_id"] for item in project["part_definitions"] if item["source_has_geometry"])
        material = next(item for item in client.get("/api/v1/catalog/materials").json() if item["process"] == "cnc")
        project = tool(client, url, project, "update_part_manufacturing", {"definition_id": definition_id, "material_id": material["material_id"]})
        sketch = diameter_profile(profile_kind)
        sketch["origin"] = [0, 0, 20]
        project = tool(client, url, project, "apply_design_changes", {"idempotency_key": "reference-cut", "changes": [
            {"tool": "create_sketch", "arguments": {"sketch": sketch}},
            {"tool": "create_feature", "arguments": {"feature": {"feature_id": "reference-cut", "name": "参考尺寸切削", "type": "cut",
                "target_definition_id": definition_id, "parameters": {"sketch_id": sketch["sketch_id"], "length": 20, "reverse": True}, "depends_on": []}}},
        ]})
        annotated = client.post(f"{url}/drawing-annotations", json={"expected_version": project["current_version"], "annotation": {
            "annotation_id": "diameter", "sketch_id": sketch["sketch_id"], "constraint_id": "diameter", "kind": "linear", "value": 0.1,
            "source_kind": "user_instruction", "source_reference": "驱动直径公差 ±0.1 mm"}})
        assert annotated.status_code == 200, annotated.text
        project = annotated.json()
        store = client.app.state.service.store
        before_report = copy.deepcopy(project["geometry"]["sketch_reports"][0])
        before_step = cq.importers.importStep(str(store.artifact_dir(project["id"], project["current_version"]) / "model.step")).val()
        sketch = copy.deepcopy(project["sketches"][0])
        sketch["constraints"].extend(profile_references(profile_kind))
        project = tool(client, url, project, "update_sketch", {"sketch": sketch})
        artifacts = Path(os.environ.get("P95_REFERENCE_DRAWING_ARTIFACT_DIR", str(tmp_path / "pdf")))
        artifacts.mkdir(parents=True, exist_ok=True)
        old_version, old_step, old_pdf = None, None, None
        for diameter in (10, 12):
            if diameter == 12:
                sketch = copy.deepcopy(project["sketches"][0])
                next(item for item in sketch["constraints"] if item["constraint_id"] == "diameter")["value"] = diameter
                project = tool(client, url, project, "update_sketch", {"sketch": sketch})
            version = project["current_version"]
            step_path = store.artifact_dir(project["id"], version) / "model.step"
            step_bytes = step_path.read_bytes()
            actual = cq.importers.importStep(str(step_path)).val()
            report, plain_edges = assert_reference_values(project, profile_kind, diameter)
            plain_curve = plain_edges["curve"]
            center = plain_curve.arcCenter()
            cutter = cq.Solid.makeCylinder(diameter / 2, 20, cq.Vector(center.x, center.y, 0))
            if profile_kind == "arc":
                radial = plain_curve.startPoint() - center
                middle = plain_curve.positionAt(0.5) - center
                theta = math.degrees(math.atan2(radial.y, radial.x))
                upper = radial.x * middle.y - radial.y * middle.x > 0
                half_box = cq.Solid.makeBox(diameter, diameter / 2, 20,
                    cq.Vector(-diameter / 2, 0 if upper else -diameter / 2, 0))
                half_box = half_box.moved(cq.Location(cq.Vector(center.x, center.y, 0), cq.Vector(0, 0, 1), theta))
                cutter = cutter.intersect(half_box)
            expected = stock.cut(cutter).clean()
            assert actual.isValid() and len(actual.Solids()) == 1
            assert actual.cut(expected).Volume() < 1e-4 and expected.cut(actual).Volume() < 1e-4
            if diameter == 10:
                assert report["degrees_of_freedom"] == before_report["degrees_of_freedom"]
                assert report["redundant_constraints"] == before_report["redundant_constraints"]
                assert actual.cut(before_step).Volume() < 1e-4 and before_step.cut(actual).Volume() < 1e-4
            result = preview(client, url, project, project["sketches"][0])
            assert result["source_version"] == version
            assert result["report"]["reference_dimensions"] == report["reference_dimensions"]
            projections, statuses = _step_dimension_annotations(project, actual)
            assert len(projections) == 1 and statuses == {"diameter": "已唯一映射 1 个同版 STEP 子形状"}
            response = client.get(f"{url}/export/pdf?version={version}")
            assert response.status_code == 200 and response.content.startswith(b"%PDF-")
            pdf = artifacts / f"{profile_kind}-D{diameter}-v{version}.pdf"
            pdf.write_bytes(response.content)
            (artifacts / f"{profile_kind}-D{diameter}-v{version}.step").write_bytes(step_bytes)
            assert_pdf_reference(pdf, step_bytes, diameter)
            if diameter == 10:
                old_version, old_step, old_pdf = version, step_bytes, response.content
        snapshot, versions, files = store.load_raw(project["id"]), store.versions(project["id"]), artifact_bytes(store, project)
        for constraint_id in ("ref-diameter", "ref-length"):
            rejected = client.post(f"{url}/drawing-annotations", json={"expected_version": project["current_version"], "annotation": {
                "annotation_id": "false-target", "sketch_id": sketch["sketch_id"], "constraint_id": constraint_id, "kind": "linear", "value": 0.1,
                "source_kind": "user_instruction", "source_reference": "参考实测不是制造驱动目标"}})
            assert rejected.status_code == 422 and rejected.json()["detail"]["code"] == "invalid_drawing_annotation"
            assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
            assert artifact_bytes(store, project) == files
        illegal = copy.deepcopy(project["sketches"][0])
        next(item for item in illegal["constraints"] if item["constraint_id"] == "diameter").update(driving=False, value=None)
        rejected = client.post(f"{url}/tools", json={"tool": "update_sketch", "expected_version": project["current_version"], "arguments": {"sketch": illegal}})
        assert rejected.status_code == 422 and rejected.json()["detail"]["code"] == "invalid_parameters"
        assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
        assert artifact_bytes(store, project) == files
        historical = client.get(f"{url}/export/pdf?version={old_version}")
        assert historical.status_code == 200 and historical.content == old_pdf
        (artifacts / f"{profile_kind}-D10-history.pdf").write_bytes(historical.content)
        assert (store.artifact_dir(project["id"], old_version) / "model.step").read_bytes() == old_step
        exported = client.get(f"{url}/export/json?version={project['current_version']}")
        assert exported.status_code == 200
        response = client.post("/api/v1/projects/imports/json", json=exported.json())
        assert response.status_code == 200, response.text
        imported = response.json()
        assert imported["id"] != project["id"] and imported["current_version"] == 1
        assert imported["sketches"] == project["sketches"]
        assert_reference_values(imported, profile_kind, 12)
        imported_step = store.artifact_dir(imported["id"], 1) / "model.step"
        actual = cq.importers.importStep(str(imported_step)).val()
        assert actual.isValid() and len(actual.Solids()) == 1
        assert actual.cut(expected).Volume() < 1e-4 and expected.cut(actual).Volume() < 1e-4
        response = client.get(f"/api/v1/projects/{imported['id']}/export/pdf?version=1")
        assert response.status_code == 200
        pdf = artifacts / f"{profile_kind}-D12-json-v1.pdf"
        pdf.write_bytes(response.content)
        (artifacts / f"{profile_kind}-D12-json-v1.step").write_bytes(imported_step.read_bytes())
        assert_pdf_reference(pdf, imported_step.read_bytes(), 12)
        assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
