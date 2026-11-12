"""Circle sections retain authored sources on the existing solver-welded path."""

import copy
import json
import math
from hashlib import sha256

import cadquery as cq
import pytest
from fastapi.testclient import TestClient
from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
from OCP.BRepTools import BRepTools, BRepTools_WireExplorer
from OCP.Geom import Geom_Circle, Geom_RectangularTrimmedSurface, Geom_SurfaceOfLinearExtrusion, Geom_TrimmedCurve
from OCP.Geom2d import Geom2d_BSplineCurve, Geom2d_Line, Geom2d_TrimmedCurve
from OCP.TopLoc import TopLoc_Location
from OCP.gp import gp_Pnt, gp_Trsf

from app import cad, topology
from app.cad import build_geometry
from app.drawing import _step_dimension_annotations
from app.main import create_app
from auth_helpers import login
from test_coincident_sketch_topology import SHELL, solved
from test_json_topology_origin import exported_document
from test_point_datum_references import artifact_bytes, point_datum
from test_derived_point_references import edge_datum
from test_solver_weld_loft_guards import inputs_unchanged, raw_state
from test_solver_weld_sweep_topology import legacy
from test_sweep_references import swept_root
from test_topology_references import change, face_annotation, face_datum, saved_shape


def material_difference(shape, expected):
    assert shape.isValid() and expected.isValid()
    assert len(shape.Solids()) == len(expected.Solids()) == 1
    values = [abs(topology.volume(shape) - topology.volume(expected)),
              abs(topology.volume(shape.cut(expected))), abs(topology.volume(expected.cut(shape)))]
    assert max(values) <= 1e-8, values
    return values


def circle_coefficients(curve, location):
    while isinstance(curve, Geom_TrimmedCurve):
        curve = curve.BasisCurve()
    assert isinstance(curve, Geom_Circle)
    circle = curve.Circ()
    position, transform = circle.Position(), location.Transformation()
    return (circle.Location().Transformed(transform).Coord(),
            [circle.Radius() * value for value in position.XDirection().Transformed(transform).Coord()],
            [circle.Radius() * value for value in position.YDirection().Transformed(transform).Coord()], circle.Radius())


def finite_edge_support(first, second):
    assert first.geomType() == second.geomType()
    if first.geomType() == "LINE":
        a, b = BRepAdaptor_Curve(first.wrapped), BRepAdaptor_Curve(second.wrapped)
        first_points = [a.Value(parameter).Coord() for parameter in (a.FirstParameter(), a.LastParameter())]
        second_points = [b.Value(parameter).Coord() for parameter in (b.FirstParameter(), b.LastParameter())]
        bound = min(max(math.dist(x, y) for x, y in zip(first_points, points))
                    for points in (second_points, list(reversed(second_points))))
    else:
        assert first.geomType() == "CIRCLE"
        coefficients = []
        for edge in (first, second):
            location = TopLoc_Location()
            coefficients.append(circle_coefficients(BRep_Tool.Curve_s(edge.wrapped, location, 0.0, 0.0), location))
        a, b = coefficients
        bound = sum(math.dist(x, y) for x, y in zip(a[:3], b[:3]))
        bound += max(a[3], b[3]) * max(abs(x - y) for x, y in zip(
            BRep_Tool.Range_s(first.wrapped), BRep_Tool.Range_s(second.wrapped)))
    assert bound <= 1e-9, bound
    return bound


