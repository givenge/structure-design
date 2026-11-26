from sketch_fixtures import authored_arc
import math

import cadquery as cq
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.cad import build_geometry
from app.domain import Feature, Project
from app.main import create_app
from app.rules import run_checks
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
        project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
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
        project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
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


def test_point_touching_d_profiles_reject_empty_cut_without_advancing_revision(tmp_path):
    from app.sketch_solver import solve_sketch

    def point(degrees):
        angle = math.radians(degrees)
        return [3 * math.cos(angle), 3 * math.sin(angle)]

    entities = []
    for index, (start, end) in enumerate(((30, 90), (90, 150))):
        entities.extend([
            authored_arc({"entity_id": f"arc-{index}", "type": "arc", "start": point(start),
             "through": point((start + end) / 2), "end": point(end)}),
            {"entity_id": f"chord-{index}", "type": "line", "start": point(end), "end": point(start)},
        ])
    sketch = {"sketch_id": "point-touching-d-profiles", "name": "端点相接的双 D 轮廓",
              "plane": "XY", "origin": [30, 30, 40], "entities": entities,
              "constraints": [{"constraint_id": f"fixed-{item['entity_id']}", "kind": "fixed",
                               "entity_ids": [item["entity_id"]]} for item in entities]}
    report, wires = solve_sketch(sketch, return_wires=True)
    assert report["closed_wire_count"] == len(wires) == 2, report
    independent = [cq.Solid.makeCylinder(3, 5, cq.Vector(0, 0, -5)).intersect(
        cq.Solid.makeBox(20, 40, 5, cq.Vector(3 * math.cos(math.pi / 6), -20, -5)).rotate(
            (0, 0, 0), (0, 0, 1), angle)) for angle in (60, 120)]
    expected_volume = 5 * 9 / 2 * (math.pi / 3 - math.sin(math.pi / 3))
    for reference in independent:
        assert reference.isValid() and len(reference.Solids()) == 1
        assert reference.Volume() == pytest.approx(expected_volume, abs=1e-9)
    matches = set()
    for wire in wires:
        assert wire.isValid() and wire.IsClosed()
        cutter = cq.Solid.extrudeLinear(wire, [], cq.Vector(0, 0, -5))
        assert cutter.isValid() and len(cutter.Solids()) == 1
        assert cutter.Volume() == pytest.approx(expected_volume, abs=1e-9)
        matching = [index for index, reference in enumerate(independent)
                    if cutter.cut(reference).Volume() < 1e-6 and reference.cut(cutter).Volume() < 1e-6]
        assert len(matching) == 1
        matches.update(matching)
    assert matches == {0, 1}

    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
        url = f"/api/v1/projects/{project['id']}"
        created_sketch = add_sketch(client, url, project["current_version"], sketch)
        assert created_sketch.status_code == 200, created_sketch.text
        project = created_sketch.json()["project"]
        assert project["current_version"] == 2
        assert project["geometry"]["sketch_reports"][-1]["closed_wire_count"] == 2

        step_path = client.app.state.service.store.artifact_dir(project["id"], 2) / "model.step"
        step_before = step_path.read_bytes()
        volume_before = project["geometry"]["exact"]["volume_mm3"]
        response = add_feature(client, url, project["current_version"], "empty-touching-cut", "cut",
                               sketch["sketch_id"], 5, reverse=True)
        assert response.status_code == 422, response.text
        assert response.json()["detail"]["code"] == "geometry_failure"

        current = client.get(url).json()
        assert current["current_version"] == project["current_version"]
        assert any(item["sketch_id"] == sketch["sketch_id"] for item in current["sketches"])
        assert all(item["feature_id"] != "empty-touching-cut" for item in current["features"])
        assert current["geometry"]["exact"]["volume_mm3"] == volume_before
        assert step_path.read_bytes() == step_before


