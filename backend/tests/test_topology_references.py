import math

import cadquery as cq
import pytest
from fastapi.testclient import TestClient

from app.cad import build_geometry
from app.drawing import _step_dimension_annotations
from app.main import create_app
from app.store import DesignError
from auth_helpers import login
from test_sketch_features import blank_block, block_face, rectangle


def face_annotation(project, part, face):
    return {
        "annotation_id": "top-face-position", "brep_part_id": part["part_id"],
        "brep_reference_id": face["reference_id"],
        "brep_design_version": project["current_version"],
        "kind": "linear", "value": 0.1, "symbol": None, "datum_ids": [],
        "source_kind": "user_instruction", "source_reference": "测试顶面位置公差",
    }


def change(client, url, project, tool, arguments):
    response = client.post(f"{url}/tools", json={
        "tool": tool, "expected_version": project["current_version"], "arguments": arguments,
    })
    assert response.status_code == 200, response.text
    return response.json()["project"]


def face_datum(project, part, face, rotation=None):
    return {
        "definition_id": "block", "datum": {
            "datum_id": "tracked-plane", "name": "来源面基准", "kind": "plane",
            "pose": {"translation_mm": face["point_mm"], "rotation_xyzw": rotation or [0, 0, 0, 1]},
            "topology_source": {"part_id": part["part_id"], "reference_id": face["reference_id"],
                "fingerprint": face["fingerprint"], "design_version": project["current_version"]},
        },
    }


def add_face_hole(client, url, project):
    return change(client, url, project, "apply_design_changes", {
        "idempotency_key": "tracked-face-hole", "changes": [
            {"tool": "create_sketch", "arguments": {"sketch": {
                "sketch_id": "face-hole-profile", "name": "跟随基准的孔", "plane": "XY",
                "origin": [0, 0, 0], "datum_definition_id": "block", "datum_id": "tracked-plane",
                "entities": [{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": 2}],
                "constraints": [{"kind": "fixed", "entity_ids": ["circle"]}],
            }}},
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": "face-hole", "name": "跟随基准的盲孔", "type": "cut",
                "parameters": {"sketch_id": "face-hole-profile", "length": 4, "reverse": True},
                "depends_on": ["block"],
            }}},
        ],
    })


def saved_shape(client, project):
    path = client.app.state.service.store.artifact_dir(project["id"], project["current_version"]) / "model.step"
    shape = cq.importers.importStep(str(path)).val()
    assert shape.isValid() and len(shape.Solids()) == 1
    assert shape.Volume() == pytest.approx(project["geometry"]["exact"]["volume_mm3"], rel=1e-7)
    return path, shape


def assert_hole_follows_top(project, shape, height):
    datum = next(item for item in project["part_definitions"][0]["datums"]
                 if item["datum_id"] == "tracked-plane")
    assert datum["status"] == "valid"
    assert datum["pose"]["translation_mm"] == pytest.approx([10, 10, height])
    assert datum["topology_source"]["design_version"] == project["current_version"]
    report = next(item for item in project["geometry"]["sketch_reports"]
                  if item["sketch_id"] == "face-hole-profile")
    assert report["plane_frame"]["origin_mm"] == pytest.approx([10, 10, height])
    cylinders = [face for face in shape.Faces() if face.geomType() == "CYLINDER"]
    assert len(cylinders) == 1
    bounds = cylinders[0].BoundingBox()
    assert [bounds.xmin, bounds.ymin, bounds.zmin, bounds.xmax, bounds.ymax, bounds.zmax] == pytest.approx(
        [8, 8, height - 4, 12, 12, height], abs=1e-6)
    assert shape.Volume() == pytest.approx(400 * height - math.pi * 4 * 4, rel=1e-7)


