"""Exact STEP vertex positions keep their current-revision identity in PDF drawings."""

import copy
import math
import shutil
import subprocess
from hashlib import sha256

import cadquery as cq
import pytest
from fastapi.testclient import TestClient

from app import cad, drawing, topology
from app.domain import brep_reference_id
from app.main import create_app
from auth_helpers import login
from test_edge_sampling_drawing import assert_target_on_projected_curve
from test_topology_references import change, saved_shape


def vertex_project(shape, vertex, version=1):
    signature, descriptor = cad._vertex_topology_signature(vertex)
    fingerprint = sha256(signature.encode()).hexdigest()
    source = topology.describe(shape, vertex)
    assert source["source_status"] == "unique" and len(source["source_keys"]) == 1
    reference = {**descriptor, **source, "kind": "vertex", "design_version": version,
                 "reference_id": brep_reference_id(version, "block", "vertex", fingerprint),
                 "fingerprint": fingerprint, "selectable": True,
                 "normal": None, "area_mm2": None, "length_mm": None}
    return {"current_version": version, "geometry": {"design_version": version, "parts": [
        {"part_id": "block", "name": "顶点块体", "topology_refs": [reference]}]},
        "drawing_annotations": [{"annotation_id": "vertex-position", "brep_part_id": "block",
                                 "brep_reference_id": reference["reference_id"], "brep_design_version": version,
                                 "brep_source_key": source["source_keys"][0], "kind": "linear", "value": 0.1,
                                 "source_kind": "user_instruction", "source_reference": "指定角点位置"}]}, reference


@pytest.mark.parametrize("placed", [False, True])
def test_vertex_position_projects_the_actual_step_point_and_solid_boundary(tmp_path, placed):
    shape = topology.box(10, 8, 5, ["block", "created"])
    vertex = next(item for item in shape.Vertices() if item.Center().toTuple() == (10, 8, 5))
    source_key = topology.describe(shape, vertex)["source_keys"][0]
    if placed:
        shape = topology.translated(topology.rotated(shape, cq.Vector(0, 0, 0), cq.Vector(0, 0, 1), 30),
                                    (20, -7, 11))
        status, vertex = topology.resolve(shape, "vertex", source_key)
        assert status == "unique"
        assert vertex.Center().toTuple() == pytest.approx((20 + 5 * math.sqrt(3) - 4,
                                                         -7 + 5 + 4 * math.sqrt(3), 16))
    project, reference = vertex_project(shape, vertex)
    original = copy.deepcopy(project)
    path = tmp_path / "vertex.step"
    cq.exporters.export(shape, str(path))
    original_step = path.read_bytes()
    restored = cq.importers.importStep(str(path)).val()
    assert restored.isValid() and len(restored.Solids()) == 1
    matches = [item for item in restored.Vertices()
               if sha256(cad._vertex_topology_signature(item)[0].encode()).hexdigest() == reference["fingerprint"]]
    assert len(matches) == 1 and matches[0].Center().toTuple() == pytest.approx(vertex.Center().toTuple(), abs=1e-7)
    pages, statuses = drawing._step_brep_annotation_pages(project, restored)
    assert statuses == {"vertex-position": "同版 STEP 唯一映射，已生成位置引线"}
    assert len(pages) == 1 and len(pages[0]["paths"]) == len(restored.Edges()) == 12
    assert_target_on_projected_curve(pages[0]["paths"], pages[0]["target"])
    assert sum(any(math.dist(endpoint, pages[0]["target"]) < 1e-6 for endpoint in (path[0], path[-1]))
               for path in pages[0]["paths"]) >= 3
    rows = drawing._drawing_annotation_rows(project, statuses)
    assert "B-rep 顶点定位" in rows[0][0] and rows[0][-1] == statuses["vertex-position"]
    assert project == original and path.read_bytes() == original_step


def test_vertex_drawing_rejects_duplicate_missing_unproven_or_forged_context(tmp_path):
    shape = topology.box(10, 8, 5, ["block", "created"])
    project, reference = vertex_project(shape, shape.Vertices()[0])
    path = tmp_path / "vertex.step"
    cq.exporters.export(shape, str(path))
    restored = cq.importers.importStep(str(path)).val()
    duplicated = cq.Compound.makeCompound([restored, restored.copy()])
    pages, statuses = drawing._step_brep_annotation_pages(project, duplicated)
    assert pages == [] and "多个相同 B-rep 顶点" in statuses["vertex-position"]
    historical = {**project, "current_version": 2}
    pages, statuses = drawing._step_brep_annotation_pages(historical, restored)
    assert pages == [] and "旧修订 v1" in statuses["vertex-position"]
    missing = restored.translate((100, 0, 0))
    pages, statuses = drawing._step_brep_annotation_pages(project, missing)
    assert pages == [] and "未找到该 B-rep 顶点" in statuses["vertex-position"]
    for update in ({"source_status": "ambiguous"}, {"selectable": False}, {"point_mm": [123, 456, 789]},
                   {"design_version": 2}):
        altered = copy.deepcopy(project)
        altered["geometry"]["parts"][0]["topology_refs"][0].update(update)
        pages, statuses = drawing._step_brep_annotation_pages(altered, restored)
        assert pages == [] and "仅来源索引" in statuses["vertex-position"]
    for update in ({"kind": "angular"}, {"kind": "geometric", "symbol": "position"},
                   {"brep_source_key": "topo_" + "f" * 64}):
        altered = copy.deepcopy(project)
        altered["drawing_annotations"][0].update(update)
        pages, statuses = drawing._step_brep_annotation_pages(altered, restored)
        assert pages == [] and "仅来源索引" in statuses["vertex-position"]
    actual = next(item for item in restored.Vertices()
                  if reference["fingerprint"] in drawing._step_brep_fingerprints(item, "vertex"))
    pages, statuses = drawing._step_brep_annotation_pages(project, actual)
    assert pages == [] and "没有唯一实体上下文" in statuses["vertex-position"]


