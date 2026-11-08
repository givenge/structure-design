"""Public single-circle Section authority and downstream native CAD material."""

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
from OCP.BRepAdaptor import BRepAdaptor_Curve
import pytest
from pydantic import ValidationError

from app import topology
from app.cad import build_geometry
from app.domain import Datum, Feature, Project, Sketch, SketchConstraint, SketchSectionSource, brep_reference_id
from app.sketch_projection import _live_context, resolve_drawing_projections, resolve_projected_sketch
from app.sketch_section import resolve_circle_section, section_component_key
from app.sketch_solver import preview_sketch, solve_sketch
from test_sketch_circular_projection_runtime import CREATED, fresh_build, material, resize, root_project, target


def record(name, data):
    if directory := os.environ.get("SECTION_CORE_EVIDENCE"):
        path = Path(directory)
        path.mkdir(parents=True, exist_ok=True)
        (path / (name + ".json")).write_text(json.dumps(data, ensure_ascii=False, indent=2))


def side_face(project):
    rows = [row for row in project["geometry"]["parts"][0]["topology_refs"]
            if row["kind"] == "face" and row["geometry_type"] == "CYLINDER"]
    assert len(rows) == 1 and rows[0]["source_status"] == "unique" and len(rows[0]["source_keys"]) == 1
    return rows[0]


def section_request(project, face=None):
    face = face or side_face(project)
    return {"definition_id": "native", "source_feature_id": "root", "part_id": "root",
            "reference_id": face["reference_id"], "fingerprint": face["fingerprint"],
            "design_version": project["current_version"], "entity_id": "section-circle", "constraint_id": "section-operation"}


def section_proposal(project, raw=None, request=None):
    result = preview_sketch({"project": project, "sketch": raw or target(), "source_version": project["current_version"],
                             "section_request": request or section_request(project)})
    assert "error" not in result, result
    assert result["report"]["status"] == "fully_constrained" and result["report"]["degrees_of_freedom"] == 0
    assert result["entities"] == result["sketch"]["entities"]
    return result


@pytest.fixture(scope="module")
def native_project(tmp_path_factory):
    project = root_project(tmp_path_factory.mktemp("section-root"),
                           datum=Datum(datum_id="top", name="交线面", kind="plane", pose={"translation_mm": [0, 0, 2]}))
    return project


@pytest.fixture(scope="module")
def captured(native_project):
    result = section_proposal(native_project)
    record("first-authoritative-preview", result)
    record("first-authoritative-payload", {"project": native_project, "sketch": target(), "source_version": 1,
                                           "section_request": section_request(native_project)})
    return result


def test_first_preview_canonical_creator_actual_new_circle_and_exact_authority(native_project, captured):
    before = deepcopy(native_project)
    draft = target()
    draft.pop("created_at")
    draft.pop("modified_at")
    result = section_proposal(native_project, draft)
    assert native_project == before
    raw, entity = result["sketch"], result["entities"][0]
    assert raw["created_at"] == raw["modified_at"] and raw["created_at"] != CREATED
    assert entity == {"entity_id": "section-circle", "type": "circle", "center": [0, 0], "radius": 8, "construction": True}
    relation = raw["constraints"][0]
    source = relation["section_source"]
    assert relation["kind"] == "model_section" and "projection_source" not in relation
    assert source["endpoint_source_keys"] == []
    assert set(source) == {"definition_id", "part_id", "source_feature_id", "source_feature_created_at", "source_face_key",
                           "component_source_key", "endpoint_source_keys", "reference_id", "fingerprint", "design_version", "topology_origin"}
    assert source["source_face_key"] == side_face(native_project)["source_keys"][0]
    assert source["component_source_key"] == section_component_key(raw, source, relation["constraint_id"])
    assert solve_sketch(raw)["status"] == "invalid_geometry"
    project = deepcopy(native_project)
    project["sketches"].append(raw)
    Project.model_validate(project)
    _, context = _live_context(project, "root")
    section = resolve_circle_section(project, raw, source, context["shapes"]["root"], context["datums"], context["step_sources"],
                                    operation_id=relation["constraint_id"])
    curve = BRepAdaptor_Curve(section["edge"].wrapped)
    assert math.dist(curve.Circle().Location().Coord(), [0, 0, 2]) <= 1e-9
    assert abs(curve.LastParameter() - curve.FirstParameter() - math.tau) * curve.Circle().Radius() <= 1e-9
    assert not any(section["edge"].isSame(edge) for edge in context["shapes"]["root"].Edges())
    assert topology.describe(section["shape"], section["edge"].Vertices()[0])["source_status"] == "untracked"
    resolved = resolve_projected_sketch(project, raw, context["shapes"], context["datums"], context["step_sources"])
    report, _, edges = solve_sketch(resolved, return_entity_edges=True)
    assert report["status"] == "fully_constrained" and report["degrees_of_freedom"] == 0 and len(edges) == 1
    repeated = preview_sketch({"project": native_project, "sketch": raw, "source_version": 1})
    assert "error" not in repeated and repeated["sketch"] == raw
    record("authority-and-real-section", {"preview": result, "provenance": section["provenance"], "report": report})


