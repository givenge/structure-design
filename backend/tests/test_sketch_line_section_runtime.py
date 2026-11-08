"""Public four-LINE Section union, complete native authority and real consumers."""
from copy import deepcopy
import hashlib
import hmac
import json
import math
import os
from pathlib import Path
import subprocess
import sys

import cadquery as cq
from OCP.BRepAlgoAPI import BRepAlgoAPI_Check
import pytest
from pydantic import ValidationError

from app import cad, topology
from app.domain import Datum, Feature, Project, Sketch, SketchSectionLoopSource
from app.sketch_projection import (ResolvedProjectionSketch, _capture_source, _live_context,
                                   preview_projected_sketch, resolve_projected_sketch, section_loop_input)
from app.sketch_section import resolve_line_section_loop
from app.sketch_solver import preview_sketch, solve_sketch
from test_sketch_projection_runtime import CREATED, root_project
from test_sketch_line_section_sources import POSITIVE_CASES, native_case


def write(directory, name, value):
    (directory / name).write_text(json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2) + "\n")


@pytest.fixture
def native(tmp_path):
    project = root_project(tmp_path / "root", datum=Datum(datum_id="top", name="交线面", kind="plane",
                          pose={"translation_mm": [0, 0, 2]}))
    return project


def target():
    return {"sketch_id": "loop", "name": "截面轮廓", "plane": "XY", "origin": [0, 0, 0],
            "datum_definition_id": "native", "datum_id": "top", "entities": [], "constraints": []}


def request(project, order=(0, 1, 2, 3)):
    profile, feature = project["sketches"][0], project["features"][0]
    references = project["geometry"]["parts"][0]["topology_refs"]
    pairs = []
    for entity in profile["entities"]:
        key = topology.source_key("prism", "root", "root-profile", [feature["created_at"], profile["created_at"]],
                                  "entity", entity["entity_id"], "side")
        found = [item for item in references if item["kind"] == "face" and item["source_keys"] == [key]]
        assert len(found) == 1 and found[0]["source_status"] == "unique"
        pairs.append({"entity_id": "section-" + entity["entity_id"], "reference_id": found[0]["reference_id"],
                      "fingerprint": found[0]["fingerprint"]})
    return {"definition_id": "native", "source_feature_id": "root", "part_id": "root", "design_version": project["current_version"],
            "constraint_id": "loop-operation", "face_references": [pairs[index] for index in order]}


def proposal(project, raw=None, selected=None):
    payload = {"project": project, "sketch": raw or target(), "source_version": project["current_version"],
               "section_request": selected or request(project)}
    result = preview_sketch(payload)
    assert "error" not in result, result
    return result


def adopted(project, result):
    project = deepcopy(project)
    project["sketches"].append(result["sketch"])
    return Project.model_validate(project).model_dump()


@pytest.mark.parametrize("order", [(0, 1, 2, 3), (2, 0, 3, 1), (3, 2, 1, 0)])
def test_complete_preview_keeps_face_entity_pairing_canonical_group_and_all_four_authorities(native, tmp_path, order):
    before = deepcopy(native)
    selected = request(native, order)
    result = proposal(native, selected=selected)
    assert native == before
    sketch = result["sketch"]
    assert sketch["created_at"] == sketch["modified_at"] and sketch["created_at"] != CREATED
    assert result["entities"] == sketch["entities"] and len(result["entities"]) == 4
    assert len(sketch["constraints"]) == 1 and all(item["construction"] for item in sketch["entities"])
    assert result["report"]["entity_count"] == 4 and result["report"]["constraint_count"] == 1
    assert result["report"]["degrees_of_freedom"] == 0 and result["report"]["status"] == "fully_constrained"
    relation = sketch["constraints"][0]
    source = relation["section_source"]
    assert set(source) == {"definition_id", "part_id", "source_feature_id", "source_feature_created_at", "design_version", "topology_origin", "components", "endpoints"}
    assert relation["entity_ids"] == [item["entity_id"] for item in source["components"]]
    assert [item["source_face_key"] for item in source["components"]] == sorted(item["source_face_key"] for item in source["components"])
    expected = {item["reference_id"]: item["entity_id"] for item in selected["face_references"]}
    assert all(expected[item["reference_id"]] == item["entity_id"] for item in source["components"])
    project = adopted(native, result)
    _, context = _live_context(project, "root")
    resolved = resolve_projected_sketch(project, sketch, context["shapes"], context["datums"], context["step_sources"])
    assert isinstance(resolved, ResolvedProjectionSketch) and resolved.projection_entity_ids == frozenset(relation["entity_ids"])
    assert solve_sketch(deepcopy(dict(resolved)))["status"] == "invalid_geometry"
    assert solve_sketch(deepcopy(dict(resolved)), resolved_projection_ids={relation["entity_ids"][0]})["status"] == "invalid_geometry"
    assert solve_sketch(resolved)["degrees_of_freedom"] == 0
    actual = resolve_line_section_loop(project, sketch, section_loop_input(source), context["shapes"]["root"], context["datums"], context["step_sources"], operation_id=relation["constraint_id"])
    entity_map = {item["entity_id"]: item for item in result["entities"]}
    for component, native_component in zip(source["components"], actual["components"]):
        assert entity_map[component["entity_id"]]["start"] == native_component["geometry"]["start"]
        assert entity_map[component["entity_id"]]["end"] == native_component["geometry"]["end"]
    assert _capture_source(project, sketch, source, context, section_operation_id=relation["constraint_id"]) == source
    write(tmp_path, "canonical-preview.json", result)


