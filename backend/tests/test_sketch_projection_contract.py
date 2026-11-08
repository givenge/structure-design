"""Projection trust boundaries; real CAD and API acceptance live in separate tests."""

import asyncio
import hmac
import copy
import json
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.domain import Datum, Sketch, SketchConstraint, brep_reference_id
from app.service import DesignService, PreviewSketchArguments, SketchProjectionRequest
from app.store import DesignError


def linked_sketch():
    fingerprint = "a" * 64
    return Sketch.model_validate({
        "sketch_id": "linked", "name": "关联草图", "plane": "XY", "origin": [0, 0, 0],
        "datum_definition_id": "definition", "datum_id": "plane",
        "created_at": "2026-11-07", "modified_at": "2026-11-07",
        "entities": [
            {"entity_id": "projected", "type": "line", "start": [0, 0], "end": [20, 0], "construction": True},
            {"entity_id": "ordinary", "type": "line", "start": [20, 0], "end": [20, 2]},
        ],
        "constraints": [{"constraint_id": "projection", "kind": "model_projection", "entity_ids": ["projected"],
            "projection_source": {"definition_id": "definition", "part_id": "part", "source_feature_id": "root",
                "source_feature_created_at": "2026-11-07", "source_key": "topo_" + "a" * 64,
                "endpoint_source_keys": ["topo_" + "b" * 64, "topo_" + "c" * 64],
                "reference_id": brep_reference_id(2, "part", "edge", fingerprint), "fingerprint": fingerprint,
                "design_version": 2, "topology_origin": None}}],
    })


def projection_report(sketch):
    return {"sketch_id": sketch.sketch_id, "plane": sketch.plane, "origin": sketch.origin,
            "datum_definition_id": sketch.datum_definition_id, "datum_id": sketch.datum_id,
            "plane_frame": {"origin_mm": [0, 0, 4], "x_dir": [1, 0, 0], "normal": [0, 0, 1]},
            "status": "underconstrained", "degrees_of_freedom": 4, "entity_count": len(sketch.entities),
            "constraint_count": len(sketch.constraints), "wire_count": 1, "closed_wire_count": 0,
            "diagnostics": [], "reference_dimensions": []}


def projection_project(sketch):
    datum = Datum.model_validate({"datum_id": "plane", "name": "顶面", "kind": "plane",
                                 "pose": {"translation_mm": [0, 0, 4]}})
    return SimpleNamespace(current_version=3, sketches=[sketch],
                           part_definitions=[SimpleNamespace(definition_id="definition", datums=[datum])],
                           model_dump=lambda: {"current_version": 3})


def test_projection_serialization_and_empty_preview_are_explicit_without_changing_ordinary_constraints():
    sketch = linked_sketch()
    relation = sketch.model_dump()["constraints"][0]
    assert relation["pattern"] is relation["value"] is relation["positions"] is None
    assert relation["projection_source"]["topology_origin"] is None and relation["driving"] is True
    ordinary = SketchConstraint(kind="horizontal", entity_ids=["ordinary"]).model_dump()
    assert "pattern" not in ordinary and "projection_source" not in ordinary
    empty = {**sketch.model_dump(), "entities": [], "constraints": []}
    with pytest.raises(ValidationError):
        Sketch.model_validate(empty)
    with pytest.raises(ValidationError):
        PreviewSketchArguments.model_validate({"sketch": empty})
    request = {key: relation["projection_source"][key] for key in
               ("source_feature_id", "part_id", "reference_id", "fingerprint", "design_version")}
    request.update(entity_id="new-line", constraint_id="new-link")
    assert PreviewSketchArguments.model_validate({"sketch": empty, "projection": request}).sketch.entities == []
    request["design_version"] = True
    with pytest.raises(ValidationError):
        SketchProjectionRequest.model_validate(request)


@pytest.mark.parametrize("change", ["driving", "value", "positions", "two-entities", "same-endpoints", "bad-audit", "duplicate-source"])
def test_structural_projection_contract_rejects_forged_or_duplicated_relationships(change):
    raw = linked_sketch().model_dump()
    relation = raw["constraints"][0]
    if change == "driving":
        relation["driving"] = False
    elif change == "value":
        relation["value"] = 20
    elif change == "positions":
        relation["positions"] = [0, 1]
    elif change == "two-entities":
        relation["entity_ids"].append("ordinary")
    elif change == "same-endpoints":
        relation["projection_source"]["endpoint_source_keys"] = ["topo_" + "b" * 64] * 2
    elif change == "bad-audit":
        relation["projection_source"]["design_version"] = 3
    else:
        raw["constraints"].append({**copy.deepcopy(relation), "constraint_id": "copy", "entity_ids": ["ordinary"]})
    with pytest.raises(ValidationError):
        Sketch.model_validate(raw)


def test_saved_link_keeps_coordinates_and_source_but_allows_construction_frame_change_and_whole_entity_delete():
    original = linked_sketch()
    project = SimpleNamespace()
    raw = original.model_dump()
    raw["entities"][0]["construction"] = False
    DesignService._validate_sketch_projections(project, Sketch.model_validate(raw), original)
    raw["entities"][0]["end"][0] = 24
    with pytest.raises(DesignError) as error:
        DesignService._validate_sketch_projections(project, Sketch.model_validate(raw), original)
    assert error.value.code == "projection_locked"
    raw["origin"] = [1, 0, 0]
    DesignService._validate_sketch_projections(project, Sketch.model_validate(raw), original)
    raw = original.model_dump()
    raw["constraints"] = []
    with pytest.raises(DesignError) as error:
        DesignService._validate_sketch_projections(project, Sketch.model_validate(raw), original)
    assert error.value.code == "projection_locked"
    raw["entities"] = raw["entities"][1:]
    DesignService._validate_sketch_projections(project, Sketch.model_validate(raw), original)