def test_concentric_equal_consumer_recovers_declared_root_after_final_side_consumed(native_project, captured, tmp_path):
    project = deepcopy(native_project)
    raw = deepcopy(captured["sketch"])
    source = raw["constraints"][0]["section_source"]
    raw["entities"].append({"entity_id": "profile", "type": "circle", "center": [0, 0], "radius": 8, "construction": False})
    raw["constraints"].extend([{"constraint_id": "equal", "kind": "equal", "entity_ids": ["section-circle", "profile"]},
                               {"constraint_id": "center", "kind": "concentric", "entity_ids": ["section-circle", "profile"]}])
    project["sketches"].append(Sketch.model_validate(raw).model_dump())
    project["features"].append(Feature(feature_id="add", name="交线拉伸", type="extrude", depends_on=["root"],
                                       created_at=CREATED, modified_at=CREATED,
                                       parameters={"sketch_id": "linked", "length": 6, "reverse": False}).model_dump())
    project["part_definitions"][0]["source_feature_ids"].append("add")
    project["current_version"] += 1
    records = []
    for index, (radius, z) in enumerate(((8, 2), (10, 2), (10, 1))):
        if index == 1:
            resize(project, radius)
        if index == 2:
            project["part_definitions"][0]["datums"][0]["pose"]["translation_mm"][2] = z
            project["current_version"] += 1
        project["geometry"] = None
        Project.model_validate(project)
        directory = tmp_path / str(index)
        context = {}
        memory_result = build_geometry(project, directory, projection_context=context)
        assert memory_result["status"] == "success", memory_result["diagnostics"]
        result = build_geometry(project, directory)
        assert result["status"] == "success", result["diagnostics"]
        expected = cq.Solid.makeCylinder(radius, z + 6)
        memory = material(context["bodies"]["root"], expected)
        step_path = directory / "model.step"
        step = material(cq.importers.importStep(str(step_path)).val(), expected)
        root_status, root_face = topology.resolve(context["shapes"]["root"], "face", source["source_face_key"])
        final_status, final_face = topology.resolve(context["bodies"]["root"], "face", source["source_face_key"])
        assert root_status == "unique" and (final_status != "unique" or not root_face.isSame(final_face))
        derived = result["projection_sketches"][0]
        assert derived["entities"][0]["radius"] == radius and derived["constraints"][0]["section_source"] == source
        report = next(row for row in result["sketch_reports"] if row["sketch_id"] == "linked")
        assert report["degrees_of_freedom"] == 0 and report["closed_wire_count"] == 1
        assert report["plane_frame"]["origin_mm"][2] == z and result["design_version"] == project["current_version"]
        project["geometry"], project["sketches"][1] = result, derived
        fresh_directory = tmp_path / (str(index) + "-fresh")
        fresh = fresh_build(project, fresh_directory)
        fresh_step = material(cq.importers.importStep(str(fresh_directory / "model.step")).val(), expected)
        assert fresh["projection_sketches"] == result["projection_sketches"]
        drawing = resolve_drawing_projections(project)
        drawing_sketch = next(row for row in drawing["sketches"] if row["sketch_id"] == "linked")
        assert drawing_sketch["entities"][0]["radius"] == radius and solve_sketch(drawing_sketch)["degrees_of_freedom"] == 0
        records.append({"radius_mm": radius, "plane_z_mm": z, "memory": memory, "STEP": step,
                        "fresh_process_STEP": fresh_step, "STEP_sha256": hashlib.sha256(step_path.read_bytes()).hexdigest(), "report": report,
                        "root_face_status": root_status, "final_face_status": final_status,
                        "root_final_same": final_status == "unique" and root_face.isSame(final_face)})
    record("consumer-root-and-final-material", records)


