"""Real CAD acceptance of ordinary line/arc coordinates proposed by sketch fillets.

Corner selection belongs to the frontend; a fillet adds no driving relation.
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
from app.sketch_solver import preview_sketch, solve_sketch
from auth_helpers import login
from test_point_datum_references import artifact_bytes
from test_sketch_chamfer import assert_material, create_rectangle, fixed, independent_rectangle, rectangle_sketch, version_state
from test_sketch_points_tangent_references import blank_project, preview
from test_topology_references import change


def source_sketch(plane="XY", origin=(0, 0, 0), *, flips=(False, False), construction=False, offset=(0, 0)):
    source = rectangle_sketch(plane, origin, construction=construction, offset=offset)
    source.update(sketch_id="line-fillet", name="直线共享角圆角")
    source["constraints"][-1].update(constraint_id="left-length", entity_ids=["left"])
    for entity_id, flip in zip(("bottom", "left"), flips):
        if flip:
            entity = next(item for item in source["entities"] if item["entity_id"] == entity_id)
            entity["start"], entity["end"] = entity["end"], entity["start"]
    return source


def fillet_coordinates(source, *, radius=2, offset=(0, 0)):
    """Frozen right-angle proposal, independent of frontend corner discovery."""
    draft = copy.deepcopy(source)
    x, y = offset
    for entity in draft["entities"]:
        if entity["entity_id"] in ("bottom", "left"):
            for key in ("start", "end"):
                if entity[key] == [x, y]:
                    entity[key] = [x + radius, y] if entity["entity_id"] == "bottom" else [x, y + radius]
    through = radius * (1 - math.sqrt(0.5))
    draft["entities"].append(authored_arc({"entity_id": "connector", "type": "arc", "start": [x + radius, y],
                              "through": [x + through, y + through], "end": [x, y + radius],
                              "construction": source["entities"][0]["construction"]}))
    draft["constraints"] = [item for item in draft["constraints"] if not set(item["entity_ids"]) & {"bottom", "left"}]
    return draft


def assert_edit(source, edited):
    before = {item["entity_id"]: item for item in source["entities"]}
    after = {item["entity_id"]: item for item in edited["entities"]}
    assert list(after) == [*before, "connector"]
    for entity_id in ("right", "top", "guide"):
        assert after[entity_id] == before[entity_id]
    for entity_id in ("bottom", "left"):
        assert after[entity_id]["type"] == before[entity_id]["type"] == "line"
        assert after[entity_id]["construction"] is before[entity_id]["construction"]
        assert sum(after[entity_id][key] == before[entity_id][key] for key in ("start", "end")) == 1
        original = [before[entity_id]["end"][i] - before[entity_id]["start"][i] for i in (0, 1)]
        retained = [after[entity_id]["end"][i] - after[entity_id]["start"][i] for i in (0, 1)]
        assert sum(a * b for a, b in zip(original, retained)) > 0
        assert original[0] * retained[1] - original[1] * retained[0] == 0
    assert after["connector"]["type"] == "arc"
    assert after["connector"]["construction"] is before["bottom"]["construction"]
    assert edited["constraints"] == [item for item in source["constraints"] if not set(item["entity_ids"]) & {"bottom", "left"}]


def independent_fillet(plane, origin, reverse, *, height=4, offset=(0, 0)):
    x, y = offset
    z = -height if reverse else 0
    box = cq.Solid.makeBox(20, 10, height, cq.Vector(x, y, z))
    corner = cq.Solid.makeBox(2, 2, height, cq.Vector(x, y, z))
    disk = cq.Solid.makeCylinder(2, height, cq.Vector(x + 2, y + 2, z))
    result = box.cut(corner.cut(disk))
    assert result.isValid() and len(result.Solids()) == 1
    assert result.Volume() == pytest.approx((196 + math.pi) * height, abs=1e-6)
    return result.moved(cq.Plane.named(plane, origin=origin).location)


def check_material(client, project, reference, path):
    stored = assert_material(client, project, reference, path)
    evidence = json.loads(path.with_suffix(".material.json").read_text())
    evidence["reference"] = "Independent Box minus (corner Box minus analytic Cylinder); ordinary line/arc edit"
    path.with_suffix(".material.json").write_text(json.dumps(evidence, indent=2) + "\n")
    return stored


@pytest.mark.parametrize("flips", [(False, False), (True, False), (False, True), (True, True)])
@pytest.mark.parametrize("construction", [False, True])
def test_fillet_real_arc_preserves_source_identity_direction_construction_and_tangency(flips, construction):
    source = source_sketch(flips=flips, construction=construction)
    original = copy.deepcopy(source)
    draft = fillet_coordinates(source)
    assert source == original
    assert_edit(source, draft)
    solved = preview_sketch({"sketch": draft, "source_version": 7})
    assert solved["source_version"] == 7 and solved["report"]["status"] == "underconstrained"
    assert solved["report"]["degrees_of_freedom"] == 13
    assert solved["report"]["closed_wire_count"] == (0 if construction else 1)
    normalized = {**draft, "entities": solved["entities"]}
    assert_edit(source, normalized)
    report, wires, edges = solve_sketch(normalized, return_entity_edges=True)
    assert report["status"] == "underconstrained" and len(wires) == (0 if construction else 1)
    arc = edges["connector"]
    assert arc.isValid() and arc.geomType() == "CIRCLE"
    assert arc.radius() == pytest.approx(2, abs=1e-10)
    assert arc.arcCenter().toTuple() == pytest.approx([2, 2, 0], abs=1e-10)
    assert arc.Length() == pytest.approx(math.pi, abs=1e-10)
    assert arc.startPoint().toTuple() == pytest.approx([2, 0, 0], abs=1e-10)
    assert arc.endPoint().toTuple() == pytest.approx([0, 2, 0], abs=1e-10)
    for entity_id, position in (("bottom", 0), ("left", 1)):
        tangent = arc.tangentAt(position).toTuple()
        line = edges[entity_id].tangentAt(0).toTuple()
        assert abs(sum(a * b for a, b in zip(tangent, line))) == pytest.approx(1, abs=1e-10)
    assert edges["bottom"].Length() == pytest.approx(18)
    assert edges["left"].Length() == pytest.approx(8)


@pytest.mark.parametrize("plane,reverse,flips", [
    ("XY", False, (False, False)), ("XY", True, (True, True)),
    ("XZ", False, (True, False)), ("XZ", True, (False, True)),
    ("YZ", False, (False, True)), ("YZ", True, (True, False)),
])
def test_fillet_preview_save_reopen_json_history_cas_and_real_step_material(tmp_path, plane, reverse, flips):
    origin = [7, -11, 13]
    source = source_sketch(plane, origin, flips=flips)
    with TestClient(create_app(tmp_path / "store", build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        store = client.app.state.service.store
        initial = version_state(store, project)
        solved = preview(client, url, project, source)
        assert solved["report"]["closed_wire_count"] == 1 and solved["report"]["degrees_of_freedom"] == 0
        assert version_state(store, project) == initial
        source["entities"] = solved["entities"]
        project = create_rectangle(client, url, project, source, reverse)
        check_material(client, project, independent_rectangle(plane, origin, reverse), tmp_path / "source.step")
        state = version_state(store, project)
        saved_source = copy.deepcopy(project["sketches"][0])
        draft = fillet_coordinates(saved_source)
        solved = preview(client, url, project, draft)
        assert solved["source_version"] == 2 and solved["report"]["degrees_of_freedom"] == 13
        assert solved["report"]["closed_wire_count"] == 1
        assert version_state(store, project) == state
        draft["entities"] = solved["entities"]
        assert_edit(saved_source, draft)
        project = change(client, url, project, "update_sketch", {"sketch": draft})
        assert project["current_version"] == 3
        saved = project["sketches"][0]
        assert saved["created_at"] == saved_source["created_at"]
        assert_edit(saved_source, saved)
        reference = independent_fillet(plane, origin, reverse)
        check_material(client, project, reference, tmp_path / "edited.step")
        assert project["geometry"]["exact"]["volume_mm3"] == pytest.approx(784 + 4 * math.pi, abs=1e-5)
        for version, old in state["all_versions"].items():
            assert store.load_raw(project["id"], version) == old["raw"]
            assert artifact_bytes(store, {"id": project["id"], "current_version": version}) == old["files"]
        historical = client.get(url + "/versions/2")
        assert historical.status_code == 200 and historical.json()["sketches"][0] == saved_source
        old_download = client.get(url + "/export/step?version=2")
        assert old_download.status_code == 200 and old_download.content == state["all_versions"][2]["files"]["model.step"]
        document = client.get(url + "/export/json?version=3")
        assert document.status_code == 200, document.text
        imported_response = client.post("/api/v1/projects/imports/json", json=document.json())
        assert imported_response.status_code == 200, imported_response.text
        imported = imported_response.json()
        assert imported["sketches"][0] == saved
        check_material(client, imported, reference, tmp_path / "imported.step")
        state = version_state(store, project)
        for tool in ("preview_sketch", "update_sketch"):
            rejected = client.post(url + "/tools", json={"tool": tool, "expected_version": 2, "arguments": {"sketch": draft}})
            assert rejected.status_code == 409 and rejected.json()["detail"]["code"] == "version_conflict"
            assert version_state(store, project) == state
    with TestClient(create_app(tmp_path / "store", build=build_geometry)) as reopened:
        login(reopened)
        loaded = reopened.get(url)
        assert loaded.status_code == 200 and loaded.json() == project
        check_material(reopened, loaded.json(), reference, tmp_path / "reopened.step")


def test_fillet_invalid_arc_open_conflict_and_batch_preserve_every_version_and_artifact(tmp_path):
    with TestClient(create_app(tmp_path / "store", build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        project = create_rectangle(client, url, project, source_sketch())
        project = change(client, url, project, "update_sketch", {"sketch": fillet_coordinates(project["sketches"][0])})
        check_material(client, project, independent_fillet("XY", [0, 0, 0], False), tmp_path / "protected.step")
        store = client.app.state.service.store
        state = version_state(store, project)
        valid = copy.deepcopy(project["sketches"][0])
        invalids = []
        for point in ([10000.01, 0], [-10000.01, 0]):
            invalid = copy.deepcopy(valid)
            invalid["entities"][-1]["through"] = point
            invalids.append(("overcoordinate", invalid))
        collapsed = copy.deepcopy(valid)
        collapsed["entities"][-1]["end"] = collapsed["entities"][-1]["start"]
        invalids.append(("collapsed", collapsed))
        collinear = copy.deepcopy(valid)
        collinear["entities"][-1]["through"] = [1, 1]
        invalids.append(("collinear", collinear))
        open_profile = copy.deepcopy(valid)
        open_profile["entities"][-1]["construction"] = True
        invalids.append(("open", open_profile))
        conflict = copy.deepcopy(valid)
        conflict["constraints"] += [fixed("bottom"), {"constraint_id": "wrong-length", "kind": "length", "entity_ids": ["bottom"], "value": 20}]
        solved = preview(client, url, project, conflict)
        assert solved["report"]["status"] == "contradictory" and solved["entities"] == []
        invalids.append(("conflict", conflict))
        failures = []
        for index, (case, invalid) in enumerate(invalids):
            candidate = copy.deepcopy(project)
            candidate["sketches"][0] = invalid
            output = tmp_path / f"rejected-{index}-{case}"
            result = build_geometry(candidate, output)
            assert result["status"] == "geometry_failure" and not result["exact"]["valid"]
            assert not (output / "model.step").exists()
            rejected = client.post(url + "/tools", json={"tool": "update_sketch", "expected_version": project["current_version"], "arguments": {"sketch": invalid}})
            assert rejected.status_code == 422, rejected.text
            assert version_state(store, project) == state
            failures.append({"case": case, "CAD_status": result["status"], "CAD_diagnostics": result["diagnostics"], "API_detail": rejected.json()["detail"]})
        rejected = client.post(url + "/tools", json={"tool": "apply_design_changes", "expected_version": project["current_version"],
            "arguments": {"idempotency_key": "invalid-fillet-batch", "changes": [
                {"tool": "update_sketch", "arguments": {"sketch": open_profile}},
                {"tool": "update_feature_parameters", "arguments": {"feature_id": "rectangle-solid", "parameters": {"length": 99}}},
            ]}})
        assert rejected.status_code == 422 and version_state(store, project) == state
        (tmp_path / "atomic-rejections.json").write_text(json.dumps(failures, ensure_ascii=False, indent=2) + "\n")


def test_fillet_removed_constraint_drawing_reference_rejects_atomically_until_explicitly_deleted(tmp_path):
    with TestClient(create_app(tmp_path / "store", build=build_geometry)) as client:
        login(client)
        imported_path = tmp_path / "stock.step"
        cq.exporters.export(cq.Solid.makeBox(30, 20, 6), str(imported_path))
        imported = client.post("/api/v1/projects/imports/step", params={"filename": "stock.step", "unit": "MM"}, content=imported_path.read_bytes(), headers={"Content-Type": "application/step"})
        assert imported.status_code == 200, imported.text
        project = imported.json()
        url = f"/api/v1/projects/{project['id']}"
        definition_id = next(item["definition_id"] for item in project["part_definitions"] if item["source_has_geometry"])
        material = next(item for item in client.get("/api/v1/catalog/materials").json() if item["process"] == "cnc")
        project = change(client, url, project, "update_part_manufacturing", {"definition_id": definition_id, "material_id": material["material_id"]})
        sketch = source_sketch(offset=(5, 5))
        project = change(client, url, project, "apply_design_changes", {"idempotency_key": "annotated-fillet-cut", "changes": [
            {"tool": "create_sketch", "arguments": {"sketch": sketch}},
            {"tool": "create_feature", "arguments": {"feature": {"feature_id": "rectangle-cut", "name": "标注切削", "type": "cut", "target_definition_id": definition_id,
                "parameters": {"sketch_id": sketch["sketch_id"], "length": 6}, "depends_on": []}}},
        ]})
        project = change(client, url, project, "add_drawing_annotation", {"annotation": {"annotation_id": "bottom-tolerance", "sketch_id": sketch["sketch_id"], "constraint_id": "bottom-length",
            "kind": "linear", "value": 0.1, "source_kind": "user_instruction", "source_reference": "圆角原边长度验收"}})
        store = client.app.state.service.store
        state = version_state(store, project)
        draft = fillet_coordinates(project["sketches"][0], offset=(5, 5))
        assert not any(item["constraint_id"] == "bottom-length" for item in draft["constraints"])
        rejected = client.post(url + "/tools", json={"tool": "update_sketch", "expected_version": project["current_version"], "arguments": {"sketch": draft}})
        assert rejected.status_code == 422 and rejected.json()["detail"]["code"] == "invalid_parameters", rejected.text
        assert version_state(store, project) == state
        (tmp_path / "drawing-reference-rejection.json").write_text(json.dumps(rejected.json(), ensure_ascii=False, indent=2) + "\n")
        project = change(client, url, project, "apply_design_changes", {"idempotency_key": "explicit-drawing-delete-and-fillet", "changes": [
            {"tool": "delete_drawing_annotation", "arguments": {"annotation_id": "bottom-tolerance"}},
            {"tool": "update_sketch", "arguments": {"sketch": draft}},
        ]})
        assert project["drawing_annotations"] == []
        reference = cq.Solid.makeBox(30, 20, 6).cut(independent_fillet("XY", [0, 0, 0], False, height=6, offset=(5, 5)))
        check_material(client, project, reference, tmp_path / "annotated-edited.step")
        for version, old in state["all_versions"].items():
            assert store.load_raw(project["id"], version) == old["raw"]
            assert artifact_bytes(store, {"id": project["id"], "current_version": version}) == old["files"]
