"""Rollback drawings and analysis inputs use actual current-prefix CAD only."""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess

import cadquery as cq
import pytest

from app.bom import build_bom
from app.cad import GeometryFailure, build_geometry
from app.domain import BrepDatumSource, Datum, Feature, Joint, ManufacturingSettings, PartDefinition, PartInstance, Project, Sketch, TopologyOrigin
from app.drawing import (_drawing_annotation_rows, _drawing_schedules, _feature_detail_pages,
                         _step_dimension_annotations, create_drawing_pdf)
from app.dynamics import DynamicsRequest, LinearSpringDamper, build_worker_input
from app.materials import material_catalog
from app.rules import run_checks
from app.sketch_projection import _live_context, drawing_history_project, resolve_drawing_projections
from app.static_analysis import validate_static_request
from app.static_loads import prepare_dynamic_static_loads
from test_sketch_features import rectangle
from test_sketch_projection_runtime import proposal, root_project
from test_static_analysis import _dynamic_snapshot_fixture, request as static_request


@pytest.fixture(scope="module")
def rollback_cad(tmp_path_factory):
    directory = Path(os.environ.get("P96_ROLLBACK_EVIDENCE_DIR", tmp_path_factory.mktemp("rollback-boundaries"))) / "boundaries"
    directory.mkdir(parents=True, exist_ok=True)
    raw = root_project(directory / "source-root")
    raw["sketches"].append(proposal(raw)["sketch"])
    manufacturing = ManufacturingSettings(process="cnc", material=next(
        item for item in material_catalog() if item.material_id == "cnc-45"))
    raw["part_definitions"][0]["manufacturing"] = manufacturing.model_dump()
    raw["part_definitions"][0]["datums"].append(Datum(datum_id="frame", name="root-frame", kind="frame").model_dump())
    raw["features"].insert(0, Feature(feature_id="block", name="CURRENT-BLOCK", type="extrude",
                                     parameters={"sketch_id": "block-profile", "length": 20}).model_dump())
    raw["sketches"].insert(0, Sketch.model_validate(rectangle("block-profile", "XY", [40, 0, 0], 20, 20)).model_dump())
    raw["part_definitions"].insert(0, PartDefinition(definition_id="block", name="CURRENT-BLOCK", kind="manufactured",
        source_part_id="block", source_feature_ids=["block"], manufacturing=manufacturing,
        datums=[Datum(datum_id="frame", name="block-frame", kind="frame")]).model_dump())
    raw["instances"].insert(0, PartInstance(instance_id="block", definition_id="block", name="CURRENT-BLOCK").model_dump())
    raw["drawing_annotations"] = [{"annotation_id": name, "feature_id": feature_id, "parameter": "length",
        "kind": "linear", "value": .1, "source_kind": "user_instruction", "source_reference": "boundary acceptance"}
        for name, feature_id in (("current-length", "block"), ("dormant-length", "root"))]
    revisions = []
    for name, anchor, version in (("full-v1", None, 1), ("prefix-v2", "root", 2)):
        current = deepcopy(raw)
        current.update(current_version=version, rollback_before_feature_id=anchor)
        output = directory / name
        current["invalidated_feature_ids"] = [item["feature_id"] for item in current["features"]]
        geometry = build_geometry(current, output)
        assert geometry["status"] == "success", geometry["diagnostics"]
        current.pop("invalidated_feature_ids")
        current["geometry"] = geometry
        project = Project.model_validate(current)
        step = cq.importers.importStep(str(output / "model.step")).val()
        assert step.isValid() and len(step.Solids()) == (2 if anchor is None else 1)
        expected = cq.Solid.makeBox(20, 20, 20, cq.Vector(40, 0, 0))
        if anchor is None:
            expected = cq.Compound.makeCompound([expected, cq.Solid.makeBox(20, 10, 4)])
        assert step.cut(expected).Volume() < 1e-7 and expected.cut(step).Volume() < 1e-7
        (output / "project.json").write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
        revisions.append((project, step, output))
    return revisions, directory