def test_vertex_annotation_follows_real_cad_recompute_and_http_pdf_without_changing_history(tmp_path):
    with TestClient(create_app(tmp_path, build=cad.build_geometry)) as client:
        login(client)
        response = client.post("/api/v1/projects", json={"template_id": "blank"})
        assert response.status_code == 200, response.text
        project = response.json()
        url = f"/api/v1/projects/{project['id']}"
        corners = [(0, 0), (10, 0), (10, 8), (0, 8)]
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "vertex-drawing-block", "changes": [
                {"tool": "create_sketch", "arguments": {"sketch": {
                    "sketch_id": "rectangle", "name": "顶点轮廓", "entities": [
                        {"entity_id": f"line{index}", "type": "line", "start": start,
                         "end": corners[(index + 1) % 4]} for index, start in enumerate(corners)],
                    "constraints": [{"kind": "fixed", "entity_ids": [f"line{index}"]} for index in range(4)]}}},
                {"tool": "create_feature", "arguments": {"feature": {
                    "feature_id": "block", "name": "顶点块体", "type": "extrude",
                    "parameters": {"sketch_id": "rectangle", "length": 5, "reverse": False}, "depends_on": []}}},
            ]})
        part = project["geometry"]["parts"][0]
        reference = next(item for item in part["topology_refs"] if item["kind"] == "vertex"
                         and item["source_status"] == "unique" and item["point_mm"] == [10, 8, 5])
        source_key = reference["source_keys"][0]
        response = client.post(f"{url}/drawing-annotations", json={"expected_version": project["current_version"],
            "annotation": {"annotation_id": "vertex-position", "brep_part_id": part["part_id"],
                           "brep_reference_id": reference["reference_id"], "brep_design_version": project["current_version"],
                           "kind": "linear", "value": 0.1, "source_kind": "user_instruction",
                           "source_reference": "指定角点位置"}})
        assert response.status_code == 200, response.text
        project = response.json()
        store = client.app.state.service.store
        snapshots = {item["version"]: store.load_raw(project["id"], item["version"])
                     for item in store.versions(project["id"])}
        artifacts = {version: (store.artifact_dir(project["id"], version) / "model.step").read_bytes()
                     for version in snapshots if (store.artifact_dir(project["id"], version) / "model.step").is_file()}
        project = change(client, url, project, "update_feature_parameters", {"feature_id": "block", "parameters": {"length": 8}})
        annotation = project["drawing_annotations"][0]
        reference = next(item for item in project["geometry"]["parts"][0]["topology_refs"]
                         if item["reference_id"] == annotation["brep_reference_id"])
        assert annotation["brep_source_key"] == source_key == reference["source_keys"][0]
        assert reference["point_mm"] == [10, 8, 8]
        assert annotation["brep_design_version"] == reference["design_version"] == project["current_version"]
        _, shape = saved_shape(client, project)
        pages, statuses = drawing._step_brep_annotation_pages(project, shape)
        assert len(pages) == 1 and statuses["vertex-position"] == "同版 STEP 唯一映射，已生成位置引线"
        assert_target_on_projected_curve(pages[0]["paths"], pages[0]["target"])
        response = client.get(f"{url}/export/pdf?version={project['current_version']}")
        assert response.status_code == 200 and response.content.startswith(b"%PDF"), response.text
        pdf_path = tmp_path / "vertex-position.pdf"
        pdf_path.write_bytes(response.content)
        pdftotext = shutil.which("pdftotext")
        assert pdftotext, "Vertex PDF acceptance requires a real PDF text reader"
        text = subprocess.run([pdftotext, "-raw", str(pdf_path), "-"],
                              check=True, capture_output=True, text=True).stdout
        compact = "".join(text.split())
        assert "B-rep顶点位置标注" in compact and "指定角点位置" in compact
        assert "目标参考坐标：X10.000,Y8.000,Z8.000mm" in compact
        for version, snapshot in snapshots.items():
            assert store.load_raw(project["id"], version) == snapshot
        for version, data in artifacts.items():
            assert (store.artifact_dir(project["id"], version) / "model.step").read_bytes() == data
