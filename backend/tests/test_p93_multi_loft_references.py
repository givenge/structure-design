"""Public three/four-section welded loft lifecycles against original native material."""

import copy
import hashlib

import cadquery as cq
import pytest
from fastapi.testclient import TestClient
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.TopTools import TopTools_ListOfShape

from app import topology
from app.cad import _topology_point, build_geometry
from app.drawing import _step_dimension_annotations
from app.main import create_app
from auth_helpers import login
from test_derived_point_references import edge_datum
from test_json_topology_origin import exported_document
from test_point_datum_references import artifact_bytes, point_datum
from test_shared_loft_references import assert_http_pdf
from test_solver_weld_consumers import downloaded_shape
from test_solver_weld_loft_references import (
    assert_rejected, assert_unique_annotations, bind_consumers, cap_key,
    expected_sources, save_json, snapshot, sources,
)
from test_solver_weld_references import GAP, inputs, legacy_shape
from test_topology_references import change, face_annotation, face_datum


@pytest.mark.parametrize("count", [3, 4])
def test_finite_loft_hole_booleans_keep_native_support_and_sources(count, tmp_path):
    from app import cad, step_export
    from test_p93_sweep_loft_sources import multi_sections, primitive

    source = primitive(multi_sections(count), True)
    source.exportBrep(str(tmp_path / "before.brep"))
    cap_keys = [key for face, (keys, _) in topology.entries(source).items()
                if face.ShapeType() == "Face" and face.geomType() == "PLANE" for key in keys]
    plan = step_export.native_plan(source)
    result, expected = source, source
    for z, direction in [(0, (0, 0, 1)), (8, (0, 0, -1))]:
        cutter = cq.Solid.makeCylinder(.3, .5, cq.Vector(5, 4, z), cq.Vector(*direction))
        result = topology.boolean(result, cutter, "cut", f"hole-{z}", preserve_support=True)
        expected = native_cut(expected, cutter)
    assert result.isValid() and len(result.Solids()) == 1
    assert len(step_export.native_plan(result)["direct"]) == len(plan["direct"])
    assert all(topology.resolve(result, "face", key)[0] == "unique" for key in cap_keys)
    assert cad._same_loft_material(result, expected)
    source.exportBrep(str(tmp_path / "after.brep"))
    assert (tmp_path / "before.brep").read_bytes() == (tmp_path / "after.brep").read_bytes()


def resize(sketch, width, depth, z):
    sketch = copy.deepcopy(sketch)
    points = [(0, 0), (width, 0), (width, depth), (0, depth)]
    for index, entity in enumerate(sketch["entities"]):
        entity["start"], entity["end"] = list(points[index]), list(points[(index + 1) % 4])
    sketch["entities"][0]["end"][0] -= GAP
    sketch["origin"] = [0, 0, z]
    return sketch


def native_cut(shape, tool):
    arguments, tools = TopTools_ListOfShape(), TopTools_ListOfShape()
    arguments.Append(shape.wrapped)
    tools.Append(tool.wrapped)
    operation = BRepAlgoAPI_Cut()
    operation.SetArguments(arguments)
    operation.SetTools(tools)
    operation.SetNonDestructive(True)
    operation.Build()
    assert operation.IsDone()
    return cq.Shape.cast(operation.Shape())


