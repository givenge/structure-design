"""Ordinary line edits for the first sketch-chamfer subset.

These fixtures contain the explicitly proposed coordinates, not a backend chamfer
command. They prove real solver/CAD/version behavior, not frontend corner selection
or persistent distance relations.
"""

import copy
import json
import math

import cadquery as cq
import pytest
from fastapi.testclient import TestClient

from app.cad import build_geometry
from app.main import create_app
from app.sketch_solver import preview_sketch, solve_sketch
from auth_helpers import login
from test_point_datum_references import artifact_bytes
from test_sketch_points_tangent_references import blank_project, preview
from test_topology_references import change


def fixed(entity_id):
    return {"constraint_id": f"fixed-{entity_id}", "kind": "fixed", "entity_ids": [entity_id]}


def rectangle_sketch(plane="XY", origin=(0, 0, 0), *, flips=(False, False), construction=False, offset=(0, 0)):
    x, y = offset
    entities = [
        {"entity_id": "bottom", "type": "line", "start": [x, y], "end": [x + 20, y], "construction": construction},
        {"entity_id": "right", "type": "line", "start": [x + 20, y], "end": [x + 20, y + 10], "construction": construction},
        {"entity_id": "top", "type": "line", "start": [x + 20, y + 10], "end": [x, y + 10], "construction": construction},
        {"entity_id": "left", "type": "line", "start": [x, y + 10], "end": [x, y], "construction": construction},
        {"entity_id": "guide", "type": "line", "start": [x - 3, y - 2], "end": [x - 1, y - 2], "construction": True},
    ]
    for entity, flip in zip(entities[:2], flips):
        if flip:
            entity["start"], entity["end"] = entity["end"], entity["start"]
    return {"sketch_id": "line-chamfer", "name": "直线共享角倒角", "plane": plane, "origin": list(origin),
            "entities": entities, "constraints": [*[fixed(item["entity_id"]) for item in entities],
                {"constraint_id": "bottom-length", "kind": "length", "entity_ids": ["bottom"], "value": 20},
                {"constraint_id": "right-length", "kind": "length", "entity_ids": ["right"], "value": 10}]}


def chamfer_coordinates(source, distances=(2, 3), *, offset=(0, 0)):
    """An explicit frozen proposal; does not discover or validate a selected corner."""
    draft = copy.deepcopy(source)
    x, y = offset
    corner = [x + 20, y]
    endpoints = ([x + 20 - distances[0], y], [x + 20, y + distances[1]])
    for entity, endpoint in zip(draft["entities"][:2], endpoints):
        for key in ("start", "end"):
            if entity[key] == corner:
                entity[key] = list(endpoint)
    draft["entities"].append({"entity_id": "connector", "type": "line", "start": list(endpoints[0]),
                              "end": list(endpoints[1]), "construction": source["entities"][0]["construction"]})
    draft["constraints"] = [item for item in draft["constraints"]
                            if not set(item["entity_ids"]) & {"bottom", "right"}]
    return draft


def assert_line_edit(source, edited):
    assert edited["sketch_id"] == source["sketch_id"]
    before = {item["entity_id"]: item for item in source["entities"]}
    after = {item["entity_id"]: item for item in edited["entities"]}
    assert list(after) == [*before, "connector"]
    assert {key: after[key] for key in ("top", "left", "guide")} == {key: before[key] for key in ("top", "left", "guide")}
    for entity_id in ("bottom", "right"):
        assert after[entity_id]["type"] == before[entity_id]["type"] == "line"
        assert after[entity_id]["construction"] is before[entity_id]["construction"]
        unchanged = [key for key in ("start", "end") if after[entity_id][key] == before[entity_id][key]]
        assert len(unchanged) == 1
        original_direction = [before[entity_id]["end"][i] - before[entity_id]["start"][i] for i in (0, 1)]
        edited_direction = [after[entity_id]["end"][i] - after[entity_id]["start"][i] for i in (0, 1)]
        assert sum(a * b for a, b in zip(original_direction, edited_direction)) > 0
        assert original_direction[0] * edited_direction[1] - original_direction[1] * edited_direction[0] == 0
    assert after["connector"]["construction"] is before["bottom"]["construction"]
    assert edited["constraints"] == [item for item in source["constraints"]
                                     if not set(item["entity_ids"]) & {"bottom", "right"}]


