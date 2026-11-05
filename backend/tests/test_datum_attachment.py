import json
import math

import cadquery as cq
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app import topology
from app.cad import _recover_datum, build_geometry
from app.dynamics import _multiply_quaternions
from app.domain import DatumSourcePlane, Project
from app.main import create_app
from app.service import DesignService
from app.store import DesignError
from auth_helpers import login
from test_sketch_features import blank_block, block_face
from test_topology_references import change, face_datum, saved_shape


TILTED = [math.sin(math.pi / 12) * math.cos(math.pi / 8),
          math.sin(math.pi / 12) * math.sin(math.pi / 8),
          math.cos(math.pi / 12) * math.sin(math.pi / 8),
          math.cos(math.pi / 12) * math.cos(math.pi / 8)]


@pytest.mark.parametrize(("normal", "offset"), [([0, 0, 0], 0), ([2, 0, 0], 0), ([0, 0, 1], float("inf"))])
def test_source_plane_rejects_nonunit_or_nonfinite_equations(normal, offset):
    with pytest.raises(ValidationError):
        DatumSourcePlane(normal=normal, offset_mm=offset)


def test_datum_preserves_offset_tilt_and_roll_on_rotated_nonzero_origin_part(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_block(client)
        profile = project["sketches"][0]
        profile["origin"] = [4, -3, 7]
        project = change(client, url, project, "update_sketch", {"sketch": profile})
        _, top = block_face(project)
        source_key = top["source_keys"][0]
        project = change(client, url, project, "update_part_instance_pose", {
            "instance_id": "block", "pose": {
                "translation_mm": [80, -20, 11], "rotation_xyzw": TILTED},
        })
        part = project["geometry"]["parts"][0]
        top = next(item for item in part["topology_refs"] if source_key in item["source_keys"])
        arguments = face_datum(project, part, top, TILTED)
        arguments["datum"]["pose"]["translation_mm"] = [11, 4, 32]
        arguments["datum"]["topology_source"]["source_plane"] = {"normal": [1, 0, 0], "offset_mm": -9999}
        project = change(client, url, project, "create_datum", arguments)
        datum = project["part_definitions"][0]["datums"][0]
        assert datum["topology_source"]["source_plane"]["normal"] == pytest.approx([0, 0, 1], abs=1e-6)
        assert datum["topology_source"]["source_plane"]["offset_mm"] == pytest.approx(27, abs=1e-5)
        arguments["datum"] = datum
        arguments["datum"]["topology_source"]["source_plane"] = {"normal": [0, 1, 0], "offset_mm": 1234}
        project = change(client, url, project, "update_datum", arguments)
        original_version = project["current_version"]
        original = json.loads(client.app.state.service.store.load_raw(project["id"], original_version))
        assert original["part_definitions"][0]["datums"][0]["topology_source"]["source_plane"]["offset_mm"] == pytest.approx(27, abs=1e-5)

        project = change(client, url, project, "update_feature_parameters", {
            "feature_id": "block", "parameters": {"length": 30},
        })
        datum = project["part_definitions"][0]["datums"][0]
        assert datum["pose"]["translation_mm"] == pytest.approx([11, 4, 42], abs=1e-5)
        assert datum["pose"]["rotation_xyzw"] == pytest.approx(TILTED, abs=1e-6)
        assert datum["topology_source"]["source_plane"]["normal"] == pytest.approx([0, 0, 1], abs=1e-8)
        assert datum["topology_source"]["source_plane"]["offset_mm"] == pytest.approx(37)

        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "off-center-hole", "changes": [
                {"tool": "create_sketch", "arguments": {"sketch": {
                    "sketch_id": "hole-profile", "name": "偏心孔", "plane": "XY", "origin": [6, -1, 37],
                    "entities": [{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": 1}],
                    "constraints": [{"constraint_id": "fixed-circle", "kind": "fixed", "entity_ids": ["circle"]}],
                }}},
                {"tool": "create_feature", "arguments": {"feature": {
                    "feature_id": "hole", "name": "改变来源面质心的孔", "type": "cut", "depends_on": ["block"],
                    "parameters": {"sketch_id": "hole-profile", "length": 2, "reverse": True},
                }}},
            ],
        })
        datum = project["part_definitions"][0]["datums"][0]
        assert datum["status"] == "valid"
        assert datum["pose"]["translation_mm"] == pytest.approx([11, 4, 42], abs=1e-5)
        assert datum["pose"]["rotation_xyzw"] == pytest.approx(TILTED, abs=1e-6)
        _, shape = saved_shape(client, project)
        assert shape.Volume() == pytest.approx(400 * 30 - 2 * math.pi, rel=1e-7)
        assert json.loads(client.app.state.service.store.load_raw(project["id"], original_version)) == original
        reloaded = client.get(url).json()
        assert reloaded["part_definitions"][0]["datums"][0] == datum
        forged_recovery = {"definition_id": "block", "datum_id": datum["datum_id"], "source_key": source_key,
                           "status": "unique", "pose": datum["pose"],
                           "source_plane": {"normal": [1, 0, 0], "offset_mm": 37}}
        with pytest.raises(DesignError) as rejected:
            DesignService._rebind_topology_datums(Project.model_validate(project), [forged_recovery])
        assert rejected.value.code == "invalid_geometry_protocol"


@pytest.mark.parametrize("legacy", [False, True])
def test_datum_uses_source_normal_and_plane_distance_when_face_rotates(legacy):
    shape = cq.Workplane("XY").box(20, 20, 20, centered=False).val()
    face = max(shape.Faces(), key=lambda item: item.Center().z)
    key = topology.source_key("test", "moving-plane")
    shape = topology.attach(shape, {face: ({key}, False)})
    shape = topology.rotated(shape, cq.Vector(), cq.Vector(0, 1, 0), 90)
    shape = topology.translated(shape, (5, 0, 0))
    datum = {"datum_id": "plane", "kind": "plane", "pose": {"translation_mm": [4, 5, 23], "rotation_xyzw": TILTED},
             "topology_source": {"source_key": key, "part_id": "part",
                "source_plane": None if legacy else {"normal": [0, 0, 1], "offset_mm": 20}}}
    sources = {"definitions": {"part": {}}, "instances": [{"instance_id": "part", "definition_id": "part"}]}
    recovered = _recover_datum(shape, "part", datum, {}, sources)
    assert recovered["status"] == "unique"
    assert recovered["source_plane"]["normal"] == pytest.approx([1, 0, 0], abs=1e-10)
    assert recovered["source_plane"]["offset_mm"] == pytest.approx(25)
    if legacy:
        assert "重新确认离面偏移和倾角" in recovered["reason"]
    else:
        assert recovered["reason"] is None
        assert recovered["pose"]["translation_mm"] == pytest.approx([28, 5, -4])
        expected_rotation = _multiply_quaternions([0, math.sqrt(0.5), 0, math.sqrt(0.5)], TILTED)
        assert recovered["pose"]["rotation_xyzw"] == pytest.approx(expected_rotation)
    repeated = _recover_datum(shape, "part", datum, {}, sources)
    assert repeated["pose"]["translation_mm"] == pytest.approx(recovered["pose"]["translation_mm"])
    assert repeated["pose"]["rotation_xyzw"] == pytest.approx(recovered["pose"]["rotation_xyzw"])
    assert repeated["reason"] == recovered["reason"]


def test_intermediate_plane_rotations_use_one_original_attachment():
    shape = cq.Workplane("XY").box(20, 20, 20, centered=False).val()
    face = max(shape.Faces(), key=lambda item: item.Center().z)
    key = topology.source_key("test", "intermediate-planes")
    shape = topology.attach(shape, {face: ({key}, False)})
    datum = {"datum_id": "plane", "kind": "plane", "pose": {"translation_mm": [4, 5, 23], "rotation_xyzw": TILTED},
             "topology_source": {"source_key": key, "part_id": "part",
                                 "source_plane": {"normal": [0, 0, 1], "offset_mm": 20}}}
    sources = {"definitions": {"part": {}}, "instances": [{"instance_id": "part", "definition_id": "part"}]}
    stages = [shape, topology.rotated(shape, cq.Vector(), cq.Vector(0, 1, 0), 90),
              topology.rotated(shape, cq.Vector(), cq.Vector(1, 0, 0), -90), shape]
    for stage in stages:
        recovered = _recover_datum(stage, "part", datum, {}, sources)
        assert recovered["status"] == "unique"
    assert recovered["source_plane"]["normal"] == pytest.approx([0, 0, 1])
    assert recovered["pose"]["translation_mm"] == pytest.approx([4, 5, 23])
    assert recovered["pose"]["rotation_xyzw"] == pytest.approx(TILTED)


def test_json_import_rebuilds_untrusted_source_plane_without_moving_datum_or_cut(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_block(client)
        part, top = block_face(project)
        arguments = face_datum(project, part, top, TILTED)
        arguments["datum"]["pose"]["translation_mm"] = [11, 8, 25]
        project = change(client, url, project, "create_datum", arguments)
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "imported-tilted-datum-cut", "changes": [
                {"tool": "create_sketch", "arguments": {"sketch": {
                    "sketch_id": "datum-hole", "name": "带偏移倾角的基准孔", "plane": "XY",
                    "datum_definition_id": "block", "datum_id": "tracked-plane",
                    "entities": [{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": 1}],
                    "constraints": [{"constraint_id": "fixed-circle", "kind": "fixed", "entity_ids": ["circle"]}],
                }}},
                {"tool": "create_feature", "arguments": {"feature": {
                    "feature_id": "datum-cut", "name": "基准面切孔", "type": "cut", "depends_on": ["block"],
                    "parameters": {"sketch_id": "datum-hole", "length": 10, "reverse": True},
                }}},
            ],
        })
        original_pose = project["part_definitions"][0]["datums"][0]["pose"]
        original_path, original_shape = saved_shape(client, project)
        original_step = original_path.read_bytes()
        original_snapshot = client.app.state.service.store.load_raw(project["id"])
        exported = client.get(f"{url}/export/json?version={project['current_version']}")
        assert exported.status_code == 200, exported.text
        document = exported.json()
        source = document["project"]["part_definitions"][0]["datums"][0]["topology_source"]
        source["source_plane"] = {"normal": [1, 0, 0], "offset_mm": -9999}
        response = client.post("/api/v1/projects/imports/json", json=document)
        assert response.status_code == 200, response.text
        imported = response.json()
        assert imported["id"] != project["id"] and imported["current_version"] == 1
        datum = imported["part_definitions"][0]["datums"][0]
        assert datum["status"] == "valid"
        assert datum["pose"]["translation_mm"] == pytest.approx(original_pose["translation_mm"])
        assert datum["pose"]["rotation_xyzw"] == pytest.approx(original_pose["rotation_xyzw"])
        assert datum["topology_source"]["source_plane"]["normal"] == pytest.approx([0, 0, 1])
        assert datum["topology_source"]["source_plane"]["offset_mm"] == pytest.approx(20)
        assert "_source_plane_recovery_base" not in datum and "_initialize_datum_sources" not in imported
        _, imported_shape = saved_shape(client, imported)
        assert imported_shape.Volume() == pytest.approx(original_shape.Volume(), rel=1e-7)
        assert imported_shape.cut(original_shape).Volume() == pytest.approx(0, abs=1e-6)
        assert original_shape.cut(imported_shape).Volume() == pytest.approx(0, abs=1e-6)
        assert original_path.read_bytes() == original_step
        assert client.app.state.service.store.load_raw(project["id"]) == original_snapshot

        imported = change(client, f"/api/v1/projects/{imported['id']}", imported, "update_feature_parameters", {
            "feature_id": "block", "parameters": {"length": 30},
        })
        datum = imported["part_definitions"][0]["datums"][0]
        assert datum["pose"]["translation_mm"] == pytest.approx([11, 8, 35])
        assert datum["pose"]["rotation_xyzw"] == pytest.approx(TILTED)
        assert datum["topology_source"]["source_plane"]["offset_mm"] == pytest.approx(30)


def test_imported_nested_instance_captures_definition_plane_and_preserves_pose(tmp_path):
    child = cq.Assembly(name="Group")
    child.add(cq.Workplane("XY").box(10, 16, 20, centered=False), name="Block",
              loc=cq.Location(cq.Vector(5, -2, 3), cq.Vector(1, 0, 0), 26))
    assembly = cq.Assembly(name="Root")
    assembly.add(child, name="Group", loc=cq.Location(cq.Vector(40, 25, -10), cq.Vector(0, 0, 1), 31))
    path = tmp_path / "nested.step"
    assembly.export(str(path), exportType="STEP", unit="MM")
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        uploaded = client.post("/api/v1/projects/imports/step", params={"filename": "nested.step", "unit": "MM"},
                               content=path.read_bytes(), headers={"Content-Type": "application/step"})
        assert uploaded.status_code == 200, uploaded.text
        project = uploaded.json()
        url = f"/api/v1/projects/{project['id']}"
        definition = next(item for item in project["part_definitions"] if item["name"] == "Block")
        instance = next(item for item in project["instances"] if item["definition_id"] == definition["definition_id"])
        assert instance["parent_instance_id"] is not None
        part = next(item for item in project["geometry"]["parts"] if item["part_id"] == instance["instance_id"])
        a, b = math.radians(31), math.radians(26)
        expected_normal = [math.sin(a) * math.sin(b), -math.cos(a) * math.sin(b), math.cos(b)]
        top = next(item for item in part["topology_refs"] if item["kind"] == "face"
                   and math.dist(item["normal"], expected_normal) < 1e-6)
        arguments = face_datum(project, part, top, TILTED)
        arguments["definition_id"] = definition["definition_id"]
        arguments["datum"]["pose"]["translation_mm"] = [4, 6, 23]
        project = change(client, url, project, "create_datum", arguments)
        definition = next(item for item in project["part_definitions"] if item["name"] == "Block")
        plane = definition["datums"][0]["topology_source"]["source_plane"]
        assert plane["normal"] == pytest.approx([0, 0, 1], abs=1e-6)
        assert plane["offset_mm"] == pytest.approx(20, abs=1e-5)
        project = change(client, url, project, "update_part_instance_pose", {
            "instance_id": instance["instance_id"], "pose": {
                "translation_mm": [12, -8, 9], "rotation_xyzw": [0, math.sin(math.pi / 9), 0, math.cos(math.pi / 9)]},
        })
        definition = next(item for item in project["part_definitions"] if item["name"] == "Block")
        datum = definition["datums"][0]
        assert datum["status"] == "valid"
        assert datum["pose"]["translation_mm"] == pytest.approx([4, 6, 23], abs=1e-5)
        assert datum["pose"]["rotation_xyzw"] == pytest.approx(TILTED, abs=1e-6)
        assert datum["topology_source"]["source_plane"]["offset_mm"] == pytest.approx(20)
        _, shape = saved_shape(client, project)
        assert shape.Volume() == pytest.approx(3200, rel=1e-7)
