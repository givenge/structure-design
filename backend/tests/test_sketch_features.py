import cadquery as cq
import pytest
from fastapi.testclient import TestClient

from app.cad import build_geometry
from app.main import create_app
from auth_helpers import login


def rectangle(sketch_id, plane="XZ", origin=None, width=10, height=8):
    lines = [
        ("bottom", [0, 0], [width, 0]),
        ("right", [width, 0], [width, height]),
        ("top", [width, height], [0, height]),
        ("left", [0, height], [0, 0]),
    ]
    return {
        "sketch_id": sketch_id,
        "name": "矩形封闭截面",
        "plane": plane,
        "origin": origin or [20, 2, 8],
        "entities": [{"entity_id": key, "type": "line", "start": start, "end": end} for key, start, end in lines],
        "constraints": [{"kind": "fixed", "entity_ids": [key]} for key, _, _ in lines],
    }


def add_sketch(client, url, expected_version, sketch):
    return client.post(f"{url}/tools", json={
        "tool": "create_sketch", "expected_version": expected_version, "arguments": {"sketch": sketch},
    })


def add_feature(client, url, expected_version, feature_id, kind, sketch_id, length, reverse=False):
    return client.post(f"{url}/tools", json={
        "tool": "create_feature", "expected_version": expected_version, "arguments": {"feature": {
            "feature_id": feature_id, "name": feature_id, "type": kind,
            "parameters": {"sketch_id": sketch_id, "length": length, "reverse": reverse},
            "depends_on": ["shell"],
        }},
    })


def test_sketch_extrude_and_cut_commit_same_versioned_geometry_and_real_step(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={}).json()
        url = f"/api/v1/projects/{project['id']}"
        original_volume = project["geometry"]["exact"]["volume_mm3"]

        response = add_sketch(client, url, 1, rectangle("pad-profile"))
        assert response.status_code == 200, response.text
        project = response.json()["project"]
        assert project["current_version"] == 2
        assert project["geometry"]["design_version"] == 2

        response = add_feature(client, url, 2, "pad", "extrude", "pad-profile", 6)
        assert response.status_code == 200, response.text
        project = response.json()["project"]
        assert project["current_version"] == 3
        pad_volume = project["geometry"]["exact"]["volume_mm3"]
        assert pad_volume > original_volume
        store = client.app.state.service.store
        path = store.artifact_dir(project["id"], 3) / "model.step"
        original_step = path.read_bytes()
        pad = cq.importers.importStep(str(path)).val()
        assert pad.isValid() and len(pad.Solids()) == 2

        cut_profile = rectangle("cut-profile", plane="XY", origin=[30, 30, 40], width=10, height=10)
        response = add_sketch(client, url, 3, cut_profile)
        assert response.status_code == 200, response.text
        response = add_feature(client, url, 4, "floor-cut", "cut", "cut-profile", 42, reverse=True)
        assert response.status_code == 200, response.text
        project = response.json()["project"]
        assert project["current_version"] == 5
        assert project["geometry"]["exact"]["volume_mm3"] == pytest.approx(pad_volume - 200, abs=1e-5)
        cut_path = store.artifact_dir(project["id"], 5) / "model.step"
        cut = cq.importers.importStep(str(cut_path)).val()
        assert cut.isValid() and len(cut.Solids()) == 2
        assert cut.Volume() == pytest.approx(project["geometry"]["exact"]["volume_mm3"], rel=1e-7)

        open_profile = rectangle("open-profile")
        open_profile["entities"].pop()
        open_profile["constraints"].pop()
        open_profile["entities"][-1]["end"] = [0, 8]
        response = add_sketch(client, url, 5, open_profile)
        assert response.status_code == 200, response.text
        current = response.json()["project"]
        assert current["geometry"]["sketch_reports"][-1]["closed_wire_count"] == 0
        response = add_feature(client, url, 6, "bad-pad", "extrude", "open-profile", 6)
        assert response.status_code == 422
        assert response.json()["detail"]["code"] == "geometry_failure"
        assert client.get(url).json()["current_version"] == 6
        assert path.read_bytes() == original_step

        outside_profile = rectangle("outside-cut", plane="XY", origin=[300, 300, 40], width=10, height=10)
        response = add_sketch(client, url, 6, outside_profile)
        assert response.status_code == 200, response.text
        response = add_feature(client, url, 7, "empty-cut", "cut", "outside-cut", 42, reverse=True)
        assert response.status_code == 422
        assert response.json()["detail"]["code"] == "geometry_failure"
        assert client.get(url).json()["current_version"] == 7