def finite_extrusion_record(face):
    location = TopLoc_Location()
    surface = BRep_Tool.Surface_s(face.wrapped, location)
    uv_bounds = BRepTools.UVBounds_s(face.wrapped)
    wrapper_bounds = []
    while isinstance(surface, Geom_RectangularTrimmedSurface):
        wrapper_bounds.append(surface.Bounds())
        surface = surface.BasisSurface()
    assert isinstance(surface, Geom_SurfaceOfLinearExtrusion)
    coefficients = circle_coefficients(surface.BasisCurve(), location)
    records = {}
    explorer = BRepTools_WireExplorer(face.outerWire().wrapped, face.wrapped)
    while explorer.More():
        edge = cq.Shape.cast(explorer.Current())
        seam = BRep_Tool.IsClosed_s(edge.wrapped, face.wrapped)
        pcurve = BRep_Tool.CurveOnSurface_s(edge.wrapped, face.wrapped, 0.0, 0.0)
        first, last = BRep_Tool.Range_s(edge.wrapped, face.wrapped)
        endpoints = [pcurve.Value(parameter).Coord() for parameter in (first, last)]
        while isinstance(pcurve, Geom2d_TrimmedCurve):
            pcurve = pcurve.BasisCurve()
        if isinstance(pcurve, Geom2d_Line):
            poles = endpoints
        else:
            assert isinstance(pcurve, Geom2d_BSplineCurve) and not pcurve.IsRational() and not pcurve.IsPeriodic()
            poles = [pcurve.Pole(index).Coord() for index in range(1, pcurve.NbPoles() + 1)]
            if seam:
                # The two-pole degree-one seam remains affine over its tiny STEP extrapolation.
                assert pcurve.Degree() == 1 and len(poles) == 2 and pcurve.NbKnots() == 2
                assert poles[0][0] == poles[1][0]
                poles = endpoints
            else:
                assert first >= pcurve.FirstParameter() and last <= pcurve.LastParameter()
                assert all(x[0] < y[0] for x, y in zip(poles, poles[1:]))
                # Positive U derivative coefficients prove full-interval monotonicity;
                # the nonrational convex hull bounds V without sampling.
                assert pcurve.Multiplicity(1) == pcurve.Multiplicity(pcurve.NbKnots()) == pcurve.Degree() + 1
        u = sorted(point[0] for point in endpoints)
        v = sorted(point[1] for point in endpoints)
        if seam:
            assert abs(u[1] - u[0]) <= 1e-12 and v[1] > v[0]
        else:
            assert abs(u[0]) < 1e-12 and abs(u[1] - math.tau) < 1e-12
        key = (edge.geomType(), int(edge.wrapped.Orientation()))
        assert key not in records
        records[key] = {"seam": seam, "u": u, "v": v,
                        "v_bounds": [min(point[1] for point in poles), max(point[1] for point in poles)]}
        explorer.Next()
    assert len(records) == 4 and sum(record["seam"] for record in records.values()) == 2
    clipping = sum(coefficients[3] * max(abs(x - y) for x, y in zip(bounds[:2], uv_bounds[:2]))
                   + max(abs(x - y) for x, y in zip(bounds[2:], uv_bounds[2:])) for bounds in wrapper_bounds)
    return coefficients, surface.Direction().Transformed(location.Transformation()).Coord(), uv_bounds, records, clipping


def finite_extrusion_support(first, second):
    a, b = finite_extrusion_record(first), finite_extrusion_record(second)
    radius = max(a[0][3], b[0][3])
    support = sum(math.dist(x, y) for x, y in zip(a[0][:3], b[0][:3]))
    support += max(abs(value) for face in (a, b) for value in face[2][2:]) * math.dist(a[1], b[1])
    support += a[4] + b[4]
    assert a[3].keys() == b[3].keys()
    bounds = []
    for key, native in a[3].items():
        saved = b[3][key]
        assert native["seam"] == saved["seam"]
        if native["seam"]:
            du = max(abs(x - y) for x in native["u"] for y in saved["u"])
            dv = max(abs(x - y) for x, y in zip(native["v"], saved["v"]))
        else:
            du = max(abs(x - y) for x, y in zip(native["u"], saved["u"]))
            dv = max(abs(x - y) for x in native["v_bounds"] for y in saved["v_bounds"])
        bounds.append(support + radius * du + dv)
    # Matching connected V intervals at every U bounds the whole finite face.
    assert max(bounds) <= 1e-9, bounds
    return max(bounds)


def path_sketch(height=20, offset=0):
    return {"sketch_id": "path", "name": "路径", "plane": "XZ", "origin": [0, 0, 0],
            "entities": [
                {"entity_id": "first", "type": "line", "start": [0, 0], "end": [0, height / 2]},
                {"entity_id": "second", "type": "line", "start": [5e-7, height / 2], "end": [offset, height]},
            ], "constraints": [{"constraint_id": f"fix-{name}", "kind": "fixed", "entity_ids": [name]}
                               for name in ("first", "second")]}


def circle_items(radius=4, height=20, offset=0, origin=(0, 0, 0)):
    profile = {"sketch_id": "profile", "name": "截面", "plane": "XY", "origin": list(origin),
               "created_at": "profile-stamp", "entities": [
                   {"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": radius}],
               "constraints": [{"constraint_id": "fix-circle", "kind": "fixed", "entity_ids": ["circle"]}]}
    path = {**path_sketch(height, offset), "origin": list(origin), "created_at": "path-stamp"}
    return [solved(profile, origin), solved(path, origin)]


