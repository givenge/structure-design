"""Real consumers of two-section, four-LINE solver-only welded lofts."""

import copy
import hashlib
import json
import subprocess

import cadquery as cq
import pytest
from fastapi.testclient import TestClient

from app import topology
from app.cad import build_geometry
from app.drawing import _step_dimension_annotations
from app.main import create_app
from auth_helpers import login
from test_derived_point_references import edge_datum
from test_json_topology_origin import exported_document
from test_shared_loft_references import assert_http_pdf
from test_solver_weld_consumers import downloaded_shape, store_files
from test_solver_weld_references import GAP, inputs, legacy_shape
from test_topology_references import change, face_annotation, face_datum


def save_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def cap_key(project, section_id):
    root = next(feature for feature in project["features"] if feature["feature_id"] == "weld")
    section = next(sketch for sketch in project["sketches"] if sketch["sketch_id"] == section_id)
    return ["loft", "weld", section_id, [root["created_at"], section["created_at"]]]


def expected_sources(project):
    result = []
    for section_id, role in [("section0", "start"), ("section1", "end")]:
        origin = cap_key(project, section_id)
        result.append((f"{section_id}-cap", "face", topology.source_key(*origin, "cap", role)))
        for index in range(4):
            result.append((f"{section_id}-edge{index}", "edge", topology.source_key(
                *origin, "section", section_id, "entity", f"line{index}", "boundary")))
    return result


def sources(project, directory, label):
    checks = []
    for name, kind, key in expected_sources(project):
        matches = [(part, reference) for part in project["geometry"]["parts"]
                   for reference in part["topology_refs"]
                   if reference["kind"] == kind and key in reference["source_keys"]]
        checks.append({"name": name, "kind": kind, "key": key,
                       "matches": [reference for _, reference in matches]})
    save_json(directory / f"{label}-source-checks.json", checks)
    assert all(len(row["matches"]) == 1 and row["matches"][0]["source_status"] == "unique"
               and row["matches"][0]["selectable"] for row in checks), checks
    return {name: next((part, reference) for part in project["geometry"]["parts"]
                      for reference in part["topology_refs"] if reference["kind"] == kind
                      and key in reference["source_keys"])
            for name, kind, key in expected_sources(project)}


def snapshot(client, project):
    store = client.app.state.service.store
    return {"raw": store.load_raw(project["id"]), "versions": store.versions(project["id"]),
            "projects": client.get("/api/v1/projects").json(), "artifacts": store_files(store)}


def assert_rejected(client, project, before, response, status=422):
    assert response.status_code == status, response.text
    assert snapshot(client, project) == before


def material(client, project, directory, label, holes=False):
    root = next(feature for feature in project["features"] if feature["feature_id"] == "weld")
    sketches = {sketch["sketch_id"]: sketch for sketch in project["sketches"]}
    selected = [copy.deepcopy(sketches[section_id]) for section_id in root["parameters"]["section_sketch_ids"]]
    independent, identities = legacy_shape("loft-ruled" if root["parameters"]["ruled"] else "loft-smooth", selected)
    datums = {datum["datum_id"]: datum for definition in project["part_definitions"] for datum in definition["datums"]}
    if holes:
        for section_id, direction in [("section0", (0, 0, 1)), ("section1", (0, 0, -1))]:
            point = datums[f"{section_id}-plane"]["pose"]["translation_mm"]
            independent = independent.cut(cq.Solid.makeCylinder(.3, .5, cq.Vector(*point), cq.Vector(*direction)))
    independent_path = directory / f"{label}-independent.step"
    cq.exporters.export(independent, str(independent_path))
    expected = cq.importers.importStep(str(independent_path)).val()
    path, actual = downloaded_shape(client, project, directory, label)
    differences = [actual.cut(expected).Volume(), expected.cut(actual).Volume()]
    assert all(abs(value) < 1e-6 for value in differences), differences
    assert expected.isValid() and len(expected.Solids()) == 1
    assert project["geometry"]["design_version"] == project["current_version"]
    if holes:
        cylinders = [face for face in actual.Faces() if face.geomType() == "CYLINDER"
                     and abs(face._geomAdaptor().Cylinder().Radius() - .3) < 1e-6]
        assert len(cylinders) == 2
        for section_id in ["section0", "section1"]:
            datum = datums[f"{section_id}-plane"]
            assert datum["status"] == "valid" and datum["topology_source"]["design_version"] == project["current_version"]
            report = next(report for report in project["geometry"]["sketch_reports"]
                          if report["sketch_id"] == f"{section_id}-hole-profile")
            assert report["plane_frame"]["origin_mm"] == pytest.approx(datum["pose"]["translation_mm"])
    pages, statuses = _step_dimension_annotations(project, actual)
    save_json(directory / f"{label}-material.json", {
        "version": project["current_version"], "volume_mm3": actual.Volume(),
        "STEP_bidirectional_difference_mm3": differences,
        "product_STEP_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "independent_STEP_sha256": hashlib.sha256(independent_path.read_bytes()).hexdigest(),
        "valid": True, "solid_count": 1, "solver_inputs": identities,
        "datums": datums, "drawing_statuses": statuses, "drawing_page_count": len(pages),
    })
    return path, actual, statuses