def test_multiwire_cut_accepts_non_xy_profiles(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
        url = f"/api/v1/projects/{project['id']}"
        sketch = {
            "sketch_id": "non-xy-profile", "name": "XZ 双轮廓", "plane": "XZ",
            "origin": [30, 40, 0], "entities": [
                {"entity_id": "first", "type": "circle", "center": [0, 0], "radius": 2},
                {"entity_id": "second", "type": "circle", "center": [8, 0], "radius": 2},
            ], "constraints": [],
        }
        response = add_sketch(client, url, 1, sketch)
        assert response.status_code == 200, response.text
        assert response.json()["project"]["geometry"]["sketch_reports"][-1]["closed_wire_count"] == 2
        volume_before = response.json()["project"]["geometry"]["exact"]["volume_mm3"]
        response = add_feature(client, url, 2, "unsupported-non-xy-cut", "cut",
                               "non-xy-profile", 42, reverse=True)
        assert response.status_code == 200, response.text
        updated = response.json()["project"]
        assert updated["current_version"] == updated["geometry"]["design_version"] == 3
        assert updated["geometry"]["exact"]["volume_mm3"] < volume_before
        step_path = client.app.state.service.store.artifact_dir(project["id"], 3) / "model.step"
        step_shape = cq.importers.importStep(str(step_path)).val()
        assert step_shape.isValid()
        assert len(step_shape.Solids()) == updated["geometry"]["exact"]["solid_count"]
        assert step_shape.Volume() == pytest.approx(updated["geometry"]["exact"]["volume_mm3"], rel=1e-7)


def test_sketch_feature_rejects_missing_sketch_and_unknown_parameters(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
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
        project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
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
        project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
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
        from app.drawing import _feature_detail_pages
        detail = next(item for item in _feature_detail_pages(project, result)
                      if item["feature_id"] == "revolve")
        assert detail["part_name"] == "下壳"
        assert [view["kind"] for view in detail["views"]] == ["step", "step"]
        assert detail["location"] == "所属零件的最终 STEP 局部视图与外形尺寸；不是特征中间状态，也不推断曲面尺寸。"
        drawing = client.get(f"{url}/export/pdf?version=3&tolerance_mm=0.2")
        assert drawing.status_code == 200, drawing.text
        (tmp_path / "revolve-ambiguous-detail.pdf").write_bytes(drawing.content)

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

        q = math.sin(math.pi / 12) / math.sqrt(2)
        tilted = client.post(f"{url}/tools", json={
            "tool": "update_part_instance_pose", "expected_version": 4,
            "arguments": {"instance_id": "shell", "pose": {
                "translation_mm": [200, -50, 80], "rotation_xyzw": [q, q, 0, math.cos(math.pi / 12)],
            }},
        })
        assert tilted.status_code == 200, tilted.text
        tilted_project = tilted.json()["project"]
        tilted_path = store.artifact_dir(project["id"], tilted_project["current_version"]) / "model.step"
        tilted_shape = cq.importers.importStep(str(tilted_path)).val()
        assert tilted_shape.isValid() and len(tilted_shape.Solids()) == 2
        tilted_detail = next(item for item in _feature_detail_pages(tilted_project, tilted_shape)
                             if item["feature_id"] == "revolve")
        assert tilted_detail["location"] == detail["location"]
        for original_view, tilted_view in zip(detail["views"], tilted_detail["views"]):
            assert (tilted_view["width"], tilted_view["height"]) == pytest.approx(
                (original_view["width"], original_view["height"]), abs=1e-4)
            for axis in (0, 1):
                original_points = [point[axis] for path in original_view["data"]["paths"] for point in path]
                tilted_points = [point[axis] for path in tilted_view["data"]["paths"] for point in path]
                assert (min(tilted_points), max(tilted_points)) == pytest.approx(
                    (min(original_points), max(original_points)), abs=1e-4)
        tilted_drawing = client.get(
            f"{url}/export/pdf?version={tilted_project['current_version']}&tolerance_mm=0.2")
        assert tilted_drawing.status_code == 200, tilted_drawing.text
        (tmp_path / "revolve-tilted-detail.pdf").write_bytes(tilted_drawing.content)


@pytest.mark.parametrize(("kind", "size"), [("fillet", 0.25), ("chamfer", 0.25)])
def test_shell_edge_treatments_produce_real_geometry_and_reject_bad_sizes(tmp_path, kind, size):
    import shutil
    import subprocess

    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
        url = f"/api/v1/projects/{project['id']}"
        original_volume = project["geometry"]["exact"]["volume_mm3"]
        store = client.app.state.service.store
        original_step = (store.artifact_dir(project["id"], 1) / "model.step").read_bytes()
        arguments = {"feature": {
            "feature_id": "edge-treatment", "name": "壳体边缘处理", "type": kind,
            "parameters": {"target_feature_id": "shell", "size": size, "edge_set": "all"},
            "depends_on": ["shell"],
        }}
        response = client.post(f"{url}/tools", json={
            "tool": "create_feature", "expected_version": 1, "arguments": arguments,
        })
        assert response.status_code == 422 and response.json()["detail"]["code"] == "geometry_failure", response.text
        assert client.get(url).json() == project
        assert (store.artifact_dir(project["id"], 1) / "model.step").read_bytes() == original_step
        arguments["before_feature_id"] = "boss-1"
        response = client.post(f"{url}/tools", json={
            "tool": "create_feature", "expected_version": 1, "arguments": arguments,
        })
        assert response.status_code == 200, response.text
        project = response.json()["project"]
        assert project["geometry"]["exact"]["volume_mm3"] < original_volume
        store = client.app.state.service.store
        path = store.artifact_dir(project["id"], 2) / "model.step"
        step_bytes = path.read_bytes()
        shape = cq.importers.importStep(str(path)).val()
        assert shape.isValid() and len(shape.Solids()) == 2

        annotation = {
            "annotation_id": "edge-treatment-size", "feature_id": "edge-treatment",
            "parameter": "size", "kind": "linear", "value": 0.1,
            "symbol": None, "datum_ids": [], "source_kind": "user_instruction",
            "source_reference": "全边处理尺寸",
        }
        response = client.post(f"{url}/drawing-annotations", json={
            "expected_version": 2, "annotation": annotation,
        })
        assert response.status_code == 200, response.text
        project = response.json()
        assert project["current_version"] == project["geometry"]["design_version"] == 3
        path = store.artifact_dir(project["id"], 3) / "model.step"
        step_bytes = path.read_bytes()
        shape = cq.importers.importStep(str(path)).val()
        assert shape.isValid() and len(shape.Solids()) == 2
        from app.drawing import _step_dimension_annotations
        projections, statuses = _step_dimension_annotations(project, shape)
        assert projections == []
        assert statuses == {"edge-treatment-size": "仅参数索引：当前没有该参数的 STEP 尺寸映射"}
        drawing = client.get(f"{url}/export/pdf?version=3&tolerance_mm=0.2")
        assert drawing.status_code == 200, drawing.text
        drawing_path = tmp_path / f"{kind}-edge-treatment-source-index.pdf"
        drawing_path.write_bytes(drawing.content)
        pdftotext = shutil.which("pdftotext")
        if pdftotext:
            extracted = subprocess.run([pdftotext, "-raw", str(drawing_path), "-"],
                                       check=True, capture_output=True, text=True).stdout
            compact = "".join(extracted.split())
            assert "edge-treatment.size" in compact
            assert "仅参数索引：当前没有该参数的STEP尺寸映射" in compact

        response = client.post(f"{url}/tools", json={
            "tool": "create_feature", "expected_version": 3, "arguments": {"feature": {
                "feature_id": "invalid-edge-treatment", "name": "超限边缘处理", "type": kind,
                "parameters": {"target_feature_id": "shell", "size": 1000, "edge_set": "all"},
                "depends_on": ["shell"],
            }},
        })
        assert response.status_code == 422
        assert response.json()["detail"]["code"] == "geometry_failure"
        assert client.get(url).json()["current_version"] == 3
        assert path.read_bytes() == step_bytes


@pytest.mark.parametrize(("kind", "parameters"), [
    ("pattern", {"target_feature_id": "boss-1", "count": 2, "spacing": 30, "axis": "x"}),
    ("mirror", {"target_feature_id": "boss-1", "plane": "YZ", "offset": 40}),
])
def test_pattern_and_mirror_copy_real_features_into_the_body(tmp_path, kind, parameters):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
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
        project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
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
        project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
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
        project = client.post("/api/v1/projects", json={"template_id": "enclosure"}).json()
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


def blank_block(client):
    project = client.post("/api/v1/projects", json={"template_id": "blank"}).json()
    url = f"/api/v1/projects/{project['id']}"
    response = client.post(f"{url}/tools", json={
        "tool": "apply_design_changes", "expected_version": 1,
        "arguments": {"idempotency_key": "blank-block-root", "changes": [
            {"tool": "create_sketch", "arguments": {"sketch": rectangle(
                "block-profile", plane="XY", origin=[0, 0, 0], width=20, height=20)}},
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": "block", "name": "测试块", "type": "extrude",
                "parameters": {"sketch_id": "block-profile", "length": 20, "reverse": False},
                "depends_on": [],
            }}},
        ]},
    })
    assert response.status_code == 200, response.text
    return response.json()["project"], url


