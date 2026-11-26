"""Public typed Ellipse Section: HTTP preview, commit, reload and native recompute."""

import asyncio
import copy
import json
import math
from pathlib import Path
import subprocess
import sys

import cadquery as cq
import pytest
from fastapi.testclient import TestClient

from app import cad, topology
from app.sketch_projection import _live_context, resolve_drawing_projections
from app.sketch_section import resolve_ellipse_section, section_component_key
from app.sketch_solver import solve_sketch
from test_sketch_circular_projection_sources import assert_material as export_material, reference_material
from test_sketch_section_sources import add_plane, root, save_target, thin_section
from test_topology_references import change
from auth_helpers import login

RADIUS = 8
HEIGHT = 16
TILT = 20


@pytest.fixture
def api(tmp_path, monkeypatch):
    from test_sketch_section_sources import api as section_api
    generator = section_api.__wrapped__(tmp_path, monkeypatch)
    env = next(generator)
    try:
        yield env
    finally:
        next(generator, None)


def reload_project(env):
    from app.main import create_app
    with TestClient(create_app(env["path"] / "data", build=cad.build_geometry)) as client:
        login(client)
        response = client.get(env["url"])
        assert response.status_code == 200, response.text
        return response.json()


def cylinder_face(project):
    rows = [row for part in project["geometry"]["parts"] for row in part["topology_refs"]
            if row["kind"] == "face" and row["geometry_type"] == "CYLINDER"
            and row["source_status"] == "unique" and len(row["source_keys"]) == 1]
    assert len(rows) == 1
    face = rows[0]
    assert len(project["instances"]) == 1 and len(project["geometry"]["parts"]) == 1
    return {**face, "part_id": project["instances"][0]["instance_id"]}


def section_request(project, face, **changes):
    return {"definition_id": "block", "source_feature_id": "block", "part_id": face["part_id"],
            "reference_id": face["reference_id"], "fingerprint": face["fingerprint"],
            "design_version": project["current_version"], "entity_id": "section-ellipse",
            "constraint_id": "ellipse-operation", "curve_type": "ellipse", **changes}


def preview(client, url, project, draft, section):
    response = client.post(f"{url}/tools", json={"tool": "preview_sketch", "expected_version": project["current_version"],
                                                "arguments": {"sketch": draft, "section": section}})
    assert response.status_code == 200, response.text
    return response.json()


def native_recompute(project, sketch):
    payload = {"project": project, "sketch": sketch, "source_version": project["current_version"]}
    process = subprocess.run([sys.executable, "-m", "app.sketch_solver"],
                             input=json.dumps(payload, allow_nan=False), text=True, capture_output=True,
                             cwd=Path(__file__).resolve().parents[1], timeout=60)
    assert process.returncode == 0, process.stderr
    return json.loads(process.stdout)


@pytest.fixture
def oblique(api):
    project, _ = root(api, radius=RADIUS, height=HEIGHT)
    project, _, _ = add_plane(api, project, origin=(0, 0, HEIGHT / 2),
                              quaternion=(math.sin(math.radians(TILT) / 2), 0, 0, math.cos(math.radians(TILT) / 2)))
    project, target = save_target(api, project)
    face = cylinder_face(project)
    return project, target, face