def feature_shape(items):
    return cad._make_feature({"feature_id": "block", "type": "sweep", "created_at": "feature-stamp"},
                             {"profile_sketch_id": "profile", "path_sketch_id": "path", "operation": "add"},
                             SHELL, {item[3]["sketch_id"]: item for item in items}, [], [], [])


def sources(project=None):
    stamps = ["feature-stamp", "profile-stamp", "path-stamp"]
    if project:
        feature = next(item for item in project["features"] if item["feature_id"] == "block")
        sketches = {item["sketch_id"]: item for item in project["sketches"]}
        stamps = [feature["created_at"], *[sketches[name]["created_at"] for name in ("profile", "path")]]
    origin = ["sweep", "block", "profile", "path", stamps]
    return {"start": ("face", topology.source_key(*origin, "cap", "start")),
            "end": ("face", topology.source_key(*origin, "cap", "end")),
            "first": ("face", topology.source_key(*origin, "entity", "circle", "path", "first", "side")),
            "second": ("face", topology.source_key(*origin, "entity", "circle", "path", "second", "side")),
            "start-edge": ("edge", topology.source_key(*origin, "entity", "circle", "start")),
            "end-edge": ("edge", topology.source_key(*origin, "entity", "circle", "end")),
            "joint": ("edge", topology.source_key(*origin, "entity", "circle", "path_vertex", ["first", "second"]))}


@pytest.mark.parametrize("radius,height", [(4, 20), (5, 30), (6, 40)])
def test_circle_weld_path_sources_preserve_original_material_and_step(radius, height, tmp_path):
    items = circle_items(radius, height, origin=(3, -4, 5))
    before = raw_state(items)
    expected = legacy(items)
    shape = feature_shape(items)
    assert shape.isValid() and len(shape.Solids()) == 1
    material = material_difference(shape, expected)
    cq.exporters.export(shape, str(tmp_path / "circle-weld.step"))
    restored = cq.importers.importStep(str(tmp_path / "circle-weld.step")).val()
    assert restored.isValid() and len(restored.Solids()) == 1
    saved_material = material_difference(restored, expected)
    assert abs(topology.volume(restored) - topology.volume(shape)) <= 1e-8
    support_bounds = {}
    for name, (kind, key) in sources().items():
        status, member = topology.resolve(shape, kind, key)
        assert status == ("ambiguous" if name == "joint" else "unique"), name
        if member is None:
            members = [edge for edge in shape.Edges() if key in topology.describe(shape, edge)["source_keys"]]
            assert len(members) == 1 and topology.describe(shape, members[0])["source_status"] == "ambiguous"
            member = members[0]
        signature = cad._face_topology_signature if kind == "face" else cad._edge_topology_signature
        matches = [candidate for candidate in (restored.Faces() if kind == "face" else restored.Edges())
                   if signature(candidate)[0] == signature(member)[0]]
        if not matches:
            (tmp_path / "signature-mismatch.json").write_text(json.dumps({
                "name": name, "native": signature(member)[1], "STEP": [signature(candidate)[1] for candidate in
                    (restored.Faces() if kind == "face" else restored.Edges()) if candidate.geomType() == member.geomType()]}, indent=2))
        assert len(matches) == 1, (name, signature(member)[1], [signature(candidate)[1] for candidate in
                                                            (restored.Faces() if kind == "face" else restored.Edges())
                                                            if candidate.geomType() == member.geomType()])
        if kind == "edge":
            support_bounds[name] = finite_edge_support(member, matches[0])
        elif member.geomType() == "EXTRUSION":
            support_bounds[name] = finite_extrusion_support(member, matches[0])
    assert all(topology.describe(shape, vertex)["source_status"] == "untracked" for vertex in shape.Vertices())
    assert sum(topology.describe(shape, edge)["source_status"] == "untracked" for edge in shape.Edges()) == 2
    for index, edge in enumerate(shape.Edges()):
        matches = [saved for saved in restored.Edges()
                   if cad._edge_topology_signature(saved)[0] == cad._edge_topology_signature(edge)[0]]
        assert len(matches) == 1
        support_bounds[f"actual-edge-{index}"] = finite_edge_support(edge, matches[0])
    assert inputs_unchanged(items, before)
    (tmp_path / "material-source-support.json").write_text(json.dumps({
        "radius_mm": radius, "height_mm": height, "gap_mm": 5e-7, "origin_mm": [3, -4, 5],
        "native_legacy_scalar_and_bidirectional_material_mm3": material,
        "STEP_legacy_scalar_and_bidirectional_material_mm3": saved_material,
        "whole_interval_support_bounds_mm": support_bounds,
        "joint_source_status": "ambiguous", "seam_vertices_untracked": True,
        "raw_inputs_unchanged": True, "STEP_sha256": sha256((tmp_path / "circle-weld.step").read_bytes()).hexdigest(),
    }, indent=2) + "\n")


