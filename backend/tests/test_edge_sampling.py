"""CadQuery length-mode samples and saved references across the sampling fix."""

import copy
import json
import math
from collections import OrderedDict
from hashlib import sha256

import cadquery as cq
import pytest
from fastapi.testclient import TestClient

from app import cad, topology
from app.main import create_app
from auth_helpers import login
from test_json_topology_origin import exported_document, selected_feature
from test_topology_references import saved_shape


def legacy_edge_signature(edge):
    # Preserve the old bug only to create actual pre-fix saved fingerprints.
    length = float(edge.Length())
    try:
        samples = [cad._topology_point(edge.positionAt(length * ratio, mode="length"))
                   for ratio in (0, 0.25, 0.5, 0.75, 1)]
    except Exception:
        point = cad._topology_point(edge.Center())
        samples = [point, point, point, point, point]
    descriptor = {
        "geometry_type": edge.geomType(), "length_mm": round(length, 6),
        "points": min(samples, list(reversed(samples))),
        "bbox": {key: cad._topology_coordinates(value) for key, value in cad._bbox(edge).items()},
    }
    return json.dumps(descriptor, sort_keys=True, separators=(",", ":"), allow_nan=False), descriptor


def semicircle(reverse=False, upper=True):
    start, end = cq.Vector(10, 0, 0), cq.Vector(-10, 0, 0)
    if reverse:
        start, end = end, start
    return cq.Edge.makeThreePointArc(start, cq.Vector(0, 10 if upper else -10, 0), end)


Q = math.sqrt(50)
ARC_POINTS = [[-10, 0, 0], [-Q, Q, 0], [0, 10, 0], [Q, Q, 0], [10, 0, 0]]


@pytest.mark.parametrize(("make_edge", "expected"), [
    (lambda: cq.Edge.makeLine(cq.Vector(2, 3, 4), cq.Vector(12, 3, 4)),
     [[2, 3, 4], [4.5, 3, 4], [7, 3, 4], [9.5, 3, 4], [12, 3, 4]]),
    (lambda: cq.Edge.makeLine(cq.Vector(0, 0, 0), cq.Vector(0, 0.4, 0)),
     [[0, 0, 0], [0, 0.1, 0], [0, 0.2, 0], [0, 0.3, 0], [0, 0.4, 0]]),
    (semicircle, ARC_POINTS),
    (lambda: semicircle(reverse=True), ARC_POINTS),
    (lambda: cq.Edge.makeCircle(10),
     [[10, 0, 0], [0, -10, 0], [-10, 0, 0], [0, 10, 0], [10, 0, 0]]),
], ids=["long-line", "short-line", "arc", "reversed-arc", "circle"])
def test_signature_samples_are_normalized_positions_on_real_edges(make_edge, expected):
    edge = make_edge()
    signature, descriptor = cad._edge_topology_signature(edge)
    assert json.loads(signature) == descriptor
    assert descriptor["length_mm"] == pytest.approx(edge.Length(), abs=1e-6)
    for point, expected_point in zip(descriptor["points"], expected, strict=True):
        assert point == pytest.approx(expected_point, abs=1e-6)
        assert edge.distance(cq.Vertex.makeVertex(*point)) < 1e-6
    assert legacy_edge_signature(edge)[0] != signature


def test_reversed_arc_has_same_signature_and_different_arc_stays_distinct():
    forward, reverse, other = semicircle(), semicircle(reverse=True), semicircle(upper=False)
    assert forward.distance(reverse) < 1e-7
    assert cad._edge_topology_signature(forward) == cad._edge_topology_signature(reverse)
    assert cad._edge_topology_signature(forward)[0] != cad._edge_topology_signature(other)[0]


def test_preview_midpoints_stay_on_trimmed_edges_and_reversed_duplicate_is_unselectable():
    solid = (cq.Workplane("XY").moveTo(10, 0).threePointArc((0, 10), (-10, 0))
             .close().extrude(7).val())
    assert solid.isValid() and len(solid.Solids()) == 1
    _, references = cad._topology_preview(solid, "half-cylinder", 1)
    for edge in solid.Edges():
        fingerprint = sha256(cad._edge_topology_signature(edge)[0].encode()).hexdigest()
        reference = next(item for item in references if item["fingerprint"] == fingerprint)
        assert reference["kind"] == "edge" and reference["selectable"]
        assert edge.distance(cq.Vertex.makeVertex(*reference["point_mm"])) < 1e-6
        assert reference["point_mm"] == pytest.approx(edge.positionAt(0.5, mode="length").toTuple(), abs=1e-6)

    duplicate = semicircle(reverse=True)
    compound = cq.Compound.makeCompound([solid, duplicate])
    _, duplicated_references = cad._topology_preview(compound, "half-cylinder", 1)
    fingerprint = sha256(cad._edge_topology_signature(duplicate)[0].encode()).hexdigest()
    duplicated = [item for item in duplicated_references if item["kind"] == "edge"
                  and item["fingerprint"] == fingerprint]
    assert len(duplicated) == 1
    assert duplicated[0]["selectable"] is False
    assert duplicated[0]["source_status"] == "untracked"


def artifact_digests(store):
    return {path: sha256(path.read_bytes()).hexdigest()
            for path in store.artifacts.rglob("*") if path.is_file()}


