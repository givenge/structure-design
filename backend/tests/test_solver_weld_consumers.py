"""Real API consumers of the restricted four-line solver-weld Prism path."""

import copy
import hashlib
import json
import math
import subprocess

import cadquery as cq
import pytest
from fastapi.testclient import TestClient

from app import topology
from app.cad import build_geometry
from app.drawing import _step_dimension_annotations
from app.main import create_app
from auth_helpers import login
from test_coincident_sketch_topology import line_sketch, solved
from test_derived_point_references import edge_datum
from test_flange_references import assert_atomic_rejection
from test_json_topology_origin import exported_document
from test_point_datum_references import artifact_bytes, point_datum
from test_shared_loft_references import assert_http_pdf
from test_topology_references import change, face_annotation, face_datum, saved_shape


def resized_sketch(x=10, y=8, sketch_id="profile", origin=(0, 0, 0)):
    sketch = line_sketch("weld")
    points = [(0, 0), (x, 0), (x, y), (0, y)]
    for index, entity in enumerate(sketch["entities"]):
        entity["start"] = list(points[index])
        entity["end"] = list(points[(index + 1) % 4])
    sketch["entities"][0]["end"][0] -= 0.5e-6
    return {**sketch, "sketch_id": sketch_id, "origin": list(origin)}


@pytest.fixture
def api(tmp_path):
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        yield client, tmp_path


def downloaded_shape(client, project, directory, label):
    path, _ = saved_shape(client, project)
    response = client.get(f"/api/v1/projects/{project['id']}/export/step?version={project['current_version']}")
    assert response.status_code == 200 and response.content == path.read_bytes(), response.text
    downloaded = directory / f"{label}-product.step"
    downloaded.write_bytes(response.content)
    shape = cq.importers.importStep(str(downloaded)).val()
    assert shape.isValid() and len(shape.Solids()) == 1
    assert shape.Volume() == pytest.approx(project["geometry"]["exact"]["volume_mm3"], rel=1e-7)
    return downloaded, shape


