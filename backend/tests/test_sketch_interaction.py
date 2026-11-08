from sketch_fixtures import authored_arc
import copy
import math

import cadquery as cq
import pytest
from fastapi.testclient import TestClient

from app.cad import build_geometry
from app.domain import Sketch
from app.main import create_app
from app.sketch_solver import preview_sketch, solve_sketch
from auth_helpers import login


def rectangle():
    points = [(0, 0), (20, 0), (20, 10), (0, 10)]
    return {"sketch_id": "outline", "name": "交互矩形", "plane": "XY", "entities": [
        {"entity_id": f"e{i}", "type": "line", "start": list(points[i]), "end": list(points[(i + 1) % 4])}
        for i in range(4)], "constraints": [
        {"constraint_id": f"join{i}", "kind": "coincident", "entity_ids": [f"e{i}", f"e{(i + 1) % 4}"]}
        for i in range(4)] + [
        {"constraint_id": f"direction{i}", "kind": "horizontal" if i % 2 == 0 else "vertical", "entity_ids": [f"e{i}"]}
        for i in range(4)]}


def test_rectangle_dof_dimensions_redundancy_and_conflict_use_real_solver():
    sketch = rectangle()
    assert solve_sketch(sketch)["degrees_of_freedom"] == 4
    sketch["constraints"] += [
        {"constraint_id": "anchor", "kind": "fixed_point", "entity_ids": ["e0"], "value": 0},
        {"constraint_id": "width", "kind": "length", "entity_ids": ["e0"], "value": 24},
        {"constraint_id": "height", "kind": "length", "entity_ids": ["e1"], "value": 12},
    ]
    solved = preview_sketch({"sketch": sketch, "source_version": 1})
    assert solved["report"]["status"] == "fully_constrained", solved["report"]
    assert solved["report"]["degrees_of_freedom"] == 0
    assert solved["report"]["closed_wire_count"] == 1
    assert solved["entities"][1]["end"] == pytest.approx([24, 12], abs=1e-6)
    sketch["constraints"].append({"constraint_id": "duplicate", "kind": "length", "entity_ids": ["e0"], "value": 24})
    report = solve_sketch(sketch)
    assert report["status"] == "overconstrained" and report["redundant_constraints"] == 1
    sketch["constraints"][-1]["value"] = 30
    failed = preview_sketch({"sketch": sketch, "source_version": 1})
    assert failed["report"]["status"] == "contradictory" and failed["entities"] == []


@pytest.mark.parametrize("kind", ["parallel", "perpendicular", "equal"])
def test_line_relations_move_unfixed_geometry(kind):
    sketch = {"sketch_id": "relations", "name": "直线关系", "entities": [
        {"entity_id": "a", "type": "line", "start": [0, 0], "end": [10, 0]},
        {"entity_id": "b", "type": "line", "start": [0, 20], "end": [7, 23]},
    ], "constraints": [{"kind": "fixed", "entity_ids": ["a"]}, {"kind": kind, "entity_ids": ["a", "b"]}]}
    solved = preview_sketch({"sketch": sketch, "source_version": 1})
    assert solved["report"]["status"] == "underconstrained", solved["report"]
    b = solved["entities"][1]
    dx, dy = [b["end"][i] - b["start"][i] for i in range(2)]
    assert (dy if kind == "parallel" else dx if kind == "perpendicular" else math.hypot(dx, dy) - 10) == pytest.approx(0, abs=1e-6)


