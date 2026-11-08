"""CAD/API acceptance of ordinary arc drafts produced by curve-boundary edits.

Intersection selection and finite-boundary filtering belong to frontend tests.
These tests prove the saved three-point arcs, material and atomic version behavior.
"""
from sketch_fixtures import authored_arc

import copy
import json
import math

import cadquery as cq
import pytest
from fastapi.testclient import TestClient

from app.cad import build_geometry
from app.main import create_app
from app.sketch_solver import _arc_dof, preview_sketch, solve_sketch
from auth_helpers import login
from test_point_datum_references import artifact_bytes
from test_sketch_points_tangent_references import blank_project, preview
from test_topology_references import change


def polar(degrees, radius=10, center=(0, 0)):
    radians = math.radians(degrees)
    return [center[0] + radius * math.cos(radians), center[1] + radius * math.sin(radians)]


def arc(start, sweep, *, entity_id="target", construction=False, center=(0, 0), radius=10):
    return authored_arc({"entity_id": entity_id, "type": "arc", "start": polar(start, radius, center),
            "through": polar(start + sweep * 0.3, radius, center), "end": polar(start + sweep, radius, center),
            "construction": construction})


def fixed(entity_id):
    return {"constraint_id": f"fixed-{entity_id}", "kind": "fixed", "entity_ids": [entity_id]}


def sector_sketch(case, plane="XY", origin=(0, 0, 0), *, edited=False):
    sweep = (90 if edited else 180) if case == "ccw" else (-60 if edited else -90)
    target = arc(0, sweep)
    boundaries = ([
        {"entity_id": "trim-circle", "type": "circle", "center": [0, 15], "radius": 5, "construction": True},
        {"entity_id": "extend-circle", "type": "circle", "center": [-15, 0], "radius": 5, "construction": True},
    ] if case == "ccw" else [
        arc(180, 90, entity_id="trim-arc", construction=True, center=(10, 0)),
        {"entity_id": "extend-circle", "type": "circle", "center": [15, 0], "radius": 5, "construction": True},
    ])
    entities = [target,
                {"entity_id": "radial-end", "type": "line", "start": target["end"], "end": [0, 0], "construction": False},
                {"entity_id": "radial-start", "type": "line", "start": [0, 0], "end": target["start"], "construction": False},
                *boundaries]
    constraints = [fixed(item["entity_id"]) for item in entities if not edited or item["entity_id"] != "target"]
    return {"sketch_id": "curve-boundary-sector", "name": "圆弧边界扇形", "plane": plane,
            "origin": list(origin), "entities": entities, "constraints": constraints}, sweep


def independent_sector(sweep, plane, origin, reverse):
    """Analytic Cylinder intersect Box/triangle; never the production CAD builder."""
    z = -4 if reverse else 0
    cylinder = cq.Solid.makeCylinder(10, 4, cq.Vector(0, 0, z))
    if abs(sweep) == 180:
        clip = cq.Solid.makeBox(20, 10, 4, cq.Vector(-10, 0 if sweep > 0 else -10, z))
    elif abs(sweep) == 90:
        clip = cq.Solid.makeBox(10, 10, 4, cq.Vector(0, 0 if sweep > 0 else -10, z))
    else:
        assert abs(sweep) == 60
        # The triangle's outer edge is 86.6 mm from the origin, beyond R10.
        points = [[0, 0], [100, 0], polar(sweep, 100)]
        clip = cq.Workplane("XY", origin=(0, 0, z)).polyline(points).close().extrude(4).val()
    reference = cylinder.intersect(clip)
    assert reference.isValid() and len(reference.Solids()) == 1
    assert reference.Volume() == pytest.approx(200 * abs(math.radians(sweep)), abs=1e-5)
    return reference.moved(cq.Plane.named(plane, origin=origin).location)


