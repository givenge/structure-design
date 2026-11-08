"""Real API regression for Datum planes shared by ordinary and linked sketches."""

import copy
import hashlib
import math
import os
from pathlib import Path

import cadquery as cq
import pytest
from OCP.BRepCheck import BRepCheck_Analyzer

from test_sketch_circular_model_projection_references import (
    api as circle_api, curve_root, proposal, save_consumer, target,
)
from test_sketch_circular_projection_sources import precise_bbox
from test_sketch_model_projection_references import DATUM, LINK, ROOT, TARGET, snapshot, write_json
from test_topology_references import change


@pytest.fixture
def api(tmp_path, monkeypatch, request):
    generator = circle_api.__wrapped__(tmp_path, monkeypatch)
    env = next(generator)
    directory = Path(os.environ.get("DATUM_RECOMPUTE_EVIDENCE_DIR", str(tmp_path))) / request.node.name
    directory.mkdir(parents=True, exist_ok=True)
    try:
        yield {**env, "directory": directory}
    finally:
        next(generator, None)


def datum(project, datum_id=DATUM):
    return copy.deepcopy(next(row for definition in project["part_definitions"]
                              if definition["definition_id"] == ROOT
                              for row in definition["datums"] if row["datum_id"] == datum_id))


def request_tool(env, project, mode, tool, arguments, label, expected_version=None):
    request = {"tool": tool, "arguments": arguments}
    if mode == "batch":
        request = {"tool": "apply_design_changes", "arguments": {
            "idempotency_key": label, "changes": [request]}}
    request["expected_version"] = project["current_version"] if expected_version is None else expected_version
    response = env["client"].post(env["url"] + "/tools", json=request)
    write_json(env["directory"] / f"{label}-http.json", {
        "request": request, "status": response.status_code, "response": response.json()})
    return response


def capture(env, project, height, label):
    store = env["client"].app.state.service.store
    directory = store.artifact_dir(project["id"], project["current_version"])
    response = env["client"].get(env["url"] + f"/export/step?version={project['current_version']}")
    assert response.status_code == 200, response.text
    assert response.content == (directory / "model.step").read_bytes()
    path = env["directory"] / f"{label}-downloaded.step"
    path.write_bytes(response.content)
    expected = cq.Solid.makeCylinder(8, height)
    cq.exporters.export(expected, str(env["directory"] / f"{label}-independent-cylinder.step"))
    rows = []
    for kind, shape in (("memory", env["memory"][str(directory)]),
                        ("downloaded_STEP", cq.importers.importStep(str(path)).val())):
        rows.append({"kind": kind, "valid": shape.isValid(),
                     "brepcheck_valid": BRepCheck_Analyzer(shape.wrapped).IsValid(),
                     "solid_count": len(shape.Solids()), "bbox_mm": precise_bbox(shape),
                     "volume_mm3": shape.Volume(),
                     "bidirectional_difference_mm3": [shape.cut(expected).Volume(), expected.cut(shape).Volume()]})
    result = {"version": project["current_version"], "geometry_version": project["geometry"]["design_version"],
              "STEP_sha256": hashlib.sha256(response.content).hexdigest(),
              "expected_height_mm": height, "expected_volume_mm3": expected.Volume(), "material": rows,
              "sketch_reports": project["geometry"]["sketch_reports"]}
    write_json(env["directory"] / f"{label}-result.json", result)
    write_json(env["directory"] / f"{label}-project.json", project)
    write_json(env["directory"] / f"{label}-versions.json", store.versions(project["id"]))
    return {"directory": str(directory), "bytes": response.content, "result": result}


