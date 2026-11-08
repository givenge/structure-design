"""Four-member service boundaries; native provenance is verified by runtime/API suites."""
import asyncio
from copy import deepcopy
import hmac
import json
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.domain import Datum, Sketch, brep_reference_id
from app.service import DesignService, PreviewSketchArguments, SketchSectionLoopRequest
from app.sketch_section import _line_loop_key
from app.store import DesignError


def loop_sketch():
    raw = {"sketch_id": "linked", "name": "截面", "plane": "XY", "origin": [0, 0, 0],
           "datum_definition_id": "definition", "datum_id": "plane", "created_at": "2026-11-08",
           "modified_at": "2026-11-08", "entities": [], "constraints": []}
    source = {"definition_id": "definition", "part_id": "part", "source_feature_id": "root",
              "source_feature_created_at": "2026-11-08", "design_version": 3, "topology_origin": None}
    points = [[0, 0], [20, 0], [20, 10], [0, 10]]
    endpoints = [{"endpoint_source_key": _line_loop_key(raw, source, "group", "vertex", "topo_" + digit * 64),
                  "source_axial_edge_key": "topo_" + digit * 64} for digit in "ef01"]
    components = []
    for i, digit in enumerate("abcd"):
        face = "topo_" + digit * 64
        ends = sorted([(endpoints[i]["endpoint_source_key"], points[i]),
                       (endpoints[(i + 1) % 4]["endpoint_source_key"], points[(i + 1) % 4])])
        components.append({"entity_id": f"section-{i}", "source_face_key": face,
            "component_source_key": _line_loop_key(raw, source, "group", "edge", face),
            "endpoint_source_keys": [key for key, _ in ends], "fingerprint": digit * 64,
            "reference_id": brep_reference_id(3, "part", "face", digit * 64)})
        raw["entities"].append({"entity_id": f"section-{i}", "type": "line", "start": ends[0][1],
                                "end": ends[1][1], "construction": True})
    raw["constraints"] = [{"constraint_id": "group", "kind": "model_section", "entity_ids": [item["entity_id"] for item in components],
        "section_source": {**source, "components": components, "endpoints": sorted(endpoints, key=lambda item: item["endpoint_source_key"])}}]
    return Sketch.model_validate(raw)


def project(sketch, *, saved=True):
    source = sketch.constraints[0].section_source
    definition = SimpleNamespace(definition_id="definition", import_id=None, source_part_id="root",
        datums=[Datum(datum_id="plane", name="截面", kind="plane", pose={"translation_mm": [0, 0, 2]})])
    refs = [{"reference_id": item.reference_id, "fingerprint": item.fingerprint, "kind": "face", "geometry_type": "PLANE",
             "selectable": True, "source_status": "unique", "source_keys": [item.source_face_key], "design_version": 3}
            for item in source.components]
    return SimpleNamespace(current_version=3, sketches=[sketch] if saved else [], part_definitions=[definition],
        instances=[SimpleNamespace(instance_id="part", definition_id="definition", parent_instance_id=None)],
        features=[SimpleNamespace(feature_id="root", type="extrude", depends_on=[], created_at="2026-11-08")],
        geometry={"design_version": 3, "parts": [{"part_id": "part", "topology_refs": refs}]},
        model_dump=lambda: {"current_version": 3})


def report(sketch):
    return {"sketch_id": sketch.sketch_id, "plane": "XY", "origin": [0, 0, 0], "datum_definition_id": "definition", "datum_id": "plane",
        "plane_frame": {"origin_mm": [0, 0, 2], "x_dir": [1, 0, 0], "normal": [0, 0, 1]},
        "status": "fully_constrained", "degrees_of_freedom": 0, "entity_count": 4, "constraint_count": 1,
        "wire_count": 0, "closed_wire_count": 0, "diagnostics": [], "reference_dimensions": []}


def selected(sketch):
    source = sketch.constraints[0].section_source
    return SketchSectionLoopRequest.model_validate({"definition_id": "definition", "source_feature_id": "root", "part_id": "part",
        "design_version": 3, "constraint_id": "group", "face_references": [
            {key: getattr(item, key) for key in ("entity_id", "reference_id", "fingerprint")} for item in reversed(source.components)]})