def test_equal_arc_circle_radii_and_fixed_arc_dofs():
    sketch = {"sketch_id": "round", "name": "等半径", "entities": [
        authored_arc({"entity_id": "arc", "type": "arc", "start": [0, 0], "through": [5, 5], "end": [10, 0]}),
        {"entity_id": "circle", "type": "circle", "center": [30, 0], "radius": 3},
    ], "constraints": [{"kind": "fixed", "entity_ids": ["arc"]}, {"kind": "equal", "entity_ids": ["arc", "circle"]}]}
    result = preview_sketch({"sketch": sketch, "source_version": 7})
    assert result["report"]["degrees_of_freedom"] == 2
    assert result["entities"][1]["radius"] == pytest.approx(5, abs=1e-6)
    assert result["entities"][0]["through"] == pytest.approx([5, 5], abs=1e-6)
    with pytest.raises(ValueError, match="only to lines"):
        Sketch.model_validate({**sketch, "constraints": [{"kind": "horizontal", "entity_ids": ["arc"]}]})
    with pytest.raises(ValueError, match="Equal requires"):
        Sketch.model_validate({**sketch, "entities": [sketch["entities"][0], {"entity_id": "line", "type": "line", "start": [0, 0], "end": [1, 0]}],
                               "constraints": [{"kind": "equal", "entity_ids": ["arc", "line"]}]})


def test_direction_relations_escape_initial_parallel_or_perpendicular_and_circle_length_is_circumference():
    for kind, end in (("parallel", [0, 10]), ("perpendicular", [10, 0])):
        sketch = {"sketch_id": "direction", "name": "方向", "entities": [
            {"entity_id": "a", "type": "line", "start": [0, 0], "end": [10, 0]},
            {"entity_id": "b", "type": "line", "start": [0, 0], "end": end},
        ], "constraints": [{"kind": "fixed", "entity_ids": ["a"]}, {"kind": kind, "entity_ids": ["a", "b"]}]}
        assert solve_sketch(sketch)["status"] == "underconstrained"
    result = preview_sketch({"source_version": 1, "sketch": {"sketch_id": "circumference", "name": "周长", "entities": [
        {"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": 2}],
        "constraints": [{"kind": "length", "entity_ids": ["circle"], "value": 10 * math.pi}]}})
    assert result["entities"][0]["radius"] == pytest.approx(5, abs=1e-6)
    assert result["report"]["degrees_of_freedom"] == 2
    rejected = preview_sketch({"source_version": 1, "sketch": {"sketch_id": "oversized", "name": "超界", "entities": [
        {"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": 2}],
        "constraints": [{"kind": "radius", "entity_ids": ["circle"], "value": 20000}]}})
    assert rejected["report"]["status"] == "invalid_geometry" and rejected["entities"] == []


