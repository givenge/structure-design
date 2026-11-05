"""Two-anchor symmetry is a source relation, never a manufacturing dimension."""

import copy
import hashlib
import os
from pathlib import Path
import shutil
import subprocess

import cadquery as cq
from fastapi.testclient import TestClient
import pytest

from app.drawing import _drawing_schedules
from app.cad import build_geometry
from app.main import create_app
from auth_helpers import login
from test_sketch_diameter_drawing import tool
from test_sketch_symmetry import symmetric_rectangle, symmetric_stadium
from test_sketch_points_tangent_references import blank_project, preview
from test_point_datum_references import artifact_bytes


def symmetry_schedule(entities, ids, positions=None):
    constraint = {"constraint_id": "sym", "kind": "symmetry", "entity_ids": ids}
    if positions is not None:
        constraint["positions"] = positions
    sketch = {"sketch_id": "symmetric", "name": "对称轮廓", "plane": "XY",
              "entities": entities, "constraints": [constraint]}
    rows, _ = _drawing_schedules({"sketches": [sketch]})
    row = next(item for item in rows if item[2] == "symmetric:sym")
    assert row[3] == "对称轮廓 · 两锚点对称 · " + ",".join(ids)
    return row[4]


def test_symmetry_schedule_names_curve_parameters_and_point_center_roles():
    displayed = symmetry_schedule([
        {"entity_id": "left", "type": "line"},
        {"entity_id": "right", "type": "arc"},
        {"entity_id": "center", "type": "point"},
    ], ["left", "right", "center"], [0.25, 0.75])
    assert displayed == ("关系约束；A=left（曲线参数 t=0.25）；B=right（曲线参数 t=0.75）；"
                         "对称中心=center（点位置）")


def test_symmetry_schedule_point_parameters_are_ignored_and_basis_is_infinite_axis():
    displayed = symmetry_schedule([
        {"entity_id": "a", "type": "point"},
        {"entity_id": "b", "type": "point"},
        {"entity_id": "axis", "type": "line"},
    ], ["a", "b", "axis"], [0.25, 0.75])
    assert displayed == ("关系约束；A=a（点位置）；B=b（点位置）；"
                         "对称轴=axis（无限支撑线）")


def test_symmetry_schedule_same_curve_keeps_two_slots_and_default_parameters():
    displayed = symmetry_schedule([
        {"entity_id": "curve", "type": "line"},
        {"entity_id": "axis", "type": "line"},
    ], ["curve", "curve", "axis"])
    assert displayed == ("关系约束；A=curve（曲线参数 t=1）；B=curve（曲线参数 t=0）；"
                         "对称轴=axis（无限支撑线）")


def test_symmetry_schedule_circle_anchors_are_centers_without_seam_parameters():
    displayed = symmetry_schedule([
        {"entity_id": "small", "type": "circle", "radius": 2},
        {"entity_id": "large", "type": "circle", "radius": 5},
        {"entity_id": "center", "type": "point"},
    ], ["small", "large", "center"], [0.2, 0.8])
    assert displayed == ("关系约束；A=small（圆心）；B=large（圆心）；"
                         "对称中心=center（点位置）")
    assert "mm" not in displayed and "positions=" not in displayed


def symmetry_profile(profile_kind):
    sketch = symmetric_rectangle() if profile_kind == "rectangle" else symmetric_stadium()
    center_id = sketch["entities"][-1]["entity_id"]
    sketch["entities"][-1]["entity_id"] = "center"
    for constraint in sketch["constraints"]:
        constraint["entity_ids"] = ["center" if item == center_id else item for item in constraint["entity_ids"]]
        if constraint["kind"] == "symmetry":
            constraint["constraint_id"] = "symmetry"
    sketch.update(sketch_id="symmetry-profile", name="对称" + ("矩形" if profile_kind == "rectangle" else "槽形"))
    return sketch


def independent_profile_solid(profile_kind, length, width_or_radius, center):
    x, y = center
    if profile_kind == "rectangle":
        return cq.Solid.makeBox(length, width_or_radius, 4, cq.Vector(x - length / 2, y - width_or_radius / 2, 0))
    result = cq.Solid.makeBox(length, 2 * width_or_radius, 4, cq.Vector(x - length / 2, y - width_or_radius, 0))
    for cx in (x - length / 2, x + length / 2):
        result = result.fuse(cq.Solid.makeCylinder(width_or_radius, 4, cq.Vector(cx, y, 0)))
    return result.clean()


