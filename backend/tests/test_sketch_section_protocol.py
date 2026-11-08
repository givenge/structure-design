"""Section recovery boundaries; actual CAD provenance is covered by the API/source suites."""

from copy import deepcopy
import asyncio
import hmac
import json
import os
from types import SimpleNamespace

import pytest

from app.domain import Sketch, brep_reference_id
from app.drawing import _drawing_schedules
from app.service import DesignService
from app.sketch_section import section_component_key
from app.store import DesignError
from test_sketch_curve_projection_contract import curve_sketch
from test_sketch_projection_contract import projection_project, projection_report


def section_sketch():
    raw = curve_sketch("circle").model_dump()
    constraint = raw["constraints"][0]
    source = constraint.pop("projection_source")
    source["source_face_key"] = source.pop("source_key")
    source["reference_id"] = brep_reference_id(source["design_version"], source["part_id"], "face", source["fingerprint"])
    source["component_source_key"] = section_component_key(raw, source, constraint["constraint_id"])
    constraint.update(kind="model_section", section_source=source)
    return Sketch.model_validate(raw)


def test_section_recovery_changes_only_derived_circle_and_keeps_relationship_and_ordinary_geometry():
    original = section_sketch()
    raw = original.model_dump()
    raw["entities"][0].update(center=[1, 2], radius=12)
    project = SimpleNamespace(sketches=[original])
    DesignService._refresh_projection_sketches(project, [raw])
    assert project.sketches[0] == Sketch.model_validate(raw)
    assert project.sketches[0].entities[1] == original.entities[1]
    assert project.sketches[0].constraints == original.constraints


@pytest.mark.parametrize("change", ["missing", "duplicate", "name", "created_at", "origin", "ordinary",
                                       "source_face_key", "component_source_key", "fingerprint", "construction", "order"])
def test_section_recovery_rejects_changed_authority_and_missing_or_duplicate_snapshot(change):
    original = section_sketch()
    raw = original.model_dump()
    recoveries = [raw]
    if change == "missing":
        recoveries = []
    elif change == "duplicate":
        recoveries.append(deepcopy(raw))
    elif change in ("name", "created_at"):
        raw[change] = "changed"
    elif change == "origin":
        raw[change] = [1, 0, 0]
    elif change == "ordinary":
        raw["entities"][1]["end"] = [20, 3]
    elif change in ("source_face_key", "component_source_key"):
        raw["constraints"][0]["section_source"][change] = "topo_" + "d" * 64
    elif change == "fingerprint":
        source = raw["constraints"][0]["section_source"]
        source[change] = "d" * 64
        source["reference_id"] = brep_reference_id(source["design_version"], source["part_id"], "face", source[change])
    elif change == "construction":
        raw["entities"][0][change] = False
    else:
        raw["entities"].reverse()
    project = SimpleNamespace(sketches=[original])
    with pytest.raises(ValueError):
        DesignService._refresh_projection_sketches(project, recoveries)
    assert project.sketches == [original]


@pytest.mark.parametrize("change", ["none", "missing", "duplicate", "entity_count", "constraint_count", "status",
                                       "sketch_id", "datum_id", "origin", "frame_origin", "frame_normal", "frame_nan", "dof", "boolean_count"])
def test_section_requires_one_successful_report_for_its_exact_current_sketch_and_finite_datum_frame(change):
    sketch = section_sketch()
    report = projection_report(sketch)
    reports = [report]
    if change == "missing":
        reports = []
    elif change == "duplicate":
        reports.append(deepcopy(report))
    elif change in ("entity_count", "constraint_count"):
        report[change] = 0
    elif change == "status":
        report[change] = "invalid_geometry"
    elif change == "dof":
        report["status"] = "fully_constrained"
    elif change == "boolean_count":
        report["constraint_count"] = True
    elif change in ("sketch_id", "datum_id"):
        report[change] = "other"
    elif change == "origin":
        report[change] = [1, 0, 0]
    elif change == "frame_origin":
        report["plane_frame"]["origin_mm"][2] = 3
    elif change == "frame_normal":
        report["plane_frame"]["normal"] = [0, 1, 0]
    elif change == "frame_nan":
        report["plane_frame"]["normal"] = [float("nan"), 0, 1]
    if change == "none":
        DesignService._validate_projection_reports(projection_project(sketch), reports)
    else:
        with pytest.raises(ValueError):
            DesignService._validate_projection_reports(projection_project(sketch), reports)


def test_drawing_section_relation_names_the_declared_root_stage():
    sketch = section_sketch()
    rows, _ = _drawing_schedules({"sketches": [sketch.model_dump()]})
    row = next(item for item in rows if item[2] == "linked:projection")
    assert "关联模型交线" in row[3]
    assert row[4] == "根特征输出 · root"


@pytest.mark.parametrize("change", ["missing", "nonstring", "replayed", "nonobject"])
def test_private_worker_response_rejects_missing_invalid_or_replayed_authentication(monkeypatch, change):
    sketch = section_sketch()
    body = {"source_version": 3, "report": projection_report(sketch), "sketch": sketch.model_dump(),
            "entities": [item.model_dump() for item in sketch.entities]}
    if change == "nonstring":
        body["_response_mac"] = 123
    elif change == "replayed":
        signed = json.dumps(body, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        body["_response_mac"] = hmac.digest(os.urandom(32), signed, "sha256").hex()
    elif change == "nonobject":
        body = [body]

    class Worker:
        returncode = 0

        async def communicate(self, payload):
            assert len(bytes.fromhex(json.loads(payload)["_response_key"])) == 32
            return json.dumps(body).encode(), b""

    async def spawn(*args, **kwargs):
        return Worker()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    service = DesignService(SimpleNamespace(), build=lambda *_: None)
    with pytest.raises(DesignError) as error:
        asyncio.run(service._solve_sketch_preview(projection_project(sketch), sketch))
    assert error.value.code == "sketch_preview_failed"