@pytest.mark.parametrize("field,value", [("endpoint_source_keys", ["topo_" + "a" * 64]), ("source_face_key", "topo_" + "f" * 64),
                                         ("reference_id", "brep_" + "a" * 64), ("design_version", True),
                                         ("unexpected", "extra"), ("component_source_key", "bad")])
def test_section_source_rejects_invalid_schema_or_face_identity(captured, field, value):
    source = deepcopy(captured["sketch"]["constraints"][0]["section_source"])
    if field == "source_face_key":
        value = source["component_source_key"]
    source[field] = value
    with pytest.raises(ValidationError):
        SketchSectionSource.model_validate(source)


@pytest.mark.parametrize("field", ["definition_id", "part_id", "source_feature_id", "source_feature_created_at", "source_face_key",
                                  "component_source_key", "endpoint_source_keys", "reference_id", "fingerprint", "design_version"])
def test_section_source_requires_every_captured_field(captured, field):
    source = deepcopy(captured["sketch"]["constraints"][0]["section_source"])
    source.pop(field)
    with pytest.raises(ValidationError):
        SketchSectionSource.model_validate(source)


@pytest.mark.parametrize("change", ["wrong-kind", "source-missing", "both-sources", "non-driving", "value", "positions", "multiple-entities"])
def test_section_relation_rejects_invalid_argument_contract(captured, change):
    relation = deepcopy(captured["sketch"]["constraints"][0])
    if change == "wrong-kind":
        relation["kind"] = "fixed"
    elif change == "source-missing":
        relation.pop("section_source")
    elif change == "both-sources":
        face_source = relation["section_source"]
        relation["projection_source"] = {key: value for key, value in face_source.items() if key not in ("source_face_key", "component_source_key")}
        relation["projection_source"]["source_key"] = face_source["source_face_key"]
        relation["projection_source"]["reference_id"] = brep_reference_id(1, "root", "edge", face_source["fingerprint"])
    elif change == "non-driving":
        relation["driving"] = False
    elif change == "value":
        relation["value"] = 8
    elif change == "positions":
        relation["positions"] = ["center"]
    else:
        relation["entity_ids"].append("another")
    with pytest.raises(ValidationError):
        SketchConstraint.model_validate(relation)


def test_section_schema_resolves_forward_origin_and_preserves_serialization(captured):
    source = deepcopy(captured["sketch"]["constraints"][0]["section_source"])
    source["topology_origin"] = {"project_id": "exported-project", "design_version": 7}
    assert SketchSectionSource.model_validate(source).model_dump() == source
    schema = Project.model_json_schema()
    section = schema["$defs"]["SketchSectionSource"]
    assert section["additionalProperties"] is False
    assert section["properties"]["endpoint_source_keys"]["maxItems"] == 0
    assert any(item.get("$ref") == "#/$defs/TopologyOrigin" for item in section["properties"]["topology_origin"]["anyOf"])