def strict_material(client, project, directory, label, holes=False):
    root = next(feature for feature in project["features"] if feature["feature_id"] == "weld")
    sketches = {sketch["sketch_id"]: sketch for sketch in project["sketches"]}
    selected = [copy.deepcopy(sketches[key]) for key in root["parameters"]["section_sketch_ids"]]
    original, identities = legacy_shape("loft-ruled" if root["parameters"]["ruled"] else "loft-smooth", selected)
    original_path = directory / f"{label}-original-native.brep"
    original.exportBrep(str(original_path))
    expected = original
    datums = {datum["datum_id"]: datum for definition in project["part_definitions"] for datum in definition["datums"]}
    hole_origins = {}
    if holes:
        anchor_path = directory / "initial-original-native.brep"
        anchor = cq.Shape.importBrep(str(anchor_path))
        for section_id, normal, direction in [("section0", -1, (0, 0, 1)), ("section1", 1, (0, 0, -1))]:
            caps = [face for face in original.Faces() if face.geomType() == "PLANE"
                    and abs(face.normalAt().z - normal) < 1e-9]
            initial_caps = [face for face in anchor.Faces() if face.geomType() == "PLANE"
                            and abs(face.normalAt().z - normal) < 1e-9]
            assert len(caps) == len(initial_caps) == 1
            point = _topology_point(cq.Vector(topology.surface_properties(initial_caps[0]).CentreOfMass()))
            point[2] = BRepAdaptor_Surface(caps[0].wrapped).Plane().Location().Z()
            hole_origins[section_id] = point
            datum = datums[f"{section_id}-plane"]
            assert datum["status"] == "valid"
            assert datum["pose"]["translation_mm"] == pytest.approx(point, abs=1e-9)
            assert datum["topology_source"]["design_version"] == project["current_version"]
            report = next(item for item in project["geometry"]["sketch_reports"]
                          if item["sketch_id"] == f"{section_id}-hole-profile")
            assert report["plane_frame"]["origin_mm"] == pytest.approx(point, abs=1e-9)
            expected = native_cut(expected, cq.Solid.makeCylinder(.3, .5, cq.Vector(*point), cq.Vector(*direction)))
    expected_path = directory / f"{label}-expected-native.brep"
    expected.exportBrep(str(expected_path))
    path, actual = downloaded_shape(client, project, directory, label)
    scalar = topology.volume(actual) - topology.volume(expected)
    differences = [topology.volume(native_cut(actual, expected)), topology.volume(native_cut(expected, actual))]
    public_difference = project["geometry"]["exact"]["volume_mm3"] - topology.volume(expected)
    pages, statuses = _step_dimension_annotations(project, actual)
    evidence = {
        "version": project["current_version"], "volume_mm3": topology.volume(actual),
        "original_native_volume_mm3": topology.volume(original), "expected_native_volume_mm3": topology.volume(expected),
        "STEP_scalar_difference_mm3": scalar, "STEP_bidirectional_difference_mm3": differences,
        "public_scalar_difference_mm3": public_difference, "baseline_STEP_roundtrips": 0,
        "product_STEP_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "original_native_BRep_sha256": hashlib.sha256(original_path.read_bytes()).hexdigest(),
        "expected_native_BRep_sha256": hashlib.sha256(expected_path.read_bytes()).hexdigest(),
        "solver_inputs": identities, "datums": datums, "drawing_statuses": statuses,
        "drawing_page_count": len(pages), "hole_count": 2 if holes else 0,
        "independent_hole_origins_mm": hole_origins,
    }
    save_json(directory / f"{label}-material.json", evidence)
    assert all(shape.isValid() and len(shape.Solids()) == 1 for shape in (original, expected, actual))
    assert max(abs(value) for value in [scalar, public_difference, *differences]) <= 1e-8, evidence
    assert project["geometry"]["design_version"] == project["current_version"]
    if holes:
        cylinders = [face for face in actual.Faces() if face.geomType() == "CYLINDER"
                     and abs(face._geomAdaptor().Cylinder().Radius() - .3) < 1e-9]
        assert len(cylinders) == 2
    return path, actual, statuses


@pytest.fixture(params=[(3, False), (3, True), (4, False), (4, True)],
                ids=["three-smooth", "three-ruled", "four-smooth", "four-ruled"])
def multi_loft_api(request, tmp_path):
    count, ruled = request.param
    sketches, root = inputs("loft-ruled" if ruled else "loft-smooth")
    middle = resize(sketches[0], 8, 7, 4)
    middle.update(sketch_id="middle", name="中间截面")
    selected = [sketches[0], middle]
    if count == 4:
        middle2 = resize(sketches[0], 9, 7.5, 6)
        middle2.update(sketch_id="middle2", name="第二中间截面")
        selected.append(middle2)
    selected.append(sketches[1])
    root["parameters"]["section_sketch_ids"] = [sketch["sketch_id"] for sketch in selected]
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        response = client.post("/api/v1/projects", json={"template_id": "blank"})
        assert response.status_code == 200, response.text
        project = response.json()
        url = f"/api/v1/projects/{project['id']}"
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "multi-weld-loft-root", "changes": [
                *[{"tool": "create_sketch", "arguments": {"sketch": sketch}} for sketch in selected],
                {"tool": "create_feature", "arguments": {"feature": root}},
            ],
        })
        save_json(tmp_path / "root-public-project.json", project)
        yield client, project, url, tmp_path, count, ruled