@pytest.fixture(params=[False, True], ids=["smooth", "ruled"])
def loft_api(request, tmp_path):
    ruled = request.param
    case = "loft-ruled" if ruled else "loft-smooth"
    sketches, root = inputs(case)
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        response = client.post("/api/v1/projects", json={"template_id": "blank"})
        assert response.status_code == 200, response.text
        project = response.json()
        url = f"/api/v1/projects/{project['id']}"
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "weld-loft-root", "changes": [
                *[{"tool": "create_sketch", "arguments": {"sketch": sketch}} for sketch in sketches],
                {"tool": "create_feature", "arguments": {"feature": root}},
            ],
        })
        material(client, project, tmp_path, "root")
        save_json(tmp_path / "root-public-project.json", project)
        yield client, project, url, tmp_path, ruled


def update_sections(client, url, project, height, width=12, depth=9):
    edits = []
    for section_id, z in [("section0", 0), ("section1", height)]:
        sketch = copy.deepcopy(next(item for item in project["sketches"] if item["sketch_id"] == section_id))
        points = [(0, 0), (width, 0), (width, depth), (0, depth)]
        for index, entity in enumerate(sketch["entities"]):
            entity["start"], entity["end"] = list(points[index]), list(points[(index + 1) % 4])
        sketch["entities"][0]["end"][0] -= GAP
        sketch["origin"] = [0, 0, z]
        edits.append({"tool": "update_sketch", "arguments": {"sketch": sketch}})
    return change(client, url, project, "apply_design_changes", {
        "idempotency_key": f"weld-loft-size-{height}-{width}-{depth}", "changes": edits,
    })