def root_project(client, directory):
    response = client.post("/api/v1/projects", json={"template_id": "blank"})
    assert response.status_code == 200, response.text
    project = response.json()
    url = f"/api/v1/projects/{project['id']}"
    project = change(client, url, project, "apply_design_changes", {
        "idempotency_key": "weld-consumer-root", "changes": [
            {"tool": "create_sketch", "arguments": {"sketch": resized_sketch()}},
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": "weld", "name": "四线焊接拉伸", "type": "extrude", "depends_on": [],
                "parameters": {"sketch_id": "profile", "length": 5, "reverse": False},
            }}},
        ],
    })
    path, shape = downloaded_shape(client, project, directory, "root")
    assert shape.Volume() == pytest.approx(400, rel=1e-7)
    (directory / "root-public-catalogue.json").write_text(json.dumps({
        "design_version": project["current_version"], "sketches": project["sketches"],
        "features": project["features"], "parts": project["geometry"]["parts"],
        "step_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }, indent=2) + "\n")
    return project, url


def source(project, kind, *role, feature_id="weld", sketch_id="profile"):
    feature = next(item for item in project["features"] if item["feature_id"] == feature_id)
    sketch = next(item for item in project["sketches"] if item["sketch_id"] == sketch_id)
    key = topology.source_key("prism", feature_id, sketch_id,
                              [feature["created_at"], sketch["created_at"]], *role)
    matches = [(part, ref) for part in project["geometry"]["parts"] for ref in part["topology_refs"]
               if ref["kind"] == kind and key in ref["source_keys"]]
    assert len(matches) == 1, {"missing_solver_weld_source": key, "kind": kind,
                              "actual_statuses": sorted({ref["source_status"] for part in project["geometry"]["parts"]
                                                         for ref in part["topology_refs"]})}
    assert matches[0][1]["source_status"] == "unique" and matches[0][1]["selectable"], matches
    return matches[0]


def bind_planes(client, url, project, holes=True):
    bindings, changes = {}, []
    for name, role, rotation in (("cap", ("cap", "end"), [0, 0, 0, 1]),
                                  ("side", ("entity", "line0", "side"), [math.sqrt(.5), 0, 0, math.sqrt(.5)])):
        part, face = source(project, "face", *role)
        args = face_datum(project, part, face, rotation)
        args["definition_id"] = "weld"
        args["datum"]["datum_id"] = f"{name}-plane"
        annotation = face_annotation(project, part, face)
        annotation["annotation_id"] = f"{name}-position"
        bindings[name] = {"key": face["source_keys"][0], "point": face["point_mm"]}
        changes.extend([
            {"tool": "create_datum", "arguments": args},
            {"tool": "add_drawing_annotation", "arguments": {"annotation": annotation}},
            {"tool": "create_sketch", "arguments": {"sketch": {
                "sketch_id": f"{name}-profile", "name": f"{name} 基准孔草图", "plane": "XY", "origin": [0, 0, 0],
                "datum_definition_id": "weld", "datum_id": f"{name}-plane",
                "entities": [{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": .3}],
                "constraints": [{"kind": "fixed", "entity_ids": ["circle"]}],
            }}},
        ])
        if holes:
            changes.append({"tool": "create_feature", "arguments": {"feature": {
                "feature_id": f"{name}-hole", "name": f"{name} 来源盲孔", "type": "hole", "depends_on": ["weld"],
                "parameters": {"sketch_id": f"{name}-profile", "length": .5, "reverse": True},
            }}})
    project = change(client, url, project, "apply_design_changes", {
        "idempotency_key": f"weld-plane-consumers-{holes}", "changes": changes,
    })
    return project, bindings


def material_and_consumers(client, project, bindings, directory, label):
    height = next(item for item in project["features"] if item["feature_id"] == "weld")["parameters"]["length"]
    sketch = next(item for item in project["sketches"] if item["sketch_id"] == "profile")
    wire = solved(copy.deepcopy(sketch))[1][0].copy()
    independent = cq.Solid.extrudeLinear(wire, [], cq.Vector(0, 0, height))
    points = {"cap": [*bindings["cap"]["point"][:2], height], "side": bindings["side"]["point"]}
    independent = independent.cut(cq.Solid.makeCylinder(.3, .5, cq.Vector(points["cap"][0], points["cap"][1], height - .5)))
    independent = independent.cut(cq.Solid.makeCylinder(.3, .5, cq.Vector(*points["side"]), cq.Vector(0, 1, 0)))
    independent_path = directory / f"{label}-independent.step"
    cq.exporters.export(independent, str(independent_path))
    expected = cq.importers.importStep(str(independent_path)).val()
    path, actual = downloaded_shape(client, project, directory, label)
    differences = [actual.cut(expected).Volume(), expected.cut(actual).Volume()]
    assert all(abs(value) < 1e-6 for value in differences), differences
    assert actual.isValid() and expected.isValid() and len(actual.Solids()) == len(expected.Solids()) == 1
    pages, statuses = _step_dimension_annotations(project, actual)
    datums = {item["datum_id"]: item for definition in project["part_definitions"] for item in definition["datums"]}
    cylinders = [face for face in actual.Faces() if face.geomType() == "CYLINDER"
                 and face._geomAdaptor().Cylinder().Radius() == pytest.approx(.3)]
    assert len(cylinders) == 2
    for name, binding in bindings.items():
        datum = datums[f"{name}-plane"]
        assert datum["status"] == "valid", datum.get("invalid_reason")
        assert datum["topology_source"]["source_key"] == binding["key"]
        assert datum["topology_source"]["design_version"] == project["current_version"]
        assert datum["pose"]["translation_mm"] == pytest.approx(points[name], abs=1e-6)
        report = next(item for item in project["geometry"]["sketch_reports"] if item["sketch_id"] == f"{name}-profile")
        assert report["plane_frame"]["origin_mm"] == pytest.approx(points[name], abs=1e-6)
        assert report["plane_frame"]["normal"] == pytest.approx([0, 0, 1] if name == "cap" else [0, -1, 0])
        annotation = next(item for item in project["drawing_annotations"] if item["annotation_id"] == f"{name}-position")
        assert annotation["brep_source_key"] == binding["key"] and annotation["brep_design_version"] == project["current_version"]
        assert annotation.get("topology_origin") is None
        assert len([page for page in pages if binding["key"] in page["reference"]["source_keys"]]) == 1, {"name": name, "statuses": statuses}
        assert "同版 STEP 唯一映射" in statuses[f"{name}-position"]
    assert any(face.Center().toTuple() == pytest.approx([*points["cap"][:2], height - .25], abs=1e-6) for face in cylinders)
    assert any(face.Center().toTuple() == pytest.approx([points["side"][0], .25, points["side"][2]], abs=1e-6) for face in cylinders)
    (directory / f"{label}-material.json").write_text(json.dumps({"version": project["current_version"],
        "volume_mm3": actual.Volume(), "STEP_bidirectional_difference_mm3": differences,
        "bindings": bindings, "datums": datums, "drawing_statuses": statuses,
        "step_sha256": hashlib.sha256(path.read_bytes()).hexdigest()}, indent=2) + "\n")
    return actual


def store_files(store):
    return {str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in store.artifacts.rglob("*") if path.is_file()}


def test_weld_plane_sketch_drawing_json_history_and_single_cas_follow_real_material(api):
    client, directory = api
    project, url = root_project(client, directory)
    project, bindings = bind_planes(client, url, project)
    material_and_consumers(client, project, bindings, directory, "initial")
    store = client.app.state.service.store
    version = project["current_version"]
    snapshot, files, versions = store.load_raw(project["id"]), artifact_bytes(store, project), store.versions(project["id"])
    assert_http_pdf(client, url, project, directory / "historical-before.pdf")
    old_stamps = (project["features"][0]["created_at"], project["sketches"][0]["created_at"])
    project = change(client, url, project, "apply_design_changes", {
        "idempotency_key": "weld-resize-one-cas", "changes": [
            {"tool": "update_sketch", "arguments": {"sketch": resized_sketch(12, 9)}},
            {"tool": "update_feature_parameters", "arguments": {"feature_id": "weld", "parameters": {"length": 7}}},
        ],
    })
    assert project["current_version"] == version + 1 and len(store.versions(project["id"])) == len(versions) + 1
    assert (project["features"][0]["created_at"], project["sketches"][0]["created_at"]) == old_stamps
    material_and_consumers(client, project, bindings, directory, "resized")
    assert_http_pdf(client, url, project, directory / "resized.pdf")
    current_snapshot, current_versions, current_files = store.load_raw(project["id"]), store.versions(project["id"]), store_files(store)
    stale = client.post(f"{url}/tools", json={"tool": "update_feature_parameters", "expected_version": version,
                        "arguments": {"feature_id": "weld", "parameters": {"length": 8}}})
    assert stale.status_code == 409 and stale.json()["detail"]["code"] == "version_conflict", stale.text
    assert store.load_raw(project["id"]) == current_snapshot and store.versions(project["id"]) == current_versions
    assert store_files(store) == current_files
    historical = client.get(f"{url}/versions/{version}").json()
    assert store.load_raw(project["id"], version) == snapshot and artifact_bytes(store, historical) == files
    material_and_consumers(client, historical, bindings, directory, "historical")
    assert_http_pdf(client, url, historical, directory / "historical-after.pdf")
    document = exported_document(client, project)
    response = client.post("/api/v1/projects/imports/json", json=document)
    assert response.status_code == 200, response.text
    imported = response.json()
    assert imported["id"] != project["id"] and imported["current_version"] == 1
    material_and_consumers(client, imported, bindings, directory, "json")
    assert_http_pdf(client, f"/api/v1/projects/{imported['id']}", imported, directory / "json.pdf")
    assert store.load_raw(project["id"], version) == snapshot and artifact_bytes(store, historical) == files


@pytest.mark.parametrize("identity", ["feature", "sketch"])
def test_weld_json_recreation_invalidates_unused_source_without_rewriting_history(api, identity):
    client, directory = api
    project, url = root_project(client, directory)
    project, bindings = bind_planes(client, url, project, holes=False)
    part, current_face = source(project, "face", "cap", "end")
    forged = face_annotation(project, part, current_face)
    forged["annotation_id"] = "foreign-input-rejected"
    forged["topology_origin"] = {"project_id": "11111111-1111-4111-8111-111111111111",
                                 "design_version": project["current_version"]}
    rejected = assert_atomic_rejection(client, url, project, "add_drawing_annotation", {"annotation": forged},
                                       422, "invalid_brep_reference")
    assert "不能声明外部项目上下文" in rejected.text
    store = client.app.state.service.store
    version, snapshot, files = project["current_version"], store.load_raw(project["id"]), artifact_bytes(store, project)
    old_poses = {item["datum_id"]: item["pose"] for definition in project["part_definitions"] for item in definition["datums"]}
    old_annotations = {item["annotation_id"]: copy.deepcopy(item) for item in project["drawing_annotations"]}
    document = exported_document(client, project)
    document["project"]["features" if identity == "feature" else "sketches"][0]["created_at"] = "2026-11-04T03:00:00Z"
    response = client.post("/api/v1/projects/imports/json", json=document)
    assert response.status_code == 200, response.text
    imported = response.json()
    old_keys = {binding["key"] for binding in bindings.values()}
    for import_index in (1, 2):
        assert imported["current_version"] == 1 and imported["id"] != project["id"]
        for definition in imported["part_definitions"]:
            for datum in definition["datums"]:
                assert datum["status"] == "invalid" and "missing" in datum["invalid_reason"]
                assert datum["pose"] == old_poses[datum["datum_id"]]
        assert all(old_keys.isdisjoint(item["source_keys"]) for part in imported["geometry"]["parts"] for item in part["topology_refs"])
        path, shape = downloaded_shape(client, imported, directory, f"json-{identity}-foreign-{import_index}")
        pages, statuses = _step_dimension_annotations(imported, shape)
        assert not pages
        for annotation in imported["drawing_annotations"]:
            original = old_annotations[annotation["annotation_id"]]
            assert annotation["topology_origin"] == {"project_id": project["id"], "design_version": version}
            for field in ("brep_reference_id", "brep_design_version", "brep_source_key"):
                assert annotation[field] == original[field]
            assert "仅来源索引" in statuses[annotation["annotation_id"]] and "外部" in statuses[annotation["annotation_id"]]
        response = client.get(f"/api/v1/projects/{imported['id']}/export/pdf?version=1")
        assert response.status_code == 200 and response.content.startswith(b"%PDF-"), response.text
        pdf = directory / f"json-{identity}-foreign-{import_index}.pdf"
        pdf.write_bytes(response.content)
        text = subprocess.run(["pdftotext", "-layout", str(pdf), "-"], check=True, capture_output=True, text=True, timeout=30).stdout
        assert project["id"] in text and f"v{version}" in text and "来源索引" in text
        assert "目标参考坐标" not in text
        assert store.load_raw(project["id"], version) == snapshot and artifact_bytes(store, project) == files
        (directory / f"json-{identity}-foreign-{import_index}.json").write_text(json.dumps({
            "project_id": imported["id"], "current_version": imported["current_version"],
            "part_definitions": imported["part_definitions"], "drawing_annotations": imported["drawing_annotations"],
            "drawing_statuses": statuses, "step_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        }, indent=2) + "\n")
        if import_index == 1:
            response = client.post("/api/v1/projects/imports/json", json=exported_document(client, imported))
            assert response.status_code == 200, response.text
            imported = response.json()
    part, current_face = source(imported, "face", "cap", "end")
    forged = face_annotation(imported, part, current_face)
    forged["annotation_id"] = "foreign-input-rejected-again"
    forged["topology_origin"] = {"project_id": project["id"], "design_version": version}
    rejected = assert_atomic_rejection(client, f"/api/v1/projects/{imported['id']}", imported, "add_drawing_annotation",
                                       {"annotation": forged}, 422, "invalid_brep_reference")
    assert "不能声明外部项目上下文" in rejected.text
    (directory / f"json-{identity}-foreign-input-rejections.json").write_text(json.dumps({
        "rejection_count": 2, "code": "invalid_brep_reference", "current_unique_targets": True,
        "initial_project_unchanged": True, "twice_imported_project_unchanged": True,
    }, indent=2) + "\n")


@pytest.mark.parametrize("identity", ["feature", "sketch"])
def test_weld_json_recreation_with_real_consumers_rejects_atomically(api, identity):
    client, directory = api
    project, url = root_project(client, directory)
    project, bindings = bind_planes(client, url, project)
    material_and_consumers(client, project, bindings, directory, "accepted")
    store = client.app.state.service.store
    snapshot, versions, files = store.load_raw(project["id"]), store.versions(project["id"]), store_files(store)
    document = exported_document(client, project)
    document["project"]["features" if identity == "feature" else "sketches"][0]["created_at"] = "2026-11-04T04:00:00Z"
    response = client.post("/api/v1/projects/imports/json", json=document)
    assert response.status_code == 422 and response.json()["detail"]["code"] == "geometry_failure", response.text
    assert "missing" in response.text and any(name in response.text for name in ("cap-profile", "side-profile"))
    assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
    assert store_files(store) == files


def test_all_eight_welded_vertices_have_explicit_ambiguous_source_identity(api):
    client, directory = api
    project, _ = root_project(client, directory)
    vertices = [item for part in project["geometry"]["parts"] for item in part["topology_refs"] if item["kind"] == "vertex"]
    assert len(vertices) == 8
    assert all(item["source_keys"] and item["source_status"] == "ambiguous" and item["selectable"] for item in vertices), vertices


def test_all_welded_vertices_and_derived_endpoints_reject_point_datums_atomically(api):
    client, directory = api
    project, url = root_project(client, directory)
    part = project["geometry"]["parts"][0]
    vertices = [item for item in part["topology_refs"] if item["kind"] == "vertex"]
    endpoints = [(edge, point) for edge in part["topology_refs"] if edge["kind"] == "edge"
                 for point in edge.get("derived_points", []) if point["point_role"] == "endpoint"]
    assert len(vertices) == 8 and len(endpoints) == 24
    assert all(item["source_keys"] and item["source_status"] == "ambiguous" and item["selectable"] for item in vertices)
    assert all(point["source_status"] != "unique" for _, point in endpoints)
    rejections = []
    forced_name_rejections = []
    for index, vertex in enumerate(vertices):
        args = point_datum(project, part, vertex, definition_id="weld", datum_id=f"vertex-{index}")
        rejected = assert_atomic_rejection(client, url, project, "create_datum", args, 422, "ambiguous_brep_source")
        assert "歧义来源" in rejected.text
        rejections.append({"kind": "vertex", "reference_id": vertex["reference_id"], "http_status": rejected.status_code,
                           "code": rejected.json()["detail"]["code"], "project_unchanged": True})
    for index, (edge, point) in enumerate(endpoints):
        args = edge_datum(project, part, edge, point, datum_id=f"endpoint-{index}")
        args["definition_id"] = "weld"
        assert point.get("endpoint_source_key") is None
        rejected = assert_atomic_rejection(client, url, project, "create_datum", args, 422, "invalid_parameters")
        assert "named endpoint" in rejected.text
        rejections.append({"kind": "endpoint", "reference_id": edge["reference_id"],
                           "point_mm": point["point_mm"], "endpoint_source_key": None,
                           "http_status": rejected.status_code, "code": rejected.json()["detail"]["code"],
                           "project_unchanged": True})
        forced = copy.deepcopy(args)
        forced["datum"]["topology_source"]["endpoint_source_key"] = vertices[0]["source_keys"][0]
        code = "ambiguous_brep_source" if edge["source_status"] == "ambiguous" else "invalid_datum_reference"
        rejected = assert_atomic_rejection(client, url, project, "create_datum", forced, 422, code)
        assert ("歧义来源" if code == "ambiguous_brep_source" else "唯一父边") in rejected.text
        forced_name_rejections.append({"reference_id": edge["reference_id"], "point_mm": point["point_mm"],
                                       "forced_ambiguous_vertex_source_key": vertices[0]["source_keys"][0],
                                       "http_status": rejected.status_code, "code": rejected.json()["detail"]["code"],
                                       "project_unchanged": True})
    (directory / "all-unsafe-point-rejections.json").write_text(json.dumps({"vertices": vertices, "endpoints": endpoints,
        "rejection_count": len(vertices) + len(endpoints), "rejections": rejections,
        "forced_name_rejection_count": len(forced_name_rejections), "forced_name_rejections": forced_name_rejections,
        "project_unchanged": True}, indent=2) + "\n")


def test_weld_real_same_process_cache_preserves_sources_and_old_step(api):
    client, directory = api
    project, _ = root_project(client, directory)
    first_keys = {key for part in project["geometry"]["parts"] for ref in part["topology_refs"] for key in ref["source_keys"]}
    payload = copy.deepcopy(project)
    old_path, _ = saved_shape(client, project)
    old_bytes = old_path.read_bytes()
    payload["current_version"] += 1
    repeated = build_geometry(payload, directory / "cache-repeated")
    assert repeated["status"] == "success" and repeated["recomputed_feature_ids"] == [], repeated
    payload["current_version"] += 1
    payload["sketches"][0] = {**resized_sketch(12, 9), "created_at": project["sketches"][0]["created_at"]}
    payload["features"][0]["parameters"]["length"] = 7
    resized = build_geometry(payload, directory / "cache-resized")
    assert resized["status"] == "success" and "weld" in resized["recomputed_feature_ids"], resized
    actual = cq.importers.importStep(str(directory / "cache-resized/model.step")).val()
    expected = cq.Solid.extrudeLinear(solved(copy.deepcopy(payload["sketches"][0]))[1][0].copy(), [], cq.Vector(0, 0, 7))
    assert actual.isValid() and len(actual.Solids()) == 1
    differences = [actual.cut(expected).Volume(), expected.cut(actual).Volume()]
    assert all(abs(value) < 1e-6 for value in differences), differences
    resized_keys = {key for part in resized["parts"] for ref in part["topology_refs"] for key in ref["source_keys"]}
    assert first_keys and resized_keys == first_keys
    payload["current_version"] += 1
    payload["features"][0]["created_at"] = "2026-11-04T05:00:00Z"
    recreated = build_geometry(payload, directory / "cache-recreated")
    assert recreated["status"] == "success" and "weld" in recreated["recomputed_feature_ids"]
    recreated_keys = {key for part in recreated["parts"] for ref in part["topology_refs"] for key in ref["source_keys"]}
    assert recreated_keys and first_keys.isdisjoint(recreated_keys)
    assert old_path.read_bytes() == old_bytes
    (directory / "cache-source-evidence.json").write_text(json.dumps({"first": sorted(first_keys), "resized": sorted(resized_keys),
        "recreated": sorted(recreated_keys), "repeated_recomputed": repeated["recomputed_feature_ids"]}, indent=2) + "\n")


def test_weld_cut_floor_plane_datum_sketch_and_drawing_follow_depth(api):
    client, directory = api
    project, url = root_project(client, directory)
    project = change(client, url, project, "apply_design_changes", {
        "idempotency_key": "weld-cut-root", "changes": [
            {"tool": "create_sketch", "arguments": {"sketch": resized_sketch(3, 2, "cut-profile", (2, 3, 5))}},
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": "weld-cut", "name": "焊接切除", "type": "cut", "depends_on": ["weld"],
                "parameters": {"sketch_id": "cut-profile", "length": 2, "reverse": True},
            }}},
        ],
    })
    part, floor = source(project, "face", "cap", "end", feature_id="weld-cut", sketch_id="cut-profile")
    assert floor["point_mm"][2] == pytest.approx(3)
    args = face_datum(project, part, floor)
    args["definition_id"] = "weld"
    args["datum"]["datum_id"] = "floor-plane"
    annotation = face_annotation(project, part, floor)
    project = change(client, url, project, "apply_design_changes", {
        "idempotency_key": "weld-cut-floor-consumers", "changes": [
            {"tool": "create_datum", "arguments": args},
            {"tool": "add_drawing_annotation", "arguments": {"annotation": annotation}},
            {"tool": "create_sketch", "arguments": {"sketch": {
                "sketch_id": "floor-reference", "name": "底面草图", "plane": "XY", "origin": [0, 0, 0],
                "datum_definition_id": "weld", "datum_id": "floor-plane",
                "entities": [{"entity_id": "point", "type": "point", "position": [0, 0], "construction": True}],
                "constraints": [{"kind": "fixed", "entity_ids": ["point"]}],
            }}},
        ],
    })
    project = change(client, url, project, "update_feature_parameters", {"feature_id": "weld-cut", "parameters": {"length": 3}})
    _, followed = source(project, "face", "cap", "end", feature_id="weld-cut", sketch_id="cut-profile")
    assert followed["source_keys"] == floor["source_keys"] and followed["point_mm"][2] == pytest.approx(2)
    datum = next(item for definition in project["part_definitions"] for item in definition["datums"] if item["datum_id"] == "floor-plane")
    assert datum["status"] == "valid" and datum["pose"]["translation_mm"][2] == pytest.approx(2)
    report = next(item for item in project["geometry"]["sketch_reports"] if item["sketch_id"] == "floor-reference")
    assert report["plane_frame"]["origin_mm"][2] == pytest.approx(2)
    _, shape = downloaded_shape(client, project, directory, "weld-cut-floor")
    sketches = {item["sketch_id"]: item for item in project["sketches"]}
    independent = cq.Solid.extrudeLinear(solved(copy.deepcopy(sketches["profile"]))[1][0].copy(), [], cq.Vector(0, 0, 5))
    cutter_wire = solved(copy.deepcopy(sketches["cut-profile"]))[1][0].copy().moved(cq.Location(cq.Vector(*sketches["cut-profile"]["origin"])))
    independent = independent.cut(cq.Solid.extrudeLinear(cutter_wire, [], cq.Vector(0, 0, -3)))
    independent_path = directory / "weld-cut-floor-independent.step"
    cq.exporters.export(independent, str(independent_path))
    expected = cq.importers.importStep(str(independent_path)).val()
    differences = [shape.cut(expected).Volume(), expected.cut(shape).Volume()]
    assert all(abs(value) < 1e-6 for value in differences), differences
    pages, statuses = _step_dimension_annotations(project, shape)
    assert len(pages) == 1 and "同版 STEP 唯一映射" in statuses[annotation["annotation_id"]]
    assert_http_pdf(client, url, project, directory / "weld-cut-floor.pdf")
