"""Restricted shared-arc/open two-LINE weld sweep consumers use real STEP material."""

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
from test_coincident_sketch_topology import SURVIVING, shared_arc_sketch
from test_json_topology_origin import exported_document
from test_shared_wire_feature_topology import sweep_path
from test_solver_weld_consumers import downloaded_shape
from test_solver_weld_loft_references import assert_rejected, edge_datum, save_json, snapshot
from test_solver_weld_references import GAP, expected_sources, inputs, legacy_shape
from test_topology_references import change, face_annotation, face_datum


def specs(project, joint=False):
    if not joint:
        names = ["start-cap", "end-cap", *[
            f"{entity}-{path}-side" for entity in SURVIVING for path in ("trajectory", "continuation")]]
        return [(name, kind, key, "unique") for name, (kind, key) in zip(names, expected_sources("sweep", project))]
    root = next(feature for feature in project["features"] if feature["feature_id"] == "weld")
    sketches = {sketch["sketch_id"]: sketch for sketch in project["sketches"]}
    origin = ["sweep", "weld", "profile", "path", [root["created_at"], *[
        sketches[name]["created_at"] for name in ("profile", "path")]]]
    return [(entity, "edge", topology.source_key(*origin, "entity", entity, "path_vertex",
                                                ["continuation", "trajectory"]), "ambiguous") for entity in SURVIVING]


def references(project, directory, label, joint=False, merged_chords=False):
    checks, selected = [], {}
    for name, kind, key, status in specs(project, joint):
        if merged_chords and name.startswith("chord-a-"):
            status = "ambiguous"
        matches = [(part, ref) for part in project["geometry"]["parts"] for ref in part["topology_refs"]
                   if ref["kind"] == kind and key in ref["source_keys"]]
        checks.append({"name": name, "kind": kind, "source_key": key, "required_status": status,
                       "matches": [ref for _, ref in matches]})
        selected[name] = matches
    save_json(directory / f"{label}-source-checks.json", checks)
    for check in checks:
        assert len(check["matches"]) == 1, check
        ref = check["matches"][0]
        assert ref["source_status"] == check["required_status"] and ref["selectable"], check
        if not merged_chords or not check["name"].startswith("chord-a-"):
            assert ref["source_keys"] == [check["source_key"]], check
    if merged_chords:
        chord_keys = {key for name, _, key, _ in specs(project) if name.startswith("chord-a-")}
        chords = [selected[name][0][1] for name in selected if name.startswith("chord-a-")]
        assert len(chords) == 2 and chords[0]["reference_id"] == chords[1]["reference_id"]
        assert all(set(ref["source_keys"]) == chord_keys for ref in chords)
    return {name: matches[0] for name, matches in selected.items()}


