"""Ordinary ellipse and periodic spline caps keep their public consumer identities."""
import copy
import math

import cadquery as cq
import pytest
from fastapi.testclient import TestClient

from app import topology
from app.cad import build_geometry
from app.drawing import _step_dimension_annotations
from app.main import create_app
from app.sketch_solver import solve_sketch
from auth_helpers import login
from test_json_topology_origin import exported_document
from test_derived_point_references import edge_datum
from test_point_datum_references import artifact_bytes, point_datum
from test_topology_references import add_face_hole, change, face_annotation, face_datum


def curve_profile(kind):
    entity = ({"entity_id": "curve", "type": "ellipse", "center": [0, 0], "major_radius": 10,
               "minor_radius": 6, "rotation_degrees": 30} if kind == "ellipse" else
              {"entity_id": "curve", "type": "spline", "control_points": [
                  [10, 0], [7, 7], [0, 9], [-7, 6], [-10, 0], [-5, -7], [2, -8], [8, -5]]})
    return {"sketch_id": "profile", "name": kind, "plane": "XY", "entities": [entity],
            "constraints": [{"kind": "fixed", "entity_ids": ["curve"]}]}


def assert_curved_consumer(client, project, key, xy):
    path = client.app.state.service.store.artifact_dir(project["id"], project["current_version"]) / "model.step"
    shape = cq.importers.importStep(str(path)).val()
    assert shape.isValid() and len(shape.Solids()) == 1
    assert topology.volume(shape) == pytest.approx(project["geometry"]["exact"]["volume_mm3"], abs=1e-8)
    height = project["features"][0]["parameters"]["length"]
    datum = project["part_definitions"][0]["datums"][0]
    assert datum["status"] == "valid" and datum["topology_source"]["source_key"] == key
    assert datum["topology_source"]["design_version"] == project["current_version"]
    assert datum["pose"]["translation_mm"] == pytest.approx([*xy, height], abs=1e-6)
    report = next(item for item in project["geometry"]["sketch_reports"] if item["sketch_id"] == "face-hole-profile")
    assert report["plane_frame"]["origin_mm"] == pytest.approx([*xy, height], abs=1e-6)
    holes = [face for face in shape.Faces() if face.geomType() == "CYLINDER"]
    assert len(holes) == 1
    bounds = holes[0].BoundingBox()
    assert [bounds.xmin, bounds.ymin, bounds.zmin, bounds.xmax, bounds.ymax, bounds.zmax] == pytest.approx(
        [xy[0] - 2, xy[1] - 2, height - 4, xy[0] + 2, xy[1] + 2, height], abs=1e-6)
    profile = next(item for item in project["sketches"] if item["sketch_id"] == "profile")
    _, wires = solve_sketch(profile, return_wires=True)
    assert topology.volume(shape) == pytest.approx(topology.area(cq.Face.makeFromWires(wires[0])) * height - math.pi * 16, abs=1e-8)
    annotation = project["drawing_annotations"][0]
    assert annotation["brep_source_key"] == key and annotation["brep_design_version"] == project["current_version"]
    pages, statuses = _step_dimension_annotations(project, shape)
    assert len(pages) == 1 and "同版 STEP 唯一映射" in statuses[annotation["annotation_id"]]
    assert pages[0]["reference"]["point_mm"][2] == pytest.approx(height)
    return path, shape