def test_imported_keys_from_old_fingerprints_are_missing_instead_of_guessed(tmp_path, monkeypatch):
    path = tmp_path / "fixed.step"
    cq.exporters.export(cq.Solid.makeBox(10, 8, 5), str(path))
    content = path.read_bytes()
    record = {"sha256": sha256(content).hexdigest(), "import_id": "fixed", "assumed_unit": "MM"}
    with monkeypatch.context() as old_sampling:
        old_sampling.setattr(cad, "_edge_topology_signature", legacy_edge_signature)
        original = cad._import_topology(cq.importers.importStep(str(path)).val(), record, "n000001")
        old_face_keys = [next(iter(topology.entries(original)[face][0])) for face in original.Faces()]
    rebuilt = cad._import_topology(cq.importers.importStep(str(path)).val(), record, "n000001")
    for key in old_face_keys:
        assert topology.resolve(rebuilt, "face", key) == ("missing", None)
    assert path.read_bytes() == content


@pytest.mark.parametrize("has_source_key", [True, False], ids=["proven-source", "legacy-fingerprint-only"])
def test_old_saved_selection_recompute_and_json_recover_only_with_proven_source(
        tmp_path, monkeypatch, has_source_key):
    monkeypatch.setattr(cad, "_SHAPES", OrderedDict())
    with TestClient(create_app(tmp_path, build=cad.build_geometry)) as client:
        login(client)
        with monkeypatch.context() as old_sampling:
            old_sampling.setattr(cad, "_edge_topology_signature", legacy_edge_signature)
            original, original_url = selected_feature(client, "fillet")
            store = client.app.state.service.store
            parameters = original["features"][-1]["parameters"]
            base = client.get(f"{original_url}/versions/{parameters['topology_design_version']}").json()
            _, base_shape = saved_shape(client, base)
            old_edge = next(edge for edge in base_shape.Edges()
                            if sha256(legacy_edge_signature(edge)[0].encode()).hexdigest()
                            == parameters["edge_fingerprint"])
            source = next(reference for reference in base["geometry"]["parts"][0]["topology_refs"]
                          if reference["fingerprint"] == parameters["edge_fingerprint"])
            assert source["source_status"] == "unique"
            assert source["source_keys"] == [parameters["edge_source_key"]]
            document = exported_document(client, original)
            project = original
            if not has_source_key:
                document = copy.deepcopy(document)
                document["project"]["features"][-1]["parameters"].pop("edge_source_key")
                imported = client.post("/api/v1/projects/imports/json", json=document)
                assert imported.status_code == 200, imported.text
                project = imported.json()
                assert project["features"][-1]["parameters"]["edge_source_key"] == ""
                document = exported_document(client, project)

        assert sha256(cad._edge_topology_signature(old_edge)[0].encode()).hexdigest() != parameters["edge_fingerprint"]
        assert parameters["edge_fingerprint"] not in {
            sha256(cad._edge_topology_signature(edge)[0].encode()).hexdigest() for edge in base_shape.Edges()}
        cad._SHAPES.clear()
        url = f"/api/v1/projects/{project['id']}"
        version = project["current_version"]
        snapshots = {item["version"]: store.load_raw(project["id"], item["version"])
                     for item in store.versions(project["id"])}
        versions = store.versions(project["id"])
        files = artifact_digests(store)
        old_path, old_shape = saved_shape(client, project)
        old_step = old_path.read_bytes()
        response = client.post(f"{url}/tools", json={
            "tool": "recompute_model", "expected_version": version, "arguments": {},
        })
        if has_source_key:
            assert response.status_code == 200, response.text
            recomputed = response.json()["project"]
            assert recomputed["current_version"] == version + 1
            assert recomputed["features"][-1]["parameters"] == parameters
            _, new_shape = saved_shape(client, recomputed)
            assert new_shape.Volume() == pytest.approx(old_shape.Volume(), rel=1e-7)
        else:
            assert response.status_code == 422, response.text
            assert response.json()["detail"]["code"] == "geometry_failure"
            assert "stale_edge_reference" in response.text
            assert store.versions(project["id"]) == versions
            assert artifact_digests(store) == files

        for historical_version, snapshot in snapshots.items():
            assert store.load_raw(project["id"], historical_version) == snapshot
        for path, digest in files.items():
            assert sha256(path.read_bytes()).hexdigest() == digest
        downloaded = client.get(f"{url}/export/step?version={version}")
        assert downloaded.status_code == 200 and downloaded.content == old_step

        before_import = client.get("/api/v1/projects").json()
        files = artifact_digests(store)
        cad._SHAPES.clear()
        imported = client.post("/api/v1/projects/imports/json", json=document)
        if has_source_key:
            assert imported.status_code == 200, imported.text
            restored = imported.json()
            assert restored["features"][-1]["parameters"] == parameters
            assert restored["features"][-1]["topology_origin"] == {
                "project_id": original["id"], "design_version": original["current_version"],
            }
            _, restored_shape = saved_shape(client, restored)
            assert restored_shape.Volume() == pytest.approx(old_shape.Volume(), rel=1e-7)
        else:
            assert imported.status_code == 422, imported.text
            assert imported.json()["detail"]["code"] == "geometry_failure"
            assert "stale_edge_reference" in imported.text
            assert client.get("/api/v1/projects").json() == before_import
            assert store.versions(project["id"]) == versions
            assert artifact_digests(store) == files
        for historical_version, snapshot in snapshots.items():
            assert store.load_raw(project["id"], historical_version) == snapshot
        for path, digest in files.items():
            assert sha256(path.read_bytes()).hexdigest() == digest