def test_typed_ellipse_section_public_preview_commits_and_reloads_in_a_fresh_worker(oblique, api):
    project, target, face = oblique
    client, url = api["client"], api["url"]
    draft = {**target, "entities": [], "constraints": []}
    request = section_request(project, face)
    body = preview(client, url, project, draft, request)
    assert body["project"]["current_version"] == project["current_version"]
    assert body["project"]["sketches"] == project["sketches"]
    result = body["result"]
    assert result["report"]["status"] == "fully_constrained" and result["report"]["degrees_of_freedom"] == 0
    assert result["entities"] == result["sketch"]["entities"]
    entity = result["entities"][0]
    assert entity == {"entity_id": "section-ellipse", "type": "ellipse", "center": [0, 0],
                      "major_radius": pytest.approx(RADIUS / math.cos(math.radians(TILT)), abs=1e-9),
                      "minor_radius": pytest.approx(RADIUS, abs=1e-9), "rotation_degrees": pytest.approx(90, abs=1e-9),
                      "construction": True}
    sketch = result["sketch"]
    relation = sketch["constraints"][0]
    source = relation["section_source"]
    assert relation["kind"] == "model_section" and relation["entity_ids"] == [request["entity_id"]]
    assert source["curve_type"] == "ellipse" and source["endpoint_source_keys"] == []
    assert source["source_face_key"] == face["source_keys"][0]
    assert source["component_source_key"] == section_component_key(sketch, source, relation["constraint_id"], curve_type="ellipse")
    assert source["component_source_key"] != source["source_face_key"]
    assert source["component_source_key"] != section_component_key(sketch, source, relation["constraint_id"])

    saved = change(client, url, project, "update_sketch", {"sketch": sketch})
    assert saved["current_version"] == project["current_version"] + 1
    assert saved["geometry"]["design_version"] == saved["current_version"]
    stored = next(item for item in saved["sketches"] if item["sketch_id"] == target["sketch_id"])
    assert {key: value for key, value in stored.items() if key != "modified_at"} == {
        key: value for key, value in sketch.items() if key != "modified_at"}
    assert stored["modified_at"] > sketch["modified_at"]
    report = next(item for item in saved["geometry"]["sketch_reports"] if item["sketch_id"] == target["sketch_id"])
    assert report["status"] == "fully_constrained" and report["plane_frame"] == result["report"]["plane_frame"]

    reopened = reload_project(api)
    assert reopened == saved
    reopened_sketch = next(item for item in reopened["sketches"] if item["sketch_id"] == target["sketch_id"])
    assert reopened_sketch == stored
    assert reopened_sketch["constraints"][0]["section_source"] == source
    recomputed = native_recompute(reopened, reopened_sketch)
    assert "error" not in recomputed, recomputed
    assert recomputed["sketch"] == reopened_sketch and recomputed["entities"] == [entity]
    assert recomputed["sketch"]["constraints"][0]["section_source"] == source
    assert solve_sketch(recomputed["sketch"])["status"] == "invalid_geometry"
    assert solve_sketch(recomputed["sketch"], resolved_projection_ids={relation["constraint_id"]})["degrees_of_freedom"] == 0


def test_typed_ellipse_section_entity_follows_datum_change_without_new_source(oblique, api):
    project, target, face = oblique
    client, url = api["client"], api["url"]
    draft = {**target, "entities": [], "constraints": []}
    request = section_request(project, face)
    result = preview(client, url, project, draft, request)["result"]
    saved = change(client, url, project, "update_sketch", {"sketch": result["sketch"]})
    saved_sketch = next(item for item in saved["sketches"] if item["sketch_id"] == target["sketch_id"])
    source = saved_sketch["constraints"][0]["section_source"]
    definition = next(item for item in saved["part_definitions"] if item["definition_id"] == "block")
    datum = definition["datums"][0]
    tilted = math.radians(35)
    datum["pose"]["rotation_xyzw"] = [math.sin(tilted / 2), 0, 0, math.cos(tilted / 2)]
    moved = change(client, url, saved, "update_datum", {"definition_id": "block", "datum": datum})
    assert moved["current_version"] == saved["current_version"] + 1
    assert moved["geometry"]["design_version"] == moved["current_version"]
    assert moved["geometry"]["exact"]["valid"] and moved["geometry"]["exact"]["solid_count"] == 1
    stable = next(item for item in moved["sketches"] if item["sketch_id"] == target["sketch_id"])
    assert stable["constraints"][0]["section_source"] == source
    assert stable["entities"] != saved_sketch["entities"]
    assert stable["entities"][0]["major_radius"] == pytest.approx(RADIUS / math.cos(tilted), abs=1e-9)

    reopened = reload_project(api)
    assert reopened == moved
    recomputed = native_recompute(reopened, stable)
    assert "error" not in recomputed, recomputed
    assert recomputed["sketch"] == stable and recomputed["entities"] == stable["entities"]
    assert recomputed["sketch"]["constraints"][0]["section_source"] == source
    report = next(item for item in reopened["geometry"]["sketch_reports"] if item["sketch_id"] == target["sketch_id"])
    assert report["status"] == "fully_constrained"
    for key, expected in (
        ("origin_mm", [0, 0, HEIGHT / 2]),
        ("x_dir", [1, 0, 0]),
        ("normal", [0, -math.sin(tilted), math.cos(tilted)]),
    ):
        for actual, value in zip(report["plane_frame"][key], expected):
            assert actual == pytest.approx(value, abs=1e-9)
    entity = recomputed["entities"][0]
    assert entity["center"] == [0, 0]
    assert entity["minor_radius"] == pytest.approx(RADIUS, abs=1e-9)
    assert entity["major_radius"] == pytest.approx(RADIUS / math.cos(tilted), abs=1e-9)
    assert entity["rotation_degrees"] == pytest.approx(90, abs=1e-9)