def independent_rectangle(plane, origin, reverse, *, distances=None, height=4, offset=(0, 0)):
    """Independent Box minus analytic triangle prism; no production CAD builder."""
    x, y = offset
    z = -height if reverse else 0
    rectangle = cq.Solid.makeBox(20, 10, height, cq.Vector(x, y, z))
    if distances is not None:
        dx, dy = distances
        triangle = cq.Workplane("XY", origin=(0, 0, z)).polyline(
            [(x + 20 - dx, y), (x + 20, y), (x + 20, y + dy)]).close().extrude(height).val()
        rectangle = rectangle.cut(triangle)
    assert rectangle.isValid() and len(rectangle.Solids()) == 1
    expected = (200 - (0 if distances is None else math.prod(distances) / 2)) * height
    assert rectangle.Volume() == pytest.approx(expected, abs=1e-6)
    return rectangle.moved(cq.Plane.named(plane, origin=origin).location)


def assert_material(client, project, reference, download_path):
    version = project["current_version"]
    stored = client.app.state.service.store.artifact_dir(project["id"], version) / "model.step"
    downloaded = client.get(f"/api/v1/projects/{project['id']}/export/step?version={version}")
    assert downloaded.status_code == 200 and downloaded.content == stored.read_bytes()
    download_path.write_bytes(downloaded.content)
    shape = cq.importers.importStep(str(download_path)).val()
    assert shape.isValid() and len(shape.Solids()) == 1
    assert project["geometry"]["design_version"] == version and project["geometry"]["exact"]["solid_count"] == 1
    assert shape.Volume() == pytest.approx(reference.Volume(), abs=1e-4)
    assert shape.Volume() == pytest.approx(project["geometry"]["exact"]["volume_mm3"], rel=1e-7)
    extra, missing = shape.cut(reference).Volume(), reference.cut(shape).Volume()
    assert extra < 1e-4 and missing < 1e-4
    box, expected = shape.BoundingBox(), reference.BoundingBox()
    bbox = [box.xmin, box.ymin, box.zmin, box.xmax, box.ymax, box.zmax]
    assert bbox == pytest.approx([expected.xmin, expected.ymin, expected.zmin, expected.xmax, expected.ymax, expected.zmax], abs=1e-5)
    download_path.with_suffix(".material.json").write_text(json.dumps({
        "design_version": version, "solid_count": 1, "volume_mm3": shape.Volume(), "bbox_mm": bbox,
        "actual_minus_reference_mm3": extra, "reference_minus_actual_mm3": missing,
        "reference": "Independent Box minus analytic triangle prism; ordinary coordinate edit, no driving chamfer relation",
    }, indent=2) + "\n")
    return stored


def version_state(store, project):
    versions = store.versions(project["id"])
    return {"current_raw": store.load_raw(project["id"]), "versions": versions,
            "all_versions": {item["version"]: {"raw": store.load_raw(project["id"], item["version"]),
                "files": artifact_bytes(store, {"id": project["id"], "current_version": item["version"]})}
                for item in versions}}


def create_rectangle(client, url, project, sketch, reverse=False):
    return change(client, url, project, "apply_design_changes", {"idempotency_key": "rectangle-source", "changes": [
        {"tool": "create_sketch", "arguments": {"sketch": sketch}},
        {"tool": "create_feature", "arguments": {"feature": {"feature_id": "rectangle-solid", "name": "倒角矩形拉伸",
            "type": "extrude", "parameters": {"sketch_id": sketch["sketch_id"], "length": 4, "reverse": reverse}, "depends_on": []}}},
    ]})