@pytest.mark.parametrize(("second_origin", "expected_status", "expected_components"), [
    ([0, 8, 8], "connected", 1),
    ([0, 16, 16], "disconnected", 2),
])
def test_grouped_channel_cuts_report_exact_removed_volume_connectivity(
        tmp_path, second_origin, expected_status, expected_components):
    from app.domain import Project
    from app.rules import run_checks

    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_block(client)
        for index, (plane, origin) in enumerate((
                ("XY", [8, 8, 0]), ("YZ", second_origin)), start=1):
            sketch_id = f"channel-profile-{index}"
            added_sketch = add_sketch(client, url, project["current_version"],
                                      rectangle(sketch_id, plane=plane, origin=origin, width=4, height=4))
            assert added_sketch.status_code == 200, added_sketch.text
            project = added_sketch.json()["project"]
            response = client.post(f"{url}/tools", json={
                "tool": "create_feature", "expected_version": project["current_version"],
                "arguments": {"feature": {
                    "feature_id": f"channel-cut-{index}", "name": f"通道切除 {index}", "type": "cut",
                    "parameters": {"sketch_id": sketch_id, "length": 20, "reverse": False,
                                   "channel_group_id": "main-passage"},
                    "depends_on": ["block"],
                }},
            })
            assert response.status_code == 200, response.text
            project = response.json()["project"]

        check = project["geometry"]["channel_checks"][0]
        assert check["channel_group_id"] == "main-passage"
        assert check["status"] == expected_status
        assert check["connected_component_count"] == expected_components
        report = next(item for item in run_checks(Project.model_validate(project))
                      if item["rule_id"] == "geometry.channel_cut_connectivity")
        assert report["status"] == ("pass" if expected_status == "connected" else "fail")
        assert "入口/出口" in report["message"]


