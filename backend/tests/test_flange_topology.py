import json
import math
from copy import deepcopy
from pathlib import Path

import cadquery as cq
import pytest

from app import topology
from app.cad import EPS, GeometryFailure, _bbox, _instance_shape, _make_feature, _pose_location, _recover_datum, build_geometry
from test_rib_topology import feature, origin, source_face


ROLES = ("Bottom", "Top", "OuterBend", "OuterWall", "Tip", "InnerWall", "InnerBend", "Root")


def flange_project():
    project = json.loads((Path(__file__).parent / "fixtures" / "enclosure.json").read_text())
    project.setdefault("spec", {})["process"] = "sheet_metal"
    project["features"] = [
        {"feature_id": "blank", "type": "sheet_blank", "name": "Blank", "depends_on": [],
         "created_at": "2026-11-03T13:00:00Z", "parameters": {"length": 50, "width": 40, "thickness": 2}},
        {"feature_id": "flange-1", "type": "flange", "name": "Flange", "depends_on": ["blank"],
         "created_at": "2026-11-03T13:00:00Z", "parameters": {
             "side": "front", "position": 8, "length": 14, "height": 8,
             "inside_radius": 2, "direction": "up", "corner_relief": 5}},
    ]
    return project


def flange_scope(project, feature_id="flange-1", blank_id="blank"):
    return [origin(feature(project, feature_id)), origin(feature(project, blank_id))]


def flange_key(project, role, feature_id="flange-1", blank_id="blank"):
    return topology.source_key("template", flange_scope(project, feature_id, blank_id), "face", role)


def flange_edge_key(project, first, second, feature_id="flange-1", blank_id="blank"):
    adjacent = sorted(flange_key(project, role, feature_id, blank_id) for role in (first, second))
    return topology.source_key("template", flange_scope(project, feature_id, blank_id), "edge", adjacent)


def direct_flange(project, feature_id="flange-1", blank_id="blank"):
    item, blank = feature(project, feature_id), feature(project, blank_id)
    context = {**blank["parameters"], "_topology_origin": origin(blank)}
    return _make_feature(item, item["parameters"], context, {}, [], [], [])


def build(project, directory, part_id="blank"):
    result = build_geometry(project, directory)
    assert result["status"] == "success", result["diagnostics"]
    step = cq.importers.importStep(str(directory / "model.step")).val()
    assert step.isValid()
    part = next(item for item in result["parts"] if item["part_id"] == part_id)
    assert step.Volume() == pytest.approx(result["exact"]["volume_mm3"], rel=1e-7)
    assert all(item["design_version"] == project["current_version"] for item in part["topology_refs"])
    return result, part, step


def reference(part, key, kind="face"):
    refs = [item for item in part["topology_refs"] if item["kind"] == kind and key in item["source_keys"]]
    assert len(refs) == 1 and refs[0]["source_status"] == "unique" and refs[0]["selectable"]
    return refs[0]


def test_flange_final_step_has_its_own_tip_author(tmp_path):
    project = flange_project()
    _, part, step = build(project, tmp_path)
    actual = [face for face in step.Faces() if face.geomType() == "PLANE"
              and face.Center().toTuple() == pytest.approx((15, -3, 12), abs=1e-6)]
    assert len(actual) == 1 and actual[0].Area() == pytest.approx(28)
    tip = reference(part, flange_key(project, "Tip"))
    assert tip["point_mm"] == pytest.approx(actual[0].Center().toTuple())
    assert tip["geometry_type"] == "PLANE"


