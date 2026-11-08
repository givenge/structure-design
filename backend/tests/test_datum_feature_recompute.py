"""Actual public CAD regressions for named feature Datum changes."""

import copy
import hashlib
import json
import math

import cadquery as cq
import pytest
from fastapi.testclient import TestClient
from OCP.BRepAlgoAPI import BRepAlgoAPI_Check
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism

from app.cad import build_geometry
from app.main import create_app
from auth_helpers import login
from test_sketch_features import add_datum, blank_block, face_target


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2))


@pytest.fixture
def api(tmp_path):
    calls = []

    def actual_build(payload, directory):
        result = build_geometry(payload, directory)
        calls.append({"design_version": payload["current_version"], "result": result})
        return result

    with TestClient(create_app(tmp_path / "library", build=actual_build)) as client:
        login(client)
        project, url = blank_block(client)
        yield {"client": client, "project": project, "url": url, "calls": calls, "path": tmp_path}


def change(env, project, tool, arguments, *, batch=False):
    if batch:
        tool, arguments = "apply_design_changes", {"idempotency_key": f"datum-feature-{project['current_version']}",
            "changes": [{"tool": tool, "arguments": arguments}]}
    return env["client"].post(f"{env['url']}/tools", json={"tool": tool,
        "expected_version": project["current_version"], "arguments": arguments})


def datum(project, key):
    return copy.deepcopy(next(row for definition in project["part_definitions"]
        if definition["definition_id"] == "block" for row in definition["datums"] if row["datum_id"] == key))


def pattern(env, mode):
    project = env["project"]
    key, kind, origin = (("pattern-plane", "plane", [0, 0, 20]) if mode == "rectangular"
                         else ("pattern-axis", "axis", [10, 10, 20]))
    project = add_datum(env["client"], project, env["url"], key, kind, origin)
    center = [10, 10] if mode == "rectangular" else [2, 2]
    sketch = {"sketch_id": "seed-profile", "name": "凸台", "plane": "XY", "origin": [0, 0, 20],
        "entities": [{"entity_id": "circle", "type": "circle", "center": center, "radius": 1}],
        "constraints": [{"constraint_id": "fixed-seed", "kind": "fixed", "entity_ids": ["circle"]}]}
    response = change(env, project, "apply_design_changes", {"idempotency_key": "feature-datum-seed", "changes": [
        {"tool": "create_sketch", "arguments": {"sketch": sketch}},
        {"tool": "create_feature", "arguments": {"feature": {"feature_id": "seed", "name": "凸台", "type": "extrude",
            "parameters": {"sketch_id": "seed-profile", "length": 2, "reverse": False}, "depends_on": ["block"]}}}]})
    assert response.status_code == 200, response.text
    project = response.json()["project"]
    response = change(env, project, "create_feature", {"feature": {"feature_id": "pattern", "name": "阵列", "type": "pattern",
        "parameters": {"target_feature_id": "seed", "count": 2 if mode == "rectangular" else 4, "spacing": 5,
            "axis": "x", "mode": mode, "row_count": 2, "row_spacing": 5, "datum_id": key, "angle_degrees": 360},
        "depends_on": ["block", "seed"]}})
    assert response.status_code == 200, response.text
    project = response.json()["project"]
    assert not any(row["datum_id"] == key for row in project["sketches"])
    return project, key


def pattern_material(mode, changed=False):
    if mode == "rectangular":
        centers = [(10, 10), (10, 15), (5, 10), (5, 15)] if changed else [(10, 10), (10, 15), (15, 10), (15, 15)]
    else:
        centers = [(2, 2), (16, 2), (16, 16), (2, 16)] if changed else [(2, 2), (18, 2), (18, 18), (2, 18)]
    body = cq.Solid.makeBox(20, 20, 20)
    for x, y in centers:
        body = body.fuse(cq.Solid.makeCylinder(1, 2, cq.Vector(x, y, 20)))
    return body.clean()


def drafted(env):
    project = add_datum(env["client"], env["project"], env["url"], "pull-axis", "axis", [0, 0, 0])
    project = add_datum(env["client"], project, env["url"], "neutral-plane", "plane", [0, 0, 0])
    part = next(row for row in project["geometry"]["parts"] if row["part_id"] == "block")
    face = max((row for row in part["topology_refs"] if row["kind"] == "face" and row["geometry_type"] == "PLANE"
        and row["selectable"] and row["normal"][0] > .9), key=lambda row: row["point_mm"][0])
    response = change(env, project, "create_feature", {"feature": {"feature_id": "draft", "name": "拔模", "type": "draft",
        "parameters": {"target_feature_id": "block", "angle_degrees": 2, "axis_datum_id": "pull-axis",
            "neutral_plane_datum_id": "neutral-plane", **face_target(project, part, face)}, "depends_on": ["block"]}})
    assert response.status_code == 200, response.text
    project = response.json()["project"]
    assert not any(row["datum_id"] in ("pull-axis", "neutral-plane") for row in project["sketches"])
    return project


