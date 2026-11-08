from sketch_fixtures import authored_arc
import copy
import json
import math

import cadquery as cq
import pytest
from fastapi.testclient import TestClient

from app.cad import build_geometry
from app.main import create_app
from auth_helpers import login
from test_point_datum_references import artifact_bytes
from test_sketch_axis_distance_references import actual_point
from test_sketch_circular_relations_references import old_stadium_project
from test_sketch_points_tangent_references import blank_project, preview
from test_sketch_symmetry_references import (
    assert_profile_preview, assert_profile_step, fixed, point, symmetric_profile,
)
from test_topology_references import change


def reference(constraint_id, kind, entity_ids, positions=None):
    item = {"constraint_id": constraint_id, "kind": kind, "entity_ids": list(entity_ids),
            "driving": False, "value": None}
    if positions is not None:
        item["positions"] = list(positions)
    return item


def assert_references(report, sketch, expected):
    constraints = [item for item in sketch["constraints"] if item.get("driving", True) is False]
    rows = report["reference_dimensions"]
    assert report["constraint_count"] == len(sketch["constraints"])
    assert [item["constraint_id"] for item in rows] == [item["constraint_id"] for item in constraints]
    assert len(rows) == len(expected)
    for measured, source in zip(rows, constraints):
        assert set(measured) == {"constraint_id", "kind", "value"}
        assert measured["kind"] == source["kind"]
        assert math.isfinite(measured["value"])
        assert measured["value"] == pytest.approx(expected[source["constraint_id"]], abs=1e-6)


@pytest.mark.parametrize("b", [(1, 2), (4, 6), (7, 2)])
def test_free_point_reference_distances_measure_zero_and_signed_components_without_constraints(tmp_path, b):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        store = client.app.state.service.store
        snapshot, versions = store.load_raw(project["id"]), store.versions(project["id"])
        sketch = {"sketch_id": "reference-points", "name": "非驱动点间距", "entities": [
            point("a", (4, 6)), point("b", b)], "constraints": []}
        free = preview(client, url, project, sketch)
        sketch["constraints"] = [reference("norm", "distance", ("a", "b"), (0.2, 0.8)),
                                 reference("dx", "horizontal_distance", ("a", "b")),
                                 reference("dy", "vertical_distance", ("a", "b")),
                                 reference("norm-copy", "distance", ("b", "a"), (0.7, 0.3))]
        solved = preview(client, url, project, sketch)
        dx, dy = b[0] - 4, b[1] - 6
        expected = {"norm": math.hypot(dx, dy), "dx": dx, "dy": dy, "norm-copy": math.hypot(dx, dy)}
        assert_references(solved["report"], sketch, expected)
        assert solved["entities"] == free["entities"]
        for key in ("status", "degrees_of_freedom", "redundant_constraints", "wire_count", "closed_wire_count"):
            assert solved["report"][key] == free["report"][key]
        assert solved["report"]["degrees_of_freedom"] == 4 and solved["report"]["redundant_constraints"] == 0
        assert solved["report"]["wire_count"] == 0 and solved["source_version"] == project["current_version"]
        assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
        project = change(client, url, project, "create_sketch", {"sketch": sketch})
        assert project["geometry"] is None
        assert not (store.artifact_dir(project["id"], project["current_version"]) / "model.step").exists()
        saved = client.get(url).json()["sketches"][0]
        assert all(item["driving"] is False and item["value"] is None for item in saved["constraints"])
        assert all("measured_value" not in item and "reference_dimensions" not in item for item in saved["constraints"])
        assert_references(preview(client, url, project, saved)["report"], saved, expected)
        exported = client.get(f"{url}/export/json?version={project['current_version']}")
        assert exported.status_code == 200, exported.text
        imported_response = client.post("/api/v1/projects/imports/json", json=exported.json())
        assert imported_response.status_code == 200, imported_response.text
        imported = imported_response.json()
        assert imported["id"] != project["id"] and imported["current_version"] == 1 and imported["geometry"] is None
        assert imported["sketches"][0] == saved
        assert_references(preview(client, f"/api/v1/projects/{imported['id']}", imported, saved)["report"], saved, expected)