PUBLIC_SCOPE = [item for item in POSITIVE_CASES if item[0] not in ("base", "plane-move", "parameter-change", "author-order")]


@pytest.mark.parametrize("name,options", PUBLIC_SCOPE, ids=[item[0] for item in PUBLIC_SCOPE])
def test_public_loop_serialization_preserves_actual_shared_uv_across_the_native_subset(tmp_path, name, options):
    case = native_case(tmp_path / "native", **options)
    project = case["project"]
    project["geometry"] = cad.build_geometry(project, tmp_path / "catalog")
    assert project["geometry"]["status"] == "success"
    raw = case["target"]
    result = proposal(project, raw, request(project, (2, 0, 3, 1)))
    canonical = Sketch.model_validate(result["sketch"]).model_dump()
    assert len(canonical["entities"]) == len(raw["entities"]) + 4
    assert len(canonical["constraints"]) == len(raw["constraints"]) + 1
    relation = canonical["constraints"][-1]
    source = relation["section_source"]
    changed = deepcopy(project)
    changed["sketches"][-1] = canonical
    Project.model_validate(changed)
    _, context = _live_context(changed, "root")
    resolved = resolve_projected_sketch(changed, canonical, context["shapes"], context["datums"], context["step_sources"])
    assert resolved.projection_entity_ids == frozenset(relation["entity_ids"])
    assert solve_sketch(resolved)["degrees_of_freedom"] == 0
    actual = resolve_line_section_loop(changed, canonical, section_loop_input(source), context["shapes"]["root"],
                                      context["datums"], context["step_sources"], operation_id=relation["constraint_id"])
    entities = {item["entity_id"]: item for item in canonical["entities"]}
    for component, member in zip(source["components"], actual["components"]):
        assert entities[component["entity_id"]]["start"] == member["geometry"]["start"]
        assert entities[component["entity_id"]]["end"] == member["geometry"]["end"]
    write(tmp_path, "public-subset-preview.json", result)


@pytest.mark.parametrize("slot", range(4))
def test_every_current_face_pair_is_audited_and_each_entity_id_is_unused(native, slot):
    selected = request(native)
    selected["face_references"][slot]["fingerprint"] = "0" * 64
    result = preview_projected_sketch({"project": native, "sketch": target(), "source_version": 1, "section_request": selected})
    assert "invalid_section_selection" in result["error"]
    raw = target()
    entity_id = request(native)["face_references"][slot]["entity_id"]
    raw["entities"] = [{"entity_id": entity_id, "type": "line", "start": [0, 0], "end": [1, 0]}]
    result = preview_projected_sketch({"project": native, "sketch": raw, "source_version": 1, "section_request": request(native)})
    assert "invalid_projection_identity" in result["error"]


def test_first_capture_refuses_identical_geometry_with_replaced_actual_root_members(native):
    result = proposal(native)
    project = adopted(native, result)
    _, context = _live_context(project, "root")
    context["bodies"]["root"] = topology.copy(context["bodies"]["root"])
    with pytest.raises(cad.GeometryFailure, match="unsupported_section_stage"):
        _capture_source(project, result["sketch"], request(native), context, section_operation_id="loop-operation")