@pytest.mark.parametrize(("target_seat_diameter", "expected_dimension_status"), [(6, "pass"), (8, "fail")])
def test_channel_ports_dimensions_and_step_roundtrip_are_version_bound(
        tmp_path, target_seat_diameter, expected_dimension_status):
    from app.cad import _channel_port_openings

    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_block(client)
        for name, z, reverse, radius, depth, port_id in (
                ("inlet-bore", 0, False, 2, 10, ""),
                ("outlet-bore", 20, True, 2, 10, ""),
                ("inlet-seat", 0, False, 3, 3, "inlet"),
                ("outlet-seat", 20, True, 3, 3, "outlet")):
            sketch_id = f"{name}-profile"
            sketch = {"sketch_id": sketch_id, "name": name, "plane": "XY", "origin": [0, 0, z],
                      "entities": [{"entity_id": "circle", "type": "circle", "center": [10, 10], "radius": radius}],
                      "constraints": [{"kind": "fixed", "entity_ids": ["circle"]}]}
            response = add_sketch(client, url, project["current_version"], sketch)
            assert response.status_code == 200, response.text
            project = response.json()["project"]
            parameters = {"sketch_id": sketch_id, "length": depth, "reverse": reverse,
                          "channel_group_id": "main", "channel_port_id": port_id}
            if port_id:
                parameters.update({"channel_bore_diameter_target_mm": 4,
                                   "channel_seat_diameter_target_mm": target_seat_diameter,
                                   "channel_seat_length_target_mm": 3})
                if port_id == "inlet":
                    parameters["channel_expected_port_count"] = 2
            response = client.post(f"{url}/tools", json={"tool": "create_feature",
                "expected_version": project["current_version"], "arguments": {"feature": {
                    "feature_id": name, "name": name, "type": "hole", "parameters": parameters,
                    "depends_on": ["block"],
                }}})
            assert response.status_code == 200, response.text
            project = response.json()["project"]

        geometry = project["geometry"]
        channel = geometry["channel_checks"][0]
        assert channel["status"] == "connected" and channel["connected_component_count"] == 1
        assert channel["external_port_count"] == channel["expected_port_count"] == 2
        assert {item["port_id"] for item in channel["port_measurements"]} == {"inlet", "outlet"}
        for item in channel["port_measurements"]:
            assert item["status"] == expected_dimension_status
            assert item["bore_diameter_mm"] == pytest.approx(4)
            assert item["seat_diameter_mm"] == pytest.approx(6)
            assert item["seat_length_mm"] == pytest.approx(3)
            assert item["source_index"].startswith(item["source_feature_id"] + "/")
        checks = {item["rule_id"]: item for item in run_checks(Project.model_validate(project))
                  if item["rule_id"].startswith("geometry.channel_")}
        assert checks["geometry.channel_cut_connectivity"]["status"] == "pass"
        assert checks["geometry.channel_external_port_count"]["status"] == "pass"
        dimensions = [item for item in run_checks(Project.model_validate(project))
                      if item["rule_id"] == "geometry.channel_interface_dimensions"]
        assert len(dimensions) == 2 and all(item["status"] == expected_dimension_status for item in dimensions)
        stale = Project.model_validate(project)
        stale.current_version += 1
        stale_channel_checks = [item for item in run_checks(stale)
                                if item["rule_id"].startswith("geometry.channel_")]
        assert stale_channel_checks and all(item["status"] != "pass" for item in stale_channel_checks)

        step_path = client.app.state.service.store.artifact_dir(project["id"], project["current_version"]) / "model.step"
        step = cq.importers.importStep(str(step_path)).val()
        block = cq.Solid.makeBox(20, 20, 20)
        assert step.isValid() and len(step.Solids()) == 1
        step_channels = _channel_port_openings(block.cut(step).clean(), block, step)
        assert len(step_channels) == 2
        assert sorted(item["opening_diameter_mm"] for item in step_channels) == pytest.approx([6, 6])
        assert sorted(item["bore_diameter_mm"] for item in step_channels) == pytest.approx([4, 4])
        assert sorted(item["seat_length_mm"] for item in step_channels) == pytest.approx([3, 3])


@pytest.mark.parametrize("parameters", [
    {"channel_group_id": "main", "channel_port_id": "port"},
    {"channel_group_id": "main", "channel_port_id": "port", "channel_seat_diameter_target_mm": 6},
    {"channel_group_id": "main", "channel_port_id": "port", "channel_bore_diameter_target_mm": 6,
     "channel_seat_diameter_target_mm": 6, "channel_seat_length_target_mm": 3},
    {"channel_port_id": "port", "channel_bore_diameter_target_mm": 4},
])
def test_channel_port_target_rejects_incomplete_or_invalid_targets(parameters):
    with pytest.raises(ValidationError):
        Feature.model_validate({"feature_id": "bad-channel", "name": "bad", "type": "hole",
            "parameters": {"sketch_id": "profile", "length": 10, "reverse": False, **parameters},
            "depends_on": ["block"]})