def original_flange(project, feature_id="flange-1", blank_id="blank"):
    p, blank = feature(project, feature_id)["parameters"], feature(project, blank_id)["parameters"]
    axes = {
        "front": ((0, 0, 0), (1, 0, 0), (0, -1, 0)),
        "back": ((0, blank["width"], 0), (1, 0, 0), (0, 1, 0)),
        "left": ((0, 0, 0), (0, 1, 0), (-1, 0, 0)),
        "right": ((blank["length"], 0, 0), (0, 1, 0), (1, 0, 0)),
    }
    base, axis, outward = (cq.Vector(*value) for value in axes[p["side"]])
    start = base + axis.multiply(p["position"])

    def point(distance, z):
        return start + outward.multiply(distance) + cq.Vector(
            0, 0, z if p["direction"] == "up" else blank["thickness"] - z)

    inner, outer = p["inside_radius"], p["inside_radius"] + blank["thickness"]
    p0, p1 = point(0, 0), point(outer, outer)
    p2, p3 = point(outer, outer + p["height"]), point(inner, outer + p["height"])
    p4, p5 = point(inner, outer), point(0, blank["thickness"])
    half = math.sqrt(.5)
    wire = cq.Wire.assembleEdges([
        cq.Edge.makeThreePointArc(p0, point(outer * half, outer - outer * half), p1),
        cq.Edge.makeLine(p1, p2), cq.Edge.makeLine(p2, p3), cq.Edge.makeLine(p3, p4),
        cq.Edge.makeThreePointArc(p4, point(inner * half, outer - inner * half), p5),
        cq.Edge.makeLine(p5, p0),
    ])
    return cq.Solid.extrudeLinear(wire, [], axis.multiply(p["length"]))


def direct_blank(project, blank_id="blank"):
    blank = feature(project, blank_id)
    return _make_feature(blank, blank["parameters"], blank["parameters"], {}, [], [], [])


def assert_tool_roles(project, shape):
    p, blank = feature(project, "flange-1")["parameters"], feature(project, "blank")["parameters"]
    length, thickness, inner = p["length"], blank["thickness"], p["inside_radius"]
    outer, height = inner + thickness, p["height"]
    cap_area = math.pi * (outer ** 2 - inner ** 2) / 4 + thickness * height
    axis_index = 0 if p["side"] in ("front", "back") else 1
    faces = {role: source_face(shape, flange_key(project, role)) for role in ROLES}
    assert len(shape.Faces()) == 8 and len(shape.Edges()) == 18
    assert len(set(topology.entries(shape)).intersection(shape.Faces() + shape.Edges())) == 26
    for role, face in faces.items():
        expected_type = "CYLINDER" if role in ("OuterBend", "InnerBend") else "PLANE"
        assert face.geomType() == expected_type
        if role in ("Bottom", "Top"):
            coordinate = p["position"] + (length if role == "Top" else 0)
            assert _bbox(face)["min"][axis_index] == pytest.approx(coordinate)
            assert _bbox(face)["max"][axis_index] == pytest.approx(coordinate)
            assert face.Area() == pytest.approx(cap_area)
            assert face.normalAt().toTuple()[axis_index] == pytest.approx(1 if role == "Top" else -1)
        elif role in ("OuterBend", "InnerBend"):
            radius = outer if role == "OuterBend" else inner
            cylinder = face._geomAdaptor().Cylinder()
            assert cylinder.Radius() == pytest.approx(radius)
            assert abs(cylinder.Axis().Direction().Coord()[axis_index]) == pytest.approx(1)
            assert face.Area() == pytest.approx(math.pi * radius * length / 2)
        else:
            assert face.Area() == pytest.approx(length * (height if role in ("OuterWall", "InnerWall") else thickness))
    assert sorted(edge.geomType() for edge in shape.Edges()) == ["CIRCLE"] * 4 + ["LINE"] * 14
    for edge in shape.Edges():
        adjacent = [role for role, face in faces.items() if edge in face.Edges()]
        assert len(adjacent) == 2
        status, resolved = topology.resolve(shape, "edge", flange_edge_key(project, *adjacent))
        assert status == "unique" and resolved == edge