def test_metadata_save_failure_preserves_shared_current_and_historical_step(tmp_path, monkeypatch):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_block(client)
        part, face = block_face(project)
        annotated = client.post(f"{url}/drawing-annotations", json={
            "expected_version": project["current_version"],
            "annotation": face_annotation(project, part, face),
        })
        assert annotated.status_code == 200, annotated.text
        project = annotated.json()
        store = client.app.state.service.store
        version = project["current_version"]
        directory = store.artifact_dir(project["id"], version)
        assert directory == store.artifact_dir(project["id"], version - 1)
        original_step = (directory / "model.step").read_bytes()
        original_snapshot = store.load_raw(project["id"])
        original_versions = store.versions(project["id"])
        shape = cq.importers.importStep(str(directory / "model.step")).val()
        assert shape.isValid() and len(shape.Solids()) == 1

        def reject_save(*args, **kwargs):
            raise DesignError("version_conflict", "模拟保存时发生版本竞争", 409)

        monkeypatch.setattr(store, "save", reject_save)
        rejected = client.delete(
            f"{url}/drawing-annotations/top-face-position?expected_version={version}")
        assert rejected.status_code == 409, rejected.text
        assert rejected.json()["detail"]["code"] == "version_conflict"
        assert store.load_raw(project["id"]) == original_snapshot
        assert store.versions(project["id"]) == original_versions
        assert (directory / "model.step").read_bytes() == original_step
        for source_version in (version - 1, version):
            downloaded = client.get(f"{url}/export/step?version={source_version}")
            assert downloaded.status_code == 200, downloaded.text
            assert downloaded.content == original_step


def test_extrude_face_source_follows_length_before_dependent_cut_and_keeps_history(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_block(client)
        part, face = block_face(project)
        assert face["source_status"] == "unique"
        assert len(face["source_keys"]) == 1
        source_key = face["source_keys"][0]
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "tracked-top-datum-and-annotation", "changes": [
                {"tool": "create_datum", "arguments": face_datum(project, part, face)},
                {"tool": "add_drawing_annotation", "arguments": {
                    "annotation": face_annotation(project, part, face)}},
            ],
        })
        assert project["part_definitions"][0]["datums"][0]["topology_source"]["source_key"] == source_key
        assert project["drawing_annotations"][0]["brep_source_key"] == source_key
        project = add_face_hole(client, url, project)
        old_path, old_shape = saved_shape(client, project)
        assert_hole_follows_top(project, old_shape, 20)
        old_step = old_path.read_bytes()
        old_version = project["current_version"]
        store = client.app.state.service.store
        old_snapshot = store.load_raw(project["id"], old_version)
        old_annotation = project["drawing_annotations"][0].copy()
        old_pages, old_statuses = _step_dimension_annotations(project, old_shape)
        assert len(old_pages) == 1 and "同版 STEP 唯一映射" in old_statuses["top-face-position"]

        project = change(client, url, project, "update_feature_parameters", {
            "feature_id": "block", "parameters": {"length": 30},
        })
        _, shape = saved_shape(client, project)
        assert_hole_follows_top(project, shape, 30)
        datum_source = project["part_definitions"][0]["datums"][0]["topology_source"]
        assert datum_source["source_key"] == source_key
        annotation = project["drawing_annotations"][0]
        assert annotation["brep_source_key"] == source_key
        assert annotation["brep_design_version"] == project["current_version"]
        assert annotation["brep_reference_id"] != old_annotation["brep_reference_id"]
        pages, statuses = _step_dimension_annotations(project, shape)
        assert len(pages) == 1 and "同版 STEP 唯一映射" in statuses["top-face-position"]
        assert pages[0]["reference"]["point_mm"][2] == pytest.approx(30)
        assert old_path.read_bytes() == old_step
        assert store.load_raw(project["id"], old_version) == old_snapshot
        historical = client.get(f"{url}/versions/{old_version}").json()
        assert historical["drawing_annotations"][0] == old_annotation
        historical_pages, _ = _step_dimension_annotations(historical, old_shape)
        assert historical_pages[0]["reference"]["point_mm"][2] == pytest.approx(20)
        downloaded = client.get(f"{url}/export/step?version={old_version}")
        assert downloaded.status_code == 200 and downloaded.content == old_step


def test_datum_binding_uses_geometry_instance_pose_before_other_staged_changes(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_block(client)
        part, face = block_face(project)
        arguments = face_datum(project, part, face)
        arguments["datum"]["pose"]["translation_mm"] = [10, 10, 25]
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "move-before-datum", "changes": [
                {"tool": "update_part_instance_pose", "arguments": {"instance_id": part["part_id"],
                    "pose": {"translation_mm": [30, 0, 0], "rotation_xyzw": [0, math.sqrt(0.5), 0, math.sqrt(0.5)]}}},
                {"tool": "create_datum", "arguments": arguments},
            ],
        })
        datum = project["part_definitions"][0]["datums"][0]
        assert datum["topology_source"]["source_plane"]["normal"] == pytest.approx([0, 0, 1])
        assert datum["topology_source"]["source_plane"]["offset_mm"] == pytest.approx(20)
        assert datum["pose"]["translation_mm"] == pytest.approx([10, 10, 25])
        assert datum["pose"]["rotation_xyzw"] == pytest.approx([0, 0, 0, 1])
        project = change(client, url, project, "update_feature_parameters", {
            "feature_id": "block", "parameters": {"length": 30},
        })
        assert project["part_definitions"][0]["datums"][0]["pose"]["translation_mm"] == pytest.approx([10, 10, 35])
        _, shape = saved_shape(client, project)
        assert shape.BoundingBox().xlen == pytest.approx(30)