def test_real_step_prefix_keeps_author_inputs_but_excludes_dormant_drawing_and_solver_sources(rollback_cad):
    revisions, directory = rollback_cad
    full, _, _ = revisions[0]
    prefix, shape, output = revisions[1]
    raw = prefix.model_dump()
    baseline = deepcopy(raw)
    assert raw["features"] == full.model_dump()["features"]
    assert raw["part_definitions"] == full.model_dump()["part_definitions"]
    assert raw["instances"] == full.model_dump()["instances"]
    assert {item["sketch_id"] for item in raw["geometry"]["sketch_reports"]} == {"block-profile", "root-profile"}
    prepared = resolve_drawing_projections(raw)
    assert [item["feature_id"] for item in prepared["features"]] == ["block"]
    assert [item["sketch_id"] for item in prepared["sketches"]] == ["block-profile"]
    assert drawing_history_project(prepared) is prepared
    dimensions, datums = _drawing_schedules(raw)
    assert all("root" not in row[2] and "linked" not in row[2] for row in dimensions)
    assert all("root-frame" not in row and "顶面" not in row for row in datums)
    assert {item["feature_id"] for item in _feature_detail_pages(raw, shape)} == {"block"}
    pages, statuses = _step_dimension_annotations(raw, shape)
    assert all(item["annotation"]["feature_id"] == "block" for item in pages)
    assert statuses["dormant-length"].startswith("not_checked")
    rows = _drawing_annotation_rows(raw, statuses)
    assert rows[1][0] == "来源索引 · root.length" and rows[1][-1].startswith("not_checked")
    pdf_path = output / "drawing.pdf"
    pdf_path.write_bytes(create_drawing_pdf(raw, output / "model.step",
        hashlib.sha256((output / "model.step").read_bytes()).hexdigest(), None, None, None))
    assert shutil.which("pdftotext")
    text = subprocess.run(["pdftotext", "-raw", str(pdf_path), "-"], check=True, capture_output=True, text=True).stdout
    (output / "drawing-text.txt").write_text(text, encoding="utf-8")
    assert "root.length" in text and "not_checked" in text
    assert "root-profile" not in text and "linked" not in text and "根拉伸" not in text
    bom = build_bom(prefix)
    assert len(bom["rows"]) == 1 and bom["rows"][0]["definition_id"] == "block"
    assert bom["rows"][0]["unit_volume_mm3"] == pytest.approx(8000)
    checks = run_checks(prefix)
    assert all("root" not in item["feature_ids"] for item in checks)
    request = DynamicsRequest(expected_version=2, duration_s=.01, time_step_s=.01, ground_instance_ids=["block"])
    payload, revisions = build_worker_input(prefix, request, "prefix-acceptance")
    assert [item["instance_id"] for item in payload["bodies"]] == ["block"] and set(revisions) == {"block"}
    assert payload["bodies"][0]["mass_kg"] == pytest.approx(.0624)
    with pytest.raises(ValueError, match="Ground instances"):
        build_worker_input(prefix, request.model_copy(update={"ground_instance_ids": ["root"]}), "bad-ground")
    with pytest.raises(ValueError, match="current requested"):
        build_worker_input(prefix, request.model_copy(update={"expected_version": 1}), "bad-version")
    selected = static_request().model_copy(update={"expected_version": 2, "instance_id": "root"})
    with pytest.raises(ValueError, match="current manufactured part"):
        validate_static_request(prefix, selected)
    injected = prefix.model_copy(deep=True)
    injected.geometry["parts"].append(deepcopy(next(item for item in full.geometry["parts"] if item["part_id"] == "root")))
    with pytest.raises(ValueError, match="current manufactured part"):
        validate_static_request(injected, selected)
    validate_static_request(prefix, selected.model_copy(update={"instance_id": "block"}))
    stale = prefix.model_copy(deep=True)
    stale.geometry["design_version"] = 1
    assert build_bom(stale)["rows"][0]["unit_volume_mm3"] is None
    with pytest.raises(ValueError, match="当前修订"):
        create_drawing_pdf(stale.model_dump(), output / "model.step", "0" * 64, None, None, None)
    assert raw == baseline
    (directory / "boundary-acceptance.json").write_text(json.dumps({"volume_mm3": 8000, "bom": bom,
        "dynamics_input": payload, "annotation_statuses": statuses, "pdf_sha256": hashlib.sha256(pdf_path.read_bytes()).hexdigest()},
        ensure_ascii=False, indent=2), encoding="utf-8")