@pytest.mark.parametrize("kind", ["ellipse", "spline"])
def test_curved_cap_datum_hole_drawing_follow_parameters_json_and_history(tmp_path, kind):
    with TestClient(create_app(tmp_path / "original", build=build_geometry)) as client:
        login(client)
        response = client.post("/api/v1/projects", json={"template_id": "blank"})
        assert response.status_code == 200, response.text
        project = response.json()
        url = f"/api/v1/projects/{project['id']}"
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "curved-body", "changes": [
                {"tool": "create_sketch", "arguments": {"sketch": curve_profile(kind)}},
                {"tool": "create_feature", "arguments": {"feature": {
                    "feature_id": "block", "name": kind, "type": "extrude", "depends_on": [],
                    "parameters": {"sketch_id": "profile", "length": 8}}}},
            ]})
        part = project["geometry"]["parts"][0]
        cap = next(item for item in part["topology_refs"] if item["kind"] == "face" and item["normal"] == [0, 0, 1])
        assert cap["source_status"] == "unique" and len(cap["source_keys"]) == 1
        key, xy = cap["source_keys"][0], cap["point_mm"][:2]
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "curved-consumers", "changes": [
                {"tool": "create_datum", "arguments": face_datum(project, part, cap)},
                {"tool": "add_drawing_annotation", "arguments": {"annotation": face_annotation(project, part, cap)}},
            ]})
        project = add_face_hole(client, url, project)
        old_path, old_shape = assert_curved_consumer(client, project, key, xy)
        old_step, old_project = old_path.read_bytes(), copy.deepcopy(project)
        profile = copy.deepcopy(project["sketches"][0])
        entity = profile["entities"][0]
        if kind == "ellipse":
            entity["major_radius"] = 12
        else:
            entity["control_points"] = [[x * 1.2, y * 1.2] for x, y in entity["control_points"]]
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "curved-resize", "changes": [
                {"tool": "update_sketch", "arguments": {"sketch": profile}},
                {"tool": "update_feature_parameters", "arguments": {"feature_id": "block", "parameters": {"length": 12}}},
            ]})
        assert_curved_consumer(client, project, key, xy)
        assert project["sketches"][0]["created_at"] == old_project["sketches"][0]["created_at"]
        assert old_path.read_bytes() == old_step
        historical = client.get(f"{url}/versions/{old_project['current_version']}")
        assert historical.status_code == 200 and historical.json() == old_project
        old_pages, _ = _step_dimension_annotations(historical.json(), old_shape)
        assert old_pages[0]["reference"]["point_mm"][2] == pytest.approx(8)
        downloaded = client.get(f"{url}/export/step?version={old_project['current_version']}")
        assert downloaded.status_code == 200 and downloaded.content == old_step
        document = exported_document(client, project)
    with TestClient(create_app(tmp_path / "restored", build=build_geometry)) as restored:
        login(restored)
        response = restored.post("/api/v1/projects/imports/json", json=document)
        assert response.status_code == 200, response.text
        imported = response.json()
        imported_url = f"/api/v1/projects/{imported['id']}"
        assert_curved_consumer(restored, imported, key, xy)
        imported = change(restored, imported_url, imported, "update_feature_parameters", {
            "feature_id": "block", "parameters": {"length": 14}})
        path, _ = assert_curved_consumer(restored, imported, key, xy)
        previous_path = path
        previous_step = path.read_bytes()
        forged = copy.deepcopy(imported["sketches"][0])
        forged["created_at"] = "replacement-author"
        normalized = change(restored, imported_url, imported, "update_sketch", {"sketch": forged})
        assert normalized["sketches"][0]["created_at"] == imported["sketches"][0]["created_at"]
        path, _ = assert_curved_consumer(restored, normalized, key, xy)
        assert previous_path.read_bytes() == previous_step
        current_step = path.read_bytes()
        if kind == "ellipse":
            forged["entities"][0]["minor_radius"] = forged["entities"][0]["major_radius"]
        else:
            forged["entities"][0]["control_points"][1] = forged["entities"][0]["control_points"][0]
        rejected = restored.post(imported_url + "/tools", json={"tool": "update_sketch",
            "expected_version": normalized["current_version"], "arguments": {"sketch": forged}})
        assert rejected.status_code == 422, rejected.text
        assert restored.get(imported_url).json() == normalized and path.read_bytes() == current_step


def assert_curved_boundary_annotations(client, project, keys, kind):
    path = client.app.state.service.store.artifact_dir(project["id"], project["current_version"]) / "model.step"
    shape = cq.importers.importStep(str(path)).val()
    assert shape.isValid() and len(shape.Solids()) == 1
    profile = project["sketches"][0]
    _, wires = solve_sketch(profile, return_wires=True)
    expected_volume = topology.area(cq.Face.makeFromWires(wires[0])) * project["features"][0]["parameters"]["length"]
    assert topology.volume(shape) == pytest.approx(expected_volume, abs=1e-8)
    assert project["geometry"]["exact"]["volume_mm3"] == pytest.approx(expected_volume, abs=1e-8)
    references = project["geometry"]["parts"][0]["topology_refs"]
    for name, key in keys.items():
        matches = [ref for ref in references if key in ref["source_keys"]]
        assert len(matches) == 1 and matches[0]["source_status"] == "unique"
        assert matches[0]["geometry_type"] == ("EXTRUSION" if name == "side" else
                                               "ELLIPSE" if kind == "ellipse" else "BSPLINE")
        annotation = next(item for item in project["drawing_annotations"] if item["annotation_id"] == name)
        assert annotation["brep_source_key"] == key
        assert annotation["brep_design_version"] == project["current_version"]
    pages, statuses = _step_dimension_annotations(project, shape)
    assert len(pages) == 3 and all("同版 STEP 唯一映射" in value for value in statuses.values()), statuses
    for page in pages:
        annotation = page["annotation"]
        if annotation["annotation_id"] in ("start-edge", "end-edge"):
            expected_z = profile["origin"][2] if annotation["annotation_id"] == "start-edge" else (
                profile["origin"][2] + project["features"][0]["parameters"]["length"])
            assert page["reference"]["point_mm"][2] == pytest.approx(expected_z, abs=1e-6)
    return path, shape