def assert_material(captured):
    result = captured["result"]
    assert result["geometry_version"] == result["version"]
    for row in result["material"]:
        assert row["valid"] and row["brepcheck_valid"] and row["solid_count"] == 1
        assert all(math.isfinite(value) for value in [row["volume_mm3"], *row["bbox_mm"],
                                                      *row["bidirectional_difference_mm3"]])
        assert row["volume_mm3"] == pytest.approx(result["expected_volume_mm3"], rel=0, abs=1e-8)
        assert row["bbox_mm"] == pytest.approx([-8, -8, 0, 8, 8, result["expected_height_mm"]], rel=0, abs=1e-9)
        assert max(abs(value) for value in row["bidirectional_difference_mm3"]) <= 1e-8


def report(project, sketch_id=TARGET):
    return next(row for row in project["geometry"]["sketch_reports"] if row["sketch_id"] == sketch_id)


def save_snapshot(env, project, label):
    result = snapshot(env, project)
    write_json(env["directory"] / f"{label}-snapshot.json", {
        **result, "files": {version: {name: hashlib.sha256(contents).hexdigest()
                                     for name, contents in files.items()}
                            for version, files in result["files"].items()}})
    return result


def assert_history(env, project, previous):
    store = env["client"].app.state.service.store
    for version, raw in previous["history"].items():
        assert store.load_raw(project["id"], version) == raw
        directory = store.artifact_dir(project["id"], version)
        assert {str(path.relative_to(directory)): path.read_bytes() for path in directory.rglob("*")
                if path.is_file()} == previous["files"][version]
        response = env["client"].get(env["url"] + f"/export/step?version={version}")
        if "model.step" in previous["files"][version]:
            assert response.status_code == 200 and response.content == previous["files"][version]["model.step"]


def linked_consumer(api):
    env, project = curve_root(api, "circle")
    project = save_consumer(env, project, proposal(env, project))
    return env, project


@pytest.mark.parametrize("mode", ["tool", "batch"])
def test_datum_pose_recomputes_linked_circle_and_ordinary_consumer(api, mode):
    env, project = linked_consumer(api)
    before = capture(env, project, 6, "before")
    assert_material(before)
    old = save_snapshot(env, project, "before")
    identity = copy.deepcopy(next(row for sketch in project["sketches"] if sketch["sketch_id"] == TARGET
                                  for row in sketch["constraints"] if row["constraint_id"] == LINK))
    moved = datum(project)
    moved["pose"]["translation_mm"] = [0, 0, 3]
    response = request_tool(env, project, mode, "update_datum", {"definition_id": ROOT, "datum": moved}, "move-plane")
    assert response.status_code == 200, response.text
    updated = response.json()["project"]
    after = capture(env, updated, 5, "after")
    assert updated["current_version"] == project["current_version"] + 1
    assert datum(updated)["pose"]["translation_mm"] == [0, 0, 3]
    assert report(updated)["plane_frame"] == {"origin_mm": [0, 0, 3], "x_dir": [1, 0, 0], "normal": [0, 0, 1]}
    assert report(updated)["status"] == "fully_constrained" and report(updated)["degrees_of_freedom"] == 0
    assert report(updated)["closed_wire_count"] == 1
    linked = next(row for row in updated["sketches"] if row["sketch_id"] == TARGET)
    assert next(row for row in linked["constraints"] if row["constraint_id"] == LINK) == identity
    assert {row["kind"] for row in linked["constraints"]} >= {"model_projection", "equal", "concentric"}
    assert_material(after)
    assert_history(env, updated, old)
    current = save_snapshot(env, updated, "after")
    stale = request_tool(env, updated, mode, "update_datum", {"definition_id": ROOT, "datum": moved},
                         "stale-move", expected_version=project["current_version"])
    assert stale.status_code == 409 and snapshot(env, updated) == current