def test_circle_weld_slanted_path_scalar_mismatch_keeps_original_untracked(tmp_path):
    items = circle_items(offset=8, origin=(3, -4, 5))
    before, expected = raw_state(items), legacy(items)
    candidate = topology.sweep(items[0][4], cad._plane_for_sketch(items[0][0], items[0][2]).location,
                               items[1][4], cad._plane_for_sketch(items[1][0], items[1][2]).location,
                               "block", "profile", "path", ["feature-stamp", "profile-stamp", "path-stamp"],
                               solver_path_wire=items[1][1][0])
    assert abs(topology.volume(candidate) - topology.volume(expected)) > cad.EPS
    assert topology.volume(candidate.cut(expected)) <= cad.EPS
    assert topology.volume(expected.cut(candidate)) <= cad.EPS
    shape = feature_shape(items)
    assert not topology.entries(shape)
    assert abs(topology.volume(shape) - topology.volume(expected)) <= 1e-8
    assert inputs_unchanged(items, before)


def test_circle_weld_near_z_real_scalar_change_is_rejected_despite_empty_boolean_difference(tmp_path, monkeypatch):
    items = circle_items()
    before, expected = raw_state(items), legacy(items)
    sweep, reference = topology.sweep, cad._sweep_material_reference
    evidence = {"real_candidate_calls": 0, "real_reference_calls": 0}
    candidates = []

    def changed_candidate(*args, **kwargs):
        original = sweep(*args, **kwargs)
        assert original.isValid() and len(original.Solids()) == 1 and topology.entries(original)
        # Two EPS of real added material stays below OCCT's geometric confusion
        # in this fixture, so Boolean subtraction cannot replace the scalar gate.
        factor = math.cbrt(1 + 2 * cad.EPS / topology.volume(original))
        transform = gp_Trsf()
        transform.SetScale(gp_Pnt(0, 0, 0), factor)
        operation = BRepBuilderAPI_Transform(original.wrapped, transform, True)
        changed = topology.history(cq.Shape.cast(operation.Shape()), [original], operation)
        assert changed.isValid() and len(changed.Solids()) == 1 and topology.entries(changed)
        scalar = abs(topology.volume(changed) - topology.volume(expected))
        boolean = [abs(topology.volume(changed.cut(expected))), abs(topology.volume(expected.cut(changed)))]
        assert scalar > cad.EPS and max(boolean) <= cad.EPS, (scalar, boolean)
        evidence.update(real_candidate_calls=evidence["real_candidate_calls"] + 1,
                        uniform_scale=factor, actual_scalar_difference_mm3=scalar,
                        actual_boolean_differences_mm3=boolean)
        candidates.append(changed)
        return changed

    def observed_reference(shape):
        actual = reference(shape)
        assert actual.isValid() and len(actual.Solids()) == 1
        evidence["real_reference_calls"] += 1
        return actual

    monkeypatch.setattr(topology, "sweep", changed_candidate)
    monkeypatch.setattr(cad, "_sweep_material_reference", observed_reference)
    returned = feature_shape(items)
    assert evidence["real_candidate_calls"] == evidence["real_reference_calls"] == 1
    assert not returned.isSame(candidates[0]) and not topology.entries(returned)
    evidence["returned_legacy_material_mm3"] = material_difference(returned, expected)
    assert inputs_unchanged(items, before)
    evidence.update(original_inputs_unchanged=True, changed_candidate_rejected=True)
    (tmp_path / "real-scalar-rejection.json").write_text(json.dumps(evidence, indent=2) + "\n")


