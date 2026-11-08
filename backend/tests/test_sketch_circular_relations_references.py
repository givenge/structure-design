from sketch_fixtures import authored_arc
import copy
import math

import cadquery as cq
import pytest
from fastapi.testclient import TestClient

from app.cad import build_geometry
from app.main import create_app
from auth_helpers import login
from test_point_datum_references import artifact_bytes
from test_sketch_points_tangent_references import assert_step_stadium, blank_project, preview, stadium
from test_topology_references import change, saved_shape


def circular_entity(entity_id, kind, center, radius, *, construction=False, direction=1):
    cx, cy = center
    if kind == "circle":
        return {"entity_id": entity_id, "type": "circle", "center": list(center), "radius": radius, "construction": construction}
    return authored_arc({"entity_id": entity_id, "type": "arc", "start": [cx + radius, cy],
            "through": [cx, cy + direction * radius], "end": [cx - radius, cy], "construction": construction})


def actual_circle(entity):
    if entity["type"] == "circle":
        edge = cq.Edge.makeCircle(entity["radius"], cq.Vector(*entity["center"], 0))
    else:
        edge = cq.Edge.makeThreePointArc(cq.Vector(*entity["start"], 0), cq.Vector(*entity["through"], 0), cq.Vector(*entity["end"], 0))
    assert edge.isValid()
    center = edge.arcCenter()
    return edge, [center.x, center.y], edge.radius()


@pytest.mark.parametrize("reference_kind,target_kind,reverse", [
    ("circle", "circle", False), ("circle", "arc", True),
    ("arc", "circle", True), ("arc", "arc", False),
])
def test_concentric_and_diameter_remove_only_physical_center_and_radius_dofs(tmp_path, reference_kind, target_kind, reverse):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        store = client.app.state.service.store
        snapshot, versions = store.load_raw(project["id"]), store.versions(project["id"])
        sketch = {"sketch_id": "circular-reference", "name": "圆弧同心参考", "plane": "XY", "entities": [
            circular_entity("reference", reference_kind, (10, 8), 2, construction=True),
            circular_entity("target", target_kind, (13, 6), 5, construction=True, direction=-1)],
            "constraints": [{"constraint_id": "fixed-reference", "kind": "fixed", "entity_ids": ["reference"]}]}
        physical_dofs = 3 if target_kind == "circle" else 5
        free = preview(client, url, project, sketch)
        assert free["report"]["status"] == "underconstrained", free["report"]
        assert free["report"]["degrees_of_freedom"] == physical_dofs
        pair = ["target", "reference"] if reverse else ["reference", "target"]
        sketch["constraints"].append({"constraint_id": "same-center", "kind": "concentric", "entity_ids": pair})
        centered = preview(client, url, project, sketch)
        assert centered["report"]["degrees_of_freedom"] == physical_dofs - 2
        entities = {item["entity_id"]: item for item in centered["entities"]}
        _, center, radius = actual_circle(entities["target"])
        assert center == pytest.approx([10, 8], abs=1e-6)
        assert radius == pytest.approx(5, abs=1e-6)
        assert actual_circle(entities["reference"])[2] == pytest.approx(2, abs=1e-6)
        sketch["constraints"].append({"constraint_id": "diameter", "kind": "diameter", "entity_ids": ["target"], "value": 12})
        sized = preview(client, url, project, sketch)
        assert sized["report"]["degrees_of_freedom"] == physical_dofs - 3
        assert sized["report"]["redundant_constraints"] == 0
        assert sized["report"]["status"] == ("fully_constrained" if target_kind == "circle" else "underconstrained")
        _, center, radius = actual_circle(next(item for item in sized["entities"] if item["entity_id"] == "target"))
        assert center == pytest.approx([10, 8], abs=1e-6)
        assert 2 * radius == pytest.approx(12, abs=1e-6)
        for result in (free, centered, sized):
            assert result["report"]["entity_count"] == 2
            assert result["report"]["wire_count"] == result["report"]["closed_wire_count"] == 0
            assert all(item["construction"] is True for item in result["entities"])
        assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions


