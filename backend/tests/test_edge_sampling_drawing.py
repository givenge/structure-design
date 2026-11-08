"""Real STEP edge annotations across the normalized-length sampling correction."""
from sketch_fixtures import authored_arc

import copy
import math
from hashlib import sha256

import cadquery as cq
import pytest
from fastapi.testclient import TestClient

from app import cad, drawing
from app.main import create_app
from auth_helpers import login
from test_edge_sampling import legacy_edge_signature
from test_topology_references import change, saved_shape


def annotated_arc_project(client):
    response = client.post("/api/v1/projects", json={"template_id": "blank"})
    assert response.status_code == 200, response.text
    project = response.json()
    url = f"/api/v1/projects/{project['id']}"
    project = change(client, url, project, "apply_design_changes", {
        "idempotency_key": "arc-annotation-solid", "changes": [
            {"tool": "create_sketch", "arguments": {"sketch": {
                "sketch_id": "arc-profile", "name": "半圆截面", "plane": "XY",
                "entities": [
                    authored_arc({"entity_id": "arc", "type": "arc", "start": [10, 0],
                     "through": [0, 10], "end": [-10, 0]}),
                    {"entity_id": "chord", "type": "line", "start": [-10, 0], "end": [10, 0]},
                ],
                "constraints": [{"kind": "fixed", "entity_ids": [entity_id]}
                                for entity_id in ("arc", "chord")],
            }}},
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": "half-cylinder", "name": "半圆柱", "type": "extrude",
                "parameters": {"sketch_id": "arc-profile", "length": 7, "reverse": False},
                "depends_on": [],
            }}},
        ],
    })
    part = project["geometry"]["parts"][0]
    reference = next(item for item in part["topology_refs"]
                     if item["kind"] == "edge" and item["geometry_type"] == "CIRCLE"
                     and item["selectable"] and abs(item["point_mm"][2]) < 1e-6)
    response = client.post(f"{url}/drawing-annotations", json={
        "expected_version": project["current_version"], "annotation": {
            "annotation_id": "arc-position", "brep_part_id": part["part_id"],
            "brep_reference_id": reference["reference_id"],
            "brep_design_version": project["current_version"],
            "kind": "linear", "value": 0.1, "source_kind": "user_instruction",
            "source_reference": "用户指定的弧边位置公差",
        },
    })
    assert response.status_code == 200, response.text
    project = response.json()
    annotation = project["drawing_annotations"][0]
    reference = next(item for item in project["geometry"]["parts"][0]["topology_refs"]
                     if item["reference_id"] == annotation["brep_reference_id"])
    assert project["current_version"] == annotation["brep_design_version"] == reference["design_version"]
    return project, reference


def assert_target_on_projected_curve(paths, target):
    distances = []
    for path in paths:
        for start, end in zip(path, path[1:]):
            delta = [end[axis] - start[axis] for axis in range(2)]
            squared_length = sum(value * value for value in delta)
            fraction = (sum((target[axis] - start[axis]) * delta[axis] for axis in range(2))
                        / squared_length) if squared_length else 0
            fraction = min(1, max(0, fraction))
            distances.append(math.dist(target, [start[axis] + fraction * delta[axis] for axis in range(2)]))
    assert min(distances) <= 0.15
    for axis in range(2):
        coordinates = [point[axis] for path in paths for point in path]
        assert min(coordinates) - 0.15 <= target[axis] <= max(coordinates) + 0.15