@pytest.mark.parametrize("direction", [1, -1])
def test_all_nine_reference_kinds_use_actual_line_arc_and_circle_geometry(tmp_path, direction):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        line = {"entity_id": "line", "type": "line", "start": [0, 0], "end": [3, 4], "construction": True}
        arc = authored_arc({"entity_id": "arc", "type": "arc", "start": [5, 0], "through": [0, 5 * direction],
               "end": [-5, 0], "construction": True})
        circle = {"entity_id": "circle", "type": "circle", "center": [12, 8], "radius": 3, "construction": True}
        vertical = {"entity_id": "vertical", "type": "line", "start": [-2, 3], "end": [-2, 9], "construction": True}
        sketch = {"sketch_id": "actual-reference-primitives", "name": "同版真实几何量测",
                  "entities": [arc, circle, vertical, line], "constraints": [fixed(item["entity_id"]) for item in (arc, circle, vertical, line)]}
        free = preview(client, url, project, sketch)
        refs = [reference("line-length", "length", ["line"]), reference("arc-length", "length", ["arc"]),
                reference("circumference", "length", ["circle"]), reference("radius", "radius", ["arc"]),
                reference("diameter", "diameter", ["circle"]), reference("norm", "distance", ["line", "arc"], [.25, .25]),
                reference("dx", "horizontal_distance", ["line", "arc"], [.25, .25]),
                reference("dy", "vertical_distance", ["line", "arc"], [.25, .25]),
                reference("ordered-angle", "angle", ["line", "vertical"]), reference("orientation", "orientation", ["line"]),
                reference("arc-angle", "arc_angle", ["arc"])]
        sketch["constraints"].extend(refs)
        actual = preview(client, url, project, sketch)
        a, b = actual_point(line, .25), actual_point(arc, .25)
        dx, dy = b[0] - a[0], b[1] - a[1]
        assert_references(actual["report"], sketch, {"line-length": 5, "arc-length": 5 * math.pi,
            "circumference": 6 * math.pi, "radius": 5, "diameter": 6, "norm": math.hypot(dx, dy), "dx": dx, "dy": dy,
            "ordered-angle": math.degrees(math.atan2(-3, 4)), "orientation": math.degrees(math.atan2(4, 3)), "arc-angle": -180 * direction})
        assert actual["entities"] == free["entities"]
        assert actual["report"]["degrees_of_freedom"] == actual["report"]["redundant_constraints"] == 0
        assert actual["report"]["wire_count"] == 0


@pytest.mark.parametrize("end", [(-4, 0), (-4, .01), (-4, -.01), (4, 0)])
def test_reference_direction_main_value_and_reversed_angle_are_not_absolute(tmp_path, end):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        entities = [{"entity_id": "a", "type": "line", "start": [0, 0], "end": list(end), "construction": True},
                    {"entity_id": "b", "type": "line", "start": [0, 1], "end": [1, 1], "construction": True}]
        sketch = {"name": "参考有向角主值", "sketch_id": "reference-angles", "entities": entities,
                  "constraints": [fixed("a"), fixed("b"), reference("orientation", "orientation", ["a"]),
                                  reference("angle", "angle", ["a", "b"]), reference("reverse", "angle", ["b", "a"])]}
        angle = (math.degrees(math.atan2(end[1], end[0])) + 180) % 360 - 180
        reverse = (-angle + 180) % 360 - 180
        result = preview(client, url, project, sketch)
        assert_references(result["report"], sketch, {"orientation": angle, "angle": angle, "reverse": reverse})
        assert result["report"]["degrees_of_freedom"] == result["report"]["redundant_constraints"] == 0


def profile_references(kind, length, size):
    items = [reference("ref-length", "length", ["bottom"]),
             reference("ref-distance", "distance", ["bottom", "top"], [0, 0]),
             reference("ref-x", "horizontal_distance", ["bottom", "top"], [0, 0]),
             reference("ref-y", "vertical_distance", ["bottom", "top"], [0, 0]),
             reference("ref-orientation", "orientation", ["bottom"]), reference("ref-angle", "angle", ["bottom", "right"])]
    height = size if kind == "rectangle" else 2 * size
    expected = {"ref-length": length, "ref-distance": math.hypot(length, height), "ref-x": length,
                "ref-y": height, "ref-orientation": 0, "ref-angle": -90 if kind == "rectangle" else 0}
    if kind == "stadium":
        items.extend([reference("ref-arc-length", "length", ["right"]), reference("ref-radius", "radius", ["right"]),
                      reference("ref-diameter", "diameter", ["right"]), reference("ref-arc-angle", "arc_angle", ["right"])])
        expected.update({"ref-arc-length": math.pi * size, "ref-radius": size, "ref-diameter": 2 * size, "ref-arc-angle": -180})
    return items, expected


