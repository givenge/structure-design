import hashlib
import re
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import cadquery as cq
import pytest
from fastapi.testclient import TestClient

from app.artifact_files import file_record
from app.drawing import _same_version_analysis
from app.main import create_app
from auth_helpers import login


@pytest.fixture
def drawing_stock(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        login(client)
        created = client.post("/api/v1/projects", json={"template_id": "blank"})
        assert created.status_code == 200, created.text
        project = created.json()
        response = client.post(f"/api/v1/projects/{project['id']}/tools", json={
            "tool": "apply_design_changes", "expected_version": 1,
            "arguments": {"idempotency_key": "drawing-integrity-stock", "changes": [
                {"tool": "update_design_spec", "arguments": {"patch": {"process": "cnc"}}},
                {"tool": "create_feature", "arguments": {"feature": {
                    "feature_id": "stock", "name": "工程图毛坯", "type": "stock",
                    "parameters": {"length": 20, "width": 12, "height": 8}, "depends_on": [],
                }}},
            ]},
        })
        assert response.status_code == 200, response.text
        project = response.json()["project"]
        assert project["current_version"] == 2
        assert project["geometry"]["exact"]["valid"] is True
        yield client, project, client.app.state.service.store


@pytest.mark.parametrize("changed_metric", ["bbox", "volume", "solid_count"])
def test_pdf_and_approval_reject_a_valid_step_that_disagrees_with_revision(drawing_stock, changed_metric):
    client, project, store = drawing_stock
    url = f"/api/v1/projects/{project['id']}/export/pdf?version=2"
    original_pdf = client.get(url)
    assert original_pdf.status_code == 200, original_pdf.text
    step_path = store.artifact_dir(project["id"], 2) / "model.step"
    original_step = step_path.read_bytes()
    box = cq.Solid.makeBox(20, 12, 8)
    replacements = {
        "bbox": box.translate((1, 0, 0)),
        "volume": box.cut(cq.Solid.makeCylinder(1, 8, cq.Vector(10, 6, 0))),
        "solid_count": cq.Compound.makeCompound([
            cq.Solid.makeBox(10, 12, 8), cq.Solid.makeBox(10, 12, 8, cq.Vector(10, 0, 0)),
        ]),
    }
    cq.exporters.export(replacements[changed_metric], str(step_path))
    replacement = cq.importers.importStep(str(step_path)).val()
    assert replacement.isValid() and not replacement.isNull()
    assert file_record(step_path)["sha256"] != hashlib.sha256(original_step).hexdigest()
    bounds = replacement.BoundingBox()
    actual = {
        "bbox": [bounds.xmin, bounds.ymin, bounds.zmin, bounds.xmax, bounds.ymax, bounds.zmax],
        "volume": replacement.Volume(), "solid_count": len(replacement.Solids()),
    }
    saved = {
        "bbox": project["geometry"]["bounding_box"]["min"] + project["geometry"]["bounding_box"]["max"],
        "volume": project["geometry"]["exact"]["volume_mm3"],
        "solid_count": project["geometry"]["exact"]["solid_count"],
    }
    for metric in saved:
        if metric == changed_metric:
            assert actual[metric] != pytest.approx(saved[metric])
        else:
            assert actual[metric] == pytest.approx(saved[metric])

    rejected = client.get(url)
    assert rejected.status_code in (409, 422), rejected.text
    assert rejected.headers["content-type"] == "application/json"
    assert "x-drawing-content-sha256" not in rejected.headers
    approval = client.post(f"/api/v1/projects/{project['id']}/drawings/2/approval", json={
        "drawing_sha256": original_pdf.headers["x-drawing-content-sha256"], "confirmed": True,
    })
    assert approval.status_code in (409, 422), approval.text
    assert store.drawing_approvals(project["id"], 2, original_pdf.headers["x-drawing-content-sha256"]) == []

    step_path.write_bytes(original_step)
    restored_pdf = client.get(url)
    assert restored_pdf.status_code == 200, restored_pdf.text
    assert restored_pdf.content == original_pdf.content


def test_pdf_keeps_historical_revision_and_records_its_actual_step_sha(drawing_stock):
    client, project, store = drawing_stock
    response = client.post(f"/api/v1/projects/{project['id']}/tools", json={
        "tool": "update_feature_parameters", "expected_version": 2,
        "arguments": {"feature_id": "stock", "parameters": {"length": 24}},
    })
    assert response.status_code == 200, response.text
    assert response.json()["project"]["current_version"] == 3
    drawings = {}
    step_records = {}
    for version in (2, 3):
        step_path = store.artifact_dir(project["id"], version) / "model.step"
        step_records[version] = file_record(step_path)
        shape = cq.importers.importStep(str(step_path)).val()
        assert shape.isValid() and len(shape.Solids()) == 1
        assert shape.BoundingBox().xlen == pytest.approx(20 if version == 2 else 24)
        drawings[version] = client.get(f"/api/v1/projects/{project['id']}/export/pdf?version={version}")
        assert drawings[version].status_code == 200, drawings[version].text
        assert drawings[version].content.startswith(b"%PDF-")
        assert f"Project {project['id']} revision {version}".encode() in drawings[version].content
        assert drawings[version].headers["x-drawing-content-sha256"] == hashlib.sha256(
            drawings[version].content).hexdigest()
    assert step_records[2]["sha256"] != step_records[3]["sha256"]
    assert drawings[2].content != drawings[3].content

    approval = client.post(f"/api/v1/projects/{project['id']}/drawings/3/approval", json={
        "drawing_sha256": drawings[3].headers["x-drawing-content-sha256"], "confirmed": True,
    })
    assert approval.status_code == 200, approval.text
    assert approval.json()["design_version"] == 3
    assert approval.json()["step_sha256"] == step_records[3]["sha256"]
    historical = client.get(f"/api/v1/projects/{project['id']}/export/pdf?version=2")
    assert historical.content == drawings[2].content


def test_pdf_cover_view_scales_match_the_printed_step_dimensions(drawing_stock, tmp_path, monkeypatch):
    from matplotlib.backends.backend_pdf import PdfPages

    client, project, _ = drawing_stock
    savefig = PdfPages.savefig
    checked_views = []
    expected = (("俯视 / XY", 20, 12, "L 20 mm", "W 12 mm"),
                ("正视 / XZ", 20, 8, "L 20 mm", "H 8 mm"),
                ("侧视 / YZ", 12, 8, "W 12 mm", "H 8 mm"))

    def check_cover(pdf, figure, **kwargs):
        if not checked_views:
            figure.canvas.draw()
            for axis, (view, width, height, horizontal, vertical) in zip(figure.axes[:3], expected):
                title = axis.get_title(loc="left")
                assert title.startswith(view)
                ratio = re.search(r"比例 ([\d.]+):([\d.]+)", title)
                assert ratio is not None
                scale = float(ratio[1]) / float(ratio[2])
                points = [point for line in axis.lines for point in zip(line.get_xdata(), line.get_ydata())]
                xs, ys = zip(*points)
                first = axis.transData.transform((min(xs), min(ys)))
                last = axis.transData.transform((max(xs), max(ys)))
                printed_width, printed_height = (distance / figure.dpi * 25.4
                                                 for distance in (last[0] - first[0], last[1] - first[1]))
                assert (printed_width / width, printed_height / height) == pytest.approx(
                    (scale, scale), rel=1e-5)
                labels = {text.get_text() for text in axis.texts}
                assert {horizontal, vertical} <= labels
                checked_views.append(view)
        return savefig(pdf, figure, **kwargs)

    monkeypatch.setattr(PdfPages, "savefig", check_cover)
    response = client.get(f"/api/v1/projects/{project['id']}/export/pdf?version=2")
    assert response.status_code == 200, response.text
    assert response.content.startswith(b"%PDF-")
    assert len(checked_views) == 3
    (tmp_path / "stock-cover-scale.pdf").write_bytes(response.content)


@pytest.mark.parametrize("analysis_type", ["dynamics", "static"])
def test_pdf_keeps_latest_same_revision_analysis_beyond_recent_failed_runs(
        drawing_stock, tmp_path, analysis_type):
    client, project, store = drawing_stock
    user = login(client)
    timestamp = datetime(2026, 10, 27, tzinfo=timezone.utc)

    # Synthetic summaries exercise selection and PDF rendering, not solver accuracy.
    def add_run(version, status="completed", stale=False, value=12.345, kind=analysis_type):
        nonlocal timestamp
        timestamp += timedelta(seconds=1)
        at = timestamp.isoformat()
        run_id = str(uuid4())
        request = ({"duration_s": value, "time_step_s": 0.01} if kind == "dynamics" else
                   {"instance_id": "stock", "target_element_size_mm": 2,
                    "boundaries": [{"kind": "fixed", "region_id": "support"}]})
        result = ({"trajectory": {"status": "clear", "coverage_complete": True}}
                  if kind == "dynamics" else
                  {"maximum_von_mises_mpa": value, "safety_factor": None})
        store.create_analysis_run({
            "run_id": run_id, "project_id": project["id"], "design_version": version,
            "status": "running", "request": request, "input_sha256": "a" * 64,
            "material_revisions": {}, "created_at": at, "updated_at": at,
            "analysis_type": kind,
        }, user["id"])
        return store.update_analysis_run(project["id"], run_id, {
            "status": status, "input_sha256": "a" * 64, "material_revisions": {},
            "result": result if status == "completed" else None,
            "error": None, "stale": stale, "updated_at": at, "analysis_type": kind,
        })

    def export(version, name):
        response = client.get(f"/api/v1/projects/{project['id']}/export/pdf?version={version}")
        assert response.status_code == 200, response.text
        assert response.content.startswith(b"%PDF-")
        path = tmp_path / name
        path.write_bytes(response.content)
        return response, path

    assert _same_version_analysis(store, project["id"], 2, analysis_type) is None
    add_run(2, value=1.234)
    latest = add_run(2)
    original, original_path = export(2, f"{analysis_type}-v2-before.pdf")
    for index in range(20):
        add_run(2, status="failed" if index % 2 else "cancelled")
    add_run(2, stale=True, value=98.765)
    summaries = store.list_analysis_runs(project["id"], analysis_type=analysis_type)
    assert len(summaries) == 20
    assert latest["run_id"] not in {run["run_id"] for run in summaries}
    assert _same_version_analysis(store, project["id"], 2, analysis_type) == latest
    assert _same_version_analysis(store, str(uuid4()), 2, analysis_type) is None
    retained, _ = export(2, f"{analysis_type}-v2-after.pdf")
    assert retained.content == original.content
    assert retained.headers["x-drawing-content-sha256"] == original.headers["x-drawing-content-sha256"]

    response = client.post(f"/api/v1/projects/{project['id']}/tools", json={
        "tool": "update_feature_parameters", "expected_version": 2,
        "arguments": {"feature_id": "stock", "parameters": {"length": 24}},
    })
    assert response.status_code == 200, response.text
    assert response.json()["project"]["current_version"] == 3
    assert _same_version_analysis(store, project["id"], 3, analysis_type) is None
    other_type = "static" if analysis_type == "dynamics" else "dynamics"
    add_run(3, kind=other_type, value=45.678)
    assert _same_version_analysis(store, project["id"], 3, analysis_type) is None
    current = add_run(3, value=23.456)
    assert _same_version_analysis(store, project["id"], 3, analysis_type) == current
    assert _same_version_analysis(store, project["id"], 2, analysis_type) == latest
    historical, _ = export(2, f"{analysis_type}-v2-historical.pdf")
    assert historical.content == original.content
    current_pdf, current_path = export(3, f"{analysis_type}-v3.pdf")
    if shutil.which("pdftotext"):
        def pdf_text(path):
            return subprocess.run([shutil.which("pdftotext"), "-layout", str(path), "-"],
                                  check=True, capture_output=True, text=True).stdout
        original_text, current_text = pdf_text(original_path), pdf_text(current_path)
        assert "12.345" in original_text and "98.765" not in original_text
        assert "23.456" in current_text and "12.345" not in current_text

    content_sha = current_pdf.headers["x-drawing-content-sha256"]
    approval_url = f"/api/v1/projects/{project['id']}/drawings/3/approval"
    approval_body = {"drawing_sha256": content_sha, "confirmed": True}
    approval = client.post(approval_url, json=approval_body)
    assert approval.status_code == 200, approval.text
    approved_pdf, _ = export(3, f"{analysis_type}-v3-approved.pdf")
    assert approved_pdf.headers["x-drawing-content-sha256"] == content_sha
    assert approved_pdf.content != current_pdf.content
    assert len(re.findall(rb"/Type\s*/Page\b", approved_pdf.content)) == len(
        re.findall(rb"/Type\s*/Page\b", current_pdf.content)) + 1
    assert len(store.drawing_approvals(project["id"], 3, content_sha)) == 1

    add_run(3, value=34.567)
    updated_pdf, _ = export(3, f"{analysis_type}-v3-new-analysis.pdf")
    updated_sha = updated_pdf.headers["x-drawing-content-sha256"]
    assert updated_sha != content_sha
    assert updated_sha == hashlib.sha256(updated_pdf.content).hexdigest()
    assert store.drawing_approvals(project["id"], 3, updated_sha) == []
    rejected = client.post(approval_url, json=approval_body)
    assert rejected.status_code == 409, rejected.text
    assert rejected.json()["detail"]["code"] == "drawing_changed"
