"""Unimplemented solver-weld provenance baseline, with independent real CAD gates."""

import copy
import hashlib
import json

import cadquery as cq
import pytest
from fastapi.testclient import TestClient
from OCP.TopExp import TopExp

from app import topology
from app.cad import _plane_for_sketch, build_geometry
from app.main import create_app
from auth_helpers import login
from test_coincident_sketch_topology import line_sketch, shared_arc_sketch, solved
from test_curve_handle_probe import candidate_map
from test_reshape_wire_loft_probe import formal_reshaped_wires
from test_shared_wire_feature_topology import sweep_path
from test_topology_references import change


CASES = ("extrude", "loft-smooth", "loft-ruled", "sweep")
GAP = 0.5e-6


def inputs(case):
    if case == "sweep":
        path = sweep_path("elbow")
        path["entities"][0]["end"][1] -= GAP
        sketches = [shared_arc_sketch(), path]
        parameters = {"profile_sketch_id": "profile", "path_sketch_id": "path", "operation": "add"}
    elif case.startswith("loft"):
        sketches = [{**line_sketch("weld"), "sketch_id": f"section{index}", "origin": [0, 0, 8 * index]}
                    for index in range(2)]
        parameters = {"section_sketch_ids": [item["sketch_id"] for item in sketches],
                      "ruled": case == "loft-ruled", "operation": "add"}
    else:
        sketches = [line_sketch("weld")]
        parameters = {"sketch_id": "profile", "length": 5, "reverse": False}
    return sketches, {"feature_id": "weld", "name": f"Solver weld {case}",
                      "type": "loft" if case.startswith("loft") else case,
                      "depends_on": [], "parameters": parameters}


def input_identity(sketch):
    item = solved(sketch, origin=sketch.get("origin", [0, 0, 0]))
    authors, wire = item[4], item[1][0]
    mapping = candidate_map(authors, wire.Edges())
    assert len(item[1]) == 1 and wire.isValid()
    assert all(len(matches) == 1 for matches in mapping.values())
    assert len({matches[0] for matches in mapping.values()}) == len(authors)
    assert all(not edge.isSame(actual) for edge in authors.values() for actual in wire.Edges())
    if sketch["sketch_id"] == "path":
        assert not wire.IsClosed() and len(wire.Edges()) == 2
    else:
        assert wire.IsClosed() and item[0]["closed_wire_count"] == 1
    identity = {"sketch_id": sketch["sketch_id"], "status": item[0]["status"],
                "closed": wire.IsClosed(), "author_count": len(authors),
                "solver_edge_count": len(wire.Edges()), "curve_context_mapping": mapping,
                "original_vertices": {entity_id: [vertex.Center().toTuple() for vertex in edge.Vertices()]
                                      for entity_id, edge in authors.items()}}
    return item, identity


def legacy_shape(case, sketches):
    data, identities = [], []
    for sketch in sketches:
        item, identity = input_identity(sketch)
        data.append(item)
        identities.append(identity)
    world = [item[1][0].copy().moved(_plane_for_sketch(item[0], item[2]).location) for item in data]
    if case == "extrude":
        shape = cq.Solid.extrudeLinear(world[0], [], cq.Vector(0, 0, 5))
    elif case.startswith("loft"):
        shape = cq.Solid.makeLoft(world, case == "loft-ruled")
    else:
        shape = cq.Solid.sweep(world[0], [], world[1], True, False)
    assert shape.isValid() and len(shape.Solids()) == 1
    return shape, identities