def assert_actual_arc(sketch, sweep, *, start=0, construction=False, center=(0, 0), radius=10):
    report, _, edges = solve_sketch(sketch, return_entity_edges=True)
    assert report["status"] in ("fully_constrained", "underconstrained", "overconstrained"), report
    edge = edges["target"]
    assert edge.isValid() and edge.geomType() == "CIRCLE"
    values = _arc_dof(edge)
    assert values[:3] == pytest.approx([*center, radius], abs=1e-7)
    # CadQuery's signed arc DOF increases clockwise from +Y.
    assert values[4] == pytest.approx(-math.radians(sweep), abs=1e-7)
    assert edge.Length() == pytest.approx(radius * abs(math.radians(sweep)), abs=1e-7)
    for fraction in (0, 0.2, 0.5, 0.8, 1):
        assert edge.positionAt(fraction).toTuple()[:2] == pytest.approx(
            polar(start + sweep * fraction, radius, center), abs=1e-7)
    item = next(item for item in sketch["entities"] if item["entity_id"] == "target")
    assert item["construction"] is construction


def assert_step_material(client, project, reference, download_path):
    version = project["current_version"]
    stored = client.app.state.service.store.artifact_dir(project["id"], version) / "model.step"
    response = client.get(f"/api/v1/projects/{project['id']}/export/step?version={version}")
    assert response.status_code == 200 and response.content == stored.read_bytes()
    download_path.write_bytes(response.content)
    actual = cq.importers.importStep(str(download_path)).val()
    assert actual.isValid() and len(actual.Solids()) == 1
    assert project["geometry"]["design_version"] == version
    assert project["geometry"]["exact"]["solid_count"] == 1
    assert actual.Volume() == pytest.approx(reference.Volume(), abs=1e-4)
    assert actual.Volume() == pytest.approx(project["geometry"]["exact"]["volume_mm3"], rel=1e-7)
    extra, missing = actual.cut(reference).Volume(), reference.cut(actual).Volume()
    assert extra < 1e-4 and missing < 1e-4
    box, expected = actual.BoundingBox(), reference.BoundingBox()
    bbox = [box.xmin, box.ymin, box.zmin, box.xmax, box.ymax, box.zmax]
    assert bbox == pytest.approx([expected.xmin, expected.ymin, expected.zmin,
                                expected.xmax, expected.ymax, expected.zmax], abs=1e-5)
    download_path.with_suffix(".material.json").write_text(json.dumps({
        "design_version": version, "solid_count": 1, "volume_mm3": actual.Volume(), "bbox_mm": bbox,
        "actual_minus_reference_mm3": extra, "reference_minus_actual_mm3": missing,
        "reference": "independent R10 Cylinder intersect analytic Box/sector triangle, extrude4",
    }, indent=2) + "\n")
    return stored


@pytest.mark.parametrize("source_sweep,edited_sweep", [(90, 270), (-90, -270), (270, 180), (-270, -180)])
@pytest.mark.parametrize("construction", [False, True])
def test_actual_directed_minor_major_source_and_edited_arcs_preserve_support_and_identity(source_sweep, edited_sweep, construction):
    source = {"sketch_id": "directed", "name": "有向圆弧", "entities": [arc(23, source_sweep, construction=construction)], "constraints": []}
    original = copy.deepcopy(source)
    normalized = preview_sketch({"sketch": source, "source_version": 7})
    assert source == original and normalized["source_version"] == 7
    assert normalized["report"]["status"] == "underconstrained"
    assert normalized["report"]["degrees_of_freedom"] == 5
    assert normalized["report"]["closed_wire_count"] == 0
    assert normalized["report"]["wire_count"] == (0 if construction else 1)
    assert_actual_arc(source, source_sweep, start=23, construction=construction)
    source["entities"] = normalized["entities"]
    assert_actual_arc(source, source_sweep, start=23, construction=construction)
    assert source["entities"][0]["through"] != original["entities"][0]["through"]
    edited = copy.deepcopy(source)
    edited["entities"][0] = arc(23, edited_sweep, construction=construction)
    solved = preview_sketch({"sketch": edited, "source_version": 7})
    edited["entities"] = solved["entities"]
    assert_actual_arc(edited, edited_sweep, start=23, construction=construction)
    assert edited["entities"][0]["entity_id"] == source["entities"][0]["entity_id"] == "target"


