import hashlib
import re
import shutil
import subprocess

import cadquery as cq
import pytest
from pydantic import ValidationError
from fastapi.testclient import TestClient

from app.domain import Datum, DrawingAnnotation, Project, brep_reference_id
from app.drawing import _drawing_annotation_rows, _step_dimension_annotations, create_drawing_pdf
from app.main import create_app
from auth_helpers import login


GDT_CASES = (
    ("flatness", 0.05, [], "user_instruction", "acceptance instruction F", "平面度"),
    ("parallelism", 0.1, ["datum-a"], "standard", "acceptance standard P", "平行度"),
    ("perpendicularity", 0.2, ["datum-b", "datum-a"], "document", "acceptance document N", "垂直度"),
    ("position", 0.25, ["datum-c", "datum-a", "datum-b"], "document", "acceptance document T", "位置度"),
)


@pytest.fixture
def gdt_project(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        login(client)
        created = client.post("/api/v1/projects", json={"name": "GD&T acceptance", "template_id": "enclosure"})
        assert created.status_code == 200, created.text
        project = created.json()
        url = f"/api/v1/projects/{project['id']}"
        response = client.post(f"{url}/tools", json={
            "tool": "apply_design_changes", "expected_version": 1,
            "arguments": {"idempotency_key": "gdt-datums", "changes": [
                {"tool": "create_datum", "arguments": {"definition_id": definition_id,
                    "datum": {"datum_id": datum_id, "name": name, "kind": "plane"}}}
                for definition_id, datum_id, name in (
                    ("shell", "datum-a", "基准 A"), ("shell", "datum-b", "基准 B"),
                    ("shell", "datum-c", "基准 C"), ("lid", "lid-datum", "盖板基准"),
                )
            ]},
        })
        assert response.status_code == 200, response.text
        yield client, url, response.json()["project"]


def _add_gdt_annotations(client, url, project):
    for symbol, value, datums, source_kind, source_reference, _ in GDT_CASES:
        version = project["current_version"]
        annotation = {
            "annotation_id": symbol, "feature_id": "shell", "parameter": "length",
            "kind": "geometric", "value": value, "symbol": symbol, "datum_ids": datums,
            "source_kind": source_kind, "source_reference": f"  {source_reference}  ",
        }
        response = client.post(f"{url}/drawing-annotations", json={
            "expected_version": version, "annotation": annotation,
        })
        assert response.status_code == 200, response.text
        project = response.json()
        assert project["current_version"] == project["geometry"]["design_version"] == version + 1
        assert project["drawing_annotations"][-1] == {
            **annotation, "source_reference": source_reference, "sketch_id": None, "constraint_id": None,
            "brep_part_id": None, "brep_reference_id": None, "brep_design_version": None, "brep_source_key": None,
            "brep_point_role": None, "brep_endpoint_source_key": None, "topology_origin": None,
        }
    return project


def test_manual_save_batches_geometry_and_drawing_changes_into_one_revision(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
        url = f"/api/v1/projects/{project['id']}"
        response = client.post(f"{url}/tools", json={
            "tool": "apply_design_changes", "expected_version": 1,
            "arguments": {"idempotency_key": "manual-save-once", "changes": [
                {"tool": "update_feature_parameters", "arguments": {
                    "feature_id": "shell", "parameters": {"wall_thickness": 2.4},
                }},
                {"tool": "add_drawing_annotation", "arguments": {"annotation": {
                    "annotation_id": "manual-wall-tolerance", "feature_id": "shell",
                    "parameter": "wall_thickness", "kind": "linear", "value": 0.1,
                    "symbol": None, "datum_ids": [], "source_kind": "user_instruction",
                    "source_reference": "用户手动输入",
                }}},
            ]},
        })
        assert response.status_code == 200, response.text
        project = response.json()["project"]
        assert project["current_version"] == project["geometry"]["design_version"] == 2
        assert project["features"][0]["parameters"]["wall_thickness"] == 2.4
        assert [item["annotation_id"] for item in project["drawing_annotations"]] == ["manual-wall-tolerance"]
        assert {item["version"] for item in client.get(f"{url}/versions").json()} == {1, 2}
        assert client.get(f"{url}/versions/1").json()["drawing_annotations"] == []
        step_path = client.app.state.service.store.artifact_dir(project["id"], 2) / "model.step"
        shape = cq.importers.importStep(str(step_path)).val()
        assert shape.isValid() and shape.Volume() == pytest.approx(project["geometry"]["exact"]["volume_mm3"])
        response = client.post(f"{url}/tools", json={
            "tool": "apply_design_changes", "expected_version": 2,
            "arguments": {"idempotency_key": "manual-save-metadata", "changes": [
                {"tool": "set_parameter_locks", "arguments": {
                    "feature_id": "shell", "parameters": ["wall_thickness"], "locked": True,
                }},
                {"tool": "delete_drawing_annotation", "arguments": {"annotation_id": "manual-wall-tolerance"}},
            ]},
        })
        assert response.status_code == 200, response.text
        project = response.json()["project"]
        assert project["current_version"] == project["geometry"]["design_version"] == 3
        assert project["locked_parameters"] == ["shell.wall_thickness"]
        assert project["drawing_annotations"] == []
        assert project["geometry"]["exact"]["volume_mm3"] == pytest.approx(shape.Volume())


def test_brep_position_annotation_projects_same_revision_and_follows_source_after_recompute(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
        url = f"/api/v1/projects/{project['id']}"
        part = next(item for item in project["geometry"]["parts"]
                    if item["kind"] == "manufactured" and any(ref["kind"] == "face" and ref["selectable"]
                                                                  for ref in item["topology_refs"]))
        reference = next(item for item in part["topology_refs"] if item["kind"] == "face" and item["selectable"])
        annotation = {
            "annotation_id": "brep-position", "brep_part_id": part["part_id"],
            "brep_reference_id": reference["reference_id"], "brep_design_version": 1,
            "kind": "linear", "value": 0.1, "symbol": None, "datum_ids": [],
            "source_kind": "user_instruction", "source_reference": "用户指定的面位置公差",
        }
        ambiguous = Project.model_validate(project).model_copy(deep=True)
        ambiguous_part = next(item for item in ambiguous.geometry["parts"] if item["part_id"] == part["part_id"])
        ambiguous_reference = next(item for item in ambiguous_part["topology_refs"]
                                    if item["reference_id"] == reference["reference_id"])
        ambiguous_reference["selectable"] = False
        ambiguous.drawing_annotations.append(DrawingAnnotation.model_validate(annotation))
        with pytest.raises(ValidationError, match="unique selectable current-revision reference"):
            Project.model_validate(ambiguous.model_dump())
        candidate = Project.model_validate(project).model_copy(deep=True)
        candidate.drawing_annotations.append(DrawingAnnotation.model_validate(annotation))
        Project.model_validate(candidate.model_dump())
        response = client.post(f"{url}/tools", json={
            "tool": "apply_design_changes", "expected_version": 1,
            "arguments": {"idempotency_key": "brep-annotation-save", "changes": [
                {"tool": "add_drawing_annotation", "arguments": {"annotation": annotation}},
            ]},
        })
        assert response.status_code == 200, response.text
        project = response.json()["project"]
        saved_annotation = project["drawing_annotations"][0]
        assert reference["source_status"] == "unique"
        assert saved_annotation["brep_source_key"] == reference["source_keys"][0]
        saved_part = next(item for item in project["geometry"]["parts"] if item["part_id"] == part["part_id"])
        saved_reference = next(item for item in saved_part["topology_refs"]
                               if item["reference_id"] == saved_annotation["brep_reference_id"])
        assert project["current_version"] == saved_annotation["brep_design_version"] == saved_reference["design_version"] == 2
        assert saved_annotation["brep_reference_id"] != reference["reference_id"]

        step_path = client.app.state.service.store.artifact_dir(project["id"], 2) / "model.step"
        step = cq.importers.importStep(str(step_path)).val()
        pages, statuses = _step_dimension_annotations(project, step)
        assert len(pages) == 1
        assert statuses["brep-position"] == "同版 STEP 唯一映射，已生成位置引线"
        pdf = create_drawing_pdf(project, step_path, hashlib.sha256(step_path.read_bytes()).hexdigest(), None, None, None)
        assert pdf.startswith(b"%PDF")
        pdf_path = tmp_path / "brep-position.pdf"
        pdf_path.write_bytes(pdf)
        if shutil.which("pdftotext"):
            pdf_text = subprocess.run([shutil.which("pdftotext"), "-layout", str(pdf_path), "-"],
                                      capture_output=True, text=True, check=True).stdout
            assert "目标参考坐标" in pdf_text and saved_annotation["brep_reference_id"] in pdf_text

        response = client.post(f"{url}/tools", json={
            "tool": "apply_design_changes", "expected_version": 2,
            "arguments": {"idempotency_key": "brep-annotation-geometry-change", "changes": [
                {"tool": "update_feature_parameters", "arguments": {
                    "feature_id": "shell", "parameters": {"wall_thickness": 2.4},
                }},
            ]},
        })
        assert response.status_code == 200, response.text
        changed = response.json()["project"]
        assert changed["current_version"] == 3
        changed_annotation = changed["drawing_annotations"][0]
        assert changed_annotation["brep_design_version"] == 3
        assert changed_annotation["brep_source_key"] == saved_annotation["brep_source_key"]
        assert changed_annotation["brep_reference_id"] != saved_annotation["brep_reference_id"]
        changed_step_path = client.app.state.service.store.artifact_dir(project["id"], 3) / "model.step"
        changed_step = cq.importers.importStep(str(changed_step_path)).val()
        changed_pages, changed_statuses = _step_dimension_annotations(changed, changed_step)
        assert len(changed_pages) == 1
        assert changed_pages[0]["reference"]["reference_id"] == changed_annotation["brep_reference_id"]
        assert changed_statuses["brep-position"] == "同版 STEP 唯一映射，已生成位置引线"
        historical = client.app.state.service.store.load(project["id"], 2).model_dump(mode="json")
        assert historical["drawing_annotations"] == project["drawing_annotations"]
        historical_step_path = client.app.state.service.store.artifact_dir(project["id"], 2) / "model.step"
        historical_step = cq.importers.importStep(str(historical_step_path)).val()
        historical_pages, _ = _step_dimension_annotations(historical, historical_step)
        assert len(historical_pages) == 1


def test_four_gdt_symbols_preserve_named_datum_order_sources_and_real_step(gdt_project):
    client, url, project = gdt_project
    original_step = client.get(f"{url}/export/step?version=2")
    assert original_step.status_code == 200, original_step.text
    project = _add_gdt_annotations(client, url, project)
    assert project["schema_version"] == "1.0" and project["units"] == "mm"
    assert client.get(f"{url}/versions/2").json()["drawing_annotations"] == []
    assert len(client.get(f"{url}/versions/4").json()["drawing_annotations"]) == 2
    assert client.get(url).json()["drawing_annotations"] == project["drawing_annotations"]

    store = client.app.state.service.store
    step_path = store.artifact_dir(project["id"], project["current_version"]) / "model.step"
    assert hashlib.sha256(step_path.read_bytes()).digest() == hashlib.sha256(original_step.content).digest()
    shape = cq.importers.importStep(str(step_path)).val()
    assert shape.isValid() and len(shape.Solids()) == project["geometry"]["exact"]["solid_count"]
    assert shape.Volume() == pytest.approx(project["geometry"]["exact"]["volume_mm3"], rel=1e-6)
    projections, statuses = _step_dimension_annotations(project, shape)
    assert projections == []
    rows = _drawing_annotation_rows(project, statuses)
    for row, (_, value, datums, _, source_reference, label) in zip(rows, GDT_CASES):
        assert f"{label} {value:g} mm" in row[1]
        assert row[2].replace("\n", "") == ("、".join(datums) or "—")
        assert source_reference.replace(" ", "") in row[3].replace("\n", "").replace(" ", "")
        assert "仅参数索引" in row[4]


def test_gdt_rejects_bad_units_sources_and_datum_references_without_committing(gdt_project):
    client, url, project = gdt_project
    store = client.app.state.service.store
    snapshot = store.load(project["id"])
    shell = next(item for item in snapshot.part_definitions if item.definition_id == "shell")
    # Invalid datums are a saved geometry state; the user API correctly forbids forging one.
    shell.datums.append(Datum(datum_id="invalid-datum", name="失效基准", kind="plane",
                             status="invalid", invalid_reason="验收模拟：来源已失效"))
    snapshot.current_version += 1
    snapshot.geometry["design_version"] = snapshot.current_version
    for part in snapshot.geometry["parts"]:
        for reference in part["topology_refs"]:
            reference["design_version"] = snapshot.current_version
            reference["reference_id"] = brep_reference_id(
                snapshot.current_version, part["part_id"], reference["kind"], reference["fingerprint"])
    for check in snapshot.checks:
        check["design_version"] = snapshot.current_version
    snapshot = Project.model_validate(snapshot.model_dump())
    store.save(snapshot, 2, store.artifact_dir(project["id"], 2), "验收种入失效基准")
    before = client.get(url).json()
    before_step = client.get(f"{url}/export/step?version=3").content
    annotation = {
        "annotation_id": "invalid-gdt", "feature_id": "shell", "parameter": "length",
        "kind": "geometric", "value": 0.1, "symbol": "parallelism", "datum_ids": ["datum-a"],
        "source_kind": "user_instruction", "source_reference": "acceptance instruction",
    }
    invalid_changes = (
        {"parameter": "draft_angle"}, {"units": "degrees"}, {"source_reference": "   "},
        {"symbol": "flatness"}, {"datum_ids": []}, {"symbol": "perpendicularity", "datum_ids": []},
        {"symbol": "position", "datum_ids": []}, {"datum_ids": ["lid-datum"]},
        {"datum_ids": ["invalid-datum"]}, {"datum_ids": ["missing-datum"]},
        {"datum_ids": ["datum-a", "datum-a"]},
    )
    for change in invalid_changes:
        response = client.post(f"{url}/drawing-annotations", json={
            "expected_version": 3, "annotation": {**annotation, **change},
        })
        assert response.status_code == 422, (change, response.text)
        assert client.get(url).json() == before
        assert client.get(f"{url}/export/step?version=3").content == before_step


def test_gdt_viewer_and_stale_version_cannot_add_or_remove_annotations(gdt_project):
    client, url, project = gdt_project
    project = _add_gdt_annotations(client, url, project)
    annotation = {**project["drawing_annotations"][0], "annotation_id": "stale-flatness", "parameter": "width"}
    stale = client.post(f"{url}/drawing-annotations", json={"expected_version": 2, "annotation": annotation})
    assert stale.status_code == 409
    stale = client.delete(f"{url}/drawing-annotations/flatness?expected_version=2")
    assert stale.status_code == 409
    assert client.get(url).json() == project

    password = "GdtAcceptancePassword42!"
    created = client.post("/api/v1/admin/users", json={"username": "gdt-viewer", "password": password})
    assert created.status_code == 200, created.text
    assert client.put(f"{url}/members", json={"username": "gdt-viewer", "role": "viewer"}).status_code == 200
    login(client, "gdt-viewer", password)
    assert client.get(url).json() == project
    assert client.post(f"{url}/drawing-annotations", json={
        "expected_version": project["current_version"], "annotation": annotation,
    }).status_code == 403
    assert client.delete(f"{url}/drawing-annotations/flatness?expected_version={project['current_version']}").status_code == 403
    assert client.get(url).json() == project


@pytest.mark.skipif(shutil.which("pdftotext") is None, reason="Poppler is required to read actual PDF text")
def test_gdt_pdf_contains_four_symbols_sources_and_named_datums(gdt_project, tmp_path):
    client, url, project = gdt_project
    project = _add_gdt_annotations(client, url, project)
    response = client.get(f"{url}/export/pdf?version={project['current_version']}")
    assert response.status_code == 200, response.text
    assert response.content.startswith(b"%PDF-")
    pdf_path = tmp_path / "gdt-acceptance.pdf"
    pdf_path.write_bytes(response.content)
    result = subprocess.run([shutil.which("pdftotext"), "-layout", str(pdf_path), "-"],
                            check=True, capture_output=True, text=True)
    contents = re.sub(r"\s+", "", result.stdout)
    for _, value, datums, _, source_reference, label in GDT_CASES:
        assert label in contents and f"{value:g}mm" in contents
        assert source_reference.split()[-1] in contents
        assert all(datum_id in contents for datum_id in datums)
    assert all(name in contents for name in ("基准A", "基准B", "基准C"))
    assert "不构成GD&T验算" in contents
