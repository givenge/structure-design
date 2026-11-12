"""Real native split descendants keep their public consumers and ambiguity."""

import copy
from hashlib import sha256
import json
import math
from pathlib import Path

import cadquery as cq
import pytest
from fastapi.testclient import TestClient

from app import topology
from app.cad import _edge_topology_signature, _face_topology_signature, build_geometry
from app.drawing import _step_dimension_annotations
from app.main import create_app
from auth_helpers import login
from test_json_topology_origin import exported_document
from test_point_datum_references import artifact_bytes, point_datum
from test_topology_references import change, face_annotation, face_datum


FIXTURE = Path(__file__).resolve().parents[2] / "fixtures/multisegment-shared-arc-notch.json"


def material(height, *, hole=False):
    block = cq.Solid.makeBox(8, 3.5, height, cq.Vector(-4, 1.5, 0))
    notch = cq.Solid.makeBox(3, 5, height, cq.Vector(-1.5, 0, 0))
    reference = block.cut(notch.cut(cq.Solid.makeCylinder(3, height)))
    return (reference.cut(cq.Solid.makeCylinder(.25, .5, cq.Vector(-3, 4, height - .5)))
            if hole else reference)


def split_references(project):
    feature = next(item for item in project["features"] if item["feature_id"] == "block")
    sketch = next(item for item in project["sketches"] if item["sketch_id"] == "profile")
    part = project["geometry"]["parts"][0]
    groups = {}
    for kind, role in (("face", "side"), ("edge", "start"), ("edge", "end")):
        key = topology.source_key("prism", "block", "profile", [feature["created_at"], sketch["created_at"]],
                                  "entity", "outer-2", role)
        refs = [ref for ref in part["topology_refs"] if ref["kind"] == kind and key in ref["source_keys"]]
        assert len(refs) == 2 and all(ref["source_status"] == "ambiguous" for ref in refs)
        groups[role] = refs
    height = feature["parameters"]["length"]
    points = [ref for ref in part["topology_refs"] if ref["kind"] == "vertex"
              and abs(abs(ref["point_mm"][0]) - 1.5) < 1e-9
              and ref["point_mm"][1] in (5, round(math.sqrt(6.75), 6))
              and min(abs(ref["point_mm"][2] - z) for z in (0, height)) < 1e-9]
    assert len(points) == 8 and all(ref["source_status"] == "untracked" and not ref["source_keys"] for ref in points)
    return part, groups, points


def assert_material_and_consumer(client, project, key, *, hole):
    height = next(feature for feature in project["features"] if feature["feature_id"] == "block")["parameters"]["length"]
    store = client.app.state.service.store
    path = store.artifact_dir(project["id"], project["current_version"]) / "model.step"
    step = cq.importers.importStep(str(path)).val()
    expected = material(height, hole=hole)
    assert step.isValid() and expected.isValid() and len(step.Solids()) == 1
    expected_volume = topology.volume(expected)
    assert abs(topology.volume(step) - expected_volume) < 1e-8
    assert abs(project["geometry"]["exact"]["volume_mm3"] - expected_volume) < 1e-8
    assert abs(topology.volume(step.cut(expected))) < 1e-8
    assert abs(topology.volume(expected.cut(step))) < 1e-8
    assert project["geometry"]["design_version"] == project["current_version"]
    part, groups, points = split_references(project)
    caps = [ref for ref in part["topology_refs"] if ref["kind"] == "face" and key in ref["source_keys"]]
    assert len(caps) == 1 and caps[0]["source_status"] == "unique"
    matches = [face for face in step.Faces()
               if sha256(_face_topology_signature(face)[0].encode()).hexdigest() == caps[0]["fingerprint"]]
    assert len(matches) == 1 and abs(matches[0].Center().z - height) < 1e-9
    for role, refs in groups.items():
        members, signature = ((step.Faces(), _face_topology_signature) if role == "side" else
                              (step.Edges(), _edge_topology_signature))
        for ref in refs:
            matches = [item for item in members if sha256(signature(item)[0].encode()).hexdigest() == ref["fingerprint"]]
            assert len(matches) == 1
            vertices = matches[0].Vertices()
            assert len(vertices) == (4 if role == "side" else 2)
            assert all(abs(vertex.Center().y - 5) < 1e-9
                       and min(abs(vertex.Center().x - x) for x in (-4, -1.5, 1.5, 4)) < 1e-9
                       and min(abs(vertex.Center().z - z) for z in (0, height)) < 1e-9 for vertex in vertices)
    for x in (-1.5, 1.5):
        for y in (5, math.sqrt(6.75)):
            for z in (0, height):
                assert sum(math.dist(vertex.Center().toTuple(), (x, y, z)) < 1e-9 for vertex in step.Vertices()) == 1
    if hole:
        datum = next(item for item in project["part_definitions"][0]["datums"] if item["datum_id"] == "tracked-plane")
        assert datum["status"] == "valid" and datum["topology_source"]["source_key"] == key
        assert datum["topology_source"]["design_version"] == project["current_version"]
        assert datum["pose"]["translation_mm"] == pytest.approx([-3, 4, height], abs=1e-9)
        report = next(item for item in project["geometry"]["sketch_reports"] if item["sketch_id"] == "face-hole-profile")
        assert report["plane_frame"]["origin_mm"] == pytest.approx([-3, 4, height], abs=1e-9)
        cylinders = [face for face in step.Faces() if face.geomType() == "CYLINDER"
                     and abs(face._geomAdaptor().Cylinder().Radius() - .25) < 1e-9]
        assert len(cylinders) == 1
        bounds = cylinders[0].BoundingBox()
        assert [bounds.xmin, bounds.ymin, bounds.zmin, bounds.xmax, bounds.ymax, bounds.zmax] == pytest.approx(
            [-3.25, 3.75, height - .5, -2.75, 4.25, height], abs=1e-9)
        annotation = project["drawing_annotations"][0]
        assert annotation["brep_source_key"] == key and annotation["brep_design_version"] == project["current_version"]
        pages, statuses = _step_dimension_annotations(project, step)
        assert len(pages) == 1 and "同版 STEP 唯一映射" in statuses[annotation["annotation_id"]]
        assert abs(pages[0]["reference"]["point_mm"][2] - height) < 1e-9
    return path, step, groups, points