def test_preview_save_reload_extrude_edit_delete_and_failure_rollback(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "blank"}).json()
        url = f"/api/v1/projects/{project['id']}"
        def tool(name, arguments, version=None):
            return client.post(url + "/tools", json={"tool": name, "expected_version": version or project["current_version"], "arguments": arguments})
        sketch = rectangle()
        preview = tool("preview_sketch", {"sketch": sketch})
        assert preview.status_code == 200, preview.text
        assert preview.json()["result"]["report"]["degrees_of_freedom"] == 4
        assert client.get(url).json() == project
        assert len(client.get(url + "/versions").json()) == 1

        saved = tool("create_sketch", {"sketch": sketch})
        assert saved.status_code == 200, saved.text
        project = saved.json()["project"]
        assert client.get(url).json()["sketches"] == project["sketches"]
        removed = tool("delete_sketch", {"sketch_id": "outline"})
        assert removed.status_code == 200, removed.text
        project = removed.json()["project"]
        assert project["sketches"] == [] and project["geometry"] is None
        project = tool("create_sketch", {"sketch": sketch}).json()["project"]
        failed = copy.deepcopy(sketch)
        failed["constraints"] += [{"kind": "fixed", "entity_ids": ["e0"]}, {"kind": "length", "entity_ids": ["e0"], "value": 50}]
        rejected = tool("update_sketch", {"sketch": failed})
        assert rejected.status_code == 422 and rejected.json()["detail"]["code"] == "geometry_failure"
        assert client.get(url).json() == project

        solid = tool("create_feature", {"feature": {"feature_id": "solid", "name": "矩形拉伸", "type": "extrude",
            "parameters": {"sketch_id": "outline", "length": 5}, "depends_on": []}})
        assert solid.status_code == 200, solid.text
        project = solid.json()["project"]
        assert project["geometry"]["exact"]["volume_mm3"] == pytest.approx(1000, abs=1e-4)
        step = client.app.state.service.store.artifact_dir(project["id"], project["current_version"]) / "model.step"
        original_step = step.read_bytes()
        shape = cq.importers.importStep(str(step)).val()
        assert shape.isValid() and len(shape.Solids()) == 1 and shape.Volume() == pytest.approx(1000)
        rejected = tool("update_sketch", {"sketch": failed})
        assert rejected.status_code == 422
        assert step.read_bytes() == original_step and client.get(url).json() == project
        assert tool("delete_sketch", {"sketch_id": "outline"}).json()["detail"]["code"] == "sketch_in_use"

        sketch["constraints"].append({"constraint_id": "size", "kind": "length", "entity_ids": ["e0"], "value": 24})
        changed = tool("update_sketch", {"sketch": sketch})
        assert changed.status_code == 200, changed.text
        project = changed.json()["project"]
        assert project["geometry"]["exact"]["volume_mm3"] > 1000
        assert project["geometry"]["design_version"] == project["current_version"]
        assert tool("preview_sketch", {"sketch": sketch}, version=1).status_code == 409
        project = tool("create_sketch", {"sketch": {"sketch_id": "unused", "name": "辅助圆", "entities": [
            {"entity_id": "circle", "type": "circle", "center": [50, 0], "radius": 2}]}}).json()["project"]
        deleted = tool("apply_design_changes", {"idempotency_key": "remove-outline", "changes": [
            {"tool": "delete_sketch", "arguments": {"sketch_id": "unused"}},
        ]})
        assert deleted.status_code == 200, deleted.text
        assert [item["sketch_id"] for item in deleted.json()["project"]["sketches"]] == ["outline"]
        assert deleted.json()["project"]["geometry"]["exact"]["valid"]
        assert client.get(url + "/versions/2").json()["sketches"][0]["sketch_id"] == "outline"


def test_ellipse_sketch_preview_and_extrude_round_trip_real_step(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "blank"}).json()
        url = f"/api/v1/projects/{project['id']}"
        sketch = {"sketch_id": "ellipse-profile", "name": "旋转椭圆", "plane": "XY", "entities": [
            {"entity_id": "ellipse", "type": "ellipse", "center": [0, 0], "major_radius": 10,
             "minor_radius": 4, "rotation_degrees": 30, "construction": False}], "constraints": []}
        preview = client.post(url + "/tools", json={"tool": "preview_sketch", "expected_version": 1,
                                                       "arguments": {"sketch": sketch}})
        assert preview.status_code == 200, preview.text
        assert preview.json()["result"]["report"]["closed_wire_count"] == 1
        assert preview.json()["result"]["report"]["degrees_of_freedom"] == 5
        assert preview.json()["result"]["entities"][0]["type"] == "ellipse"

        saved = client.post(url + "/tools", json={"tool": "create_sketch", "expected_version": 1,
                                                    "arguments": {"sketch": sketch}})
        assert saved.status_code == 200, saved.text
        feature = client.post(url + "/tools", json={"tool": "create_feature", "expected_version": 2,
                                                       "arguments": {"feature": {"feature_id": "ellipse-solid",
                                                           "name": "椭圆拉伸", "type": "extrude",
                                                           "parameters": {"sketch_id": "ellipse-profile", "length": 4,
                                                                          "reverse": False}, "depends_on": []}}})
        assert feature.status_code == 200, feature.text
        project = feature.json()["project"]
        assert project["geometry"]["exact"]["valid"] and project["geometry"]["exact"]["solid_count"] == 1
        expected_volume = math.pi * 10 * 4 * 4
        assert project["geometry"]["exact"]["volume_mm3"] == pytest.approx(expected_volume, abs=1e-5)
        path = client.app.state.service.store.artifact_dir(project["id"], project["current_version"]) / "model.step"
        shape = cq.importers.importStep(str(path)).val()
        assert shape.isValid() and len(shape.Solids()) == 1
        assert shape.Volume() == pytest.approx(expected_volume, abs=1e-5)
        assert any(edge.geomType() == "ELLIPSE" for edge in shape.Edges())

        invalid = {**sketch, "sketch_id": "circle-is-not-ellipse", "entities": [{**sketch["entities"][0],
            "major_radius": 5, "minor_radius": 5}]}
        rejected = client.post(url + "/tools", json={"tool": "create_sketch", "expected_version": 3,
                                                        "arguments": {"sketch": invalid}})
        assert rejected.status_code == 422
        assert client.get(url).json() == project