@pytest.mark.parametrize("change", ["duplicate-face", "wrong-curve", "offset", "linear-pattern"])
def test_section_sketch_rejects_duplicate_source_unsupported_curve_and_copy(captured, change):
    raw = deepcopy(captured["sketch"])
    if change == "wrong-curve":
        raw["entities"][0] = {"entity_id": "section-circle", "type": "line", "start": [0, 0], "end": [8, 0], "construction": True}
    else:
        raw["entities"].append({"entity_id": "another", "type": "circle", "center": [0, 0], "radius": 9})
        if change == "duplicate-face":
            relation = deepcopy(raw["constraints"][0])
            relation.update(constraint_id="another-section", entity_ids=["another"])
        elif change == "offset":
            relation = {"constraint_id": "copy", "kind": "offset", "entity_ids": ["section-circle", "another"], "value": 1}
        else:
            relation = {"constraint_id": "copy", "kind": "linear_pattern", "entity_ids": ["section-circle", "another"],
                        "pattern": {"source_count": 1, "step_mm": [20, 0]}}
        raw["constraints"].append(relation)
    with pytest.raises(ValidationError):
        Sketch.model_validate(raw)


def test_exact_section_circle_lock_refuses_conflicting_diameter(native_project, captured):
    project = deepcopy(native_project)
    raw = deepcopy(captured["sketch"])
    project["sketches"].append(raw)
    _, context = _live_context(project, "root")
    raw["constraints"].append({"constraint_id": "wrong-diameter", "kind": "diameter", "entity_ids": ["section-circle"], "value": 17})
    resolved = resolve_projected_sketch(project, raw, context["shapes"], context["datums"], context["step_sources"])
    before = deepcopy(dict(resolved))
    report, wires, edges = solve_sketch(resolved, return_entity_edges=True)
    assert report["status"] == "contradictory" and not wires and not edges and dict(resolved) == before
    record("exact-circle-lock-conflict", report)


@pytest.mark.parametrize("change", ["component", "constraint", "target-creator", "feature-creator", "missing-datum", "non-independent-datum"])
def test_project_rejects_tampered_section_creation_or_plane_context(native_project, captured, change):
    project = deepcopy(native_project)
    raw = deepcopy(captured["sketch"])
    source = raw["constraints"][0]["section_source"]
    if change == "component":
        source["component_source_key"] = "topo_" + "a" * 64
    elif change == "constraint":
        raw["constraints"][0]["constraint_id"] = "rebuilt-operation"
    elif change == "target-creator":
        raw["created_at"] = CREATED
    elif change == "feature-creator":
        project["features"][0]["created_at"] = "different-root-creator"
    elif change == "missing-datum":
        project["part_definitions"][0]["datums"] = []
    else:
        project["part_definitions"][0]["datums"][0]["topology_source"] = {
            "part_id": "root", "kind": "face", "source_key": source["source_face_key"],
            "reference_id": source["reference_id"], "fingerprint": source["fingerprint"], "design_version": 1}
    project["sketches"].append(raw)
    with pytest.raises(ValidationError):
        Project.model_validate(project)


