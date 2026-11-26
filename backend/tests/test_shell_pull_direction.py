import hashlib
import json
import math

import cadquery as cq
import pytest
from fastapi.testclient import TestClient
from OCP.BRepAlgoAPI import BRepAlgoAPI_Section
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepClass3d import BRepClass3d_SolidClassifier
from OCP.IFSelect import IFSelect_RetDone
from OCP.STEPControl import STEPControl_Reader
from OCP.TopAbs import TopAbs_IN, TopAbs_OUT
from OCP.gp import gp_Dir, gp_Pln, gp_Pnt

from app import cad, drawing, topology
from app.main import create_app
from auth_helpers import login


@pytest.mark.parametrize("angle", [0, 1])
def test_downloaded_shell_step_widens_to_opening_with_constant_horizontal_wall(tmp_path, angle):
    with TestClient(create_app(tmp_path / "data")) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "blank"}).json()
        url = f"/api/v1/projects/{project['id']}"
        response = client.post(url + "/tools", json={
            "tool": "apply_design_changes", "expected_version": project["current_version"],
            "arguments": {"idempotency_key": "positive-pull-shell", "changes": [
                {"tool": "update_design_spec", "arguments": {"patch": {
                    "process": "injection_molding", "max_dimensions": {"length": 60, "width": 40, "height": 20},
                }}},
                {"tool": "create_feature", "arguments": {"feature": {
                    "feature_id": "shell", "name": "直抽托盘", "type": "shell", "depends_on": [],
                    "parameters": {"length": 60, "width": 40, "height": 20, "wall_thickness": 2,
                                   "floor_thickness": 2, "corner_radius": 4, "draft_angle": angle},
                }}},
            ]},
        })
        assert response.status_code == 200, response.text
        project = response.json()["project"]
        version = project["current_version"]
        downloaded = client.get(url + f"/export/step?version={version}")
        assert downloaded.status_code == 200
        path = tmp_path / "downloaded-shell.step"
        path.write_bytes(downloaded.content)
        reader = STEPControl_Reader()
        assert reader.ReadFile(str(path)) == IFSelect_RetDone
        assert reader.TransferRoots() > 0
        shape = cq.Shape.cast(reader.OneShape())
        assert BRepCheck_Analyzer(shape.wrapped).IsValid() and len(shape.Solids()) == 1
        solid = shape.Solids()[0]
        box = solid.BoundingBox()
        assert [box.xmin, box.ymin, box.zmin, box.xmax, box.ymax, box.zmax] == pytest.approx([0, 0, 0, 60, 40, 20], abs=1e-6)

        section = BRepAlgoAPI_Section(solid.wrapped, gp_Pln(gp_Pnt(30, 0, 0), gp_Dir(1, 0, 0)), False)
        section.Build()
        assert section.IsDone()
        edges = cq.Shape.cast(section.Shape()).Edges()
        slope = math.tan(math.radians(angle))
        sections = []
        for z in (3, 10, 19):
            crossing = []
            for edge in edges:
                if edge.geomType() != "LINE":
                    continue
                a, b = edge.startPoint(), edge.endPoint()
                if min(a.z, b.z) < z < max(a.z, b.z):
                    crossing.append(a.y + (b.y - a.y) * (z - a.z) / (b.z - a.z))
            actual = sorted(crossing)
            inset = (20 - z) * slope
            assert actual == pytest.approx([inset, 2 + inset, 38 - inset, 40 - inset], abs=1e-6)
            assert [actual[1] - actual[0], actual[3] - actual[2]] == pytest.approx([2, 2], abs=1e-6)
            sections.append({"z_mm": z, "wall_intersections_y_mm": actual})

        def integral(length, width, radius, start, end):
            def area(z):
                inset = (20 - z) * slope
                return (length - 2 * inset) * (width - 2 * inset) - (4 - math.pi) * (radius - inset) ** 2
            return (end - start) * (area(start) + 4 * area((start + end) / 2) + area(end)) / 6

        expected_volume = integral(60, 40, 4, 0, 20) - integral(56, 36, 2, 2, 20)
        assert solid.Volume() == pytest.approx(expected_volume, abs=1e-4)
        assert solid.Volume() == pytest.approx(project["geometry"]["exact"]["volume_mm3"], abs=1e-4)
        probes = [((30, 2.31, 3), TopAbs_OUT), ((30, 2.31, 19), TopAbs_OUT),
                  ((30, 2.31, 21), TopAbs_OUT), ((30, 1, 10), TopAbs_IN),
                  ((30, 20, 1), TopAbs_IN), ((30, -1, 10), TopAbs_OUT)]
        for point, expected in probes:
            assert BRepClass3d_SolidClassifier(solid.wrapped, gp_Pnt(*point), 1e-7).State() == expected
        assert project["geometry"]["design_version"] == version
        (tmp_path / "downloaded-step-receipt.json").write_text(json.dumps({
            "design_version": version, "draft_angle_degrees": angle,
            "step_sha256": hashlib.sha256(downloaded.content).hexdigest(), "step_size": len(downloaded.content),
            "volume_mm3": solid.Volume(), "analytic_volume_mm3": expected_volume, "sections": sections,
            "point_classifications": [{"point_mm": point, "inside": expected == TopAbs_IN} for point, expected in probes],
        }, indent=2))