@pytest.mark.parametrize("fault", ["missing-component", "duplicate-face", "duplicate-entity", "duplicate-reference", "duplicate-axis", "unknown-endpoint", "broken-cycle", "component-order", "endpoint-order", "new-key-parent-alias", "version-reference"])
def test_strict_loop_source_union_requires_complete_canonical_connected_roles(native, fault):
    source = deepcopy(proposal(native)["sketch"]["constraints"][0]["section_source"])
    if fault == "missing-component":
        source["components"].pop()
    elif fault in ("duplicate-face", "duplicate-entity", "duplicate-reference"):
        field = {"duplicate-face": "source_face_key", "duplicate-entity": "entity_id", "duplicate-reference": "reference_id"}[fault]
        source["components"][0][field] = source["components"][1][field]
    elif fault == "duplicate-axis":
        source["endpoints"][0]["source_axial_edge_key"] = source["endpoints"][1]["source_axial_edge_key"]
    elif fault == "unknown-endpoint":
        source["components"][0]["endpoint_source_keys"] = sorted([topology.source_key("unknown"), source["components"][0]["endpoint_source_keys"][1]])
    elif fault == "broken-cycle":
        source["components"][0]["endpoint_source_keys"] = list(source["components"][1]["endpoint_source_keys"])
    elif fault == "component-order":
        source["components"].reverse()
    elif fault == "endpoint-order":
        source["endpoints"].reverse()
    elif fault == "new-key-parent-alias":
        source["components"][0]["component_source_key"] = source["endpoints"][0]["source_axial_edge_key"]
    else:
        source["design_version"] += 1
    with pytest.raises(ValidationError):
        SketchSectionLoopSource.model_validate(source)


@pytest.mark.parametrize("slot", range(4))
def test_each_loop_line_is_physically_locked_and_conflict_cannot_move_any_member(native, slot):
    result = proposal(native)
    raw = deepcopy(result["sketch"])
    entity = raw["entities"][slot]
    raw["constraints"].append({"constraint_id": "conflict", "kind": "length", "entity_ids": [entity["entity_id"]], "value": math.dist(entity["start"], entity["end"]) + 1})
    project = adopted(native, {"sketch": raw})
    _, context = _live_context(project, "root")
    resolved = resolve_projected_sketch(project, raw, context["shapes"], context["datums"], context["step_sources"])
    report, wires, edges = solve_sketch(resolved, return_entity_edges=True)
    assert report["status"] in ("contradictory", "invalid_geometry") and not wires and not edges


def consumer(project, result):
    project = adopted(project, result)
    project["current_version"] += 1
    project["geometry"] = None
    raw = project["sketches"][-1]
    ids = raw["constraints"][0]["entity_ids"]
    additions = []
    for index, entity_id in enumerate(ids):
        entity = next(item for item in raw["entities"] if item["entity_id"] == entity_id)
        copied = {**deepcopy(entity), "entity_id": "material" + str(index), "construction": False,
                  "start": list(entity["end"]), "end": list(entity["start"])}
        additions.append(copied)
        for endpoint, pair in enumerate(([entity_id, copied["entity_id"]], [copied["entity_id"], entity_id])):
            raw["constraints"].append({"constraint_id": "match" + str(index) + str(endpoint), "kind": "coincident",
                "entity_ids": pair, "driving": True, "value": None})
    raw["entities"].extend(additions)
    project["features"].append(Feature(feature_id="consumer", name="普通轮廓拉伸", type="extrude", depends_on=["root"],
        created_at=CREATED, modified_at=CREATED, parameters={"sketch_id": "loop", "length": 6, "reverse": False}).model_dump())
    project["part_definitions"][0]["source_feature_ids"].append("consumer")
    return Project.model_validate(project).model_dump()