def assert_actual_profile_anchors(result, profile_kind, length, width_or_radius, center):
    entities = {item["entity_id"]: item for item in result["entities"]}
    x, y = center
    half_height = width_or_radius / 2 if profile_kind == "rectangle" else width_or_radius
    corners = [(x - length / 2, y - half_height), (x + length / 2, y - half_height),
               (x + length / 2, y + half_height), (x - length / 2, y + half_height)]
    for index, name in enumerate(("bottom", "right", "top", "left")):
        assert entities[name]["start"] == pytest.approx(corners[index], abs=1e-5)
        assert entities[name]["end"] == pytest.approx(corners[(index + 1) % 4], abs=1e-5)
    assert entities["center"]["position"] == pytest.approx(center, abs=1e-6)
    if profile_kind == "stadium":
        assert entities["left"]["through"] == pytest.approx([x - length / 2 - half_height, y], abs=1e-5)
        assert entities["right"]["through"] == pytest.approx([x + length / 2 + half_height, y], abs=1e-5)


def assert_pdf_relation(pdf, project, step_bytes, profile_kind):
    assert shutil.which("pdftotext"), "Real PDF source acceptance requires Poppler"
    text = subprocess.run(["pdftotext", "-raw", str(pdf), "-"], check=True, capture_output=True, text=True).stdout
    compact = "".join(text.split())
    assert "两锚点对称" in compact and "关系约束" in compact
    assert "对称中心=center（点位置）" in compact
    for entity_id in (("bottom", "top") if profile_kind == "rectangle" else ("left", "right")):
        assert f"={entity_id}（曲线参数t=0.5）" in compact
    assert hashlib.sha256(step_bytes).hexdigest() in compact
    assert "对称度" not in text
    row = next(row for row in _drawing_schedules(project)[0] if row[2] == "symmetry-profile:symmetry")
    assert row[4].startswith("关系约束；A=") and "mm" not in row[4]
    return text