def update_dimensions(client, url, project, radius=4, height=20):
    sketches = {item["sketch_id"]: copy.deepcopy(item) for item in project["sketches"]}
    sketches["profile"]["entities"][0]["radius"] = radius
    sketches["path"].update(entities=path_sketch(height)["entities"], constraints=path_sketch(height)["constraints"])
    return change(client, url, project, "apply_design_changes", {
        "idempotency_key": f"circle-weld-{radius}-{height}", "changes": [
            {"tool": "update_sketch", "arguments": {"sketch": sketches[name]}} for name in ("profile", "path")]})


def public_references(project):
    selected = {}
    for name, (kind, key) in sources(project).items():
        matches = [(part, ref) for part in project["geometry"]["parts"] for ref in part["topology_refs"]
                   if ref["kind"] == kind and key in ref["source_keys"]]
        assert len(matches) == 1, name
        part, ref = matches[0]
        assert ref["source_status"] == ("ambiguous" if name == "joint" else "unique"), name
        selected[name] = (part, ref)
    return selected


def assert_consumers(client, project, radius, height):
    selected = public_references(project)
    path, shape = saved_shape(client, project)
    actual_items = [solved(copy.deepcopy(next(sketch for sketch in project["sketches"] if sketch["sketch_id"] == name)))
                    for name in ("profile", "path")]
    assert actual_items[0][3]["entities"][0]["radius"] == radius
    assert all(all(actual.get(key) == value for key, value in expected.items())
               for actual, expected in zip(actual_items[1][3]["entities"], path_sketch(height)["entities"]))
    expected = legacy(actual_items).cut(cq.Solid.makeCylinder(.5, 1, cq.Vector(0, 0, height - 1)))
    material_difference(shape, expected)
    assert abs(project["geometry"]["exact"]["volume_mm3"] - topology.volume(expected)) <= 1e-8
    assert project["geometry"]["design_version"] == project["current_version"]
    datum = next(item for definition in project["part_definitions"] for item in definition["datums"]
                 if item["datum_id"] == "tracked-plane")
    assert datum["status"] == "valid" and datum["pose"]["translation_mm"] == pytest.approx([0, 0, height], abs=1e-9)
    assert datum["topology_source"]["source_key"] == sources(project)["end"][1]
    assert datum["topology_source"]["design_version"] == project["current_version"]
    pages, statuses = _step_dimension_annotations(project, shape)
    assert len(pages) == 6 and len(statuses) == 6, statuses
    for name, (_, key) in sources(project).items():
        if name == "joint":
            continue
        annotation = next(item for item in project["drawing_annotations"] if item["annotation_id"] == name)
        assert annotation["brep_source_key"] == key
        assert annotation["brep_design_version"] == project["current_version"]
        assert "同版 STEP 唯一映射" in statuses[name], name
        assert annotation["brep_reference_id"] == selected[name][1]["reference_id"]
        members = shape.Faces() if selected[name][1]["kind"] == "face" else shape.Edges()
        signature = cad._face_topology_signature if selected[name][1]["kind"] == "face" else cad._edge_topology_signature
        assert sum(sha256(signature(member)[0].encode()).hexdigest() == selected[name][1]["fingerprint"]
                   for member in members) == 1, name
    downloaded = client.get(f"/api/v1/projects/{project['id']}/export/step?version={project['current_version']}")
    assert downloaded.status_code == 200 and downloaded.content == path.read_bytes()
    return path, shape


def protected_snapshot(client, project):
    store = client.app.state.service.store
    return store.load_raw(project["id"]), store.versions(project["id"]), artifact_bytes(store, project)


def assert_atomic_rejection(client, url, project, tool, arguments, *, code=None, version=None):
    snapshot = protected_snapshot(client, project)
    rejected = client.post(url + "/tools", json={"tool": tool,
        "expected_version": project["current_version"] if version is None else version, "arguments": arguments})
    assert rejected.status_code == (409 if code == "version_conflict" else 422), rejected.text
    if code:
        assert rejected.json()["detail"]["code"] == code, rejected.text
    assert client.get(url).json() == project
    assert protected_snapshot(client, project) == snapshot
    return rejected