@pytest.mark.parametrize("mode", ["tool", "batch"])
def test_datum_pose_updates_ordinary_sketch_report_without_feature_consumer(api, mode):
    env, project = curve_root(api, "circle")
    sketch = target()
    sketch.update(sketch_id="ordinary-unused", name="普通草图", entities=[{
        "entity_id": "ordinary-circle", "type": "circle", "center": [0, 0], "radius": 2}],
        constraints=[{"constraint_id": "ordinary-fixed", "kind": "fixed", "entity_ids": ["ordinary-circle"]}])
    project = change(env["client"], env["url"], project, "create_sketch", {"sketch": sketch})
    assert not any(feature["parameters"].get("sketch_id") == sketch["sketch_id"] for feature in project["features"])
    assert report(project, sketch["sketch_id"])["plane_frame"]["origin_mm"] == [0, 0, 4]
    before = capture(env, project, 4, "before")
    moved = datum(project)
    moved["pose"]["translation_mm"] = [0, 0, 3]
    response = request_tool(env, project, mode, "update_datum", {"definition_id": ROOT, "datum": moved}, "move-unused-sketch")
    assert response.status_code == 200, response.text
    updated = response.json()["project"]
    after = capture(env, updated, 4, "after")
    assert report(updated, sketch["sketch_id"])["plane_frame"]["origin_mm"] == [0, 0, 3]
    assert report(updated, sketch["sketch_id"])["status"] == "fully_constrained"
    assert_material(before)
    assert_material(after)


@pytest.mark.parametrize("mode", ["tool", "batch"])
def test_datum_name_and_unreferenced_datum_writes_keep_metadata_path(api, mode):
    env, project = linked_consumer(api)
    before = capture(env, project, 6, "before")
    exports = set(env["memory"])
    old_report = copy.deepcopy(report(project))
    renamed = datum(project)
    renamed["name"] = "重命名平面"
    unused = {"datum_id": "unused-plane", "name": "未引用平面", "kind": "plane",
              "pose": {"translation_mm": [0, 0, 7], "rotation_xyzw": [0, 0, 0, 1]}}
    moved_unused = copy.deepcopy(unused)
    moved_unused["pose"]["translation_mm"] = [1, 2, 3]
    writes = [
        ("update_datum", {"definition_id": ROOT, "datum": renamed}),
        ("create_datum", {"definition_id": ROOT, "datum": unused}),
        ("update_datum", {"definition_id": ROOT, "datum": moved_unused}),
        ("delete_datum", {"definition_id": ROOT, "datum_id": unused["datum_id"], "confirm": True}),
    ]
    for index, (tool, arguments) in enumerate(writes):
        response = request_tool(env, project, mode, tool, arguments, f"metadata-{index}")
        assert response.status_code == 200, response.text
        updated = response.json()["project"]
        after = capture(env, updated, 6, f"metadata-{index}")
        assert updated["current_version"] == project["current_version"] + 1
        assert set(env["memory"]) == exports
        assert after["directory"] == before["directory"] and after["bytes"] == before["bytes"]
        assert report(updated) == old_report
        project = updated
    assert datum(project)["name"] == renamed["name"]
    assert_material(after)


@pytest.mark.parametrize("mode", ["tool", "batch"])
@pytest.mark.parametrize("mutation", ["tilt", "delete"])
def test_invalid_linked_datum_change_preserves_cas_history_and_step(api, mode, mutation):
    env, project = linked_consumer(api)
    before = capture(env, project, 6, "before")
    assert_material(before)
    old = save_snapshot(env, project, "before")
    if mutation == "tilt":
        tilted = datum(project)
        tilted["pose"]["rotation_xyzw"] = [math.sin(math.pi / 8), 0, 0, math.cos(math.pi / 8)]
        tool, arguments = "update_datum", {"definition_id": ROOT, "datum": tilted}
    else:
        tool, arguments = "delete_datum", {"definition_id": ROOT, "datum_id": DATUM, "confirm": True}
    response = request_tool(env, project, mode, tool, arguments, f"invalid-{mutation}")
    after = save_snapshot(env, project, "after")
    assert response.status_code == 422, response.text
    assert after == old
    assert_history(env, project, old)