@pytest.mark.parametrize("case,plane,reverse", [("ccw", "XY", False), ("ccw", "XZ", True), ("ccw", "YZ", False),
                                               ("cw", "XY", True), ("cw", "XZ", False), ("cw", "YZ", True)])
def test_curve_boundary_arc_results_real_step_plane_reverse_origin_preview_save_json_history_and_cas(tmp_path, case, plane, reverse):
    origin = [7, -11, 13]
    source, source_sweep = sector_sketch(case, plane, origin)
    with TestClient(create_app(tmp_path / "store", build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        store = client.app.state.service.store
        initial_raw, initial_versions = store.load_raw(project["id"]), store.versions(project["id"])
        solved = preview(client, url, project, source)
        assert solved["source_version"] == project["current_version"]
        assert solved["report"]["status"] == "fully_constrained"
        assert solved["report"]["closed_wire_count"] == solved["report"]["wire_count"] == 1
        assert store.load_raw(project["id"]) == initial_raw and store.versions(project["id"]) == initial_versions
        source["entities"] = solved["entities"]
        assert_actual_arc(source, source_sweep)
        project = change(client, url, project, "apply_design_changes", {"idempotency_key": "arc-sector", "changes": [
            {"tool": "create_sketch", "arguments": {"sketch": source}},
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": "arc-solid", "name": "圆弧扇形拉伸", "type": "extrude",
                "parameters": {"sketch_id": source["sketch_id"], "length": 4, "reverse": reverse}, "depends_on": []}}},
        ]})
        assert project["current_version"] == 2
        old_path = assert_step_material(client, project, independent_sector(source_sweep, plane, origin, reverse), tmp_path / "source.step")
        old_version, old_raw, old_files = project["current_version"], store.load_raw(project["id"]), artifact_bytes(store, project)
        saved_source = copy.deepcopy(project["sketches"][0])
        edited, edited_sweep = sector_sketch(case, plane, origin, edited=True)
        edited["created_at"] = saved_source["created_at"]
        edited["entities"][3:] = copy.deepcopy(saved_source["entities"][3:])
        solved = preview(client, url, project, edited)
        assert solved["source_version"] == old_version and solved["report"]["status"] == "underconstrained"
        assert solved["report"]["degrees_of_freedom"] == 5
        assert solved["report"]["closed_wire_count"] == solved["report"]["wire_count"] == 1
        assert store.load_raw(project["id"]) == old_raw and artifact_bytes(store, project) == old_files
        edited["entities"] = solved["entities"]
        assert_actual_arc(edited, edited_sweep)
        project = change(client, url, project, "update_sketch", {"sketch": edited})
        assert project["current_version"] == 3
        saved = project["sketches"][0]
        assert saved["created_at"] == saved_source["created_at"]
        assert [(item["entity_id"], item["construction"]) for item in saved["entities"]] == [
            (item["entity_id"], item["construction"]) for item in saved_source["entities"]]
        for current, previous in zip(saved["entities"][3:], saved_source["entities"][3:]):
            assert current.keys() == previous.keys()
            for key in current:
                if key in ("start", "through", "end", "center", "radius"):
                    assert current[key] == pytest.approx(previous[key], abs=1e-7)
                else:
                    assert current[key] == previous[key]
        if case == "cw":
            boundary = {**saved["entities"][3], "entity_id": "target"}
            assert_actual_arc({"entities": [boundary], "constraints": [], "sketch_id": "boundary", "name": "有限边界"},
                              90, start=180, construction=True, center=(10, 0))
        assert all(item["constraint_id"] != "fixed-target" for item in saved["constraints"])
        assert client.get(url).json()["sketches"][0] == saved
        reference = independent_sector(edited_sweep, plane, origin, reverse)
        assert_step_material(client, project, reference, tmp_path / "edited.step")
        assert store.load_raw(project["id"], old_version) == old_raw
        historical = client.get(f"{url}/versions/{old_version}")
        assert historical.status_code == 200 and historical.json()["sketches"][0] == saved_source
        assert artifact_bytes(store, historical.json()) == old_files
        old_download = client.get(f"{url}/export/step?version={old_version}")
        assert old_download.status_code == 200 and old_download.content == old_path.read_bytes() == old_files["model.step"]
        exported = client.get(f"{url}/export/json?version={project['current_version']}")
        assert exported.status_code == 200, exported.text
        imported_response = client.post("/api/v1/projects/imports/json", json=exported.json())
        assert imported_response.status_code == 200, imported_response.text
        imported = imported_response.json()
        assert imported["id"] != project["id"] and imported["current_version"] == 1
        assert imported["sketches"][0] == saved
        assert_step_material(client, imported, reference, tmp_path / "imported.step")
        raw, versions, files = store.load_raw(project["id"]), store.versions(project["id"]), artifact_bytes(store, project)
        for tool in ("preview_sketch", "update_sketch"):
            rejected = client.post(url + "/tools", json={"tool": tool, "expected_version": old_version, "arguments": {"sketch": edited}})
            assert rejected.status_code == 409 and rejected.json()["detail"]["code"] == "version_conflict"
            assert store.load_raw(project["id"]) == raw and store.versions(project["id"]) == versions
            assert artifact_bytes(store, project) == files


