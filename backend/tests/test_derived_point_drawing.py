"""Edge-derived positions are verified against the same-version real STEP parent."""

import copy
import math
import shutil
import subprocess
from hashlib import sha256

import cadquery as cq
import pytest
from fastapi.testclient import TestClient
from matplotlib.text import Text

from app import cad, drawing, topology
from app.main import create_app
from auth_helpers import login
from test_edge_sampling_drawing import annotated_arc_project, assert_target_on_projected_curve
from test_sketch_features import blank_block
from test_topology_references import change, saved_shape


def derived_project(shape, edge, role, endpoint=None, version=1):
    fingerprint = sha256(cad._edge_topology_signature(edge)[0].encode()).hexdigest()
    _, references = cad._topology_preview(shape, "block", version)
    reference = next(item for item in references if item["kind"] == "edge" and item["fingerprint"] == fingerprint)
    endpoint_key = topology.describe(shape, endpoint)["source_keys"][0] if endpoint is not None else None
    point = next(item for item in reference["derived_points"]
                 if item["point_role"] == role and item["endpoint_source_key"] == endpoint_key)
    assert reference["source_status"] == point["source_status"] == "unique"
    annotation = {"annotation_id": "derived-position", "brep_part_id": "block",
                  "brep_reference_id": reference["reference_id"], "brep_design_version": version,
                  "brep_source_key": reference["source_keys"][0], "brep_point_role": role,
                  "brep_endpoint_source_key": endpoint_key, "kind": "linear", "value": 0.1,
                  "source_kind": "user_instruction", "source_reference": "指定派生点位置"}
    return {"current_version": version, "geometry": {"design_version": version, "parts": [
        {"part_id": "block", "name": "派生点实体", "topology_refs": [reference]}]},
        "drawing_annotations": [annotation]}, reference, point


def arc_solid():
    arc = cq.Edge.makeThreePointArc(cq.Vector(10, 0, 0), cq.Vector(0, 10, 0), cq.Vector(-10, 0, 0))
    chord = cq.Edge.makeLine(cq.Vector(-10, 0, 0), cq.Vector(10, 0, 0))
    return topology.prism({"arc": arc, "chord": chord}, cq.Location(), cq.Vector(0, 0, 5),
                          "block", "profile", "created")


def step_roundtrip(shape, tmp_path):
    path = tmp_path / "derived.step"
    cq.exporters.export(shape, str(path))
    restored = cq.importers.importStep(str(path)).val()
    assert restored.isValid() and len(restored.Solids()) == 1
    assert restored.Volume() == pytest.approx(shape.Volume(), abs=1e-5)
    return path, restored


@pytest.mark.parametrize("role", ["endpoint", "center"])
@pytest.mark.parametrize("placed", [False, True])
def test_derived_position_uses_actual_step_point_and_solid_context(tmp_path, role, placed):
    shape = topology.box(10, 8, 5, ["block", "created"]) if role == "endpoint" else arc_solid()
    if placed:
        shape = topology.translated(topology.rotated(shape, cq.Vector(0, 0, 0), cq.Vector(1, 2, 3), 37),
                                    (20, -7, 11))
    edge = shape.Edges()[0] if role == "endpoint" else next(item for item in shape.Edges() if item.geomType() == "CIRCLE")
    endpoint = edge.Vertices()[0] if role == "endpoint" else None
    project, reference, point = derived_project(shape, edge, role, endpoint)
    original = copy.deepcopy(project)
    path, restored = step_roundtrip(shape, tmp_path)
    original_step = path.read_bytes()
    matches = [item for item in restored.Edges() if reference["fingerprint"] in drawing._step_brep_fingerprints(item, "edge")]
    assert len(matches) == 1
    if role == "endpoint":
        assert min(math.dist(vertex.Center().toTuple(), point["point_mm"]) for vertex in matches[0].Vertices()) < 1e-5
    else:
        assert matches[0]._geomAdaptor().Circle().Location().Coord() == pytest.approx(point["point_mm"], abs=1e-5)
        assert math.dist(reference["point_mm"], point["point_mm"]) > 9
    for candidate in (restored, cq.Shape.cast(restored.wrapped.Reversed())):
        pages, statuses = drawing._step_brep_annotation_pages(project, candidate)
        assert statuses == {"derived-position": "同版 STEP 唯一映射，已生成位置引线"}
        assert len(pages) == 1 and len(pages[0]["paths"]) == len(restored.Edges())
        assert pages[0]["derived_point"] == point
        if role == "endpoint":
            assert_target_on_projected_curve(pages[0]["paths"], pages[0]["target"])
        label = "边派生端点" if role == "endpoint" else "边派生圆心"
        rows = drawing._drawing_annotation_rows(project, statuses)
        assert f"B-rep {label}定位" in rows[0][0]
        figure = drawing._draw_brep_position_page(pages[0], drawing._font(), project, sha256(original_step).hexdigest())
        try:
            texts = [item.get_text() for item in figure.texts]
            assert any(f"B-rep {label}位置标注" in text for text in texts)
            assert any(f"X {point['point_mm'][0]:.3f}, Y {point['point_mm'][1]:.3f}, Z {point['point_mm'][2]:.3f}" in text
                       for text in texts)
            axis = figure.axes[0]
            assert axis.get_xlim()[0] < pages[0]["target"][0] < axis.get_xlim()[1]
            assert axis.get_ylim()[0] < pages[0]["target"][1] < axis.get_ylim()[1]
        finally:
            drawing.plt.close(figure)
    assert project == original and path.read_bytes() == original_step