@pytest.mark.parametrize("change", ["missing", "duplicate", "metadata", "source", "ordinary", "construction", "entity-order"])
def test_cad_recovery_cannot_omit_link_or_modify_authored_inputs(change):
    original = linked_sketch()
    project = SimpleNamespace(sketches=[original])
    raw = original.model_dump()
    recoveries = [raw]
    if change == "missing":
        recoveries = []
    elif change == "duplicate":
        recoveries.append(copy.deepcopy(raw))
    elif change == "metadata":
        raw["name"] = "changed"
    elif change == "source":
        raw["constraints"][0]["projection_source"]["source_key"] = "topo_" + "d" * 64
    elif change == "ordinary":
        raw["entities"][1]["end"] = [20, 3]
    elif change == "construction":
        raw["entities"][0]["construction"] = False
    else:
        raw["entities"].reverse()
    with pytest.raises(ValueError):
        DesignService._refresh_projection_sketches(project, recoveries)
    assert project.sketches == [original]


def test_cad_recovery_merges_only_resolved_projection_coordinates():
    original = linked_sketch()
    raw = original.model_dump()
    raw["entities"][0]["end"] = [24, 0]
    project = SimpleNamespace(sketches=[original])
    DesignService._refresh_projection_sketches(project, [raw])
    assert project.sketches[0].entities[0].end == [24, 0]
    assert project.sketches[0].entities[1] == original.entities[1]
    assert project.sketches[0].constraints == original.constraints


@pytest.mark.parametrize("change", ["metadata", "source", "entity-order", "different-entities", "failed-sketch", "failed-entities",
                                    "report-plane", "report-origin", "report-datum", "missing-frame", "shifted-frame"])
def test_source_aware_worker_output_rejects_forged_or_adoptable_failed_previews(monkeypatch, change):
    original = linked_sketch()
    report = projection_report(original)
    result = {"source_version": 3, "report": report, "sketch": original.model_dump(),
              "entities": [entity.model_dump() for entity in original.entities]}
    if change == "metadata":
        result["sketch"]["name"] = "forged"
    elif change == "source":
        result["sketch"]["constraints"][0]["projection_source"]["source_key"] = "topo_" + "d" * 64
    elif change == "entity-order":
        result["sketch"]["entities"].reverse()
        result["entities"].reverse()
    elif change == "different-entities":
        result["entities"][1]["end"] = [30, 2]
    elif change == "report-plane":
        report["plane"] = "XZ"
    elif change == "report-origin":
        report["origin"] = [1, 0, 0]
    elif change == "report-datum":
        report["datum_id"] = "foreign-plane"
    elif change == "missing-frame":
        report["plane_frame"] = None
    elif change == "shifted-frame":
        report["plane_frame"]["origin_mm"] = [0, 0, 5]
    else:
        report["status"] = "contradictory"
        if change == "failed-sketch":
            result["entities"] = []
        else:
            result.pop("sketch")
    received = []

    class Worker:
        returncode = 0

        async def communicate(self, payload):
            received.append(json.loads(payload))
            signed = json.dumps(result, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
            result["_response_mac"] = hmac.digest(bytes.fromhex(received[-1]["_response_key"]), signed, "sha256").hex()
            return json.dumps(result).encode(), b""

    async def spawn(*args, **kwargs):
        return Worker()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    project = projection_project(original)
    service = DesignService(SimpleNamespace(), build=lambda *_: None)
    with pytest.raises(DesignError) as error:
        asyncio.run(service._solve_sketch_preview(project, original))
    assert error.value.code == "sketch_preview_failed"
    assert received[0]["project"] == {"current_version": 3} and received[0]["projection_request"] is None


@pytest.mark.parametrize("change", ["missing", "duplicate", "counts", "contradictory", "frame"])
def test_cad_success_requires_one_successful_same_frame_report_for_each_linked_sketch(change):
    sketch = linked_sketch()
    report = projection_report(sketch)
    reports = [report]
    if change == "missing":
        reports = []
    elif change == "duplicate":
        reports.append(copy.deepcopy(report))
    elif change == "counts":
        report["entity_count"] = report["constraint_count"] = 0
    elif change == "contradictory":
        report["status"] = "contradictory"
    else:
        report["plane_frame"]["normal"] = [0, 1, 0]
    with pytest.raises(ValueError):
        DesignService._validate_projection_reports(projection_project(sketch), reports)


def test_projection_report_uses_physical_unit_frame_without_changing_authored_pose():
    sketch = linked_sketch()
    project = projection_project(sketch)
    datum = project.part_definitions[0].datums[0]
    datum.pose.rotation_xyzw = [0, 0, .7071067826007611, .7071067826007611]
    authored = datum.model_dump()
    report = projection_report(sketch)
    report["plane_frame"]["x_dir"] = [0, 1, 0]
    DesignService._validate_projection_reports(project, [report])
    assert datum.model_dump() == authored