def update_multi_sections(client, url, project, height):
    raw = {sketch["sketch_id"]: sketch for sketch in project["sketches"]}
    dimensions = [("section0", 12, 9, 0), ("middle", 10, 8, height / 2)]
    if "middle2" in raw:
        dimensions.append(("middle2", 11, 8.5, height * .75))
    dimensions.append(("section1", 12, 9, height))
    return change(client, url, project, "apply_design_changes", {
        "idempotency_key": f"multi-weld-loft-resize-{height}", "changes": [
            {"tool": "update_sketch", "arguments": {"sketch": resize(raw[key], width, depth, z)}}
            for key, width, depth, z in dimensions],
    })


def assert_catalogue(project, directory, label, count, ruled, *, track_keys=None):
    selected = sources(project, directory, label)
    assert len(selected) == 10
    for name, (_, ref) in selected.items():
        if name.endswith("-cap"):
            assert ref["geometry_type"] == "PLANE"
            assert ref["normal"] == ([0, 0, -1] if name.startswith("section0") else [0, 0, 1])
    refs = [ref for part in project["geometry"]["parts"] for ref in part["topology_refs"]]
    checks = []
    for section_id in ["middle", *(["middle2"] if count == 4 else [])]:
        for index in range(4):
            key = topology.source_key(*cap_key(project, section_id), "section", section_id, "entity", f"line{index}", "boundary")
            matches = [ref for ref in refs if ref["kind"] == "edge" and key in ref["source_keys"]]
            assert len(matches) == (1 if ruled else 0), (section_id, index, matches)
            if matches:
                assert matches[0]["selectable"] and matches[0]["source_status"] == "unique"
            checks.append({"section_id": section_id, "entity_id": f"line{index}", "key": key, "matches": matches})
    tracks = [ref for ref in refs if ref["kind"] == "edge" and (track_keys.intersection(ref["source_keys"])
              if track_keys is not None else ref["source_status"] == "ambiguous")]
    assert len(tracks) == (4 * (count - 1) if ruled else 4), tracks
    assert all(ref["selectable"] and ref["source_status"] == "ambiguous" and ref["source_keys"] for ref in tracks)
    vertices = [ref for ref in refs if ref["kind"] == "vertex"]
    if track_keys is None:
        assert vertices and all(ref["source_status"] == "untracked" and not ref["source_keys"] for ref in vertices)
    save_json(directory / f"{label}-middle-tracks-vertices.json", {"middle": checks, "tracks": tracks, "vertices": vertices})
    return selected, tracks, vertices


def assert_initial_rejections(client, project, url, directory, selected, tracks, vertices):
    before = snapshot(client, project)
    part, cap = selected["section1-cap"]
    fake = "topo_" + "0" * 64
    datum = face_datum(project, part, cap)
    datum["definition_id"] = "weld"
    datum["datum"]["topology_source"]["source_key"] = fake
    track = tracks[0]
    ambiguous = edge_datum(project, part, track, track["derived_points"][0])
    ambiguous["definition_id"] = "weld"
    ambiguous["datum"]["topology_source"].update(source_key=track["source_keys"][0], endpoint_source_key=track["source_keys"][0])
    boundary = selected["section1-edge0"][1]
    assert all(point["source_status"] != "unique" and not point.get("endpoint_source_key") for point in boundary["derived_points"])
    endpoint = edge_datum(project, part, boundary, boundary["derived_points"][0])
    endpoint["definition_id"] = "weld"
    requests = [
        ("create_datum", datum, "invalid_datum_reference"),
        ("add_drawing_annotation", {"annotation": {**face_annotation(project, part, cap), "brep_source_key": fake}}, "invalid_brep_reference"),
        ("create_datum", ambiguous, "ambiguous_brep_source"),
        ("add_drawing_annotation", {"annotation": face_annotation(project, part, track)}, "ambiguous_brep_source"),
        ("create_datum", endpoint, None),
        ("create_datum", point_datum(project, part, vertices[0], definition_id="weld"), None),
    ]
    evidence = []
    for tool, arguments, code in requests:
        response = client.post(f"{url}/tools", json={"tool": tool, "expected_version": project["current_version"], "arguments": arguments})
        assert_rejected(client, project, before, response)
        if code:
            assert response.json()["detail"]["code"] == code, response.text
        evidence.append({"tool": tool, "detail": response.json(), "status": response.status_code})
    invalid = copy.deepcopy(next(sketch for sketch in project["sketches"] if sketch["sketch_id"] == "middle"))
    invalid["entities"] = [entity for entity in invalid["entities"] if entity["entity_id"] != "line3"]
    invalid["constraints"] = [constraint for constraint in invalid["constraints"] if "line3" not in constraint["entity_ids"]]
    response = client.post(f"{url}/tools", json={"tool": "apply_design_changes", "expected_version": project["current_version"],
        "arguments": {"idempotency_key": "invalid-middle-with-valid-annotation", "changes": [
            {"tool": "add_drawing_annotation", "arguments": {"annotation": face_annotation(project, part, cap)}},
            {"tool": "update_sketch", "arguments": {"sketch": invalid}},
        ]}})
    assert_rejected(client, project, before, response)
    assert response.json()["detail"]["code"] == "geometry_failure", response.text
    evidence.append({"tool": "apply_design_changes", "detail": response.json(), "status": response.status_code})
    save_json(directory / "atomic-source-rejections.json", evidence)


