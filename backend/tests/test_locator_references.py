from hashlib import sha256
import shutil
import subprocess

import cadquery as cq
import pytest
from fastapi.testclient import TestClient

from app.cad import build_geometry
from app.drawing import _step_dimension_annotations
from app.main import create_app
from auth_helpers import login
from test_json_topology_origin import exported_document
from test_lid_references import lid_project, lid_step
from test_locator_topology import assert_hole, bottom_edge_key, feature, hole_key, locator_project, reference
from test_template_references import definition_id
from test_topology_references import change, face_annotation, face_datum


def locator_root(client):
    project, url = lid_project(client)
    changes = [{"tool": "update_feature_parameters", "arguments": {
        "feature_id": "shell", "parameters": {"draft_angle": 0},
    }}]
    changes.extend({"tool": "create_feature", "arguments": {"feature": {
        field: item[field] for field in ("feature_id", "name", "type", "depends_on", "parameters")
    }}} for item in locator_project()["features"] if item["type"] == "locator")
    return change(client, url, project, "apply_design_changes", {
        "idempotency_key": "locator-root", "changes": changes,
    }), url


def shell_part(project):
    return next(item for item in project["geometry"]["parts"] if item["part_id"] == "shell")


def bind_hole(client, url, project):
    part = shell_part(project)
    wall = reference(part, hole_key(project))
    floor = reference(part, hole_key(project, role="Bottom"))
    edge = reference(part, bottom_edge_key(project), "edge")
    datum = face_datum(project, part, floor)
    datum["definition_id"] = definition_id(project, part)
    annotations = [
        {**face_annotation(project, part, wall), "annotation_id": "locator-wall-position",
         "source_reference": "定位孔壁位置公差"},
        {**face_annotation(project, part, edge), "annotation_id": "locator-bottom-edge-position",
         "source_reference": "定位孔底圆边位置公差"},
    ]
    project = change(client, url, project, "apply_design_changes", {
        "idempotency_key": "locator-consumers", "changes": [
            {"tool": "create_datum", "arguments": datum},
            *[{"tool": "add_drawing_annotation", "arguments": {"annotation": annotation}}
              for annotation in annotations],
        ],
    })
    return project


def assert_consumers(client, project):
    part = shell_part(project)
    path, shape = lid_step(client, project)
    shell = min(shape.Solids(), key=lambda solid: solid.Center().z)
    assert_hole(project, part, shell)
    datum = next(item for definition in project["part_definitions"] for item in definition["datums"]
                 if item["datum_id"] == "tracked-plane")
    floor = reference(part, hole_key(project, role="Bottom"))
    assert datum["status"] == "valid", datum["invalid_reason"]
    assert datum["pose"]["translation_mm"][2] == pytest.approx(floor["point_mm"][2], abs=1e-6)
    assert datum["topology_source"]["source_key"] == hole_key(project, role="Bottom")
    assert datum["topology_source"]["design_version"] == project["current_version"]
    pages, statuses = _step_dimension_annotations(project, shape)
    assert len(pages) == 2
    expected = {"locator-wall-position": reference(part, hole_key(project)),
                "locator-bottom-edge-position": reference(part, bottom_edge_key(project), "edge")}
    for annotation in project["drawing_annotations"]:
        target = expected[annotation["annotation_id"]]
        assert annotation["brep_source_key"] in target["source_keys"]
        assert annotation["brep_design_version"] == project["current_version"]
        assert annotation["brep_reference_id"] == target["reference_id"]
        assert "同版 STEP 唯一映射" in statuses[annotation["annotation_id"]]
        assert any(page["reference"] == target for page in pages)
        if target["kind"] == "edge":
            vertex = cq.Vertex.makeVertex(*target["point_mm"])
            assert min(edge.distance(vertex) for edge in shell.Edges() if edge.geomType() == "CIRCLE") < 1e-6
    return path, shape