def assert_final_roles(project, part, step, feature_id="flange-1", blank_id="blank"):
    tool = original_flange(project, feature_id, blank_id)
    tracked = direct_flange(project, feature_id, blank_id)
    for role in ROLES[:-1]:
        ref = reference(part, flange_key(project, role, feature_id, blank_id))
        expected = source_face(tracked, flange_key(project, role, feature_id, blank_id))
        actual = [face for face in step.Faces() if face.geomType() == expected.geomType()
                  and _bbox(face)["min"] == pytest.approx(_bbox(expected)["min"], abs=1e-5)
                  and _bbox(face)["max"] == pytest.approx(_bbox(expected)["max"], abs=1e-5)
                  and face.Area() == pytest.approx(expected.Area(), rel=1e-7)]
        assert len(actual) == 1
        assert ref["geometry_type"] == expected.geomType()
        assert ref["point_mm"] == pytest.approx(actual[0].Center().toTuple(), abs=1e-5)
        if expected.geomType() == "PLANE":
            assert ref["normal"] == pytest.approx(actual[0].normalAt().toTuple(), abs=1e-6)
        else:
            assert actual[0]._geomAdaptor().Cylinder().Radius() == pytest.approx(
                expected._geomAdaptor().Cylinder().Radius())
    assert not any(flange_key(project, "Root", feature_id, blank_id) in item["source_keys"]
                   for item in part["topology_refs"])
    for role in ("Bottom", "Top", "OuterWall", "InnerWall"):
        ref = reference(part, flange_edge_key(project, "Tip", role, feature_id, blank_id), "edge")
        expected_status, expected = topology.resolve(
            tracked, "edge", flange_edge_key(project, "Tip", role, feature_id, blank_id))
        assert expected_status == "unique" and ref["geometry_type"] == "LINE"
        actual = [edge for edge in step.Edges() if edge.geomType() == "LINE"
                  and edge.Center().toTuple() == pytest.approx(expected.Center().toTuple(), abs=1e-5)
                  and edge.Length() == pytest.approx(expected.Length(), rel=1e-7)]
        assert len(actual) == 1
        assert ref["point_mm"] == pytest.approx(actual[0].Center().toTuple(), abs=1e-5)
    assert tool.Volume() > 0


@pytest.mark.parametrize("side", ["front", "back", "left", "right"])
@pytest.mark.parametrize("direction", ["up", "down"])
def test_flange_roles_preserve_original_arc_recipe_and_real_step(side, direction, tmp_path):
    project = flange_project()
    feature(project, "flange-1")["parameters"].update(side=side, direction=direction)
    shape, original = direct_flange(project), original_flange(project)
    assert shape.isValid() and len(shape.Solids()) == 1
    assert shape.Volume() == pytest.approx(original.Volume(), rel=1e-9)
    assert shape.cut(original).Volume() + original.cut(shape).Volume() < 1e-7
    assert_tool_roles(project, shape)
    cq.exporters.export(shape, str(tmp_path / "tool.step"))
    tool_step = cq.importers.importStep(str(tmp_path / "tool.step")).val()
    assert tool_step.isValid() and len(tool_step.Solids()) == 1
    assert tool_step.Volume() == pytest.approx(original.Volume(), rel=1e-7)
    assert sorted(face.geomType() for face in tool_step.Faces()) == ["CYLINDER"] * 2 + ["PLANE"] * 6
    assert tool_step.cut(original).Volume() + original.cut(tool_step).Volume() < 1e-6
    _, part, step = build(project, tmp_path)
    assert len(step.Solids()) == 1
    assert_final_roles(project, part, step)
    old_final = direct_blank(project).fuse(original).clean()
    assert step.Volume() == pytest.approx(old_final.Volume(), rel=1e-7)
    assert step.cut(old_final).Volume() + old_final.cut(step).Volume() < 1e-6


def test_flange_same_process_cache_follows_parameters_and_creation_identity(tmp_path):
    project = flange_project()
    _, first_part, _ = build(project, tmp_path / "first")
    tip_key, tip_edge = flange_key(project, "Tip"), flange_edge_key(project, "Tip", "Bottom")
    warm, warm_part, _ = build(project, tmp_path / "warm")
    assert not warm["recomputed_feature_ids"]
    assert reference(warm_part, tip_key)["reference_id"] == reference(first_part, tip_key)["reference_id"]
    updates = [("flange-1", {"position": 10}), ("flange-1", {"length": 16}),
               ("flange-1", {"height": 10}), ("flange-1", {"inside_radius": 3}),
               ("blank", {"thickness": 1.5}), ("blank", {"length": 55, "width": 44}),
               ("flange-1", {"side": "right", "direction": "down"})]
    previous = first_part
    for index, (fid, parameters) in enumerate(updates):
        feature(project, fid)["parameters"].update(parameters)
        project["current_version"] += 1
        result, part, step = build(project, tmp_path / str(index))
        assert fid in result["recomputed_feature_ids"] and "flange-1" in result["recomputed_feature_ids"]
        assert_final_roles(project, part, step)
        expected = direct_blank(project).fuse(original_flange(project)).clean()
        assert step.Volume() == pytest.approx(expected.Volume(), rel=1e-7)
        if fid == "flange-1" or "thickness" in parameters:
            assert reference(part, tip_key)["fingerprint"] != reference(previous, tip_key)["fingerprint"]
        previous = part
    assert reference(previous, tip_edge, "edge")["fingerprint"] != reference(first_part, tip_edge, "edge")["fingerprint"]
    for index, fid in enumerate(("flange-1", "blank")):
        old_keys = [flange_key(project, role) for role in ROLES[:-1]] + [flange_edge_key(project, "Tip", "Bottom")]
        feature(project, fid)["created_at"] = f"2026-11-03T1{4 + index}:00:00Z"
        project["current_version"] += 1
        result, part, step = build(project, tmp_path / f"recreated-{fid}")
        assert fid in result["recomputed_feature_ids"] and "flange-1" in result["recomputed_feature_ids"]
        for key in old_keys:
            assert not any(key in item["source_keys"] for item in part["topology_refs"])
        assert_final_roles(project, part, step)