def assert_permissions(client, project, url):
    owner_token = client.headers["X-Session-Token"]
    for username in ("loft-viewer", "loft-outsider"):
        response = client.post("/api/v1/admin/users", json={"username": username, "password": "CorrectHorseBatteryStaple42!"})
        assert response.status_code == 200, response.text
    assert client.put(f"{url}/members", json={"username": "loft-viewer", "role": "viewer"}).status_code == 200
    before = snapshot(client, project)
    step = client.get(f"{url}/export/step?version={project['current_version']}")
    assert step.status_code == 200
    for username, read_status, write_status in [("loft-viewer", 200, 403), ("loft-outsider", 404, 404)]:
        login(client, username)
        read = client.get(f"{url}/export/step?version={project['current_version']}")
        assert read.status_code == read_status
        if read_status == 200:
            assert read.content == step.content
        response = client.post(f"{url}/tools", json={"tool": "update_feature_parameters", "expected_version": project["current_version"],
                              "arguments": {"feature_id": "weld", "parameters": {"ruled": False}}})
        client.headers["X-Session-Token"] = owner_token
        assert_rejected(client, project, before, response, write_status)


def assert_recreated_unused_authors(client, project, directory, count, ruled):
    before = snapshot(client, project)
    old_files = artifact_bytes(client.app.state.service.store, project)
    old_keys = {name: key for name, _, key in expected_sources(project)}
    old_annotations = {item["annotation_id"]: copy.deepcopy(item) for item in project["drawing_annotations"]}
    old_datums = {datum["datum_id"]: copy.deepcopy(datum) for definition in project["part_definitions"] for datum in definition["datums"]}
    old_middle_keys = {topology.source_key(*cap_key(project, "middle"), "section", "middle", "entity", f"line{index}", "boundary") for index in range(4)}
    document = exported_document(client, project)
    for sketch in document["project"]["sketches"]:
        if sketch["sketch_id"] in {"middle", "section1"}:
            sketch["created_at"] = "2026-11-11T07:00:00Z"
    response = client.post("/api/v1/projects/imports/json", json=document)
    assert response.status_code == 200, response.text
    imported = response.json()
    assert imported["id"] != project["id"] and imported["current_version"] == 1
    _, _, statuses = strict_material(client, imported, directory, "recreated-unused")
    assert_catalogue(imported, directory, "recreated-unused", count, ruled)
    datums = {datum["datum_id"]: datum for definition in imported["part_definitions"] for datum in definition["datums"]}
    assert datums["section1-plane"]["status"] == "invalid" and "missing" in datums["section1-plane"]["invalid_reason"]
    assert datums["section1-plane"]["pose"] == old_datums["section1-plane"]["pose"]
    assert datums["section0-plane"]["status"] == "valid"
    for annotation in imported["drawing_annotations"]:
        old = old_annotations[annotation["annotation_id"]]
        if annotation["annotation_id"].startswith("section1"):
            assert annotation["topology_origin"] == {"project_id": project["id"], "design_version": project["current_version"]}
            assert all(annotation[key] == old[key] for key in ("brep_reference_id", "brep_design_version", "brep_source_key"))
            assert "仅来源索引：外部来源项目" in statuses[annotation["annotation_id"]]
        else:
            assert annotation["topology_origin"] is None and annotation["brep_design_version"] == 1
            assert annotation["brep_source_key"] == old["brep_source_key"]
            assert "同版 STEP 唯一映射" in statuses[annotation["annotation_id"]]
    new_keys = {name: key for name, _, key in expected_sources(imported)}
    assert all((new_keys[name] != key) == name.startswith("section1") for name, key in old_keys.items())
    assert not any(old_middle_keys.intersection(ref["source_keys"]) for part in imported["geometry"]["parts"] for ref in part["topology_refs"])
    assert client.app.state.service.store.load_raw(project["id"]) == before["raw"]
    assert client.app.state.service.store.versions(project["id"]) == before["versions"]
    assert artifact_bytes(client.app.state.service.store, project) == old_files
    save_json(directory / "recreated-unused-project.json", imported)


