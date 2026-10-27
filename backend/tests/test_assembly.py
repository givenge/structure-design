import math

import cadquery as cq
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.cad import build_geometry
from app.domain import Joint, PartDefinition, PartInstance, Project, default_project, joint_topology
from app.main import create_app
from auth_helpers import login


def tool(client, url, name, version, arguments):
    return client.post(f"{url}/tools", json={
        "tool": name, "expected_version": version, "arguments": arguments,
    })


def test_instances_use_local_pose_and_rebuild_versioned_assembly(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
        url = f"/api/v1/projects/{project['id']}"
        assert {item["definition_id"] for item in project["part_definitions"]} == {"shell", "lid", "pcb", "battery"}
        assert {item["instance_id"] for item in project["instances"]} == {"shell", "lid", "pcb", "battery"}

        assembly = tool(client, url, "list_assembly", 1, {})
        assert assembly.status_code == 200
        assert len(assembly.json()["result"]["instances"]) == 4

        response = tool(client, url, "create_part_instance", 1, {
            "instance_id": "pcb-copy", "definition_id": "pcb", "name": "PCB 副本",
            "pose": {"translation_mm": [120, 0, 0], "rotation_xyzw": [0, 0, 0, 1]},
        })
        assert response.status_code == 200, response.text
        project = response.json()["project"]
        assert project["current_version"] == project["geometry"]["design_version"] == 2
        parts = {part["part_id"]: part for part in project["geometry"]["parts"]}
        assert parts["pcb-copy"]["bbox"]["min"][0] == pytest.approx(138)
        clearance = next(pair for pair in project["geometry"]["clearances"] if set(pair["part_ids"]) == {"pcb", "pcb-copy"})
        assert clearance["distance_mm"] == pytest.approx(38)

        store = client.app.state.service.store
        step_path = store.artifact_dir(project["id"], 2) / "model.step"
        step = cq.importers.importStep(str(step_path)).val()
        assert step.isValid() and len(step.Solids()) == 2
        assert step.Volume() == pytest.approx(project["geometry"]["exact"]["volume_mm3"])

        half_turn = math.sqrt(0.5)
        response = tool(client, url, "update_part_instance_pose", 2, {
            "instance_id": "pcb-copy",
            "pose": {"translation_mm": [160.125, 0, 0], "rotation_xyzw": [0, 0, half_turn, half_turn]},
        })
        assert response.status_code == 200, response.text
        project = response.json()["project"]
        rotated = next(part for part in project["geometry"]["parts"] if part["part_id"] == "pcb-copy")
        assert rotated["bbox"]["min"] == pytest.approx([128.125, 18, 7])
        assert rotated["bbox"]["max"] == pytest.approx([178.125, 100, 17])

        response = tool(client, url, "delete_part_instance", 3, {"instance_id": "pcb-copy", "confirm": True})
        assert response.status_code == 200, response.text
        project = response.json()["project"]
        assert project["current_version"] == 4
        assert {item["instance_id"] for item in project["instances"]} == {"shell", "lid", "pcb", "battery"}
        assert {part["part_id"] for part in project["geometry"]["parts"]} == {"shell", "lid", "pcb", "battery"}


def test_static_checks_report_overlapping_repeated_instances(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
        url = f"/api/v1/projects/{project['id']}"
        response = tool(client, url, "create_part_instance", 1, {
            "instance_id": "pcb-copy", "definition_id": "pcb", "name": "重叠 PCB",
        })
        assert response.status_code == 200, response.text
        project = response.json()["project"]
        pair = next(item for item in project["geometry"]["interferences"] if set(item["part_ids"]) == {"pcb", "pcb-copy"})
        assert pair["volume_mm3"] == pytest.approx(82 * 50 * 10)
        check = next(item for item in project["checks"] if item["rule_id"] == "geometry.exact_interference" and "pcb-copy" in item["message"])
        assert check["status"] == "fail"
        assert project["geometry"]["status"] == "success"

        response = tool(client, url, "create_part_instance", 2, {
            "instance_id": "lid-copy", "definition_id": "lid", "name": "重叠盖板",
        })
        assert response.status_code == 200, response.text
        project = response.json()["project"]
        manufactured_pair = next(item for item in project["geometry"]["interferences"]
                                 if set(item["part_ids"]) == {"lid", "lid-copy"})
        assert manufactured_pair["volume_mm3"] > 0
        assert project["geometry"]["exact"]["solid_count"] == 3
        step_path = client.app.state.service.store.artifact_dir(project["id"], 3) / "model.step"
        assert len(cq.importers.importStep(str(step_path)).val().Solids()) == 3


def test_batch_can_create_and_place_an_instance_in_one_design_revision(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
        url = f"/api/v1/projects/{project['id']}"
        response = tool(client, url, "apply_design_changes", 1, {
            "idempotency_key": "assembly-copy-1",
            "changes": [
                {"tool": "create_part_instance", "arguments": {
                    "instance_id": "pcb-copy", "definition_id": "pcb", "name": "PCB 副本",
                }},
                {"tool": "update_part_instance_pose", "arguments": {
                    "instance_id": "pcb-copy",
                    "pose": {"translation_mm": [120, 0, 0], "rotation_xyzw": [0, 0, 0, 1]},
                }},
            ],
        })
        assert response.status_code == 200, response.text
        result = response.json()["result"]
        project = response.json()["project"]
        assert result == {"changed_feature_ids": [], "version": 2, "replayed": False}
        assert project["current_version"] == project["geometry"]["design_version"] == 2
        part = next(part for part in project["geometry"]["parts"] if part["part_id"] == "pcb-copy")
        assert part["bbox"]["min"][0] == pytest.approx(138)


def test_instance_operations_reject_invalid_references_and_removing_only_shell(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
        url = f"/api/v1/projects/{project['id']}"

        missing = tool(client, url, "create_part_instance", 1, {
            "instance_id": "missing", "definition_id": "unknown", "name": "不存在",
        })
        assert missing.status_code == 404
        assert missing.json()["detail"]["code"] == "part_definition_not_found"

        duplicate = tool(client, url, "create_part_instance", 1, {
            "instance_id": "pcb", "definition_id": "pcb", "name": "重复标识",
        })
        assert duplicate.status_code == 409
        assert duplicate.json()["detail"]["code"] == "part_instance_exists"

        bad_pose = tool(client, url, "create_part_instance", 1, {
            "instance_id": "bad-pose", "definition_id": "pcb", "name": "坏位姿",
            "pose": {"translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 2]},
        })
        assert bad_pose.status_code == 422
        far_pose = tool(client, url, "create_part_instance", 1, {
            "instance_id": "far-pose", "definition_id": "pcb", "name": "超远位姿",
            "pose": {"translation_mm": [1_000_001, 0, 0], "rotation_xyzw": [0, 0, 0, 1]},
        })
        assert far_pose.status_code == 422

        unconfirmed = tool(client, url, "delete_part_instance", 1, {"instance_id": "battery", "confirm": False})
        assert unconfirmed.status_code == 422
        shell = tool(client, url, "delete_part_instance", 1, {"instance_id": "shell", "confirm": True})
        assert shell.status_code == 409
        assert shell.json()["detail"]["code"] == "required_shell_instance"
        assert client.get(url).json()["current_version"] == 1


def test_assembly_caps_exact_pair_checks_at_128_instances():
    project = default_project()
    project.part_definitions = [PartDefinition(definition_id="pcb", name="PCB", kind="reference",
                                               source_part_id="pcb", source_feature_ids=["pcb"])]
    project.instances = [PartInstance(instance_id=f"copy-{index}", definition_id="pcb", name="PCB")
                         for index in range(129)]
    with pytest.raises(ValidationError):
        Project.model_validate(project.model_dump())


def test_joint_datums_limits_topology_and_explicit_invalidation(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
        url = f"/api/v1/projects/{project['id']}"
        copied = tool(client, url, "create_part_instance", 1, {
            "instance_id": "lid-copy", "definition_id": "lid", "name": "第二块盖板",
        })
        assert copied.status_code == 200, copied.text
        datums = [
            ("shell", "shell-frame", "frame"), ("lid", "lid-frame", "frame"),
            ("shell", "shell-axis", "axis"), ("lid", "lid-axis", "axis"),
        ]
        batch = tool(client, url, "apply_design_changes", 2, {
            "idempotency_key": "joint-datums-1",
            "changes": [{"tool": "create_datum", "arguments": {
                "definition_id": definition_id,
                "datum": {"datum_id": datum_id, "name": datum_id, "kind": kind},
            }} for definition_id, datum_id, kind in datums],
        })
        assert batch.status_code == 200, batch.text
        project = batch.json()["project"]
        assert project["current_version"] == project["geometry"]["design_version"] == 3

        joint_data = {
            "joint_id": "lid-hinge", "name": "盖板转轴", "kind": "revolute",
            "parent_instance_id": "shell", "child_instance_id": "lid-copy",
            "parent_datum_id": "shell-axis", "child_datum_id": "lid-axis",
            "limits": {"lower": -90, "upper": 90}, "drive": {"mode": "position", "value": 30},
        }
        created = tool(client, url, "create_joint", 3, {"joint": joint_data})
        assert created.status_code == 200, created.text
        project = created.json()["project"]
        assert project["current_version"] == project["geometry"]["design_version"] == 4
        assembly = tool(client, url, "list_assembly", 4, {}).json()["result"]
        assert assembly["joint_topology"]["components"] == [{
            "instance_ids": ["lid-copy", "shell"], "joint_ids": ["lid-hinge"], "topology": "open",
        }]

        deleted = tool(client, url, "delete_datum", 4, {
            "definition_id": "shell", "datum_id": "shell-axis", "confirm": True,
        })
        assert deleted.status_code == 200, deleted.text
        project = deleted.json()["project"]
        invalid_joint = project["joints"][0]
        assert invalid_joint["status"] == "invalid"
        assert "基准已删除" in invalid_joint["invalid_reason"]
        assert project["geometry"]["design_version"] == project["current_version"] == 5

        restored_datum = tool(client, url, "create_datum", 5, {
            "definition_id": "shell", "datum": {"datum_id": "shell-axis-2", "name": "新转轴", "kind": "axis"},
        })
        assert restored_datum.status_code == 200, restored_datum.text
        joint_data.update(parent_datum_id="shell-axis-2", status="valid", invalid_reason=None)
        repaired = tool(client, url, "update_joint", 6, {"joint": joint_data})
        assert repaired.status_code == 200, repaired.text
        assert repaired.json()["project"]["joints"][0]["status"] == "valid"

        bad_drive = {**joint_data, "joint_id": "bad-drive", "drive": {"mode": "force", "value": 10}}
        rejected = tool(client, url, "create_joint", 7, {"joint": bad_drive})
        assert rejected.status_code == 422
        assert client.get(url).json()["current_version"] == 7
        removed = tool(client, url, "delete_part_instance", 7, {"instance_id": "lid-copy", "confirm": True})
        assert removed.status_code == 200, removed.text
        assert removed.json()["project"]["joints"][0]["status"] == "invalid"
        assert "实例已删除" in removed.json()["project"]["joints"][0]["invalid_reason"]


def test_joint_topology_marks_a_cycle_as_closed():
    instances = [PartInstance(instance_id=key, definition_id="part", name=key) for key in ("a", "b", "c")]
    edges = [("ab", "a", "b"), ("bc", "b", "c"), ("ca", "c", "a")]
    joints = [Joint(joint_id=joint_id, name=joint_id, kind="fixed", parent_instance_id=parent,
                    child_instance_id=child, parent_datum_id="frame", child_datum_id="frame")
              for joint_id, parent, child in edges]
    result = joint_topology(instances, joints)
    assert result["components"] == [{"instance_ids": ["a", "b", "c"],
                                     "joint_ids": ["ab", "bc", "ca"], "topology": "closed"}]
