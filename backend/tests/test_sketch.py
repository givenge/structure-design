import pytest
import cadquery as cq
from fastapi.testclient import TestClient

from app.cad import build_geometry
from app.domain import Project, Sketch, default_project
from app.main import create_app
from auth_helpers import login


def rectangle_with_arc():
    entities = [
        {"entity_id": "bottom", "type": "line", "start": [0, 0], "end": [20, 0]},
        {"entity_id": "right", "type": "line", "start": [20, 0], "end": [20, 10]},
        {"entity_id": "top", "type": "line", "start": [20, 10], "end": [0, 10]},
        {"entity_id": "left", "type": "line", "start": [0, 10], "end": [0, 0]},
        {"entity_id": "arc", "type": "arc", "start": [24, 0], "through": [25, 1], "end": [26, 0]},
    ]
    constraints = []
    for index, name in enumerate(("bottom", "right", "top", "left")):
        constraints.append({"kind": "coincident", "entity_ids": [name, ("right", "top", "left", "bottom")[index]]})
    for name, angle, length in (("bottom", 0, 20), ("right", 90, 10), ("top", 180, 20), ("left", -90, 10)):
        constraints.extend([
            {"kind": "orientation", "entity_ids": [name], "value": angle},
            {"kind": "length", "entity_ids": [name], "value": length},
        ])
    constraints.extend([
        {"kind": "fixed_point", "entity_ids": ["bottom"], "value": 0},
        {"kind": "fixed", "entity_ids": ["arc"]},
    ])
    return {"sketch_id": "outline", "name": "闭合轮廓与圆弧", "plane": "XY", "entities": entities, "constraints": constraints}


def test_sketch_contract_rejects_unknown_entities_and_missing_references():
    with pytest.raises(ValueError, match="references a missing entity"):
        Sketch(sketch_id="bad", name="坏草图", entities=[
            {"entity_id": "line", "type": "line", "start": [0, 0], "end": [1, 0]},
        ], constraints=[{"kind": "length", "entity_ids": ["missing"], "value": 1}])
    with pytest.raises(ValueError, match="Radius applies"):
        Sketch(sketch_id="bad", name="坏半径", entities=[
            {"entity_id": "line", "type": "line", "start": [0, 0], "end": [1, 0]},
        ], constraints=[{"kind": "radius", "entity_ids": ["line"], "value": 1}])


def test_project_sketch_budget_caps_total_solver_work():
    sketches = [Sketch(sketch_id=f"s{i}", name=f"草图{i}", entities=[
        {"entity_id": f"l{j}", "type": "line", "start": [j, 0], "end": [j + 1, 0]}
        for j in range(64)
    ]) for i in range(9)]
    project = default_project()
    with pytest.raises(ValueError, match="solver budget"):
        Project.model_validate({**project.model_dump(), "sketches": sketches})


def test_real_cad_reports_closed_profiles_degrees_of_freedom_and_conflicts(tmp_path):
    project = {
        "schema_version": "1.0", "units": "mm", "current_version": 1,
        "features": [{"feature_id": "shell", "name": "下壳", "type": "shell",
                      "parameters": {"length": 150, "width": 100, "height": 40, "wall_thickness": 2,
                                     "floor_thickness": 2, "corner_radius": 4, "draft_angle": 0}, "depends_on": []}],
        "sketches": [rectangle_with_arc(), {
            "sketch_id": "circle", "name": "定位圆", "plane": "XZ", "origin": [0, 0, 8],
            "entities": [{"entity_id": "c1", "type": "circle", "center": [30, 20], "radius": 5}],
            "constraints": [{"kind": "radius", "entity_ids": ["c1"], "value": 5}],
        }],
    }
    result = build_geometry(project, tmp_path / "cad")
    assert result["status"] == "success", result["diagnostics"]
    assert result["exact"]["valid"] and result["exact"]["solid_count"] == 1
    reports = {item["sketch_id"]: item for item in result["sketch_reports"]}
    assert reports["outline"]["status"] == "fully_constrained"
    assert reports["outline"]["closed_wire_count"] == 1
    assert reports["outline"]["wire_count"] == 2
    assert reports["circle"]["status"] == "underconstrained"
    assert reports["circle"]["degrees_of_freedom"] == 2
    project["sketches"].append({
        "sketch_id": "conflict", "name": "矛盾尺寸", "plane": "XY",
        "entities": [{"entity_id": "line", "type": "line", "start": [0, 0], "end": [10, 0]}],
        "constraints": [{"kind": "fixed", "entity_ids": ["line"]}, {"kind": "length", "entity_ids": ["line"], "value": 12}],
    })
    rejected = build_geometry(project, tmp_path / "conflict")
    assert rejected["status"] == "geometry_failure"
    assert rejected["sketch_reports"][-1]["status"] == "contradictory"


def test_sketch_tools_commit_same_versioned_project_and_reject_conflicting_constraints(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
        url = f"/api/v1/projects/{project['id']}"
        saved = client.post(url + "/tools", json={
            "tool": "create_sketch", "expected_version": 1, "arguments": {"sketch": rectangle_with_arc()},
        })
        assert saved.status_code == 200, saved.text
        project = saved.json()["project"]
        assert project["current_version"] == 2
        assert project["geometry"]["design_version"] == 2
        assert project["geometry"]["sketch_reports"][0]["closed_wire_count"] == 1
        store = client.app.state.service.store
        step = store.artifact_dir(project["id"], 2) / "model.step"
        original_step = step.read_bytes()
        imported = cq.importers.importStep(str(step)).val()
        assert imported.isValid() and len(imported.Solids()) == 2

        contradictory = {
            "sketch_id": "contradictory", "name": "矛盾尺寸",
            "entities": [{"entity_id": "line", "type": "line", "start": [0, 0], "end": [10, 0]}],
            "constraints": [{"kind": "fixed", "entity_ids": ["line"]}, {"kind": "length", "entity_ids": ["line"], "value": 12}],
        }
        rejected = client.post(url + "/tools", json={
            "tool": "create_sketch", "expected_version": 2, "arguments": {"sketch": contradictory},
        })
        assert rejected.status_code == 422
        assert rejected.json()["detail"]["code"] == "geometry_failure"
        assert client.get(url).json()["current_version"] == 2
        assert step.read_bytes() == original_step