def test_locator_hole_datum_drawing_follow_dimensions_json_and_real_pdf_preserve_history(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = locator_root(client)
        project = bind_hole(client, url, project)
        path, _ = assert_consumers(client, project)
        original_step = path.read_bytes()
        version = project["current_version"]
        store = client.app.state.service.store
        snapshot = store.load_raw(project["id"], version)
        datum_xy = next(item["pose"]["translation_mm"][:2] for definition in project["part_definitions"]
                        for item in definition["datums"] if item["datum_id"] == "tracked-plane")
        project = change(client, url, project, "update_feature_parameters", {
            "feature_id": "locator-front", "parameters": {
                "position": 55, "pin_diameter": 1.1, "clearance": 0.3, "pin_length": 4,
            },
        })
        assert_consumers(client, project)
        project = change(client, url, project, "update_feature_parameters", {
            "feature_id": "lid", "parameters": {"gap": 0.4},
        })
        assert_consumers(client, project)
        project = change(client, url, project, "update_feature_parameters", {
            "feature_id": "shell", "parameters": {
                "length": 160, "width": 110, "height": 45, "wall_thickness": 2.4, "draft_angle": 1,
            },
        })
        assert_consumers(client, project)
        datum = next(item for definition in project["part_definitions"] for item in definition["datums"]
                     if item["datum_id"] == "tracked-plane")
        assert datum["pose"]["translation_mm"][:2] == pytest.approx(datum_xy)
        response = client.post("/api/v1/projects/imports/json", json=exported_document(client, project))
        assert response.status_code == 200, response.text
        imported = response.json()
        assert_consumers(client, imported)
        imported = change(client, f"/api/v1/projects/{imported['id']}", imported, "update_feature_parameters", {
            "feature_id": "locator-front", "parameters": {"position": 57, "pin_length": 4.5},
        })
        assert_consumers(client, imported)
        response = client.get(f"/api/v1/projects/{imported['id']}/export/pdf?version={imported['current_version']}")
        assert response.status_code == 200 and response.content.startswith(b"%PDF-"), response.text
        pdf_path = tmp_path / "locator-hole-following.pdf"
        pdf_path.write_bytes(response.content)
        pdftotext = shutil.which("pdftotext")
        if pdftotext:
            pdf_text = subprocess.run([pdftotext, "-layout", str(pdf_path), "-"],
                                      check=True, capture_output=True, text=True, timeout=30).stdout
            assert "目标参考坐标" in pdf_text
            for annotation in imported["drawing_annotations"]:
                target = next(item for item in shell_part(imported)["topology_refs"]
                              if item["reference_id"] == annotation["brep_reference_id"])
                assert annotation["brep_reference_id"] in pdf_text
                assert annotation["source_reference"] in pdf_text
                assert all(f"{axis} {value:.3f}" in pdf_text for axis, value in zip("XYZ", target["point_mm"]))
        assert path.read_bytes() == original_step
        assert store.load_raw(project["id"], version) == snapshot
        historical = client.get(f"{url}/versions/{version}").json()
        assert_consumers(client, historical)


def test_locator_curved_wall_rejects_plane_datum_and_illegal_fits_roll_back_atomically(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = locator_root(client)
        part = shell_part(project)
        wall = reference(part, hole_key(project))
        datum = face_datum(project, part, wall)
        datum["definition_id"] = definition_id(project, part)
        store = client.app.state.service.store
        snapshot, versions = store.load_raw(project["id"]), store.versions(project["id"])
        files = {item: sha256(item.read_bytes()).hexdigest() for item in store.artifacts.rglob("*") if item.is_file()}
        response = client.post(f"{url}/tools", json={
            "tool": "create_datum", "expected_version": project["current_version"], "arguments": datum,
        })
        assert response.status_code == 422 and response.json()["detail"]["code"] == "invalid_datum_reference", response.text
        for fid, parameters, message in [
            ("locator-front", {"pin_diameter": 2}, "locator_hole_too_wide"),
            ("locator-front", {"position": 0}, "locator_position"),
            ("locator-front", {"pin_length": 0.2}, "locator_length"),
            ("locator-back", {"side": "front", "position": 50}, "locator_holes_overlap"),
        ]:
            response = client.post(f"{url}/tools", json={
                "tool": "update_feature_parameters", "expected_version": project["current_version"],
                "arguments": {"feature_id": fid, "parameters": parameters},
            })
            assert response.status_code == 422 and response.json()["detail"]["code"] == "geometry_failure", response.text
            assert message in response.text
            assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
            assert {item: sha256(item.read_bytes()).hexdigest() for item in store.artifacts.rglob("*") if item.is_file()} == files


@pytest.mark.parametrize("recreate", [False, True])
def test_locator_author_removal_or_recreation_keeps_old_drawing_and_invalidates_datum(tmp_path, recreate):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = locator_root(client)
        project = bind_hole(client, url, project)
        path, original = assert_consumers(client, project)
        original_bytes = path.read_bytes()
        version = project["current_version"]
        annotations = project["drawing_annotations"]
        store = client.app.state.service.store
        snapshot = store.load_raw(project["id"])
        old_key, other_key = hole_key(project), hole_key(project, "locator-back")
        other = reference(shell_part(project), other_key)
        changes = [{"tool": "delete_feature", "arguments": {"feature_id": "locator-front", "confirm": True}}]
        if recreate:
            locator = feature(project, "locator-front")
            changes.append({"tool": "create_feature", "arguments": {"feature": {
                field: locator[field] for field in ("feature_id", "name", "type", "parameters", "depends_on")
            }}})
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "replace-locator-author", "changes": changes,
        })
        _, shape = lid_step(client, project)
        assert not any(old_key in item["source_keys"] for item in shell_part(project)["topology_refs"])
        assert reference(shell_part(project), other_key)["fingerprint"] == other["fingerprint"]
        datum = next(item for definition in project["part_definitions"] for item in definition["datums"]
                     if item["datum_id"] == "tracked-plane")
        assert datum["status"] == "invalid"
        assert project["drawing_annotations"] == annotations
        assert "missing" in " ".join(project["geometry"]["diagnostics"])
        pages, statuses = _step_dimension_annotations(project, shape)
        assert pages == [] and all(f"旧修订 v{version}" in status for status in statuses.values())
        if recreate:
            assert shape.Volume() == pytest.approx(original.Volume(), rel=1e-7)
            assert_hole(project, shell_part(project), min(shape.Solids(), key=lambda solid: solid.Center().z))
        assert path.read_bytes() == original_bytes
        assert store.load_raw(project["id"], version) == snapshot