def saved_report(project, sketch_id):
    assert project["geometry"]["design_version"] == project["current_version"]
    return next(item for item in project["geometry"]["sketch_reports"] if item["sketch_id"] == sketch_id)


@pytest.mark.parametrize("kind", ["rectangle", "stadium"])
def test_reference_values_follow_driving_geometry_step_cas_json_and_each_history_version(tmp_path, kind):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        store = client.app.state.service.store
        size = 10 if kind == "rectangle" else 5
        sketch = symmetric_profile(kind, size=size)
        free = preview(client, url, project, sketch)
        refs, expected = profile_references(kind, 20, size)
        sketch["constraints"].extend(refs)
        solved = preview(client, url, project, sketch)
        assert_profile_preview(solved, kind, 20, size, (0, 0))
        assert solved["entities"] == free["entities"]
        assert_references(solved["report"], sketch, expected)
        sketch["entities"] = solved["entities"]
        project = change(client, url, project, "apply_design_changes", {"idempotency_key": f"reference-{kind}", "changes": [
            {"tool": "create_sketch", "arguments": {"sketch": sketch}},
            {"tool": "create_feature", "arguments": {"feature": {"feature_id": "reference-solid", "name": "参考尺寸实体", "type": "extrude", "depends_on": [],
                                                                       "parameters": {"sketch_id": sketch["sketch_id"], "length": 4}}}},
        ]})
        assert project["current_version"] == 2
        old_path = assert_profile_step(client, project, kind, 20, size)
        old_sketch = copy.deepcopy(project["sketches"][0])
        assert_references(saved_report(project, sketch["sketch_id"]), old_sketch, expected)
        old_snapshot, old_files, old_step = store.load_raw(project["id"]), artifact_bytes(store, project), old_path.read_bytes()
        edited = copy.deepcopy(old_sketch)
        new_size, center = (14 if kind == "rectangle" else 6), (12, 11)
        for item in edited["constraints"]:
            if item["constraint_id"] in ("width", "height", "length", "radius"):
                item["value"] = (-(28 if item["constraint_id"] == "width" else new_size) if kind == "rectangle" else
                                 28 if item["constraint_id"] == "length" else new_size)
        next(item for item in edited["entities"] if item["entity_id"] == "center")["position"] = list(center)
        no_refs = copy.deepcopy(edited)
        no_refs["constraints"] = [item for item in no_refs["constraints"] if item["driving"]]
        driven = preview(client, url, project, no_refs)
        actual = preview(client, url, project, edited)
        assert_profile_preview(actual, kind, 28, new_size, center)
        assert actual["entities"] == driven["entities"]
        _, expected_new = profile_references(kind, 28, new_size)
        assert_references(actual["report"], edited, expected_new)
        assert actual["source_version"] == 2
        assert store.load_raw(project["id"]) == old_snapshot and artifact_bytes(store, project) == old_files
        edited["entities"] = actual["entities"]
        project = change(client, url, project, "update_sketch", {"sketch": edited})
        assert project["current_version"] == 3
        assert_profile_step(client, project, kind, 28, new_size, center)
        assert_references(saved_report(project, edited["sketch_id"]), edited, expected_new)
        saved = project["sketches"][0]
        assert saved["created_at"] == old_sketch["created_at"] and saved["constraints"] == edited["constraints"]
        snapshot, versions, files = store.load_raw(project["id"]), store.versions(project["id"]), artifact_bytes(store, project)
        for tool in ("preview_sketch", "update_sketch"):
            stale = client.post(url + "/tools", json={"tool": tool, "expected_version": 2, "arguments": {"sketch": old_sketch}})
            assert stale.status_code == 409 and stale.json()["detail"]["code"] == "version_conflict", stale.text
            assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions and artifact_bytes(store, project) == files
        historical = client.get(f"{url}/versions/2").json()
        assert store.load_raw(project["id"], 2) == old_snapshot and artifact_bytes(store, historical) == old_files and old_path.read_bytes() == old_step
        assert_references(saved_report(historical, old_sketch["sketch_id"]), old_sketch, expected)
        exported = client.get(f"{url}/export/json?version=3")
        assert exported.status_code == 200, exported.text
        imported_response = client.post("/api/v1/projects/imports/json", json=exported.json())
        assert imported_response.status_code == 200, imported_response.text
        imported = imported_response.json()
        assert imported["id"] != project["id"] and imported["current_version"] == 1 and imported["sketches"][0] == saved
        assert_profile_step(client, imported, kind, 28, new_size, center)
        assert_references(saved_report(imported, saved["sketch_id"]), saved, expected_new)
        assert_references(preview(client, f"/api/v1/projects/{imported['id']}", imported, saved)["report"], saved, expected_new)
        assert store.load_raw(project["id"], 2) == old_snapshot and old_path.read_bytes() == old_step