@pytest.mark.parametrize("kind", ["ellipse", "spline"])
def test_curved_boundaries_follow_json_history_and_reject_untracked_seam_points(tmp_path, kind):
    with TestClient(create_app(tmp_path / "original", build=build_geometry)) as client:
        login(client)
        response = client.post("/api/v1/projects", json={"template_id": "blank"})
        assert response.status_code == 200, response.text
        project = response.json()
        url = f"/api/v1/projects/{project['id']}"
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "curved-boundary-body", "changes": [
                {"tool": "create_sketch", "arguments": {"sketch": curve_profile(kind)}},
                {"tool": "create_feature", "arguments": {"feature": {
                    "feature_id": "block", "name": kind, "type": "extrude", "depends_on": [],
                    "parameters": {"sketch_id": "profile", "length": 8}}}},
            ]})
        part = project["geometry"]["parts"][0]
        curve_type = "ELLIPSE" if kind == "ellipse" else "BSPLINE"
        selected = {name: next(ref for ref in part["topology_refs"] if ref["kind"] == "edge"
            and ref["geometry_type"] == curve_type and ref["point_mm"][2] == z)
            for name, z in (("start-edge", 0), ("end-edge", 8))}
        selected["side"] = next(ref for ref in part["topology_refs"] if ref["kind"] == "face"
                                and ref["geometry_type"] == "EXTRUSION")
        assert all(ref["source_status"] == "unique" and len(ref["source_keys"]) == 1 for ref in selected.values())
        keys = {name: ref["source_keys"][0] for name, ref in selected.items()}
        store = client.app.state.service.store
        original_files, original_versions = artifact_bytes(store, project), store.versions(project["id"])
        vertices = [ref for ref in part["topology_refs"] if ref["kind"] == "vertex"]
        assert len(vertices) == 2 and all(ref["source_status"] == "untracked" for ref in vertices)
        seam = next(ref for ref in part["topology_refs"] if ref["kind"] == "edge" and ref["geometry_type"] == "LINE")
        assert seam["source_status"] == "untracked"
        rejected_arguments = [face_datum(project, part, selected["side"]),
                              *[point_datum(project, part, point) for point in vertices],
                              *[edge_datum(project, part, seam, point) for point in seam["derived_points"]]]
        for arguments in rejected_arguments:
            rejected = client.post(url + "/tools", json={"tool": "create_datum",
                "expected_version": project["current_version"], "arguments": arguments})
            assert rejected.status_code == 422, rejected.text
            assert client.get(url).json() == project
            assert artifact_bytes(store, project) == original_files and store.versions(project["id"]) == original_versions
        changes = []
        for name, ref in selected.items():
            annotation = face_annotation(project, part, ref)
            annotation["annotation_id"] = name
            changes.append({"tool": "add_drawing_annotation", "arguments": {"annotation": annotation}})
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "curved-boundary-annotations", "changes": changes})
        old_path, old_shape = assert_curved_boundary_annotations(client, project, keys, kind)
        old_step, old_project = old_path.read_bytes(), copy.deepcopy(project)
        profile = copy.deepcopy(project["sketches"][0])
        profile["origin"] = [3, -2, 4]
        if kind == "ellipse":
            profile["entities"][0]["major_radius"] = 12
        else:
            profile["entities"][0]["control_points"] = [[x * 1.2, y * 1.2] for x, y in profile["entities"][0]["control_points"]]
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "curved-boundary-resize", "changes": [
                {"tool": "update_sketch", "arguments": {"sketch": profile}},
                {"tool": "update_feature_parameters", "arguments": {"feature_id": "block", "parameters": {"length": 12}}},
            ]})
        assert_curved_boundary_annotations(client, project, keys, kind)
        assert old_path.read_bytes() == old_step and client.get(f"{url}/versions/{old_project['current_version']}").json() == old_project
        old_pages, old_statuses = _step_dimension_annotations(old_project, old_shape)
        assert len(old_pages) == 3 and all("同版 STEP 唯一映射" in value for value in old_statuses.values())
        assert client.get(f"{url}/export/step?version={old_project['current_version']}").content == old_step
        document = exported_document(client, project)
    with TestClient(create_app(tmp_path / "restored", build=build_geometry)) as restored:
        login(restored)
        response = restored.post("/api/v1/projects/imports/json", json=document)
        assert response.status_code == 200, response.text
        imported = response.json()
        imported_url = f"/api/v1/projects/{imported['id']}"
        assert_curved_boundary_annotations(restored, imported, keys, kind)
        imported = change(restored, imported_url, imported, "update_feature_parameters", {
            "feature_id": "block", "parameters": {"length": 14}})
        assert_curved_boundary_annotations(restored, imported, keys, kind)
        recreated = copy.deepcopy(document)
        recreated["project"]["sketches"][0]["created_at"] = "2026-11-10T00:00:00Z"
        response = restored.post("/api/v1/projects/imports/json", json=recreated)
        assert response.status_code == 200, response.text
        replacement = response.json()
        assert all(not any(key in ref["source_keys"] for ref in replacement["geometry"]["parts"][0]["topology_refs"])
                   for key in keys.values())
        path = restored.app.state.service.store.artifact_dir(replacement["id"], replacement["current_version"]) / "model.step"
        pages, statuses = _step_dimension_annotations(replacement, cq.importers.importStep(str(path)).val())
        assert pages == [] and all("仅来源索引" in value for value in statuses.values()), statuses
