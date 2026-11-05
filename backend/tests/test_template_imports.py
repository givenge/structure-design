import cadquery as cq
import pytest
from fastapi.testclient import TestClient

from app.cad import build_geometry
from app.drawing import _step_dimension_annotations
from app.main import create_app
from auth_helpers import login
from test_step_import import _assembly_file, _upload
from test_topology_references import change, face_annotation, face_datum


def test_imported_sheet_blank_source_survives_hole_flange_thickness_and_instance_pose(tmp_path):
    source = _assembly_file(tmp_path / "sheet-source.step")
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        response = _upload(client, source, "sheet-source.step")
        assert response.status_code == 200, response.text
        project = response.json()
        url = f"/api/v1/projects/{project['id']}"
        definition = next(item for item in project["part_definitions"] if item["source_has_geometry"])
        target = definition["definition_id"]
        instance = next(item for item in project["instances"] if item["definition_id"] == target)
        instance_id = instance["instance_id"]
        store = client.app.state.service.store
        source_record = project["step_imports"][0]
        source_path = store.artifact_dir(project["id"], 1) / source_record["file_name"]
        original_snapshot = store.load_raw(project["id"], 1)
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "tracked-imported-sheet", "changes": [
                {"tool": "update_part_manufacturing", "arguments": {
                    "definition_id": target, "material_id": "sheet_metal-spcc",
                }},
                {"tool": "create_feature", "arguments": {"feature": {
                    "feature_id": "blank", "name": "显式平板", "type": "sheet_blank",
                    "parameters": {"length": 100, "width": 60, "thickness": 2},
                    "depends_on": [], "target_definition_id": target,
                }}},
                {"tool": "create_feature", "arguments": {"feature": {
                    "feature_id": "flange", "name": "前侧法兰", "type": "flange",
                    "parameters": {"side": "front", "direction": "up", "position": 6, "length": 88,
                                   "height": 15, "inside_radius": 2, "corner_relief": 6},
                    "depends_on": ["blank"], "target_definition_id": target,
                }}},
                {"tool": "create_feature", "arguments": {"feature": {
                    "feature_id": "hole", "name": "平板切孔", "type": "sheet_cutout",
                    "parameters": {"shape": "hole", "x": 50, "y": 30, "length": 4, "width": 4,
                                   "corner_radius": 0, "min_edge_distance": 2},
                    "depends_on": ["blank"], "target_definition_id": target,
                }}},
            ],
        })
        part = next(item for item in project["geometry"]["parts"] if item["part_id"] == instance_id)
        top = next(item for item in part["topology_refs"] if item["kind"] == "face"
                   and item["normal"] == [0, 0, 1] and abs(item["point_mm"][2] - 2) < 1e-6)
        assert top["source_status"] == "unique"
        key = top["source_keys"][0]
        datum = face_datum(project, part, top)
        datum["definition_id"] = target
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "imported-sheet-consumers", "changes": [
                {"tool": "create_datum", "arguments": datum},
                {"tool": "add_drawing_annotation", "arguments": {"annotation": face_annotation(project, part, top)}},
            ],
        })
        old_version = project["current_version"]
        old_snapshot = store.load_raw(project["id"], old_version)
        old_step = store.artifact_dir(project["id"], old_version) / "model.step"
        old_step_bytes = old_step.read_bytes()
        for tool, arguments, local_z, world_z in [
            ("update_feature_parameters", {"feature_id": "blank", "parameters": {"thickness": 3}}, 3, 3),
            ("update_part_instance_pose", {"instance_id": instance_id,
                "pose": {"translation_mm": [8, 3, 7], "rotation_xyzw": [0, 0, 0, 1]}}, 3, 10),
        ]:
            project = change(client, url, project, tool, arguments)
            shape = cq.importers.importStep(str(store.artifact_dir(project["id"], project["current_version"]) / "model.step")).val()
            assert shape.isValid() and len(shape.Solids()) == 2
            assert shape.Volume() == pytest.approx(project["geometry"]["exact"]["volume_mm3"], rel=1e-7)
            saved_datum = next(item for item in project["part_definitions"] if item["definition_id"] == target)["datums"][0]
            assert saved_datum["status"] == "valid"
            assert saved_datum["pose"]["translation_mm"][2] == pytest.approx(local_z, abs=1e-6)
            assert saved_datum["topology_source"]["source_key"] == key
            assert saved_datum["topology_source"]["design_version"] == project["current_version"]
            annotation = project["drawing_annotations"][0]
            assert annotation["brep_source_key"] == key
            assert annotation["brep_design_version"] == project["current_version"]
            pages, statuses = _step_dimension_annotations(project, shape)
            assert len(pages) == 1 and "同版 STEP 唯一映射" in statuses["top-face-position"]
            assert pages[0]["reference"]["point_mm"][2] == pytest.approx(world_z, abs=1e-6)
        assert source_path.read_bytes() == source
        assert (store.artifact_dir(project["id"], project["current_version"]) / source_record["file_name"]).read_bytes() == source
        assert old_step.read_bytes() == old_step_bytes
        assert store.load_raw(project["id"], 1) == original_snapshot
        assert store.load_raw(project["id"], old_version) == old_snapshot