@pytest.mark.parametrize("offset,width", [([3, 3], 4), ([8, 8], 10), ([300, 300], 4)],
                         ids=["nested", "overlapping", "outside-stock"])
def test_multi_polygon_cut_rejects_overlapping_nested_or_outside_wires(tmp_path, offset, width):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={}).json()
        url = f"/api/v1/projects/{project['id']}"
        sketch = rectangle("multi-profile", plane="XY", origin=[30, 30, 40], width=10, height=10)
        second = rectangle("second", plane="XY", origin=[30, 30, 40], width=width, height=width)
        prefix = "second-"
        for entity in second["entities"]:
            entity["entity_id"] = prefix + entity["entity_id"]
            for key in ("start", "end"):
                entity[key] = [entity[key][0] + offset[0], entity[key][1] + offset[1]]
        sketch["entities"].extend(second["entities"])
        sketch["constraints"].extend(
            {"kind": "fixed", "entity_ids": [prefix + entity_id]}
            for entity_id in ("bottom", "right", "top", "left")
        )

        response = add_sketch(client, url, 1, sketch)
        assert response.status_code == 200, response.text
        response = add_feature(client, url, 2, "invalid-multi-cut", "cut", "multi-profile", 42, reverse=True)
        assert response.status_code == 422
        assert response.json()["detail"]["code"] == "geometry_failure"
        assert client.get(url).json()["current_version"] == 2


def test_multiwire_cut_rejects_curved_profiles_without_step_mapping(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={}).json()
        url = f"/api/v1/projects/{project['id']}"
        sketch = {
            "sketch_id": "multi-circle-profile", "name": "双圆轮廓", "plane": "XY",
            "origin": [30, 30, 40], "entities": [
                {"entity_id": "left-circle", "type": "circle", "center": [0, 0], "radius": 2},
                {"entity_id": "right-circle", "type": "circle", "center": [8, 0], "radius": 2},
            ], "constraints": [],
        }
        response = add_sketch(client, url, 1, sketch)
        assert response.status_code == 200, response.text
        assert response.json()["project"]["geometry"]["sketch_reports"][-1]["closed_wire_count"] == 2
        response = add_feature(client, url, 2, "unsupported-multi-circle-cut", "cut",
                               "multi-circle-profile", 42, reverse=True)
        assert response.status_code == 422
        assert response.json()["detail"]["code"] == "geometry_failure"
        assert client.get(url).json()["current_version"] == 2


def test_sketch_feature_rejects_missing_sketch_and_unknown_parameters(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={}).json()
        url = f"/api/v1/projects/{project['id']}"
        missing = add_feature(client, url, 1, "bad", "extrude", "missing", 5)
        assert missing.status_code == 422
        extra = client.post(f"{url}/tools", json={
            "tool": "create_feature", "expected_version": 1, "arguments": {"feature": {
                "feature_id": "bad", "name": "坏拉伸", "type": "extrude",
                "parameters": {"sketch_id": "missing", "length": 5, "reverse": False, "thickness": 1},
                "depends_on": ["shell"],
            }},
        })
        assert extra.status_code == 422
        assert client.get(url).json()["current_version"] == 1