def splitting_slot_changes():
    return [
        {"tool": "create_sketch", "arguments": {"sketch": rectangle(
            "split-profile", plane="XY", origin=[5, 0, 20], width=2, height=20)}},
        {"tool": "create_feature", "arguments": {"feature": {
            "feature_id": "split-top", "name": "分裂顶面的浅槽", "type": "cut",
            "parameters": {"sketch_id": "split-profile", "length": 5, "reverse": True},
            "depends_on": ["block"],
        }}},
    ]


def test_split_face_keeps_drawing_at_original_revision_and_reports_ambiguity(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_block(client)
        part, face = block_face(project)
        source_key = face["source_keys"][0]
        annotated = client.post(f"{url}/drawing-annotations", json={
            "expected_version": project["current_version"],
            "annotation": face_annotation(project, part, face),
        })
        assert annotated.status_code == 200, annotated.text
        project = annotated.json()
        original_annotation = project["drawing_annotations"][0].copy()
        original_path, original_shape = saved_shape(client, project)
        original_step = original_path.read_bytes()
        original_version = project["current_version"]
        original_pages, _ = _step_dimension_annotations(project, original_shape)
        assert len(original_pages) == 1

        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "split-annotated-top-face", "changes": splitting_slot_changes(),
        })
        _, shape = saved_shape(client, project)
        references = [reference for part in project["geometry"]["parts"]
                      for reference in part["topology_refs"]
                      if reference["kind"] == "face" and source_key in reference["source_keys"]]
        assert len(references) == 2
        assert {reference["source_status"] for reference in references} == {"ambiguous"}
        assert project["drawing_annotations"][0] == original_annotation
        diagnostics = " ".join(project["geometry"]["diagnostics"])
        assert "ambiguous" in diagnostics and "top-face-position" in diagnostics
        pages, statuses = _step_dimension_annotations(project, shape)
        assert pages == []
        assert f"旧修订 v{original_version}" in statuses["top-face-position"]
        assert "需重新选择" in statuses["top-face-position"]
        assert original_path.read_bytes() == original_step
        historical = client.get(f"{url}/versions/{original_version}").json()
        assert historical["drawing_annotations"][0] == original_annotation
        historical_pages, _ = _step_dimension_annotations(historical, original_shape)
        assert len(historical_pages) == 1

        # A geometrically selectable fragment must not downgrade ambiguous provenance to a legacy fingerprint.
        part = project["geometry"]["parts"][0]
        fragment = references[0]
        new_annotation = face_annotation(project, part, fragment)
        new_annotation["annotation_id"] = "fragment-annotation"
        attempts = [
            ("create_datum", face_datum(project, part, fragment)),
            ("add_drawing_annotation", {"annotation": new_annotation}),
            ("create_feature", {"feature": {
                "feature_id": "fragment-fillet", "name": "片段圆角", "type": "fillet", "depends_on": ["block"],
                "parameters": {"target_feature_id": "block", "size": 0.25, "edge_set": "face",
                    "face_part_id": part["part_id"], "face_reference_id": fragment["reference_id"],
                    "face_fingerprint": fragment["fingerprint"], "face_topology_design_version": project["current_version"]},
            }}),
        ]
        for tool, arguments in attempts:
            rejected = client.post(f"{url}/tools", json={"tool": tool,
                "expected_version": project["current_version"], "arguments": arguments})
            assert rejected.status_code == 422, rejected.text
            assert rejected.json()["detail"]["code"] == "ambiguous_brep_source"
            assert client.get(url).json()["current_version"] == project["current_version"]