def test_arc_invalid_degenerate_overcoordinate_conflicting_and_open_updates_preserve_all_version_artifacts(tmp_path):
    source, _ = sector_sketch("ccw", edited=True)
    with TestClient(create_app(tmp_path / "store", build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        project = change(client, url, project, "apply_design_changes", {"idempotency_key": "protected-sector", "changes": [
            {"tool": "create_sketch", "arguments": {"sketch": source}},
            {"tool": "create_feature", "arguments": {"feature": {"feature_id": "arc-solid", "name": "失败保护扇形", "type": "extrude",
                "parameters": {"sketch_id": source["sketch_id"], "length": 4}, "depends_on": []}}},
        ]})
        store = client.app.state.service.store
        raw, versions, files = store.load_raw(project["id"]), store.versions(project["id"]), artifact_bytes(store, project)
        assert files["model.step"]
        invalids = []
        for through in ([10, 0], [5, 5], [5, 5 + 1e-11], [10000.01, 0]):
            draft = copy.deepcopy(source)
            draft["entities"][0]["through"] = through
            invalids.append(draft)
        bad_boundary = copy.deepcopy(source)
        bad_boundary["entities"][3]["radius"] = 0
        invalids.append(bad_boundary)
        missing_reference = copy.deepcopy(source)
        missing_reference["constraints"][0]["entity_ids"] = ["missing"]
        invalids.append(missing_reference)
        contradictory = copy.deepcopy(source)
        contradictory["constraints"] += [fixed("target"), {"constraint_id": "wrong-radius", "kind": "radius", "entity_ids": ["target"], "value": 15}]
        failed_preview = preview(client, url, project, contradictory)
        assert failed_preview["report"]["status"] == "contradictory" and failed_preview["entities"] == []
        invalids.append(contradictory)
        open_profile = copy.deepcopy(source)
        open_profile["entities"][0]["construction"] = True
        invalids.append(open_profile)
        for draft in invalids:
            rejected = client.post(url + "/tools", json={"tool": "update_sketch", "expected_version": project["current_version"], "arguments": {"sketch": draft}})
            assert rejected.status_code == 422, rejected.text
            assert store.load_raw(project["id"]) == raw and store.versions(project["id"]) == versions
            assert artifact_bytes(store, project) == files
        batch = client.post(url + "/tools", json={"tool": "apply_design_changes", "expected_version": project["current_version"], "arguments": {
            "idempotency_key": "invalid-arc-batch", "changes": [
                {"tool": "update_sketch", "arguments": {"sketch": open_profile}},
                {"tool": "update_feature_parameters", "arguments": {"feature_id": "arc-solid", "parameters": {"length": 99}}},
            ]}})
        assert batch.status_code == 422, batch.text
        assert store.load_raw(project["id"]) == raw and store.versions(project["id"]) == versions
        assert artifact_bytes(store, project) == files


def test_removing_arc_constraint_with_surviving_drawing_annotation_rejects_atomically(tmp_path):
    with TestClient(create_app(tmp_path / "store", build=build_geometry)) as client:
        login(client)
        # A targeted CNC profile annotation uses a physical imported part.
        source_path = tmp_path / "annotation-stock.step"
        cq.exporters.export(cq.Solid.makeBox(20, 20, 6), str(source_path))
        imported = client.post("/api/v1/projects/imports/step", params={"filename": "annotation-stock.step", "unit": "MM"},
                               content=source_path.read_bytes(), headers={"Content-Type": "application/step"})
        assert imported.status_code == 200, imported.text
        project = imported.json()
        url = f"/api/v1/projects/{project['id']}"
        definition_id = next(item["definition_id"] for item in project["part_definitions"] if item["source_has_geometry"])
        materials = client.get("/api/v1/catalog/materials")
        assert materials.status_code == 200, materials.text
        material = next(item for item in materials.json() if item["process"] == "cnc")
        project = change(client, url, project, "update_part_manufacturing", {"definition_id": definition_id, "material_id": material["material_id"]})
        sketch = {"sketch_id": "arc-profile", "name": "圆弧标注轮廓", "plane": "XY", "entities": [
            authored_arc({"entity_id": "arc", "type": "arc", "start": [13, 10], "through": [10, 13], "end": [7, 10]}),
            {"entity_id": "chord", "type": "line", "start": [7, 10], "end": [13, 10]}], "constraints": [
            {"constraint_id": "radius", "kind": "radius", "entity_ids": ["arc"], "value": 3},
            {"constraint_id": "join-a", "kind": "coincident", "entity_ids": ["arc", "chord"]},
            {"constraint_id": "join-b", "kind": "coincident", "entity_ids": ["chord", "arc"]}]}
        project = change(client, url, project, "apply_design_changes", {"idempotency_key": "annotated-arc-cut", "changes": [
            {"tool": "create_sketch", "arguments": {"sketch": sketch}},
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": "arc-cut", "name": "圆弧标注切削", "type": "cut", "target_definition_id": definition_id,
                "parameters": {"sketch_id": "arc-profile", "length": 6}, "depends_on": []}}},
        ]})
        project = change(client, url, project, "add_drawing_annotation", {"annotation": {
            "annotation_id": "arc-radius-tolerance", "sketch_id": "arc-profile", "constraint_id": "radius",
            "kind": "linear", "value": 0.1, "source_kind": "user_instruction", "source_reference": "圆弧半径验收"}})
        store = client.app.state.service.store
        path = store.artifact_dir(project["id"], project["current_version"]) / "model.step"
        shape = cq.importers.importStep(str(path)).val()
        assert shape.isValid() and len(shape.Solids()) == 1
        assert shape.Volume() == pytest.approx(2400 - 27 * math.pi, abs=1e-4)
        raw, versions, files = store.load_raw(project["id"]), store.versions(project["id"]), artifact_bytes(store, project)
        historical = {version: (store.load_raw(project["id"], version), artifact_bytes(store, {"id": project["id"], "current_version": version}))
                      for version in range(1, project["current_version"] + 1)}
        edited = copy.deepcopy(project["sketches"][0])
        edited["constraints"] = [item for item in edited["constraints"] if item["constraint_id"] != "radius"]
        rejected = client.post(url + "/tools", json={"tool": "update_sketch", "expected_version": project["current_version"], "arguments": {"sketch": edited}})
        assert rejected.status_code == 422, rejected.text
        assert rejected.json()["detail"]["code"] == "invalid_parameters"
        assert any("Sketch annotations require a supported CNC profile dimension or circle/arc target" in item["message"]
                   for item in rejected.json()["detail"]["errors"])
        assert store.load_raw(project["id"]) == raw and store.versions(project["id"]) == versions
        assert artifact_bytes(store, project) == files
        assert client.get(url).json()["drawing_annotations"] == project["drawing_annotations"]
        for version, (snapshot, artifacts) in historical.items():
            assert store.load_raw(project["id"], version) == snapshot
            assert artifact_bytes(store, {"id": project["id"], "current_version": version}) == artifacts