def test_periodic_spline_sketch_preview_and_extrude_round_trip_real_step(tmp_path):
    control_points = [[10, 0], [7, 7], [0, 9], [-7, 6], [-10, 0], [-5, -7], [2, -8], [8, -5]]
    sketch = {"sketch_id": "spline-profile", "name": "闭合周期样条", "plane": "XY", "entities": [
        {"entity_id": "spline", "type": "spline", "control_points": control_points, "construction": False}],
        "constraints": [{"kind": "fixed", "entity_ids": ["spline"]}]}
    report, wires, edges = solve_sketch(sketch, return_entity_edges=True)
    assert report["status"] == "fully_constrained" and report["degrees_of_freedom"] == 0
    assert report["closed_wire_count"] == 1 and wires[0].IsClosed()
    assert edges["spline"].geomType() == "BSPLINE" and edges["spline"].IsClosed()
    assert preview_sketch({"source_version": 1, "sketch": sketch})["entities"][0]["control_points"] == control_points

    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "blank"}).json()
        url = f"/api/v1/projects/{project['id']}"
        response = client.post(url + "/tools", json={"tool": "preview_sketch", "expected_version": 1,
                                                        "arguments": {"sketch": sketch}})
        assert response.status_code == 200, response.text
        assert response.json()["result"]["report"]["closed_wire_count"] == 1
        assert response.json()["result"]["report"]["degrees_of_freedom"] == 0
        saved = client.post(url + "/tools", json={"tool": "create_sketch", "expected_version": 1,
                                                    "arguments": {"sketch": sketch}})
        assert saved.status_code == 200, saved.text
        feature = client.post(url + "/tools", json={"tool": "create_feature", "expected_version": 2,
                                                       "arguments": {"feature": {"feature_id": "spline-solid",
                                                           "name": "周期样条拉伸", "type": "extrude",
                                                           "parameters": {"sketch_id": "spline-profile", "length": 4,
                                                                          "reverse": False}, "depends_on": []}}})
        assert feature.status_code == 200, feature.text
        project = feature.json()["project"]
        assert project["geometry"]["exact"]["valid"] and project["geometry"]["exact"]["solid_count"] == 1
        path = client.app.state.service.store.artifact_dir(project["id"], project["current_version"]) / "model.step"
        actual = cq.importers.importStep(str(path)).val()
        expected = cq.Solid.extrudeLinear(cq.Face.makeFromWires(cq.Wire.assembleEdges([edges["spline"]])), cq.Vector(0, 0, 4))
        assert actual.isValid() and len(actual.Solids()) == 1
        assert abs(actual.cut(expected).Volume()) < 1e-6 and abs(expected.cut(actual).Volume()) < 1e-6

        invalid = {**sketch, "sketch_id": "bad-spline", "entities": [{"entity_id": "spline", "type": "spline",
            "control_points": [[0, 0], [1, 1], [0, 0], [-1, 1]], "construction": False}]}
        rejected = client.post(url + "/tools", json={"tool": "create_sketch", "expected_version": 3,
                                                        "arguments": {"sketch": invalid}})
        assert rejected.status_code == 422
        assert client.get(url).json() == project