def circular_profile(kind="circle", direction=1):
    sketch = {"sketch_id": "circular", "name": "同心直径实体", "plane": "XY", "origin": [0, 0, 0], "entities": [
        circular_entity("reference", "circle", (10, 8), 2, construction=True),
        circular_entity("target", kind, (13, 6), 5, direction=direction)], "constraints": [
        {"constraint_id": "fixed-reference", "kind": "fixed", "entity_ids": ["reference"]},
        {"constraint_id": "same-center", "kind": "concentric", "entity_ids": ["target", "reference"]},
        {"constraint_id": "diameter", "kind": "diameter", "entity_ids": ["target"], "value": 10},
    ]}
    if kind == "arc":
        sketch["entities"].append({"entity_id": "chord", "type": "line", "start": [8, 6], "end": [18, 6]})
        sketch["constraints"].extend([
            {"constraint_id": "arc-angle", "kind": "arc_angle", "entity_ids": ["target"], "value": -direction * 180},
            {"constraint_id": "arc-chord", "kind": "coincident", "entity_ids": ["target", "chord"]},
            {"constraint_id": "chord-arc", "kind": "coincident", "entity_ids": ["chord", "target"]},
            {"constraint_id": "horizontal-chord", "kind": "horizontal", "entity_ids": ["chord"]},
        ])
    return sketch


def assert_profile_preview(result, kind, direction, radius, center):
    report = result["report"]
    assert report["status"] == "fully_constrained", report
    assert report["degrees_of_freedom"] == report["redundant_constraints"] == 0
    assert report["entity_count"] == (2 if kind == "circle" else 3)
    assert report["wire_count"] == report["closed_wire_count"] == 1
    entities = {item["entity_id"]: item for item in result["entities"]}
    reference, target = entities["reference"], entities["target"]
    assert reference["construction"] is True and target["construction"] is False
    assert reference["center"] == pytest.approx(center, abs=1e-6)
    assert reference["radius"] == pytest.approx(2, abs=1e-6)
    edge, actual_center, actual_radius = actual_circle(target)
    assert actual_center == pytest.approx(center, abs=1e-6)
    assert actual_radius == pytest.approx(radius, abs=1e-6)
    if kind == "arc":
        assert edge.Length() == pytest.approx(math.pi * radius, abs=1e-5)
        assert target["start"] == pytest.approx([center[0] + radius, center[1]], abs=1e-6)
        assert target["end"] == pytest.approx([center[0] - radius, center[1]], abs=1e-6)
        assert target["through"] == pytest.approx([center[0], center[1] + direction * radius], abs=1e-6)
        assert edge.startPoint().toTuple() == pytest.approx((center[0] + radius, center[1], 0), abs=1e-6)
        assert edge.endPoint().toTuple() == pytest.approx((center[0] - radius, center[1], 0), abs=1e-6)
        middle = edge.positionAt(0.5)
        assert [middle.x, middle.y] == pytest.approx([center[0], center[1] + direction * radius], abs=1e-6)
        chord = entities["chord"]
        assert chord["construction"] is False
        assert chord["start"] == pytest.approx(target["end"], abs=1e-6)
        assert chord["end"] == pytest.approx(target["start"], abs=1e-6)


def assert_circular_step(client, project, kind, direction, radius, center, height=4):
    path, shape = saved_shape(client, project)
    assert project["geometry"]["design_version"] == project["current_version"]
    volume = math.pi * radius ** 2 * height * (1 if kind == "circle" else 0.5)
    assert shape.Volume() == pytest.approx(volume, abs=2e-4)
    cx, cy = center
    ymin = cy - radius if kind == "circle" or direction < 0 else cy
    ymax = cy + radius if kind == "circle" or direction > 0 else cy
    box = shape.BoundingBox()
    assert [box.xmin, box.ymin, box.zmin, box.xmax, box.ymax, box.zmax] == pytest.approx(
        [cx - radius, ymin, 0, cx + radius, ymax, height], abs=1e-5)
    reference = cq.Solid.makeCylinder(radius, height, cq.Vector(cx, cy, 0))
    if kind == "arc":
        reference = reference.intersect(cq.Solid.makeBox(2 * radius, radius, height, cq.Vector(cx - radius, ymin, 0))).clean()
    assert reference.isValid() and len(reference.Solids()) == 1
    assert shape.cut(reference).Volume() < 1e-4 and reference.cut(shape).Volume() < 1e-4
    response = client.get(f"/api/v1/projects/{project['id']}/export/step?version={project['current_version']}")
    assert response.status_code == 200 and response.content == path.read_bytes()
    return path