@pytest.mark.parametrize("profile_kind", ["rectangle", "stadium"])
def test_http_symmetry_relation_pdf_tracks_real_centered_material_and_retains_history(tmp_path, profile_kind):
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        initial_version = project["current_version"]
        sketch = symmetry_profile(profile_kind)
        project = tool(client, url, project, "apply_design_changes", {
            "idempotency_key": "symmetry-drawing", "changes": [
                {"tool": "create_sketch", "arguments": {"sketch": sketch}},
                {"tool": "create_feature", "arguments": {"feature": {
                    "feature_id": "symmetry-solid", "name": "对称轮廓拉伸", "type": "extrude",
                    "parameters": {"sketch_id": sketch["sketch_id"], "length": 4}, "depends_on": []}}},
            ]})
        assert project["current_version"] == initial_version + 1
        store = client.app.state.service.store
        artifacts = Path(os.environ.get("P95_SYMMETRY_DRAWING_ARTIFACT_DIR", str(tmp_path / "pdf")))
        artifacts.mkdir(parents=True, exist_ok=True)
        old_version, old_step, old_pdf = None, None, None
        for length, width_or_radius, center in ((20, 10 if profile_kind == "rectangle" else 5, [0, 0]),
                                                (28, 14 if profile_kind == "rectangle" else 6, [12, 11])):
            if length == 28:
                sketch = copy.deepcopy(project["sketches"][0])
                values = ({"width": 28, "height": 14}
                          if profile_kind == "rectangle" else {"length": 28, "radius": 6})
                for item in sketch["constraints"]:
                    if item["constraint_id"] in values:
                        item["value"] = values[item["constraint_id"]]
                next(item for item in sketch["entities"] if item["entity_id"] == "center")["position"] = center
                version = project["current_version"]
                project = tool(client, url, project, "update_sketch", {"sketch": sketch})
                assert project["current_version"] == version + 1
            version = project["current_version"]
            path = store.artifact_dir(project["id"], version) / "model.step"
            step_bytes = path.read_bytes()
            actual = cq.importers.importStep(str(path)).val()
            expected = independent_profile_solid(profile_kind, length, width_or_radius, center)
            assert actual.isValid() and len(actual.Solids()) == 1
            assert actual.Volume() == pytest.approx(expected.Volume(), abs=1e-4)
            assert actual.cut(expected).Volume() < 1e-4 and expected.cut(actual).Volume() < 1e-4
            report = project["geometry"]["sketch_reports"][0]
            assert report["degrees_of_freedom"] == 0 and report["closed_wire_count"] == 1
            assert report["status"] in ("fully_constrained", "overconstrained")
            result = preview(client, url, project, project["sketches"][0])
            assert result["source_version"] == version
            assert_actual_profile_anchors(result, profile_kind, length, width_or_radius, center)
            response = client.get(f"{url}/export/pdf?version={version}")
            assert response.status_code == 200 and response.content.startswith(b"%PDF-")
            pdf = artifacts / f"{profile_kind}-{length}-v{version}.pdf"
            pdf.write_bytes(response.content)
            (artifacts / f"{profile_kind}-{length}-v{version}.step").write_bytes(step_bytes)
            assert_pdf_relation(pdf, project, step_bytes, profile_kind)
            if length == 20:
                old_version, old_step, old_pdf = version, step_bytes, response.content
        snapshot, versions, files = store.load_raw(project["id"]), store.versions(project["id"]), artifact_bytes(store, project)
        annotated = client.post(f"{url}/drawing-annotations", json={"expected_version": project["current_version"], "annotation": {
            "annotation_id": "not-a-dimension", "sketch_id": "symmetry-profile", "constraint_id": "symmetry", "kind": "linear", "value": 0.1,
            "source_kind": "user_instruction", "source_reference": "对称关系不作尺寸或GD&T"}})
        assert annotated.status_code == 422 and annotated.json()["detail"]["code"] == "invalid_drawing_annotation"
        assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
        assert artifact_bytes(store, project) == files
        failed = copy.deepcopy(project["sketches"][0])
        failed["entities"] = copy.deepcopy(result["entities"])
        failed["constraints"].extend({"constraint_id": f"fixed-{name}", "kind": "fixed", "entity_ids": [name]}
                                     for name in ("bottom", "right", "top", "left"))
        consistent = preview(client, url, project, failed)
        assert consistent["report"]["status"] in ("fully_constrained", "overconstrained")
        assert consistent["report"]["degrees_of_freedom"] == 0
        next(item for item in failed["entities"] if item["entity_id"] == "center")["position"] = [100, 100]
        result = preview(client, url, project, failed)
        assert result["report"]["status"] == "contradictory" and result["entities"] == []
        rejected = client.post(f"{url}/tools", json={"tool": "update_sketch", "expected_version": project["current_version"],
                                                   "arguments": {"sketch": failed}})
        assert rejected.status_code == 422 and rejected.json()["detail"]["code"] == "geometry_failure"
        assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
        assert artifact_bytes(store, project) == files
        historical = client.get(f"{url}/export/pdf?version={old_version}")
        assert historical.status_code == 200 and historical.content == old_pdf
        (artifacts / f"{profile_kind}-20-history.pdf").write_bytes(historical.content)
        assert (store.artifact_dir(project["id"], old_version) / "model.step").read_bytes() == old_step
        exported = client.get(f"{url}/export/json?version={project['current_version']}")
        assert exported.status_code == 200, exported.text
        imported_response = client.post("/api/v1/projects/imports/json", json=exported.json())
        assert imported_response.status_code == 200, imported_response.text
        imported = imported_response.json()
        assert imported["id"] != project["id"] and imported["current_version"] == 1
        assert imported["sketches"] == project["sketches"]
        imported_step = store.artifact_dir(imported["id"], 1) / "model.step"
        imported_shape = cq.importers.importStep(str(imported_step)).val()
        assert imported_shape.isValid() and len(imported_shape.Solids()) == 1
        expected = independent_profile_solid(profile_kind, 28, 14 if profile_kind == "rectangle" else 6, [12, 11])
        assert imported_shape.cut(expected).Volume() < 1e-4 and expected.cut(imported_shape).Volume() < 1e-4
        imported_pdf_response = client.get(f"/api/v1/projects/{imported['id']}/export/pdf?version=1")
        assert imported_pdf_response.status_code == 200
        imported_pdf = artifacts / f"{profile_kind}-28-json-v1.pdf"
        imported_pdf.write_bytes(imported_pdf_response.content)
        (artifacts / f"{profile_kind}-28-json-v1.step").write_bytes(imported_step.read_bytes())
        assert_pdf_relation(imported_pdf, imported, imported_step.read_bytes(), profile_kind)
        assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