def assert_unselectable_sources_reject(client, url, project):
    selected = public_references(project)
    part, joint = selected["joint"]
    assert_atomic_rejection(client, url, project, "add_drawing_annotation", {
        "annotation": {**face_annotation(project, part, joint), "annotation_id": "ambiguous-joint"}},
        code="ambiguous_brep_source")
    for point in joint["derived_points"]:
        assert_atomic_rejection(client, url, project, "create_datum", edge_datum(project, part, joint, point))
    for name in ("first", "second"):
        part, side = selected[name]
        assert side["geometry_type"] != "PLANE"
        assert_atomic_rejection(client, url, project, "create_datum", face_datum(project, part, side))
    vertices = [ref for ref in part["topology_refs"] if ref["kind"] == "vertex"]
    seams = [ref for ref in part["topology_refs"] if ref["kind"] == "edge" and ref["geometry_type"] == "LINE"]
    assert len(vertices) == 3 and all(ref["source_status"] == "untracked" for ref in vertices)
    assert len(seams) == 2 and all(ref["source_status"] == "untracked" for ref in seams)
    for vertex in vertices:
        assert_atomic_rejection(client, url, project, "create_datum", point_datum(project, part, vertex))
    for seam in seams:
        for point in seam["derived_points"]:
            assert_atomic_rejection(client, url, project, "create_datum", edge_datum(project, part, seam, point))


def add_consumers(client, url, project):
    selected = public_references(project)
    changes = [{"tool": "add_drawing_annotation", "arguments": {"annotation": {
        **face_annotation(project, part, ref), "annotation_id": name}}}
        for name, (part, ref) in selected.items() if name != "joint"]
    part, cap = selected["end"]
    changes.extend([
        {"tool": "create_datum", "arguments": face_datum(project, part, cap)},
        {"tool": "create_sketch", "arguments": {"sketch": {
            "sketch_id": "hole-profile", "name": "端面孔", "plane": "XY", "origin": [0, 0, 0],
            "datum_definition_id": "block", "datum_id": "tracked-plane", "entities": [
                {"entity_id": "hole-circle", "type": "circle", "center": [0, 0], "radius": .5}],
            "constraints": [{"kind": "fixed", "entity_ids": ["hole-circle"]}],
        }}},
        {"tool": "create_feature", "arguments": {"feature": {
            "feature_id": "cap-hole", "name": "端面盲孔", "type": "cut", "depends_on": ["block"],
            "parameters": {"sketch_id": "hole-profile", "length": 1, "reverse": True},
        }}},
    ])
    return change(client, url, project, "apply_design_changes", {"idempotency_key": "circle-consumers", "changes": changes})