def test_typed_ellipse_section_entity_follows_datum_translation_without_new_source(oblique, api):
    project, target, face = oblique
    client, url = api["client"], api["url"]
    draft = {**target, "entities": [], "constraints": []}
    result = preview(client, url, project, draft, section_request(project, face))["result"]
    saved = change(client, url, project, "update_sketch", {"sketch": result["sketch"]})
    saved_sketch = next(item for item in saved["sketches"] if item["sketch_id"] == target["sketch_id"])
    source = saved_sketch["constraints"][0]["section_source"]
    definition = next(item for item in saved["part_definitions"] if item["definition_id"] == "block")
    datum = definition["datums"][0]
    shifted = HEIGHT - 4
    datum["pose"]["translation_mm"][2] = shifted
    moved = change(client, url, saved, "update_datum", {"definition_id": "block", "datum": datum})
    stable = next(item for item in moved["sketches"] if item["sketch_id"] == target["sketch_id"])
    assert moved["geometry"]["exact"]["valid"] and moved["geometry"]["exact"]["solid_count"] == 1
    assert stable["constraints"][0]["section_source"] == source
    assert stable["entities"] == saved_sketch["entities"]

    reopened = reload_project(api)
    assert reopened == moved
    recomputed = native_recompute(reopened, stable)
    assert "error" not in recomputed, recomputed
    assert recomputed["sketch"] == stable and recomputed["entities"] == stable["entities"]
    report = next(item for item in reopened["geometry"]["sketch_reports"] if item["sketch_id"] == target["sketch_id"])
    assert report["status"] == "fully_constrained"
    for key, expected in (
        ("origin_mm", [0, 0, shifted]),
        ("normal", [0, -math.sin(math.radians(TILT)), math.cos(math.radians(TILT))]),
    ):
        for actual, value in zip(report["plane_frame"][key], expected):
            assert actual == pytest.approx(value, abs=1e-9)
    assert recomputed["entities"][0]["major_radius"] == pytest.approx(RADIUS / math.cos(math.radians(TILT)), abs=1e-9)


def test_typed_ellipse_section_derived_geometry_rejects_direct_edit(oblique, api):
    project, target, face = oblique
    client, url = api["client"], api["url"]
    draft = {**target, "entities": [], "constraints": []}
    result = preview(client, url, project, draft, section_request(project, face))["result"]
    saved = change(client, url, project, "update_sketch", {"sketch": result["sketch"]})
    saved_sketch = next(item for item in saved["sketches"] if item["sketch_id"] == target["sketch_id"])
    tampered = json.loads(json.dumps(saved_sketch))
    tampered["entities"][0]["major_radius"] += 1
    response = client.post(f"{url}/tools", json={
        "tool": "update_sketch", "expected_version": saved["current_version"], "arguments": {"sketch": tampered}})
    assert response.status_code == 422 and response.json()["detail"]["code"] == "projection_locked", response.text
    assert reload_project(api) == saved