def material(client, project, directory, label, holes=False):
    sketches = {sketch["sketch_id"]: sketch for sketch in project["sketches"]}
    legacy, identities = legacy_shape("sweep", [copy.deepcopy(sketches[name]) for name in ("profile", "path")])
    base_path = directory / f"{label}-legacy-base.step"
    cq.exporters.export(legacy, str(base_path))
    independent = cq.importers.importStep(str(base_path)).val()
    assert independent.isValid() and len(independent.Solids()) == 1
    datums = {datum["datum_id"]: datum for definition in project["part_definitions"] for datum in definition["datums"]}
    canonical_record = None
    # The old shared native shape contains duplicate membranes; its real STEP is the material anchor.
    if holes:
        canonical = independent.fuse(independent.copy()).clean()
        canonical_difference = [canonical.cut(independent).Volume(), independent.cut(canonical).Volume()]
        assert canonical.isValid() and len(canonical.Solids()) == 1
        assert max(abs(value) for value in canonical_difference) < 1e-6, canonical_difference
        canonical_record = {"original_STEP_face_count": len(independent.Faces()),
                            "canonical_face_count": len(canonical.Faces()),
                            "bidirectional_difference_mm3": canonical_difference}
        independent = canonical
        for role, direction in (("start", (0, 0, 1)), ("end", (0, 0, -1))):
            point = datums[f"{role}-plane"]["pose"]["translation_mm"]
            independent = independent.cut(cq.Solid.makeCylinder(.3, .5, cq.Vector(*point), cq.Vector(*direction)))
    independent_path = directory / f"{label}-independent.step"
    cq.exporters.export(independent, str(independent_path))
    expected = cq.importers.importStep(str(independent_path)).val()
    path, actual = downloaded_shape(client, project, directory, label)
    differences = [actual.cut(expected).Volume(), expected.cut(actual).Volume()]
    assert expected.isValid() and len(expected.Solids()) == 1
    assert max(abs(value) for value in differences) < 1e-6, differences
    assert project["geometry"]["design_version"] == project["current_version"]
    pages, statuses = _step_dimension_annotations(project, actual)
    save_json(directory / f"{label}-material.json", {
        "version": project["current_version"], "volume_mm3": actual.Volume(),
        "independent_STEP_volume_mm3": expected.Volume(), "STEP_bidirectional_difference_mm3": differences,
        "product_STEP_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "legacy_base_STEP_sha256": hashlib.sha256(base_path.read_bytes()).hexdigest(),
        "independent_STEP_sha256": hashlib.sha256(independent_path.read_bytes()).hexdigest(),
        "valid": True, "solid_count": 1, "solver_inputs": identities,
        "legacy_material_canonicalization": canonical_record,
        "datums": datums, "drawing_statuses": statuses, "drawing_page_count": len(pages),
    })
    return path, actual, statuses


@pytest.fixture
def sweep_api(tmp_path):
    sketches, root = inputs("sweep")
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        response = client.post("/api/v1/projects", json={"template_id": "blank"})
        assert response.status_code == 200, response.text
        project = response.json()
        url = f"/api/v1/projects/{project['id']}"
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "weld-sweep-root", "changes": [
                *[{"tool": "create_sketch", "arguments": {"sketch": sketch}} for sketch in sketches],
                {"tool": "create_feature", "arguments": {"feature": root}},
            ],
        })
        material(client, project, tmp_path, "root")
        save_json(tmp_path / "root-public-project.json", project)
        yield client, project, url, tmp_path


def update_dimensions(client, url, project, radius=6, length=10):
    raw = [shared_arc_sketch(radius), sweep_path("elbow", length)]
    raw[1]["entities"][0]["end"][1] -= GAP
    edits = []
    for sketch in raw:
        existing = copy.deepcopy(next(item for item in project["sketches"] if item["sketch_id"] == sketch["sketch_id"]))
        existing["entities"], existing["constraints"] = sketch["entities"], sketch["constraints"]
        edits.append({"tool": "update_sketch", "arguments": {"sketch": existing}})
    return change(client, url, project, "apply_design_changes", {
        "idempotency_key": f"weld-sweep-dimensions-{radius}-{length}", "changes": edits,
    })