def test_preview_rejects_viewer_stale_inflight_results_and_kills_timeout(tmp_path, monkeypatch):
    import app.service as service_module
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "blank"}).json()
        url = f"/api/v1/projects/{project['id']}"
        request = {"tool": "preview_sketch", "expected_version": 1, "arguments": {"sketch": rectangle()}}
        client.post("/api/v1/admin/users", json={"username": "viewer", "password": "TestPasswordForViewer42!"})
        assert client.put(url + "/members", json={"username": "viewer", "role": "viewer"}).status_code == 200
        operations = client.get(url + "/operations").json()
        admin_token = client.headers["X-Session-Token"]
        login(client, "viewer", "TestPasswordForViewer42!")
        assert client.post(url + "/tools", json=request).status_code == 403
        client.headers["X-Session-Token"] = admin_token
        assert client.get(url + "/operations").json() == operations
        monkeypatch.setattr(service_module, "SKETCH_PREVIEW_TIMEOUT_SECONDS", 0.001)
        processes = []
        original_spawn = asyncio.create_subprocess_exec
        async def capture_spawn(*args, **kwargs):
            process = await original_spawn(*args, **kwargs)
            processes.append(process)
            return process
        monkeypatch.setattr(asyncio, "create_subprocess_exec", capture_spawn)
        failed = client.post(url + "/tools", json=request)
        assert failed.status_code == 422 and failed.json()["detail"]["code"] == "sketch_preview_timeout"
        assert len(processes) == 1 and processes[0].returncode is not None
        assert client.get(url).json() == project
        assert client.get(url + "/operations").json() == operations
        monkeypatch.setattr(service_module, "SKETCH_PREVIEW_TIMEOUT_SECONDS", 20)
        async def invalid_output_spawn(*args, **kwargs):
            return await original_spawn(service_module.sys.executable, "-c", "print('invalid worker output')", **kwargs)
        monkeypatch.setattr(asyncio, "create_subprocess_exec", invalid_output_spawn)
        invalid_output = client.post(url + "/tools", json=request)
        assert invalid_output.status_code == 422 and invalid_output.json()["detail"]["code"] == "sketch_preview_failed"
        assert client.get(url).json() == project
        assert client.get(url + "/operations").json() == operations
        monkeypatch.setattr(asyncio, "create_subprocess_exec", capture_spawn)
        service = client.app.state.service
        original = service._solve_sketch_preview
        async def changed_during_preview(current, sketch, projection=None, section=None):
            result = await original(current, sketch, projection, section)
            await service.tool(current.id, "update_design_brief", current.current_version, {"request_text": "并发修改"})
            return result
        monkeypatch.setattr(service, "_solve_sketch_preview", changed_during_preview)
        stale = client.post(url + "/tools", json=request)
        assert stale.status_code == 409 and stale.json()["detail"]["code"] == "version_conflict"
        assert client.get(url).json()["current_version"] == 2
import asyncio


def test_cancelled_preview_reaps_worker_and_preview_concurrency_is_bounded(tmp_path, monkeypatch):
    from app.domain import Project
    from app.service import DesignService
    from app.store import DesignError, Store
    async def exercise():
        service = DesignService(Store(tmp_path), build=build_geometry)
        started, processes = asyncio.Event(), []
        original = asyncio.create_subprocess_exec
        async def capture_spawn(*args, **kwargs):
            process = await original(*args, **kwargs)
            processes.append(process)
            started.set()
            return process
        monkeypatch.setattr(asyncio, "create_subprocess_exec", capture_spawn)
        task = asyncio.create_task(service._solve_sketch_preview(Project(template_id="blank"), Sketch.model_validate(rectangle())))
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert processes[0].returncode is not None
        await service.sketch_preview_slot.acquire()
        await service.sketch_preview_slot.acquire()
        try:
            with pytest.raises(DesignError) as failure:
                await service._solve_sketch_preview(Project(template_id="blank"), Sketch.model_validate(rectangle()))
            assert failure.value.code == "sketch_preview_busy"
        finally:
            service.sketch_preview_slot.release()
            service.sketch_preview_slot.release()
            await service.close()
    asyncio.run(exercise())