@pytest.mark.parametrize("change", ["definition", "edge", "version", "fingerprint", "cap", "outside-plane", "tilted-plane"])
def test_initial_capture_requires_current_cylinder_face_and_actual_inner_plane(native_project, change):
    project = deepcopy(native_project)
    request = section_request(project)
    if change == "definition":
        request["definition_id"] = "other"
    elif change == "edge":
        reference = next(row for row in project["geometry"]["parts"][0]["topology_refs"] if row["kind"] == "edge")
        request.update(reference_id=reference["reference_id"], fingerprint=reference["fingerprint"])
    elif change == "version":
        request["design_version"] += 1
    elif change == "fingerprint":
        request["fingerprint"] = "a" * 64
    elif change == "cap":
        reference = next(row for row in project["geometry"]["parts"][0]["topology_refs"]
                         if row["kind"] == "face" and row["geometry_type"] == "PLANE")
        request.update(reference_id=reference["reference_id"], fingerprint=reference["fingerprint"])
    elif change == "outside-plane":
        project["part_definitions"][0]["datums"][0]["pose"]["translation_mm"][2] = 4
    else:
        project["part_definitions"][0]["datums"][0]["pose"]["rotation_xyzw"] = [math.sin(0.05), 0, 0, math.cos(0.05)]
    result = preview_sketch({"project": project, "sketch": target(), "source_version": project["current_version"], "section_request": request})
    assert "error" in result and "sketch" not in result and "entities" not in result
    record("initial-rejection-" + change, result)


def run_native_cli(payload):
    process = subprocess.run([sys.executable, "-m", "app.sketch_solver"],
                             input=json.dumps(payload, allow_nan=False), text=True, capture_output=True,
                             cwd=Path(__file__).resolve().parents[1], timeout=60)
    assert process.returncode == 0, process.stderr
    return json.loads(process.stdout)


def response_mac(result, key):
    signed = json.dumps(result, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return hmac.digest(key, signed, "sha256").hex()


def test_actual_native_cli_signs_full_section_result_and_refuses_postsign_tampering(native_project):
    key = os.urandom(32)
    payload = {"project": deepcopy(native_project), "sketch": target(), "source_version": 1,
               "section_request": section_request(native_project), "_response_key": key.hex()}
    result = run_native_cli(payload)
    signature = result.pop("_response_mac")
    assert hmac.compare_digest(signature, response_mac(result, key))
    assert "_response_key" not in result
    assert result["report"]["status"] == "fully_constrained" and result["report"]["degrees_of_freedom"] == 0
    assert result["entities"] == result["sketch"]["entities"]
    assert result["entities"][0]["center"] == [0, 0] and result["entities"][0]["radius"] == 8
    assert solve_sketch(result["sketch"])["status"] == "invalid_geometry"
    for field in ("center", "radius"):
        altered = deepcopy(result)
        for entities in (altered["entities"], altered["sketch"]["entities"]):
            if field == "center":
                entities[0]["center"][0] += .1
            else:
                entities[0]["radius"] += .1
        assert altered["entities"] == altered["sketch"]["entities"]
        assert not hmac.compare_digest(signature, response_mac(altered, key))
    assert not hmac.compare_digest(signature, response_mac(result, os.urandom(32)))
    payload.pop("_response_key")
    unsigned = run_native_cli(payload)
    assert "_response_mac" not in unsigned and "_response_key" not in unsigned
    assert unsigned["entities"] == result["entities"] and unsigned["report"] == result["report"]
    record("native-cli-integrity", {"verified_complete_result": result, "center_and_radius_mirror_tampering_rejected": True,
                                    "fresh_key_replay_rejected": True, "unsigned_cli_preserved": True})


def test_actual_native_cli_signs_error_without_exposing_adoptable_section(native_project):
    key = os.urandom(32)
    project = deepcopy(native_project)
    project["part_definitions"][0]["datums"][0]["pose"]["translation_mm"][2] = 4
    payload = {"project": project, "sketch": target(), "source_version": 1,
               "section_request": section_request(project), "_response_key": key.hex()}
    result = run_native_cli(payload)
    signature = result.pop("_response_mac")
    assert hmac.compare_digest(signature, response_mac(result, key))
    assert result["source_version"] == 1 and "unsupported_section_plane" in result["error"]
    assert not any(name in result for name in ("entities", "sketch", "report", "_response_key"))
    altered = {**result, "error": "different-error"}
    assert not hmac.compare_digest(signature, response_mac(altered, key))
    record("native-cli-signed-error", result)