@pytest.mark.parametrize("fault", ["version", "count", "dof", "coordinate", "major", "source-face", "curve-type", "creator"])
def test_typed_ellipse_worker_forgery_is_rejected_without_project_changes(oblique, api, monkeypatch, fault):
    project, target, face = oblique
    client, url = api["client"], api["url"]
    draft = {**target, "entities": [], "constraints": []}
    result = preview(client, url, project, draft, section_request(project, face))["result"]
    saved = change(client, url, project, "update_sketch", {"sketch": result["sketch"]})
    sketch = next(item for item in saved["sketches"] if item["sketch_id"] == target["sketch_id"])
    actual_create = asyncio.create_subprocess_exec
    observed, forged = [], []

    async def intercept(*args, **kwargs):
        process = await actual_create(*args, **kwargs)
        actual_communicate = process.communicate

        async def communicate(*values, **options):
            stdout, stderr = await actual_communicate(*values, **options)
            body = json.loads(stdout)
            assert body["report"]["status"] == "fully_constrained"
            assert body["sketch"]["constraints"][0]["section_source"]["curve_type"] == "ellipse"
            observed.append(copy.deepcopy(body))
            source = body["sketch"]["constraints"][0]["section_source"]
            if fault == "version":
                body["source_version"] -= 1
            elif fault == "count":
                body["report"]["constraint_count"] += 1
            elif fault == "dof":
                body["report"]["degrees_of_freedom"] = 1
            elif fault == "coordinate":
                body["entities"][0]["center"][0] += 0.1
                body["sketch"]["entities"] = body["entities"]
            elif fault == "major":
                body["entities"][0]["major_radius"] += 0.1
                body["sketch"]["entities"] = body["entities"]
            elif fault == "source-face":
                source["source_face_key"] = "topo_" + "0" * 64
            elif fault == "curve-type":
                source["curve_type"] = "circle"
            else:
                body["sketch"]["created_at"] = "2020-01-01T00:00:00Z"
            forged.append(copy.deepcopy(body))
            return json.dumps(body, allow_nan=False).encode(), stderr

        process.communicate = communicate
        return process

    before = snapshot(api, saved)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", intercept)
    response = client.post(f"{url}/tools", json={"tool": "preview_sketch", "expected_version": saved["current_version"],
                                                "arguments": {"sketch": sketch}})
    assert observed and forged
    assert response.status_code == 422 and response.json()["detail"]["code"] == "sketch_preview_failed", response.text
    assert snapshot(api, saved) == before


def test_typed_ellipse_section_json_import_rebinds_foreign_topology_and_rejects_author_tampering(oblique, api):
    project, target, face = oblique
    client, url = api["client"], api["url"]
    draft = {**target, "entities": [], "constraints": []}
    result = preview(client, url, project, draft, section_request(project, face))["result"]
    saved = change(client, url, project, "update_sketch", {"sketch": result["sketch"]})
    source = next(item for item in saved["sketches"] if item["sketch_id"] == target["sketch_id"])["constraints"][0]["section_source"]
    exported = client.get(f"{url}/export/json?version={saved['current_version']}")
    assert exported.status_code == 200, exported.text
    document = exported.json()
    response = client.post("/api/v1/projects/imports/json", json=document)
    assert response.status_code == 200, response.text
    imported = response.json()
    env = {**api, "url": f"/api/v1/projects/{imported['id']}"}
    assert imported["geometry"]["exact"]["valid"] and imported["geometry"]["exact"]["solid_count"] == 1
    sketch = next(item for item in imported["sketches"] if item["sketch_id"] == target["sketch_id"])
    rebound = sketch["constraints"][0]["section_source"]
    assert rebound["topology_origin"] == {"project_id": project["id"], "design_version": saved["current_version"]}
    assert rebound == {**source, "topology_origin": {"project_id": project["id"], "design_version": saved["current_version"]}}
    response = client.post(f"{env['url']}/tools", json={"tool": "preview_sketch",
                                                        "expected_version": imported["current_version"], "arguments": {"sketch": sketch}})
    assert response.status_code == 200, response.text
    replay = response.json()["result"]
    assert replay["source_version"] == imported["current_version"]
    assert replay["sketch"]["constraints"][0]["section_source"] == rebound
    assert replay["entities"] == sketch["entities"]
    assert replay["report"]["status"] == "fully_constrained"

    before = snapshot(env, imported)
    tampered = copy.deepcopy(sketch)
    tampered["constraints"][0]["section_source"]["source_feature_created_at"] = "2020-01-01T00:00:00Z"
    response = client.post(f"{env['url']}/tools", json={"tool": "update_sketch",
        "expected_version": imported["current_version"], "arguments": {"sketch": tampered}})
    assert response.status_code == 422, response.text
    assert snapshot(env, imported) == before

    invalid = copy.deepcopy(imported)
    report = next(item for item in invalid["geometry"]["sketch_reports"] if item["sketch_id"] == target["sketch_id"])
    report["plane_frame"]["origin_mm"][2] += 0.1
    with pytest.raises(ValueError):
        resolve_drawing_projections(invalid)