@pytest.mark.parametrize("kind,direction", [("circle", 1), ("arc", 1), ("arc", -1)])
def test_circular_diameter_center_follow_real_step_batch_version_cas_history_and_json(tmp_path, kind, direction):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        store = client.app.state.service.store
        snapshot, versions = store.load_raw(project["id"]), store.versions(project["id"])
        sketch = circular_profile(kind, direction)
        solved = preview(client, url, project, sketch)
        assert_profile_preview(solved, kind, direction, 5, [10, 8])
        assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
        sketch["entities"] = solved["entities"]
        initial_version = project["current_version"]
        project = change(client, url, project, "apply_design_changes", {"idempotency_key": f"circular-{kind}-{direction}", "changes": [
            {"tool": "create_sketch", "arguments": {"sketch": sketch}},
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": "circular-solid", "name": "同心直径拉伸", "type": "extrude", "depends_on": [],
                "parameters": {"sketch_id": "circular", "length": 4},
            }}},
        ]})
        assert project["current_version"] == initial_version + 1
        old_path = assert_circular_step(client, project, kind, direction, 5, [10, 8])
        old_version = project["current_version"]
        old_snapshot, old_files, old_step = store.load_raw(project["id"]), artifact_bytes(store, project), old_path.read_bytes()
        old_sketch = copy.deepcopy(project["sketches"][0])
        edited = copy.deepcopy(old_sketch)
        next(item for item in edited["entities"] if item["entity_id"] == "reference")["center"] = [12, 11]
        next(item for item in edited["constraints"] if item["constraint_id"] == "diameter")["value"] = 12
        solved = preview(client, url, project, edited)
        assert_profile_preview(solved, kind, direction, 6, [12, 11])
        assert store.load_raw(project["id"]) == old_snapshot and artifact_bytes(store, project) == old_files
        edited["entities"] = solved["entities"]
        project = change(client, url, project, "update_sketch", {"sketch": edited})
        assert project["current_version"] == old_version + 1
        assert_circular_step(client, project, kind, direction, 6, [12, 11])
        saved = client.get(url).json()["sketches"][0]
        assert saved["created_at"] == old_sketch["created_at"]
        for key, id_key in (("entities", "entity_id"), ("constraints", "constraint_id")):
            assert [item[id_key] for item in saved[key]] == [item[id_key] for item in old_sketch[key]]
        assert_profile_preview(preview(client, url, project, saved), kind, direction, 6, [12, 11])
        current_snapshot, current_versions, current_files = store.load_raw(project["id"]), store.versions(project["id"]), artifact_bytes(store, project)
        for tool in ("preview_sketch", "update_sketch"):
            response = client.post(url + "/tools", json={"tool": tool, "expected_version": old_version, "arguments": {"sketch": old_sketch}})
            assert response.status_code == 409 and response.json()["detail"]["code"] == "version_conflict", response.text
            assert store.load_raw(project["id"]) == current_snapshot and store.versions(project["id"]) == current_versions
            assert artifact_bytes(store, project) == current_files
        assert store.load_raw(project["id"], old_version) == old_snapshot
        historical = client.get(f"{url}/versions/{old_version}").json()
        assert artifact_bytes(store, historical) == old_files and old_path.read_bytes() == old_step
        assert_circular_step(client, historical, kind, direction, 5, [10, 8])
        exported = client.get(f"{url}/export/json?version={project['current_version']}")
        assert exported.status_code == 200, exported.text
        response = client.post("/api/v1/projects/imports/json", json=exported.json())
        assert response.status_code == 200, response.text
        imported = response.json()
        assert imported["id"] != project["id"] and imported["current_version"] == 1
        assert imported["sketches"][0] == saved
        assert_circular_step(client, imported, kind, direction, 6, [12, 11])
        assert_profile_preview(preview(client, f"/api/v1/projects/{imported['id']}", imported, saved), kind, direction, 6, [12, 11])
        assert store.load_raw(project["id"], old_version) == old_snapshot and old_path.read_bytes() == old_step