def test_reference_invalid_state_value_roles_and_forged_measurements_preserve_real_step(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url, path = old_stadium_project(client)
        store = client.app.state.service.store
        snapshot, versions, files, step = store.load_raw(project["id"]), store.versions(project["id"]), artifact_bytes(store, project), path.read_bytes()
        valid = reference("invalid-reference", "length", ["bottom"])
        invalids = []
        for field, value in [("value", 0), ("value", 4), ("driving", "false"), ("driving", 0), ("driving", None),
                             ("measured_value", 20), ("entity_ids", ["missing"]), ("positions", [0, 1]),
                             ("entity_ids", ["bottom", "bottom"])]:
            item = copy.deepcopy(valid)
            item[field] = value
            invalids.append(item)
        for kind, refs in [("fixed", ["bottom"]), ("fixed_point", ["bottom"]), ("horizontal", ["bottom"]),
                           ("coincident", ["bottom", "right"]), ("tangent", ["bottom", "right"]),
                           ("symmetry", ["bottom", "top", "anchor"]), ("equal", ["right", "left"]), ("concentric", ["right", "left"])]:
            invalids.append(reference("invalid-reference", kind, refs))
        invalids.extend([reference("invalid-reference", "radius", ["bottom"]),
                         reference("invalid-reference", "orientation", ["right"]),
                         reference("invalid-reference", "distance", ["bottom", "bottom"], [0, 1]),
                         reference("invalid-reference", "distance", ["bottom", "top"], [-.1, 1])])
        for item in invalids:
            sketch = copy.deepcopy(project["sketches"][0])
            sketch["constraints"].append(item)
            for tool in ("preview_sketch", "update_sketch"):
                response = client.post(url + "/tools", json={"tool": tool, "expected_version": project["current_version"], "arguments": {"sketch": sketch}})
                assert response.status_code == 422 and response.json()["detail"]["code"] == "invalid_parameters", response.text
                assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
                assert artifact_bytes(store, project) == files and path.read_bytes() == step


def test_contradictory_driving_draft_has_no_reference_values_and_batch_preserves_the_whole_project(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url, path = old_stadium_project(client)
        store = client.app.state.service.store
        snapshot, versions, files, step = store.load_raw(project["id"]), store.versions(project["id"]), artifact_bytes(store, project), path.read_bytes()
        sketch = copy.deepcopy(project["sketches"][0])
        solved = preview(client, url, project, sketch)
        sketch["entities"] = solved["entities"]
        sketch["constraints"].extend(fixed(item["entity_id"]) for item in sketch["entities"] if item["entity_id"] != "anchor")
        sketch["constraints"].append(reference("readonly-length", "length", ["bottom"]))
        sketch["constraints"].append({"constraint_id": "wrong-length", "kind": "length", "entity_ids": ["bottom"], "value": 1})
        failed = preview(client, url, project, sketch)
        assert failed["report"]["status"] == "contradictory" and failed["entities"] == []
        assert failed["report"]["reference_dimensions"] == []
        assert failed["report"]["constraint_count"] == len(sketch["constraints"])
        first_feature = copy.deepcopy(project["features"][0])
        first_feature["parameters"]["length"] = 5
        response = client.post(url + "/tools", json={"tool": "apply_design_changes", "expected_version": project["current_version"], "arguments": {
            "idempotency_key": "failed-driving-with-reference", "changes": [
                {"tool": "update_feature_parameters", "arguments": {"feature_id": first_feature["feature_id"], "parameters": first_feature["parameters"]}},
                {"tool": "update_sketch", "arguments": {"sketch": sketch}},
            ]}})
        assert response.status_code == 422 and response.json()["detail"]["code"] == "geometry_failure", response.text
        assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
        assert artifact_bytes(store, project) == files and path.read_bytes() == step


def test_preview_worker_reference_identity_completeness_and_version_are_checked(tmp_path, monkeypatch):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        store = client.app.state.service.store
        sketch = {"sketch_id": "reference-worker", "name": "参考结果协议保护", "entities": [point("a", (0, 0)), point("b", (3, 4))], "constraints": []}
        valid_output = preview(client, url, project, sketch)
        sketch["constraints"] = [reference("norm", "distance", ["a", "b"]), reference("dx", "horizontal_distance", ["a", "b"])]
        valid_output["report"].update(constraint_count=2, reference_dimensions=[
            {"constraint_id": "norm", "kind": "distance", "value": 5},
            {"constraint_id": "dx", "kind": "horizontal_distance", "value": 3}])
        snapshot, versions = store.load_raw(project["id"]), store.versions(project["id"])
        for defect in ("missing", "extra", "wrong-kind", "duplicate", "nonfinite", "failed", "version", "sketch", "count"):
            output = copy.deepcopy(valid_output)
            dims = output["report"]["reference_dimensions"]
            if defect == "missing":
                dims.pop()
            elif defect == "extra":
                dims.append({"constraint_id": "unknown", "kind": "distance", "value": 5})
            elif defect == "wrong-kind":
                dims[0]["kind"] = "diameter"
            elif defect == "duplicate":
                dims.append(copy.deepcopy(dims[0]))
            elif defect == "nonfinite":
                dims[0]["value"] = float("nan")
            elif defect == "failed":
                output["report"]["status"], output["entities"] = "contradictory", []
            elif defect == "version":
                output["source_version"] = project["current_version"] + 1
            elif defect == "sketch":
                output["report"]["sketch_id"] = "other-sketch"
            else:
                output["report"]["constraint_count"] = 3

            class Process:
                returncode = 0

                async def communicate(self, data):
                    assert json.loads(data)["sketch"]["sketch_id"] == sketch["sketch_id"]
                    return json.dumps(output).encode(), b""

            async def worker(*args, **kwargs):
                return Process()

            with monkeypatch.context() as patch:
                patch.setattr("app.service.asyncio.create_subprocess_exec", worker)
                response = client.post(url + "/tools", json={"tool": "preview_sketch", "expected_version": project["current_version"], "arguments": {"sketch": sketch}})
            assert response.status_code == 422 and response.json()["detail"]["code"] == "sketch_preview_failed", (defect, response.text)
            assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions


def test_cad_worker_reference_identity_completeness_and_report_source_are_checked(tmp_path):
    defect = None

    def build(payload, directory):
        geometry = build_geometry(payload, directory)
        if defect is None:
            return geometry
        report = geometry["sketch_reports"][0]
        dims = report["reference_dimensions"]
        assert len(dims) == 1 and dims[0]["constraint_id"] == "readonly-length"
        if defect == "missing":
            dims.clear()
        elif defect == "wrong-kind":
            dims[0]["kind"] = "radius"
        elif defect == "extra":
            dims.append({"constraint_id": "unknown", "kind": "length", "value": 20})
        elif defect == "wrong-source":
            report["sketch_id"] = "other-sketch"
        elif defect == "no-report":
            geometry["sketch_reports"].clear()
        elif defect == "count":
            report["constraint_count"] += 1
        else:
            geometry["sketch_reports"].append(copy.deepcopy(report))
        return geometry

    with TestClient(create_app(tmp_path, build=build)) as client:
        login(client)
        project, url, path = old_stadium_project(client)
        store = client.app.state.service.store
        sketch = copy.deepcopy(project["sketches"][0])
        sketch["constraints"].append(reference("readonly-length", "length", ["bottom"]))
        snapshot, versions, files, step = store.load_raw(project["id"]), store.versions(project["id"]), artifact_bytes(store, project), path.read_bytes()
        directories = set(store.artifacts.iterdir())
        for defect in ("missing", "wrong-kind", "extra", "wrong-source", "no-report", "duplicate-report", "count"):
            response = client.post(url + "/tools", json={"tool": "update_sketch", "expected_version": project["current_version"], "arguments": {"sketch": sketch}})
            assert response.status_code == 500 and response.json()["detail"]["code"] == "invalid_geometry_protocol", (defect, response.text)
            assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
            assert artifact_bytes(store, project) == files and path.read_bytes() == step
            assert set(store.artifacts.iterdir()) == directories