@pytest.mark.parametrize("flips", [(False, False), (True, False), (False, True), (True, True)])
@pytest.mark.parametrize("construction", [False, True])
def test_chamfer_proposed_lines_preserve_authored_direction_identity_and_construction_with_real_edges(flips, construction):
    source = rectangle_sketch(flips=flips, construction=construction)
    original = copy.deepcopy(source)
    draft = chamfer_coordinates(source)
    assert source == original
    assert_line_edit(source, draft)
    solved = preview_sketch({"sketch": draft, "source_version": 7})
    assert solved["source_version"] == 7 and solved["report"]["status"] == "underconstrained"
    assert solved["report"]["degrees_of_freedom"] == 12
    assert solved["report"]["closed_wire_count"] == (0 if construction else 1)
    normalized = {**draft, "entities": solved["entities"]}
    assert_line_edit(source, normalized)
    report, wires, edges = solve_sketch(normalized, return_entity_edges=True)
    assert report["status"] == "underconstrained" and len(wires) == (0 if construction else 1)
    assert set(edges) == {item["entity_id"] for item in normalized["entities"]}
    for item in normalized["entities"]:
        edge = edges[item["entity_id"]]
        assert edge.isValid() and edge.geomType() == "LINE"
        assert edge.positionAt(0).toTuple()[:2] == pytest.approx(item["start"], abs=1e-8)
        assert edge.positionAt(1).toTuple()[:2] == pytest.approx(item["end"], abs=1e-8)
    assert edges["bottom"].Length() == pytest.approx(18)
    assert edges["right"].Length() == pytest.approx(7)
    assert edges["connector"].Length() == pytest.approx(math.sqrt(13))