def test_both_endpoint_identities_ignore_descriptor_and_step_direction(tmp_path):
    shape = topology.box(10, 8, 5, ["block", "created"])
    edge = shape.Edges()[0]
    project, reference, first = derived_project(shape, edge, "endpoint", edge.Vertices()[0])
    second_key = topology.describe(shape, edge.Vertices()[1])["source_keys"][0]
    second = next(point for point in reference["derived_points"] if point["endpoint_source_key"] == second_key)
    project["drawing_annotations"].append({**project["drawing_annotations"][0], "annotation_id": "opposite-endpoint",
                                           "brep_endpoint_source_key": second_key})
    reference["derived_points"].reverse()
    _, restored = step_roundtrip(shape, tmp_path)
    pages, statuses = drawing._step_brep_annotation_pages(project, cq.Shape.cast(restored.wrapped.Reversed()))
    assert len(pages) == 2 and set(statuses.values()) == {"同版 STEP 唯一映射，已生成位置引线"}
    assert pages[0]["derived_point"] == first and pages[1]["derived_point"] == second
    assert math.dist(pages[0]["target"], pages[1]["target"]) > 1
    for page in pages:
        assert_target_on_projected_curve(page["paths"], page["target"])


def test_circle_center_outside_the_material_stays_visible_in_pdf_view(tmp_path):
    start = cq.Vector(5 * math.sqrt(3), 5, 0)
    end = cq.Vector(5, 5 * math.sqrt(3), 0)
    arc = cq.Edge.makeThreePointArc(start, cq.Vector(5 * math.sqrt(2), 5 * math.sqrt(2), 0), end)
    shape = topology.prism({"arc": arc, "chord": cq.Edge.makeLine(end, start)}, cq.Location(), cq.Vector(0, 0, 2),
                          "block", "segment", "created")
    edge = next(item for item in shape.Edges() if item.geomType() == "CIRCLE")
    project, _, point = derived_project(shape, edge, "center")
    assert point["point_mm"][:2] == [0, 0] and shape.distance(cq.Vertex.makeVertex(*point["point_mm"])) > 9
    path, restored = step_roundtrip(shape, tmp_path)
    pages, statuses = drawing._step_brep_annotation_pages(project, restored)
    assert len(pages) == 1 and statuses["derived-position"] == "同版 STEP 唯一映射，已生成位置引线"
    figure = drawing._draw_brep_position_page(pages[0], drawing._font(), project, sha256(path.read_bytes()).hexdigest())
    try:
        axis = figure.axes[0]
        assert axis.get_xlim()[0] < pages[0]["target"][0] < axis.get_xlim()[1]
        assert axis.get_ylim()[0] < pages[0]["target"][1] < axis.get_ylim()[1]
    finally:
        drawing.plt.close(figure)