def test_multisegment_cap_hole_json_history_and_ambiguous_selection_protection(tmp_path):
    record = {"fixture": str(FIXTURE), "stages": [], "raw_baseline_used": False}
    with TestClient(create_app(tmp_path / "original", build=build_geometry)) as client:
        login(client)
        response = client.post("/api/v1/projects", json={"template_id": "blank"})
        assert response.status_code == 200, response.text
        project = response.json()
        url = f"/api/v1/projects/{project['id']}"
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "multisegment-body", "changes": [
                {"tool": "create_sketch", "arguments": {"sketch": json.loads(FIXTURE.read_text())}},
                {"tool": "create_feature", "arguments": {"feature": {
                    "feature_id": "block", "name": "Split profile", "type": "extrude", "depends_on": [],
                    "parameters": {"sketch_id": "profile", "length": 3}}}},
            ]})
        part = project["geometry"]["parts"][0]
        cap = next(ref for ref in part["topology_refs"] if ref["kind"] == "face" and ref["normal"] == [0, 0, 1])
        assert cap["source_status"] == "unique" and len(cap["source_keys"]) == 1
        key = cap["source_keys"][0]
        path, _, _, _ = assert_material_and_consumer(client, project, key, hole=False)
        record["stages"].append({"stage": "created", "version": project["current_version"], "height_mm": 3})
        arguments = face_datum(project, part, cap)
        arguments["datum"]["pose"]["translation_mm"] = [-3, 4, 3]
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "multisegment-consumers", "changes": [
                {"tool": "create_datum", "arguments": arguments},
                {"tool": "add_drawing_annotation", "arguments": {"annotation": face_annotation(project, part, cap)}},
                {"tool": "create_sketch", "arguments": {"sketch": {
                    "sketch_id": "face-hole-profile", "name": "Blind hole", "plane": "XY", "origin": [0, 0, 0],
                    "datum_definition_id": "block", "datum_id": "tracked-plane",
                    "entities": [{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": .25}],
                    "constraints": [{"kind": "fixed", "entity_ids": ["circle"]}]}}},
                {"tool": "create_feature", "arguments": {"feature": {
                    "feature_id": "face-hole", "name": "Blind hole", "type": "cut", "depends_on": ["block"],
                    "parameters": {"sketch_id": "face-hole-profile", "length": .5, "reverse": True}}}},
            ]})
        old_path, old_shape, _, _ = assert_material_and_consumer(client, project, key, hole=True)
        old_project, old_step = copy.deepcopy(project), old_path.read_bytes()
        project = change(client, url, project, "update_feature_parameters", {
            "feature_id": "block", "parameters": {"length": 4}})
        assert_material_and_consumer(client, project, key, hole=True)
        assert old_path.read_bytes() == old_step
        historical = client.get(f"{url}/versions/{old_project['current_version']}")
        assert historical.status_code == 200 and historical.json() == old_project
        old_pages, _ = _step_dimension_annotations(historical.json(), old_shape)
        assert abs(old_pages[0]["reference"]["point_mm"][2] - 3) < 1e-9
        downloaded = client.get(f"{url}/export/step?version={old_project['current_version']}")
        assert downloaded.status_code == 200 and downloaded.content == old_step
        document = exported_document(client, project)
        record["stages"].append({"stage": "resized", "version": project["current_version"], "height_mm": 4})
    with TestClient(create_app(tmp_path / "restored", build=build_geometry)) as restored:
        login(restored)
        response = restored.post("/api/v1/projects/imports/json", json=document)
        assert response.status_code == 200, response.text
        imported = response.json()
        assert imported["id"] != project["id"] and imported["current_version"] == 1
        imported_url = f"/api/v1/projects/{imported['id']}"
        assert_material_and_consumer(restored, imported, key, hole=True)
        record["stages"].append({"stage": "restored", "version": 1, "height_mm": 4})
        imported = change(restored, imported_url, imported, "update_feature_parameters", {
            "feature_id": "block", "parameters": {"length": 5}})
        path, _, groups, points = assert_material_and_consumer(restored, imported, key, hole=True)
        record["stages"].append({"stage": "restored-resized", "version": imported["current_version"], "height_mm": 5})
        store = restored.app.state.service.store
        snapshot, versions, files = store.load_raw(imported["id"]), store.versions(imported["id"]), artifact_bytes(store, imported)
        part = imported["geometry"]["parts"][0]
        attempts = []
        for index, face in enumerate(groups["side"]):
            annotation = face_annotation(imported, part, face)
            annotation["annotation_id"] = f"split-face-{index}"
            attempts.extend([("create_datum", face_datum(imported, part, face)),
                             ("add_drawing_annotation", {"annotation": annotation})])
        for role in ("start", "end"):
            for index, edge in enumerate(groups[role]):
                attempts.append(("create_feature", {"feature": {
                    "feature_id": f"split-fillet-{role}-{index}", "name": "Split edge", "type": "fillet", "depends_on": ["block"],
                    "parameters": {"target_feature_id": "block", "size": .1, "edge_set": "selected",
                        "edge_part_id": part["part_id"], "edge_reference_id": edge["reference_id"],
                        "edge_fingerprint": edge["fingerprint"], "topology_design_version": imported["current_version"]}}}))
        for tool, arguments in attempts:
            rejected = restored.post(imported_url + "/tools", json={"tool": tool,
                "expected_version": imported["current_version"], "arguments": arguments})
            assert rejected.status_code == 422 and rejected.json()["detail"]["code"] == "ambiguous_brep_source", rejected.text
        rejected = restored.post(imported_url + "/tools", json={"tool": "create_datum",
            "expected_version": imported["current_version"], "arguments": point_datum(imported, part, points[0])})
        assert rejected.status_code == 422, rejected.text
        replacement = copy.deepcopy(next(sketch for sketch in imported["sketches"] if sketch["sketch_id"] == "profile"))
        replacement["sketch_id"] = "replacement-profile"
        replacement.pop("created_at", None)
        replacement.pop("modified_at", None)
        rejected = restored.post(imported_url + "/tools", json={"tool": "apply_design_changes",
            "expected_version": imported["current_version"], "arguments": {"idempotency_key": "replace-split-author", "changes": [
                {"tool": "create_sketch", "arguments": {"sketch": replacement}},
                {"tool": "update_feature_parameters", "arguments": {"feature_id": "block", "parameters": {"sketch_id": "replacement-profile"}}},
            ]}})
        assert rejected.status_code == 422 and rejected.json()["detail"]["code"] == "geometry_failure", rejected.text
        assert all(name in rejected.text for name in ("missing", "tracked-plane", "face-hole-profile", "face-hole")), rejected.text
        invalid = copy.deepcopy(next(sketch for sketch in imported["sketches"] if sketch["sketch_id"] == "profile"))
        next(entity for entity in invalid["entities"] if entity["entity_id"] == "outer-1")["end"] = [4, 6]
        rejected = restored.post(imported_url + "/tools", json={"tool": "update_sketch",
            "expected_version": imported["current_version"], "arguments": {"sketch": invalid}})
        assert rejected.status_code == 422, rejected.text
        rejected = restored.post(imported_url + "/tools", json={"tool": "update_feature_parameters",
            "expected_version": 1, "arguments": {"feature_id": "block", "parameters": {"length": 6}}})
        assert rejected.status_code == 409 and rejected.json()["detail"]["code"] == "version_conflict", rejected.text
        assert restored.get(imported_url).json() == imported
        assert store.load_raw(imported["id"]) == snapshot and store.versions(imported["id"]) == versions
        assert artifact_bytes(store, imported) == files
        downloaded = restored.get(f"{imported_url}/export/step?version={imported['current_version']}")
        assert downloaded.status_code == 200 and downloaded.content == path.read_bytes()
        record.update(cap_source_key=key, ambiguous_requests_rejected=len(attempts), split_points_untracked=len(points),
                      imported_files_unchanged=True, historical_step_unchanged=True, independent_material_budget_mm3=1e-8)
    (tmp_path / "consumer-validation.json").write_text(json.dumps(record, indent=2) + "\n")
