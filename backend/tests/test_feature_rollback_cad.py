"""The CAD worker validates full inputs but only evaluates the current history prefix."""
import copy
import json

import cadquery as cq
import pytest

from app.cad import GeometryFailure, _ordered_features, build_geometry
from app.domain import Datum, PartDefinition, PartInstance, Project
from app.store import DesignError, Store
from test_feature_rollback_contract import contract_project
from test_feature_history_order import artifact_directory, build_step, circle, compare_material, feature, order_project
from test_sketch_features import rectangle


def test_worker_rollback_step_and_sleeping_sketch_reports(tmp_path):
    raw = order_project()
    raw["rollback_before_feature_id"] = "hole"
    sleeping = rectangle("sleeping-local", "XY", [0, 0, 0], 2, 2)
    sleeping.update(datum_definition_id="block", datum_id="missing")
    ordinary = rectangle("ordinary", "XY", [0, 0, 0], 3, 3)
    raw["sketches"].extend([sleeping, ordinary])
    before = copy.deepcopy(raw)
    directory = artifact_directory(tmp_path, "worker-rollback-root")
    actual = build_step(raw, directory)
    compare_material(actual, cq.Solid.makeBox(20, 20, 20), directory)
    result = json.loads((directory / "cad-result.json").read_text())
    assert {item["sketch_id"] for item in result["sketch_reports"]} == {
        "block-profile", "hole-profile", "ordinary"}
    assert result["recomputed_feature_ids"] == ["block"]
    assert raw == before


@pytest.mark.parametrize("anchor", ["missing", False, 1, ["hole"]])
def test_worker_rejects_invalid_cursor(anchor):
    raw = order_project()
    raw["rollback_before_feature_id"] = anchor
    with pytest.raises(GeometryFailure, match="invalid_rollback_position"):
        _ordered_features(raw)


def test_worker_rejects_sleeping_dependency_and_malformed_suffix(tmp_path):
    raw = order_project()
    raw["rollback_before_feature_id"] = "finish"
    raw["features"][1]["depends_on"].append("finish")
    with pytest.raises(GeometryFailure, match="sleeping"):
        _ordered_features(raw)
    raw = order_project()
    raw["rollback_before_feature_id"] = "hole"
    raw["features"][2]["type"] = "unknown"
    result = build_geometry(raw, tmp_path)
    assert result["status"] == "geometry_failure"
    assert "unsupported_feature" in " ".join(result["diagnostics"])
    assert not (tmp_path / "model.step").exists()


def test_store_rejects_copied_sleeping_and_missing_current_reports(tmp_path, monkeypatch):
    project = contract_project()
    project.part_definitions = [PartDefinition(definition_id="block", name="块", kind="manufactured",
        source_part_id="block", source_feature_ids=["block"], datums=[Datum(datum_id="plane", name="面", kind="plane")])]
    project.instances = [PartInstance(instance_id="block", definition_id="block", name="块")]
    project.sketches[1].datum_definition_id, project.sketches[1].datum_id = "block", "plane"
    project.rollback_before_feature_id = "hole"
    project = Project.model_validate(project.model_dump())
    project.geometry = build_geometry(project.model_dump(), tmp_path)
    assert project.geometry["status"] == "success", project.geometry["diagnostics"]
    store = Store(tmp_path / "data")
    raw = project.model_dump_json()
    monkeypatch.setattr(store, "load_raw", lambda *_: raw)
    assert store.load(project.id).evaluation_sketch_ids == {"base", "independent"}
    snapshot = project.model_dump()
    snapshot["geometry"]["sketch_reports"].append({"sketch_id": "hole-profile", "status": "fully_constrained"})
    raw = json.dumps(snapshot)
    with pytest.raises(DesignError, match="报告与当前项目定义"):
        store.load(project.id)
    snapshot["geometry"]["sketch_reports"] = []
    raw = json.dumps(snapshot)
    with pytest.raises(DesignError, match="报告与当前项目定义"):
        store.load(project.id)


def test_imported_datum_establishes_real_attachment_without_trusting_uploaded_plane(tmp_path):
    raw = order_project()
    raw.update(id="original", current_version=6, features=raw["features"][:1])
    original = build_geometry(copy.deepcopy(raw), tmp_path / "original")
    assert original["status"] == "success", original["diagnostics"]
    plane = next(item for item in original["parts"][0]["topology_refs"] if item["kind"] == "face"
                 and item["selectable"] and item["source_status"] == "unique" and item["point_mm"][2] == 20)
    datum = {"datum_id": "top", "name": "top", "kind": "plane", "status": "valid",
        "pose": {"translation_mm": [0, 0, 20], "rotation_xyzw": [0, 0, 0, 1]},
        "topology_source": {"part_id": "block", "kind": "face", "reference_id": plane["reference_id"],
            "fingerprint": plane["fingerprint"], "source_key": plane["source_keys"][0], "design_version": 6,
            "topology_origin": {"project_id": "original", "design_version": 6},
            "source_plane": {"normal": [0, 0, 1], "offset_mm": -1234}}}
    raw["part_definitions"][0]["datums"] = [datum]
    profile = circle("top-hole", 1)
    profile.update(datum_definition_id="block", datum_id="top")
    raw["sketches"].append(profile)
    raw["features"].append(feature("top-hole", "hole", {"sketch_id": "top-hole", "length": 1, "reverse": True}, ["block"]))
    raw.update(id="copied", current_version=2)
    directory = artifact_directory(tmp_path, "worker-foreign-datum")
    actual = build_step(raw, directory)
    compare_material(actual, cq.Solid.makeBox(20, 20, 20).cut(
        cq.Solid.makeCylinder(1, 1, cq.Vector(10, 10, 19))).clean(), directory)
    result = json.loads((directory / "cad-result.json").read_text())
    recovery = next(item for item in result["datum_recoveries"] if item["datum_id"] == "top")
    assert recovery["status"] == "unique" and recovery["pose"] == datum["pose"]
    assert recovery["source_plane"]["offset_mm"] == pytest.approx(20)
    assert datum["topology_source"]["design_version"] == 6
    probe = copy.deepcopy(raw)
    direct = build_geometry(probe, tmp_path / "direct-foreign")
    assert direct["status"] == "success", direct["diagnostics"]
    direct_datum = probe["part_definitions"][0]["datums"][0]
    assert not any(key.startswith("_") for key in direct_datum)
    assert direct_datum["topology_source"]["design_version"] == 6
    for origin in ({"project_id": "copied", "design_version": 6},
                   {"project_id": "original", "design_version": 7}):
        invalid = copy.deepcopy(raw)
        invalid["part_definitions"][0]["datums"][0]["topology_source"]["topology_origin"] = origin
        failure = build_geometry(invalid, tmp_path / "invalid")
        assert failure["status"] == "geometry_failure"
        assert "invalid_datum_origin" in " ".join(failure["diagnostics"])
        assert not any(key.startswith("_") for key in invalid["part_definitions"][0]["datums"][0])