def bind_consumers(client, url, project, directory, holes):
    selected = references(project, directory, "before-bind")
    changes = []
    for name, (part, ref) in selected.items():
        annotation = {**face_annotation(project, part, ref), "annotation_id": f"{name}-position"}
        changes.append({"tool": "add_drawing_annotation", "arguments": {"annotation": annotation}})
        if not name.endswith("-cap"):
            continue
        role = name[:-4]
        assert ref["geometry_type"] == "PLANE"
        assert ref["normal"] == ([0, 0, -1] if role == "start" else [0, 0, 1])
        arguments = face_datum(project, part, ref, [1, 0, 0, 0] if role == "start" else [0, 0, 0, 1])
        arguments["definition_id"] = "weld"
        arguments["datum"]["datum_id"] = f"{role}-plane"
        changes.extend([
            {"tool": "create_datum", "arguments": arguments},
            {"tool": "create_sketch", "arguments": {"sketch": {
                "sketch_id": f"{role}-hole-profile", "name": "焊接扫掠端面浅孔", "plane": "XY", "origin": [0, 0, 0],
                "datum_definition_id": "weld", "datum_id": f"{role}-plane",
                "entities": [{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": .3}],
                "constraints": [{"kind": "fixed", "entity_ids": ["circle"]}],
            }}},
        ])
        if holes:
            changes.append({"tool": "create_feature", "arguments": {"feature": {
                "feature_id": f"{role}-hole", "name": "焊接扫掠端盖盲孔", "type": "hole", "depends_on": ["weld"],
                "parameters": {"sketch_id": f"{role}-hole-profile", "length": .5, "reverse": True},
            }}})
    return change(client, url, project, "apply_design_changes", {
        "idempotency_key": f"weld-sweep-consumers-{holes}", "changes": changes,
    })


def assert_consumers(project, actual, statuses, keys, directory, label, foreign_origin=None):
    selected = references(project, directory, label, merged_chords=True)
    original_caps = {item["name"]: item["matches"][0]["point_mm"]
                     for item in json.loads((directory / "before-bind-source-checks.json").read_text())
                     if item["name"] in ("start-cap", "end-cap")}
    assert len(project["drawing_annotations"]) == len(statuses) == 10
    for annotation in project["drawing_annotations"]:
        name = annotation["annotation_id"].removesuffix("-position")
        assert annotation["brep_source_key"] == keys[name]
        if name.startswith("chord-a-"):
            assert "仅来源索引：" in statuses[annotation["annotation_id"]]
            assert annotation["topology_origin"] == foreign_origin
            continue
        assert "同版 STEP 唯一映射" in statuses[annotation["annotation_id"]], statuses
        assert annotation["brep_design_version"] == project["current_version"] and annotation["topology_origin"] is None
        assert annotation["brep_reference_id"] == selected[name][1]["reference_id"]
    datums = {datum["datum_id"]: datum for definition in project["part_definitions"] for datum in definition["datums"]}
    for role in ("start", "end"):
        datum = datums[f"{role}-plane"]
        assert datum["status"] == "valid" and datum["topology_source"]["source_key"] == keys[f"{role}-cap"]
        assert datum["topology_source"]["design_version"] == project["current_version"]
        point = selected[f"{role}-cap"][1]["point_mm"]
        # Keep the authored in-plane origin; source-plane recovery follows only normal offsets.
        assert datum["pose"]["translation_mm"] == pytest.approx([*original_caps[f"{role}-cap"][:2], point[2]], abs=1e-6)
        report = next(item for item in project["geometry"]["sketch_reports"] if item["sketch_id"] == f"{role}-hole-profile")
        assert report["plane_frame"]["origin_mm"] == pytest.approx(datum["pose"]["translation_mm"], abs=1e-6)
        assert report["plane_frame"]["normal"] == pytest.approx([0, 0, -1] if role == "start" else [0, 0, 1], abs=1e-6)
    cylinders = [face for face in actual.Faces() if face.geomType() == "CYLINDER"
                 and abs(face._geomAdaptor().Cylinder().Radius() - .3) < 1e-6]
    assert len(cylinders) == 2


def http_pdf(client, project, directory, label, positions):
    response = client.get(f"/api/v1/projects/{project['id']}/export/pdf?version={project['current_version']}")
    assert response.status_code == 200 and response.content.startswith(b"%PDF-"), response.text
    path = directory / f"{label}.pdf"
    path.write_bytes(response.content)
    text = subprocess.run(["pdftotext", "-layout", str(path), "-"], check=True,
                          capture_output=True, text=True, timeout=30).stdout
    (directory / f"{label}-pdf.txt").write_text(text)
    assert text.count("目标参考坐标") == positions
    step = client.app.state.service.store.artifact_dir(project["id"], project["current_version"]) / "model.step"
    assert hashlib.sha256(step.read_bytes()).hexdigest() in text
    if positions:
        for annotation in project["drawing_annotations"]:
            if annotation["topology_origin"] is not None or annotation["brep_design_version"] != project["current_version"]:
                continue
            assert annotation["brep_reference_id"] in text
            ref = next(ref for part in project["geometry"]["parts"] for ref in part["topology_refs"]
                       if ref["reference_id"] == annotation["brep_reference_id"])
            assert all(f"{axis} {value:.3f}" in text for axis, value in zip("XYZ", ref["point_mm"]))
    return text


def rejected(client, project, before, response, directory, label, status=422, code="geometry_failure"):
    assert_rejected(client, project, before, response, status)
    assert response.json()["detail"]["code"] == code, response.text
    save_json(directory / f"{label}-rejection.json", {
        "HTTP_status": response.status_code, "detail": response.json(), "project_versions_artifacts_unchanged": True,
    })


def creation_document(client, project, identity):
    document = exported_document(client, project)
    collection = document["project"]["features" if identity == "feature" else "sketches"]
    field, identifier = ("feature_id", "weld") if identity == "feature" else ("sketch_id", identity)
    next(item for item in collection if item[field] == identifier)["created_at"] = "2026-11-05T06:00:00Z"
    return document


def test_weld_sweep_real_material_parameters_continuous_JSON_history_and_CAS_without_sources(sweep_api):
    client, project, url, directory = sweep_api
    old_version, store = project["current_version"], client.app.state.service.store
    old_raw = store.load_raw(project["id"], old_version)
    old_bytes = {str(path): path.read_bytes() for path in store.artifact_dir(project["id"], old_version).rglob("*") if path.is_file()}
    project = update_dimensions(client, url, project)
    material(client, project, directory, "resized")
    before = snapshot(client, project)
    response = client.post(f"{url}/tools", json={"tool": "update_feature_parameters", "expected_version": old_version,
                          "arguments": {"feature_id": "weld", "parameters": {"operation": "add"}}})
    rejected(client, project, before, response, directory, "CAS", 409, "version_conflict")
    for cycle in (1, 2):
        response = client.post("/api/v1/projects/imports/json", json=exported_document(client, project))
        assert response.status_code == 200, response.text
        imported = response.json()
        assert imported["id"] != project["id"] and imported["current_version"] == 1
        material(client, imported, directory, f"json-{cycle}")
        save_json(directory / f"json-{cycle}-project.json", imported)
        project = imported
    historical = client.get(f"{url}/versions/{old_version}")
    assert historical.status_code == 200, historical.text
    material(client, historical.json(), directory, "historical")
    assert store.load_raw(historical.json()["id"], old_version) == old_raw
    assert {str(path): path.read_bytes() for path in store.artifact_dir(historical.json()["id"], old_version).rglob("*") if path.is_file()} == old_bytes


def test_weld_sweep_ten_unique_cap_side_sources_and_curved_plane_rejection(sweep_api):
    client, project, url, directory = sweep_api
    selected = references(project, directory, "public")
    assert len(selected) == 10
    part, curve = selected["outer-b-trajectory-side"]
    assert curve["geometry_type"] == "CYLINDER"
    arguments = face_datum(project, part, curve)
    arguments["definition_id"] = "weld"
    before = snapshot(client, project)
    response = client.post(f"{url}/tools", json={"tool": "create_datum", "expected_version": project["current_version"],
                          "arguments": arguments})
    rejected(client, project, before, response, directory, "curved-plane", code="invalid_datum_reference")
    project = change(client, url, project, "apply_design_changes", {
        "idempotency_key": "weld-sweep-ten-position-annotations", "changes": [
            {"tool": "add_drawing_annotation", "arguments": {"annotation": {
                **face_annotation(project, part, ref), "annotation_id": f"{name}-position"}}}
            for name, (part, ref) in selected.items()],
    })
    _, _, statuses = material(client, project, directory, "ten-annotations")
    http_pdf(client, project, directory, "ten-annotations", 10)
    assert len(statuses) == 10 and all("同版 STEP 唯一映射" in value for value in statuses.values()), statuses


def test_weld_sweep_four_ambiguous_joint_stations_reject_Datum_and_drawing_atomically(sweep_api):
    client, project, url, directory = sweep_api
    stations = references(project, directory, "joint", joint=True)
    assert len(stations) == 4
    before, records = snapshot(client, project), []
    for name, (part, edge) in stations.items():
        point = next(point for point in edge["derived_points"] if point["point_role"] == "endpoint")
        arguments = edge_datum(project, part, edge, point, datum_id=f"unsafe-joint-{name}")
        arguments["definition_id"] = "weld"
        arguments["datum"]["topology_source"].update(source_key=edge["source_keys"][0], endpoint_source_key=edge["source_keys"][0])
        annotation = {**face_annotation(project, part, edge), "annotation_id": f"unsafe-joint-{name}"}
        for tool, args in (("create_datum", arguments), ("add_drawing_annotation", {"annotation": annotation})):
            response = client.post(f"{url}/tools", json={"tool": tool, "expected_version": project["current_version"], "arguments": args})
            assert_rejected(client, project, before, response)
            assert response.json()["detail"]["code"] == "ambiguous_brep_source", response.text
            records.append({"tool": tool, "arguments": args, "reference": edge, "HTTP_status": response.status_code,
                            "detail": response.json(), "project_versions_artifacts_unchanged": True})
    save_json(directory / "joint-consumer-rejections.json", records)


def test_weld_sweep_cap_Datums_two_real_holes_ten_annotations_parameters_JSON_history_CAS(sweep_api):
    client, project, url, directory = sweep_api
    project = bind_consumers(client, url, project, directory, holes=True)
    keys = {name: key for name, _, key, _ in specs(project)}
    _, actual, statuses = material(client, project, directory, "initial", holes=True)
    assert_consumers(project, actual, statuses, keys, directory, "initial")
    http_pdf(client, project, directory, "initial", 8)
    old_version, store = project["current_version"], client.app.state.service.store
    old_raw = store.load_raw(project["id"], old_version)
    old_bytes = {str(path): path.read_bytes() for path in store.artifact_dir(project["id"], old_version).rglob("*") if path.is_file()}
    project = update_dimensions(client, url, project)
    _, actual, statuses = material(client, project, directory, "resized", holes=True)
    assert_consumers(project, actual, statuses, keys, directory, "resized")
    http_pdf(client, project, directory, "resized", 8)
    before = snapshot(client, project)
    response = client.post(f"{url}/tools", json={"tool": "update_feature_parameters", "expected_version": old_version,
                          "arguments": {"feature_id": "weld", "parameters": {"operation": "add"}}})
    rejected(client, project, before, response, directory, "CAS", 409, "version_conflict")
    foreign_origin = {"project_id": project["id"], "design_version": project["current_version"]}
    for cycle in (1, 2):
        response = client.post("/api/v1/projects/imports/json", json=exported_document(client, project))
        assert response.status_code == 200, response.text
        imported = response.json()
        assert imported["id"] != project["id"] and imported["current_version"] == 1
        _, actual, statuses = material(client, imported, directory, f"json-{cycle}", holes=True)
        assert_consumers(imported, actual, statuses, keys, directory, f"json-{cycle}", foreign_origin)
        save_json(directory / f"json-{cycle}-project.json", imported)
        http_pdf(client, imported, directory, f"json-{cycle}", 8)
        project = imported
    project = update_dimensions(client, f"/api/v1/projects/{project['id']}", project, radius=7, length=12)
    _, actual, statuses = material(client, project, directory, "json-edited", holes=True)
    assert_consumers(project, actual, statuses, keys, directory, "json-edited", foreign_origin)
    historical = client.get(f"{url}/versions/{old_version}")
    assert historical.status_code == 200, historical.text
    _, actual, statuses = material(client, historical.json(), directory, "historical", holes=True)
    assert_consumers(historical.json(), actual, statuses, keys, directory, "historical")
    http_pdf(client, historical.json(), directory, "historical", 8)
    assert store.load_raw(historical.json()["id"], old_version) == old_raw
    assert {str(path): path.read_bytes() for path in store.artifact_dir(historical.json()["id"], old_version).rglob("*") if path.is_file()} == old_bytes


@pytest.mark.parametrize("identity", ["feature", "profile", "path"])
def test_weld_sweep_unused_creation_identity_continuous_JSON_preserves_foreign_source_indexes(sweep_api, identity):
    client, project, url, directory = sweep_api
    project = bind_consumers(client, url, project, directory, holes=False)
    original, before = project, snapshot(client, project)
    document = creation_document(client, project, identity)
    for cycle in (1, 2):
        response = client.post("/api/v1/projects/imports/json", json=document)
        assert response.status_code == 200, response.text
        imported = response.json()
        _, _, statuses = material(client, imported, directory, f"foreign-{identity}-{cycle}")
        datums = {datum["datum_id"]: datum for definition in imported["part_definitions"] for datum in definition["datums"]}
        old_datums = {datum["datum_id"]: datum for definition in original["part_definitions"] for datum in definition["datums"]}
        for name, datum in datums.items():
            assert datum["status"] == "invalid" and "missing" in datum["invalid_reason"]
            assert datum["pose"] == old_datums[name]["pose"]
        assert len(statuses) == 10 and all("仅来源索引：外部来源项目" in status for status in statuses.values()), statuses
        for old, annotation in zip(original["drawing_annotations"], imported["drawing_annotations"]):
            assert annotation["topology_origin"] == {"project_id": original["id"], "design_version": original["current_version"]}
            for field in ("brep_reference_id", "brep_source_key", "brep_design_version"):
                assert annotation[field] == old[field]
        text = http_pdf(client, imported, directory, f"foreign-{identity}-{cycle}", 0)
        assert text.count("仅来源索引：") == 10 and original["id"] in text and f"v{original['current_version']}" in text
        save_json(directory / f"foreign-{identity}-{cycle}-project.json", imported)
        document = exported_document(client, imported)
    current = snapshot(client, original)
    assert current["raw"] == before["raw"] and current["versions"] == before["versions"]
    assert all(current["artifacts"][name] == value for name, value in before["artifacts"].items())


@pytest.mark.parametrize("identity", ["feature", "profile", "path"])
def test_weld_sweep_consumed_creation_identity_JSON_rejects_atomically(sweep_api, identity):
    client, project, url, directory = sweep_api
    project = bind_consumers(client, url, project, directory, holes=True)
    material(client, project, directory, "accepted", holes=True)
    before = snapshot(client, project)
    response = client.post("/api/v1/projects/imports/json", json=creation_document(client, project, identity))
    rejected(client, project, before, response, directory, f"consumed-{identity}")
    assert "missing" in response.text and "hole-profile" in response.text


def test_weld_sweep_disconnected_two_LINE_path_update_rejects_geometry_atomically(sweep_api):
    client, project, url, directory = sweep_api
    invalid = copy.deepcopy(next(sketch for sketch in project["sketches"] if sketch["sketch_id"] == "path"))
    invalid["entities"][0]["end"][1] -= .5
    before = snapshot(client, project)
    response = client.post(f"{url}/tools", json={"tool": "update_sketch", "expected_version": project["current_version"],
                          "arguments": {"sketch": invalid}})
    rejected(client, project, before, response, directory, "disconnected-path")