@pytest.mark.parametrize("failure", ["ambiguous", "missing"])
def test_changed_face_with_dependent_cut_fails_atomically_and_names_downstream_objects(tmp_path, failure):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_block(client)
        part, face = block_face(project)
        rotation = None
        if failure == "missing":
            face = next(reference for reference in part["topology_refs"]
                        if reference["kind"] == "face" and reference["normal"] == [1, 0, 0])
            rotation = [0, math.sqrt(0.5), 0, math.sqrt(0.5)]
        assert face["source_status"] == "unique"
        project = change(client, url, project, "create_datum", face_datum(project, part, face, rotation))
        project = add_face_hole(client, url, project)
        path, _ = saved_shape(client, project)
        original_step = path.read_bytes()
        store = client.app.state.service.store
        original_snapshot = store.load_raw(project["id"])
        original_versions = store.versions(project["id"])
        original_directories = set(store.artifacts.iterdir())
        changes = splitting_slot_changes()
        if failure == "missing":
            profile = next(item for item in project["sketches"] if item["sketch_id"] == "block-profile")
            profile["entities"] = [item for item in profile["entities"] if item["entity_id"] != "right"]
            next(item for item in profile["entities"] if item["entity_id"] == "top")["start"] = [20, 0]
            profile["constraints"] = [item for item in profile["constraints"] if "right" not in item["entity_ids"]]
            changes = [{"tool": "update_sketch", "arguments": {"sketch": profile}}]
        rejected = client.post(f"{url}/tools", json={
            "tool": "apply_design_changes", "expected_version": project["current_version"],
            "arguments": {"idempotency_key": f"lost-face-{failure}", "changes": changes},
        })
        assert rejected.status_code == 422, rejected.text
        detail = rejected.json()["detail"]
        assert detail["code"] == "geometry_failure"
        diagnostics = " ".join(detail["diagnostics"])
        for expected in (failure, "tracked-plane", "face-hole-profile", "face-hole"):
            assert expected in diagnostics
        assert store.load_raw(project["id"]) == original_snapshot
        assert store.versions(project["id"]) == original_versions
        assert set(store.artifacts.iterdir()) == original_directories
        assert path.read_bytes() == original_step
        downloaded = client.get(f"{url}/export/step?version={project['current_version']}")
        assert downloaded.status_code == 200 and downloaded.content == original_step


@pytest.mark.parametrize("consumer", ["datum", "annotation", "feature"])
def test_current_reference_rejects_a_forged_topology_source_without_committing(tmp_path, consumer):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_block(client)
        part, face = block_face(project)
        forged = "topo_" + "0" * 64
        assert forged not in face["source_keys"]
        if consumer == "datum":
            tool, arguments = "create_datum", face_datum(project, part, face)
            arguments["datum"]["topology_source"]["source_key"] = forged
        elif consumer == "annotation":
            annotation = {**face_annotation(project, part, face), "brep_source_key": forged}
            tool, arguments = "add_drawing_annotation", {"annotation": annotation}
        else:
            tool, arguments = "create_feature", {"feature": {
                "feature_id": "forged-face-fillet", "name": "伪造面来源", "type": "fillet",
                "parameters": {"target_feature_id": "block", "size": 0.5, "edge_set": "face",
                    "face_reference_id": face["reference_id"], "face_fingerprint": face["fingerprint"],
                    "face_part_id": part["part_id"], "face_topology_design_version": project["current_version"],
                    "face_source_key": forged},
                "depends_on": ["block"],
            }}
        store = client.app.state.service.store
        original_snapshot = store.load_raw(project["id"])
        path, _ = saved_shape(client, project)
        original_step = path.read_bytes()
        rejected = client.post(f"{url}/tools", json={
            "tool": tool, "expected_version": project["current_version"], "arguments": arguments,
        })
        assert rejected.status_code == 422, rejected.text
        assert store.load_raw(project["id"]) == original_snapshot
        assert path.read_bytes() == original_step