def test_arc_position_leader_maps_unique_step_edge_and_reversed_curve(tmp_path, monkeypatch):
    with TestClient(create_app(tmp_path, build=cad.build_geometry)) as client:
        login(client)
        project, reference = annotated_arc_project(client)
        _, shape = saved_shape(client, project)
        matches = [edge for edge in shape.Edges()
                   if sha256(cad._edge_topology_signature(edge)[0].encode()).hexdigest()
                   == reference["fingerprint"]]
        assert len(matches) == 1
        edge = matches[0]
        assert edge.distance(cq.Vertex.makeVertex(*reference["point_mm"])) < 1e-6
        assert reference["point_mm"] == pytest.approx([0, 10, 0], abs=1e-6)
        position_at = cq.Edge.positionAt

        def normalized_position_at(edge, distance, mode="length"):
            if mode == "length":
                assert 0 <= distance <= 1, "CadQuery length mode requires an arc-length fraction"
            return position_at(edge, distance, mode=mode)

        monkeypatch.setattr(cq.Edge, "positionAt", normalized_position_at)
        pages, statuses = drawing._step_brep_annotation_pages(project, shape)
        assert statuses == {"arc-position": "同版 STEP 唯一映射，已生成位置引线"}
        assert len(pages) == 1
        assert_target_on_projected_curve(pages[0]["paths"], pages[0]["target"])

        reversed_edge = cq.Edge.makeThreePointArc(edge.endPoint(), edge.positionAt(0.5), edge.startPoint())
        assert cad._edge_topology_signature(reversed_edge)[0] == cad._edge_topology_signature(edge)[0]
        projection = drawing._brep_annotation_projection(reversed_edge, reference)
        assert projection is not None
        assert_target_on_projected_curve(projection[0], projection[1])


def test_legacy_arc_fingerprint_only_indexes_source_without_drawing_bad_point_or_changing_history(
        tmp_path, monkeypatch):
    preview = cad._topology_preview

    def legacy_preview(shape, fid, design_version):
        mesh, references = preview(shape, fid, design_version)
        edges = {sha256(legacy_edge_signature(edge)[0].encode()).hexdigest(): edge for edge in shape.Edges()}
        for reference in references:
            if reference["kind"] == "edge":
                edge = edges[reference["fingerprint"]]
                reference["point_mm"] = cad._topology_point(edge.positionAt(edge.Length() / 2, mode="length"))
        return mesh, references

    with TestClient(create_app(tmp_path, build=cad.build_geometry)) as client:
        login(client)
        with monkeypatch.context() as old_sampling:
            old_sampling.setattr(cad, "_edge_topology_signature", legacy_edge_signature)
            old_sampling.setattr(cad, "_topology_preview", legacy_preview)
            project, reference = annotated_arc_project(client)
        path, shape = saved_shape(client, project)
        arcs = [edge for edge in shape.Edges() if edge.geomType() == "CIRCLE"]
        assert min(edge.distance(cq.Vertex.makeVertex(*reference["point_mm"])) for edge in arcs) > 1
        assert reference["fingerprint"] not in {
            sha256(cad._edge_topology_signature(edge)[0].encode()).hexdigest() for edge in shape.Edges()}
        store = client.app.state.service.store
        snapshots = {item["version"]: store.load_raw(project["id"], item["version"])
                     for item in store.versions(project["id"])}
        original_project, original_step = copy.deepcopy(project), path.read_bytes()

        def reject_position_projection(*args, **kwargs):
            pytest.fail("An unmatched historical fingerprint must not draw its saved point_mm")

        monkeypatch.setattr(drawing, "_brep_annotation_projection", reject_position_projection)
        pages, statuses = drawing._step_brep_annotation_pages(project, shape)
        assert pages == []
        assert statuses == {"arc-position": "仅来源索引：同版 STEP 未找到该 B-rep 面/边"}
        rows = drawing._drawing_annotation_rows(project, statuses)
        assert len(rows) == 1 and rows[0][-1] == statuses["arc-position"]
        assert "用户指定的弧边位置公差" in rows[0][3]
        pdf = drawing.create_drawing_pdf(project, path, sha256(original_step).hexdigest(), None, None, None)
        assert pdf.startswith(b"%PDF")
        assert project == original_project
        assert path.read_bytes() == original_step
        for version, snapshot in snapshots.items():
            assert store.load_raw(project["id"], version) == snapshot