def test_circle_weld_caps_sides_boundaries_and_consumers_follow_edits_json_and_history(tmp_path):
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        project, url = swept_root(client)
        project = update_dimensions(client, url, project)
        assert_unselectable_sources_reject(client, url, project)
        project = add_consumers(client, url, project)
        original_path, original_shape = assert_consumers(client, project, 4, 20)
        original_bytes = original_path.read_bytes()
        original_project = copy.deepcopy(project)
        store = client.app.state.service.store
        original_id, original_version = project["id"], project["current_version"]
        original_raw = store.load_raw(original_id)
        original_keys = sources(project)
        project = update_dimensions(client, url, project, 5, 30)
        assert_consumers(client, project, 5, 30)
        assert sources(project) == original_keys
        historical = client.get(f"{url}/versions/{original_version}")
        assert historical.status_code == 200 and historical.json() == original_project
        old_pages, old_statuses = _step_dimension_annotations(historical.json(), original_shape)
        assert len(old_pages) == 6 and all("同版 STEP 唯一映射" in value for value in old_statuses.values())
        downloaded = client.get(f"{url}/export/step?version={original_version}")
        assert downloaded.status_code == 200 and downloaded.content == original_bytes
        before = store.load_raw(project["id"])
        versions = store.versions(project["id"])
        files = {str(path): sha256(path.read_bytes()).hexdigest() for path in store.artifacts.rglob("*") if path.is_file()}
        slanted = copy.deepcopy(next(item for item in project["sketches"] if item["sketch_id"] == "path"))
        slanted["entities"] = path_sketch(30, offset=8)["entities"]
        response = client.post(url + "/tools", json={"tool": "update_sketch", "expected_version": project["current_version"],
                                                     "arguments": {"sketch": slanted}})
        assert response.status_code == 422 and response.json()["detail"]["code"] == "geometry_failure", response.text
        assert "cap-hole" in response.text
        assert store.load_raw(project["id"]) == before and store.versions(project["id"]) == versions
        assert {str(path): sha256(path.read_bytes()).hexdigest() for path in store.artifacts.rglob("*") if path.is_file()} == files
        document = exported_document(client, project)
        with TestClient(create_app(tmp_path / "restored", build=build_geometry)) as restored:
            login(restored)
            response = restored.post("/api/v1/projects/imports/json", json=document)
            assert response.status_code == 200, response.text
            imported = response.json()
            assert imported["id"] != original_id and imported["current_version"] == 1
            imported_url = f"/api/v1/projects/{imported['id']}"
            assert_consumers(restored, imported, 5, 30)
            assert sources(imported) == original_keys
            imported = update_dimensions(restored, imported_url, imported, 6, 40)
            assert_consumers(restored, imported, 6, 40)
            assert sources(imported) == original_keys
            assert_atomic_rejection(restored, imported_url, imported, "update_sketch", {
                "sketch": copy.deepcopy(next(sketch for sketch in imported["sketches"] if sketch["sketch_id"] == "profile"))},
                code="version_conflict", version=1)
            replacement = copy.deepcopy(next(sketch for sketch in imported["sketches"] if sketch["sketch_id"] == "profile"))
            replacement["sketch_id"] = "replacement-profile"
            replacement.pop("created_at", None)
            replacement.pop("modified_at", None)
            rejected = assert_atomic_rejection(restored, imported_url, imported, "apply_design_changes", {
                "idempotency_key": "replace-circle-author", "changes": [
                    {"tool": "create_sketch", "arguments": {"sketch": replacement}},
                    {"tool": "update_feature_parameters", "arguments": {"feature_id": "block", "parameters": {
                        "profile_sketch_id": "replacement-profile"}}},
                ]}, code="geometry_failure")
            assert "tracked-plane" in rejected.text and "cap-hole" in rejected.text
        assert store.load_raw(original_id, original_version) == original_raw
        assert original_path.read_bytes() == original_bytes
        (tmp_path / "public-lifecycle.json").write_text(json.dumps({
            "dimensions_mm": [[4, 20], [5, 30], [6, 40]], "gap_mm": 5e-7,
            "original_version": original_version, "restored_version": imported["current_version"],
            "source_keys": original_keys, "material_budget_mm3": 1e-8,
            "reference_recipe": "actual solved legacy sweep plus independent blind hole",
            "same_version_STEP_annotations": 6, "historical_STEP_sha256": sha256(original_bytes).hexdigest(),
            "JSON_new_directory_restore": True, "historical_payload_and_STEP_unchanged": True,
            "ambiguous_joint_untracked_seams_side_plane_rejected": True,
            "slanted_change_CAS_author_replacement_rejected_atomically": True,
        }, indent=2) + "\n")


@pytest.mark.parametrize("damage", ["same-volume-shifted", "invalid-face"])
def test_circle_weld_bad_material_reference_preserves_public_consumer_version(damage, tmp_path, monkeypatch):
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        project, url = swept_root(client)
        project = update_dimensions(client, url, project)
        project = add_consumers(client, url, project)
        path, _ = assert_consumers(client, project, 4, 20)
        before_bytes = path.read_bytes()
        reference = cad._sweep_material_reference
        evidence = {"damage": damage, "real_reference_calls": 0}

        def damaged_reference(shape):
            original = reference(shape)
            assert original.isValid() and len(original.Solids()) == 1
            evidence["real_reference_calls"] += 1
            if damage == "invalid-face":
                result = original.Faces()[0]
                assert not result.Solids()
                return result
            moved = original.moved(cq.Location((.25, 0, 0)))
            assert moved.isValid() and len(moved.Solids()) == 1
            assert abs(topology.volume(moved) - topology.volume(original)) <= 1e-8
            assert min(abs(topology.volume(moved.cut(original))), abs(topology.volume(original.cut(moved)))) > cad.EPS
            return moved

        monkeypatch.setattr(cad, "_sweep_material_reference", damaged_reference)
        profile = copy.deepcopy(next(sketch for sketch in project["sketches"] if sketch["sketch_id"] == "profile"))
        profile["entities"][0]["radius"] = 5
        rejected = assert_atomic_rejection(client, url, project, "update_sketch", {"sketch": profile}, code="geometry_failure")
        assert evidence["real_reference_calls"] >= 1
        assert "cap-hole" in rejected.text or "invalid_solid" in rejected.text, rejected.text
        assert path.read_bytes() == before_bytes
        evidence.update(atomic_current_payload_versions_and_files_preserved=True,
                        STEP_sha256=sha256(before_bytes).hexdigest())
        (tmp_path / "reference-rejection.json").write_text(json.dumps(evidence, indent=2) + "\n")