@pytest.mark.parametrize("radius", [.1, 2.1])
def test_consumed_shell_corner_failure_preserves_last_valid_version_and_files(tmp_path, radius):
    with TestClient(create_app(tmp_path / "data")) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "blank"}).json()
        url = f"/api/v1/projects/{project['id']}"
        response = client.post(url + "/tools", json={
            "tool": "create_feature", "expected_version": project["current_version"],
            "arguments": {"feature": {
                "feature_id": "shell", "name": "直抽托盘", "type": "shell", "depends_on": [],
                "parameters": {"length": 40, "width": 30, "height": 12, "wall_thickness": 2,
                               "floor_thickness": 2, "corner_radius": 3, "draft_angle": 2},
            }},
        })
        assert response.status_code == 200, response.text
        project = response.json()["project"]
        version = project["current_version"]
        previous_step = client.get(url + f"/export/step?version={version}")
        assert previous_step.status_code == 200
        store = client.app.state.service.store
        snapshot = store.load_raw(project["id"])
        versions = store.versions(project["id"])
        files = {str(path): hashlib.sha256(path.read_bytes()).hexdigest()
                 for path in store.artifacts.rglob("*") if path.is_file()}
        response = client.post(url + "/tools", json={
            "tool": "update_feature_parameters", "expected_version": version,
            "arguments": {"feature_id": "shell", "parameters": {"corner_radius": radius}},
        })
        assert response.status_code == 422, response.text
        detail = response.json()["detail"]
        assert detail["code"] == "geometry_failure"
        assert "draft_angle_consumes_corner_radius" in json.dumps(detail)
        assert store.load_raw(project["id"]) == snapshot
        assert store.versions(project["id"]) == versions
        assert {str(path): hashlib.sha256(path.read_bytes()).hexdigest()
                for path in store.artifacts.rglob("*") if path.is_file()} == files
        current = client.get(url).json()
        assert current["current_version"] == version
        assert current["geometry"]["design_version"] == version
        assert client.get(url + f"/export/step?version={version}").content == previous_step.content
        (tmp_path / "corner-rejection-receipt.json").write_text(json.dumps({
            "rejected_radius_mm": radius, "draft_angle_degrees": 2, "last_valid_version": version,
            "failure": detail, "previous_step_sha256": hashlib.sha256(previous_step.content).hexdigest(),
            "versions_preserved": True, "all_artifacts_preserved": True,
        }, indent=2))