@pytest.mark.parametrize("role", ["endpoint", "center"])
def test_derived_drawing_rejects_unproven_stale_forged_and_ambiguous_targets(tmp_path, role):
    shape = topology.box(10, 8, 5, ["block", "created"]) if role == "endpoint" else arc_solid()
    edge = shape.Edges()[0] if role == "endpoint" else next(item for item in shape.Edges() if item.geomType() == "CIRCLE")
    project, reference, point = derived_project(shape, edge, role, edge.Vertices()[0] if role == "endpoint" else None)
    _, restored = step_roundtrip(shape, tmp_path)
    for candidate, message in ((cq.Compound.makeCompound([restored, restored.copy()]), "多个相同"),
                               (restored.translate((100, 0, 0)), "未找到"),
                               (next(item for item in restored.Edges()
                                     if reference["fingerprint"] in drawing._step_brep_fingerprints(item, "edge")), "实体上下文")):
        pages, statuses = drawing._step_brep_annotation_pages(project, candidate)
        assert pages == [] and message in statuses["derived-position"]
    for update in ({"source_status": "ambiguous"}, {"selectable": False}, {"design_version": 2},
                   {"derived_points": []}, {"derived_points": [{**point, "source_status": "untracked"}]},
                   {"derived_points": [point, copy.deepcopy(point)]},
                   {"derived_points": [{**point, "point_mm": [123, 456, 789]}]}):
        altered = copy.deepcopy(project)
        altered["geometry"]["parts"][0]["topology_refs"][0].update(update)
        pages, statuses = drawing._step_brep_annotation_pages(altered, restored)
        assert pages == [] and "仅来源索引" in statuses["derived-position"]
    for update in ({"kind": "angular"}, {"brep_source_key": "topo_" + "f" * 64},
                   {"brep_point_role": "midpoint"}, {"brep_point_role": None},
                   {"brep_endpoint_source_key": "topo_" + "e" * 64}):
        if update == {"brep_point_role": None} and role == "center":
            update = {"brep_point_role": None, "brep_endpoint_source_key": "topo_" + "e" * 64}
        altered = copy.deepcopy(project)
        altered["drawing_annotations"][0].update(update)
        pages, statuses = drawing._step_brep_annotation_pages(altered, restored)
        assert pages == [] and "仅来源索引" in statuses["derived-position"]
        if update.get("brep_point_role") in ("midpoint", None) and "brep_point_role" in update:
            assert "派生点来源待验证" in drawing._drawing_annotation_rows(altered, statuses)[0][0]
    for altered in ({**project, "current_version": 2},
                    {**project, "geometry": {**project["geometry"], "design_version": 2}}):
        pages, statuses = drawing._step_brep_annotation_pages(altered, restored)
        assert pages == [] and "仅来源索引" in statuses["derived-position"]


def test_derived_drawing_rejects_circle_seam_and_non_circle_center(tmp_path):
    circle = cq.Edge.makeCircle(10)
    shape = topology.prism({"circle": circle}, cq.Location(), cq.Vector(0, 0, 5), "block", "circle", "created")
    edge = next(item for item in shape.Edges() if item.geomType() == "CIRCLE")
    project, reference, _ = derived_project(shape, edge, "center")
    assert not any(point["point_role"] == "endpoint" for point in reference["derived_points"])
    _, restored = step_roundtrip(shape, tmp_path)
    pages, statuses = drawing._step_brep_annotation_pages(project, restored)
    assert len(pages) == 1 and statuses["derived-position"] == "同版 STEP 唯一映射，已生成位置引线"
    forged_key = "topo_" + "e" * 64
    reference["derived_points"].append({"point_role": "endpoint", "point_mm": list(edge.Vertices()[0].Center().toTuple()),
                                        "endpoint_source_key": forged_key, "source_status": "unique"})
    project["drawing_annotations"][0].update({"brep_point_role": "endpoint", "brep_endpoint_source_key": forged_key})
    _, restored = step_roundtrip(shape, tmp_path)
    pages, statuses = drawing._step_brep_annotation_pages(project, restored)
    assert pages == [] and "与同版 STEP 不一致" in statuses["derived-position"]


    shape = topology.box(10, 8, 5, ["block", "created"])
    edge = shape.Edges()[0]
    project, reference, point = derived_project(shape, edge, "endpoint", edge.Vertices()[0])
    reference["derived_points"] = [{**point, "point_role": "center", "endpoint_source_key": None}]
    project["drawing_annotations"][0].update({"brep_point_role": "center", "brep_endpoint_source_key": None})
    _, restored = step_roundtrip(shape, tmp_path)
    pages, statuses = drawing._step_brep_annotation_pages(project, restored)
    assert pages == [] and "没有唯一可证明的来源" in statuses["derived-position"]
    reference["geometry_type"] = "CIRCLE"
    pages, statuses = drawing._step_brep_annotation_pages(project, restored)
    assert pages == [] and "与同版 STEP 不一致" in statuses["derived-position"]