def material(project, directory, width, depth=10, total_height=8):
    context = {}
    result = cad.build_geometry(project, directory, projection_context=context)
    assert result["status"] == "success", result["diagnostics"]
    memory = context["bodies"]["root"]
    exported = cad.build_geometry(project, directory)
    assert exported["status"] == "success", exported["diagnostics"]
    step_path = directory / "model.step"
    step = cq.importers.importStep(str(step_path)).val()
    expected = cq.Solid.makeBox(width, depth, total_height)
    comparisons = []
    for name, shape in (("memory", memory), ("STEP", step)):
        assert shape.isValid() and len(shape.Solids()) == 1 and BRepAlgoAPI_Check(shape.wrapped, False, True).IsValid()
        difference = [shape.cut(expected).Volume(), expected.cut(shape).Volume()]
        error = abs(shape.Volume() - width * depth * total_height)
        assert max(difference) <= 1e-8 and error <= 1e-7
        comparisons.append({"kind": name, "volume_mm3": shape.Volume(), "volume_error_mm3": error, "bidirectional_difference_mm3": difference})
    write(directory, "material.json", {"results": comparisons, "STEP_sha256": hashlib.sha256(step_path.read_bytes()).hexdigest()})
    return exported, context


def test_ordinary_four_line_consumer_and_root_parameter_refresh_preserve_declared_sources(native, tmp_path):
    result = proposal(native)
    project = consumer(native, result)
    geometry, context = material(project, tmp_path / "initial", 20)
    raw = project["sketches"][-1]
    source = deepcopy(raw["constraints"][0]["section_source"])
    resolved = resolve_projected_sketch(project, raw, context["shapes"], context["datums"], context["step_sources"])
    assert resolved.projection_entity_ids == frozenset(raw["constraints"][0]["entity_ids"])
    assert any(topology.resolve(context["bodies"]["root"], "face", item["source_face_key"])[0] != "unique"
               or not topology.resolve(context["bodies"]["root"], "face", item["source_face_key"])[1].isSame(
                   topology.resolve(context["shapes"]["root"], "face", item["source_face_key"])[1]) for item in source["components"])
    points = [[0, 0], [26, 0], [26, 10], [0, 10]]
    for index, entity in enumerate(project["sketches"][0]["entities"]):
        entity.update(start=points[index], end=points[(index + 1) % 4])
    project["current_version"] += 1
    geometry, context = material(project, tmp_path / "width-changed", 26)
    assert project["sketches"][-1]["constraints"][0]["section_source"] == source
    resolved = resolve_projected_sketch(project, project["sketches"][-1], context["shapes"], context["datums"], context["step_sources"])
    assert sorted(round(math.dist(item["start"], item["end"]), 10) for item in resolved["entities"] if item["entity_id"] in resolved.projection_entity_ids) == [10, 10, 26, 26]
    write(tmp_path, "consumer-refresh-project.json", project)
    code = """import json,sys
from app.cad import build_geometry
project=json.load(open(sys.argv[1])); result=build_geometry(project,sys.argv[2]); print(json.dumps(result)); sys.exit(0 if result['status']=='success' else 1)
"""
    fresh = tmp_path / "fresh"
    process = subprocess.run([sys.executable, "-c", code, str(tmp_path / "consumer-refresh-project.json"), str(fresh)],
                             cwd=Path(__file__).resolve().parents[1], text=True, capture_output=True, timeout=60)
    assert process.returncode == 0, process.stdout + process.stderr
    actual = cq.importers.importStep(str(fresh / "model.step")).val()
    expected = cq.Solid.makeBox(26, 10, 8)
    differences = [actual.cut(expected).Volume(), expected.cut(actual).Volume()]
    assert actual.isValid() and len(actual.Solids()) == 1 and max(differences) <= 1e-8
    write(fresh, "fresh-material.json", {"volume_mm3": actual.Volume(), "bidirectional_difference_mm3": differences,
        "STEP_sha256": hashlib.sha256((fresh / "model.step").read_bytes()).hexdigest()})


def test_projection_and_loop_coexist_with_five_exact_derived_entities(native):
    result = proposal(native)
    project = adopted(native, result)
    reference = next(item for item in native["geometry"]["parts"][0]["topology_refs"] if item["kind"] == "edge"
                     and item["geometry_type"] == "LINE" and item["source_status"] == "unique" and item["selectable"]
                     and len(item["derived_points"]) == 2 and all(point["point_mm"][2] == 4 for point in item["derived_points"]))
    projection = {"source_feature_id": "root", "part_id": "root", "design_version": 1, "reference_id": reference["reference_id"],
                  "fingerprint": reference["fingerprint"], "entity_id": "projected-line", "constraint_id": "projection"}
    refreshed = preview_sketch({"project": project, "sketch": result["sketch"], "source_version": 1, "projection_request": projection})
    assert "error" not in refreshed, refreshed
    assert len(refreshed["entities"]) == 5 and refreshed["report"]["constraint_count"] == 2 and refreshed["report"]["degrees_of_freedom"] == 0
    assert refreshed["sketch"]["constraints"][0]["section_source"] == result["sketch"]["constraints"][0]["section_source"]