def draft_material(*, neutral_z=0, reverse=False):
    # Public right-face Draft convention was independently probed: +Z pull tapers inward.
    slope = math.tan(math.radians(2)) * (1 if reverse else -1)
    bottom, top = 20 - neutral_z * slope, 20 + (20 - neutral_z) * slope
    points = [cq.Vector(0, 0, 0), cq.Vector(bottom, 0, 0), cq.Vector(top, 0, 20), cq.Vector(0, 0, 20)]
    face = cq.Face.makeFromWires(cq.Wire.makePolygon(points, close=True))
    return cq.Shape.cast(BRepPrimAPI_MakePrism(face.wrapped, cq.Vector(0, 20, 0).wrapped, True).Shape())


def downloaded(env, project, label):
    response = env["client"].get(f"{env['url']}/export/step?version={project['current_version']}")
    assert response.status_code == 200, response.text
    path = env["path"] / f"{label}.step"
    path.write_bytes(response.content)
    return cq.importers.importStep(str(path)).val(), hashlib.sha256(response.content).hexdigest()


def material_record(actual, expected):
    assert BRepCheck_Analyzer(actual.wrapped).IsValid() and BRepAlgoAPI_Check(actual.wrapped, False, True).IsValid()
    assert len(actual.Solids()) == 1
    return {"volume_mm3": actual.Volume(), "expected_volume_mm3": expected.Volume(),
            "bidirectional_difference_mm3": [actual.cut(expected).Volume(), expected.cut(actual).Volume()]}


def assert_material(record):
    assert all(math.isfinite(value) for value in record["bidirectional_difference_mm3"])
    assert max(abs(value) for value in record["bidirectional_difference_mm3"]) <= 1e-8, record
    assert abs(record["volume_mm3"] - record["expected_volume_mm3"]) <= 1e-8, record


@pytest.mark.parametrize("batch", [False, True], ids=["individual", "batch"])
@pytest.mark.parametrize("mode", ["rectangular", "circular"])
def test_named_pattern_datum_pose_recomputes_actual_step_and_independent_material(api, mode, batch):
    project, key = pattern(api, mode)
    before, before_sha = downloaded(api, project, "before")
    assert_material(material_record(before, pattern_material(mode)))
    selected = datum(project, key)
    if mode == "rectangular":
        selected["pose"]["rotation_xyzw"] = [0, 0, math.sqrt(0.5), math.sqrt(0.5)]
    else:
        selected["pose"]["translation_mm"] = [9, 9, 20]
    calls = len(api["calls"])
    response = change(api, project, "update_datum", {"definition_id": "block", "datum": selected}, batch=batch)
    assert response.status_code == 200, response.text
    current = response.json()["project"]
    after, after_sha = downloaded(api, current, "after")
    record = material_record(after, pattern_material(mode, changed=True))
    write_json(api["path"] / "pattern-pose-result.json", {"mode": mode, "batch": batch,
        "source_version": project["current_version"], "design_version": current["current_version"],
        "before_STEP_sha256": before_sha, "after_STEP_sha256": after_sha, "new_CAD_calls": len(api["calls"]) - calls,
        "recomputed_feature_ids": current["geometry"]["recomputed_feature_ids"], "material": record})
    assert_material(record)
    assert len(api["calls"]) == calls + 1
    assert "pattern" in current["geometry"]["recomputed_feature_ids"]
    assert before_sha != after_sha
    historical, historical_sha = downloaded(api, project, "historical")
    assert historical_sha == before_sha
    assert_material(material_record(historical, pattern_material(mode)))


@pytest.mark.parametrize("batch", [False, True], ids=["individual", "batch"])
@pytest.mark.parametrize("key", ["neutral-plane", "pull-axis"])
def test_named_draft_datums_recompute_actual_step_against_independent_wedge(api, key, batch):
    project = drafted(api)
    before, before_sha = downloaded(api, project, "before")
    assert_material(material_record(before, draft_material()))
    selected = datum(project, key)
    if key == "neutral-plane":
        selected["pose"]["translation_mm"] = [0, 0, 5]
    else:
        selected["pose"]["rotation_xyzw"] = [1, 0, 0, 0]
    calls = len(api["calls"])
    response = change(api, project, "update_datum", {"definition_id": "block", "datum": selected}, batch=batch)
    assert response.status_code == 200, response.text
    current = response.json()["project"]
    after, after_sha = downloaded(api, current, "after")
    record = material_record(after, draft_material(neutral_z=5 if key == "neutral-plane" else 0, reverse=key == "pull-axis"))
    write_json(api["path"] / "draft-pose-result.json", {"datum_id": key, "batch": batch,
        "source_version": project["current_version"], "design_version": current["current_version"],
        "before_STEP_sha256": before_sha, "after_STEP_sha256": after_sha, "new_CAD_calls": len(api["calls"]) - calls,
        "recomputed_feature_ids": current["geometry"]["recomputed_feature_ids"], "material": record})
    assert_material(record)
    assert len(api["calls"]) == calls + 1
    assert "draft" in current["geometry"]["recomputed_feature_ids"]
    assert before_sha != after_sha
    _, historical_sha = downloaded(api, project, "historical")
    assert historical_sha == before_sha