def test_circle_hole_feature_cuts_real_material_and_rejects_non_circular_profile(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={}).json()
        url = f"/api/v1/projects/{project['id']}"
        original_volume = project["geometry"]["exact"]["volume_mm3"]
        circle = {
            "sketch_id": "hole-profile", "name": "圆孔", "plane": "XY", "origin": [50, 50, 40],
            "entities": [{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": 3}],
            "constraints": [{"kind": "fixed", "entity_ids": ["circle"]}],
        }
        response = add_sketch(client, url, 1, circle)
        assert response.status_code == 200, response.text
        response = add_feature(client, url, 2, "hole", "hole", "hole-profile", 42, reverse=True)
        assert response.status_code == 200, response.text
        project = response.json()["project"]
        assert project["geometry"]["exact"]["volume_mm3"] == pytest.approx(original_volume - 18 * 3.141592653589793, rel=1e-7)

        rectangle_profile = rectangle("bad-hole")
        response = add_sketch(client, url, 3, rectangle_profile)
        assert response.status_code == 200, response.text
        response = add_feature(client, url, 4, "square-hole", "hole", "bad-hole", 10)
        assert response.status_code == 422
        assert response.json()["detail"]["code"] == "geometry_failure"
        assert client.get(url).json()["current_version"] == 4


def test_revolve_feature_builds_a_real_solid_from_a_closed_profile(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={}).json()
        url = f"/api/v1/projects/{project['id']}"
        original_volume = project["geometry"]["exact"]["volume_mm3"]
        sketch = rectangle("revolve-profile", plane="XZ", origin=[40, 0, 5], width=10, height=8)
        response = add_sketch(client, url, 1, sketch)
        assert response.status_code == 200, response.text
        response = client.post(f"{url}/tools", json={
            "tool": "create_feature", "expected_version": 2, "arguments": {"feature": {
                "feature_id": "revolve", "name": "旋转凸台", "type": "revolve",
                "parameters": {"sketch_id": "revolve-profile", "angle_degrees": 360,
                                "axis": "y", "axis_position": -5},
                "depends_on": ["shell"],
            }},
        })
        assert response.status_code == 200, response.text
        project = response.json()["project"]
        assert project["current_version"] == 3
        assert project["geometry"]["exact"]["volume_mm3"] > original_volume
        store = client.app.state.service.store
        path = store.artifact_dir(project["id"], 3) / "model.step"
        result = cq.importers.importStep(str(path)).val()
        assert result.isValid() and len(result.Solids()) == 2
        assert result.Volume() == pytest.approx(project["geometry"]["exact"]["volume_mm3"], rel=1e-7)

        outside = rectangle("outside-revolve", plane="XZ", origin=[500, 0, 5], width=10, height=8)
        response = add_sketch(client, url, 3, outside)
        assert response.status_code == 200, response.text
        response = client.post(f"{url}/tools", json={
            "tool": "create_feature", "expected_version": 4, "arguments": {"feature": {
                "feature_id": "detached-revolve", "name": "分离旋转体", "type": "revolve",
                "parameters": {"sketch_id": "outside-revolve", "angle_degrees": 360,
                                "axis": "y", "axis_position": 0},
                "depends_on": ["shell"],
            }},
        })
        assert response.status_code == 422
        assert response.json()["detail"]["code"] == "geometry_failure"
        assert client.get(url).json()["current_version"] == 4


@pytest.mark.parametrize(("kind", "size"), [("fillet", 0.25), ("chamfer", 0.25)])
def test_shell_edge_treatments_produce_real_geometry_and_reject_bad_sizes(tmp_path, kind, size):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={}).json()
        url = f"/api/v1/projects/{project['id']}"
        original_volume = project["geometry"]["exact"]["volume_mm3"]
        response = client.post(f"{url}/tools", json={
            "tool": "create_feature", "expected_version": 1, "arguments": {"feature": {
                "feature_id": "edge-treatment", "name": "壳体边缘处理", "type": kind,
                "parameters": {"target_feature_id": "shell", "size": size, "edge_set": "all"},
                "depends_on": ["shell"],
            }},
        })
        assert response.status_code == 200, response.text
        project = response.json()["project"]
        assert project["geometry"]["exact"]["volume_mm3"] < original_volume
        store = client.app.state.service.store
        path = store.artifact_dir(project["id"], 2) / "model.step"
        step_bytes = path.read_bytes()
        shape = cq.importers.importStep(str(path)).val()
        assert shape.isValid() and len(shape.Solids()) == 2

        response = client.post(f"{url}/tools", json={
            "tool": "create_feature", "expected_version": 2, "arguments": {"feature": {
                "feature_id": "invalid-edge-treatment", "name": "超限边缘处理", "type": kind,
                "parameters": {"target_feature_id": "shell", "size": 1000, "edge_set": "all"},
                "depends_on": ["shell"],
            }},
        })
        assert response.status_code == 422
        assert response.json()["detail"]["code"] == "geometry_failure"
        assert client.get(url).json()["current_version"] == 2
        assert path.read_bytes() == step_bytes


@pytest.mark.parametrize(("kind", "parameters"), [
    ("pattern", {"target_feature_id": "boss-1", "count": 2, "spacing": 30, "axis": "x"}),
    ("mirror", {"target_feature_id": "boss-1", "plane": "YZ", "offset": 40}),
])
def test_pattern_and_mirror_copy_real_features_into_the_body(tmp_path, kind, parameters):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={}).json()
        url = f"/api/v1/projects/{project['id']}"
        original_volume = project["geometry"]["exact"]["volume_mm3"]
        response = client.post(f"{url}/tools", json={
            "tool": "create_feature", "expected_version": 1, "arguments": {"feature": {
                "feature_id": "copy-feature", "name": "结构复制", "type": kind,
                "parameters": parameters, "depends_on": ["shell", "boss-1"],
            }},
        })
        assert response.status_code == 200, response.text
        project = response.json()["project"]
        assert project["current_version"] == 2
        assert project["geometry"]["exact"]["volume_mm3"] > original_volume
        store = client.app.state.service.store
        step = cq.importers.importStep(str(store.artifact_dir(project["id"], 2) / "model.step")).val()
        assert step.isValid() and len(step.Solids()) == 2
        if kind == "pattern":
            response = client.post(f"{url}/tools", json={
                "tool": "create_feature", "expected_version": 2, "arguments": {"feature": {
                    "feature_id": "detached-pattern", "name": "分离阵列", "type": "pattern",
                    "parameters": {"target_feature_id": "boss-1", "count": 2, "spacing": 10000, "axis": "x"},
                    "depends_on": ["shell", "boss-1"],
                }},
            })
            assert response.status_code == 422
            assert response.json()["detail"]["code"] == "geometry_failure"
            assert client.get(url).json()["current_version"] == 2
        else:
            response = client.post(f"{url}/tools", json={
                "tool": "create_feature", "expected_version": 2, "arguments": {"feature": {
                    "feature_id": "duplicate-mirror", "name": "重复镜像", "type": "mirror",
                    "parameters": {"target_feature_id": "shell", "plane": "YZ", "offset": 75},
                    "depends_on": ["shell"],
                }},
            })
            assert response.status_code == 422
            assert response.json()["detail"]["code"] == "geometry_failure"
            assert client.get(url).json()["current_version"] == 2