@pytest.mark.parametrize("placed", [False, True])
def test_actual_arc_endpoint_keeps_its_author_in_reversed_step(tmp_path, placed):
    shape = arc_solid()
    if placed:
        shape = topology.translated(topology.rotated(shape, cq.Vector(0, 0, 0), cq.Vector(1, 2, 3), 37),
                                    (20, -7, 11))
    edge = next(item for item in shape.Edges() if item.geomType() == "CIRCLE")
    vertex = edge.Vertices()[0]
    project, _, point = derived_project(shape, edge, "endpoint", vertex)
    assert point["point_mm"] == pytest.approx(vertex.Center().toTuple(), abs=1e-6)
    _, restored = step_roundtrip(shape, tmp_path)
    pages, statuses = drawing._step_brep_annotation_pages(project, cq.Shape.cast(restored.wrapped.Reversed()))
    assert len(pages) == 1 and statuses["derived-position"] == "同版 STEP 唯一映射，已生成位置引线"
    assert pages[0]["derived_point"] == point
    assert_target_on_projected_curve(pages[0]["paths"], pages[0]["target"])


def test_boolean_generated_endpoint_with_actual_multiple_authors_stays_indexed(tmp_path):
    body = topology.box(10, 8, 5, ["body", "created"])
    tool = topology.translated(topology.box(3, 3, 7, ["tool", "created"]), (-1, -1, -1))
    shape = topology.boolean(body, tool, "cut", "corner-cut")
    edge, uncertain = next((edge, vertex) for edge in shape.Edges() for vertex in edge.Vertices()
                           if topology.describe(shape, edge)["source_status"] == "unique"
                           and topology.describe(shape, vertex)["source_status"] == "ambiguous"
                           and any(topology.describe(shape, other)["source_status"] == "unique" for other in edge.Vertices()))
    source = topology.describe(shape, uncertain)
    assert len(source["source_keys"]) >= 2
    known = next(vertex for vertex in edge.Vertices() if topology.describe(shape, vertex)["source_status"] == "unique")
    project, reference, _ = derived_project(shape, edge, "endpoint", known)
    assert any(point["source_status"] == "ambiguous" and point["endpoint_source_key"] is None
               for point in reference["derived_points"])
    project["drawing_annotations"][0]["brep_endpoint_source_key"] = source["source_keys"][0]
    _, restored = step_roundtrip(shape, tmp_path)
    assert restored.Volume() == pytest.approx(380, abs=1e-6)
    pages, statuses = drawing._step_brep_annotation_pages(project, restored)
    assert pages == [] and "没有唯一可证明的来源" in statuses["derived-position"]