@pytest.mark.parametrize("batch", [False, True], ids=["individual", "batch"])
@pytest.mark.parametrize("kind", ["pattern", "draft"])
def test_feature_datum_name_only_and_unused_pose_keep_step_without_cad(api, kind, batch):
    project, key = pattern(api, "rectangular") if kind == "pattern" else (drafted(api), "neutral-plane")
    selected = datum(project, key)
    selected["name"] = "已重命名"
    _, original_sha = downloaded(api, project, "before")
    calls = len(api["calls"])
    response = change(api, project, "update_datum", {"definition_id": "block", "datum": selected}, batch=batch)
    assert response.status_code == 200, response.text
    project = response.json()["project"]
    _, renamed_sha = downloaded(api, project, "renamed")
    assert len(api["calls"]) == calls and renamed_sha == original_sha
    project = add_datum(api["client"], project, api["url"], "unused", "plane", [0, 0, 0])
    unused = datum(project, "unused")
    unused["pose"]["translation_mm"] = [7, 8, 9]
    response = change(api, project, "update_datum", {"definition_id": "block", "datum": unused}, batch=batch)
    assert response.status_code == 200, response.text
    project = response.json()["project"]
    _, unused_sha = downloaded(api, project, "unused")
    assert len(api["calls"]) == calls and unused_sha == original_sha
    write_json(api["path"] / "metadata-result.json", {"kind": kind, "batch": batch, "new_CAD_calls": len(api["calls"]) - calls,
        "STEP_sha256": original_sha, "renamed_STEP_sha256": renamed_sha, "unused_STEP_sha256": unused_sha})


def historical_state(env, project):
    response = env["client"].get(f"{env['url']}/versions")
    assert response.status_code == 200, response.text
    return {"project": env["client"].get(env["url"]).json(), "versions": response.json(),
        "STEP_sha256": downloaded(env, project, "preserved")[1]}


@pytest.mark.parametrize("batch", [False, True], ids=["individual", "batch"])
@pytest.mark.parametrize("failure", ["delete", "type", "nonunit", "cad_frame"])
def test_invalid_pattern_datum_change_preserves_project_versions_and_step(api, failure, batch):
    project, key = pattern(api, "rectangular")
    old = historical_state(api, project)
    selected = datum(project, key)
    tool = "update_datum"
    if failure == "delete":
        tool, arguments = "delete_datum", {"definition_id": "block", "datum_id": key, "confirm": True}
    else:
        if failure == "type":
            selected["kind"] = "axis"
        elif failure == "nonunit":
            selected["pose"]["rotation_xyzw"] = [0, 0, 0, 2]
        else:
            selected["pose"]["rotation_xyzw"] = [0, math.sqrt(.5), 0, math.sqrt(.5)]
        arguments = {"definition_id": "block", "datum": selected}
    response = change(api, project, tool, arguments, batch=batch)
    write_json(api["path"] / "failure-result.json", {"failure": failure, "batch": batch, "status": response.status_code,
        "response": response.json(), "before": old})
    assert response.status_code == 422, response.text
    assert historical_state(api, project) == old


@pytest.mark.parametrize("batch", [False, True], ids=["individual", "batch"])
def test_parallel_draft_neutral_plane_failure_preserves_history_and_step(api, batch):
    project = drafted(api)
    old = historical_state(api, project)
    selected = datum(project, "neutral-plane")
    selected["pose"]["rotation_xyzw"] = [0, math.sqrt(.5), 0, math.sqrt(.5)]
    response = change(api, project, "update_datum", {"definition_id": "block", "datum": selected}, batch=batch)
    write_json(api["path"] / "failure-result.json", {"failure": "parallel_draft_plane", "batch": batch,
        "status": response.status_code, "response": response.json(), "before": old})
    assert response.status_code == 422, response.text
    assert response.json()["detail"]["code"] == "geometry_failure"
    assert historical_state(api, project) == old