def test_face_selected_on_rotated_instance_recovers_in_definition_coordinates(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_block(client)
        project = change(client, url, project, "create_part_instance", {
            "instance_id": "block-rotated", "definition_id": "block", "name": "旋转块副本",
            "pose": {"translation_mm": [100, 0, 0],
                     "rotation_xyzw": [0, math.sqrt(0.5), 0, math.sqrt(0.5)]},
        })
        part = next(item for item in project["geometry"]["parts"] if item["part_id"] == "block-rotated")
        face = next(reference for reference in part["topology_refs"]
                    if reference["kind"] == "face" and reference["normal"] == [1, 0, 0])
        assert face["point_mm"] == pytest.approx([120, 10, -10])
        assert face["source_status"] == "unique"
        source_key = face["source_keys"][0]
        datum_arguments = face_datum(project, part, face)
        datum_arguments["datum"]["pose"]["translation_mm"] = [10, 10, 20]
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "rotated-source-bindings", "changes": [
                {"tool": "create_datum", "arguments": datum_arguments},
                {"tool": "add_drawing_annotation", "arguments": {
                    "annotation": face_annotation(project, part, face)}},
            ],
        })
        project = add_face_hole(client, url, project)
        project = change(client, url, project, "update_feature_parameters", {
            "feature_id": "block", "parameters": {"length": 30},
        })
        datum = project["part_definitions"][0]["datums"][0]
        assert datum["status"] == "valid"
        assert datum["pose"]["translation_mm"] == pytest.approx([10, 10, 30])
        assert datum["topology_source"]["part_id"] == "block-rotated"
        assert datum["topology_source"]["source_key"] == source_key
        for part in project["geometry"]["parts"]:
            references = [reference for reference in part["topology_refs"]
                          if reference["kind"] == "face" and source_key in reference["source_keys"]]
            assert len(references) == 1 and references[0]["source_status"] == "unique"
        path = client.app.state.service.store.artifact_dir(project["id"], project["current_version"]) / "model.step"
        shape = cq.importers.importStep(str(path)).val()
        assert shape.isValid() and len(shape.Solids()) == 2
        assert shape.Volume() == pytest.approx(2 * (400 * 30 - math.pi * 4 * 4), rel=1e-7)
        cylinders = [face.BoundingBox() for face in shape.Faces() if face.geomType() == "CYLINDER"]
        assert len(cylinders) == 2
        cylinders.sort(key=lambda bounds: bounds.xmin)
        assert [cylinders[0].zmin, cylinders[0].zmax] == pytest.approx([26, 30], abs=1e-6)
        assert [cylinders[1].xmin, cylinders[1].xmax, cylinders[1].zmin, cylinders[1].zmax] == pytest.approx(
            [126, 130, -12, -8], abs=1e-6)
        annotation = project["drawing_annotations"][0]
        assert annotation["brep_part_id"] == "block-rotated"
        assert annotation["brep_design_version"] == project["current_version"]
        pages, statuses = _step_dimension_annotations(project, shape)
        assert len(pages) == 1 and "同版 STEP 唯一映射" in statuses["top-face-position"]
        assert pages[0]["reference"]["point_mm"] == pytest.approx([130, 10, -10])


def test_split_unused_datum_invalidates_mate_without_changing_saved_solution_or_instance_poses(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_block(client)
        part, face = block_face(project)
        project = change(client, url, project, "create_datum", face_datum(project, part, face))
        project = change(client, url, project, "create_part_instance", {
            "instance_id": "block-copy", "definition_id": "block", "name": "配合块副本",
            "pose": {"translation_mm": [50, 0, 0], "rotation_xyzw": [0, 0, 0, 1]},
        })
        project = change(client, url, project, "create_mate", {"mate": {
            "mate_id": "top-plane-mate", "name": "顶面重合", "kind": "coincident",
            "parent_instance_id": "block", "parent_datum_id": "tracked-plane",
            "child_instance_id": "block-copy", "child_datum_id": "tracked-plane",
        }})
        project = change(client, url, project, "solve_assembly_mates", {"locked_instance_ids": ["block"]})
        assert project["mate_solution"]["status"] == "underconstrained"
        source_version = project["current_version"]
        original_solution = project["mate_solution"].copy()
        original_poses = {instance["instance_id"]: instance["pose"] for instance in project["instances"]}
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "split-mate-source", "changes": splitting_slot_changes(),
        })
        datum = project["part_definitions"][0]["datums"][0]
        assert datum["status"] == "invalid" and "ambiguous" in datum["invalid_reason"]
        assert project["mates"][0]["status"] == "invalid"
        assert project["mate_solution"] is None
        diagnostics = " ".join(project["geometry"]["diagnostics"])
        assert "tracked-plane" in diagnostics and "top-plane-mate" in diagnostics
        assert {instance["instance_id"]: instance["pose"] for instance in project["instances"]} == original_poses
        project = change(client, url, project, "solve_assembly_mates", {"locked_instance_ids": ["block"]})
        assert project["mate_solution"]["status"] == "invalid"
        assert {instance["instance_id"]: instance["pose"] for instance in project["instances"]} == original_poses
        historical = client.get(f"{url}/versions/{source_version}").json()
        assert historical["mate_solution"] == original_solution
        assert historical["mates"][0]["status"] == "valid"
        assert historical["part_definitions"][0]["datums"][0]["status"] == "valid"