@pytest.mark.parametrize(("role", "arc"), [("endpoint", False), ("endpoint", True), ("center", True)])
def test_derived_annotation_follows_recompute_and_http_pdf_without_changing_history(tmp_path, role, arc):
    with TestClient(create_app(tmp_path, build=cad.build_geometry)) as client:
        login(client)
        if not arc:
            project, _ = blank_block(client)
            feature_id, old_length, new_length = "block", 20, 23
        else:
            project, _ = annotated_arc_project(client)
            feature_id, old_length, new_length = "half-cylinder", 7, 8
        url = f"/api/v1/projects/{project['id']}"
        part = project["geometry"]["parts"][0]
        reference = next(item for item in part["topology_refs"]
                         if item["kind"] == "edge" and item["geometry_type"] == ("CIRCLE" if arc else "LINE")
                         and item["source_status"] == "unique" and abs(item["point_mm"][2] - old_length) < 1e-6)
        point = next(item for item in reference["derived_points"] if item["point_role"] == role and item["source_status"] == "unique")
        parent_key, endpoint_key = reference["source_keys"][0], point.get("endpoint_source_key")
        response = client.post(f"{url}/drawing-annotations", json={"expected_version": project["current_version"],
            "annotation": {"annotation_id": "derived-position", "brep_part_id": part["part_id"],
                           "brep_reference_id": reference["reference_id"], "brep_design_version": project["current_version"],
                           "brep_point_role": role, "brep_endpoint_source_key": endpoint_key,
                           "kind": "linear", "value": 0.1, "source_kind": "user_instruction",
                           "source_reference": "指定派生点位置"}})
        assert response.status_code == 200, response.text
        project = response.json()
        store = client.app.state.service.store
        snapshots = {item["version"]: store.load_raw(project["id"], item["version"])
                     for item in store.versions(project["id"])}
        artifacts = {version: (store.artifact_dir(project["id"], version) / "model.step").read_bytes()
                     for version in snapshots if (store.artifact_dir(project["id"], version) / "model.step").is_file()}
        project = change(client, url, project, "update_feature_parameters", {
            "feature_id": feature_id, "parameters": {"length": new_length}})
        annotation = next(item for item in project["drawing_annotations"] if item["annotation_id"] == "derived-position")
        reference = next(item for item in project["geometry"]["parts"][0]["topology_refs"]
                         if item["reference_id"] == annotation["brep_reference_id"])
        point = next(item for item in reference["derived_points"]
                     if item["point_role"] == role and item.get("endpoint_source_key") == endpoint_key)
        assert annotation["brep_source_key"] == reference["source_keys"][0] == parent_key
        assert annotation.get("brep_endpoint_source_key") == endpoint_key and point["point_mm"][2] == new_length
        assert annotation["brep_point_role"] == role
        assert annotation["brep_design_version"] == reference["design_version"] == project["current_version"]
        path, shape = saved_shape(client, project)
        original_step = path.read_bytes()
        pages, statuses = drawing._step_brep_annotation_pages(project, shape)
        detail = next(item for item in pages if item["annotation"]["annotation_id"] == "derived-position")
        assert detail["derived_point"] == point and statuses["derived-position"] == "同版 STEP 唯一映射，已生成位置引线"
        response = client.get(f"{url}/export/pdf?version={project['current_version']}")
        assert response.status_code == 200 and response.content.startswith(b"%PDF"), response.text
        pdf_path = tmp_path / f"derived-{role}.pdf"
        pdf_path.write_bytes(response.content)
        pdftotext = shutil.which("pdftotext")
        assert pdftotext, "Derived point PDF acceptance requires a real PDF text reader"
        text = subprocess.run([pdftotext, "-raw", str(pdf_path), "-"],
                              check=True, capture_output=True, text=True).stdout
        compact = "".join(text.split())
        label = "边派生端点" if role == "endpoint" else "边派生圆心"
        assert f"B-rep{label}位置标注" in compact and "指定派生点位置" in compact
        assert (f"目标参考坐标：X{point['point_mm'][0]:.3f},Y{point['point_mm'][1]:.3f},"
                f"Z{point['point_mm'][2]:.3f}mm") in compact
        assert path.read_bytes() == original_step
        for version, snapshot in snapshots.items():
            assert store.load_raw(project["id"], version) == snapshot
        for version, data in artifacts.items():
            assert (store.artifact_dir(project["id"], version) / "model.step").read_bytes() == data