def bind_consumers(client, url, project, directory, holes):
    selected = sources(project, directory, "before-bind")
    edits = []
    for name, (part, reference) in selected.items():
        annotation = face_annotation(project, part, reference)
        annotation["annotation_id"] = f"{name}-position"
        edits.append({"tool": "add_drawing_annotation", "arguments": {"annotation": annotation}})
        if name.endswith("-cap"):
            section_id = name[:-4]
            args = face_datum(project, part, reference, [1, 0, 0, 0] if section_id == "section0" else [0, 0, 0, 1])
            args["definition_id"] = "weld"
            args["datum"]["datum_id"] = f"{section_id}-plane"
            edits.extend([
                {"tool": "create_datum", "arguments": args},
                {"tool": "create_sketch", "arguments": {"sketch": {
                    "sketch_id": f"{section_id}-hole-profile", "name": "焊接放样端盖浅孔", "plane": "XY", "origin": [0, 0, 0],
                    "datum_definition_id": "weld", "datum_id": f"{section_id}-plane",
                    "entities": [{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": .3}],
                    "constraints": [{"kind": "fixed", "entity_ids": ["circle"]}],
                }}},
            ])
            if holes:
                edits.append({"tool": "create_feature", "arguments": {"feature": {
                    "feature_id": f"{section_id}-hole", "name": "焊接放样端盖盲孔", "type": "hole", "depends_on": ["weld"],
                    "parameters": {"sketch_id": f"{section_id}-hole-profile", "length": .5, "reverse": True},
                }}})
    return change(client, url, project, "apply_design_changes", {
        "idempotency_key": f"weld-loft-consumers-{holes}", "changes": edits,
    })


def assert_unique_annotations(project, statuses, expected_keys):
    assert len(project["drawing_annotations"]) == 10
    assert len(statuses) == 10 and all("同版 STEP 唯一映射" in value for value in statuses.values()), statuses
    for annotation in project["drawing_annotations"]:
        name = annotation["annotation_id"].removesuffix("-position")
        assert annotation["brep_source_key"] == expected_keys[name]
        assert annotation["brep_design_version"] == project["current_version"]
        assert annotation["topology_origin"] is None
        matches = [reference for part in project["geometry"]["parts"] for reference in part["topology_refs"]
                   if reference["reference_id"] == annotation["brep_reference_id"]
                   and annotation["brep_source_key"] in reference["source_keys"]]
        assert len(matches) == 1 and matches[0]["source_status"] == "unique"


def test_weld_loft_material_changes_json_history_and_CAS_do_not_require_source_keys(loft_api):
    client, project, url, directory, _ = loft_api
    old_version = project["current_version"]
    store = client.app.state.service.store
    old_raw = store.load_raw(project["id"], old_version)
    old_step = (store.artifact_dir(project["id"], old_version) / "model.step").read_bytes()
    identities = {sketch["sketch_id"]: sketch["created_at"] for sketch in project["sketches"]}
    project = update_sections(client, url, project, 10)
    assert project["current_version"] == old_version + 1
    assert {sketch["sketch_id"]: sketch["created_at"] for sketch in project["sketches"]} == identities
    material(client, project, directory, "resized")
    before = snapshot(client, project)
    response = client.post(f"{url}/tools", json={"tool": "update_feature_parameters", "expected_version": old_version,
                          "arguments": {"feature_id": "weld", "parameters": {"ruled": False}}})
    assert_rejected(client, project, before, response, 409)
    response = client.post("/api/v1/projects/imports/json", json=exported_document(client, project))
    assert response.status_code == 200, response.text
    imported = response.json()
    material(client, imported, directory, "json")
    historical = client.get(f"{url}/versions/{old_version}")
    assert historical.status_code == 200, historical.text
    material(client, historical.json(), directory, "historical")
    assert client.get(f"{url}/export/step?version={old_version}").content == old_step
    assert store.load_raw(project["id"], old_version) == old_raw


def test_weld_loft_public_caps_and_eight_station_boundaries_are_unique(loft_api):
    _, project, _, directory, _ = loft_api
    selected = sources(project, directory, "catalogue")
    assert len(selected) == 10
    for name, (_, reference) in selected.items():
        if name.endswith("-cap"):
            assert reference["geometry_type"] == "PLANE"
            assert reference["normal"] == ([0, 0, -1] if name.startswith("section0") else [0, 0, 1])


def test_weld_loft_cap_holes_edge_annotations_json_unique_history_and_CAS(loft_api):
    client, project, url, directory, _ = loft_api
    project = bind_consumers(client, url, project, directory, holes=True)
    expected_keys = {name: key for name, _, key in expected_sources(project)}
    _, _, statuses = material(client, project, directory, "initial", holes=True)
    assert_unique_annotations(project, statuses, expected_keys)
    assert_http_pdf(client, url, project, directory / "initial.pdf")
    old_version = project["current_version"]
    store = client.app.state.service.store
    old_raw = store.load_raw(project["id"], old_version)
    old_bytes = {str(path): path.read_bytes() for path in store.artifact_dir(project["id"], old_version).rglob("*") if path.is_file()}
    project = update_sections(client, url, project, 10)
    assert project["current_version"] == old_version + 1
    _, _, statuses = material(client, project, directory, "resized", holes=True)
    assert_unique_annotations(project, statuses, expected_keys)
    assert_http_pdf(client, url, project, directory / "resized.pdf")
    before = snapshot(client, project)
    response = client.post(f"{url}/tools", json={"tool": "update_feature_parameters", "expected_version": old_version,
                          "arguments": {"feature_id": "weld", "parameters": {"ruled": False}}})
    assert_rejected(client, project, before, response, 409)
    response = client.post("/api/v1/projects/imports/json", json=exported_document(client, project))
    assert response.status_code == 200, response.text
    imported = response.json()
    assert imported["id"] != project["id"] and imported["current_version"] == 1
    _, _, statuses = material(client, imported, directory, "json", holes=True)
    assert_unique_annotations(imported, statuses, expected_keys)
    save_json(directory / "json-unique-project.json", imported)
    imported_url = f"/api/v1/projects/{imported['id']}"
    assert_http_pdf(client, imported_url, imported, directory / "json.pdf")
    imported = update_sections(client, imported_url, imported, 12)
    _, _, statuses = material(client, imported, directory, "json-edited", holes=True)
    assert_unique_annotations(imported, statuses, expected_keys)
    historical = client.get(f"{url}/versions/{old_version}")
    assert historical.status_code == 200, historical.text
    _, _, statuses = material(client, historical.json(), directory, "historical", holes=True)
    assert_unique_annotations(historical.json(), statuses, expected_keys)
    assert_http_pdf(client, url, historical.json(), directory / "historical.pdf")
    assert store.load_raw(project["id"], old_version) == old_raw
    assert {str(path): path.read_bytes() for path in store.artifact_dir(project["id"], old_version).rglob("*") if path.is_file()} == old_bytes


@pytest.mark.parametrize("section_id", ["section0", "section1"])
def test_weld_loft_section_recreation_invalidates_only_unused_own_cap_and_boundaries(loft_api, section_id):
    client, project, url, directory, _ = loft_api
    project = bind_consumers(client, url, project, directory, holes=False)
    old_annotations = {item["annotation_id"]: copy.deepcopy(item) for item in project["drawing_annotations"]}
    old_datums = {datum["datum_id"]: copy.deepcopy(datum) for definition in project["part_definitions"] for datum in definition["datums"]}
    old_keys = {name: key for name, _, key in expected_sources(project)}
    store = client.app.state.service.store
    old_raw = store.load_raw(project["id"], project["current_version"])
    old_bytes = (store.artifact_dir(project["id"], project["current_version"]) / "model.step").read_bytes()
    document = exported_document(client, project)
    next(sketch for sketch in document["project"]["sketches"] if sketch["sketch_id"] == section_id)["created_at"] = "2026-11-04T07:00:00Z"
    for cycle in [1, 2]:
        response = client.post("/api/v1/projects/imports/json", json=document)
        assert response.status_code == 200, response.text
        imported = response.json()
        assert imported["current_version"] == 1
        _, _, statuses = material(client, imported, directory, f"missing-{section_id}-{cycle}")
        datums = {datum["datum_id"]: datum for definition in imported["part_definitions"] for datum in definition["datums"]}
        assert datums[f"{section_id}-plane"]["status"] == "invalid"
        assert "missing" in datums[f"{section_id}-plane"]["invalid_reason"]
        assert datums[f"{section_id}-plane"]["pose"] == old_datums[f"{section_id}-plane"]["pose"]
        other = "section1" if section_id == "section0" else "section0"
        assert datums[f"{other}-plane"]["status"] == "valid"
        for annotation in imported["drawing_annotations"]:
            old = old_annotations[annotation["annotation_id"]]
            if annotation["annotation_id"].startswith(section_id):
                assert annotation["topology_origin"] == {"project_id": project["id"], "design_version": project["current_version"]}
                for key in ["brep_reference_id", "brep_design_version", "brep_source_key"]:
                    assert annotation[key] == old[key]
                assert "仅来源索引：外部来源项目" in statuses[annotation["annotation_id"]]
            else:
                assert annotation["topology_origin"] is None and annotation["brep_design_version"] == 1
                assert annotation["brep_source_key"] == old["brep_source_key"]
                assert "同版 STEP 唯一映射" in statuses[annotation["annotation_id"]]
        current_keys = {name: key for name, _, key in expected_sources(imported)}
        assert all((current_keys[name] != key) == name.startswith(section_id) for name, key in old_keys.items())
        save_json(directory / f"missing-{section_id}-{cycle}-project.json", imported)
        imported_url = f"/api/v1/projects/{imported['id']}"
        pdf_path = directory / f"missing-{section_id}-{cycle}.pdf"
        current_annotations = [annotation for annotation in imported["drawing_annotations"] if annotation["topology_origin"] is None]
        assert_http_pdf(client, imported_url, {**imported, "drawing_annotations": current_annotations}, pdf_path)
        text = subprocess.run(["pdftotext", "-layout", str(pdf_path), "-"],
                              check=True, capture_output=True, text=True, timeout=30).stdout
        assert text.count("目标参考坐标") == 5
        assert text.count("仅来源索引：") == 5 and text.count("· 外部来源项目") == 5
        assert project["id"] in text and f"v{project['current_version']}" in text
        document = exported_document(client, imported)
    assert store.load_raw(project["id"], project["current_version"]) == old_raw
    assert (store.artifact_dir(project["id"], project["current_version"]) / "model.step").read_bytes() == old_bytes


@pytest.mark.parametrize("section_id", ["section0", "section1"])
def test_weld_loft_consumed_section_recreation_JSON_rejects_atomically(loft_api, section_id):
    client, project, url, directory, _ = loft_api
    project = bind_consumers(client, url, project, directory, holes=True)
    material(client, project, directory, "accepted", holes=True)
    document = exported_document(client, project)
    next(sketch for sketch in document["project"]["sketches"] if sketch["sketch_id"] == section_id)["created_at"] = "2026-11-04T07:00:00Z"
    before = snapshot(client, project)
    response = client.post("/api/v1/projects/imports/json", json=document)
    assert_rejected(client, project, before, response)
    save_json(directory / f"consumed-{section_id}-rejection.json", {"http_status": response.status_code,
              "detail": response.json(), "project_versions_artifacts_unchanged": True})


def test_weld_loft_unique_boundaries_do_not_grant_named_endpoint_point_datums(loft_api):
    client, project, url, directory, _ = loft_api
    selected = sources(project, directory, "endpoint-parents")
    before = snapshot(client, project)
    rejections = []
    for name, (part, edge) in selected.items():
        if edge["kind"] != "edge":
            continue
        assert len(edge["derived_points"]) == 2
        for point in edge["derived_points"]:
            assert point["source_status"] != "unique" and not point.get("endpoint_source_key")
            args = edge_datum(project, part, edge, point, datum_id="unsafe-endpoint")
            args["definition_id"] = "weld"
            response = client.post(f"{url}/tools", json={"tool": "create_datum", "expected_version": project["current_version"], "arguments": args})
            assert_rejected(client, project, before, response)
            rejections.append({"name": name, "point": point, "HTTP_status": response.status_code,
                               "detail": response.json(), "project_versions_artifacts_unchanged": True})
    assert len(rejections) == 16
    save_json(directory / "all-boundary-endpoint-rejections.json", rejections)


def test_weld_loft_invalid_section_and_ambiguous_track_consumers_reject_atomically(loft_api):
    client, project, url, directory, _ = loft_api
    before = snapshot(client, project)
    invalid = copy.deepcopy(next(sketch for sketch in project["sketches"] if sketch["sketch_id"] == "section1"))
    invalid["entities"] = [entity for entity in invalid["entities"] if entity["entity_id"] != "line3"]
    invalid["constraints"] = [constraint for constraint in invalid["constraints"] if "line3" not in constraint["entity_ids"]]
    response = client.post(f"{url}/tools", json={"tool": "update_sketch", "expected_version": project["current_version"],
                          "arguments": {"sketch": invalid}})
    assert_rejected(client, project, before, response)
    assert response.json()["detail"]["code"] == "geometry_failure", response.text
    save_json(directory / "invalid-section-rejection.json", {
        "HTTP_status": response.status_code, "detail": response.json(), "project_versions_artifacts_unchanged": True,
    })
    tracks = [(part, edge) for part in project["geometry"]["parts"] for edge in part["topology_refs"]
              if edge["kind"] == "edge" and edge["source_status"] == "ambiguous"]
    save_json(directory / "ambiguous-track-catalogue.json", [edge for _, edge in tracks])
    assert len(tracks) == 4 and all(edge["source_keys"] and edge["selectable"] for _, edge in tracks), tracks
    rejections = []
    for index, (part, edge) in enumerate(tracks):
        assert edge["derived_points"]
        args = edge_datum(project, part, edge, edge["derived_points"][0], datum_id=f"unsafe-track-{index}")
        args["definition_id"] = "weld"
        args["datum"]["topology_source"]["source_key"] = edge["source_keys"][0]
        args["datum"]["topology_source"]["endpoint_source_key"] = edge["source_keys"][0]
        annotation = {**face_annotation(project, part, edge), "annotation_id": f"unsafe-track-{index}"}
        for tool, arguments in [("create_datum", args), ("add_drawing_annotation", {"annotation": annotation})]:
            response = client.post(f"{url}/tools", json={"tool": tool, "expected_version": project["current_version"],
                                   "arguments": arguments})
            assert_rejected(client, project, before, response)
            assert response.json()["detail"]["code"] == "ambiguous_brep_source", response.text
            rejections.append({"tool": tool, "reference": edge, "arguments": arguments,
                               "HTTP_status": response.status_code, "detail": response.json(),
                               "project_versions_artifacts_unchanged": True})
    save_json(directory / "ambiguous-track-consumer-rejections.json", rejections)