def snapshot(env, project):
    store = env["client"].app.state.service.store
    versions = store.versions(project["id"])
    files = {}
    for row in versions:
        directory = store.artifact_dir(project["id"], row["version"])
        files[row["version"]] = {str(path.relative_to(directory)): path.read_bytes()
                                for path in directory.rglob("*") if path.is_file()}
    return {"projects": env["client"].get("/api/v1/projects").json(),
            "current": store.load_raw(project["id"]), "versions": versions,
            "history": {row["version"]: store.load_raw(project["id"], row["version"]) for row in versions},
            "files": files}


def test_typed_ellipse_section_native_thin_material_and_step_roundtrip(oblique, api):
    project, target, face = oblique
    client, url, path = api["client"], api["url"], api["path"]
    draft = {**target, "entities": [], "constraints": []}
    result = preview(client, url, project, draft, section_request(project, face))["result"]
    saved_project = change(client, url, project, "update_sketch", {"sketch": result["sketch"]})
    reopened = reload_project(api)
    saved_sketch = next(item for item in reopened["sketches"] if item["sketch_id"] == target["sketch_id"])
    source = saved_sketch["constraints"][0]["section_source"]
    _, context = _live_context(reopened, "block")
    section = resolve_ellipse_section(reopened, saved_sketch, source, context["shapes"]["block"],
                                      context["datums"], context["step_sources"],
                                      operation_id=saved_sketch["constraints"][0]["constraint_id"])
    edge = section["edge"]
    assert edge.geomType() == "ELLIPSE" and edge.IsClosed() and len(edge.Vertices()) == 1
    assert topology.resolve(section["shape"], "edge", source["component_source_key"])[0] == "unique"
    assert topology.resolve(context["shapes"]["block"], "edge", source["component_source_key"])[0] == "missing"
    plane = section["plane_frame"]
    thin = thin_section(edge, cq.Vector(*plane["normal"]))
    entity = saved_sketch["entities"][0]
    expected_volume = math.pi * entity["major_radius"] * entity["minor_radius"]
    assert thin.isValid() and thin.Volume() == pytest.approx(expected_volume, rel=1e-8)
    step = path / "typed-ellipse-section-thin.step"
    cq.exporters.export(thin, str(step))
    restored = cq.importers.importStep(str(step)).val()
    assert restored.isValid() and restored.Volume() == pytest.approx(expected_volume, rel=1e-8)
    root_profile = next(item for item in reopened["sketches"] if item["sketch_id"] == "block-profile")
    export_material(api, saved_project, reference_material(root_profile, HEIGHT), "typed-ellipse-root")


def test_public_typed_request_is_not_interchangeable_with_circle_or_stale_sources(oblique, api):
    project, target, face = oblique
    client, url = api["client"], api["url"]
    draft = {**target, "entities": [], "constraints": []}
    request = section_request(project, face)
    stale = {**request, "design_version": project["current_version"] + 1}
    response = client.post(f"{url}/tools", json={"tool": "preview_sketch", "expected_version": project["current_version"],
                                                "arguments": {"sketch": draft, "section": stale}})
    assert response.status_code == 409 and response.json()["detail"]["code"] == "stale_brep_reference", response.text
    wrong_type = {**request, "curve_type": "circle"}
    response = client.post(f"{url}/tools", json={"tool": "preview_sketch", "expected_version": project["current_version"],
                                                "arguments": {"sketch": draft, "section": wrong_type}})
    assert response.status_code == 422 and response.json()["detail"]["code"] == "invalid_parameters", response.text
    response = client.post(f"{url}/tools", json={"tool": "preview_sketch", "expected_version": project["current_version"],
                                                "arguments": {"sketch": draft, "section": {key: value for key, value in request.items() if key != "curve_type"}}})
    assert response.status_code == 422 and response.json()["detail"]["code"] == "invalid_section_source", response.text
    assert client.get(url).json() == project