def test_one_arc_keeps_both_endpoints_and_center_as_distinct_annotations(tmp_path):
    with TestClient(create_app(tmp_path, build=cad.build_geometry)) as client:
        login(client)
        project, _ = annotated_arc_project(client)
        url = f"/api/v1/projects/{project['id']}"
        part = project["geometry"]["parts"][0]
        reference = next(item for item in part["topology_refs"] if item["kind"] == "edge"
                         and item["geometry_type"] == "CIRCLE" and item["point_mm"][2] == 7)
        parent_key = reference["source_keys"][0]
        selections = [(f"derived-{index}", point["point_role"], point.get("endpoint_source_key"))
                      for index, point in enumerate(reference["derived_points"])]
        assert len(selections) == 3 and len({key for _, role, key in selections if role == "endpoint"}) == 2
        for annotation_id, role, endpoint_key in selections:
            part = project["geometry"]["parts"][0]
            reference = next(item for item in part["topology_refs"] if item["kind"] == "edge"
                             and item["source_keys"] == [parent_key])
            response = client.post(f"{url}/drawing-annotations", json={"expected_version": project["current_version"],
                "annotation": {"annotation_id": annotation_id, "brep_part_id": part["part_id"],
                               "brep_reference_id": reference["reference_id"], "brep_design_version": project["current_version"],
                               "brep_point_role": role, "brep_endpoint_source_key": endpoint_key,
                               "kind": "linear", "value": 0.1, "source_kind": "user_instruction",
                               "source_reference": "同父边三个派生位置"}})
            assert response.status_code == 200, response.text
            project = response.json()
        store = client.app.state.service.store
        snapshots = {item["version"]: store.load_raw(project["id"], item["version"])
                     for item in store.versions(project["id"])}
        artifacts = {version: (store.artifact_dir(project["id"], version) / "model.step").read_bytes()
                     for version in snapshots if (store.artifact_dir(project["id"], version) / "model.step").is_file()}
        project = change(client, url, project, "update_feature_parameters", {
            "feature_id": "half-cylinder", "parameters": {"length": 9}})
        annotations = {item["annotation_id"]: item for item in project["drawing_annotations"]}
        for annotation_id, role, endpoint_key in selections:
            annotation = annotations[annotation_id]
            assert annotation["brep_point_role"] == role and annotation.get("brep_endpoint_source_key") == endpoint_key
            assert annotation["brep_source_key"] == parent_key and annotation["brep_design_version"] == project["current_version"]
        assert len({annotations[annotation_id]["brep_reference_id"] for annotation_id, _, _ in selections}) == 1
        _, shape = saved_shape(client, project)
        pages, statuses = drawing._step_brep_annotation_pages(project, shape)
        details = [page for page in pages if page["annotation"]["annotation_id"] in {entry[0] for entry in selections}]
        assert len(details) == 3 and len({tuple(page["target"]) for page in details}) == 3
        assert {tuple(page["derived_point"]["point_mm"]) for page in details} == {(-10, 0, 9), (10, 0, 9), (0, 0, 9)}
        assert all(statuses[annotation_id] == "同版 STEP 唯一映射，已生成位置引线" for annotation_id, _, _ in selections)
        for detail in details:
            figure = drawing._draw_brep_position_page(detail, drawing._font(), project, "0" * 64)
            try:
                figure.canvas.draw()
                axis = figure.axes[0]
                text_box = Text.get_window_extent(axis.texts[0], figure.canvas.get_renderer())
                assert not text_box.padded(4).contains(*axis.transData.transform(detail["target"]))
            finally:
                drawing.plt.close(figure)
        response = client.get(f"{url}/export/pdf?version={project['current_version']}")
        assert response.status_code == 200 and response.content.startswith(b"%PDF"), response.text
        pdf_path = tmp_path / "one-arc-three-derived-points.pdf"
        pdf_path.write_bytes(response.content)
        pdftotext = shutil.which("pdftotext")
        assert pdftotext, "Derived point PDF acceptance requires a real PDF text reader"
        text = subprocess.run([pdftotext, "-raw", str(pdf_path), "-"], check=True, capture_output=True, text=True).stdout
        compact = "".join(text.split())
        assert compact.count("B-rep边派生端点位置标注") == 2 and compact.count("B-rep边派生圆心位置标注") == 1
        for version, snapshot in snapshots.items():
            assert store.load_raw(project["id"], version) == snapshot
        for version, data in artifacts.items():
            assert (store.artifact_dir(project["id"], version) / "model.step").read_bytes() == data