@pytest.mark.parametrize("plane,reverse,flips", [
    ("XY", False, (False, False)), ("XY", True, (True, True)),
    ("XZ", False, (True, False)), ("XZ", True, (False, True)),
    ("YZ", False, (False, True)), ("YZ", True, (True, False)),
])
def test_chamfer_coordinates_real_preview_cad_step_planes_reverse_origin_reopen_json_history_cas(tmp_path, plane, reverse, flips):
    origin = [7, -11, 13]
    source = rectangle_sketch(plane, origin, flips=flips)
    with TestClient(create_app(tmp_path / "store", build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        store = client.app.state.service.store
        initial = version_state(store, project)
        solved = preview(client, url, project, source)
        assert solved["source_version"] == 1 and solved["report"]["status"] == "overconstrained"
        assert solved["report"]["closed_wire_count"] == 1 and solved["report"]["degrees_of_freedom"] == 0
        assert version_state(store, project) == initial
        source["entities"] = solved["entities"]
        project = create_rectangle(client, url, project, source, reverse)
        assert project["current_version"] == 2
        assert_material(client, project, independent_rectangle(plane, origin, reverse), tmp_path / "source.step")
        source_state = version_state(store, project)
        saved_source = copy.deepcopy(project["sketches"][0])
        draft = chamfer_coordinates(saved_source)
        solved = preview(client, url, project, draft)
        assert solved["source_version"] == 2 and solved["report"]["status"] == "underconstrained"
        assert solved["report"]["closed_wire_count"] == 1 and solved["report"]["degrees_of_freedom"] == 12
        assert version_state(store, project) == source_state
        draft["entities"] = solved["entities"]
        assert_line_edit(saved_source, draft)
        project = change(client, url, project, "update_sketch", {"sketch": draft})
        assert project["current_version"] == 3
        saved = project["sketches"][0]
        assert saved["created_at"] == saved_source["created_at"]
        assert_line_edit(saved_source, saved)
        reference = independent_rectangle(plane, origin, reverse, distances=(2, 3))
        assert_material(client, project, reference, tmp_path / "edited.step")
        assert project["geometry"]["exact"]["volume_mm3"] == pytest.approx(788, abs=1e-5)
        for version, old in source_state["all_versions"].items():
            assert store.load_raw(project["id"], version) == old["raw"]
            assert artifact_bytes(store, {"id": project["id"], "current_version": version}) == old["files"]
        historical = client.get(url + "/versions/2")
        assert historical.status_code == 200 and historical.json()["sketches"][0] == saved_source
        old_download = client.get(url + "/export/step?version=2")
        assert old_download.status_code == 200 and old_download.content == source_state["all_versions"][2]["files"]["model.step"]
        document = client.get(url + "/export/json?version=3")
        assert document.status_code == 200, document.text
        imported_response = client.post("/api/v1/projects/imports/json", json=document.json())
        assert imported_response.status_code == 200, imported_response.text
        imported = imported_response.json()
        assert imported["id"] != project["id"] and imported["current_version"] == 1
        assert imported["sketches"][0] == saved
        assert_material(client, imported, reference, tmp_path / "imported.step")
        state = version_state(store, project)
        for tool in ("preview_sketch", "update_sketch"):
            rejected = client.post(url + "/tools", json={"tool": tool, "expected_version": 2, "arguments": {"sketch": draft}})
            assert rejected.status_code == 409 and rejected.json()["detail"]["code"] == "version_conflict"
            assert version_state(store, project) == state
    # Reopen the real persisted store/application, rather than merely rereading a draft.
    with TestClient(create_app(tmp_path / "store", build=build_geometry)) as reopened:
        login(reopened)
        loaded = reopened.get(url)
        assert loaded.status_code == 200 and loaded.json() == project
        assert_material(reopened, loaded.json(), reference, tmp_path / "reopened.step")


def test_chamfer_invalid_coordinates_degenerate_open_conflict_and_failed_batch_keep_all_real_cad_history(tmp_path):
    with TestClient(create_app(tmp_path / "store", build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        project = create_rectangle(client, url, project, rectangle_sketch())
        source = copy.deepcopy(project["sketches"][0])
        draft = chamfer_coordinates(source)
        project = change(client, url, project, "update_sketch", {"sketch": draft})
        assert_material(client, project, independent_rectangle("XY", [0, 0, 0], False, distances=(2, 3)), tmp_path / "protected.step")
        store = client.app.state.service.store
        state = version_state(store, project)
        valid = copy.deepcopy(project["sketches"][0])
        invalids = []
        for point in ([10000.01, 0], [-10000.01, 0]):
            invalid = copy.deepcopy(valid)
            invalid["entities"][-1]["start"] = point
            invalids.append(("overcoordinate", invalid))
        collapsed = copy.deepcopy(valid)
        collapsed["entities"][-1]["end"] = collapsed["entities"][-1]["start"]
        invalids.append(("degenerate", collapsed))
        short = copy.deepcopy(valid)
        short["entities"][-1]["end"] = [18 + 1e-11, 0]
        invalids.append(("microline", short))
        open_profile = copy.deepcopy(valid)
        open_profile["entities"][-1]["construction"] = True
        invalids.append(("open", open_profile))
        conflicting = copy.deepcopy(valid)
        conflicting["constraints"] += [fixed("bottom"),
            {"constraint_id": "wrong-retained-length", "kind": "length", "entity_ids": ["bottom"], "value": 20}]
        solved = preview(client, url, project, conflicting)
        assert solved["report"]["status"] == "contradictory" and solved["entities"] == []
        invalids.append(("fixed-conflict", conflicting))
        failures = []
        for index, (case, invalid) in enumerate(invalids):
            raw_candidate = copy.deepcopy(project)
            raw_candidate["sketches"][0] = copy.deepcopy(invalid)
            output = tmp_path / f"cad-rejection-{index}-{case}"
            result = build_geometry(raw_candidate, output)
            assert result["status"] == "geometry_failure" and not result["exact"]["valid"], result
            assert not (output / "model.step").exists()
            rejected = client.post(url + "/tools", json={"tool": "update_sketch", "expected_version": project["current_version"],
                                                       "arguments": {"sketch": invalid}})
            assert rejected.status_code == 422, rejected.text
            assert version_state(store, project) == state
            failures.append({"case": case, "CAD_status": result["status"], "CAD_diagnostics": result["diagnostics"],
                             "API_detail": rejected.json()["detail"]})
        rejected = client.post(url + "/tools", json={"tool": "apply_design_changes", "expected_version": project["current_version"],
            "arguments": {"idempotency_key": "invalid-chamfer-batch", "changes": [
                {"tool": "update_sketch", "arguments": {"sketch": open_profile}},
                {"tool": "update_feature_parameters", "arguments": {"feature_id": "rectangle-solid", "parameters": {"length": 99}}},
            ]}})
        assert rejected.status_code == 422, rejected.text
        assert version_state(store, project) == state
        (tmp_path / "atomic-rejections.json").write_text(json.dumps(failures, ensure_ascii=False, indent=2) + "\n")


def test_chamfer_deleting_linked_line_constraint_with_cnc_drawing_reference_rejects_atomically_then_explicit_delete_allows_cad(tmp_path):
    with TestClient(create_app(tmp_path / "store", build=build_geometry)) as client:
        login(client)
        imported_path = tmp_path / "annotation-stock.step"
        cq.exporters.export(cq.Solid.makeBox(30, 20, 6), str(imported_path))
        imported = client.post("/api/v1/projects/imports/step", params={"filename": "annotation-stock.step", "unit": "MM"},
                               content=imported_path.read_bytes(), headers={"Content-Type": "application/step"})
        assert imported.status_code == 200, imported.text
        project = imported.json()
        url = f"/api/v1/projects/{project['id']}"
        definition_id = next(item["definition_id"] for item in project["part_definitions"] if item["source_has_geometry"])
        catalog = client.get("/api/v1/catalog/materials")
        assert catalog.status_code == 200, catalog.text
        material = next(item for item in catalog.json() if item["process"] == "cnc")
        project = change(client, url, project, "update_part_manufacturing", {"definition_id": definition_id, "material_id": material["material_id"]})
        sketch = rectangle_sketch(offset=(5, 5))
        project = change(client, url, project, "apply_design_changes", {"idempotency_key": "annotated-rectangle-cut", "changes": [
            {"tool": "create_sketch", "arguments": {"sketch": sketch}},
            {"tool": "create_feature", "arguments": {"feature": {"feature_id": "rectangle-cut", "name": "线长度标注切削", "type": "cut",
                "target_definition_id": definition_id, "parameters": {"sketch_id": sketch["sketch_id"], "length": 6}, "depends_on": []}}},
        ]})
        original_reference = cq.Solid.makeBox(30, 20, 6).cut(independent_rectangle("XY", [0, 0, 0], False, height=6, offset=(5, 5)))
        assert_material(client, project, original_reference, tmp_path / "annotated-source.step")
        project = change(client, url, project, "add_drawing_annotation", {"annotation": {
            "annotation_id": "bottom-length-tolerance", "sketch_id": sketch["sketch_id"], "constraint_id": "bottom-length",
            "kind": "linear", "value": 0.1, "source_kind": "user_instruction", "source_reference": "倒角原边长度验收"}})
        store = client.app.state.service.store
        state = version_state(store, project)
        draft = chamfer_coordinates(project["sketches"][0], offset=(5, 5))
        assert not any(item["constraint_id"] == "bottom-length" for item in draft["constraints"])
        rejected = client.post(url + "/tools", json={"tool": "update_sketch", "expected_version": project["current_version"],
                                                   "arguments": {"sketch": draft}})
        assert rejected.status_code == 422 and rejected.json()["detail"]["code"] == "invalid_parameters", rejected.text
        assert version_state(store, project) == state
        (tmp_path / "drawing-reference-rejection.json").write_text(json.dumps(rejected.json(), ensure_ascii=False, indent=2) + "\n")
        # Removing a drawing annotation is explicit and versioned, never implicit in a line edit.
        project = change(client, url, project, "apply_design_changes", {"idempotency_key": "explicit-drawing-delete-and-chamfer", "changes": [
            {"tool": "delete_drawing_annotation", "arguments": {"annotation_id": "bottom-length-tolerance"}},
            {"tool": "update_sketch", "arguments": {"sketch": draft}},
        ]})
        assert project["drawing_annotations"] == []
        reference = cq.Solid.makeBox(30, 20, 6).cut(independent_rectangle("XY", [0, 0, 0], False, distances=(2, 3), height=6, offset=(5, 5)))
        assert reference.Volume() == pytest.approx(2418)
        assert_material(client, project, reference, tmp_path / "annotated-edited.step")
        for version, old in state["all_versions"].items():
            assert store.load_raw(project["id"], version) == old["raw"]
            assert artifact_bytes(store, {"id": project["id"], "current_version": version}) == old["files"]
