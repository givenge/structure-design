"""Real CAD suppression boundaries for Boolean bodies and live references."""

import copy
import json
import os
from pathlib import Path
import shutil
import subprocess

import cadquery as cq
import pytest
from fastapi.testclient import TestClient

from app.cad import build_geometry
from app.domain import Project
from app.drawing import (_drawing_annotation_rows, _drawing_schedules,
                         _feature_detail_pages, _step_dimension_annotations)
from app.main import create_app
from auth_helpers import login
from test_cad import _boolean_project
from test_named_parameters_api import change, stored_files
from test_sketch_features import blank_block, block_face
from test_topology_references import face_annotation, face_datum


def assert_step(client, project, expected, solid_count):
    store = client.app.state.service.store
    path = store.artifact_dir(project["id"], project["current_version"]) / "model.step"
    response = client.get(f"/api/v1/projects/{project['id']}/export/step",
                          params={"version": project["current_version"]})
    assert response.status_code == 200 and response.content == path.read_bytes()
    actual = cq.importers.importStep(str(path)).val()
    assert actual.isValid() and len(actual.Solids()) == solid_count
    assert actual.Volume() == pytest.approx(expected.Volume(), abs=1e-7)
    assert project["geometry"]["exact"]["volume_mm3"] == pytest.approx(expected.Volume(), abs=1e-7)
    assert actual.cut(expected).Volume() <= 1e-7
    assert expected.cut(actual).Volume() <= 1e-7


def assert_suppression_rejected(client, url, project, reason):
    store = client.app.state.service.store
    before = store.load_raw(project["id"]), store.versions(project["id"]), stored_files(store)
    response = client.post(f"{url}/tools", json={"tool": "set_feature_suppression",
        "expected_version": project["current_version"],
        "arguments": {"feature_id": "block", "suppressed": True}})
    assert response.status_code == 422 and reason in response.text, response.text
    assert (store.load_raw(project["id"]), store.versions(project["id"]), stored_files(store)) == before
    assert client.get(url).json() == project
    expected = cq.Compound.makeCompound([cq.Solid.makeBox(20, 20, 20) for _ in project["instances"]])
    assert_step(client, project, expected, len(project["instances"]))


@pytest.mark.parametrize("operation", ["cut", "fuse", "split"])
def test_boolean_suppression_restores_operands_material_and_instance_identity_twice(tmp_path, operation):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "blank"}).json()
        url = f"/api/v1/projects/{project['id']}"
        raw = _boolean_project(operation)
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "boolean-operands", "changes": [
                *[{"tool": "create_sketch", "arguments": {"sketch": sketch}} for sketch in raw["sketches"]],
                *[{"tool": "create_feature", "arguments": {"feature": feature}} for feature in raw["features"][:2]],
            ]})
        materials = [item for item in client.get("/api/v1/catalog/materials").json()
                     if item["process"] == "injection_molding"]
        for definition_id, material in zip(("target", "tool"), materials[:2]):
            project = change(client, url, project, "update_part_manufacturing", {
                "definition_id": definition_id, "material_id": material["material_id"]})
        operands = copy.deepcopy(project)
        project = change(client, url, project, "create_feature", {"feature": raw["features"][2]})
        original = copy.deepcopy(project)
        original_instances = {item["instance_id"]: item for item in original["instances"]}
        source_materials = {item["definition_id"]: item["manufacturing"] for item in operands["part_definitions"]}
        root = cq.Solid.makeCylinder(5, 10)
        tool = (cq.Solid.makeBox(2, 20, 10, cq.Vector(-1, -10, 0)) if operation == "split"
                else cq.Solid.makeCylinder(5, 10, cq.Vector(4.5, 0, 0)))
        active_shape = root.fuse(tool).clean() if operation == "fuse" else root.cut(tool)
        active_parts = {item["part_id"] for item in project["geometry"]["parts"]}
        assert_step(client, project, active_shape, 2 if operation == "split" else 1)
        assert all(original_instances[item["instance_id"]] == item for item in operands["instances"])

        for _ in range(2):
            project = change(client, url, project, "set_feature_suppression", {
                "feature_id": "operation", "suppressed": True})
            assert {item["part_id"] for item in project["geometry"]["parts"]} == {"target", "tool"}
            bom = client.get(f"{url}/bom", params={"version": project["current_version"]})
            assert bom.status_code == 200, bom.text
            assert {row["definition_id"] for row in bom.json()["rows"]} == {"target", "tool"}
            assert all("operation" not in item["feature_ids"] for item in project["geometry"]["parts"])
            assert_step(client, project, cq.Compound.makeCompound([root, tool]), 2)
            assert {item["instance_id"]: item for item in project["instances"]} == original_instances
            definitions = {item["definition_id"]: item for item in project["part_definitions"]}
            assert {key: definitions[key]["manufacturing"] for key in source_materials} == source_materials
            if operation == "split":
                assert Project.model_validate(project).inactive_definition_ids == active_parts

            project = change(client, url, project, "set_feature_suppression", {
                "feature_id": "operation", "suppressed": False})
            assert {item["part_id"] for item in project["geometry"]["parts"]} == active_parts
            assert {item["instance_id"]: item for item in project["instances"]} == original_instances
            definitions = {item["definition_id"]: item for item in project["part_definitions"]}
            assert {key: definitions[key]["manufacturing"] for key in source_materials} == source_materials
            current_feature = next(item for item in project["features"] if item["feature_id"] == "operation")
            original_feature = next(item for item in original["features"] if item["feature_id"] == "operation")
            for key in ("feature_id", "created_at", "parameters", "depends_on", "topology_origin"):
                assert current_feature[key] == original_feature[key]
            assert_step(client, project, active_shape, 2 if operation == "split" else 1)