@pytest.mark.parametrize("fault", [None, "old-one-entity-count", "free-fourth-member", "swapped-face-pairs", "wrong-fourth-parent"])
def test_authenticated_complete_preview_checks_four_counts_free_dofs_and_selected_pairs(monkeypatch, fault):
    sketch = loop_sketch()
    request = selected(sketch)
    raw = sketch.model_dump()
    raw.update(entities=[], constraints=[])
    draft = PreviewSketchArguments.model_validate({"sketch": raw, "section": request.model_dump()}).sketch
    body = {"source_version": 3, "report": report(sketch), "sketch": sketch.model_dump(),
            "entities": [item.model_dump() for item in sketch.entities]}
    if fault == "old-one-entity-count":
        body["report"]["entity_count"] = 1
    elif fault == "free-fourth-member":
        body["report"].update(status="underconstrained", degrees_of_freedom=1)
    elif fault == "swapped-face-pairs":
        refs = request.face_references
        refs[0].entity_id, refs[1].entity_id = refs[1].entity_id, refs[0].entity_id
    elif fault == "wrong-fourth-parent":
        source = body["sketch"]["constraints"][0]["section_source"]
        source["endpoints"][-1]["source_axial_edge_key"] = "topo_" + "2" * 64

    class Worker:
        returncode = 0

        async def communicate(self, payload):
            key = bytes.fromhex(json.loads(payload)["_response_key"])
            signed = json.dumps(body, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
            return json.dumps({**body, "_response_mac": hmac.digest(key, signed, "sha256").hex()}).encode(), b""

    async def spawn(*args, **kwargs):
        return Worker()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    service = DesignService(SimpleNamespace(), build=lambda *_: None)
    if fault:
        with pytest.raises(DesignError) as error:
            asyncio.run(service._solve_sketch_preview(project(sketch, saved=False), draft, section=request))
        assert error.value.code == "sketch_preview_failed"
    else:
        result = asyncio.run(service._solve_sketch_preview(project(sketch, saved=False), draft, section=request))
        assert result["sketch"] == sketch.model_dump() and result["report"]["entity_count"] == 4
        assert "_response_mac" not in result


def test_recovery_allows_all_four_derived_coordinates_and_preserves_ordinary_geometry():
    raw = loop_sketch().model_dump()
    raw["entities"].append({"entity_id": "ordinary", "type": "line", "start": [30, 0], "end": [31, 0]})
    original = Sketch.model_validate(raw)
    changed = original.model_dump()
    for entity in changed["entities"][:4]:
        entity["start"][0] += 1
        entity["end"][0] += 1
    holder = SimpleNamespace(sketches=[original])
    DesignService._refresh_projection_sketches(holder, [changed])
    assert holder.sketches[0].entities[:4] == Sketch.model_validate(changed).entities[:4]
    assert holder.sketches[0].entities[-1] == original.entities[-1]
    assert holder.sketches[0].constraints == original.constraints
    changed["entities"][-1]["end"][0] += 1
    with pytest.raises(ValueError, match="ordinary authored geometry"):
        DesignService._refresh_projection_sketches(SimpleNamespace(sketches=[original]), [changed])


@pytest.mark.parametrize("fault", ["partial-delete", "rename-all-members"])
def test_group_membership_is_immutable_until_the_complete_group_is_deleted(fault):
    original = loop_sketch()
    raw = original.model_dump()
    if fault == "partial-delete":
        raw["entities"].pop()
        raw["constraints"] = []
    else:
        for entity, component in zip(raw["entities"], raw["constraints"][0]["section_source"]["components"]):
            entity["entity_id"] += "-new"
            component["entity_id"] = entity["entity_id"]
        raw["constraints"][0]["entity_ids"] = [item["entity_id"] for item in raw["entities"]]
    with pytest.raises(DesignError) as error:
        DesignService._validate_sketch_projections(project(original), Sketch.model_validate(raw), original)
    assert error.value.code == "projection_locked"
    remaining = {**original.model_dump(), "entities": [{"entity_id": "ordinary", "type": "line", "start": [0, 0], "end": [1, 0]}], "constraints": []}
    DesignService._validate_sketch_projections(project(original), Sketch.model_validate(remaining), original)


@pytest.mark.parametrize("fault", ["duplicate-entity", "duplicate-face", "wrong-face-version", "mixed-circle-fields"])
def test_loop_request_rejects_ambiguous_pairs_and_mixed_union_fields(fault):
    raw = selected(loop_sketch()).model_dump()
    if fault == "duplicate-entity":
        raw["face_references"][0]["entity_id"] = raw["face_references"][1]["entity_id"]
    elif fault == "duplicate-face":
        raw["face_references"][0]["reference_id"] = raw["face_references"][1]["reference_id"]
    elif fault == "wrong-face-version":
        raw["design_version"] += 1
    else:
        raw["entity_id"] = "circle"
    with pytest.raises(ValidationError):
        SketchSectionLoopRequest.model_validate(raw)