def test_recomputed_fake_axial_role_is_structurally_valid_but_grants_no_native_identity(native):
    from app.sketch_section import _line_loop_key
    result = proposal(native)
    project = adopted(native, result)
    raw = project["sketches"][-1]
    source = raw["constraints"][0]["section_source"]
    endpoint = source["endpoints"][0]
    old = endpoint["endpoint_source_key"]
    endpoint["source_axial_edge_key"] = topology.source_key("unrelated-native-axis")
    new = _line_loop_key(raw, source, "loop-operation", "vertex", endpoint["source_axial_edge_key"])
    endpoint["endpoint_source_key"] = new
    source["endpoints"].sort(key=lambda item: item["endpoint_source_key"])
    entities = {item["entity_id"]: item for item in raw["entities"]}
    for item in source["components"]:
        points = {new if key == old else key: point for key, point in zip(item["endpoint_source_keys"], (entities[item["entity_id"]]["start"], entities[item["entity_id"]]["end"]))}
        item["endpoint_source_keys"] = sorted(points)
        entities[item["entity_id"]].update(start=points[item["endpoint_source_keys"][0]], end=points[item["endpoint_source_keys"][1]])
    Project.model_validate(project)
    _, context = _live_context(project, "root")
    with pytest.raises(cad.GeometryFailure, match="invalid_section_identity"):
        resolve_projected_sketch(project, raw, context["shapes"], context["datums"], context["step_sources"])


@pytest.mark.parametrize("fault", ["component", "endpoint", "operation", "target-creator", "entity-order", "shared-coordinate"])
def test_project_contract_and_native_resolution_reject_forged_group_roles(native, fault):
    result = proposal(native)
    project = adopted(native, result)
    raw = project["sketches"][-1]
    source = raw["constraints"][0]["section_source"]
    if fault == "component":
        source["components"][0]["component_source_key"] = topology.source_key("forged-component")
    elif fault == "endpoint":
        old = source["endpoints"][0]["endpoint_source_key"]
        new = topology.source_key("forged-endpoint")
        source["endpoints"][0]["endpoint_source_key"] = new
        source["endpoints"].sort(key=lambda item: item["endpoint_source_key"])
        for item in source["components"]:
            item["endpoint_source_keys"] = sorted(new if key == old else key for key in item["endpoint_source_keys"])
    elif fault == "operation":
        raw["constraints"][0]["constraint_id"] = "changed-operation"
    elif fault == "target-creator":
        raw["created_at"] = "2026-11-08T09:00:00+00:00"
    elif fault == "entity-order":
        raw["constraints"][0]["entity_ids"].reverse()
    else:
        raw["entities"][0]["start"][0] += .1
    with pytest.raises(ValidationError):
        Project.model_validate(project)


def test_cli_hmac_covers_the_complete_paired_loop_snapshot_and_fresh_resolution(native, tmp_path):
    key = os.urandom(32)
    payload = {"project": native, "sketch": target(), "source_version": 1, "section_request": request(native, (2, 0, 3, 1)), "_response_key": key.hex()}
    process = subprocess.run([sys.executable, "-m", "app.sketch_solver"], input=json.dumps(payload), text=True,
        capture_output=True, cwd=Path(__file__).resolve().parents[1], timeout=60)
    assert process.returncode == 0, process.stderr
    result = json.loads(process.stdout)
    mac = result.pop("_response_mac")
    signed = json.dumps(result, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    assert hmac.compare_digest(mac, hmac.digest(key, signed, "sha256").hex())
    assert "error" not in result and len(result["sketch"]["constraints"][0]["entity_ids"]) == 4
    for slot in range(4):
        changed = deepcopy(result)
        changed["entities"][slot]["start"][0] += 1
        changed["sketch"]["entities"][slot]["start"][0] += 1
        altered = json.dumps(changed, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        assert not hmac.compare_digest(mac, hmac.digest(key, altered, "sha256").hex())
    write(tmp_path, "fresh-cli-authoritative-preview.json", result)
