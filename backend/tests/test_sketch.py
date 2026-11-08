from sketch_fixtures import authored_arc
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
        authored_arc({"entity_id": "arc", "type": "arc", "start": [24, 0], "through": [25, 1], "end": [26, 0]}),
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
    assert reports["outline"]["status"] == "overconstrained"
    assert reports["outline"]["degrees_of_freedom"] == 0
    assert reports["outline"]["redundant_constraints"] == 2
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


@pytest.mark.parametrize("operation", ["cut", "hole"])
def test_local_face_datum_drives_real_sketch_cut_with_unique_source_and_rejects_ambiguous_face(tmp_path, operation):
    from test_template_references import template_root

    with TestClient(create_app(tmp_path / operation, build=build_geometry)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
        url = f"/api/v1/projects/{project['id']}"
        part = next(item for item in project["geometry"]["parts"] if item["part_id"] == "shell")
        reference = max((item for item in part["topology_refs"] if item["kind"] == "face"
                         and item["geometry_type"] == "PLANE" and item["normal"] == [0, 0, 1]
                         and item["point_mm"][2] == 2 and item["selectable"]), key=lambda item: item["area_mm2"])
        definition = next(item for item in project["part_definitions"] if item["source_part_id"] == "shell")
        datum_id = "selected-floor-plane"
        assert reference["source_status"] == "ambiguous"
        store = client.app.state.service.store
        snapshot, versions = store.load_raw(project["id"]), store.versions(project["id"])
        step = store.artifact_dir(project["id"], 1) / "model.step"
        original_step = step.read_bytes()
        rejected = client.post(url + "/tools", json={
            "tool": "create_datum", "expected_version": 1, "arguments": {"definition_id": definition["definition_id"],
                "datum": {"datum_id": datum_id, "name": "歧义底面", "kind": "plane",
                    "pose": {"translation_mm": reference["point_mm"], "rotation_xyzw": [0, 0, 0, 1]},
                    "topology_source": {"part_id": part["part_id"], "reference_id": reference["reference_id"],
                        "fingerprint": reference["fingerprint"], "design_version": 1}}},
        })
        assert rejected.status_code == 422, rejected.text
        assert rejected.json()["detail"]["code"] == "ambiguous_brep_source"
        assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
        assert step.read_bytes() == original_step

        project, url = template_root(client, "shell")
        part = project["geometry"]["parts"][0]
        reference = next(item for item in part["topology_refs"] if item["kind"] == "face"
                         and item["normal"] == [0, 0, 1] and item["point_mm"][2] == 2)
        assert reference["source_status"] == "unique"
        source_key = reference["source_keys"][0]
        definition = project["part_definitions"][0]
        base_version = project["current_version"]
        created = client.post(url + "/tools", json={
            "tool": "create_datum", "expected_version": base_version, "arguments": {"definition_id": definition["definition_id"],
                "datum": {"datum_id": datum_id, "name": "底面平面", "kind": "plane",
                    "pose": {"translation_mm": reference["point_mm"], "rotation_xyzw": [0, 0, 0, 1]},
                    "topology_source": {"part_id": part["part_id"], "reference_id": reference["reference_id"],
                        "fingerprint": reference["fingerprint"], "design_version": base_version}}},
        })
        assert created.status_code == 200, created.text
        project = created.json()["project"]
        assert project["current_version"] == base_version + 1
        source = project["part_definitions"][0]["datums"][0]["topology_source"]
        assert source["design_version"] == base_version + 1 and source["reference_id"] != reference["reference_id"]
        assert source["source_key"] == source_key

        sketch = {"sketch_id": "floor-hole", "name": "底面孔", "plane": "XY", "origin": [0, 0, 0],
            "datum_definition_id": definition["definition_id"], "datum_id": datum_id,
            "entities": [{"entity_id": "hole", "type": "circle", "center": [0, 0], "radius": 2}],
            "constraints": [{"constraint_id": "fixed", "kind": "fixed", "entity_ids": ["hole"]}]}
        saved = client.post(url + "/tools", json={"tool": "create_sketch", "expected_version": project["current_version"],
            "arguments": {"sketch": sketch}})
        assert saved.status_code == 200, saved.text
        project = saved.json()["project"]
        report = next(item for item in project["geometry"]["sketch_reports"] if item["sketch_id"] == "floor-hole")
        assert report["plane_frame"]["origin_mm"] == pytest.approx(reference["point_mm"])
        assert report["plane_frame"]["normal"] == [0, 0, 1]
        assert report["datum_id"] == datum_id

        original_volume = project["geometry"]["exact"]["volume_mm3"]
        cut = client.post(url + "/tools", json={"tool": "create_feature", "expected_version": project["current_version"],
            "arguments": {"feature": {"feature_id": f"face-{operation}", "name": "局部基准切孔", "type": operation,
                "parameters": {"sketch_id": "floor-hole", "length": 3, "reverse": True},
                "depends_on": ["shell"]}}})
        assert cut.status_code == 200, cut.text
        project = cut.json()["project"]
        assert project["current_version"] == project["geometry"]["design_version"] == base_version + 3
        assert project["geometry"]["exact"]["volume_mm3"] < original_volume - 10
        assert project["geometry"]["exact"]["valid"]
        path = store.artifact_dir(project["id"], project["current_version"]) / "model.step"
        shape = cq.importers.importStep(str(path)).val()
        assert shape.isValid() and len(shape.Solids()) == project["geometry"]["exact"]["solid_count"]
        assert any(face.geomType() == "CYLINDER" and face.Center().x == pytest.approx(reference["point_mm"][0])
                   and face.Center().y == pytest.approx(reference["point_mm"][1]) for face in shape.Faces())
        datum = next(item for item in project["part_definitions"][0]["datums"] if item["datum_id"] == datum_id)
        assert datum["status"] == "valid" and datum["topology_source"]["source_key"] == source_key
        assert datum["topology_source"]["design_version"] == project["current_version"]
        updated_report = next(item for item in project["geometry"]["sketch_reports"] if item["sketch_id"] == "floor-hole")
        assert updated_report["plane_frame"]["origin_mm"] == pytest.approx(reference["point_mm"])
        assert not updated_report["diagnostics"]

        snapshot, versions = store.load_raw(project["id"]), store.versions(project["id"])
        original_step = path.read_bytes()
        rejected = client.post(url + "/tools", json={
            "tool": "create_datum", "expected_version": project["current_version"],
            "arguments": {"definition_id": definition["definition_id"], "datum": {
                "datum_id": "stale-face-selection", "name": "过期面选择", "kind": "plane",
                "pose": datum["pose"], "topology_source": {
                    "part_id": part["part_id"], "reference_id": reference["reference_id"],
                    "fingerprint": reference["fingerprint"], "design_version": base_version}}},
        })
        assert rejected.status_code == 422
        assert rejected.json()["detail"]["code"] == "invalid_datum_reference"
        assert store.load_raw(project["id"]) == snapshot and store.versions(project["id"]) == versions
        assert path.read_bytes() == original_step


@pytest.mark.parametrize("operation", ["fillet", "chamfer"])
def test_selected_brep_edge_drives_real_edge_treatment_and_rejects_stale_reference(tmp_path, operation):
    from app import topology
    from app.cad import _make_feature
    from test_template_references import template_root
    from test_topology_references import change, saved_shape

    with TestClient(create_app(tmp_path / operation, build=build_geometry)) as client:
        login(client)
        project, url = template_root(client, "shell")
        part = next(item for item in project["geometry"]["parts"] if item["part_id"] == "shell")
        edge = max((item for item in part["topology_refs"] if item["kind"] == "edge" and item["selectable"]
                    and item["source_status"] == "unique" and item["geometry_type"] == "CIRCLE"
                    and item["point_mm"][2] == 0), key=lambda item: item["length_mm"])
        key = edge["source_keys"][0]
        original_version = project["current_version"]
        parameters = {"target_feature_id": "shell", "size": 0.5, "edge_set": "selected",
            "edge_reference_id": edge["reference_id"], "edge_fingerprint": edge["fingerprint"],
            "edge_part_id": part["part_id"], "topology_design_version": original_version}
        changed = client.post(url + "/tools", json={"tool": "create_feature", "expected_version": original_version,
            "arguments": {"feature": {"feature_id": f"selected-{operation}", "name": f"选定边{operation}",
                "type": operation, "parameters": parameters, "depends_on": ["shell"]}}})
        assert changed.status_code == 200, changed.text
        project = changed.json()["project"]
        assert project["current_version"] == original_version + 1
        assert project["geometry"]["exact"]["valid"]
        feature = project["features"][-1]
        assert feature["parameters"]["edge_source_key"] == key
        updated = client.post(url + "/tools", json={"tool": "update_feature_parameters",
            "expected_version": project["current_version"], "arguments": {"feature_id": feature["feature_id"],
                "parameters": {"size": 0.6}}})
        assert updated.status_code == 200, updated.text
        project = updated.json()["project"]
        assert project["current_version"] == original_version + 2
        assert project["geometry"]["exact"]["valid"]
        path = client.app.state.service.store.artifact_dir(project["id"], project["current_version"]) / "model.step"
        original_step = path.read_bytes()
        imported = cq.importers.importStep(str(path)).val()
        assert imported.isValid() and len(imported.Solids()) == project["geometry"]["exact"]["solid_count"]

        stale = client.post(url + "/tools", json={"tool": "create_feature", "expected_version": project["current_version"],
            "arguments": {"feature": {"feature_id": "stale-selected-edge", "name": "过期选定边", "type": operation,
                "parameters": {**parameters, "target_feature_id": "shell"}, "depends_on": ["shell"]}}})
        assert stale.status_code == 409
        assert stale.json()["detail"]["code"] == "stale_edge_reference"
        project = change(client, url, project, "update_feature_parameters", {
            "feature_id": "shell", "parameters": {"corner_radius": 5},
        })
        assert project["current_version"] == original_version + 3
        assert project["features"][-1]["parameters"]["edge_source_key"] == key
        shell = next(item for item in project["features"] if item["feature_id"] == "shell")
        base = _make_feature(shell, shell["parameters"], shell["parameters"], {}, [], [], [])
        status, followed_edge = topology.resolve(base, "edge", key)
        assert status == "unique"
        assert followed_edge.Length() > edge["length_mm"]
        current_path, followed_shape = saved_shape(client, project)
        assert followed_shape.Volume() < base.Volume()
        assert followed_shape.Volume() != pytest.approx(imported.Volume(), rel=1e-7)
        assert path.read_bytes() == original_step

        square = _make_feature(shell, {**shell["parameters"], "corner_radius": 0}, shell["parameters"], {}, [], [], [])
        assert square.isValid() and topology.resolve(square, "edge", key) == ("missing", None)
        store = client.app.state.service.store
        snapshot, versions = store.load_raw(project["id"]), store.versions(project["id"])
        current_step = current_path.read_bytes()
        missing = client.post(url + "/tools", json={"tool": "update_feature_parameters",
            "expected_version": project["current_version"], "arguments": {"feature_id": "shell",
                "parameters": {"corner_radius": 0}}})
        assert missing.status_code == 422, missing.text
        assert missing.json()["detail"]["code"] == "geometry_failure"
        assert "missing_edge_reference" in missing.text
        assert store.load_raw(project["id"]) == snapshot
        assert store.versions(project["id"]) == versions
        assert current_path.read_bytes() == current_step

        assert path.read_bytes() == original_step