def test_projection_body_subsets_clear_cursor_and_dormant_root_is_rejected(rollback_cad):
    revisions, directory = rollback_cad
    full, _, _ = revisions[0]
    prefix, _, _ = revisions[1]
    selected, context = _live_context(prefix.model_dump(), "block")
    assert selected["rollback_before_feature_id"] is None and "block" in context["shapes"]
    with pytest.raises(GeometryFailure, match="inactive_projection_source"):
        _live_context(prefix.model_dump(), "root")
    source = full.model_dump()
    source["rollback_before_feature_id"] = "root"
    with pytest.raises(GeometryFailure, match="inactive_projection_source"):
        _live_context(source, "root")
    source.update(current_version=3, rollback_before_feature_id="block", features=list(reversed(source["features"])))
    output = directory / "active-projection-v3"
    source["geometry"] = build_geometry(source, output)
    assert source["geometry"]["status"] == "success", source["geometry"]["diagnostics"]
    actual = cq.importers.importStep(str(output / "model.step")).val()
    expected = cq.Solid.makeBox(20, 10, 4)
    assert actual.isValid() and actual.cut(expected).Volume() < 1e-7 and expected.cut(actual).Volume() < 1e-7
    before = deepcopy(source)
    preview = proposal(source)
    assert preview["report"]["status"] == "fully_constrained"
    assert preview["report"]["degrees_of_freedom"] == 0 and source == before
    (output / "preview.json").write_text(json.dumps(preview, ensure_ascii=False, indent=2), encoding="utf-8")


def test_dormant_joint_and_topology_datum_are_not_frozen_pose_dynamics(rollback_cad):
    revisions, _ = rollback_cad
    project = revisions[1][0].model_copy(deep=True)
    project.joints = [Joint(joint_id="inactive-root-joint", name="inactive root", kind="fixed", parent_instance_id="block",
        child_instance_id="root", parent_datum_id="frame", child_datum_id="frame")]
    request = DynamicsRequest(expected_version=2, duration_s=.01, time_step_s=.01, ground_instance_ids=["block"])
    with pytest.raises(ValueError, match="valid named frame"):
        build_worker_input(project, request, "inactive-joint")
    project.joints = []
    old_part = next(item for item in revisions[0][0].geometry["parts"] if item["part_id"] == "block")
    vertex = next(item for item in old_part["topology_refs"] if item["kind"] == "vertex" and item["selectable"])
    project.part_definitions[0].datums.append(Datum(datum_id="old-point", name="retained vertex", kind="point",
        topology_source=BrepDatumSource(kind="vertex", part_id="block", design_version=1,
            reference_id=vertex["reference_id"], fingerprint=vertex["fingerprint"], source_key=vertex["source_keys"][0])))
    request = request.model_copy(update={"springs": [LinearSpringDamper(spring_id="old-point", kind="linear",
        parent_instance_id="block", child_instance_id="root", parent_datum_id="old-point", child_datum_id="frame",
        stiffness_n_m=1, damping_n_s_m=0, rest_length_m=0)]})
    with pytest.raises(ValueError, match="current CAD topology source"):
        build_worker_input(project, request, "stale-datum")
    raw = project.model_dump()
    datum_rows = _drawing_schedules(raw)[1]
    row = next(item for item in datum_rows if item[2] == "old-point")
    assert "not_checked" in row[3] and "局部位置" not in row[4]
    raw["drawing_annotations"].append({"annotation_id": "stale-datum", "feature_id": "block", "parameter": "length",
        "kind": "geometric", "symbol": "position", "datum_ids": ["old-point"], "value": .1,
        "source_kind": "user_instruction", "source_reference": "retained datum acceptance"})
    statuses = _step_dimension_annotations(raw, revisions[1][1])[1]
    assert statuses["stale-datum"] == "not_checked：基准来源在当前位置不可用"
    assert _drawing_annotation_rows(raw, statuses)[-1][-1] == statuses["stale-datum"]
    foreign = project.part_definitions[0].datums[-1].topology_source
    current_part = next(item for item in project.geometry["parts"] if item["part_id"] == "block")
    current_vertex = next(item for item in current_part["topology_refs"] if item["kind"] == "vertex" and item["selectable"])
    foreign.reference_id, foreign.fingerprint = current_vertex["reference_id"], current_vertex["fingerprint"]
    foreign.source_key = current_vertex["source_keys"][0]
    foreign.design_version = project.current_version
    foreign.topology_origin = TopologyOrigin(project_id="original-project", design_version=project.current_version)
    with pytest.raises(ValueError, match="current CAD topology source"):
        build_worker_input(project, request, "foreign-same-version-datum")
    raw["part_definitions"][0]["datums"][-1] = project.part_definitions[0].datums[-1].model_dump()
    row = next(item for item in _drawing_schedules(raw)[1] if item[2] == "old-point")
    assert "not_checked" in row[3] and "局部位置" not in row[4]
    assert _step_dimension_annotations(raw, revisions[1][1])[1]["stale-datum"] == statuses["stale-datum"]


def test_dynamic_snapshot_rejects_retained_but_inactive_target():
    project, request, source_run, prepared = _dynamic_snapshot_fixture()
    project.rollback_before_feature_id = "stock"
    with pytest.raises(ValueError, match="selected current part"):
        prepare_dynamic_static_loads(project, request, source_run, prepared)