def test_sweep_uses_a_closed_profile_and_a_real_open_path(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={}).json()
        url = f"/api/v1/projects/{project['id']}"
        original_volume = project["geometry"]["exact"]["volume_mm3"]
        profile = {
            "sketch_id": "sweep-profile", "name": "圆截面", "plane": "XY", "origin": [30, 30, 1],
            "entities": [{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": 3}],
            "constraints": [{"kind": "fixed", "entity_ids": ["circle"]}],
        }
        path = {
            "sketch_id": "sweep-path", "name": "直线路径", "plane": "XZ", "origin": [30, 30, 1],
            "entities": [{"entity_id": "line", "type": "line", "start": [0, 0], "end": [0, 20]}],
            "constraints": [{"kind": "fixed", "entity_ids": ["line"]}],
        }
        assert add_sketch(client, url, 1, profile).status_code == 200
        assert add_sketch(client, url, 2, path).status_code == 200
        response = client.post(f"{url}/tools", json={
            "tool": "create_feature", "expected_version": 3, "arguments": {"feature": {
                "feature_id": "sweep", "name": "扫掠体", "type": "sweep",
                "parameters": {"profile_sketch_id": "sweep-profile", "path_sketch_id": "sweep-path"},
                "depends_on": ["shell"],
            }},
        })
        assert response.status_code == 200, response.text
        project = response.json()["project"]
        assert project["current_version"] == 4
        assert project["geometry"]["exact"]["volume_mm3"] > original_volume
        store = client.app.state.service.store
        shape = cq.importers.importStep(str(store.artifact_dir(project["id"], 4) / "model.step")).val()
        assert shape.isValid() and len(shape.Solids()) == 2

        open_profile = rectangle("open-sweep-profile")
        open_profile["entities"].pop()
        open_profile["constraints"].pop()
        open_profile["entities"][-1]["end"] = [0, 8]
        response = add_sketch(client, url, 4, open_profile)
        assert response.status_code == 200, response.text
        response = client.post(f"{url}/tools", json={
            "tool": "create_feature", "expected_version": 5, "arguments": {"feature": {
                "feature_id": "bad-sweep", "name": "开放截面扫掠", "type": "sweep",
                "parameters": {"profile_sketch_id": "open-sweep-profile", "path_sketch_id": "sweep-path"},
                "depends_on": ["shell"],
            }},
        })
        assert response.status_code == 422
        assert response.json()["detail"]["code"] == "geometry_failure"
        assert client.get(url).json()["current_version"] == 5


def test_loft_connects_versioned_closed_sections_and_rejects_degenerate_sections(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={}).json()
        url = f"/api/v1/projects/{project['id']}"
        original_volume = project["geometry"]["exact"]["volume_mm3"]
        first = rectangle("loft-a", plane="XY", origin=[30, 20, 1], width=10, height=8)
        second = rectangle("loft-b", plane="XY", origin=[30, 20, 20], width=10, height=8)
        assert add_sketch(client, url, 1, first).status_code == 200
        assert add_sketch(client, url, 2, second).status_code == 200
        response = client.post(f"{url}/tools", json={
            "tool": "create_feature", "expected_version": 3, "arguments": {"feature": {
                "feature_id": "loft", "name": "放样体", "type": "loft",
                "parameters": {"section_sketch_ids": ["loft-a", "loft-b"], "ruled": False},
                "depends_on": ["shell"],
            }},
        })
        assert response.status_code == 200, response.text
        project = response.json()["project"]
        assert project["current_version"] == 4
        assert project["geometry"]["exact"]["volume_mm3"] > original_volume
        store = client.app.state.service.store
        step_path = store.artifact_dir(project["id"], 4) / "model.step"
        step_bytes = step_path.read_bytes()
        shape = cq.importers.importStep(str(step_path)).val()
        assert shape.isValid() and len(shape.Solids()) == 2

        duplicate_plane = rectangle("loft-c", plane="XY", origin=[30, 20, 20], width=5, height=4)
        assert add_sketch(client, url, 4, duplicate_plane).status_code == 200
        response = client.post(f"{url}/tools", json={
            "tool": "create_feature", "expected_version": 5, "arguments": {"feature": {
                "feature_id": "bad-loft", "name": "退化放样", "type": "loft",
                "parameters": {"section_sketch_ids": ["loft-b", "loft-c"], "ruled": False},
                "depends_on": ["shell"],
            }},
        })
        assert response.status_code == 422
        assert response.json()["detail"]["code"] == "geometry_failure"
        assert client.get(url).json()["current_version"] == 5
        assert step_path.read_bytes() == step_bytes


def test_hollow_opens_an_extruded_solid_and_invalid_wall_thickness_rolls_back(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={}).json()
        url = f"/api/v1/projects/{project['id']}"
        profile = rectangle("hollow-profile", plane="XY", origin=[30, 30, 1], width=12, height=12)
        response = add_sketch(client, url, 1, profile)
        assert response.status_code == 200, response.text
        response = add_feature(client, url, 2, "block", "extrude", "hollow-profile", 12)
        assert response.status_code == 200, response.text
        before = response.json()["project"]
        before_volume = before["geometry"]["exact"]["volume_mm3"]

        response = client.post(f"{url}/tools", json={
            "tool": "create_feature", "expected_version": 3, "arguments": {"feature": {
                "feature_id": "hollow", "name": "薄壁体", "type": "hollow",
                "parameters": {"target_feature_id": "block", "thickness": 1},
                "depends_on": ["shell", "block"],
            }},
        })
        assert response.status_code == 200, response.text
        project = response.json()["project"]
        assert project["geometry"]["exact"]["volume_mm3"] < before_volume
        store = client.app.state.service.store
        step_path = store.artifact_dir(project["id"], 4) / "model.step"
        step_bytes = step_path.read_bytes()
        shape = cq.importers.importStep(str(step_path)).val()
        assert shape.isValid() and len(shape.Solids()) == 2

        response = client.post(f"{url}/tools", json={
            "tool": "create_feature", "expected_version": 4, "arguments": {"feature": {
                "feature_id": "bad-hollow", "name": "超厚薄壁体", "type": "hollow",
                "parameters": {"target_feature_id": "block", "thickness": 100},
                "depends_on": ["shell", "block"],
            }},
        })
        assert response.status_code == 422
        assert response.json()["detail"]["code"] == "geometry_failure"
        assert client.get(url).json()["current_version"] == 4
        assert step_path.read_bytes() == step_bytes