def test_saved_projection_rejects_suppressing_its_source_atomically(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_block(client)
        project = change(client, url, project, "create_datum", {"definition_id": "block", "datum": {
            "datum_id": "independent-top", "name": "独立投影面", "kind": "plane",
            "pose": {"translation_mm": [0, 0, 20], "rotation_xyzw": [0, 0, 0, 1]}}})
        part = project["geometry"]["parts"][0]
        edge = next(item for item in part["topology_refs"] if item["kind"] == "edge"
                    and item["geometry_type"] == "LINE" and item["selectable"]
                    and item["point_mm"][2] == 20)
        response = client.post(f"{url}/tools", json={"tool": "preview_sketch",
            "expected_version": project["current_version"], "arguments": {
                "sketch": {"sketch_id": "linked", "name": "关联投影", "plane": "XY", "origin": [0, 0, 0],
                    "datum_definition_id": "block", "datum_id": "independent-top", "entities": [], "constraints": []},
                "projection": {"source_feature_id": "block", "part_id": part["part_id"],
                    "reference_id": edge["reference_id"], "fingerprint": edge["fingerprint"],
                    "design_version": project["current_version"], "entity_id": "edge", "constraint_id": "projection"}}})
        assert response.status_code == 200, response.text
        sketch = response.json()["result"]["sketch"]
        assert sketch["constraints"][0]["projection_source"]["source_feature_id"] == "block"
        project = change(client, url, project, "create_sketch", {"sketch": sketch})
        assert_suppression_rejected(client, url, project, "suppressed_dependency: sketch:linked")


@pytest.mark.parametrize("consumer", ["datum", "annotation", "mate", "joint"])
def test_live_metadata_consumers_reject_root_suppression_atomically(tmp_path, consumer):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_block(client)
        part, face = block_face(project)
        if consumer == "datum":
            project = change(client, url, project, "create_datum", face_datum(project, part, face))
            reason = "suppressed_dependency: datum:tracked-plane"
        elif consumer == "annotation":
            response = client.post(f"{url}/drawing-annotations", json={
                "expected_version": project["current_version"], "annotation": face_annotation(project, part, face)})
            assert response.status_code == 200, response.text
            project = response.json()
            reason = "suppressed_dependency: annotation:top-face-position"
        else:
            project = change(client, url, project, "create_datum", {"definition_id": "block", "datum": {
                "datum_id": "frame", "name": "装配坐标系", "kind": "frame"}})
            project = change(client, url, project, "create_part_instance", {
                "instance_id": "block-copy", "definition_id": "block", "name": "装配副本"})
            item = {f"{consumer}_id": "connection", "name": "连接", "kind": "coincident" if consumer == "mate" else "fixed",
                "parent_instance_id": "block", "parent_datum_id": "frame",
                "child_instance_id": "block-copy", "child_datum_id": "frame"}
            project = change(client, url, project, f"create_{consumer}", {consumer: item})
            reason = "suppressed_dependency: 有效配合或关节"
        assert_suppression_rejected(client, url, project, reason)


def test_suppressed_hole_and_pocket_pdf_retains_index_and_restores_geometry(tmp_path):
    pdftotext = shutil.which("pdftotext")
    assert pdftotext, "Suppression PDF acceptance requires Poppler"
    output = Path(os.environ.get("P96_SUPPRESSION_DRAWING_ARTIFACT_DIR", str(tmp_path / "drawing")))
    output.mkdir(parents=True, exist_ok=True)
    stock = cq.Solid.makeBox(20, 20, 20)
    stock_path = tmp_path / "stock.step"
    cq.exporters.export(stock, str(stock_path))
    active_shape = stock.cut(cq.Solid.makeCylinder(2, 20, cq.Vector(10, 10, 0))).cut(
        cq.Solid.makeBox(4, 4, 2, cq.Vector(1, 1, 18))).clean()
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        imported = client.post("/api/v1/projects/imports/step?filename=stock.step&unit=MM",
            content=stock_path.read_bytes(), headers={"Content-Type": "application/octet-stream"})
        assert imported.status_code == 200, imported.text
        project = imported.json()
        url = f"/api/v1/projects/{project['id']}"
        definition_id = next(item["definition_id"] for item in project["part_definitions"]
                             if item["source_has_geometry"])
        material = next(item for item in client.get("/api/v1/catalog/materials").json()
                        if item["process"] == "cnc")
        project = change(client, url, project, "update_part_manufacturing", {
            "definition_id": definition_id, "material_id": material["material_id"]})
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "drawing-cut-features", "changes": [
                {"tool": "create_sketch", "arguments": {"sketch": {
                    "sketch_id": "hole-profile", "name": "圆孔草图", "plane": "XY", "origin": [0, 0, 20],
                    "entities": [{"entity_id": "rim", "type": "circle", "center": [10, 10], "radius": 2}],
                    "constraints": [{"constraint_id": "radius", "kind": "radius", "entity_ids": ["rim"], "value": 2}]}}},
                {"tool": "create_feature", "arguments": {"feature": {
                    "feature_id": "hole", "name": "圆孔", "type": "hole", "target_definition_id": definition_id,
                    "parameters": {"sketch_id": "hole-profile", "length": 20, "reverse": True}, "depends_on": []}}},
                {"tool": "create_feature", "arguments": {"feature": {
                    "feature_id": "pocket", "name": "口袋", "type": "pocket", "target_definition_id": definition_id,
                    "parameters": {"x": 1, "y": 1, "length": 4, "width": 4, "depth": 2, "corner_radius": 0,
                        "tool_diameter": .5, "tool_length": 10, "min_wall_thickness": .5}, "depends_on": []}}},
            ]})
        annotated = client.post(f"{url}/drawing-annotations", json={
            "expected_version": project["current_version"], "annotation": {
                "annotation_id": "hole-radius", "sketch_id": "hole-profile", "constraint_id": "radius",
                "kind": "linear", "value": .1, "source_kind": "user_instruction", "source_reference": "圆孔半径公差"}})
        assert annotated.status_code == 200, annotated.text
        project = annotated.json()
        store = client.app.state.service.store
        old_version = project["current_version"]
        old_raw = copy.deepcopy(store.load_raw(project["id"], old_version))
        baseline_rows = [row[1:] for row in _drawing_schedules(project)[0]]
        instance_id = next(item["instance_id"] for item in project["instances"]
                           if item["definition_id"] == definition_id)
        evidence = {}
        for state, suppressed in (("active", False), ("suppressed", True), ("restored", False)):
            if state != "active":
                project = change(client, url, project, "apply_design_changes", {
                    "idempotency_key": f"drawing-{state}", "changes": [
                        {"tool": "set_feature_suppression", "arguments": {
                            "feature_id": feature_id, "suppressed": suppressed}} for feature_id in ("hole", "pocket")]})
            Project.model_validate(project)
            version = project["current_version"]
            expected = stock if suppressed else active_shape
            assert_step(client, project, expected, 1)
            step_bytes = (store.artifact_dir(project["id"], version) / "model.step").read_bytes()
            step_path = output / f"{state}-v{version}.step"
            step_path.write_bytes(step_bytes)
            shape = cq.importers.importStep(str(step_path)).val()
            rows, _ = _drawing_schedules(project)
            assert [row[1:] for row in rows if row[3] != "状态"] == baseline_rows
            status_rows = [row for row in rows if row[3] == "状态"]
            assert {row[2] for row in status_rows} == ({"hole", "pocket"} if suppressed else set())
            assert all(row[0] == "项目特征" and row[-1] == "已抑制" for row in status_rows)
            detail_ids = {page["feature_id"] for page in _feature_detail_pages(project, shape)}
            assert detail_ids.intersection({"hole", "pocket"}) == (set() if suppressed else {"hole", "pocket"})
            pages, statuses = _step_dimension_annotations(project, shape)
            if suppressed:
                assert pages == []
                assert statuses == {"hole-radius": "仅参数索引：草图约束没有唯一的当前切削实体"}
            else:
                assert len(pages) == 1
                assert statuses == {"hole-radius": "已唯一映射 1 个同版 STEP 子形状"}
                assert pages[0]["shape"].geomType() == "CYLINDER"
                assert pages[0]["shape"]._geomAdaptor().Cylinder().Radius() == pytest.approx(2, abs=1e-7)
            assert _drawing_annotation_rows(project, statuses)[0][-1] == statuses["hole-radius"]
            cnc = client.get(f"{url}/parts/{instance_id}/export/cnc-step", params={"version": version})
            assert cnc.status_code == 200, cnc.text
            cnc_path = output / f"{state}-v{version}-cnc.step"
            cnc_path.write_bytes(cnc.content)
            cnc_shape = cq.importers.importStep(str(cnc_path)).val()
            assert cnc_shape.isValid() and len(cnc_shape.Solids()) == 1
            assert cnc_shape.cut(expected).Volume() <= 1e-7
            assert expected.cut(cnc_shape).Volume() <= 1e-7
            exported_json = client.get(f"{url}/export/json", params={"version": version})
            assert exported_json.status_code == 200, exported_json.text
            (output / f"{state}-v{version}.json").write_bytes(exported_json.content)
            pdf = client.get(f"{url}/export/pdf", params={"version": version})
            assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF-"), pdf.text
            pdf_path = output / f"{state}-v{version}.pdf"
            pdf_path.write_bytes(pdf.content)
            text = subprocess.run([pdftotext, "-layout", str(pdf_path), "-"],
                                  check=True, capture_output=True, text=True).stdout
            compact = "".join(text.split())
            assert "参数尺寸索引" in compact and "局部公差与GD&T来源索引" in compact
            assert "圆孔草图" in compact and "hole-profile" in compact and "pocket" in compact
            if suppressed:
                assert "参数详图" not in compact and "STEP子形状投影" not in compact
                assert compact.count("已抑制") == 2 and "仅参数索引" in compact
            else:
                assert "圆孔·参数详图" in compact and "口袋·参数详图" in compact
                assert "STEP子形状投影" in compact and "R2±0.1mm" in compact
            text_pages = ["".join(page.split()) for page in text.split("\f") if page.strip()]
            evidence[state] = {"version": version, "volume_mm3": shape.Volume(), "detail_ids": sorted(detail_ids),
                "projection_status": statuses["hole-radius"], "pdf_pages": len(text_pages),
                "page_numbers": {title: [number for number, page in enumerate(text_pages, 1) if title in page]
                    for title in ("参数详图", "STEP子形状投影", "参数尺寸索引", "局部公差与GD&T来源索引")}}
            if state == "active":
                old_step, old_json = step_bytes, exported_json.content
                old_files = stored_files(store)
        assert store.load_raw(project["id"], old_version) == old_raw
        assert client.get(f"{url}/export/step", params={"version": old_version}).content == old_step
        assert client.get(f"{url}/export/json", params={"version": old_version}).content == old_json
        final_files = stored_files(store)
        assert {path: final_files[path] for path in old_files} == old_files
        (output / "evidence.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")