def test_flange_split_faces_and_authored_edges_remain_ambiguous():
    project = flange_project()
    tool = direct_flange(project)
    split = topology.boolean(tool, cq.Solid.makeBox(2, 8, 16, cq.Vector(13, -6, -1)), "cut", "split-tool")
    assert split.isValid() and len(split.Solids()) == 2
    for role in ROLES[2:]:
        assert topology.resolve(split, "face", flange_key(project, role))[0] == "ambiguous"
    assert topology.resolve(split, "edge", flange_edge_key(project, "Tip", "OuterWall"))[0] == "ambiguous"
    final = topology.boolean(direct_blank(project), tool, "fuse", "flange-fuse")
    final = topology.boolean(final, cq.Solid.makeBox(2, 6, 16, cq.Vector(13, -6, -1)), "cut", "split-flange")
    assert final.isValid() and len(final.Solids()) == 1
    for role in ROLES[2:-1]:
        key = flange_key(project, role)
        assert topology.resolve(final, "face", key)[0] == "ambiguous"
        assert len([face for face in final.Faces() if key in topology.describe(final, face)["source_keys"]]) == 2
    for role in ("Bottom", "Top"):
        assert topology.resolve(final, "face", flange_key(project, role))[0] == "unique"


@pytest.mark.parametrize("offset", [0, 7, 14])
def test_flange_coincident_overlapping_and_adjacent_authors_remain_ambiguous(offset):
    project = flange_project()
    second = deepcopy(project)
    feature(second, "flange-1")["feature_id"] = "second-flange"
    feature(second, "second-flange")["parameters"]["position"] += offset
    merged = topology.boolean(direct_flange(project), direct_flange(second, "second-flange"), "fuse", "merge-flanges")
    assert merged.isValid() and len(merged.Solids()) == 1
    assert merged.Volume() == pytest.approx(original_flange(project).Volume() * (14 + offset) / 14)
    final = topology.boolean(direct_blank(project), merged, "fuse", "merged-flange-fuse")
    assert final.isValid() and len(final.Solids()) == 1
    for role in ROLES[2:-1]:
        first_key, second_key = flange_key(project, role), flange_key(second, role, "second-flange")
        assert topology.resolve(final, "face", first_key)[0] == "ambiguous"
        assert topology.resolve(final, "face", second_key)[0] == "ambiguous"
        contributors = [face for face in final.Faces() if first_key in topology.describe(final, face)["source_keys"]]
        assert len(contributors) == 1 and second_key in topology.describe(final, contributors[0])["source_keys"]
    if offset:
        assert topology.resolve(final, "face", flange_key(project, "Top"))[0] == "missing"
        assert topology.resolve(final, "face", flange_key(second, "Bottom", "second-flange"))[0] == "missing"