def test_multi_weld_loft_public_sources_consumers_json_history_and_atomic_guards(multi_loft_api):
    client, project, url, directory, count, ruled = multi_loft_api
    selected, tracks, vertices = assert_catalogue(project, directory, "root", count, ruled)
    track_keys = {key for ref in tracks for key in ref["source_keys"]}
    assert_initial_rejections(client, project, url, directory, selected, tracks, vertices)
    assert_permissions(client, project, url)
    project = bind_consumers(client, url, project, directory, holes=False)
    expected_keys = {name: key for name, _, key in expected_sources(project)}
    _, _, statuses = strict_material(client, project, directory, "initial")
    assert_unique_annotations(project, statuses, expected_keys)
    assert_recreated_unused_authors(client, project, directory, count, ruled)
    project = change(client, url, project, "apply_design_changes", {
        "idempotency_key": "multi-loft-cap-holes", "changes": [
            {"tool": "create_feature", "arguments": {"feature": {
                "feature_id": f"{section_id}-hole", "name": "端盖盲孔", "type": "hole", "depends_on": ["weld"],
                "parameters": {"sketch_id": f"{section_id}-hole-profile", "length": .5, "reverse": True},
            }}} for section_id in ("section0", "section1")],
    })
    _, old_shape, statuses = strict_material(client, project, directory, "holes", holes=True)
    assert_unique_annotations(project, statuses, expected_keys)
    assert_http_pdf(client, url, project, directory / "holes.pdf")
    original_project = copy.deepcopy(project)
    store = client.app.state.service.store
    old_version = project["current_version"]
    old_raw, old_files = store.load_raw(project["id"], old_version), artifact_bytes(store, project)
    identities = {sketch["sketch_id"]: sketch["created_at"] for sketch in project["sketches"]}
    project = update_multi_sections(client, url, project, 10)
    assert project["current_version"] == old_version + 1
    assert {sketch["sketch_id"]: sketch["created_at"] for sketch in project["sketches"]} == identities
    assert_catalogue(project, directory, "resized", count, ruled, track_keys=track_keys)
    _, _, statuses = strict_material(client, project, directory, "resized", holes=True)
    assert_unique_annotations(project, statuses, expected_keys)
    before = snapshot(client, project)
    stale = client.post(f"{url}/tools", json={"tool": "update_feature_parameters", "expected_version": old_version,
                        "arguments": {"feature_id": "weld", "parameters": {"ruled": not ruled}}})
    assert_rejected(client, project, before, stale, 409)
    response = client.post("/api/v1/projects/imports/json", json=exported_document(client, project))
    assert response.status_code == 200, response.text
    imported = response.json()
    assert imported["id"] != project["id"] and imported["current_version"] == 1
    _, _, statuses = strict_material(client, imported, directory, "json", holes=True)
    assert_unique_annotations(imported, statuses, expected_keys)
    imported_url = f"/api/v1/projects/{imported['id']}"
    imported = update_multi_sections(client, imported_url, imported, 12)
    assert_catalogue(imported, directory, "json-edited", count, ruled, track_keys=track_keys)
    _, _, statuses = strict_material(client, imported, directory, "json-edited", holes=True)
    assert_unique_annotations(imported, statuses, expected_keys)
    assert_http_pdf(client, imported_url, imported, directory / "json-edited.pdf")
    consumed = exported_document(client, imported)
    next(sketch for sketch in consumed["project"]["sketches"] if sketch["sketch_id"] == "section0")["created_at"] = "2026-11-11T08:00:00Z"
    before = snapshot(client, imported)
    response = client.post("/api/v1/projects/imports/json", json=consumed)
    assert_rejected(client, imported, before, response)
    save_json(directory / "consumed-author-rejection.json", response.json())
    historical = client.get(f"{url}/versions/{old_version}")
    assert historical.status_code == 200 and historical.json() == original_project
    _, statuses = _step_dimension_annotations(historical.json(), old_shape)
    assert_unique_annotations(historical.json(), statuses, expected_keys)
    assert store.load_raw(project["id"], old_version) == old_raw
    assert artifact_bytes(store, historical.json()) == old_files
    downloaded = client.get(f"{url}/export/step?version={old_version}")
    assert downloaded.status_code == 200 and downloaded.content == old_files["model.step"]
    save_json(directory / "json-edited-project.json", imported)