def test_suppressed_duplicate_sketch_consumer_keeps_active_step_dimension_unique(tmp_path):
    stock = cq.Solid.makeBox(20, 20, 20)
    path = tmp_path / "single-hole.step"
    cq.exporters.export(stock.cut(cq.Solid.makeCylinder(2, 20, cq.Vector(10, 10, 0))).cut(
        cq.Solid.makeBox(4, 4, 2, cq.Vector(1, 1, 18))).clean(), str(path))
    shape = cq.importers.importStep(str(path)).val()
    feature = {"feature_id": "hole", "name": "圆孔", "type": "hole", "target_definition_id": "stock",
               "parameters": {"sketch_id": "profile", "length": 20, "reverse": True}}
    pocket = {"feature_id": "pocket", "name": "口袋", "type": "pocket", "target_definition_id": "stock",
              "parameters": {"x": 1, "y": 1, "length": 4, "width": 4, "depth": 2, "corner_radius": 0}}
    project = {"current_version": 1, "features": [feature, {**feature, "feature_id": "shadow", "suppressed": True},
        pocket, {**pocket, "feature_id": "pocket-shadow", "suppressed": True}],
        "sketches": [{"sketch_id": "profile", "name": "圆孔草图", "plane": "XY", "origin": [0, 0, 20],
            "entities": [{"entity_id": "rim", "type": "circle", "center": [10, 10], "radius": 2}],
            "constraints": [{"constraint_id": "radius", "kind": "radius", "entity_ids": ["rim"], "value": 2}]}],
        "instances": [{"instance_id": "stock", "definition_id": "stock", "pose": {}}],
        "part_definitions": [{"definition_id": "stock", "name": "方块", "manufacturing": {"process": "cnc"}}],
        "geometry": {"design_version": 1, "parts": [{"part_id": "stock", "name": "方块", "kind": "manufactured",
            "feature_ids": ["hole", "pocket"], "solid_count": 1,
            "volume_mm3": shape.Volume(), "bbox": {"min": [0, 0, 0], "max": [20, 20, 20]},
            "local_bbox": {"min": [0, 0, 0], "max": [20, 20, 20]}}]},
        "drawing_annotations": [{"annotation_id": "radius", "sketch_id": "profile", "constraint_id": "radius",
            "kind": "linear", "value": .1, "source_kind": "user_instruction", "source_reference": "圆孔半径公差"},
            {"annotation_id": "pocket-size", "feature_id": "pocket", "parameter": "length", "kind": "linear",
             "value": .1, "source_kind": "user_instruction", "source_reference": "口袋长度公差"}]}
    pages, statuses = _step_dimension_annotations(project, shape)
    assert statuses == {key: "已唯一映射 1 个同版 STEP 子形状" for key in ("radius", "pocket-size")}
    assert len(pages) == 2 and pages[0]["shape"].geomType() == "CYLINDER"
    assert pages[0]["shape"]._geomAdaptor().Cylinder().Radius() == pytest.approx(2, abs=1e-7)
    project["features"][3]["suppressed"] = False
    pages, statuses = _step_dimension_annotations(project, shape)
    assert len(pages) == 1
    assert statuses["pocket-size"] == "仅参数索引：多个腔槽特征对应同一 STEP 底面"
    project["features"][3]["suppressed"] = True
    project["features"][1]["suppressed"] = False
    pages, statuses = _step_dimension_annotations(project, shape)
    assert len(pages) == 1
    assert statuses["radius"] == "仅参数索引：草图约束没有唯一的当前切削实体"
    project["features"][1]["parameters"] = {**feature["parameters"], "sketch_id": "shadow-profile"}
    project["sketches"].append({**project["sketches"][0], "sketch_id": "shadow-profile"})
    pages, statuses = _step_dimension_annotations(project, shape)
    assert len(pages) == 1
    assert statuses["radius"] == "仅参数索引：不同草图引用同一 STEP 圆孔切削侧壁"
    project["features"][1]["suppressed"] = True
    pages, statuses = _step_dimension_annotations(project, shape)
    assert len(pages) == 2 and set(statuses.values()) == {"已唯一映射 1 个同版 STEP 子形状"}