@pytest.mark.parametrize("angle", [cad.EPS / 2, cad.EPS])
@pytest.mark.parametrize("side", ["front", "back"])
def test_subthreshold_shell_consumers_match_zero_draft_geometry_and_drawing(tmp_path, angle, side):
    shell_feature = {"feature_id": "shell", "type": "shell", "name": "高壳体", "parameters": {}}
    lid_feature = {"feature_id": "lid", "type": "lid"}
    opening_feature = {"feature_id": "opening", "type": "opening"}
    lp = {"thickness": 100, "gap": .2, "hole_clearance": .4, "seal_groove_width": 0,
          "seal_groove_depth": 0, "seal_groove_inset": 10}
    opening = {"side": side, "x": 20, "z": 3, "width": 5, "height": 5}
    locator = {"side": side, "position": 20, "pin_diameter": 1, "pin_length": 3.5, "clearance": .2}
    locator_feature = {"feature_id": "locator", "type": "locator", "parameters": locator}
    boss = {"feature_id": "boss", "type": "boss", "parameters": {
        "x": 15, "y": 15, "height": 10, "outer_diameter": 6, "hole_diameter": 2.5,
        "screw_shank_diameter": 2.5,
    }}
    snap_parameters = {"side": side, "position": 30, "beam_width": 6, "beam_thickness": .8,
                       "beam_length": 8, "hook_depth": 1, "hook_height": 1.5,
                       "hook_overhang": .5, "clearance": .3}
    cases = []
    for draft in (angle, 0):
        shell = {"length": 60, "width": 40, "height": 1000, "wall_thickness": 2,
                 "floor_thickness": 2, "corner_radius": 4, "draft_angle": draft}
        body = cad._make_feature(shell_feature, shell, shell, {}, [], [], [])
        cutter = cad._make_feature(opening_feature, opening, shell, {}, [], [], [])
        opened = topology.boolean(body, cutter, "cut", "opening")
        clip, window = cad._snap_fit_geometry(snap_parameters, shell, lp, "snap", "snap-origin")
        pin = cad._locator_pin(locator, shell, lp, "locator", "locator-origin")
        lid = cad._make_feature(lid_feature, lp, shell, {}, [boss], [locator_feature], [
            {"feature_id": "snap", "source_origin": "snap-origin", "clip": clip},
        ])
        cases.append({"shell": body, "cutter": cutter, "opened_shell": opened,
                      "clip": clip, "window": window, "pin": pin, "lid": lid})
        assert drawing._opening_dimension_side_faces(opened, opening, shell) is not None
        assert drawing._shell_section_dimension(body, shell, "wall_thickness") is not None
        assert drawing._shell_section_dimension(body, shell, "draft_angle") is None
        detail = drawing._feature_detail_pages({"features": [{**shell_feature, "parameters": shell}]})[0]
        data = detail["views"][0]["data"]
        assert data["inner_length"] == 56 and data["draft"] == 0
    volumes = {}
    for name, actual in cases[0].items():
        zero = cases[1][name]
        assert actual.isValid() and len(actual.Solids()) == 1
        assert actual.Volume() == pytest.approx(zero.Volume(), abs=1e-8), name
        a, b = actual.BoundingBox(), zero.BoundingBox()
        assert [a.xmin, a.ymin, a.zmin, a.xmax, a.ymax, a.zmax] == pytest.approx(
            [b.xmin, b.ymin, b.zmin, b.xmax, b.ymax, b.zmax], abs=1e-12), name
        volumes[name] = actual.Volume()
    for name in ("opened_shell", "lid"):
        path = tmp_path / f"subthreshold-{name}.step"
        cq.exporters.export(cases[0][name], str(path))
        reader = STEPControl_Reader()
        assert reader.ReadFile(str(path)) == IFSelect_RetDone and reader.TransferRoots() > 0
        shape = cq.Shape.cast(reader.OneShape())
        assert BRepCheck_Analyzer(shape.wrapped).IsValid() and len(shape.Solids()) == 1
        assert shape.Volume() == pytest.approx(volumes[name], abs=1e-4)
    (tmp_path / "subthreshold-consumers-receipt.json").write_text(json.dumps({
        "draft_angle_degrees": angle, "side": side, "shell_height_mm": 1000,
        "lid_thickness_mm": 100, "zero_draft_volumes_mm3": volumes,
        "zero_draft_geometry_equal": True, "drawing_wall_opening_mapped": True,
        "subthreshold_angle_not_mapped": True,
    }, indent=2))