@pytest.mark.parametrize("placement", ["copy", "instance"])
def test_flange_copies_cannot_recover_by_proximity(placement):
    project = flange_project()
    body = direct_flange(project)
    repeated = (topology.translated(topology.copy(body), (25, 0, 0)) if placement == "copy" else
                _instance_shape(body, {"pose": {"translation_mm": [25, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}}))
    compound = topology.boolean(body, repeated, "fuse", "repeated-flange")
    assert compound.isValid() and len(compound.Solids()) == 2
    for role in ROLES:
        key = flange_key(project, role)
        assert topology.resolve(repeated, "face", key)[0] == "unique"
        assert topology.resolve(compound, "face", key)[0] == "ambiguous"
    assert topology.resolve(compound, "edge", flange_edge_key(project, "Bottom", "Tip"))[0] == "ambiguous"


@pytest.mark.parametrize("parameters", [{"corner_relief": 3}, {"position": 4}, {"length": 38}])
def test_flange_sources_keep_relief_guards_and_failed_build_preserves_real_step(parameters, tmp_path):
    project = flange_project()
    _, _, previous = build(project, tmp_path)
    exported = (tmp_path / "model.step").read_bytes()
    broken = deepcopy(project)
    broken["current_version"] += 1
    feature(broken, "flange-1")["parameters"].update(parameters)
    with pytest.raises(GeometryFailure, match="flange_corner_relief"):
        direct_flange(broken)
    for _ in range(2):
        result = build_geometry(broken, tmp_path)
        assert result["status"] == "geometry_failure" and result["failed_feature_id"] == "flange-1"
        assert "flange_corner_relief" in result["diagnostics"][0]
        assert not result["exact"]["valid"] and result["parts"] == []
        assert (tmp_path / "model.step").read_bytes() == exported
        assert cq.importers.importStep(str(tmp_path / "model.step")).val().Volume() == pytest.approx(previous.Volume())


@pytest.mark.parametrize("root_type", ["stock", "shell"])
def test_native_sheet_rejects_other_parametric_roots_and_preserves_old_step(root_type, tmp_path):
    project = flange_project()
    build(project, tmp_path)
    exported = (tmp_path / "model.step").read_bytes()
    parameters = {"length": 20, "width": 18, "height": 10}
    if root_type == "shell":
        parameters.update(wall_thickness=2, floor_thickness=2, corner_radius=2, draft_angle=0)
    project["features"].append({"feature_id": "other-root", "type": root_type,
                                "depends_on": [], "parameters": parameters})
    project["current_version"] += 1
    result = build_geometry(project, tmp_path)
    assert result["status"] == "geometry_failure" and not result["exact"]["valid"]
    assert any("invalid_base_geometry" in item for item in result["diagnostics"])
    assert (tmp_path / "model.step").read_bytes() == exported


@pytest.mark.parametrize("guard", ["isValid", "area"])
def test_flange_retains_cross_section_face_validity_and_area_guards(monkeypatch, guard):
    if guard == "isValid":
        monkeypatch.setattr(cq.Face, guard, lambda self: False)
    else:
        monkeypatch.setattr(topology, guard, lambda face: EPS)
    with pytest.raises(GeometryFailure, match="invalid_flange_profile"):
        direct_flange(flange_project())


@pytest.mark.parametrize("side,direction", [("front", "up"), ("right", "down")])
def test_flange_tip_plane_recovery_drives_real_primitive_shallow_hole_and_curves_stay_invalid(side, direction, tmp_path):
    project = flange_project()
    feature(project, "flange-1")["parameters"].update(side=side, direction=direction)
    original = topology.boolean(direct_blank(project), direct_flange(project), "fuse", "original-flange")
    key = flange_key(project, "Tip")
    face = source_face(original, key)
    center, normal = face.Center(), face.normalAt()
    datum = {"datum_id": "tip", "kind": "plane", "pose": {"translation_mm": list(center.toTuple()),
                "rotation_xyzw": [0, 0, 0, 1] if direction == "up" else [1, 0, 0, 0]},
             "topology_source": {"source_key": key, "part_id": "blank", "source_plane": {
                 "normal": list(normal.toTuple()), "offset_mm": center.dot(normal)}}}
    sources = {"definitions": {"blank": {}}, "instances": [{"instance_id": "blank", "definition_id": "blank"}]}
    feature(project, "flange-1")["parameters"]["height"] += 2
    feature(project, "blank")["parameters"]["thickness"] = 2.5
    project["current_version"] += 1
    body = topology.boolean(direct_blank(project), direct_flange(project), "fuse", "resized-flange")
    recovered = _recover_datum(body, "blank", datum, project, sources)
    assert recovered["status"] == "unique"
    assert recovered["source_plane"]["normal"] == pytest.approx(normal.toTuple())
    expected_z = center.z + (2.5 if direction == "up" else -2)
    assert recovered["pose"]["translation_mm"] == pytest.approx([center.x, center.y, expected_z])
    hole_center = cq.Vector(*recovered["pose"]["translation_mm"])
    cutter = cq.Solid.makeCylinder(.4, .76, hole_center + normal.multiply(.01), normal.multiply(-1))
    cut = topology.boolean(body, cutter, "cut", "primitive-tip-hole")
    assert cut.isValid() and len(cut.Solids()) == 1
    assert body.Volume() - cut.Volume() == pytest.approx(math.pi * .4 ** 2 * .75, rel=1e-7)
    assert topology.resolve(cut, "face", key)[0] == "unique"
    cq.exporters.export(cut, str(tmp_path / "primitive-hole.step"))
    step = cq.importers.importStep(str(tmp_path / "primitive-hole.step")).val()
    assert step.isValid() and len(step.Solids()) == 1
    assert step.Volume() == pytest.approx(cut.Volume(), rel=1e-7)
    cylinders = [item for item in step.Faces() if item.geomType() == "CYLINDER"
                 and item._geomAdaptor().Cylinder().Radius() == pytest.approx(.4)]
    assert len(cylinders) == 1 and cylinders[0].Area() == pytest.approx(2 * math.pi * .4 * .75, rel=1e-7)
    assert _recover_datum(cut, "blank", datum, project, sources)["status"] == "unique"
    curve = deepcopy(datum)
    curve["topology_source"]["source_key"] = flange_key(project, "InnerBend")
    rejected = _recover_datum(body, "blank", curve, project, sources)
    assert rejected["status"] == "missing" and "不再是平面" in rejected["reason"]


@pytest.mark.parametrize("unsupported_kind", ["extrude", "cut", "hole"])
def test_targeted_flange_binds_actual_blank_creation_and_restores_imported_parent_child_poses(unsupported_kind, tmp_path):
    from fastapi.testclient import TestClient

    from app.main import create_app
    from auth_helpers import login
    from test_step_import import _assembly_file, _upload
    from test_topology_references import change

    source = _assembly_file(tmp_path / "source.step")
    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        response = _upload(client, source, "source.step")
        assert response.status_code == 200, response.text
        project = response.json()
        target = next(item["definition_id"] for item in project["part_definitions"] if item["source_has_geometry"])
        url = f"/api/v1/projects/{project['id']}"
        blanks = flange_project()["features"]
        for item in blanks:
            item["target_definition_id"] = target
            item.pop("created_at")
        project = change(client, url, project, "apply_design_changes", {
            "idempotency_key": "target-flange-authors", "changes": [
                {"tool": "update_part_manufacturing", "arguments": {
                    "definition_id": target, "material_id": "sheet_metal-spcc"}},
                *[{"tool": "create_feature", "arguments": {"feature": item}} for item in blanks],
            ],
        })
        store = client.app.state.service.store
        sources = {item["file_name"]: (store.artifact_dir(project["id"], project["current_version"]) /
                                      item["file_name"]).read_bytes() for item in project["step_imports"]}
        instance = next(item for item in project["instances"] if item["definition_id"] == target)
        instance_id = instance["instance_id"]
        project["features"].append({
            "feature_id": "unrelated-shell", "type": "shell", "name": "Unrelated shell", "depends_on": [],
            "created_at": "2026-11-03T13:00:00Z", "parameters": {
                "length": 20, "width": 18, "height": 10, "wall_thickness": 2,
                "floor_thickness": 2, "corner_radius": 2, "draft_angle": 0},
        })

        def rebuild(label):
            directory = tmp_path / label
            directory.mkdir()
            for name, content in sources.items():
                (directory / name).write_bytes(content)
            result, part, step = build(project, directory, instance_id)
            assert len(step.Solids()) == 3
            locations, instances = {}, {item["instance_id"]: item for item in project["instances"]}

            def location(iid):
                if iid not in locations:
                    item = instances[iid]
                    local = _pose_location(item["pose"])
                    locations[iid] = location(item["parent_instance_id"]) * local if item["parent_instance_id"] else local
                return locations[iid]

            expected = topology.moved(direct_flange(project), location(instance_id))
            for role in ROLES[:-1]:
                key = flange_key(project, role)
                ref, face = reference(part, key), source_face(expected, key)
                assert ref["geometry_type"] == face.geomType()
                assert ref["point_mm"] == pytest.approx(face.Center().toTuple(), abs=1e-5)
                actual = [item for item in step.Faces() if item.geomType() == face.geomType()
                          and item.Center().toTuple() == pytest.approx(face.Center().toTuple(), abs=1e-5)
                          and item.Area() == pytest.approx(face.Area(), rel=1e-7)]
                assert len(actual) == 1
                if face.geomType() == "PLANE":
                    assert ref["normal"] == pytest.approx(actual[0].normalAt().toTuple(), abs=1e-6)
                else:
                    assert actual[0]._geomAdaptor().Cylinder().Radius() == pytest.approx(
                        face._geomAdaptor().Cylinder().Radius())
            wrong_scope = [origin(feature(project, "flange-1")), origin(feature(project, "unrelated-shell"))]
            assert not any(topology.source_key("template", wrong_scope, "face", "Tip") in item["source_keys"]
                           for item in part["topology_refs"])
            assert not any(flange_key(project, "Root") in item["source_keys"] for item in part["topology_refs"])
            assert all((directory / name).read_bytes() == content for name, content in sources.items())
            return result, part, step, directory

        _, first_part, first_step, _ = rebuild("target-first")
        tip_key = flange_key(project, "Tip")
        first_volume = first_step.Volume()
        feature(project, "unrelated-shell")["created_at"] = "2026-11-03T14:00:00Z"
        project["current_version"] += 1
        _, unrelated_part, _, _ = rebuild("unrelated-recreated")
        assert reference(unrelated_part, tip_key)["fingerprint"] == reference(first_part, tip_key)["fingerprint"]
        parent = next(item for item in project["instances"] if item["instance_id"] == instance["parent_instance_id"])
        parent["pose"] = {"translation_mm": [80, 4, 3], "rotation_xyzw": [0, 0, math.sin(math.pi / 12), math.cos(math.pi / 12)]}
        instance["pose"] = {"translation_mm": [8, 3, 7], "rotation_xyzw": [math.sin(math.pi / 10), 0, 0, math.cos(math.pi / 10)]}
        project["current_version"] += 1
        _, posed_part, posed_step, _ = rebuild("target-posed")
        assert reference(posed_part, tip_key)["fingerprint"] != reference(first_part, tip_key)["fingerprint"]
        assert posed_step.Volume() == pytest.approx(first_volume, rel=1e-7)
        for index, fid in enumerate(("blank", "flange-1")):
            old_keys = [flange_key(project, role) for role in ROLES[:-1]]
            feature(project, fid)["created_at"] = f"2026-11-03T1{5 + index}:00:00Z"
            project["current_version"] += 1
            _, part, step, directory = rebuild(f"target-recreated-{fid}")
            for key in old_keys:
                assert not any(key in item["source_keys"] for item in part["topology_refs"])
            assert step.Volume() == pytest.approx(first_volume, rel=1e-7)

        saved = (directory / "model.step").read_bytes()
        invalid = deepcopy(project)
        invalid["current_version"] += 1
        invalid["sketches"] = [{
            "sketch_id": "illegal-hole-profile", "name": "Unsupported sheet hole", "plane": "XY",
            "origin": [0, 0, 0], "entities": [{"entity_id": "circle", "type": "circle", "center": [15, 15], "radius": 1}],
            "constraints": [{"kind": "fixed", "entity_ids": ["circle"]}],
        }]
        invalid["features"].append({
            "feature_id": "illegal-target-hole", "type": unsupported_kind, "name": "Unsupported sheet hole",
            "depends_on": ["blank"], "target_definition_id": target,
            "parameters": {"sketch_id": "illegal-hole-profile", "length": 1, "reverse": True},
        })
        result = build_geometry(invalid, directory)
        assert result["status"] == "geometry_failure" and result["failed_feature_id"] == "illegal-target-hole"
        assert any("invalid_target" in item for item in result["diagnostics"])
        assert not result["exact"]["valid"] and result["parts"] == []
        assert (directory / "model.step").read_bytes() == saved
        for name, content in sources.items():
            assert (directory / name).read_bytes() == content
        duplicate = deepcopy(project)
        duplicate["current_version"] += 1
        duplicate_flange = deepcopy(feature(project, "flange-1"))
        duplicate_flange["feature_id"] = "duplicate-target-flange"
        duplicate["features"].append(duplicate_flange)
        result = build_geometry(duplicate, directory)
        assert result["status"] == "geometry_failure" and result["failed_feature_id"] == "duplicate-target-flange"
        assert any("detached_flange" in item for item in result["diagnostics"])
        assert (directory / "model.step").read_bytes() == saved