def test_radius_and_diameter_report_one_redundant_scalar_without_mutating_project(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_project(client)
        store = client.app.state.service.store
        snapshot, versions = store.load_raw(project["id"]), store.versions(project["id"])
        sketch = circular_profile()
        sketch["constraints"].append({"kind": "radius", "entity_ids": ["target"], "value": 5})
        solved = preview(client, url, project, sketch)
        assert solved["report"]["status"] == "overconstrained", solved["report"]
        assert solved["report"]["degrees_of_freedom"] == 0 and solved["report"]["redundant_constraints"] == 1
        assert solved["report"]["wire_count"] == solved["report"]["closed_wire_count"] == 1
        assert actual_circle(next(item for item in solved["entities"] if item["entity_id"] == "target"))[2] == pytest.approx(5, abs=1e-6)
        assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions


def old_stadium_project(client):
    project, url = blank_project(client)
    project = change(client, url, project, "apply_design_changes", {"idempotency_key": "old-stadium", "changes": [
        {"tool": "create_sketch", "arguments": {"sketch": stadium()}},
        {"tool": "create_feature", "arguments": {"feature": {"feature_id": "stadium-solid", "name": "有效旧实体", "type": "extrude",
            "parameters": {"sketch_id": "stadium", "length": 4}, "depends_on": []}}},
    ]})
    return project, url, assert_step_stadium(client, project, 20, 5)


def test_circular_relation_invalid_pairs_values_and_positions_preserve_real_step(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url, path = old_stadium_project(client)
        store = client.app.state.service.store
        snapshot, versions, files, previous_step = store.load_raw(project["id"]), store.versions(project["id"]), artifact_bytes(store, project), path.read_bytes()
        invalids = []
        pairs = {"concentric": [("target", "target"), ("target", "line"), ("target", "point"), ("reference", "missing"), ("target",)],
                 "diameter": [("line",), ("point",), ("missing",), ("reference", "target")]}
        for kind, entity_pairs in pairs.items():
            for pair in entity_pairs:
                sketch = circular_profile()
                sketch["sketch_id"] = "stadium"
                sketch["entities"].extend([{"entity_id": "line", "type": "line", "start": [0, 0], "end": [1, 0], "construction": True},
                    {"entity_id": "point", "type": "point", "position": [0, 0], "construction": True}])
                sketch["constraints"] = [{"kind": kind, "entity_ids": list(pair), **({"value": 10} if kind == "diameter" else {})}]
                invalids.append(sketch)
        for kind, field, value in [("concentric", "value", 1), ("concentric", "positions", [0, 1]),
                                  ("diameter", "value", 0), ("diameter", "value", -1), ("diameter", "value", "bad"), ("diameter", "positions", [0, 1])]:
            sketch = circular_profile()
            sketch["sketch_id"] = "stadium"
            constraint = next(item for item in sketch["constraints"] if item["kind"] == kind)
            constraint[field] = value
            invalids.append(sketch)
        for sketch in invalids:
            for tool in ("preview_sketch", "update_sketch"):
                response = client.post(url + "/tools", json={"tool": tool, "expected_version": project["current_version"], "arguments": {"sketch": sketch}})
                assert response.status_code == 422, response.text
                assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
                assert artifact_bytes(store, project) == files and path.read_bytes() == previous_step


@pytest.mark.parametrize("kind", ["concentric", "diameter"])
def test_fixed_circular_conflict_rejects_preview_and_batch_without_replacing_previous_step(tmp_path, kind):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url, path = old_stadium_project(client)
        store = client.app.state.service.store
        snapshot, versions, files, previous_step = store.load_raw(project["id"]), store.versions(project["id"]), artifact_bytes(store, project), path.read_bytes()
        failed = circular_profile()
        failed["sketch_id"] = "stadium"
        if kind == "diameter":
            failed["entities"][1]["center"] = [10, 8]
            next(item for item in failed["constraints"] if item["kind"] == "diameter")["value"] = 12
        failed["constraints"].append({"kind": "fixed", "entity_ids": ["target"]})
        rejected = preview(client, url, project, failed)
        assert rejected["report"]["status"] == "contradictory", rejected["report"]
        assert rejected["entities"] == [] and rejected["report"]["diagnostics"]
        for tool, arguments in [("update_sketch", {"sketch": failed}), ("apply_design_changes", {"idempotency_key": f"failed-{kind}", "changes": [
            {"tool": "update_sketch", "arguments": {"sketch": failed}},
            {"tool": "update_feature_parameters", "arguments": {"feature_id": "stadium-solid", "parameters": {"length": 8}}},
        ]})]:
            response = client.post(url + "/tools", json={"tool": tool, "expected_version": project["current_version"], "arguments": arguments})
            assert response.status_code == 422 and response.json()["detail"]["code"] == "geometry_failure", response.text
            assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
            assert artifact_bytes(store, project) == files and path.read_bytes() == previous_step
        assert_step_stadium(client, project, 20, 5)
