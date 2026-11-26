"""Declared history order must match real STEP material, including ready siblings."""
import copy
import json
import os
from pathlib import Path

import cadquery as cq
import pytest

from app.cad import _ordered_features, build_geometry
from app.domain import Feature
from test_sketch_features import rectangle


def circle(sketch_id, radius, z=0):
    return {"sketch_id": sketch_id, "name": sketch_id, "plane": "XY", "origin": [0, 0, z],
            "entities": [{"entity_id": "rim", "type": "circle", "center": [10, 10], "radius": radius}],
            "constraints": []}


def feature(feature_id, kind, parameters, depends=()):
    return Feature(feature_id=feature_id, name=feature_id, type=kind, parameters=parameters,
                   depends_on=list(depends), created_at="2026-11-18T00:00:00Z").model_dump()


def order_project(finish="chamfer"):
    return {"schema_version": "1.0", "units": "mm", "current_version": 1, "spec": {"process": "fdm"},
            "features": [feature("block", "extrude", {"sketch_id": "block-profile", "length": 20}),
                         feature("hole", "hole", {"sketch_id": "hole-profile", "length": 20}, ["block"]),
                         feature("finish", finish, {"target_feature_id": "block", "size": .5, "edge_set": "all"}, ["block"])],
            "sketches": [rectangle("block-profile", "XY", [0, 0, 0], 20, 20), circle("hole-profile", 2)],
            "part_definitions": [{"definition_id": "block", "source_part_id": "block", "kind": "manufactured", "datums": []}],
            "instances": [{"instance_id": "block", "definition_id": "block", "name": "block", "pose": {}}]}


def artifact_directory(tmp_path, name):
    directory = Path(os.environ.get("P96_HISTORY_EVIDENCE_DIR", tmp_path)) / name
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def build_step(raw, directory):
    payload = copy.deepcopy(raw)
    payload["invalidated_feature_ids"] = [item["feature_id"] for item in payload["features"]]
    (directory / "input.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    result = build_geometry(payload, directory)
    (directory / "cad-result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    assert result["status"] == "success", result["diagnostics"]
    actual = cq.importers.importStep(str(directory / "model.step")).val()
    assert actual.isValid() and len(actual.Solids()) == 1
    return actual


def compare_material(actual, expected, directory):
    cq.exporters.export(expected, str(directory / "independent.step"))
    reference = cq.importers.importStep(str(directory / "independent.step")).val()
    differences = {"actual_only_mm3": actual.cut(reference).Volume(),
                   "independent_only_mm3": reference.cut(actual).Volume(),
                   "actual_volume_mm3": actual.Volume(), "independent_volume_mm3": reference.Volume()}
    (directory / "material.json").write_text(json.dumps(differences, indent=2), encoding="utf-8")
    assert differences["actual_only_mm3"] <= 1e-6
    assert differences["independent_only_mm3"] <= 1e-6
    assert actual.Volume() == pytest.approx(reference.Volume(), abs=1e-6)


@pytest.mark.parametrize("finish", ["chamfer", "fillet"])
def test_edge_finishing_follows_declared_body_order(tmp_path, finish):
    raw = order_project(finish)
    base = cq.Workplane("XY").box(20, 20, 20, centered=(False, False, False)).val()
    cutter = cq.Workplane("XY").center(10, 10).circle(2).extrude(20).val()

    def finished(shape):
        edges = cq.Workplane("XY").newObject([shape]).edges()
        return (edges.chamfer(.5) if finish == "chamfer" else edges.fillet(.5)).val()

    results = []
    for name, order, expected in (
            ("hole-first", [0, 1, 2], finished(base.cut(cutter).clean())),
            ("finish-first", [0, 2, 1], finished(base).cut(cutter).clean())):
        payload = {**raw, "features": [raw["features"][index] for index in order]}
        directory = artifact_directory(tmp_path, f"{finish}-{name}")
        actual = build_step(payload, directory)
        compare_material(actual, expected, directory)
        results.append(actual)
    assert max(results[0].cut(results[1]).Volume(), results[1].cut(results[0]).Volume()) > 1e-3


def test_ready_selection_preserves_array_priority_once_dependency_completes(tmp_path):
    raw = order_project()
    raw["features"] = [raw["features"][0],
        feature("pin", "extrude", {"sketch_id": "pin-profile", "length": 3}, ["block"]),
        feature("extension", "extrude", {"sketch_id": "extension-profile", "length": 3}, ["block", "pin"]),
        feature("hole", "hole", {"sketch_id": "hole-profile", "length": 25}, ["block"])]
    pin = rectangle("pin-profile", "XY", [8, 8, 19], 4, 4)
    raw["sketches"] = [raw["sketches"][0], pin, circle("extension-profile", 3, 21), circle("hole-profile", 1)]
    assert [item["feature_id"] for item in _ordered_features(raw)] == ["block", "pin", "extension", "hole"]
    base = cq.Solid.makeBox(20, 20, 20).fuse(cq.Solid.makeBox(4, 4, 3, cq.Vector(8, 8, 19))).clean()
    extension = cq.Solid.makeCylinder(3, 3, cq.Vector(10, 10, 21))
    cutter = cq.Solid.makeCylinder(1, 25, cq.Vector(10, 10, 0))
    directory = artifact_directory(tmp_path, "ready-array-order")
    actual = build_step(raw, directory)
    compare_material(actual, base.fuse(extension).clean().cut(cutter).clean(), directory)
    raw["features"][2:] = list(reversed(raw["features"][2:]))
    directory = artifact_directory(tmp_path, "ready-hole-first")
    reordered = build_step(raw, directory)
    compare_material(reordered, base.cut(cutter).clean().fuse(extension).clean(), directory)
    assert reordered.cut(actual).Volume() == pytest.approx(3 * 3.141592653589793, abs=1e-6)