@pytest.fixture
def public_case(request, tmp_path):
    case = request.param
    sketches, root = inputs(case)
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    legacy, identities = legacy_shape(case, copy.deepcopy(sketches))
    legacy_path = evidence / "legacy.step"
    cq.exporters.export(legacy, str(legacy_path))
    baseline = cq.importers.importStep(str(legacy_path)).val()
    assert baseline.isValid() and len(baseline.Solids()) == 1
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        response = client.post("/api/v1/projects", json={"template_id": "blank"})
        assert response.status_code == 200, response.text
        project = response.json()
        url = f"/api/v1/projects/{project['id']}"
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": f"solver-weld-{case}", "changes": [
                *[{"tool": "create_sketch", "arguments": {"sketch": sketch}} for sketch in sketches],
                {"tool": "create_feature", "arguments": {"feature": root}},
            ],
        })
        assert project["geometry"]["design_version"] == project["current_version"]
        assert project["geometry"]["exact"]["valid"]
        download = client.get(f"{url}/export/step?version={project['current_version']}")
        assert download.status_code == 200, download.text
        product_path = evidence / "product.step"
        product_path.write_bytes(download.content)
        product = cq.importers.importStep(str(product_path)).val()
        assert product.isValid() and len(product.Solids()) == 1
        differences = [product.cut(baseline).Volume(), baseline.cut(product).Volume()]
        assert all(abs(value) < 1e-6 for value in differences), differences
        assert product.Volume() == pytest.approx(project["geometry"]["exact"]["volume_mm3"], rel=1e-7)
        assert product.Volume() == pytest.approx(baseline.Volume(), rel=1e-7)
        report = {"case": case, "design_version": project["current_version"], "source_inputs": sketches,
                  "source_identities": identities,
                  "saved_inputs": project["sketches"], "saved_feature": project["features"][0],
                  "sketch_reports": project["geometry"]["sketch_reports"],
                  "public_references": [item for part in project["geometry"]["parts"]
                                        for item in part["topology_refs"]],
                  "material": {"product_volume_mm3": product.Volume(), "legacy_volume_mm3": baseline.Volume(),
                               "STEP_bidirectional_difference_mm3": differences,
                               "product_STEP_sha256": hashlib.sha256(download.content).hexdigest(),
                               "legacy_STEP_sha256": hashlib.sha256(legacy_path.read_bytes()).hexdigest(),
                               "valid": True, "solid_count": 1}}
        (evidence / "baseline-evidence.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        yield case, project, report, evidence


def expected_sources(case, project):
    root = project["features"][0]
    sketches = {item["sketch_id"]: item for item in project["sketches"]}
    if case == "extrude":
        origin = ["prism", "weld", "profile", [root["created_at"], sketches["profile"]["created_at"]]]
        return [("face", topology.source_key(*origin, "entity", f"line{index}", "side")) for index in range(4)] + [
            ("face", topology.source_key(*origin, "cap", role)) for role in ("start", "end")] + [
            ("edge", topology.source_key(*origin, "entity", f"line{index}", role))
            for index in range(4) for role in ("start", "end")]
    if case.startswith("loft"):
        ids = root["parameters"]["section_sketch_ids"]
        result = []
        for section_id, role in zip(ids, ("start", "end")):
            origin = ["loft", "weld", section_id, [root["created_at"], sketches[section_id]["created_at"]]]
            result.append(("face", topology.source_key(*origin, "cap", role)))
            result.extend(("edge", topology.source_key(*origin, "section", section_id, "entity", f"line{index}", "boundary"))
                          for index in range(4))
        return result
    origin = ["sweep", "weld", "profile", "path",
              [root["created_at"], sketches["profile"]["created_at"], sketches["path"]["created_at"]]]
    return [("face", topology.source_key(*origin, "cap", role)) for role in ("start", "end")] + [
        ("face", topology.source_key(*origin, "entity", entity_id, "path", path_id, "side"))
        for entity_id in ("chord-a", "radial-start", "outer-b", "radial-end")
        for path_id in ("trajectory", "continuation")]


@pytest.mark.parametrize("public_case", CASES, indirect=True)
def test_solver_weld_public_inputs_and_independent_real_step_material(public_case):
    case, project, report, _ = public_case
    assert report["material"]["valid"]
    if case == "extrude":
        assert report["material"]["product_volume_mm3"] == pytest.approx(400, rel=1e-7)
    elif case.startswith("loft"):
        assert report["material"]["product_volume_mm3"] == pytest.approx(640, rel=1e-7)
    assert all(item["created_at"] for item in project["sketches"])
    assert project["features"][0]["created_at"]


@pytest.mark.parametrize("public_case", CASES, indirect=True)
def test_solver_weld_public_source_catalogue_requires_actual_authored_descendants(public_case):
    case, project, report, evidence = public_case
    expected = expected_sources(case, project)
    checks = [{"kind": kind, "source_key": key, "matches": [item for item in report["public_references"]
               if item["kind"] == kind and key in item["source_keys"]]} for kind, key in expected]
    (evidence / "expected-source-checks.json").write_text(json.dumps(checks, ensure_ascii=False, indent=2) + "\n")
    for check in checks:
        assert len(check["matches"]) == 1, {"missing_authored_descendant": check,
                                          "actual_statuses": sorted({item["source_status"] for item in report["public_references"]})}
        selected = check["matches"][0]
        assert selected["source_status"] == "unique" and selected["selectable"], check


@pytest.mark.parametrize("public_case", ["extrude"], indirect=True)
def test_solver_weld_public_merged_vertex_roles_cannot_be_unique(public_case):
    _, project, report, evidence = public_case
    root, sketch = project["features"][0], project["sketches"][0]
    origin = ["prism", "weld", "profile", [root["created_at"], sketch["created_at"]]]
    checks = []
    for adjacent in (["line0", "line1"], ["line1", "line2"], ["line2", "line3"], ["line0", "line3"]):
        for role in ("start", "end"):
            key = topology.source_key(*origin, "vertex", adjacent, role)
            checks.append({"source_key": key, "adjacent": adjacent, "role": role,
                           "matches": [item for item in report["public_references"]
                                       if item["kind"] == "vertex" and key in item["source_keys"]]})
    (evidence / "expected-merged-vertex-checks.json").write_text(json.dumps(checks, indent=2) + "\n")
    for check in checks:
        assert len(check["matches"]) == 1, {"missing_merged_vertex_provenance": check}
        selected = check["matches"][0]
        assert selected["source_status"] == "ambiguous" and selected["selectable"], check


def test_solver_weld_formal_vertex_merge_counts_actual_inputs_and_preserves_ambiguity(tmp_path):
    item = solved(line_sketch("weld"))
    authors = item[4]
    original_vertices = {}
    for entity_id, edge in authors.items():
        for role, vertex in (("first", TopExp.FirstVertex_s(edge.wrapped, True)),
                             ("last", TopExp.LastVertex_s(edge.wrapped, True))):
            source = topology.source_key("solver-weld-baseline-input", entity_id, role)
            original_vertices[cq.Shape.cast(vertex)] = source
    assert len(original_vertices) == 8
    original_points = {vertex: vertex.Center().toTuple() for vertex in original_vertices}
    original = cq.Compound.makeCompound(list(authors.values()))
    topology.attach(original, {vertex: ({source}, False) for vertex, source in original_vertices.items()})
    wires, _, reshape, _ = formal_reshaped_wires(authors)
    assert len(wires) == 1 and wires[0].IsClosed() and wires[0].isValid()
    members = set(wires[0].Vertices())
    groups = {}
    for vertex, source in original_vertices.items():
        target = cq.Shape.cast(reshape.Apply(vertex.wrapped))
        modified = [cq.Shape.cast(value) for value in reshape.History().Modified(vertex.wrapped)]
        assert target in members
        assert target.isSame(vertex) or any(target.isSame(value) for value in modified)
        groups.setdefault(target, []).append((vertex, source))
    assert len(groups) == 4 and all(len(contributors) == 2 for contributors in groups.values())
    tracked = topology.history(wires[0], [original], reshape.History())
    records = []
    for target, contributors in groups.items():
        keys, uncertain = topology.entries(tracked)[target]
        expected = {source for _, source in contributors}
        assert keys == expected and uncertain
        assert topology.describe(tracked, target)["source_status"] == "ambiguous"
        assert all(topology.resolve(tracked, "vertex", source)[0] == "ambiguous" for source in expected)
        first, last = (cq.Vector(*original_points[vertex]) for vertex, _ in contributors)
        records.append({"distinct_actual_input_count": len(contributors), "direct_actual_output_count": 1,
                        "source_keys": sorted(expected), "uncertain": uncertain,
                        "original_input_points_mm": [original_points[vertex] for vertex, _ in contributors],
                        "input_separation_mm": (last - first).Length,
                        "actual_output_point_mm": target.Center().toTuple()})
    assert sum(record["input_separation_mm"] == pytest.approx(GAP, abs=1e-10) for record in records) == 1
    assert sum(record["input_separation_mm"] == 0 for record in records) == 3
    (tmp_path / "formal-vertex-merge-evidence.json").write_text(json.dumps(records, indent=2) + "\n")