def test_internal_blind_channel_is_not_reported_as_an_external_port(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_block(client)
        sketch_id = "internal-blind-profile"
        sketch = {"sketch_id": sketch_id, "name": "内部盲孔", "plane": "XY", "origin": [0, 0, 5],
                  "entities": [{"entity_id": "circle", "type": "circle", "center": [10, 10], "radius": 2}],
                  "constraints": [{"kind": "fixed", "entity_ids": ["circle"]}]}
        response = add_sketch(client, url, project["current_version"], sketch)
        assert response.status_code == 200, response.text
        project = response.json()["project"]
        response = client.post(f"{url}/tools", json={"tool": "create_feature",
            "expected_version": project["current_version"], "arguments": {"feature": {
                "feature_id": "internal-blind", "name": "内部盲孔", "type": "hole",
                "parameters": {"sketch_id": sketch_id, "length": 10, "reverse": False,
                               "channel_group_id": "blind", "channel_port_id": "blind-port",
                               "channel_expected_port_count": 1, "channel_bore_diameter_target_mm": 4},
                "depends_on": ["block"],
            }}})
        assert response.status_code == 200, response.text
        project = response.json()["project"]
        channel = project["geometry"]["channel_checks"][0]
        assert channel["status"] == "connected" and channel["external_port_count"] == 0
        assert channel["port_measurements"][0]["status"] == "not_checked"
        checks = {item["rule_id"]: item for item in run_checks(Project.model_validate(project))}
        assert checks["geometry.channel_external_port_count"]["status"] == "fail"
        assert checks["geometry.channel_interface_dimensions"]["status"] == "not_checked"


def test_channel_port_target_is_not_guessed_for_a_two_ended_cutter(tmp_path):
    from app.cad import _channel_port_openings

    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_block(client)
        sketch_id = "through-port-profile"
        sketch = {"sketch_id": sketch_id, "name": "双端贯通孔", "plane": "XY", "origin": [0, 0, 20],
                  "entities": [{"entity_id": "circle", "type": "circle", "center": [10, 10], "radius": 2}],
                  "constraints": [{"kind": "fixed", "entity_ids": ["circle"]}]}
        response = add_sketch(client, url, project["current_version"], sketch)
        assert response.status_code == 200, response.text
        project = response.json()["project"]
        response = client.post(f"{url}/tools", json={"tool": "create_feature",
            "expected_version": project["current_version"], "arguments": {"feature": {
                "feature_id": "two-ended-port", "name": "双端贯通孔", "type": "hole",
                "parameters": {"sketch_id": sketch_id, "length": 20, "reverse": True,
                               "channel_group_id": "through", "channel_port_id": "ambiguous",
                               "channel_expected_port_count": 2, "channel_bore_diameter_target_mm": 4},
                "depends_on": ["block"],
            }}})
        assert response.status_code == 200, response.text
        project = response.json()["project"]
        channel = project["geometry"]["channel_checks"][0]
        assert channel["external_port_count"] == 2
        assert channel["port_measurements"][0]["status"] == "not_checked"
        check = next(item for item in run_checks(Project.model_validate(project))
                     if item["rule_id"] == "geometry.channel_interface_dimensions")
        assert check["status"] == "not_checked"
        assert "two-ended-port/through-port-profile" in check["message"]

    block = cq.Solid.makeBox(20, 20, 20)
    cutter = cq.Solid.makeCylinder(2, 20, cq.Vector(10, 10, 0), cq.Vector(0, 0, 1))
    removed = block.intersect(cutter)
    covered = block.cut(cutter).fuse(cq.Solid.makeBox(20, 20, 2, cq.Vector(0, 0, 20))).clean()
    assert covered.isValid()
    openings = _channel_port_openings(removed, block, covered)
    assert len(openings) == 1
    assert openings[0]["outward_normal"] == pytest.approx([0, 0, -1])


def test_mirrored_channel_feature_is_not_reported_as_fully_checked(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_block(client)
        sketch_id = "mirror-channel-profile"
        sketch = {"sketch_id": sketch_id, "name": "镜像通道", "plane": "XY", "origin": [0, 0, 20],
                  "entities": [{"entity_id": "circle", "type": "circle", "center": [4, 10], "radius": 1}],
                  "constraints": [{"kind": "fixed", "entity_ids": ["circle"]}]}
        response = add_sketch(client, url, project["current_version"], sketch)
        assert response.status_code == 200, response.text
        project = response.json()["project"]
        response = client.post(f"{url}/tools", json={"tool": "create_feature",
            "expected_version": project["current_version"], "arguments": {"feature": {
                "feature_id": "mirror-channel", "name": "镜像通道", "type": "hole",
                "parameters": {"sketch_id": sketch_id, "length": 20, "reverse": True,
                               "channel_group_id": "main"},
                "depends_on": ["block"],
            }}})
        assert response.status_code == 200, response.text
        project = response.json()["project"]
        response = client.post(f"{url}/tools", json={"tool": "create_feature",
            "expected_version": project["current_version"], "arguments": {"feature": {
                "feature_id": "mirror-channel-copy", "name": "镜像通道副本", "type": "mirror",
                "parameters": {"target_feature_id": "mirror-channel", "plane": "YZ", "offset": 10},
                "depends_on": ["block", "mirror-channel"],
            }}})
        assert response.status_code == 200, response.text
        project = response.json()["project"]
        check = next(item for item in run_checks(Project.model_validate(project))
                     if item["rule_id"] == "geometry.channel_cut_connectivity")
        assert check["status"] == "not_checked"
        assert "阵列/镜像" in check["message"]


def add_datum(client, project, url, datum_id, kind, position, rotation=None):
    response = client.post(f"{url}/tools", json={
        "tool": "create_datum", "expected_version": project["current_version"],
        "arguments": {"definition_id": "block", "datum": {
            "datum_id": datum_id, "name": datum_id, "kind": kind,
            "pose": {"translation_mm": position, "rotation_xyzw": rotation or [0, 0, 0, 1]},
        }},
    })
    assert response.status_code == 200, response.text
    return response.json()["project"]


def block_face(project, axis="z"):
    part = next(item for item in project["geometry"]["parts"] if item["part_id"] == "block")
    faces = [reference for reference in part["topology_refs"]
             if reference["kind"] == "face" and reference["geometry_type"] == "PLANE"
             and reference["selectable"]]
    if axis == "z":
        reference = max((item for item in faces if item["normal"] == [0, 0, 1]),
                        key=lambda item: item["point_mm"][2])
    else:
        reference = max((item for item in faces if abs(item["normal"][0]) > 0.9),
                        key=lambda item: item["area_mm2"])
    return part, reference


def face_target(project, part, reference):
    return {
        "face_reference_id": reference["reference_id"],
        "face_fingerprint": reference["fingerprint"],
        "face_part_id": part["part_id"],
        "face_topology_design_version": project["current_version"],
    }


@pytest.mark.parametrize("direction", ["inward", "outward"])
def test_selected_opening_face_hollows_in_both_directions_and_preserves_step_on_failure(tmp_path, direction):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_block(client)
        part, face = block_face(project)
        original_volume = project["geometry"]["exact"]["volume_mm3"]
        parameters = {"target_feature_id": "block", "thickness": 1000, "direction": direction,
                      **face_target(project, part, face)}
        if direction == "inward":
            rejected = client.post(f"{url}/tools", json={"tool": "create_feature",
                "expected_version": project["current_version"], "arguments": {"feature": {
                    "feature_id": "bad-hollow", "name": "无效抽壳", "type": "hollow",
                    "parameters": parameters, "depends_on": ["block"],
                }}})
            assert rejected.status_code == 422 and rejected.json()["detail"]["code"] == "geometry_failure"
            assert client.get(url).json()["current_version"] == project["current_version"]

        parameters["thickness"] = 1
        changed = client.post(f"{url}/tools", json={"tool": "create_feature",
            "expected_version": project["current_version"], "arguments": {"feature": {
                "feature_id": "hollow", "name": "选面抽壳", "type": "hollow",
                "parameters": parameters, "depends_on": ["block"],
            }}})
        assert changed.status_code == 200, changed.text
        project = changed.json()["project"]
        volume = project["geometry"]["exact"]["volume_mm3"]
        if direction == "inward":
            assert volume < original_volume
        else:
            assert volume != pytest.approx(original_volume)
        step_path = client.app.state.service.store.artifact_dir(project["id"], project["current_version"]) / "model.step"
        step_bytes = step_path.read_bytes()
        step = cq.importers.importStep(str(step_path)).val()
        assert step.isValid() and len(step.Solids()) == 1
        assert step.Volume() == pytest.approx(volume, rel=1e-7)
        if direction == "outward":
            bounds = step.BoundingBox()
            assert bounds.xmin < -0.9 and bounds.zmin < -0.9

        stale = client.post(f"{url}/tools", json={"tool": "create_feature",
            "expected_version": project["current_version"], "arguments": {"feature": {
                "feature_id": "stale-hollow", "name": "过期选面", "type": "hollow",
                "parameters": {**parameters, "face_topology_design_version": 2}, "depends_on": ["block"],
            }}})
        assert stale.status_code == 409
        assert stale.json()["detail"]["code"] == "stale_face_reference"
        assert client.get(url).json()["current_version"] == project["current_version"]
        assert step_path.read_bytes() == step_bytes


@pytest.mark.parametrize(("kind", "size"), [("fillet", 0.5), ("chamfer", 0.5)])
def test_face_edge_treatment_uses_the_selected_face_boundary_and_reads_back_step(tmp_path, kind, size):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_block(client)
        part, face = block_face(project)
        parameters = {"target_feature_id": "block", "size": size, "edge_set": "face",
                      **face_target(project, part, face)}
        changed = client.post(f"{url}/tools", json={"tool": "create_feature",
            "expected_version": project["current_version"], "arguments": {"feature": {
                "feature_id": "treatment", "name": "选面边缘处理", "type": kind,
                "parameters": parameters, "depends_on": ["block"],
            }}})
        assert changed.status_code == 200, changed.text
        project = changed.json()["project"]
        assert project["geometry"]["exact"]["valid"]
        step = cq.importers.importStep(str(client.app.state.service.store.artifact_dir(
            project["id"], project["current_version"]) / "model.step")).val()
        assert step.isValid() and len(step.Solids()) == 1
        assert step.Volume() == pytest.approx(project["geometry"]["exact"]["volume_mm3"], rel=1e-7)


def test_selected_face_draft_uses_local_axis_and_neutral_plane_datums(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_block(client)
        project = add_datum(client, project, url, "pull-axis", "axis", [0, 0, 0])
        project = add_datum(client, project, url, "parallel-neutral", "plane", [0, 0, 0],
                            [0, math.sqrt(0.5), 0, math.sqrt(0.5)])
        project = add_datum(client, project, url, "neutral-plane", "plane", [0, 0, 0])
        part, face = block_face(project, axis="x")
        original_volume = project["geometry"]["exact"]["volume_mm3"]
        bad = client.post(f"{url}/tools", json={"tool": "create_feature",
            "expected_version": project["current_version"], "arguments": {"feature": {
                "feature_id": "bad-draft", "name": "平行中性面", "type": "draft",
                "parameters": {"target_feature_id": "block", "angle_degrees": 2,
                    "axis_datum_id": "pull-axis", "neutral_plane_datum_id": "parallel-neutral",
                    **face_target(project, part, face)},
                "depends_on": ["block"],
            }}})
        assert bad.status_code == 422 and bad.json()["detail"]["code"] == "geometry_failure"
        assert client.get(url).json()["current_version"] == project["current_version"]
        changed = client.post(f"{url}/tools", json={"tool": "create_feature",
            "expected_version": project["current_version"], "arguments": {"feature": {
                "feature_id": "draft", "name": "侧壁拔模", "type": "draft",
                "parameters": {"target_feature_id": "block", "angle_degrees": 2,
                    "axis_datum_id": "pull-axis", "neutral_plane_datum_id": "neutral-plane",
                    **face_target(project, part, face)},
                "depends_on": ["block"],
            }}})
        assert changed.status_code == 200, changed.text
        project = changed.json()["project"]
        assert project["geometry"]["exact"]["valid"]
        assert project["geometry"]["exact"]["volume_mm3"] != pytest.approx(original_volume)
        step = cq.importers.importStep(str(client.app.state.service.store.artifact_dir(
            project["id"], project["current_version"]) / "model.step")).val()
        assert step.isValid() and len(step.Solids()) == 1


def test_current_face_target_must_be_selectable_and_unique(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, _ = blank_block(client)
        part, face = block_face(project)
        candidate = Project.model_validate(project).model_copy(deep=True)
        candidate_part = next(item for item in candidate.geometry["parts"] if item["part_id"] == part["part_id"])
        next(item for item in candidate_part["topology_refs"] if item["reference_id"] == face["reference_id"])["selectable"] = False
        candidate.features.append(Feature.model_validate({
            "feature_id": "ambiguous-face", "name": "歧义面抽壳", "type": "hollow",
            "parameters": {"target_feature_id": "block", "thickness": 1, **face_target(project, part, face)},
            "depends_on": ["block"],
        }))
        with pytest.raises(ValidationError, match="unique B-rep target"):
            Project.model_validate(candidate.model_dump())


@pytest.mark.parametrize("kind", ["revolve", "sweep", "loft"])
def test_revolve_sweep_and_loft_can_cut_a_target_body_and_step_roundtrips(tmp_path, kind):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_block(client)
        original_volume = project["geometry"]["exact"]["volume_mm3"]
        if kind == "revolve":
            sketches = [rectangle("profile", plane="XZ", origin=[2, 0, 5], width=2, height=10)]
            parameters = {"sketch_id": "profile", "angle_degrees": 360, "axis": "y",
                          "axis_position": -2, "operation": "cut", "target_feature_id": "block"}
        elif kind == "sweep":
            sketches = [
                {"sketch_id": "profile", "name": "圆截面", "plane": "XY", "origin": [5, 5, 5],
                 "entities": [{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": 2}],
                 "constraints": [{"kind": "fixed", "entity_ids": ["circle"]}]},
                {"sketch_id": "path", "name": "轴向路径", "plane": "XZ", "origin": [5, 5, 5],
                 "entities": [{"entity_id": "line", "type": "line", "start": [0, 0], "end": [0, 10]}],
                 "constraints": [{"kind": "fixed", "entity_ids": ["line"]}]},
            ]
            parameters = {"profile_sketch_id": "profile", "path_sketch_id": "path",
                          "operation": "cut", "target_feature_id": "block"}
        else:
            sketches = [rectangle("section-a", plane="XY", origin=[8, 8, 5], width=4, height=4),
                        rectangle("section-b", plane="XY", origin=[8, 8, 15], width=4, height=4)]
            parameters = {"section_sketch_ids": ["section-a", "section-b"], "ruled": False,
                          "operation": "cut", "target_feature_id": "block"}
        changes = [{"tool": "create_sketch", "arguments": {"sketch": sketch}} for sketch in sketches]
        changes.append({"tool": "create_feature", "arguments": {"feature": {
            "feature_id": "cut-profile", "name": "通用轮廓切除", "type": kind,
            "parameters": parameters, "depends_on": ["block"],
        }}})
        response = client.post(f"{url}/tools", json={"tool": "apply_design_changes",
            "expected_version": project["current_version"],
            "arguments": {"idempotency_key": f"cut-{kind}", "changes": changes}})
        assert response.status_code == 200, response.text
        project = response.json()["project"]
        assert project["geometry"]["exact"]["valid"]
        assert project["geometry"]["exact"]["volume_mm3"] < original_volume - 1
        step_path = client.app.state.service.store.artifact_dir(project["id"], project["current_version"]) / "model.step"
        step_bytes = step_path.read_bytes()
        step = cq.importers.importStep(str(step_path)).val()
        assert step.isValid() and len(step.Solids()) == 1
        assert step.Volume() == pytest.approx(project["geometry"]["exact"]["volume_mm3"], rel=1e-7)

        if kind == "revolve":
            outside = rectangle("outside-profile", plane="XZ", origin=[500, 0, 5], width=2, height=10)
            rejected = client.post(f"{url}/tools", json={"tool": "apply_design_changes",
                "expected_version": project["current_version"], "arguments": {"idempotency_key": "outside-cut",
                    "changes": [{"tool": "create_sketch", "arguments": {"sketch": outside}},
                        {"tool": "create_feature", "arguments": {"feature": {
                            "feature_id": "outside-cut", "name": "无交集旋转切除", "type": "revolve",
                            "parameters": {**parameters, "sketch_id": "outside-profile"},
                            "depends_on": ["block"],
                        }}}]}})
            assert rejected.status_code == 422
            assert rejected.json()["detail"]["code"] == "geometry_failure"
            assert client.get(url).json()["current_version"] == project["current_version"]
            assert step_path.read_bytes() == step_bytes


@pytest.mark.parametrize("mode", ["rectangular", "circular"])
def test_datum_rectangular_and_circular_patterns_copy_real_additive_features(tmp_path, mode):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_block(client)
        datum_id, kind, position = (("pattern-plane", "plane", [0, 0, 20]) if mode == "rectangular"
                                    else ("pattern-axis", "axis", [10, 10, 20]))
        rotation = [0, 0, math.sin(math.pi / 4), math.cos(math.pi / 4)] if mode == "rectangular" else None
        project = add_datum(client, project, url, datum_id, kind, position, rotation)
        center = [10, 10] if mode == "rectangular" else [2, 2]
        sketch = {"sketch_id": "seed-profile", "name": "凸台截面", "plane": "XY", "origin": [0, 0, 20],
            "entities": [{"entity_id": "circle", "type": "circle", "center": center, "radius": 1}],
            "constraints": [{"kind": "fixed", "entity_ids": ["circle"]}]}
        seeded = client.post(f"{url}/tools", json={"tool": "apply_design_changes",
            "expected_version": project["current_version"], "arguments": {"idempotency_key": f"seed-{mode}",
                "changes": [{"tool": "create_sketch", "arguments": {"sketch": sketch}},
                    {"tool": "create_feature", "arguments": {"feature": {
                        "feature_id": "seed", "name": "陣列种子", "type": "extrude",
                        "parameters": {"sketch_id": "seed-profile", "length": 2, "reverse": False},
                        "depends_on": ["block"],
                    }}}]}})
        assert seeded.status_code == 200, seeded.text
        project = seeded.json()["project"]
        original_volume = project["geometry"]["exact"]["volume_mm3"]
        parameters = {"target_feature_id": "seed", "count": 2 if mode == "rectangular" else 4,
            "spacing": 5, "axis": "x", "mode": mode, "row_count": 2, "row_spacing": 5,
            "datum_id": datum_id, "angle_degrees": 360}
        changed = client.post(f"{url}/tools", json={"tool": "create_feature",
            "expected_version": project["current_version"], "arguments": {"feature": {
                "feature_id": "pattern", "name": "基准阵列", "type": "pattern", "parameters": parameters,
                "depends_on": ["block", "seed"],
            }}})
        assert changed.status_code == 200, changed.text
        project = changed.json()["project"]
        assert project["geometry"]["exact"]["volume_mm3"] > original_volume
        step = cq.importers.importStep(str(client.app.state.service.store.artifact_dir(
            project["id"], project["current_version"]) / "model.step")).val()
        assert step.isValid() and len(step.Solids()) == 1
        invalid_mode = "circular" if mode == "rectangular" else "rectangular"
        wrong_datum = client.post(f"{url}/tools", json={"tool": "create_feature",
            "expected_version": project["current_version"], "arguments": {"feature": {
                "feature_id": "wrong-datum-pattern", "name": "基准类型不匹配", "type": "pattern",
                "parameters": {**parameters, "mode": invalid_mode},
                "depends_on": ["block", "seed"],
            }}})
        assert wrong_datum.status_code == 422
        assert client.get(url).json()["current_version"] == project["current_version"]


def test_circular_datum_pattern_repeats_cutting_features(tmp_path):
    with TestClient(create_app(tmp_path, build=build_geometry)) as client:
        login(client)
        project, url = blank_block(client)
        project = add_datum(client, project, url, "hole-axis", "axis", [10, 10, 20])
        sketch = {"sketch_id": "hole-profile", "name": "孔截面", "plane": "XY", "origin": [0, 0, 20],
            "entities": [{"entity_id": "circle", "type": "circle", "center": [4, 10], "radius": 1}],
            "constraints": [{"kind": "fixed", "entity_ids": ["circle"]}]}
        seeded = client.post(f"{url}/tools", json={"tool": "apply_design_changes",
            "expected_version": project["current_version"], "arguments": {"idempotency_key": "hole-pattern-seed",
                "changes": [{"tool": "create_sketch", "arguments": {"sketch": sketch}},
                    {"tool": "create_feature", "arguments": {"feature": {
                        "feature_id": "hole", "name": "种子孔", "type": "hole",
                        "parameters": {"sketch_id": "hole-profile", "length": 20, "reverse": True,
                                       "channel_group_id": "patterned-passage"},
                        "depends_on": ["block"],
                    }}}]}})
        assert seeded.status_code == 200, seeded.text
        project = seeded.json()["project"]
        original_volume = project["geometry"]["exact"]["volume_mm3"]
        changed = client.post(f"{url}/tools", json={"tool": "create_feature",
            "expected_version": project["current_version"], "arguments": {"feature": {
                "feature_id": "hole-pattern", "name": "圆周孔阵列", "type": "pattern",
                "parameters": {"target_feature_id": "hole", "count": 4, "spacing": 5, "axis": "x",
                    "mode": "circular", "row_count": 1, "row_spacing": 5,
                    "datum_id": "hole-axis", "angle_degrees": 360},
                "depends_on": ["block", "hole"],
            }}})
        assert changed.status_code == 200, changed.text
        project = changed.json()["project"]
        assert project["geometry"]["exact"]["volume_mm3"] < original_volume - 10
        check = next(item for item in run_checks(Project.model_validate(project))
                     if item["rule_id"] == "geometry.channel_cut_connectivity")
        assert check["status"] == "not_checked"
        assert "阵列/镜像" in check["message"]
        step = cq.importers.importStep(str(client.app.state.service.store.artifact_dir(
            project["id"], project["current_version"]) / "model.step")).val()
        assert step.isValid() and len(step.Solids()) == 1
